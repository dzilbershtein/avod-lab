#!/usr/bin/env python3
"""
exp2_match.py — The vectors behind Experiment 2's clip → product selection.

When a participant opens a clip, the platform chooses one of the products in
that clip's catalogue row (config/experiment.json → exp2.products) by how well
the product fits the clip's scene before the mid-roll. This script computes,
offline, everything that choice needs, in two embedding spaces:

  image    Frames of the scene are embedded with an image–text model
           (default SigLIP 2) and averaged. Each product is the average of
           the text embeddings of its description and its scenes
           (PRODUCTS in scripts/generate_ads_exp2.py).
  caption  A local vision–language model (default Qwen3-VL 8B Instruct, through Ollama)
           describes what happens in each frame, in words, without colours or
           film style. The descriptions are embedded with a text model
           (default Qwen3-Embedding, through Ollama) and averaged; the
           products' description and scenes are embedded the same way. This
           space compares what happens on screen, not what it looks like
           (black-and-white or animated).

For each space and product, the mean and sd of the product's cosine over all
catalogue clips are saved as its calibration: the platform can then score a
clip by how unusually close it is to a product (a z-score), so a product
that is close to every clip does not win everywhere.

Everything runs locally: Ollama serves the two models on this machine, and no
frame or text leaves it.

Outputs:
  config/exp2_embeddings.json     what the platform reads (unit vectors and
                                  calibration per space; format 2)
  data/embeddings/<run>/          for replication:
      captions.json               every frame description, with its time
      embeddings.npz              frame, clip and product vectors per space
      scores.csv                  clip × product cosine and z per space
      selection_preview.csv       the scores and pick probabilities under the
                                  current exp2.selection settings
      manifest.json               models (with Ollama digests), prompts,
                                  sampling, git commit, package versions and a
                                  SHA-256 of every clip file

Setup:
    pip install -r requirements-embeddings.txt          # into .venv-embeddings
    ollama pull qwen3-vl:8b-instruct && ollama pull qwen3-embedding:4b

Usage:
    python scripts/exp2_match.py                         # both spaces → config/exp2_embeddings.json
    python scripts/exp2_match.py --reuse-captions data/embeddings/<run>/captions.json
    python scripts/exp2_match.py --preview-only          # print the table from the current file
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import math
import re
import subprocess
import os
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from scene_embeddings import (  # noqa: E402  (shared clip sampling, so both scripts see the same frames)
    CONFIG, REPO, ROW_NAME, Embedder, _git_commit, _git_dirty, _load, _unit, _versions,
    extract_frames, frame_times_before_break, mean_vector, midroll_frac, probe_duration,
    served_clip_path, sha256,
)

RUNTIME = os.path.join(REPO, "config", "exp2_embeddings.json")
OLLAMA = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")

CAPTION_PROMPT = (
    "This is one frame from a film. In one sentence, describe the main action: who is there, "
    "what they are doing and where, and name the situation in plain words (for example a police "
    "interrogation, a baseball practice, a family meal). Leave out background details. Do not "
    "mention colours, whether the image is black-and-white, animated or computer-generated, the "
    "camera or the image quality, and do not guess the film's title. If the frame is blank or "
    "shows only text, a title card, a calendar page or credits, answer exactly: NONE"
)
# One description of the whole scene, from the frames in order (and the dialogue, if transcribed).
# Frame-by-frame captions miss what a scene is about (an office in each frame, an interrogation
# across them); this prompt asks for the situation and its themes.
SCENE_PROMPT = (
    "These {n} frames come from one film, in order, and cover the minute before an advertising "
    "break.{dialogue} Describe the scene as a whole in two or three sentences: what situation it is, "
    "what the people or characters are doing, and where. Then write one line starting with "
    "'Themes:' that lists up to six activities, objects or topics the scene is about, in plain words. "
    "Describe the content only: do not mention colours, black-and-white, animation, the camera, the "
    "image quality or the film's title."
)
DIALOGUE_PROMPT = ' The dialogue in this minute, transcribed automatically, is: "{}".'
# Frames the captioner described although they only show text (it does not always answer NONE).
TEXT_ONLY = re.compile(r"\b(title card|credits|the frame (displays|shows) (large|bold|white)?[ ,]*text|"
                       r"large, bold text|on-screen text)\b", re.I)
IMAGE_DESCRIPTION_PROMPT = "a film scene that suits an advertisement for {}"
IMAGE_SCENE_PROMPT = "a film scene of {}"


# ── products ────────────────────────────────────────────────────────────────

def load_products() -> dict:
    """Product ID → row, description and scenes, from the ad generator."""
    from generate_ads_exp2 import PRODUCTS
    return {f"ad_x2_{k}": {"row": p["row"], "description": p["description"],
                           "scenes": list(p.get("scenes", []))}
            for k, p in PRODUCTS.items()}


def product_texts(p: dict) -> list[str]:
    return [p["description"]] + p["scenes"]


# ── Ollama (local) ──────────────────────────────────────────────────────────

def _ollama(path: str, body: dict) -> dict:
    req = urllib.request.Request(f"{OLLAMA}{path}", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read())


def ollama_model_info(name: str) -> dict:
    """Name and digest of a local Ollama model, for the manifest."""
    with urllib.request.urlopen(f"{OLLAMA}/api/tags", timeout=10) as r:
        tags = json.loads(r.read())["models"]
    hit = next((m for m in tags if m["name"] == name or m["model"] == name), None)
    if hit is None:
        raise SystemExit(f"Ollama model {name} is not installed: ollama pull {name}")
    return {"backend": "ollama", "model": name, "digest": hit.get("digest"),
            "details": hit.get("details")}


def caption(model: str, image_path: str, seed: int) -> str:
    with open(image_path, "rb") as f:
        img = base64.b64encode(f.read()).decode()
    out = _ollama("/api/chat", {
        "model": model, "stream": False, "think": False,
        "messages": [{"role": "user", "content": CAPTION_PROMPT, "images": [img]}],
        "options": {"temperature": 0, "seed": seed, "num_predict": 160},
    })
    return out["message"]["content"].strip()


def is_blank(text: str) -> bool:
    """True for frames the captioner marked NONE or described as text only."""
    t = text.strip()
    return t.upper().rstrip(".") == "NONE" or bool(TEXT_ONLY.search(t))


def describe_scene(model: str, image_paths: list[str], seed: int, dialogue: str | None) -> str:
    """One description of the whole scene from its frames in order (one model call)."""
    imgs = []
    for fp in image_paths:
        with open(fp, "rb") as f:
            imgs.append(base64.b64encode(f.read()).decode())
    prompt = SCENE_PROMPT.format(n=len(imgs),
                                 dialogue=DIALOGUE_PROMPT.format(dialogue) if dialogue else "")
    # The model sometimes returns an empty reply for a long multi-image request: retry with the
    # next two seeds, and return "" if it is still empty (the caller then uses the frames only).
    for s in (seed, seed + 1, seed + 2):
        out = _ollama("/api/chat", {
            "model": model, "stream": False, "think": False,
            "messages": [{"role": "user", "content": prompt, "images": imgs}],
            "options": {"temperature": 0, "seed": s, "num_predict": 320, "num_ctx": 16384},
        })
        text = out["message"]["content"].strip()
        if text:
            return text
        print(f"    empty scene description (seed {s})", flush=True)
    return ""


def transcribe(video: str, start: float, end: float, model_name: str) -> str:
    """The dialogue between start and end, transcribed locally (faster-whisper or mlx-whisper)."""
    with tempfile.TemporaryDirectory() as tmp:
        wav = os.path.join(tmp, "a.wav")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(start), "-t", str(end - start),
                        "-i", video, "-ac", "1", "-ar", "16000", wav], check=True)
        try:
            from faster_whisper import WhisperModel
            segs, _ = WhisperModel(model_name, compute_type="int8").transcribe(wav, language="en")
            return " ".join(s.text.strip() for s in segs).strip()
        except ImportError:
            pass
        try:
            import mlx_whisper
            repo = model_name if "/" in model_name else f"mlx-community/whisper-{model_name}-mlx"
            return mlx_whisper.transcribe(wav, path_or_hf_repo=repo, language="en")["text"].strip()
        except ImportError:
            raise SystemExit("--transcribe needs faster-whisper or mlx-whisper: "
                             "pip install faster-whisper  (or, on Apple silicon, mlx-whisper)")


def embed_texts(model: str, texts: list[str]):
    out = _ollama("/api/embed", {"model": model, "input": texts})
    return _unit(out["embeddings"])


# ── scores ──────────────────────────────────────────────────────────────────

def calibrate(clip_vec: dict, prod_vec: dict) -> tuple[dict, dict]:
    """Cosine of every clip with every product, and each product's mean and sd
    over all clips (the platform's z-score calibration)."""
    cos = {c: {p: float(cv @ pv) for p, pv in prod_vec.items()} for c, cv in clip_vec.items()}
    cal = {}
    for p in prod_vec:
        xs = [cos[c][p] for c in cos]
        m = sum(xs) / len(xs)
        sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))
        cal[p] = {"mean": round(m, 6), "sd": round(sd, 6), "n_clips": len(xs)}
    return cos, cal


