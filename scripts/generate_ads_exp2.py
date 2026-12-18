#!/usr/bin/env python3
"""
generate_ads_exp2.py — The Experiment 2 ads: 16 products × 8 profile versions.

Experiment 2 has its own ads (not the Experiment 1 set). Each catalogue row has
4 products; when a clip is opened, the platform picks a product in the
clip's row by how well its description and scenes match the clip's scene
(see scripts/exp2_match.py). Every product comes in 8
versions, one per profile key:

  age     young / older       → call-to-action benefit
  day     weekday / weekend   → headline (short vs. leisurely)
  daypart day / night         → one line on the end card (e.g. matinee vs. evening shows)

Only text differs between the 8 versions: the scene, product, art, music,
timing and price are the same, and the scene is always drawn by day, so the
explanation is the only thing a cell changes and the art carries no profile
cue. No version names age, days or time.

Each 15-second spot is laid out like a real video ad: an illustrated scene
with slow camera motion (the scene alone for the first second), then the
product with a headline card, and an end card with logo, price and call to
action. Version IDs are ad_x2_<product>__<age>_<day>_<daypart>, the IDs in
config/ad_library.json.

All wording below is a DRAFT, not approved.

Run (needs Pillow and ffmpeg):
    python scripts/generate_ads_exp2.py --list
    python scripts/generate_ads_exp2.py --only ad_x2_sailing__young_weekend_night --stills /tmp/previews
    python scripts/generate_ads_exp2.py                       # all 128 → static/ads/
    python scripts/generate_ads_exp2.py --update-library      # switch the library to the rendered videos
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFilter, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIBRARY = os.path.join(REPO, "config", "ad_library.json")
OUT_DIR = os.path.join(REPO, "static", "ads")
W, H, FPS, DURATION = 1280, 720, 20, 15
FRAMES = FPS * DURATION

AGES = ("young", "older")
DAYS = ("weekday", "weekend")
DAYPARTS = ("day", "night")

# Seconds of scene alone before the product and headline come in.
INTRO_SEC = 1.0

# Every version is drawn in daylight; daypart changes only the end-card line below.
SCENE_DAYPART = "day"

# Daypart line on the end card, (daytime, evening) per product (DRAFT).
WHEN = {
    "climbing": ("Trails that start at sunrise", "Camp under the stars"),
    "sailing": ("Morning departures", "Sunset departures"),
    "sports": ("Afternoon training sessions", "Evening training sessions"),
    "motorbike": ("Daytime test rides", "Evening test rides"),
    "vr": ("Worlds for a free afternoon", "Worlds for a late night"),
    "console": ("Quick play in the afternoon", "Late-night co-op"),
    "animation": ("Free daytime tutorials", "Late-night live tutorials"),
    "planetarium": ("Afternoon shows", "Late shows"),
    "resort": ("Sunny days by the pool", "Evening shows for kids"),
    "toys": ("Daytime play", "Bedtime stories included"),
    "theatre": ("Matinee performances", "Evening performances"),
    "podcast": ("New episodes every morning", "New episodes every night"),
    "classic_car": ("Daytime hire", "Evening hire"),
    "newspaper": ("Morning edition", "Evening edition"),
    "storybooks": ("Read-along mornings", "Bedtime stories"),
    "vintage_clothing": ("Daytime fittings", "Late-night shopping"),
}

# ─────────────────────────────────────────────────────────────────────────────
# DRAFT products — wording not approved. One block per product:
#   brand, row, price (fixed across versions), description and scenes (the
#   texts the embedding match uses, see scripts/exp2_match.py), headline
#   weekday/weekend, cta young/older, colours, scene and product drawing.
# ─────────────────────────────────────────────────────────────────────────────
PRODUCTS = {
    # Action & Thrills
    "climbing": dict(brand="CRAGWELL", what="outdoor and climbing gear", row="thrill_seeker", price="from €79",
        description="outdoor and climbing gear: ropes, boots and tents for climbing, hiking and camping in the wild",
        scenes=["people hiking through mountains and forests", "a climber scaling a steep rock face", "a camp in the wilderness with tents and a fire", "explorers crossing rough, wild terrain"],
        headline=dict(weekday="Gear up in minutes.", weekend="Built for a whole weekend outdoors."),
        cta=dict(young="Gear up with friends", older="Built to last"),
        acc=(236, 112, 44), scene="mountains", art="backpack"),
    "sailing": dict(brand="CAPSTAN VOYAGES", what="tall-ship sailing trips", row="thrill_seeker", price="from €299",
        description="sailing trips on a traditional tall ship along wild coasts, going ashore at hidden coves and sea caves",
        scenes=["a tall ship anchored off a rocky coast", "a crew rowing ashore to a hidden cove as the tide comes in", "explorers with lanterns inside a sea cave", "an old chart and a sea chest in the captain's cabin"],
        headline=dict(weekday="A short voyage to hidden coves.", weekend="A whole weekend chasing the tide."),
        cta=dict(young="Crew up with friends", older="Private cabins on board"),
        acc=(30, 140, 210), scene="cove", art="sailboat"),
    "sports": dict(brand="KESTRA SPORTS", what="sports equipment", row="thrill_seeker", price="from €49",
        description="sports equipment for children and adults, from baseball gloves and bats to bikes and training gear",
        scenes=["a child trying on a brand-new baseball glove", "a parent and child playing catch outside their house", "a cyclist setting off on a bike ride", "a baseball game in a crowded stadium"],
        headline=dict(weekday="Quick practice, real progress.", weekend="Game day, all day."),
        cta=dict(young="Train with your team", older="Pro-grade gear"),
        acc=(214, 48, 48), scene="ballpark", art="baseball"),
    "motorbike": dict(brand="TORVANO", what="motorbikes", row="thrill_seeker", price="from €6,990",
        description="motorbikes for fast rides on open roads and through city streets",
        scenes=["a rider speeding down an open road on a motorbike", "a fast chase through city streets", "a long road trip along a highway", "a motorcycle weaving through traffic"],
        headline=dict(weekday="Beat the traffic.", weekend="Ride the long way round."),
        cta=dict(young="Ride together", older="Comfort on every ride"),
        acc=(240, 170, 20), scene="road", art="motorbike"),
    # Sci-Fi & Fantasy
    "vr": dict(brand="ORBYX VR", what="VR headset", row="intellectual_explorer", price="€399",
        description="a virtual reality headset that lets you step into fantasy and science-fiction worlds",
        scenes=["a person exploring an imaginary virtual world", "a futuristic city full of advanced technology", "a hero stepping into a strange fantasy realm", "people wearing headsets in a high-tech lab"],
        headline=dict(weekday="Another world in five minutes.", weekend="Get lost in new worlds all weekend."),
        cta=dict(young="Play together", older="Crystal-clear immersion"),
        acc=(140, 90, 255), scene="portal", art="headset"),
    "console": dict(brand="KORVEX", what="games console", row="intellectual_explorer", price="€449",
        description="a games console for science-fiction adventures: build machines, pilot giant robots and play as a team",
        scenes=["friends in a cluttered workshop cheering as a giant robot powers up", "a team counting down to switch on a huge glowing machine", "a player exploring the halls of an enormous machine", "robots and soldiers in a futuristic battle"],
        headline=dict(weekday="Jump in for a quick quest.", weekend="Epic quests, all weekend long."),
        cta=dict(young="Play with friends", older="Stunning 4K worlds"),
        acc=(0, 200, 230), scene="machine_hall", art="console"),
    "animation": dict(brand="FRAMEFOLK", what="3D animation software", row="intellectual_explorer", price="€19 a month",
        description="3D animation software for making your own animated films, from characters and creatures to whole fantasy worlds",
        scenes=["an artist drawing characters and creatures", "a dragon flying over a fantasy landscape", "a team making a film in a creative studio", "a magical world full of imaginary creatures"],
        headline=dict(weekday="Render a scene in minutes.", weekend="Build a whole world, frame by frame."),
        cta=dict(young="Create with your crew", older="Studio-grade tools"),
        acc=(60, 210, 140), scene="fantasy_hills", art="laptop"),
    "planetarium": dict(brand="SKYVAULT PLANETARIUM", what="planetarium tickets", row="intellectual_explorer", price="€14",
        description="planetarium shows about space, the planets and the science of the weather",
        scenes=["stars, planets and galaxies seen from space", "astronauts and a spacecraft in orbit", "scientists studying the sky through a telescope", "a lesson about the solar system and the weather"],
        headline=dict(weekday="A one-hour trip through space.", weekend="A whole evening among the stars."),
        cta=dict(young="Bring your friends", older="Reserved seating"),
        acc=(70, 120, 240), scene="observatory", art="planet"),
    # Comedy & Family
    "resort": dict(brand="BRIGHTSANDS", what="family holiday resort", row="content_chameleon", price="from €89 a night",
        description="a family holiday resort by the sea, with pools, games and a kids' club",
        scenes=["a family relaxing on a sunny beach", "children playing in a swimming pool", "a holiday hotel with games and entertainment", "parents and kids having fun on vacation"],
        headline=dict(weekday="A short break by the sea.", weekend="Long sunny days for the whole family."),
        cta=dict(young="Fun for the whole crew", older="Relax in comfort"),
        acc=(250, 150, 40), scene="beach", art="umbrella"),
    "toys": dict(brand="TUMBLEBUN", what="children's toys", row="content_chameleon", price="from €19",
        description="toys, cuddly animals and games for children and the whole family",
        scenes=["children playing with toys at home", "a cuddly animal and its friends having fun", "a family playing games together", "kids laughing in a playroom"],
        headline=dict(weekday="Ten minutes of giggles.", weekend="Hours of play together."),
        cta=dict(young="Play together", older="Made to last"),
        acc=(250, 90, 140), scene="playroom", art="plush"),
    "theatre": dict(brand="FOOTLIGHT ROW", what="theatre and comedy tickets", row="content_chameleon", price="from €25",
        description="tickets for stage comedies, musicals and plays",
        scenes=["actors performing on a stage in front of an audience", "a comedy scene that makes the audience laugh", "singers and dancers in a musical", "a fast-talking duo trading jokes and wisecracks"],
        headline=dict(weekday="One hour of non-stop laughs.", weekend="A whole night of comedy."),
        cta=dict(young="Group seats", older="Best seats in the house"),
        acc=(220, 40, 60), scene="stage", art="tickets"),
    "storybooks": dict(brand="TALEWHISTLE", what="children's storybooks", row="content_chameleon", price="from €9",
        description="illustrated storybooks for children: fairy tales, folk stories and animal adventures to read together",
        scenes=["a parent reading a fairy tale to a child at bedtime", "a giant beanstalk growing up into the clouds", "a piper leading a line of children through a village", "rabbits and woodland animals playing in a sunny meadow"],
        headline=dict(weekday="A story before bedtime.", weekend="A whole weekend of fairy tales."),
        cta=dict(young="Read it together", older="Classic tales, beautifully bound"),
        acc=(120, 170, 60), scene="storybook", art="book"),
    # Crime & Drama
    "podcast": dict(brand="NIGHT MILES", what="true-crime podcast", row="investigative_viewer", price="€4.99 a month",
        description="a true-crime podcast for long drives and late nights: real stories of strangers, chance meetings and deception",
        scenes=["a driver listening to a story on a lonely highway at night", "two strangers talking at a roadside diner counter", "a hitchhiker climbing into a passing car", "a detective piecing a case together"],
        headline=dict(weekday="One case per commute.", weekend="A whole case for the long drive."),
        cta=dict(young="Listen with friends", older="Ad-free episodes"),
        acc=(200, 50, 50), scene="diner", art="phone_audio"),
    "classic_car": dict(brand="CHROMELINE CLASSICS", what="classic car hire", row="investigative_viewer", price="from €89 a day",
        description="classic car hire: vintage cars for road trips and city drives",
        scenes=["a vintage car driving along a long road", "an elegant old car parked on a city street", "a road trip in an open-top car", "a car chase through town"],
        headline=dict(weekday="Make the commute a classic.", weekend="Take the long road."),
        cta=dict(young="Road trip with friends", older="Chauffeur-ready classics"),
        acc=(200, 150, 60), scene="highway", art="car"),
    "newspaper": dict(brand="THE INKWRIGHT", what="newspaper subscription", row="investigative_viewer", price="€9.99 a month",
        description="a newspaper subscription with investigative journalism that follows the money and exposes wrongdoing",
        scenes=["a reporter chasing a big story in a newsroom", "a headline on the front page of a newspaper", "journalists exposing a crime", "people reading the news over breakfast"],
        headline=dict(weekday="The day's stories in ten minutes.", weekend="Long reads for slow mornings."),
        cta=dict(young="Join the readers' club", older="Print and digital"),
        acc=(180, 160, 120), scene="skyline", art="newspaper"),
    "vintage_clothing": dict(brand="MARLOWE & STONE", what="vintage-style clothing", row="investigative_viewer", price="from €59",
        description="vintage-style clothing from the 1940s and 1950s: sharp suits, hats and trench coats for city offices, late-night diners and rainy streets",
        scenes=["men in suits and hats talking tensely in an office", "a man in a hat and coat sitting at a diner counter", "a man in a trench coat on a city street corner", "well-dressed people in a black-and-white 1940s city"],
        headline=dict(weekday="Sharp from nine to five.", weekend="Dressed for a night out."),
        cta=dict(young="Style it with friends", older="Tailored to fit"),
        acc=(150, 110, 70), scene="rain_street", art="fedora"),
}


# ─────────────────────────────────────────────────────────────────────────────
# Drawing helpers
# ─────────────────────────────────────────────────────────────────────────────

_FONT_CACHE: dict = {}


def font(size, weight="bold"):
    """Avenir Next (fallback Helvetica). weight: heavy | bold | demi | medium | regular."""
    key = (size, weight)
    if key not in _FONT_CACHE:
        idx = {"heavy": 8, "bold": 0, "demi": 2, "medium": 5, "regular": 7}[weight]
        for path, i in (("/System/Library/Fonts/Avenir Next.ttc", idx),
                        ("/System/Library/Fonts/Helvetica.ttc", 1 if weight in ("heavy", "bold", "demi") else 0)):
            try:
                _FONT_CACHE[key] = ImageFont.truetype(path, size, index=i)
                break
            except OSError:
                continue
        else:
            _FONT_CACHE[key] = ImageFont.load_default()
    return _FONT_CACHE[key]


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def shade(c, f):
    return tuple(max(0, min(255, int(v * f))) for v in c)


def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def vgrad(w, h, top, bottom):
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):
        d.line([(0, y), (w, y)], fill=mix(top, bottom, y / max(1, h - 1)))
    return img


def sky(w, h, daypart, warm=False):
    """Sky with sun by day, moon and stars by night."""
    if daypart == "day":
        img = vgrad(w, h, (96, 160, 230), (238, 214, 170) if warm else (200, 228, 250))
        d = ImageDraw.Draw(img, "RGBA")
        cx, cy = int(w * 0.8), int(h * 0.18)
        for r, a in ((150, 40), (95, 70), (60, 255)):
            d.ellipse([(cx - r, cy - r), (cx + r, cy + r)], fill=(255, 244, 200, a))
        for k in range(5):
            x, y = int(w * (0.1 + 0.18 * k)), int(h * (0.12 + 0.05 * (k % 2)))
            for dx, rr in ((0, 34), (36, 44), (78, 30)):
                d.ellipse([(x + dx - rr, y - rr // 2), (x + dx + rr, y + rr // 2 + 8)], fill=(255, 255, 255, 170))
    else:
        img = vgrad(w, h, (10, 14, 40), (52, 40, 90) if warm else (28, 40, 78))
        d = ImageDraw.Draw(img, "RGBA")
        rnd = random.Random(5)
        for _ in range(160):
            x, y = rnd.randrange(w), rnd.randrange(int(h * 0.6))
            s = rnd.choice((1, 1, 1, 2))
            d.ellipse([(x, y), (x + s, y + s)], fill=(255, 255, 255, rnd.randrange(120, 255)))
        cx, cy = int(w * 0.8), int(h * 0.16)
        for r, a in ((110, 30), (70, 50), (44, 255)):
            d.ellipse([(cx - r, cy - r), (cx + r, cy + r)], fill=(240, 240, 225, a))
        d.ellipse([(cx - 18, cy - 50), (cx + 66, cy + 34)], fill=(*mix((10, 14, 40), (28, 40, 78), 0.2), 255))
    return img


def ridge(d, w, h, base_y, amp, col, seed, step=40):
    rnd = random.Random(seed)
    pts, x = [(0, h)], 0
    while x <= w + step:
        pts.append((x, base_y - rnd.random() * amp))
        x += step
    pts.append((w, h))
    d.polygon(pts, fill=col)


def lit(col, daypart, night=0.38):
    """Darken a scene colour at night."""
    return col if daypart == "day" else mix(shade(col, night), (20, 26, 60), 0.35)


def window_lights(d, x0, y0, x1, y1, daypart, seed, col=(255, 214, 120)):
    if daypart != "night":
        return
    rnd = random.Random(seed)
    for y in range(y0 + 10, y1 - 10, 22):
        for x in range(x0 + 8, x1 - 8, 18):
            if rnd.random() < 0.45:
                d.rectangle([(x, y), (x + 8, y + 10)], fill=col)


# ── scenes: each returns an RGB image of size (w, h) for the daypart ─────────

def scene_mountains(w, h, dp, acc):
    img = sky(w, h, dp); d = ImageDraw.Draw(img, "RGBA")
    ridge(d, w, h, h * 0.55, 160, lit((120, 140, 170), dp), 1, 90)
    ridge(d, w, h, h * 0.66, 120, lit((80, 110, 100), dp), 2, 60)
    for k in range(40):
        x = (k * 37) % w; y = h * 0.78 + (k % 5) * 12
        d.polygon([(x, y - 70), (x - 22, y), (x + 22, y)], fill=lit((30, 80, 50), dp))
    ridge(d, w, h, h * 0.86, 30, lit((50, 70, 40), dp), 3, 30)
    return img


def scene_sea(w, h, dp, acc):
    img = sky(w, h, dp, warm=True); d = ImageDraw.Draw(img, "RGBA")
    horizon = int(h * 0.58)
    sea = vgrad(w, h - horizon, lit((40, 120, 180), dp), lit((10, 60, 110), dp))
    img.paste(sea, (0, horizon)); d = ImageDraw.Draw(img, "RGBA")
    ridge(d, w, horizon + 4, horizon - 10, 40, lit((70, 110, 80), dp), 4, 70)
    for y in range(horizon + 14, h, 18):
        for x in range((y * 7) % 60, w, 90):
            d.line([(x, y), (x + 40, y)], fill=(255, 255, 255, 50 if dp == "day" else 25), width=2)
    if dp == "night":
        d.rectangle([(int(w * 0.78), horizon), (int(w * 0.82), h)], fill=(240, 240, 220, 35))
    return img


def scene_stadium(w, h, dp, acc):
    img = sky(w, h, dp); d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([(0, int(h * 0.5)), (w, int(h * 0.68))], fill=lit((70, 70, 80), dp))
    for x in range(0, w, 14):
        for y in range(int(h * 0.52), int(h * 0.66), 12):
            d.ellipse([(x, y), (x + 6, y + 6)], fill=(*lit(random.Random(x * y).choice([(200, 60, 60), (220, 220, 230), (60, 90, 200)]), dp), 180))
    field = vgrad(w, h - int(h * 0.68), lit((60, 150, 70), dp), lit((40, 110, 50), dp))
    img.paste(field, (0, int(h * 0.68))); d = ImageDraw.Draw(img, "RGBA")
    for x in (int(w * 0.12), int(w * 0.88)):
        d.rectangle([(x - 5, int(h * 0.18)), (x + 5, int(h * 0.5))], fill=lit((90, 90, 100), dp))
        lamp = (255, 255, 230, 255 if dp == "night" else 140)
        d.rectangle([(x - 40, int(h * 0.13)), (x + 40, int(h * 0.19))], fill=lamp)
        if dp == "night":
            d.polygon([(x - 40, int(h * 0.19)), (x + 40, int(h * 0.19)), (x + 260, h), (x - 260, h)], fill=(255, 255, 220, 30))
    return img


def scene_road(w, h, dp, acc):
    img = sky(w, h, dp, warm=True); d = ImageDraw.Draw(img, "RGBA")
    ridge(d, w, h, h * 0.6, 120, lit((150, 120, 90), dp), 6, 80)
    ridge(d, w, h, h * 0.7, 50, lit((110, 140, 80), dp), 7, 50)
    d.polygon([(int(w * 0.45), int(h * 0.66)), (int(w * 0.55), int(h * 0.66)), (int(w * 0.95), h), (int(w * 0.05), h)],
              fill=lit((60, 60, 66), dp))
    for k in range(8):
        y0 = int(h * 0.68 + k * k * 4.2); y1 = y0 + 6 + k * 2
        d.rectangle([(w // 2 - 2 - k, y0), (w // 2 + 2 + k, y1)], fill=(240, 220, 120, 220))
    return img


def scene_portal(w, h, dp, acc):
    base = (20, 10, 50) if dp == "night" else (120, 140, 220)
    img = sky(w, h, dp); d = ImageDraw.Draw(img, "RGBA")
    d.ellipse([(int(w * 0.65), int(h * 0.08)), (int(w * 0.9), int(h * 0.42))], fill=(*mix(acc, (255, 200, 150), 0.4), 220))
    d.ellipse([(int(w * 0.1), int(h * 0.2)), (int(w * 0.17), int(h * 0.32))], fill=(200, 220, 255, 200))
    hy = int(h * 0.62)
    d.rectangle([(0, hy), (w, h)], fill=(*shade(base, 0.5), 255))
    for k in range(-12, 13):
        d.line([(w // 2 + k * 40, hy), (w // 2 + k * 160, h)], fill=(*acc, 120), width=2)
    for k in range(8):
        y = hy + int((k / 8) ** 2 * (h - hy))
        d.line([(0, y), (w, y)], fill=(*acc, 120), width=2)
    return img


def scene_neon_city(w, h, dp, acc):
    img = sky(w, h, dp); d = ImageDraw.Draw(img, "RGBA")
    rnd = random.Random(12)
    x = 0
    while x < w:
        bw, bh = rnd.randrange(60, 130), rnd.randrange(150, 380)
        col = lit((90, 100, 130), dp)
        d.rectangle([(x, h * 0.75 - bh), (x + bw, h)], fill=col)
        window_lights(d, x, int(h * 0.75 - bh), x + bw, int(h * 0.75), dp, x, col=(*acc, 255))
        if rnd.random() < 0.4:
            d.rectangle([(x + 10, h * 0.75 - bh + 20), (x + bw - 10, h * 0.75 - bh + 34)],
                        fill=(*acc, 255 if dp == "night" else 160))
        x += bw + 6
    d.rectangle([(0, int(h * 0.75)), (w, h)], fill=lit((40, 40, 50), dp))
    return img


def scene_fantasy_hills(w, h, dp, acc):
    img = sky(w, h, dp); d = ImageDraw.Draw(img, "RGBA")
    ridge(d, w, h, h * 0.6, 120, lit((110, 160, 140), dp), 21, 100)
    cx = int(w * 0.22)
    d.polygon([(cx - 60, int(h * 0.62)), (cx + 60, int(h * 0.62)), (cx + 40, int(h * 0.35)), (cx - 40, int(h * 0.35))], fill=lit((150, 150, 170), dp))
    for dx in (-40, 0, 40):
        d.polygon([(cx + dx - 18, int(h * 0.35)), (cx + dx + 18, int(h * 0.35)), (cx + dx, int(h * 0.24))], fill=lit((120, 60, 80), dp))
    window_lights(d, cx - 30, int(h * 0.4), cx + 30, int(h * 0.58), dp, 2)
    ridge(d, w, h, h * 0.75, 60, lit((70, 130, 80), dp), 22, 60)
    # a dragon silhouette over the hills
    dx, dy = int(w * 0.62), int(h * 0.3)
    dcol = (*lit((60, 50, 70), dp, 0.6), 230)
    d.polygon([(dx - 90, dy), (dx, dy - 60), (dx + 10, dy), (dx + 110, dy - 55), (dx + 30, dy + 20), (dx - 20, dy + 20)], fill=dcol)
    d.line([(dx - 20, dy + 15), (dx - 120, dy + 40)], fill=dcol, width=8)
    return img


def scene_observatory(w, h, dp, acc):
    img = sky(w, h, dp); d = ImageDraw.Draw(img, "RGBA")
    ridge(d, w, h, h * 0.72, 40, lit((70, 90, 80), dp), 31, 60)
    cx, base = int(w * 0.25), int(h * 0.72)
    d.rectangle([(cx - 120, base - 90), (cx + 120, base + 10)], fill=lit((200, 200, 205), dp))
    d.pieslice([(cx - 130, base - 220), (cx + 130, base + 40)], 180, 360, fill=lit((230, 230, 235), dp))
    d.rectangle([(cx - 14, base - 220), (cx + 14, base - 100)], fill=lit((60, 60, 70), dp))
    window_lights(d, cx - 110, base - 80, cx + 110, base, dp, 3)
    return img


def scene_beach(w, h, dp, acc):
    img = sky(w, h, dp, warm=True); d = ImageDraw.Draw(img, "RGBA")
    horizon = int(h * 0.55)
    img.paste(vgrad(w, int(h * 0.15), lit((60, 170, 200), dp), lit((90, 200, 210), dp)), (0, horizon))
    img.paste(vgrad(w, h - int(h * 0.7), lit((240, 214, 160), dp), lit((220, 190, 130), dp)), (0, int(h * 0.7)))
    d = ImageDraw.Draw(img, "RGBA")
    for px in (int(w * 0.08), int(w * 0.9)):
        d.line([(px, int(h * 0.82)), (px + 30, int(h * 0.42))], fill=lit((110, 80, 50), dp), width=14)
        for a in range(0, 360, 50):
            ex = px + 30 + int(110 * math.cos(math.radians(a)))
            ey = int(h * 0.42) + int(50 * math.sin(math.radians(a)))
            d.line([(px + 30, int(h * 0.42)), (ex, ey)], fill=lit((40, 140, 60), dp), width=12)
    if dp == "night":
        for k in range(12):
            x = int(w * 0.25) + k * 60
            d.ellipse([(x, int(h * 0.62)), (x + 10, int(h * 0.62) + 10)], fill=(255, 210, 120, 220))
    return img


def scene_playroom(w, h, dp, acc):
    wall = (250, 236, 220) if dp == "day" else (70, 60, 90)
    img = vgrad(w, h, wall, shade(wall, 0.9)); d = ImageDraw.Draw(img, "RGBA")
    wx0, wy0 = int(w * 0.62), int(h * 0.12)
    img.paste(sky(300, 200, dp), (wx0, wy0)); d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([(wx0, wy0), (wx0 + 300, wy0 + 200)], outline=(255, 255, 255), width=10)
    d.line([(wx0 + 150, wy0), (wx0 + 150, wy0 + 200)], fill=(255, 255, 255), width=8)
    d.rectangle([(0, int(h * 0.72)), (w, h)], fill=lit((200, 150, 110), dp, 0.6))
    for k, c in enumerate([(250, 90, 90), (90, 160, 250), (250, 200, 60), (110, 200, 120)]):
        x, y = int(w * 0.08) + k * 70, int(h * 0.12) + (k % 2) * 30
        d.ellipse([(x, y), (x + 54, y + 66)], fill=(*lit(c, dp, 0.7), 255))
        d.line([(x + 27, y + 66), (x + 27, y + 150)], fill=(120, 120, 120, 200), width=2)
    if dp == "night":
        d.ellipse([(int(w * 0.4), int(h * 0.05)), (int(w * 0.5), int(h * 0.22))], fill=(255, 220, 140, 120))
    return img


def scene_stage(w, h, dp, acc):
    img = vgrad(w, h, (30, 10, 14), (60, 16, 20)); d = ImageDraw.Draw(img, "RGBA")
    for x in range(0, w, 48):
        d.rectangle([(x, 0), (x + 30, int(h * 0.7))], fill=(*shade(acc, 0.6), 255))
        d.rectangle([(x + 30, 0), (x + 48, int(h * 0.7))], fill=(*shade(acc, 0.4), 255))
    d.rectangle([(0, 0), (w, 60)], fill=(*shade(acc, 0.35), 255))
    # painted backdrop between the curtains: a sun by day, a moon and stars by night
    bx0, bx1 = int(w * 0.3), int(w * 0.7)
    d.rectangle([(bx0, 60), (bx1, int(h * 0.7))], fill=(150, 200, 240) if dp == "day" else (20, 24, 60))
    if dp == "day":
        d.ellipse([(int(w * 0.44), 110), (int(w * 0.56), 230)], fill=(255, 220, 90))
    else:
        d.ellipse([(int(w * 0.45), 110), (int(w * 0.55), 210)], fill=(240, 240, 220))
        for k in range(30):
            x = bx0 + (k * 97) % (bx1 - bx0); y = 80 + (k * 53) % int(h * 0.5)
            d.ellipse([(x, y), (x + 3, y + 3)], fill=(255, 255, 255))
    d.rectangle([(0, int(h * 0.7)), (w, h)], fill=(90, 60, 40))
    beam = 70 if dp == "night" else 45
    d.polygon([(int(w * 0.5) - 40, 0), (int(w * 0.5) + 40, 0), (int(w * 0.5) + 260, h), (int(w * 0.5) - 260, h)], fill=(255, 240, 200, beam))
    for x in range(20, w, 52):  # audience heads
        d.ellipse([(x, h - 50), (x + 40, h + 10)], fill=(15, 10, 10, 255))
    if dp == "day":  # matinee: house lights up
        d.rectangle([(0, 0), (w, h)], fill=(255, 230, 190, 40))
    return img


def scene_rain_street(w, h, dp, acc):
    img = sky(w, h, dp); d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([(0, 0), (w, h)], fill=(90, 90, 100, 90) if dp == "day" else (0, 0, 0, 40))
    rnd = random.Random(41); x = 0
    while x < w:
        bw, bh = rnd.randrange(90, 170), rnd.randrange(220, 420)
        col = lit((70, 70, 80), dp, 0.5)
        d.rectangle([(x, h * 0.78 - bh), (x + bw, h)], fill=col)
        window_lights(d, x, int(h * 0.78 - bh), x + bw, int(h * 0.78), dp, x)
        x += bw + 10
    d.rectangle([(0, int(h * 0.78)), (w, h)], fill=lit((50, 50, 58), dp, 0.6))
    lx = int(w * 0.85)
    d.rectangle([(lx, int(h * 0.3)), (lx + 8, int(h * 0.78))], fill=(40, 40, 45))
    if dp == "night":
        d.polygon([(lx - 10, int(h * 0.3)), (lx + 18, int(h * 0.3)), (lx + 140, int(h * 0.78)), (lx - 120, int(h * 0.78))], fill=(255, 220, 150, 45))
    for k in range(220):
        rx, ry = rnd.randrange(w), rnd.randrange(h)
        d.line([(rx, ry), (rx - 6, ry + 22)], fill=(200, 210, 230, 70), width=1)
    return img


def scene_highway(w, h, dp, acc):
    img = sky(w, h, dp, warm=True); d = ImageDraw.Draw(img, "RGBA")
    ridge(d, w, h, h * 0.62, 80, lit((170, 120, 90), dp), 51, 120)
    d.rectangle([(0, int(h * 0.66)), (w, h)], fill=lit((190, 160, 110), dp))
    d.polygon([(0, int(h * 0.84)), (w, int(h * 0.74)), (w, int(h * 0.82)), (0, h)], fill=lit((60, 60, 66), dp))
    for k in range(10):
        x = k * 140
        y = int(h * 0.84 - (x / w) * h * 0.1 + h * 0.04)
        d.line([(x, y), (x + 60, y - 6)], fill=(240, 220, 120, 220), width=4)
    for k, x in enumerate(range(60, w, 220)):
        d.line([(x, int(h * 0.66)), (x, int(h * 0.5))], fill=lit((80, 60, 50), dp), width=4)
    return img


def scene_skyline(w, h, dp, acc):
    img = sky(w, h, dp); d = ImageDraw.Draw(img, "RGBA")
    rnd = random.Random(61); x = 0
    while x < w:
        bw, bh = rnd.randrange(50, 120), rnd.randrange(160, 420)
        col = lit((110, 115, 130), dp, 0.45)
        d.rectangle([(x, h * 0.8 - bh), (x + bw, h)], fill=col)
        if rnd.random() < 0.3:
            d.polygon([(x, h * 0.8 - bh), (x + bw // 2, h * 0.8 - bh - 40), (x + bw, h * 0.8 - bh)], fill=col)
        window_lights(d, x, int(h * 0.8 - bh), x + bw, int(h * 0.8), dp, x)
        x += bw + 4
    d.rectangle([(0, int(h * 0.8)), (w, h)], fill=lit((70, 70, 78), dp, 0.5))
    return img


def scene_cove(w, h, dp, acc):
    """A rocky cove with a sea-cave mouth and a tall ship at anchor."""
    img = sky(w, h, dp, warm=True); d = ImageDraw.Draw(img, "RGBA")
    horizon = int(h * 0.56)
    sea = vgrad(w, h - horizon, lit((40, 120, 170), dp), lit((12, 60, 100), dp))
    img.paste(sea, (0, horizon)); d = ImageDraw.Draw(img, "RGBA")
    # tall ship on the horizon: hull, three masts, square sails
    sx, sy = int(w * 0.62), horizon + 8
    d.polygon([(sx - 120, sy - 20), (sx + 120, sy - 20), (sx + 95, sy + 12), (sx - 95, sy + 12)], fill=lit((70, 45, 30), dp))
    for k, mx in enumerate((sx - 70, sx, sx + 70)):
        top = sy - 200 + abs(k - 1) * 30
        d.line([(mx, sy - 20), (mx, top)], fill=lit((60, 40, 30), dp), width=5)
        for j in range(3):
            y0 = top + 18 + j * 52
            d.polygon([(mx - 40 + j * 3, y0), (mx + 40 - j * 3, y0), (mx + 34, y0 + 40), (mx - 34, y0 + 40)],
                      fill=lit((240, 232, 210), dp))
    # cliffs left and right, with a dark cave mouth in the left cliff
    rock, rock2 = lit((120, 100, 85), dp), lit((90, 75, 65), dp)
    d.polygon([(0, int(h * 0.12)), (int(w * 0.16), int(h * 0.2)), (int(w * 0.3), int(h * 0.42)), (int(w * 0.38), h), (0, h)], fill=rock)
    d.polygon([(0, int(h * 0.3)), (int(w * 0.22), int(h * 0.44)), (int(w * 0.3), h), (0, h)], fill=rock2)
    d.ellipse([(int(w * 0.04), int(h * 0.3)), (int(w * 0.2), int(h * 0.6))], fill=(18, 16, 20, 255))
    d.polygon([(w, int(h * 0.26)), (int(w * 0.86), int(h * 0.34)), (int(w * 0.8), int(h * 0.6)), (int(w * 0.78), h), (w, h)], fill=rock)
    # sandy beach in the cove and the tide line
    d.polygon([(int(w * 0.28), h), (int(w * 0.4), int(h * 0.8)), (int(w * 0.7), int(h * 0.78)), (int(w * 0.82), h)], fill=lit((225, 200, 150), dp))
    d.line([(int(w * 0.38), int(h * 0.81)), (int(w * 0.72), int(h * 0.79))], fill=(255, 255, 255, 120), width=4)
    # rowing boat drawn up on the sand, and a lantern glow in the cave at night
    d.polygon([(int(w * 0.5), int(h * 0.86)), (int(w * 0.62), int(h * 0.86)), (int(w * 0.6), int(h * 0.9)), (int(w * 0.52), int(h * 0.9))], fill=lit((110, 70, 40), dp))
    if dp == "night":
        cx, cy = int(w * 0.12), int(h * 0.5)
        for r, a in ((70, 30), (40, 60), (12, 255)):
            d.ellipse([(cx - r, cy - r), (cx + r, cy + r)], fill=(255, 200, 110, a))
    for y in range(horizon + 14, int(h * 0.78), 18):
        for x in range(int(w * 0.36) + (y * 7) % 60, int(w * 0.8), 90):
            d.line([(x, y), (x + 36, y)], fill=(255, 255, 255, 50 if dp == "day" else 25), width=2)
    return img


def scene_ballpark(w, h, dp, acc):
    """A ball field in a neighbourhood park, houses behind, a bike against the fence."""
    img = sky(w, h, dp); d = ImageDraw.Draw(img, "RGBA")
    # houses along the back of the park
    rnd = random.Random(23); x = -20
    while x < w:
        bw, bh = rnd.randrange(110, 170), rnd.randrange(80, 120)
        base = int(h * 0.52)
        wall = lit(rnd.choice([(230, 210, 180), (200, 170, 150), (210, 220, 230)]), dp)
        d.rectangle([(x, base - bh), (x + bw, base)], fill=wall)
        d.polygon([(x - 8, base - bh), (x + bw // 2, base - bh - 50), (x + bw + 8, base - bh)], fill=lit((150, 70, 60), dp))
        window_lights(d, x, base - bh, x + bw, base, dp, x)
        x += bw + 30
    for tx in range(40, w, 170):  # trees
        d.ellipse([(tx - 50, int(h * 0.36)), (tx + 50, int(h * 0.54))], fill=lit((60, 120, 60), dp))
    field = vgrad(w, h - int(h * 0.54), lit((90, 170, 80), dp), lit((60, 130, 55), dp))
    img.paste(field, (0, int(h * 0.54))); d = ImageDraw.Draw(img, "RGBA")
    # infield diamond with bases
    cx, cy = int(w * 0.5), int(h * 0.8)
    dia = [(cx, cy - 130), (cx + 240, cy), (cx, cy + 130), (cx - 240, cy)]
    d.polygon(dia, fill=lit((200, 150, 100), dp))
    d.polygon([(cx, cy - 90), (cx + 165, cy), (cx, cy + 90), (cx - 165, cy)], fill=lit((80, 160, 75), dp))
    for bx, by in dia:
        d.rectangle([(bx - 10, by - 7), (bx + 10, by + 7)], fill=(250, 250, 250, 255))
    # chain-link fence
    fy0, fy1 = int(h * 0.5), int(h * 0.6)
    for fx in range(0, w, 16):
        d.line([(fx, fy0), (fx + 10, fy1)], fill=(180, 180, 190, 90), width=1)
        d.line([(fx + 10, fy0), (fx, fy1)], fill=(180, 180, 190, 90), width=1)
    d.line([(0, fy0), (w, fy0)], fill=lit((150, 150, 160), dp), width=4)
    # bicycle leaning on the fence
    bx, by = int(w * 0.14), int(h * 0.6)
    col = (*lit(acc, dp), 255)
    for wx in (bx - 45, bx + 45):
        d.ellipse([(wx - 34, by - 34), (wx + 34, by + 34)], outline=(30, 30, 34, 255), width=6)
    d.line([(bx - 45, by), (bx - 5, by - 40), (bx + 30, by - 40), (bx + 45, by)], fill=col, width=7)
    d.line([(bx - 5, by - 40), (bx + 5, by), (bx - 45, by)], fill=col, width=7)
    d.line([(bx + 30, by - 40), (bx + 36, by - 58)], fill=(30, 30, 34, 255), width=5)
    if dp == "night":
        for lx in (int(w * 0.08), int(w * 0.92)):
            d.rectangle([(lx - 4, int(h * 0.2)), (lx + 4, int(h * 0.55))], fill=(70, 70, 80))
            d.polygon([(lx - 30, int(h * 0.2)), (lx + 30, int(h * 0.2)), (lx + 220, h), (lx - 220, h)], fill=(255, 255, 220, 28))
    return img


def scene_machine_hall(w, h, dp, acc):
    """A dark machine hall: pipes, cables, gantries and a giant glowing ring."""
    top, bottom = ((50, 56, 70), (24, 26, 34)) if dp == "day" else ((14, 14, 24), (6, 6, 12))
    img = vgrad(w, h, top, bottom); d = ImageDraw.Draw(img, "RGBA")
    # high windows let in daylight by day; dark by night
    for k in range(6):
        x = int(w * (0.08 + 0.16 * k))
        d.rectangle([(x, int(h * 0.04)), (x + 70, int(h * 0.2))], fill=(170, 200, 230, 120) if dp == "day" else (40, 50, 80, 120))
    # vertical pipes and horizontal ducts
    for k, x in enumerate(range(30, w, 120)):
        d.rectangle([(x, 0), (x + 26, h)], fill=(*shade(top, 1.4 + 0.1 * (k % 3)), 255))
    for y in (int(h * 0.26), int(h * 0.3)):
        d.rectangle([(0, y), (w, y + 18)], fill=(*shade(top, 1.7), 255))
    # glowing ring machine in the centre
    cx, cy, r = int(w * 0.6), int(h * 0.55), int(h * 0.3)
    glow = mix(acc, (255, 255, 255), 0.25)
    for rr, a in ((r + 90, 25), (r + 50, 45), (r + 20, 80)):
        d.ellipse([(cx - rr, cy - rr), (cx + rr, cy + rr)], fill=(*glow, a))
    d.ellipse([(cx - r, cy - r), (cx + r, cy + r)], outline=(*shade(top, 2.2), 255), width=46)
    d.ellipse([(cx - r + 18, cy - r + 18), (cx + r - 18, cy + r - 18)], outline=(*glow, 255), width=12)
    for k in range(12):  # bolts around the ring
        a = k * math.pi / 6
        bx, by = cx + int(math.cos(a) * r), cy + int(math.sin(a) * r)
        d.ellipse([(bx - 9, by - 9), (bx + 9, by + 9)], fill=(*glow, 255))
    # cables hanging from the ceiling to the ring
    for k in range(5):
        x0 = int(w * (0.1 + 0.18 * k))
        d.line([(x0, 0), ((x0 + cx) // 2, int(h * 0.35)), (cx + (k - 2) * 60, cy - r)], fill=(10, 10, 14, 255), width=6)
    # gantry floor with railing
    gy = int(h * 0.86)
    d.rectangle([(0, gy), (w, h)], fill=(*shade(top, 0.8), 255))
    d.line([(0, gy - 50), (w, gy - 50)], fill=(*shade(top, 2.0), 255), width=6)
    for x in range(0, w, 60):
        d.line([(x, gy - 50), (x, gy)], fill=(*shade(top, 2.0), 255), width=4)
    return img


def scene_diner(w, h, dp, acc):
    """A roadside diner with a neon sign, a parked car and the open road."""
    img = sky(w, h, dp, warm=True); d = ImageDraw.Draw(img, "RGBA")
    ridge(d, w, h, h * 0.6, 60, lit((170, 130, 100), dp), 71, 140)
    d.rectangle([(0, int(h * 0.64)), (w, h)], fill=lit((185, 160, 115), dp))
    # road across the foreground
    d.rectangle([(0, int(h * 0.86)), (w, h)], fill=lit((60, 60, 66), dp))
    for x in range(0, w, 120):
        d.rectangle([(x, int(h * 0.92)), (x + 60, int(h * 0.93))], fill=(240, 220, 120, 220))
    # diner: long low building with a rounded end and a row of windows
    x0, x1, y0, y1 = int(w * 0.12), int(w * 0.7), int(h * 0.5), int(h * 0.78)
    d.rounded_rectangle([(x0, y0), (x1, y1)], 40, fill=lit((215, 220, 225), dp))
    d.rectangle([(x0, y0 + 20), (x1, y0 + 40)], fill=(*lit(acc, dp), 255))
    win = (255, 220, 140, 255) if dp == "night" else (120, 160, 190, 255)
    for x in range(x0 + 30, x1 - 60, 70):
        d.rectangle([(x, y0 + 60), (x + 52, y0 + 120)], fill=win)
    d.rectangle([(x1 - 50, y0 + 55), (x1 - 15, y1)], fill=lit((120, 80, 60), dp))  # door
    # neon sign on a pole
    px = int(w * 0.42)
    d.rectangle([(px - 4, int(h * 0.38)), (px + 4, int(h * 0.5))], fill=lit((90, 90, 100), dp))
    sign = [(px - 110, int(h * 0.24)), (px + 110, int(h * 0.38))]
    neon = (*mix(acc, (255, 255, 255), 0.3), 255)
    if dp == "night":
        d.rounded_rectangle([(sign[0][0] - 20, sign[0][1] - 20), (sign[1][0] + 20, sign[1][1] + 20)], 30, fill=(*acc, 60))
    d.rounded_rectangle(sign, 18, fill=lit((40, 40, 50), dp), outline=neon, width=6)
    d.text(((sign[0][0] + sign[1][0]) // 2, (sign[0][1] + sign[1][1]) // 2), "DINER", font=font(46, "heavy"),
           fill=neon if dp == "night" else (*acc, 255), anchor="mm")
    # car parked outside, headlights on at night
    cx, cy = int(w * 0.3), int(h * 0.84)
    body = lit((150, 40, 40), dp)
    d.rounded_rectangle([(cx - 120, cy - 50), (cx + 120, cy)], 20, fill=body)
    d.rounded_rectangle([(cx - 70, cy - 90), (cx + 50, cy - 45)], 18, fill=body)
    d.rectangle([(cx - 58, cy - 82), (cx + 38, cy - 52)], fill=win)
    for wx in (cx - 70, cx + 70):
        d.ellipse([(wx - 26, cy - 26), (wx + 26, cy + 26)], fill=(25, 25, 28, 255))
    if dp == "night":
        d.polygon([(cx + 120, cy - 34), (cx + 420, cy - 70), (cx + 420, cy + 10)], fill=(255, 245, 200, 50))
    return img


def scene_storybook(w, h, dp, acc):
    """Green hills with a cottage and a giant beanstalk climbing to a castle in the clouds."""
    img = sky(w, h, dp); d = ImageDraw.Draw(img, "RGBA")
    # clouds with a small castle on top
    for cx, cy, r in ((0.38, 0.16, 90), (0.48, 0.14, 110), (0.58, 0.17, 80)):
        d.ellipse([(int(w * cx) - r, int(h * cy) - r // 2), (int(w * cx) + r, int(h * cy) + r // 2)], fill=(255, 255, 255, 235))
    kx = int(w * 0.48)
    d.rectangle([(kx - 50, int(h * 0.04)), (kx + 50, int(h * 0.12))], fill=lit((180, 170, 200), dp))
    for dx in (-50, -10, 30):
        d.rectangle([(kx + dx, int(h * 0.02)), (kx + dx + 20, int(h * 0.05))], fill=lit((180, 170, 200), dp))
    ridge(d, w, h, h * 0.62, 70, lit((130, 190, 110), dp), 81, 120)
    ridge(d, w, h, h * 0.76, 40, lit((100, 165, 85), dp), 82, 80)
    # beanstalk: a winding green stem with leaves, from the ground into the clouds
    pts = [(int(w * 0.46 + 40 * math.sin(k / 3.0)), int(h * 0.8 - k * h * 0.032)) for k in range(22)]
    d.line(pts, fill=(60, 140, 60, 255), width=22, joint="curve")
    for k, (x, y) in enumerate(pts[1:-1]):
        side = 1 if k % 2 else -1
        d.ellipse([(x + side * 10 - 28, y - 14), (x + side * 10 + 28, y + 14)], fill=(80, 170, 70, 255))
    # cottage on the left
    cx, base = int(w * 0.2), int(h * 0.78)
    d.rectangle([(cx - 80, base - 90), (cx + 80, base)], fill=lit((240, 225, 190), dp))
    d.polygon([(cx - 100, base - 90), (cx, base - 170), (cx + 100, base - 90)], fill=lit((170, 80, 60), dp))
    d.rectangle([(cx - 15, base - 50), (cx + 15, base)], fill=lit((110, 70, 40), dp))
    d.rectangle([(cx + 35, base - 70), (cx + 65, base - 40)], fill=(140, 190, 230, 255))
    d.rectangle([(0, int(h * 0.82)), (w, h)], fill=lit((95, 155, 80), dp))
    return img


SCENES = {name[6:]: fn for name, fn in globals().items() if name.startswith("scene_")}


# ── product art: drawn at 2× on a transparent canvas, returns RGBA ───────────

def _canvas(sz=900):
    return Image.new("RGBA", (sz, sz), (0, 0, 0, 0))


def art_backpack(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    d.rounded_rectangle([(270, 180), (630, 800)], 90, fill=(*acc, 255))
    d.rounded_rectangle([(300, 210), (480, 780)], 70, fill=(*shade(acc, 1.15), 255))
    d.rounded_rectangle([(330, 470), (570, 700)], 40, fill=(*shade(acc, 0.7), 255))
    d.rectangle([(330, 560), (570, 580)], fill=(*shade(acc, 0.5), 255))
    d.arc([(330, 80), (570, 300)], 180, 360, fill=(60, 60, 60, 255), width=26)
    for k in range(6):  # coiled rope
        d.ellipse([(560 - k * 6, 520 - k * 30), (800 - k * 6, 640 - k * 30)], outline=(240, 220, 160, 255), width=14)
    return img


def art_sailboat(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    d.polygon([(150, 640), (750, 640), (660, 760), (240, 760)], fill=(250, 250, 250, 255))
    d.polygon([(150, 640), (750, 640), (730, 670), (170, 670)], fill=(*acc, 255))
    d.rectangle([(445, 140), (460, 640)], fill=(90, 70, 50, 255))
    d.polygon([(470, 150), (470, 610), (740, 610)], fill=(255, 255, 255, 255))
    d.polygon([(435, 200), (435, 610), (210, 610)], fill=(*shade(acc, 1.2), 255))
    d.polygon([(455, 110), (530, 135), (455, 155)], fill=(*acc, 255))
    return img


def art_baseball(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    # bat: thin handle bottom-left, wide rounded barrel top-right
    d.polygon([(150, 770), (182, 800), (700, 300), (610, 220)], fill=(205, 155, 95, 255))
    d.ellipse([(600, 200), (720, 320)], fill=(205, 155, 95, 255))
    d.ellipse([(130, 760), (200, 830)], fill=(70, 45, 30, 255))
    d.line([(170, 790), (300, 670)], fill=(40, 40, 40, 255), width=26)  # grip tape
    # mitt: palm and four fingers plus thumb
    mc = (*shade(acc, 0.75), 255)
    d.rounded_rectangle([(230, 360), (470, 600)], 90, fill=mc)
    for k in range(4):
        d.rounded_rectangle([(232 + k * 60, 210 + k * 8), (290 + k * 60, 420)], 28, fill=mc)
    d.rounded_rectangle([(440, 420), (540, 520)], 40, fill=mc)
    d.arc([(260, 400), (440, 580)], 200, 340, fill=(*shade(acc, 0.45), 255), width=10)
    # ball
    d.ellipse([(520, 560), (690, 730)], fill=(250, 250, 245, 255))
    d.arc([(500, 560), (620, 730)], 300, 60, fill=(220, 40, 40, 255), width=8)
    d.arc([(590, 560), (710, 730)], 120, 240, fill=(220, 40, 40, 255), width=8)
    return img


def art_motorbike(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    for cx in (230, 680):
        d.ellipse([(cx - 130, 520), (cx + 130, 780)], fill=(30, 30, 34, 255))
        d.ellipse([(cx - 70, 580), (cx + 70, 720)], fill=(180, 180, 190, 255))
        d.ellipse([(cx - 30, 620), (cx + 30, 680)], fill=(60, 60, 66, 255))
    d.polygon([(230, 650), (380, 470), (600, 460), (680, 650), (560, 650), (480, 560), (330, 650)], fill=(*acc, 255))
    d.polygon([(380, 470), (600, 460), (560, 400), (420, 400)], fill=(*shade(acc, 0.7), 255))
    d.rounded_rectangle([(330, 390), (470, 430)], 18, fill=(30, 30, 30, 255))
    d.line([(600, 460), (680, 330)], fill=(60, 60, 66, 255), width=22)
    d.line([(650, 330), (740, 320)], fill=(40, 40, 40, 255), width=18)
    d.ellipse([(690, 360), (760, 420)], fill=(255, 240, 180, 255))
    return img


def art_headset(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    d.arc([(170, 200), (730, 700)], 180, 360, fill=(50, 50, 60, 255), width=36)
    d.rounded_rectangle([(150, 360), (750, 620)], 120, fill=(240, 240, 248, 255))
    d.rounded_rectangle([(190, 400), (710, 580)], 90, fill=(20, 20, 34, 255))
    d.rounded_rectangle([(210, 420), (690, 560)], 80, fill=(*acc, 255))
    d.ellipse([(250, 450), (330, 530)], fill=(255, 255, 255, 120))
    return img


def art_console(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    d.rounded_rectangle([(160, 220), (740, 420)], 40, fill=(30, 32, 40, 255))
    d.rectangle([(160, 400), (740, 420)], fill=(*acc, 255))
    d.rounded_rectangle([(200, 480), (700, 760)], 130, fill=(240, 242, 248, 255))
    d.ellipse([(270, 560), (360, 650)], fill=(40, 40, 50, 255))
    d.rectangle([(300, 545), (330, 665)], fill=(40, 40, 50, 255))
    d.rectangle([(255, 590), (375, 620)], fill=(40, 40, 50, 255))
    for (x, y), c in zip(((560, 560), (620, 610), (500, 610), (560, 660)), ((220, 60, 60), (60, 160, 230), (60, 200, 100), (240, 200, 40))):
        d.ellipse([(x, y), (x + 50, y + 50)], fill=(*c, 255))
    return img


def art_laptop(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    d.rounded_rectangle([(170, 170), (730, 560)], 26, fill=(40, 42, 50, 255))
    d.rectangle([(200, 200), (700, 530)], fill=(14, 22, 30, 255))
    for k in range(6):  # wireframe dragon / mountain mesh
        d.line([(230 + k * 80, 500), (450, 260)], fill=(*acc, 255), width=4)
        d.line([(230, 500 - k * 40), (670, 500 - k * 40 + 30)], fill=(*shade(acc, 0.7), 255), width=3)
    d.polygon([(110, 580), (790, 580), (740, 650), (160, 650)], fill=(200, 202, 210, 255))
    return img


def art_planet(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    d.ellipse([(220, 220), (680, 680)], fill=(*acc, 255))
    d.ellipse([(260, 240), (560, 520)], fill=(*shade(acc, 1.3), 150))
    d.arc([(90, 380), (810, 560)], 160, 380, fill=(240, 220, 170, 255), width=30)
    d.rounded_rectangle([(560, 640), (830, 780)], 20, fill=(250, 245, 230, 255))
    d.text((600, 680), "ADMIT ONE", fill=(60, 60, 80, 255), font=font(34))
    return img


def art_umbrella(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    d.pieslice([(140, 160), (760, 620)], 180, 360, fill=(*acc, 255))
    for k in range(0, 6, 2):
        d.pieslice([(140, 160), (760, 620)], 180 + k * 30, 210 + k * 30, fill=(255, 255, 255, 255))
    d.rectangle([(440, 380), (460, 800)], fill=(120, 90, 60, 255))
    d.polygon([(500, 640), (760, 640), (800, 790), (540, 790)], fill=(60, 170, 210, 255))
    d.line([(520, 790), (500, 640)], fill=(240, 240, 240, 255), width=10)
    d.line([(780, 790), (760, 640)], fill=(240, 240, 240, 255), width=10)
    return img


def art_plush(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    c = acc
    d.ellipse([(300, 140), (380, 400)], fill=(*c, 255)); d.ellipse([(470, 140), (550, 400)], fill=(*c, 255))
    d.ellipse([(270, 320), (580, 600)], fill=(*c, 255))
    d.ellipse([(240, 540), (610, 820)], fill=(*c, 255))
    d.ellipse([(340, 420), (380, 460)], fill=(30, 30, 30, 255)); d.ellipse([(470, 420), (510, 460)], fill=(30, 30, 30, 255))
    d.ellipse([(405, 480), (445, 510)], fill=(250, 250, 250, 255))
    d.arc([(380, 480), (470, 560)], 20, 160, fill=(30, 30, 30, 255), width=8)
    for k, bc in enumerate([(90, 160, 250), (250, 200, 60), (110, 200, 120)]):
        x = 610 + (k % 2) * 90; y = 700 - (k // 2) * 90
        d.rounded_rectangle([(x, y), (x + 90, y + 90)], 12, fill=(*bc, 255))
    return img


def art_tickets(acc):
    img = _canvas()
    for dx, dy, ang in ((0, 0, -12), (60, 60, 6)):
        t = Image.new("RGBA", (560, 260), (0, 0, 0, 0)); td = ImageDraw.Draw(t)
        td.rounded_rectangle([(0, 0), (560, 260)], 24, fill=(250, 236, 200, 255))
        td.rectangle([(0, 0), (130, 260)], fill=(*acc, 255))
        td.line([(140, 20), (140, 240)], fill=(160, 140, 110, 255), width=4)
        td.text((180, 60), "ADMIT", fill=(80, 40, 30, 255), font=font(60))
        td.text((180, 140), "ONE", fill=(80, 40, 30, 255), font=font(60))
        t = t.rotate(ang, expand=True, resample=Image.BICUBIC)
        img.alpha_composite(t, (130 + dx, 260 + dy))
    return img


def art_phone_audio(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    d.rounded_rectangle([(300, 120), (600, 780)], 50, fill=(25, 25, 30, 255))
    d.rounded_rectangle([(320, 150), (580, 750)], 36, fill=(40, 30, 34, 255))
    d.rounded_rectangle([(350, 190), (550, 390)], 20, fill=(*acc, 255))
    d.text((380, 260), "CASE 17", fill=(255, 255, 255, 255), font=font(36))
    rnd = random.Random(3)
    for k in range(18):
        hh = rnd.randrange(20, 120)
        d.rectangle([(350 + k * 11, 560 - hh // 2), (356 + k * 11, 560 + hh // 2)], fill=(240, 240, 240, 255))
    d.ellipse([(420, 640), (480, 700)], fill=(240, 240, 240, 255))
    d.arc([(130, 260), (330, 560)], 200, 340, fill=(60, 60, 66, 255), width=30)
    return img


def art_car(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    d.rounded_rectangle([(90, 500), (810, 660)], 70, fill=(*acc, 255))
    d.polygon([(260, 500), (330, 380), (560, 380), (650, 500)], fill=(*shade(acc, 0.85), 255))
    d.polygon([(290, 495), (345, 405), (440, 405), (440, 495)], fill=(170, 200, 220, 255))
    d.polygon([(460, 495), (460, 405), (545, 405), (615, 495)], fill=(170, 200, 220, 255))
    for cx in (240, 660):
        d.ellipse([(cx - 90, 580), (cx + 90, 760)], fill=(25, 25, 28, 255))
        d.ellipse([(cx - 45, 625), (cx + 45, 715)], fill=(220, 220, 225, 255))
    d.rectangle([(90, 600), (810, 615)], fill=(230, 230, 235, 255))
    d.ellipse([(770, 530), (810, 570)], fill=(255, 240, 180, 255))
    return img


def art_newspaper(acc):
    img = _canvas()
    p = Image.new("RGBA", (520, 640), (0, 0, 0, 0)); pd = ImageDraw.Draw(p)
    pd.rectangle([(0, 0), (520, 640)], fill=(246, 242, 230, 255))
    pd.text((30, 24), "THE INKWRIGHT", fill=(20, 20, 20, 255), font=font(40, "heavy"))
    pd.line([(30, 84), (490, 84)], fill=(20, 20, 20, 255), width=4)
    pd.text((30, 100), "CITY CASE", fill=(20, 20, 20, 255), font=font(64, "heavy"))
    pd.text((30, 172), "REOPENED", fill=(20, 20, 20, 255), font=font(64, "heavy"))
    pd.rectangle([(30, 260), (250, 420)], fill=(150, 150, 150, 255))
    for y in range(270, 600, 22):
        pd.line([(270, y), (490, y)], fill=(120, 120, 120, 255), width=6)
    for y in range(440, 600, 22):
        pd.line([(30, y), (250, y)], fill=(120, 120, 120, 255), width=6)
    p = p.rotate(-6, expand=True, resample=Image.BICUBIC)
    img.alpha_composite(p, (170, 110))
    return img


def art_book(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    d.polygon([(130, 300), (450, 340), (450, 760), (130, 700)], fill=(*shade(acc, 0.7), 255))   # cover, left
    d.polygon([(770, 300), (450, 340), (450, 760), (770, 700)], fill=(*shade(acc, 0.7), 255))   # cover, right
    d.polygon([(150, 270), (450, 320), (450, 730), (150, 670)], fill=(252, 248, 236, 255))      # left page
    d.polygon([(750, 270), (450, 320), (450, 730), (750, 670)], fill=(248, 242, 226, 255))      # right page
    d.line([(450, 320), (450, 730)], fill=(190, 180, 160, 255), width=6)
    d.ellipse([(200, 330), (400, 500)], fill=(*acc, 255))                                         # picture: a hill
    d.ellipse([(300, 350), (350, 400)], fill=(255, 210, 80, 255))                                 # sun
    for y in range(540, 650, 28):
        d.line([(200, y), (410, y + 6)], fill=(150, 140, 120, 255), width=6)
    for y in range(360, 650, 28):
        d.line([(490, y + 6), (710, y)], fill=(150, 140, 120, 255), width=6)
    for k in range(5):  # sparkles above the book
        x, y = 300 + k * 80, 180 - (k % 2) * 50
        d.polygon([(x, y - 22), (x + 7, y), (x, y + 22), (x - 7, y)], fill=(255, 220, 90, 255))
    return img


def art_fedora(acc):
    img = _canvas(); d = ImageDraw.Draw(img)
    # a jacket on a hanger with a tie, a fedora resting on top
    d.line([(450, 330), (450, 300)], fill=(120, 120, 125, 255), width=10)
    d.polygon([(250, 400), (450, 340), (650, 400), (690, 820), (210, 820)], fill=(*shade(acc, 0.55), 255))
    d.polygon([(400, 360), (450, 520), (500, 360)], fill=(245, 242, 235, 255))                   # shirt
    d.polygon([(435, 380), (465, 380), (480, 560), (450, 600), (420, 560)], fill=(*acc, 255))    # tie
    d.polygon([(380, 352), (450, 600), (360, 820), (250, 400)], fill=(*shade(acc, 0.45), 255))   # lapel left
    d.polygon([(520, 352), (450, 600), (540, 820), (650, 400)], fill=(*shade(acc, 0.45), 255))   # lapel right
    for y in (650, 720):
        d.ellipse([(442, y), (458, y + 16)], fill=(40, 40, 40, 255))
    d.ellipse([(250, 250), (650, 330)], fill=(40, 36, 34, 255))                                  # brim
    d.rounded_rectangle([(330, 130), (570, 300)], 60, fill=(55, 50, 46, 255))                    # crown
    d.rectangle([(330, 250), (570, 285)], fill=(*shade(acc, 0.8), 255))                          # band
    return img


ARTS = {name[4:]: fn for name, fn in globals().items() if name.startswith("art_")}


def product_sprite(art, acc, size):
    """Anti-aliased product with a soft shadow, scaled to `size` px."""
    big = ARTS[art](acc)
    bbox = big.getbbox() or (0, 0, big.width, big.height)
    big = big.crop(bbox)
    scale = size / max(big.size)
    sprite = big.resize((max(1, int(big.width * scale)), max(1, int(big.height * scale))), Image.LANCZOS)
    pad = 40
    out = Image.new("RGBA", (sprite.width + 2 * pad, sprite.height + 2 * pad), (0, 0, 0, 0))
    shadow = Image.new("RGBA", out.size, (0, 0, 0, 0))
    alpha = sprite.split()[3].point(lambda a: int(a * 0.55))
    shadow.paste((0, 0, 0, 255), (pad + 14, pad + 22), alpha)
    out.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)))
    out.alpha_composite(sprite, (pad, pad))
    return out


def text_w(text, f):
    b = f.getbbox(text)
    return b[2] - b[0]


def pill(img, cx, cy, text, f, fill, fg=(255, 255, 255), pad=(34, 16), alpha=255):
    tw = text_w(text, f)
    bh = f.size + 2 * pad[1]
    box = [(cx - tw // 2 - pad[0], cy - bh // 2), (cx + tw // 2 + pad[0], cy + bh // 2)]
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0)); d = ImageDraw.Draw(ov)
    d.rounded_rectangle(box, bh // 2, fill=(*fill, alpha))
    d.text((cx, cy), text, font=f, fill=(*fg, alpha), anchor="mm")
    img.alpha_composite(ov)


def logo(img, x, y, brand, acc, size=40, alpha=255, anchor="l"):
    """Wordmark with a coloured mark, like a brand lockup."""
    f = font(size, "heavy")
    tw = text_w(brand, f)
    mark = int(size * 1.1)
    total = mark + 14 + tw
    x0 = x if anchor == "l" else x - total // 2
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0)); d = ImageDraw.Draw(ov)
    d.rounded_rectangle([(x0, y - mark // 2), (x0 + mark, y + mark // 2)], mark // 4, fill=(*acc, alpha))
    d.text((x0 + mark // 2, y), brand[0], font=font(int(size * 0.8), "heavy"), fill=(255, 255, 255, alpha), anchor="mm")
    d.text((x0 + mark + 14, y), brand, font=f, fill=(255, 255, 255, alpha), anchor="lm")
    img.alpha_composite(ov)


# ─────────────────────────────────────────────────────────────────────────────
# One version of one product ad
# ─────────────────────────────────────────────────────────────────────────────

def version_frames(key, age, day, daypart):
    p = PRODUCTS[key]
    acc = p["acc"]
    bw, bh = int(W * 1.12), int(H * 1.12)                       # room for slow camera motion
    scene = SCENES[p["scene"]](bw, bh, SCENE_DAYPART, acc).convert("RGBA")
    end_bg = scene.resize((W, H)).filter(ImageFilter.GaussianBlur(10))
    dim = Image.new("RGBA", (W, H), (0, 0, 0, 150))
    end_bg.alpha_composite(dim)
    hero = product_sprite(p["art"], acc, 430)
    hero_end = product_sprite(p["art"], acc, 340)
    headline = p["headline"][day]
    cta = f"{p['cta'][age]} · {p['price']}"
    when = WHEN[key][0 if daypart == "day" else 1]

    def frame(fi, t):
        # 0–10 s: the scene with a slow push-in; 10–15 s: the end card
        if t < 10.0:
            z = 1.0 - 0.1 * (t / 10.0)
            cw, ch = int(bw * z), int(bh * z)
            x0, y0 = (bw - cw) // 2, int((bh - ch) * 0.4)
            img = scene.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, H), Image.BILINEAR)
            if t >= INTRO_SEC:  # before that, the scene alone
                k = ease((t - INTRO_SEC) / 0.8)
                hx = int(W * 0.68 - hero.width / 2 + (1 - k) * 300)
                hy = int(H * 0.56 - hero.height / 2)
                img.alpha_composite(hero, (hx, hy))
                ta = int(255 * ease((t - INTRO_SEC - 0.4) / 0.6))
                card = Image.new("RGBA", (W, H), (0, 0, 0, 0)); cd = ImageDraw.Draw(card)
                box_w = int(30 * 1.1) + 14 + text_w(p["brand"], font(30, "heavy")) + 28
                cd.rounded_rectangle([(56, 56), (56 + box_w, 56 + 56)], 12, fill=(0, 0, 0, int(ta * 0.55)))
                img.alpha_composite(card)
                logo(img, 70, 84, p["brand"], acc, size=30, alpha=ta)
                f = font(54, "heavy")
                words, lines, line = headline.split(), [], ""
                for wd in words:  # wrap the headline into a lower-left card
                    trial = (line + " " + wd).strip()
                    if text_w(trial, f) > 560 and line:
                        lines.append(line); line = wd
                    else:
                        line = trial
                lines.append(line)
                card = Image.new("RGBA", (W, H), (0, 0, 0, 0)); cd = ImageDraw.Draw(card)
                top = H - 90 - 70 * len(lines)
                cd.rounded_rectangle([(48, top - 24), (48 + 640, H - 70)], 18, fill=(0, 0, 0, int(ta * 0.6)))
                cd.rectangle([(48, top - 24), (58, H - 70)], fill=(*acc, ta))
                for i, ln in enumerate(lines):
                    cd.text((80, top + i * 70), ln, font=f, fill=(255, 255, 255, ta))
                img.alpha_composite(card)
            return img
        img = end_bg.copy()
        k = ease((t - 10.0) / 0.6)
        img.alpha_composite(hero_end, (int(W * 0.27 - hero_end.width / 2 - (1 - k) * 60), int(H * 0.5 - hero_end.height / 2)))
        a = int(255 * k)
        logo(img, int(W * 0.68), int(H * 0.3), p["brand"], acc, size=52, alpha=a, anchor="c")
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(ov).text((int(W * 0.68), int(H * 0.43)), headline, font=font(34, "demi"),
                                 fill=(235, 235, 240, a), anchor="mm")
        img.alpha_composite(ov)
        pulse = 1.0 + 0.04 * math.sin((t - 10.0) * 5)
        pill(img, int(W * 0.68), int(H * 0.6), cta, font(int(32 * pulse), "bold"), acc, alpha=a)
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(ov).text((int(W * 0.68), int(H * 0.73)), when, font=font(30, "demi"),
                                 fill=(235, 235, 240, a), anchor="mm")
        img.alpha_composite(ov)
        return img

    return frame


# ─────────────────────────────────────────────────────────────────────────────
# Rendering, library, CLI
# ─────────────────────────────────────────────────────────────────────────────

def versions():
    """(version_id, product_key) for all versions."""
    return [(f"ad_x2_{key}__{age}_{day}_{dp}", key, age, day, dp)
            for key in PRODUCTS for age in AGES for day in DAYS for dp in DAYPARTS]


def render(vid, key, age, day, dp, out_dir=OUT_DIR):
    fn = version_frames(key, age, day, dp)
    tmp = tempfile.mkdtemp(prefix=f"{vid}_")
    try:
        for fi in range(FRAMES):
            fn(fi, fi / FPS).convert("RGB").save(os.path.join(tmp, f"f{fi:04d}.png"))
        audio = None
        try:
            from ad_audio import SAMPLE_RATE, synthesize_audio, write_wav
            audio = os.path.join(tmp, "audio.wav")
            write_wav(synthesize_audio(PRODUCTS[key]["row"], DURATION), SAMPLE_RATE, audio)
        except Exception as exc:  # noqa: BLE001 — a silent ad is better than none
            print(f"  audio skipped ({exc})")
            audio = None
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, f"{vid}.mp4")
        cmd = ["ffmpeg", "-y", "-framerate", str(FPS), "-i", os.path.join(tmp, "f%04d.png")]
        if audio:
            cmd += ["-i", audio]
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20"]
        if audio:
            cmd += ["-c:a", "aac", "-b:a", "128k", "-shortest"]
        cmd += ["-movflags", "+faststart", out]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(f"  → {out}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def write_stills(vid, key, age, day, dp, out_dir, times=(1.0, 4.0, 8.0, 12.5)):
    os.makedirs(out_dir, exist_ok=True)
    fn = version_frames(key, age, day, dp)
    for t in times:
        fn(int(t * FPS), t).convert("RGB").save(os.path.join(out_dir, f"{vid}_t{t:04.1f}.png"))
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
    print(f"Library: {len(switched)} versions switched to their own video; {len(waiting)} still placeholders.")
    return switched, waiting


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="+", metavar="VERSION_ID", help="render only these versions")
    ap.add_argument("--stills", metavar="DIR", help="write preview frames to DIR instead of videos")
    ap.add_argument("--list", action="store_true", help="print the version IDs and exit")
    ap.add_argument("--update-library", action="store_true",
                    help="switch the library to rendered versions (no rendering)")
    args = ap.parse_args(argv)

    table = {vid: rest for vid, *rest in versions()}
    if args.list:
        print("\n".join(table))
        return
    if args.update_library:
        update_library()
        return
    for vid in args.only or list(table):
        if vid not in table:
            print(f"  unknown version: {vid}, skipping")
            continue
        print(f"\n[{vid}]")
        if args.stills:
            write_stills(vid, *table[vid], args.stills)
        else:
            render(vid, *table[vid])
    if not args.stills:
        print("\nDone. Run with --update-library to switch the app to the rendered versions.")


if __name__ == "__main__":
    main()
