#!/usr/bin/env python3
"""
scene_embeddings.py — Offline clip–ad fit and scene words for Experiment 2.

Two uses only (nothing here runs in the platform; the vectors the platform's
live ad selection reads come from scripts/exp2_match.py):
  1. An objective fit check: cosine similarity between each catalogue clip's
     scene before the mid-roll and each Exp 2 ad version, reported alongside
     the pretest.
  2. Better ads: the words that best match each catalogue row's scenes, to
     inform the generator's motifs, colours and wording.

For every clip, the mid-roll break time is computed the way the player does
it (the Exp 2 slot's start_at_frac × the served clip's duration). Frames are
taken from the window before the break (default 60 s, one every 3 s); each ad
version is sampled at one frame per second. Frames are embedded with an open
image–text model and averaged into one vector per clip scene and per ad.

Outputs:
  data/scene_fit.csv           clip_id, catalogue_row, ad_id, cosine
  data/scene_descriptions.json top-matching words per clip and per row
  data/embeddings/<run>/       the embeddings themselves, for replication:
      embeddings.npz   per-frame vectors (with owner and timestamp), the
                       averaged clip and ad vectors, and the vocabulary's
                       text vectors
      manifest.json    model, backend and package versions, git commit,
                       command line, window settings, break and frame times,
                       and a SHA-256 of every video file used

No external API is called. Text descriptions from a multimodal LLM are not
implemented: ask Dina before adding any call to an external service.

Setup (heavy dependencies, kept out of the app's requirements):
    pip install -r requirements-embeddings.txt

Usage:
    python scripts/scene_embeddings.py                                    # open_clip ViT-B-32
    python scripts/scene_embeddings.py --backend open_clip --model ViT-L-14 --pretrained openai
    python scripts/scene_embeddings.py --backend siglip --model google/siglip-base-patch16-224
    python scripts/scene_embeddings.py --window 30 --every 2 --ads exp2   # ads: exp2 | exp1 | all
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(REPO, "config", "experiment.json")
LIBRARY = os.path.join(REPO, "config", "ad_library.json")
OUT_DIR = os.path.join(REPO, "data")

# Catalogue row per content category, as named on the catalogue page.
ROW_NAME = {
    "thrill_seeker": "Action & Thrills",
    "intellectual_explorer": "Sci-Fi & Fantasy",
    "content_chameleon": "Comedy & Family",
    "investigative_viewer": "Crime & Drama",
}

# Candidate words for describing scenes (genre, setting, mood, colour).
# Extend freely; the top matches per row go to scene_descriptions.json.
VOCABULARY = [
    "action", "adventure", "thrills", "danger", "chase", "fight", "explosion", "speed",
    "pirates", "ship", "sea", "sports", "stadium", "crowd",
    "science fiction", "space", "stars", "planet", "robot", "technology", "laboratory",
    "fantasy", "dragon", "magic", "forest", "mountains", "snow",
    "comedy", "laughter", "family", "children", "cartoon", "animals", "music", "dancing",
    "theatre", "stage", "village", "castle",
    "crime", "detective", "police", "gun", "mystery", "night", "city street", "office",
    "newspaper", "shadows", "rain", "car", "suspense", "drama", "romance",
    "daylight", "darkness", "black and white film", "bright colours", "warm colours",
    "cold blue tones", "indoor", "outdoor",
]


def _load(path):
    with open(path) as f:
        return json.load(f)


def probe_duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
        capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def midroll_frac(cfg: dict) -> float:
    """start_at_frac of the Exp 2 mid-roll slot (the same slot the player schedules)."""
    for cond in cfg["conditions"].values():
        if isinstance(cond, dict) and cond.get("experiment") == "exp2":
            for slot in cond.get("ads", []):
                if slot.get("placement") == "midroll" and "start_at_frac" in slot:
                    return slot["start_at_frac"]
    raise SystemExit("no Exp 2 mid-roll slot with start_at_frac found in experiment.json")


def served_clip_path(cfg: dict, title: dict) -> str:
    """The file the player actually serves (content_short when content_version is 'short')."""
    url = title["video_url"]
    if cfg.get("content_version", "full") == "short":
        url = url.replace("/static/content/", "/static/content_short/")
    return os.path.join(REPO, url.lstrip("/"))


def frame_times_before_break(break_sec: float, window: float, every: float) -> list[float]:
    start = max(0.0, break_sec - window)
    times, t = [], start
    while t < break_sec - 1e-6:
        times.append(round(t, 3))
        t += every
    return times


def extract_frames(video: str, times: list[float], out_dir: str) -> list[str]:
    paths = []
    for i, t in enumerate(times):
        p = os.path.join(out_dir, f"f{i:04d}.jpg")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(t), "-i", video,
                        "-frames:v", "1", "-vf", "scale=448:-2", p], check=True)
        if os.path.exists(p):
            paths.append(p)
    return paths


class Embedder:
    """Image and text embeddings from an open image–text model."""

    def __init__(self, backend: str, model: str, pretrained: str | None):
        self.backend = backend
        if backend == "open_clip":
            import open_clip
            import torch
            self.torch = torch
            self.model, _, self.preprocess = open_clip.create_model_and_transforms(
                model, pretrained=pretrained or "openai")
            self.tokenizer = open_clip.get_tokenizer(model)
            self.model.eval()
        elif backend == "siglip":
            import torch
            from transformers import AutoModel, AutoProcessor
            self.torch = torch
            self.model = AutoModel.from_pretrained(model).eval()
            self.processor = AutoProcessor.from_pretrained(model)
        else:
            raise SystemExit(f"unknown backend: {backend}")

    def images(self, paths: list[str]):
        from PIL import Image
        imgs = [Image.open(p).convert("RGB") for p in paths]
        with self.torch.no_grad():
            if self.backend == "open_clip":
                batch = self.torch.stack([self.preprocess(i) for i in imgs])
                emb = self.model.encode_image(batch)
            else:
                emb = self.model.get_image_features(**self.processor(images=imgs, return_tensors="pt"))
        return _unit(_tensor(emb).float().cpu().numpy())

    def texts(self, words: list[str], template: str = "a scene with {}"):
        prompts = [template.format(w) for w in words]
        with self.torch.no_grad():
            if self.backend == "open_clip":
                emb = self.model.encode_text(self.tokenizer(prompts))
            else:
                emb = self.model.get_text_features(**self.processor(
                    text=prompts, padding="max_length", max_length=64, truncation=True,
                    return_tensors="pt"))
        return _unit(_tensor(emb).float().cpu().numpy())


def _tensor(out):
    """Newer transformers return an output object from get_*_features."""
    if hasattr(out, "pooler_output") and not hasattr(out, "shape"):
        return out.pooler_output
    return out


def _unit(m):
    import numpy as np
    m = np.asarray(m, dtype="float32")
    return m / np.linalg.norm(m, axis=-1, keepdims=True).clip(min=1e-12)


def mean_vector(m):
    return _unit(m.mean(axis=0, keepdims=True))[0]


def top_words(vec, word_emb, words, k=10):
    scores = word_emb @ vec
    order = scores.argsort()[::-1][:k]
    return [{"word": words[i], "score": round(float(scores[i]), 4)} for i in order]


def select_ads(library: dict, which: str) -> list[dict]:
    ads = library["ads"]
    if which == "exp2":
        return [a for a in ads if a.get("source") == "exp2_dual_fit"]
    if which == "exp1":
        return [a for a in ads if a.get("source") == "synthetic_v3"]
    if which == "none":
        return []
    return [a for a in ads if a.get("source") in ("exp2_dual_fit", "synthetic_v3")]


def run(args, embedder) -> None:
    cfg, library = _load(CONFIG), _load(LIBRARY)
    frac = midroll_frac(cfg)
    titles = {k: v for k, v in cfg["catalog"]["titles"].items() if isinstance(v, dict)}
    ads = select_ads(library, args.ads)
    vocab = VOCABULARY
    if args.vocab:
        with open(args.vocab) as f:
            vocab = [line.strip() for line in f if line.strip() and not line.startswith("#")]
    words_emb = embedder.texts(vocab, args.prompt)
    os.makedirs(args.out_dir, exist_ok=True)

    clip_vec, clip_meta = {}, {}
    frames_log = []          # (owner kind, owner id, time in s, vector) for every frame
    file_hash = {}           # video path -> sha256, for the manifest
    with tempfile.TemporaryDirectory() as tmp:
        for tid, title in sorted(titles.items()):
            path = served_clip_path(cfg, title)
            if not os.path.exists(path):
                print(f"  missing clip, skipped: {path}")
                continue
            break_sec = frac * probe_duration(path)
            times = frame_times_before_break(break_sec, args.window, args.every)
            frames = extract_frames(path, times, tempfile.mkdtemp(dir=tmp))
            frame_vecs = embedder.images(frames)
            clip_vec[tid] = mean_vector(frame_vecs)
            frames_log += [("clip", tid, t, v) for t, v in zip(times, frame_vecs)]
            file_hash[path] = sha256(path)
            clip_meta[tid] = {"row": ROW_NAME.get(title.get("relevant_ad_category"), ""),
                              "category": title.get("relevant_ad_category"),
                              "break_sec": round(break_sec, 2), "frames": len(frames),
                              "window": [times[0], round(break_sec, 2)] if times else None}
            print(f"  clip {tid}: {len(frames)} frames before {break_sec:.1f} s")

        # Ad versions that are still placeholders share their product's video;
        # each file is embedded once.
        file_vec, ad_vec, ad_file = {}, {}, {}
        for ad in ads:
            path = os.path.join(REPO, ad["video_url"].lstrip("/"))
            if not os.path.exists(path):
                print(f"  missing ad video, skipped: {path}")
                continue
            if path not in file_vec:
                dur = probe_duration(path)
                times = [float(t) for t in range(int(dur))]
                frames = extract_frames(path, times, tempfile.mkdtemp(dir=tmp))
                frame_vecs = embedder.images(frames)
                file_vec[path] = mean_vector(frame_vecs)
                frames_log += [("ad_video", os.path.relpath(path, REPO), t, v)
                               for t, v in zip(times, frame_vecs)]
                file_hash[path] = sha256(path)
            ad_vec[ad["id"]] = (file_vec[path], bool(ad.get("placeholder")))
            ad_file[ad["id"]] = os.path.relpath(path, REPO)

    fit_path = os.path.join(args.out_dir, "scene_fit.csv")
    with open(fit_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["clip_id", "catalogue_row", "ad_id", "cosine", "ad_placeholder"])
        for tid, cv in clip_vec.items():
            for aid, (av, placeholder) in ad_vec.items():
                w.writerow([tid, clip_meta[tid]["row"], aid, round(float(cv @ av), 4), int(placeholder)])

    rows: dict[str, list] = {}
    for tid, cv in clip_vec.items():
        rows.setdefault(clip_meta[tid]["row"], []).append(cv)
    descriptions = {
        "model": {"backend": args.backend, "model": args.model, "pretrained": args.pretrained},
        "window_sec": args.window, "every_sec": args.every,
        "clips": {tid: {**clip_meta[tid], "top_words": top_words(cv, words_emb, vocab)}
                  for tid, cv in clip_vec.items()},
        "rows": {row: {"clips": len(vs), "top_words": top_words(mean_vector(_stack(vs)), words_emb, vocab)}
                 for row, vs in rows.items()},
        "llm_descriptions": None,  # not implemented: needs Dina's OK before calling any external API
    }
    desc_path = os.path.join(args.out_dir, "scene_descriptions.json")
    with open(desc_path, "w") as f:
        json.dump(descriptions, f, indent=2)
    run_dir = save_embeddings(args, clip_vec, clip_meta, ad_vec, ad_file, frames_log,
                              words_emb, file_hash, frac, vocab)
    print(f"\nWrote {fit_path} ({len(clip_vec)} clips × {len(ad_vec)} ads), {desc_path}"
          f" and the embeddings in {run_dir}")


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _versions() -> dict:
    out = {"python": sys.version.split()[0]}
    for name in ("numpy", "torch", "open_clip", "transformers", "PIL"):
        mod = sys.modules.get(name)
        if mod is not None:
            out[name] = getattr(mod, "__version__", "unknown")
    try:
        out["ffmpeg"] = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.split("\n")[0]
    except OSError:
        pass
    return out


def _git_commit() -> str | None:
    try:
        return subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"],
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _git_dirty() -> bool | None:
    try:
        return bool(subprocess.run(["git", "-C", REPO, "status", "--porcelain", "--untracked-files=no"],
                                   capture_output=True, text=True, check=True).stdout.strip())
    except (OSError, subprocess.CalledProcessError):
        return None


def save_embeddings(args, clip_vec, clip_meta, ad_vec, ad_file, frames_log,
                    words_emb, file_hash, frac, vocab) -> str:
    """Write the raw embeddings and a manifest to their own run folder."""
    import numpy as np
    now = datetime.now(timezone.utc)
    name = args.run_name or f"{args.model.replace('/', '-')}_{now.strftime('%Y%m%dT%H%M%SZ')}"
    run_dir = os.path.join(args.out_dir, "embeddings", name)
    os.makedirs(run_dir, exist_ok=True)
    clip_ids, ad_ids = sorted(clip_vec), sorted(ad_vec)
    np.savez_compressed(
        os.path.join(run_dir, "embeddings.npz"),
        clip_ids=np.array(clip_ids),
        clip_vectors=np.stack([clip_vec[c] for c in clip_ids]) if clip_ids else np.zeros((0, 0)),
        ad_ids=np.array(ad_ids),
        ad_vectors=np.stack([ad_vec[a][0] for a in ad_ids]) if ad_ids else np.zeros((0, 0)),
        frame_owner_kind=np.array([f[0] for f in frames_log]),
        frame_owner=np.array([f[1] for f in frames_log]),
        frame_time_sec=np.array([f[2] for f in frames_log], dtype="float64"),
        frame_vectors=np.stack([f[3] for f in frames_log]) if frames_log else np.zeros((0, 0)),
        words=np.array(vocab),
        word_vectors=words_emb,
    )
    manifest = {
        "created_utc": now.isoformat(timespec="seconds"),
        "command": " ".join([os.path.basename(sys.argv[0])] + sys.argv[1:]),
        "git_commit": _git_commit(),
        "git_uncommitted_changes": _git_dirty(),
        "model": {"backend": args.backend, "model": args.model, "pretrained": args.pretrained},
        "text_prompt": args.prompt,
        "vocabulary": args.vocab or "built-in VOCABULARY",
        "vectors": "L2-normalised; clip and ad vectors are the normalised mean of their frame vectors",
        "sampling": {"midroll_start_at_frac": frac, "window_sec": args.window,
                     "clip_every_sec": args.every, "ad_every_sec": 1.0, "ads": args.ads},
        "clips": {c: clip_meta[c] for c in clip_ids},
        "ads": {a: {"video": ad_file[a], "placeholder": ad_vec[a][1]} for a in ad_ids},
        "video_sha256": {os.path.relpath(p, REPO): h for p, h in sorted(file_hash.items())},
        "packages": _versions(),
    }
    with open(os.path.join(run_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)
    return run_dir


def _stack(vs):
    import numpy as np
    return np.stack(vs)


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backend", choices=["open_clip", "siglip"], default="open_clip")
    ap.add_argument("--model", default="ViT-B-32", help="open_clip model name or Hugging Face model id")
    ap.add_argument("--pretrained", default="openai", help="open_clip pretrained tag (ignored for siglip)")
    ap.add_argument("--window", type=float, default=60.0, help="seconds before the mid-roll to sample")
    ap.add_argument("--every", type=float, default=3.0, help="seconds between clip frames")
    ap.add_argument("--ads", choices=["exp2", "exp1", "all", "none"], default="exp2")
    ap.add_argument("--out-dir", default=OUT_DIR)
    ap.add_argument("--vocab", default=None,
                    help="text file with one word or phrase per line, used instead of the built-in "
                         "VOCABULARY (e.g. candidate products)")
    ap.add_argument("--prompt", default="a scene with {}",
                    help="text prompt around each vocabulary entry")
    ap.add_argument("--run-name", default=None,
                    help="folder under <out-dir>/embeddings/ (default: <model>_<UTC date and time>)")
    return ap.parse_args(argv)


def main():
    args = parse_args()
    try:
        embedder = Embedder(args.backend, args.model, args.pretrained)
    except ImportError as exc:
        sys.exit(f"{exc}\nInstall the embedding dependencies: pip install -r requirements-embeddings.txt")
    run(args, embedder)


if __name__ == "__main__":
    main()
