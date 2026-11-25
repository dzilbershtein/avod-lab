#!/usr/bin/env python3
"""
generate_ads_exp2.py — The 32 "dual-fit" ad versions for Experiment 2.

One product per genre row (THUNDERDROP, CURIOSITY, STAGECRAFT, CASEROOM),
each in 8 versions, one per profile key:
  age     young / older       → call-to-action benefit (or a neutral design
                                detail, see EXP2_AGE_ELEMENT)
  day     weekday / weekend   → main tagline (short vs. leisurely format)
  daypart day / night         → whole-scene lighting
plus a genre opener (the genre's words) over the first 2 seconds. The price
never varies, and no version names age, days or time.

Versions are named <product>__<age>_<day>_<daypart>, the IDs used in
config/ad_library.json. They reuse the Experiment 1 product ads (SPECS,
product_ad and the renderer in generate_ads_v3.py), so both experiments
share one ad style.

All wording below is a DRAFT, not approved.

Run:
    python scripts/generate_ads_exp2.py --list
    python scripts/generate_ads_exp2.py --only ad_intel_curiosity__young_weekday_day --stills /tmp/previews
    python scripts/generate_ads_exp2.py --only ad_intel_curiosity__young_weekday_day
    python scripts/generate_ads_exp2.py                       # all 32 → static/ads/
    python scripts/generate_ads_exp2.py --update-library      # then switch the library to them

--update-library points every version whose video now exists in static/ads/
at its own file and clears its "placeholder" flag; versions not rendered yet
keep playing the product's Experiment 1 video.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import generate_ads_v3 as v3  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBRARY = os.path.join(REPO, "config", "ad_library.json")
W, H, FPS = v3.W, v3.H, v3.FPS

# ─────────────────────────────────────────────────────────────────────────────
# DRAFT wording, not approved. One product per genre; the price never varies.
#   opener  — genre words shown over the first 2 seconds (stronger genre cue)
#   tagline — weekday (short format) / weekend (leisurely format)
#   cta     — young (18–34) / older (35+) benefit; same price in both
# ─────────────────────────────────────────────────────────────────────────────
EXP2_VARIANTS = {
    "ad_thrill_gravecrest": dict(
        opener="ACTION · THRILLS",
        tagline=dict(weekday="Three rides in an hour.", weekend="A whole day of thrills."),
        cta=dict(young="Bring the crew · from €39", older="Skip the queues · from €39")),
    "ad_intel_curiosity": dict(
        opener="SCI-FI · OUTER SPACE",
        tagline=dict(weekday="Set up in five minutes.", weekend="A whole night under the stars."),
        cta=dict(young="Share the sky · €149", older="Precision optics · €149")),
    "ad_chame_stagecraft": dict(
        opener="COMEDY · BIG LAUGHS",
        tagline=dict(weekday="Shows under an hour.", weekend="A full night of comedy."),
        cta=dict(young="Group seats · Book now", older="Best seats in the house · Book now")),
    "ad_invest_caseroom": dict(
        opener="CRIME · MYSTERY",
        tagline=dict(weekday="Cases you can solve in one sitting.", weekend="Long reads for slow days."),
        cta=dict(young="Join the readers' club · €4.99", older="Collector's print edition · €4.99")),
}

# The age element may read as stereotyping, so it is swappable:
#   "cta"    — the age-specific call-to-action benefit above
#   "detail" — the product's normal CTA, and age changes only a neutral design
#              detail (the frame style below)
EXP2_AGE_ELEMENT = "cta"
EXP2_DETAIL = dict(young="rounded", older="square")

AGES = ("young", "older")
DAYS = ("weekday", "weekend")
DAYPARTS = ("day", "night")


def scene_light(img, daypart, t):
    """Whole-scene lighting: bright warm daylight, or a dark blue night with stars."""
    img = img.convert("RGBA")
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    if daypart == "day":
        d.rectangle([(0, 0), (W, H)], fill=(255, 236, 190, 46))
        d.ellipse([(W - 260, -120), (W + 60, 200)], fill=(255, 245, 210, 70))
    else:
        d.rectangle([(0, 0), (W, H)], fill=(8, 14, 46, 120))
        rnd = random.Random(11)
        for _ in range(60):
            x, y = rnd.randrange(W), rnd.randrange(0, H // 3)
            a = int(140 + 90 * math.sin(t * 2 + x))
            d.ellipse([(x - 1, y - 1), (x + 1, y + 1)], fill=(255, 255, 255, max(0, min(255, a))))
    return Image.alpha_composite(img, ov)


def detail_frame(img, style, acc):
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    box = [(18, 18), (W - 18, H - 18)]
    if style == "rounded":
        d.rounded_rectangle(box, radius=48, outline=(*acc, 200), width=5)
    else:
        d.rectangle(box, outline=(*acc, 200), width=5)
    return Image.alpha_composite(img.convert("RGBA"), ov)


def version_frames(product, age, day, daypart):
    """Frame function for one version of a product ad."""
    var = EXP2_VARIANTS[product]
    spec = dict(v3.SPECS[product], tagline=var["tagline"][day])
    spec["scene_light"] = lambda img, t: scene_light(img, daypart, t)
    if EXP2_AGE_ELEMENT == "cta":
        spec["cta"] = var["cta"][age]
    base = v3.product_ad(spec)
    acc = spec["acc"]

    def frame(fi, t):
        img = base(fi, t)
        if t < 2.0:  # genre opener: the genre's words over the first two seconds
            a = int(255 * min(1.0, (2.0 - t) / 0.4))
            img = v3.glow_text(img, var["opener"], W // 2, H // 2 + 75, v3.try_font(58),
                               (255, 255, 255, a), glow_color=acc, glow_r=18)
        if EXP2_AGE_ELEMENT == "detail":
            img = detail_frame(img, EXP2_DETAIL[age], acc)
        return img

    return frame


def versions():
    """(version_id, frame_fn, accent, badge, category) for all 32 versions."""
    out = []
    for product, _fn, acc, badge, category in v3.ADS:
        if product not in EXP2_VARIANTS:
            continue
        for age in AGES:
            for day in DAYS:
                for daypart in DAYPARTS:
                    out.append((f"{product}__{age}_{day}_{daypart}",
                                version_frames(product, age, day, daypart), acc, badge, category))
    return out


def write_stills(version_id, fn, out_dir, times=(1.0, 3.0, 7.5, 12.5)):
    """Preview frames without encoding a video."""
    os.makedirs(out_dir, exist_ok=True)
    for t in times:
        fn(int(t * FPS), t).convert("RGB").save(os.path.join(out_dir, f"{version_id}_t{t:04.1f}.png"))
    print(f"  stills → {out_dir}")


def update_library(path=LIBRARY):
    """Point each version whose final video exists at it and clear "placeholder"."""
    with open(path) as f:
        library = json.load(f)
    switched, waiting = [], []
    for ad in library["ads"]:
        if ad.get("source") != "exp2_dual_fit":
            continue
        final = ad.get("final_video_url")
        if final and os.path.exists(os.path.join(REPO, final.lstrip("/"))):
            if ad.get("placeholder") or ad["video_url"] != final:
                ad["video_url"], ad["placeholder"] = final, False
                switched.append(ad["id"])
        elif ad.get("placeholder"):
            waiting.append(ad["id"])
    with open(path, "w") as f:
        f.write(json.dumps(library, indent=2, ensure_ascii=False) + "\n")
    print(f"Library: {len(switched)} versions switched to their own video; "
          f"{len(waiting)} still placeholders.")
    return switched, waiting


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="+", metavar="VERSION_ID", help="render only these versions")
    ap.add_argument("--stills", metavar="DIR", help="write preview frames to DIR instead of videos")
    ap.add_argument("--list", action="store_true", help="print the 32 version IDs and exit")
    ap.add_argument("--update-library", action="store_true",
                    help="switch the library to rendered versions (no rendering)")
    args = ap.parse_args(argv)

    targets = {vid: (fn, acc, badge, cat) for vid, fn, acc, badge, cat in versions()}
    if args.list:
        print("\n".join(targets))
        return
    if args.update_library:
        update_library()
        return

    for vid in args.only or list(targets):
        if vid not in targets:
            print(f"  unknown version: {vid}, skipping")
            continue
        fn, acc, badge, cat = targets[vid]
        print(f"\n[{vid}]")
        if args.stills:
            write_stills(vid, fn, args.stills)
        else:
            v3.render_and_encode(lambda fi, t, _fn=fn: _fn(fi, t), vid,
                                 accent=acc, brand_char=badge, category=cat)
    if not args.stills:
        print("\nDone. Run with --update-library to switch the app to the rendered versions.")


if __name__ == "__main__":
    main()
