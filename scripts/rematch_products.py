#!/usr/bin/env python3
"""Product-side rematch: keep the clip vectors of an earlier exp2_match.py run,
re-embed the products from the current scripts/generate_ads_exp2.py,
recalibrate and preview.

Use it when only the products' description or scenes changed: the clip side
(frame and scene descriptions, transcripts, frame embeddings) is reused as is,
so the vision model is not run again.

Run exp2_match_v4 (the live file until December 2026) was made with:

    .venv-embeddings/bin/python scripts/rematch_products.py \\
        data/embeddings/exp2_match_v3/exp2_embeddings.json exp2_match_v4

The live file is now run exp2_match_v8, a full exp2_match.py run (see TESTING.md).

Writes data/embeddings/<run>/exp2_embeddings.json (copy it to
config/exp2_embeddings.json to make it live), selection_preview.csv and
manifest.json.
"""
import json
import os
import sys
from datetime import datetime, timezone

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import numpy as np  # noqa: E402

import exp2_match as M  # noqa: E402
from scene_embeddings import Embedder, _git_commit, _git_dirty, mean_vector, sha256  # noqa: E402

src, run_name = sys.argv[1], sys.argv[2]
base = json.load(open(src))
products = M.load_products()
pids = sorted(products)
rt = json.loads(json.dumps(base))
rt["created_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
rt["run"] = f"data/embeddings/{run_name}"
rt["_rematch_note"] = f"clip vectors reused from {src}; product vectors re-embedded"
rt["products"] = {p: {"description": products[p]["description"], "scenes": products[p]["scenes"]} for p in pids}
for space, sp in rt["spaces"].items():
    clips = {c: np.array(v) for c, v in sp["clips"].items()}
    if space == "image":
        m = sp["model"]
        emb = Embedder(m["backend"], m["model"], m.get("pretrained", "openai"))
        pvec = {p: mean_vector(emb.texts([M.IMAGE_DESCRIPTION_PROMPT.format(products[p]["description"])] +
                                         [M.IMAGE_SCENE_PROMPT.format(s) for s in products[p]["scenes"]], "{}"))
                for p in pids}
    else:
        model = (sp["model"]["text_embedding"].get("model") or sp["model"]["text_embedding"].get("name")
                 or "qwen3-embedding:4b")
        pvec = {p: mean_vector(M.embed_texts(model, M.product_texts(products[p]))) for p in pids}
    _, cal = M.calibrate(clips, pvec)
    sp["products"] = {p: {"vector": M._r(pvec[p]), "calibration": cal[p]} for p in pids}

out_dir = os.path.join(REPO, "data", "embeddings", run_name)
os.makedirs(out_dir, exist_ok=True)
out = os.path.join(out_dir, "exp2_embeddings.json")
json.dump(rt, open(out, "w"), separators=(",", ":"))
rows = M.preview(rt, M._load(M.CONFIG))
M._write_csv(os.path.join(out_dir, "selection_preview.csv"), rows)
json.dump({
    "created_utc": rt["created_utc"],
    "command": " ".join(["rematch_products.py"] + sys.argv[1:]),
    "git_commit": _git_commit(),
    "git_uncommitted_changes": _git_dirty(),
    "clip_vectors_from": os.path.relpath(os.path.abspath(src), REPO),
    "clip_vectors_sha256": sha256(src),
    "models": {s: sp["model"] for s, sp in rt["spaces"].items()},
    "products": rt["products"],
    "output_sha256": sha256(out),
}, open(os.path.join(out_dir, "manifest.json"), "w"), indent=1, ensure_ascii=False)
M.print_preview(rows)
print("wrote", out_dir)