def preview(runtime: dict, cfg: dict) -> list[dict]:
    """Scores and pick probabilities for every clip under the config's selection
    settings, using the platform's own code."""
    sys.path.insert(0, REPO)
    import app  # noqa: E402  (the same function the server calls)
    exp2 = json.loads(json.dumps(cfg["exp2"]))
    app._exp2_vectors = lambda _path: runtime
    rows = []
    for tid, title in sorted(cfg["catalog"]["titles"].items()):
        if not isinstance(title, dict):
            continue
        _, log = app._exp2_pick_product(exp2, tid, title.get("relevant_ad_category"))
        for p, prob in (log.get("selection_probabilities") or {}).items():
            row = {"clip_id": tid, "row": ROW_NAME.get(title.get("relevant_ad_category"), ""),
                   "product_id": p, "score": log["selection_scores"][p], "probability": prob}
            for s, sc in log.get("selection_scores_by_space", {}).items():
                row[f"score_{s}"] = sc[p]
            rows.append(row)
        if "selection_fallback" in log:
            rows.append({"clip_id": tid, "row": "", "product_id": "FALLBACK", "score": "", "probability": ""})
    return rows


def print_preview(rows: list[dict]) -> None:
    by_clip: dict[str, list] = {}
    for r in rows:
        by_clip.setdefault(r["clip_id"], []).append(r)
    share: dict[str, float] = {}
    print(f"\n{'clip':22} {'row':18} picks (probability; combined score)")
    for clip, rs in by_clip.items():
        rs.sort(key=lambda r: -(r["probability"] or 0))
        cells = "  ".join(f"{r['product_id'].replace('ad_x2_', '')} {r['probability']:.0%} ({r['score']:+.2f})"
                          for r in rs if r["probability"] != "")
        print(f"{clip:22} {rs[0]['row'][:18]:18} {cells}")
        for r in rs:
            if r["probability"] != "":
                share[r["product_id"]] = share.get(r["product_id"], 0) + r["probability"]
    print("\nExpected clips per product (sum of probabilities):")
    for p, s in sorted(share.items(), key=lambda kv: -kv[1]):
        print(f"  {p.replace('ad_x2_', ''):14} {s:5.2f}")


