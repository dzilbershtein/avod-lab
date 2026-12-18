# AVOD-Lab

Browser-based AVOD stimulus platform for two experiments: **Experiment 1**, a 4 × 2 of ad placement × ad relevance, and **Experiment 2**, explanations of why an ad was shown. Runs as a Flask app and logs every behavioural and survey event to SQLite.

**Contents**

- [Quick start](#quick-start) — [switching experiments and layouts](#switching-experiments-and-explanation-layouts)
- [Content and ad videos](#content-and-ad-videos) — [catalogue](#content-catalogue) · [content categories](#content-categories) · [how a creative is chosen](#how-a-creative-is-chosen)
- [Conditions and assignment](#conditions-and-assignment)
- [Experiment 2 — ad explanations](#experiment-2--ad-explanations)
- [Test sessions and launch checklist](#test-sessions-and-launch-checklist)
- [Questionnaire](#questionnaire)
- [Configuration](#configuration)
- [Deployment](#deployment)
- [Project layout](#project-layout)

The manual QA checklist and the data-export columns are in **[TESTING.md](TESTING.md)**.

---

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python app.py          # http://localhost:8000
```

Admin panel (session list, cell balance, data download): `http://localhost:8000/admin?token=dev-admin-token`

The drop-downs at the top switch between **Experiment 1** and **Experiment 2** (`&exp=exp1|exp2`; the live one, `active_experiment`, is the default) and between real and test sessions (`&data=test`). Each view has that experiment's balance, URLs, sessions and its own CSV download (`/admin/export_participants.csv?exp=exp2`); the Experiment 2 view also shows cells by orientation group, the selection settings, and which product each clip showed against what the logged pick probabilities predict.

`requirements.txt` (Flask, gunicorn) is all the study server needs. Building the video assets happens on your own machine and needs `pip install -r requirements-build.txt` (Pillow, yt-dlp) plus `ffmpeg`/`ffprobe` on PATH.

### Switching experiments and explanation layouts

**Which experiment participants get.** The plain study link (`/`) assigns the experiment named by `active_experiment` in `config/experiment.json`:

```json
"active_experiment": "exp1",     ← "exp2" to run Experiment 2 for everyone
```

It takes effect for the next session that starts; no restart is needed. Either experiment can also be opened on its own without changing the setting, e.g. for testing:

| URL | Opens |
|---|---|
| `/?cond=A2&test=1` | Experiment 1, condition A2 (also `A0`, `A1`, `A3`) |
| `/?cond=exp2&test=1` | Experiment 2, cell assigned as for a participant |
| `/?cond=B1m&test=1` | Experiment 2, a fixed cell (`B0`, `B1m`, `B1x`, `B1g`, `B2m`, `B2x`, `B2g`) |

The admin panel's **Experiment** drop-down only changes which experiment you are *looking at*, not which one is live; the live one is marked *(live)*.

**How the Experiment 2 explanation is shown.** Four layouts, the same text in each:

| Layout | What the participant sees |
|---|---|
| `banner` | A *Why this ad?* banner over the lower part of the ad, for the whole 15 seconds |
| `button` | A *Why this ad?* button on the ad; the explanation opens only on click (clicks and time open are logged) |
| `panel` | A panel beside the player for the whole ad; the player shrinks to make room |
| `after` | A card after the ad ends, before the video resumes: “Your video resumes in 5 s” or **Resume now** (`exp2.after_card_seconds`); lengthens the break |

- **Default for all new sessions:** admin panel → Experiment 2 → *Settings* → *Explanation layout* drop-down. It saves `exp2.explanation_layout` in `config/experiment.json` (or edit that line yourself) and applies to sessions assigned from then on.
- **One session only:** add `&layout=banner|button|panel|after` to a study URL, e.g. `/?cond=B1m&test=1&layout=after`. The config is not changed.

Every session logs the layout it got (`explanation_layout`) and whether it came from the config or a `&layout=` link (`explanation_layout_source`, in the CSV export). B0 shows no explanation in any layout.

---

## Content and ad videos

Video files are not in git. Build them before running:

```bash
python scripts/generate_ads_v3.py                 # the 16 ads → static/ads/
python scripts/download_all.py                    # content, up to 15 min → static/content/
python scripts/trim_content.py --trim-sec 480     # 8-min copies → static/content_short/
```

Each script takes `--only` / `--ids` to rebuild selected items and `--force` to overwrite. The player serves `static/content_short/` (`"content_version": "short"`), so every clip is exactly 8:00 and the forced mid-roll falls at 240 s for everyone.

### Content catalogue

| ID | Title | Genre | Content category | Source |
|---|---|---|---|---|
| `big_buck_bunny` | Big Buck Bunny | Animated Comedy | content_chameleon | Internet Archive (CC BY 3.0) |
| `elephant_dream` | Elephant's Dream | Sci-Fi Animation | intellectual_explorer | Internet Archive (CC BY 2.5) |
| `sintel` | Sintel | Fantasy Drama | intellectual_explorer | Internet Archive (CC BY 3.0) |
| `tears_of_steel` | Tears of Steel | Sci-Fi Thriller | intellectual_explorer | Internet Archive (CC BY 3.0) |
| `things_to_come` | Things to Come | Sci-Fi | intellectual_explorer | Internet Archive (PD) |
| `sprite_fright` | Sprite Fright | Horror · Comedy | thrill_seeker | YouTube (CC BY 4.0) |
| `doa_1950` | D.O.A. | Crime · Noir | investigative_viewer | Internet Archive (PD) |
| `captain_kidd` | Captain Kidd | Action · Adventure | thrill_seeker | Internet Archive (PD) |
| `jackie_robinson` | The Jackie Robinson Story | Drama · Sports | thrill_seeker | Internet Archive (PD) |
| `most_dangerous_game` | The Most Dangerous Game | Action · Adventure | thrill_seeker | Internet Archive (PD) |
| `hemo_magnificent` | Hemo the Magnificent | Science · Documentary | intellectual_explorer | YouTube (PD) |
| `unchained_goddess` | The Unchained Goddess | Science · Documentary | intellectual_explorer | YouTube (PD) |
| `his_girl_friday` | His Girl Friday | Screwball Comedy | content_chameleon | Internet Archive (PD) |
| `jack_beanstalk` | Jack and the Beanstalk | Family · Comedy | content_chameleon | Internet Archive (PD) |
| `inspector_general` | The Inspector General | Musical Comedy | content_chameleon | Internet Archive (PD) |
| `pied_piper` | The Pied Piper of Hamelin | Family · Fantasy | content_chameleon | Internet Archive (PD) |
| `detour_1945` | Detour | Crime · Noir | investigative_viewer | Internet Archive (PD) |
| `suddenly_1954` | Suddenly | Crime · Thriller | investigative_viewer | Internet Archive (PD) |
| `jigsaw_1949` | Jigsaw | Crime · Drama | investigative_viewer | Internet Archive (PD) |

The title featured at the top of the catalogue is chosen at random per participant (`catalog.hero: "random"`) and exported as `hero_title`.

To add a title: add it under `catalog.titles` in `config/experiment.json` with a `source_url`, `relevant_ad_category` and `context_tags`, add its ID to a row, then run `download_all.py --ids <id>` and `trim_content.py --ids <id>`.

### Content categories

Every title and every ad belongs to one of four content categories. The relevant arm shows an ad from the clip's category; the irrelevant arm, one from another category. Nothing about the participant is used. The IDs are legacy names kept in the config; they label content, not viewers.

| Category (ID) | Content genres | Ads (product) |
|---|---|---|
| Action and thrills (`thrill_seeker`) | Action, adventure, sports, horror | THUNDERDROP (rollercoaster-park tickets), ADRENALINE (energy drink), APEX (running shoes), RANGER (climbing gear) |
| Science and discovery (`intellectual_explorer`) | Sci-Fi, fantasy, science, technology | SYNAPSE (smartphone), RENDERLAB (3D animation software), CURIOSITY (home telescope), HORIZON (VR headset) |
| Comedy and lifestyle (`content_chameleon`) | Comedy, family, musicals, animation | CHUCKLE (popcorn), TOONBOX (breakfast cereal), SINGALONG (karaoke machine), STAGECRAFT (theatre tickets) |
| Drama and crime (`investigative_viewer`) | Crime, noir, thrillers, courtroom | NIGHTWATCH (doorbell camera), TRIBUNAL (legal-advice app), WHODUNIT (detective audiobooks), CASEROOM (crime-fiction magazine) |

All 16 ads are synthetic (`source: "synthetic_v3"`), generated by `scripts/generate_ads_v3.py`. Each sells a fictitious product; its category is conveyed by the product and the ad's setting, imagery and music, never named in the copy. Ad IDs are stable across redesigns; three on-screen brands differ from their IDs: `ad_thrill_gravecrest` is THUNDERDROP, `ad_invest_deadlines` is NIGHTWATCH, `ad_invest_caseroom` is CASEROOM.

### How a creative is chosen

Within the arm's pool, `player.js` scores each ad against the clip's `context_tags` with the overlap coefficient (shared tags ÷ size of the smaller tag set). The relevant arm keeps ads within `RELEVANT_FIT_MARGIN = 0.20` of the best score; the irrelevant arm keeps the lowest-scoring ads. A session-level random offset rotates creatives across participants.

Across all 19 clips, every relevant draw scores at least 0.50, every irrelevant draw scores 0, and all 16 creatives appear in both arms.

---

## Conditions and assignment

| Code | Condition | Ad placement |
|---|---|---|
| A0 | Post-roll (control) | After the clip |
| A1 | Forced pre-roll | Before the clip |
| A2 | Forced mid-roll | At 240 s |
| A3 | Viewer-chosen | A gate before playback asks: before, in the middle or after; the choice is locked |

Each condition is crossed with relevance (relevant / irrelevant): eight cells. Every participant sees exactly one 15-second non-skippable ad. In A3, `timing_gate_shown` and `ad_timing_chosen` are logged, so deliberation latency is their time difference.

**Assignment.** When a session starts (`POST /api/session/start`), the server picks the condition with the fewest counted sessions, then the relevance arm with fewer counted sessions in that condition, breaking ties at random. The assignment is stored in `sessions` and sent to the browser.

**Which sessions count.** Completed sessions (post-survey finished), plus unfinished ones for 30 minutes (`ABANDON_AFTER_MIN` in `app.py`) after the participant opened a video or, before that, after the session started. Older unfinished sessions are treated as abandoned. Test sessions are balanced only against other test sessions.

**Overrides.** `?cond=<code>` forces a condition, e.g. to test or to top up an under-filled cell; such sessions are marked `condition_source = override` and still count toward balance.

---

## Experiment 2 — ad explanations

One forced 15-second mid-roll per session, as in Experiment 1's A2. What varies is an explanation of why the ad was shown:

| Cell | Explanation | Style |
|---|---|---|
| B0 | none | — |
| B1m / B1x / B1g | content-based: cites the video | matched / mismatched / generic |
| B2m / B2x / B2g | user-based: cites the three profile details (age group, viewing days, time of day) | matched / mismatched / generic |

**Both explanations are true in every cell.** The ad is chosen from the video **and** from three profile answers (age band, mostly weekdays or weekends, daytime or evening), so everyone gets an ad picked both ways and only the explanation differs.

**Flow.** The first questionnaire adds the two viewing-habit questions and a cognitive-orientation page (need for cognition, scepticism, susceptibility to persuasion; 1–7 agreement like every Likert item in both experiments), in place of the persuasion-knowledge page. When it is complete, before the catalogue opens, the server computes the profile key and the orientation group (elaboration high/low × persuasion high/low, from z-scores against constants in `exp2.orientation`) and assigns the cell by balanced minimisation **within the orientation group**, so every group gets matched, mismatched and generic in equal shares. *Matched* style fits the orientation, following the ad-domain findings of Schellingerhout et al. (2026): high elaboration (need for cognition, scepticism) gets long, running, formal, comprehensive text that spells out each step of the choice (content-based texts also give the number of products in the collection and the product's selection probability); low gets short, informal bullets; high susceptibility gets persuasive text, low gets decision support (the reason plus one limitation of it, no verdict). *Mismatched* flips both dimensions; *generic* is a plain middle style. The orientation page uses the nine items their factor analysis kept (need for cognition, all three reverse-scored; susceptibility; scepticism; from their TORS repository) on 1–7, plus their need-for-closure (`clos_1–2`, both worded for low closure, so reverse-score in analysis) and AI-expertise (`aiexp_1–4`) items for exploratory analyses only (stored and exported, not used for assignment), with norms from their data converted to 1–7 (`exp2.orientation`). The cut-offs are fixed at their sample means (z = 0) and pre-registered; there is no pre-test. Their sample scored well above the scale midpoint (means 5.24 / 5.66 / 5.14), so a participant answering around 4 falls in `elab-low_pers-low`; report the resulting group sizes. When a clip is opened, the server picks the ad version and builds the explanation text from `config/explanations.json`, and logs everything on the session. Every text names the advertised brand (`{brand}`, in title case; `{brand_poss}` for the possessive) and the long ones its product type (`{product_type}`), both taken from the ad's library title; content-based texts also name the scene before the break (`{scene}`, a hand-written phrase per clip in `scene_text` of `config/explanations.json`); user-based texts call the three answers "your profile" and say which detail set which part of the ad (age group → call to action, viewing days → headline, time of day → closing line) without repeating the answers themselves. The questionnaire after the video adds perceived transparency (`tr_1–3`, all cells; adapted from Hellmann et al., 2022), explanation quality (`exq_1–5`, not B0: useful, transparent, trustworthy, plus convincing and easy to understand as style checks), fit to "people like me", perceived privacy threat (`pthr_1–3`, on the same page; `pthr_1–2` from Knijnenburg & Kobsa, 2013, `pthr_2` reverse-scored; `pthr_3` adapted from Najafian et al., 2021) and two manipulation checks. Experiment 2 does not ask Experiment 1's irritation items (its primary outcome is intrusiveness alone), persuasion knowledge, perceived control, perceived tracking, satisfaction, ad and platform attitude, skip intention or prior-ad items, and has three attention checks: `attn_pre`, `attn_orient` on the orientation page (its answers assign the cell) and `attn_post`.

**Ads.** Experiment 2 has its own ads: 16 fictitious products, 4 per catalogue row, each laid out like a real video ad (illustrated scene, then the product with a headline, end card with logo, price and call to action).

| Row | Products (brand — product) |
|---|---|
| Action & Thrills | CRAGWELL — outdoor and climbing gear · CAPSTAN VOYAGES — tall-ship sailing trips · KESTRA SPORTS — sports equipment · TORVANO — motorbikes |
| Sci-Fi & Fantasy | ORBYX VR — VR headset · KORVEX — games console · FRAMEFOLK — 3D animation software · SKYVAULT PLANETARIUM — planetarium tickets |
| Comedy & Family | BRIGHTSANDS — family holiday resort · TUMBLEBUN — children's toys · FOOTLIGHT ROW — theatre and comedy tickets · TALEWHISTLE — children's storybooks |
| Crime & Drama | NIGHT MILES — true-crime podcast · CHROMELINE CLASSICS — classic car hire · THE INKWRIGHT — newspaper subscription · MARLOWE & STONE — vintage-style clothing |

Each product comes in 8 versions, one per profile key (`ad_x2_<product>__<age>_<day>_<daypart>`, 128 videos): age (18–34 / 35 or older) changes the call to action, weekday/weekend the headline, daytime/evening one line on the end card (e.g. matinee vs. evening performances); none names the answer. Only this text differs: the scene (always drawn by day), product, music and timing are the same in every version, so a participant's ad does not depend on their cell, and the cell changes only the explanation. They are built by `scripts/generate_ads_exp2.py`, where each product also has the description and four example scenes used for matching.

**Which ad a participant sees** is decided in two steps when they open a clip:

1. *Product, from the clip.* Among the products in the clip's row, each is scored by how well it fits the clip's scene (the 60 s before the break at 240 s), in two ways:
   - *caption*: a local vision–language model (Qwen3-VL 8B) describes the scene, without colours or film style: one sentence per frame (every 6 s; title cards and text-only frames are dropped) and one description of the whole scene with its themes; optionally the dialogue, transcribed with Whisper, is given to it as context. These texts are compared with the product's description and example scenes (text embeddings, Qwen3-Embedding). This compares content, so a black-and-white or animated film is not matched on its look.
   - *image*: the frames themselves (every 3 s) are compared with the same product texts (image–text embeddings, SigLIP 2).

   Each product's similarity is turned into a z-score against its own mean and SD over all clips, so a product that is close to every clip does not win everywhere; the two spaces are averaged (`exp2.selection.spaces`), and the product is drawn with probability ∝ exp(score / `temperature`), so near-ties split about evenly and clear winners almost always win.
2. *Version, from the questionnaire.* The three profile answers (age, mostly weekdays or weekends, daytime or evening) pick that product's version. If an answer is missing, any version of the product is shown and the session is flagged `ad_fallback`.

The vectors and calibration are precomputed in `config/exp2_embeddings.json` by `scripts/exp2_match.py`, so the study server needs no model; every score, per space, every probability and the profile key are logged with the session. The models run locally (Ollama, Hugging Face, Whisper); the descriptions, transcripts, embeddings and a manifest for replication are saved per run in `data/embeddings/`. The live file comes from run `exp2_match_v8`, a full `exp2_match.py` run with dialogue that reuses run v3's frame and scene descriptions for the clips v3 already had and describes the two newer clips (`things_to_come`, `most_dangerous_game`) afresh; the run folder is in `data/embeddings/`, and [TESTING.md](TESTING.md) has the command.

**Caveat on the fit.** The products' example scenes were written knowing the clips, so the model's fit is not independent evidence that an ad fits its clip; that comes from the human ratings in the pilot (`pilot/exp2_fit_pairs.csv`).

**Still placeholders:** all explanation texts (`"draft": true`), the ad wording and products (including the scenes used for matching, see the caveat above), the selection weights and temperature, and the target per cell (32). Exp 2 test steps are in [TESTING.md](TESTING.md).

---

## Test sessions and launch checklist

Add `&test=1` to any URL (e.g. `http://localhost:8000/?cond=A0&test=1`) to mark the session as test data. Test sessions are excluded from real balancing, from the admin balance panels and from the default data download, and are shown with a **TEST** badge in the admin session list.

**Before recruiting:**

1. Set `prolific_completion_url` in `config/experiment.json` to the completion URL from Prolific. While it is empty, the final screen tells participants to close the tab.
2. Clear the database: `python scripts/purge_sessions.py --all` (or `--test-only` to remove only test sessions). Both ask for confirmation; `--yes` skips it.

---

## Questionnaire

Implemented in [`static/survey.js`](static/survey.js); every item requires an answer.

### Before the video (4 pages)

**Consent** — six required checkboxes: `consent_read`, `consent_age`, `consent_voluntary`, `consent_data`, `consent_deletion` (within 14 days), `consent_publication`.

**Demographics** — `age` (5 bands), `gender` (4 options), `vod_freq` (5 options).

**Persuasion knowledge** — written for this study, informed by Friestad & Wright (1994); 1–7 agreement.

| Item | Statement |
|---|---|
| `pk_1` | Advertisers try to get people to buy things they don't really need. |
| `pk_2` | When I see an ad, I can tell it is designed to persuade me. |
| `pk_3` | I understand the techniques that advertisers use to influence people. |

**Privacy concern** — adapted from IUIPC (Malhotra et al. 2004), 3 items per subscale; 1–7 agreement. Collection items are verbatim; awareness items keep Malhotra's normative wording, simplified; `iuipc_ctl_3` follows Malhotra, `iuipc_ctl_1`–`2` are newly written.

| Item | Subscale | Statement |
|---|---|---|
| `iuipc_col_1` | Collection | It bothers me to give personal information to so many online companies. |
| `iuipc_col_2` | Collection | I am concerned that online companies are collecting too much personal information about me. |
| `iuipc_col_3` | Collection | When online companies ask me for personal information, I sometimes think twice before providing it. |
| `iuipc_ctl_1` | Control | Online companies should be required to get my permission before using my personal information for any purpose. |
| `iuipc_ctl_2` | Control | I want to have complete control over what online companies do with my personal information. |
| `iuipc_ctl_3` | Control | Consumer online privacy is really a matter of consumers' right to exercise control over how their information is collected, used, and shared. |
| `iuipc_awa_1` | Awareness | Online companies should clearly disclose how they use the personal information they collect from me. |
| `iuipc_awa_2` | Awareness | Online companies' privacy policies should be clear and easy to find. |
| `iuipc_awa_3` | Awareness | It is very important to me to be aware of what online companies do with my personal information. |
| `attn_pre` | — | Attention check: select "Agree" (6) |

### After the video (5 pages)

**Intrusiveness** — Li, Edwards & Lee (2002), verbatim: one stem, *"When the ad played, I thought it was…"* (the original says "popped-up"), then the seven adjectives as a grid; 1–7 agreement.

| `int_7` | `int_4` | `int_2` | `int_6` | `int_1` | `int_3` | `int_5` |
|---|---|---|---|---|---|---|
| distracting | disturbing | forced | interfering | intrusive | invasive | obtrusive |

**Irritation** (Experiment 1 only) — written for this study; 1–7 agreement.

| Item | Statement |
|---|---|
| `irr_1` | I found the ad irritating. |
| `irr_2` | I found the ad annoying. |
| `irr_3` | I found the ad frustrating. |
| `irr_4` | I found the ad unpleasant. |
| `irr_5` | I was bothered by the ad. |

**Attitudes** — `sat_1` (Likert: *Overall, I was satisfied with the viewing experience*); attitude toward the ad `ad_att_1`–`3` and toward the platform `plat_att_1`–`3` (semantic differentials: bad–good, unfavourable–favourable, negative–positive / untrustworthy–trustworthy).

**Perceived ad-content fit and skip intention** — 1–7 agreement.

| Item | Statement |
|---|---|
| `rel_1` | The advertised product was relevant to the video I watched. |
| `rel_2` | The ad fit well with the content I chose. |
| `rel_3` | It made sense to show this particular ad with this video. |
| `skip_1` | If I could have skipped this ad, I would have. |
| `attn_post` | Attention check: select "Somewhat agree" (5) |

**Perceived control and checks** — all conditions.

| Item | Type | Question |
|---|---|---|
| `ctrl_1` | 1–7 | I felt in control of when the ad played. |
| `ctrl_2` | 1–7 | It was up to me how the ad fit into my viewing. |
| `ctrl_3` | 1–7 | I had a say in how the advertising interrupted my video. |
| `manip_ad_seen` | Radio | Did an ad play at any point while you were watching? |
| `manip_prior_ad` | Radio | Had you seen this specific advertisement before today? |
| `manip_relevance` | 1–7 | The ad appeared to be chosen based on the type of video I watched. |
| `track_1` | 1–7 | This ad seemed to use personal information about me, beyond the video I chose. |
| `track_2` | 1–7 | Seeing this ad made me feel watched by the service. |

`ctrl_1`–`3` are the control manipulation check and mediator; `manip_relevance` is the relevance manipulation check; `rel_1`–`3` measure perceived fit (the relevance mediator); `track_1`–`2` are exploratory. See the pre-registration for how each is analysed.

---

## Configuration

`config/experiment.json` is read on every request; no restart needed.

| Setting | Value | Effect |
|---|---|---|
| `condition_assignment_mode` | `balanced` | Balanced assignment (also `random`, `fixed`) |
| `random_pool` | `["A0","A1","A2","A3"]` | Conditions that balancing assigns |
| `content_version` | `short` | Serve the 8-min clips from `static/content_short/` |
| `allow_return_to_catalogue` | `false` | Opening a video is final; `true` restores the *← Browse* button (usable until the ad starts) |
| `catalog.hero` | `random` | Featured title chosen per participant; a title ID fixes it |
| `prolific_completion_url` | `""` | Prolific completion link shown on the final screen |
| `active_experiment` | `exp1` | Which experiment the plain study link assigns; `exp2` for Experiment 2 |
| `exp2.explanation_layout` | `button` | Exp 2 explanation layout: `banner`, `button`, `panel` or `after` (see [switching](#switching-experiments-and-explanation-layouts)) |
| `exp2.after_card_seconds` | `5` | How long the `after` card stays before the video resumes by itself |

Each condition's ad slot has `ad_relevance`: `balanced` (the server assigns the arm; used by A0–A3), `relevant` or `irrelevant`. To add a creative, add it to `config/ad_library.json` with one of the four category IDs and generate its MP4 into `static/ads/`.

---

## Deployment

Assets are built locally and copied to the server; the server never downloads anything.

1. **Build** on your machine: the three commands under [Content and ad videos](#content-and-ad-videos). Don't skip `trim_content.py`: the player serves only `static/content_short/`. Thumbnails are already committed in `static/posters/` (`download_posters.py` rebuilds them).
2. **Transfer** the repository with the populated `static/` folder; the full-length `static/content/` and your local database are not needed:
   ```bash
   rsync -av --exclude 'static/content/' --exclude 'data/events.sqlite' ./ user@server:/srv/avod-lab/
   ```
3. **Run**:
   ```bash
   pip install -r requirements.txt
   export ADMIN_TOKEN="$(openssl rand -hex 24)"
   gunicorn -w 4 -b 0.0.0.0:8000 app:app
   ```
   Keep `data/` on a persistent volume. Turn off IP logging in the web server's access logs: participants are told no IP address is collected.

Then work through the [launch checklist](#test-sessions-and-launch-checklist).

---

## Project layout

```
avod-lab/
├── app.py                      Flask backend: assignment, event log, admin, data export
├── TESTING.md                  Manual QA checklist and export columns
├── requirements.txt            Server dependencies
├── requirements-build.txt      Asset-building dependencies (local only)
├── pilot/                      Survey-code maps for the ad-relevance pilots
├── config/
│   ├── experiment.json         Conditions, catalogue, study settings (incl. the exp2 block)
│   ├── exp2_embeddings.json    Exp 2 clip and product vectors for the live product choice
│   ├── ad_library.json         The 16 Exp 1 ads and the 128 Exp 2 versions
│   └── explanations.json       Exp 2 explanation texts (drafts)
├── static/
│   ├── app.js                  Session, view routing, surveys around the video
│   ├── survey.js               Questionnaires
│   ├── browse.js               Catalogue
│   ├── player.js               Video, ad scheduling, ad selection
│   ├── ads/ content/ content_short/   Video files (not in git)
│   ├── posters/                Catalogue thumbnails
│   └── style.css
├── templates/                  index.html (participant), admin.html, session.html
└── scripts/
    ├── generate_ads_v3.py      Builds the 16 Exp 1 ads (with ad_audio.py)
    ├── generate_ads_exp2.py    Builds the 128 Exp 2 versions (16 products × 8; draft wording); --update-library switches them in
    ├── download_all.py         Downloads content videos
    ├── trim_content.py         Makes the 8-min copies
    ├── download_posters.py     Rebuilds thumbnails
    ├── check_pilot.py          Checks an ad-relevance pilot export against the selection logic
    ├── exp2_match.py           Builds config/exp2_embeddings.json: scene descriptions, embeddings, calibration (requirements-embeddings.txt)
    ├── rematch_products.py     Re-embeds only the products against an earlier run's clip vectors
    ├── scene_embeddings.py     Offline clip–ad fit, scene words and saved embeddings for Exp 2 (requirements-embeddings.txt)
    └── purge_sessions.py       Deletes test or all sessions
```