# ── main ────────────────────────────────────────────────────────────────────

def run(args) -> None:
    cfg = _load(CONFIG)
    frac = midroll_frac(cfg)
    titles = {k: v for k, v in sorted(cfg["catalog"]["titles"].items()) if isinstance(v, dict)}
    products = load_products()
    pids = sorted(products)
    now = datetime.now(timezone.utc)
    run_name = args.run_name or f"exp2_match_{now.strftime('%Y%m%dT%H%M%SZ')}"
    run_dir = os.path.join(REPO, "data", "embeddings", run_name)
    os.makedirs(run_dir, exist_ok=True)

    reuse = {}
    if args.reuse_captions:
        prev = _load(args.reuse_captions)
        if prev.get("model", {}).get("model") != args.caption_model or prev.get("prompt") != CAPTION_PROMPT:
            raise SystemExit("--reuse-captions: different caption model or prompt; run without it")
        reuse = {(c, f["time_sec"]): f["text"] for c, d in prev["clips"].items() for f in d["frames"]}

    spaces_on = [s for s in ("image", "caption") if s in args.spaces]
    embedder = Embedder(args.image_backend, args.image_model, args.image_pretrained) if "image" in spaces_on else None
    cap_info = ollama_model_info(args.caption_model) if "caption" in spaces_on else None
    emb_info = ollama_model_info(args.text_model) if "caption" in spaces_on else None

    clip_meta, file_hash = {}, {}
    img_frames, img_clip = {}, {}          # clip → (times, vectors), clip → vector
    cap_frames, cap_clip = {}, {}          # clip → [{"time_sec", "text"}], clip → vector
    cap_frame_vecs = {}
    cap_scene, cap_dialogue = {}, {}       # clip → scene description, clip → transcript
    with tempfile.TemporaryDirectory() as tmp:
        for tid, title in titles.items():
            path = served_clip_path(cfg, title)
            if not os.path.exists(path):
                print(f"  missing clip, skipped: {path}")
                continue
            break_sec = frac * probe_duration(path)
            file_hash[os.path.relpath(path, REPO)] = sha256(path)
            clip_meta[tid] = {"row": ROW_NAME.get(title.get("relevant_ad_category"), ""),
                              "category": title.get("relevant_ad_category"),
                              "video": os.path.relpath(path, REPO), "break_sec": round(break_sec, 2)}
            if embedder:
                times = frame_times_before_break(break_sec, args.window, args.image_every)
                frames = extract_frames(path, times, tempfile.mkdtemp(dir=tmp))
                vecs = embedder.images(frames)
                img_frames[tid] = (times[:len(frames)], vecs)
                img_clip[tid] = mean_vector(vecs)
            if cap_info:
                times = frame_times_before_break(break_sec, args.window, args.caption_every)
                frames = extract_frames(path, times, tempfile.mkdtemp(dir=tmp))
                items = []
                for t, fp in zip(times, frames):
                    text = reuse.get((tid, t)) or caption(args.caption_model, fp, args.seed)
                    items.append({"time_sec": t, "text": text})
                cap_frames[tid] = items
                keep = [i for i, it in enumerate(items) if not is_blank(it["text"])]
                kept = [items[i]["text"] for i in keep]
                dialogue = None
                if args.transcribe:
                    dialogue = transcribe(path, times[0], break_sec, args.whisper_model) or None
                    cap_dialogue[tid] = dialogue or ""
                parts = []
                if kept and args.caption_text in ("frames", "both"):
                    vecs = embed_texts(args.text_model, kept)
                    cap_frame_vecs[tid] = vecs
                    parts.append(mean_vector(vecs))
                if keep and args.caption_text in ("scene", "both"):
                    scene = describe_scene(args.caption_model, [frames[i] for i in keep], args.seed, dialogue)
                    cap_scene[tid] = scene
                    if scene:
                        parts.append(embed_texts(args.text_model, [scene])[0])
                    else:
                        print(f"  WARNING {tid}: scene description still empty after 3 tries; "
                              "using the frame descriptions only", flush=True)
                if parts:
                    import numpy as np
                    cap_clip[tid] = mean_vector(np.stack(parts))
                print(f"  {tid}: {len(kept)}/{len(items)} frame descriptions"
                      + (f"; scene: “{cap_scene[tid][:120]}…”" if tid in cap_scene else
                         f", e.g. “{kept[0] if kept else '-'}”"))
            else:
                print(f"  {tid}: image frames done")

    spaces, raw = {}, {}
    if embedder:
        pvec = {}
        for p in pids:
            texts = [IMAGE_DESCRIPTION_PROMPT.format(products[p]["description"])] + \
                    [IMAGE_SCENE_PROMPT.format(s) for s in products[p]["scenes"]]
            pvec[p] = mean_vector(embedder.texts(texts, "{}"))
        cos, cal = calibrate(img_clip, pvec)
        raw["image"] = cos
        spaces["image"] = {
            "model": {"backend": args.image_backend, "model": args.image_model,
                      **({"pretrained": args.image_pretrained} if args.image_backend == "open_clip" else {})},
            "prompts": {"description": IMAGE_DESCRIPTION_PROMPT, "scene": IMAGE_SCENE_PROMPT},
            "sampling": {"window_sec": args.window, "every_sec": args.image_every},
            "clips": {c: _r(v) for c, v in img_clip.items()},
            "products": {p: {"vector": _r(pvec[p]), "calibration": cal[p]} for p in pids},
        }
    if cap_info:
        pvec = {p: mean_vector(embed_texts(args.text_model, product_texts(products[p]))) for p in pids}
        cos, cal = calibrate(cap_clip, pvec)
        raw["caption"] = cos
        spaces["caption"] = {
            "model": {"captioner": cap_info, "text_embedding": emb_info},
            "caption_prompt": CAPTION_PROMPT,
            "scene_prompt": SCENE_PROMPT if args.caption_text != "frames" else None,
            "clip_text": args.caption_text,
            "dialogue": {"whisper_model": args.whisper_model} if args.transcribe else None,
            "sampling": {"window_sec": args.window, "every_sec": args.caption_every},
            "clips": {c: _r(v) for c, v in cap_clip.items()},
            "products": {p: {"vector": _r(pvec[p]), "calibration": cal[p]} for p in pids},
        }

    runtime = {
        "_note": "Generated by scripts/exp2_match.py. Unit-length vectors per embedding space; the "
                 "platform scores a clip against a product by their dot product, optionally as a z-score "
                 "with the product's calibration (mean and sd over all clips).",
        "format": 2,
        "created_utc": now.isoformat(timespec="seconds"),
        "run": os.path.relpath(run_dir, REPO),
        "products": {p: {"description": products[p]["description"], "scenes": products[p]["scenes"]}
                     for p in pids},
        "spaces": spaces,
    }
    with open(args.out, "w") as f:
        json.dump(runtime, f, separators=(",", ":"))

    _save_run(args, run_dir, now, runtime, raw, clip_meta, file_hash, img_frames, img_clip,
              cap_frames, cap_frame_vecs, cap_clip, frac, cap_scene, cap_dialogue)
    rows = preview(runtime, cfg)
    _write_csv(os.path.join(run_dir, "selection_preview.csv"), rows)
    print_preview(rows)
    print(f"\nWrote {os.path.relpath(args.out, REPO)} and {os.path.relpath(run_dir, REPO)}/")


def _r(v) -> list[float]:
    return [round(float(x), 6) for x in v]


def _write_csv(path: str, rows: list[dict]) -> None:
    cols = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def _save_run(args, run_dir, now, runtime, raw, clip_meta, file_hash, img_frames, img_clip,
              cap_frames, cap_frame_vecs, cap_clip, frac, cap_scene=None, cap_dialogue=None) -> None:
    import numpy as np
    if cap_frames:
        with open(os.path.join(run_dir, "captions.json"), "w") as f:
            json.dump({"model": runtime["spaces"]["caption"]["model"]["captioner"],
                       "prompt": CAPTION_PROMPT, "seed": args.seed,
                       "scene_prompt": SCENE_PROMPT if cap_scene else None,
                       "clips": {c: {"frames": fr,
                                     **({"scene": cap_scene[c]} if cap_scene and c in cap_scene else {}),
                                     **({"scene_failed": True} if cap_scene and c in cap_scene and not cap_scene[c] else {}),
                                     **({"dialogue": cap_dialogue[c]} if cap_dialogue and c in cap_dialogue else {})}
                                 for c, fr in cap_frames.items()}}, f, indent=2)
    arrays = {}
    for name, sp in runtime["spaces"].items():
        cids, pids = sorted(sp["clips"]), sorted(sp["products"])
        arrays[f"{name}_clip_ids"] = np.array(cids)
        arrays[f"{name}_clip_vectors"] = np.array([sp["clips"][c] for c in cids], dtype="float32")
        arrays[f"{name}_product_ids"] = np.array(pids)
        arrays[f"{name}_product_vectors"] = np.array([sp["products"][p]["vector"] for p in pids], dtype="float32")
    if img_frames:
        arrays["image_frame_clip"] = np.array([c for c, (ts, _) in img_frames.items() for _ in ts])
        arrays["image_frame_time_sec"] = np.array([t for _, (ts, _) in img_frames.items() for t in ts])
        arrays["image_frame_vectors"] = np.concatenate([v for _, (_, v) in img_frames.items()])
    if cap_frame_vecs:
        arrays["caption_frame_clip"] = np.array([c for c, v in cap_frame_vecs.items() for _ in v])
        arrays["caption_frame_vectors"] = np.concatenate(list(cap_frame_vecs.values()))
    np.savez_compressed(os.path.join(run_dir, "embeddings.npz"), **arrays)

    rows = []
    for name, cos in raw.items():
        cal = {p: d["calibration"] for p, d in runtime["spaces"][name]["products"].items()}
        for c, ps in cos.items():
            for p, v in ps.items():
                rows.append({"space": name, "clip_id": c, "clip_row": clip_meta[c]["row"], "product_id": p,
                             "product_row": ROW_NAME.get(runtime_products_row(p), ""),
                             "cosine": round(v, 6), "z": round((v - cal[p]["mean"]) / cal[p]["sd"], 4)})
    _write_csv(os.path.join(run_dir, "scores.csv"), rows)

    try:
        with urllib.request.urlopen(f"{OLLAMA}/api/version", timeout=5) as r:
            ollama_version = json.loads(r.read()).get("version")
    except OSError:
        ollama_version = None
    manifest = {
        "created_utc": now.isoformat(timespec="seconds"),
        "command": " ".join([os.path.basename(sys.argv[0])] + sys.argv[1:]),
        "git_commit": _git_commit(),
        "git_uncommitted_changes": _git_dirty(),
        "runtime_file": os.path.relpath(args.out, REPO),
        "spaces": {n: {k: v for k, v in sp.items() if k not in ("clips", "products")}
                   for n, sp in runtime["spaces"].items()},
        "products": runtime["products"],
        "vectors": "L2-normalised; in the image space a clip vector is the normalised mean of its frame "
                   "vectors; in the caption space it is the normalised mean of (a) the mean of its frame-"
                   "description vectors and (b) the vector of its whole-scene description, per clip_text; "
                   "a product vector is the normalised mean of its description and scene text vectors",
        "calibration": "per space and product: mean and sample sd of the cosine over all clips",
        "midroll_start_at_frac": frac,
        "caption_seed": args.seed,
        "clips": clip_meta,
        "video_sha256": file_hash,
        "packages": {**_versions(), "ollama": ollama_version},
    }
    with open(os.path.join(run_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)


_PRODUCT_ROW: dict = {}


def runtime_products_row(pid: str) -> str:
    if not _PRODUCT_ROW:
        _PRODUCT_ROW.update({p: d["row"] for p, d in load_products().items()})
    return _PRODUCT_ROW.get(pid, "")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--spaces", nargs="+", choices=["image", "caption"], default=["image", "caption"])
    ap.add_argument("--image-backend", choices=["open_clip", "siglip"], default="siglip")
    ap.add_argument("--image-model", default="google/siglip2-so400m-patch14-384")
    ap.add_argument("--image-pretrained", default="openai", help="open_clip pretrained tag only")
    ap.add_argument("--caption-model", default="qwen3-vl:8b-instruct", help="Ollama vision–language model")
    ap.add_argument("--text-model", default="qwen3-embedding:4b", help="Ollama text embedding model")
    ap.add_argument("--window", type=float, default=60.0, help="seconds before the mid-roll to sample")
    ap.add_argument("--image-every", type=float, default=3.0, help="seconds between image frames")
    ap.add_argument("--caption-every", type=float, default=6.0, help="seconds between described frames")
    ap.add_argument("--seed", type=int, default=7, help="captioning seed (temperature is 0)")
    ap.add_argument("--caption-text", choices=["frames", "scene", "both"], default="both",
                    help="caption-space clip text: per-frame descriptions, one whole-scene description, "
                         "or both averaged (default)")
    ap.add_argument("--transcribe", action="store_true",
                    help="transcribe the dialogue of the minute before the break and give it to the scene "
                         "description (needs faster-whisper or mlx-whisper)")
    ap.add_argument("--whisper-model", default="small.en", help="Whisper model for --transcribe")
    ap.add_argument("--reuse-captions", metavar="CAPTIONS_JSON", default=None,
                    help="reuse the frame descriptions of an earlier run (same model and prompt)")
    ap.add_argument("--out", default=RUNTIME, help="runtime vectors file the platform reads")
    ap.add_argument("--run-name", default=None, help="folder under data/embeddings/")
    ap.add_argument("--preview-only", action="store_true",
                    help="only print the selection table for the current runtime file and settings")
    return ap.parse_args(argv)


def main():
    args = parse_args()
    if args.preview_only:
        print_preview(preview(_load(args.out), _load(CONFIG)))
        return
    run(args)


if __name__ == "__main__":
    main()
