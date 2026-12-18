# Testing pipeline

Manual QA checklist for verifying a build before running real participants. See [README.md](README.md) for setup and configuration.

> **Always append `&test=1`** to the participant URLs below. It tags the session as test data so it stays out of real participants' balancing, the cell-balance panel and the default CSV export — see [Test sessions and launch checklist](README.md#test-sessions-and-launch-checklist). Finish with [step 7](#7-clear-test-data-before-going-live).

---

### 1. Pre-flight check (run once)

```bash
python app.py &
curl -s http://localhost:8000/healthz          # → {"ok": true, ...}
curl -s http://localhost:8000/admin?token=dev-admin-token | grep "AVOD-Lab"
kill %1
```

### 2. Per-condition smoke test

Run the following checklist for **each of A0–A3**. Open the URL in a fresh private/incognito window each time so you get a clean session.

```
http://localhost:8000/?cond=A0&test=1   (repeat for A1, A2, A3)
```

**Step-by-step checklist**

| # | Step | What to verify |
|---|------|----------------|
| 1 | Intro screen loads | Study title and intro text visible; "Begin" button present |
| 2 | Click **Begin** | Pre-survey appears; consent form shown first; page counter shows "1 / 4" |
| 3 | Complete **Demographics** page | Age, gender, VOD frequency — all required; "Next" blocked if any missing |
| 4 | Complete **Persuasion knowledge** page | 3 × 7-point Likert items |
| 5 | Complete **Privacy concern** page | 9 × IUIPC items (3 per subscale) + 1 attention check (select "Agree" = 6) |
| 6 | Browse screen appears | Hero tile and catalogue rows visible |
| 7 | Click a title | Player screen opens; "Now watching" label correct |
| 8 | *(A0)* Watch clip to end | 15-second post-roll ad plays; countdown visible; ad ends; post-survey appears |
| 8 | *(A1)* Click Play | 15-second pre-roll plays first; countdown visible; ad ends; content begins |
| 8 | *(A2)* Watch to midpoint | Content pauses; 15-second mid-roll plays; content resumes |
| 8 | *(A3)* Open title | Timing-choice gate appears over the player (before playback starts); click one of the three buttons → gate hides, ad plays at chosen moment, content plays around it |
| 9 | Ad completes → post-survey appears | Page counter shows "1 / 5"; A3 verify the chosen timing fired correctly |
| 10 | Complete **Intrusiveness** page | 7 × 7-point items |
| 11 | Complete **Irritation** page | 5 × 7-point items |
| 12 | Complete **Attitudes** page | Satisfaction + 3 ad-attitude + 3 platform-attitude semantic differentials |
| 13 | Complete **Perceived fit + skip intention** page | `rel_1`–`rel_3` (ad-content fit) + skip item + attention check (select "Somewhat agree" = 5) |
| 14 | Complete **Manipulation checks** page | All: `ctrl_1`–`ctrl_3` (perceived control) + ad-seen + prior-exposure + relevance |
| 15 | Click **Submit** | Debriefing screen appears |
| 16 | Admin panel | Session visible with a red **TEST** badge; condition code correct; `n_events` > 20 |

### 3. Timing-choice gate — A3

```
http://localhost:8000/?cond=A3&test=1
```

1. Complete the pre-survey and click a title.
2. Verify the timing-choice gate appears over the player (before any content starts).
3. Click each option in separate runs and confirm:
   - **Before the video** → 15s ad plays first, then content starts
   - **In the middle** → content plays to ~50%, pauses, ad plays, content resumes
   - **After the video** → content plays to end, then ad plays
4. Confirm `ad_timing_chosen` event appears in the admin drill-down with the correct `choice` value.
5. Confirm the post-survey appears after the ad completes in all three paths.

### 4. Attention check verification

After completing a survey with **wrong** answers on the attention-check items, open the admin and drill into the session. In the `survey_page` events, verify:

```json
{ "attn_pre_pass": false }     // if wrong answer given on pre-survey (privacy page, "Agree" = 6)
{ "attn_orient_pass": false }  // Exp 2 only: cognitive-orientation page ("Disagree" = 2)
{ "attn_post_pass": false }    // if wrong answer given on post-survey (ad-fit page, "Somewhat agree" = 5)
```

Participants who fail both checks should be flagged for exclusion per the pre-registered criteria.

### 5. Cell balance check

```
http://localhost:8000/admin?token=dev-admin-token
```

**5a — confirm test sessions are excluded.** After the runs above, the admin page should show a red **TEST** badge on each of those sessions and a count in the header ("N test sessions excluded"). The **timing balance** panel should still read **0** for every condition — test sessions are filtered out of it on purpose, so that QA runs never skew assignment for real participants.

**5b — confirm balance itself works.** Test sessions are balanced among themselves, so this works with tagged sessions. Open the URL without `?cond=` eight times in fresh private windows and click through to the browse screen:

```
http://localhost:8000/?test=1
```

In the admin session list the eight should spread over A0–A3, two each, with both a relevant and an irrelevant session in every condition and the "Source" badge reading **balanced**. They should never all land in one cell.

For per-session detail, the data file's `ad_effective_relevance` column records the arm each ad was actually drawn for (use the *including test* link):

```
http://localhost:8000/admin/export_participants.csv?token=dev-admin-token&include_test=1
```

### 6. CSV export and event schema

The admin page's **Downloads** card has one file, *All data*, as *real sessions* or *including test*. It is one row per session, ready for analysis without joins:

- **Assignment:** `condition`, `condition_source` (`override` marks a `?cond=` link), `ad_relevance_arm`, `is_test`, `created_at`, `video_opened_at`, `post_survey_complete` (1/0) and `completed_at`.
- **Behaviour, derived from the event log:** `hero_title` (the randomly featured title at the top of the catalogue), `title_watched`, `watch_duration_sec`, `ad_id_shown`, `ad_category`, `ad_effective_relevance`, `ad_placement`, `ad_start_t_content` (where in the clip the ad began), `ad_view_duration_sec`, `ad_end_reason`, `ad_timing_chosen` (A3), `ad_skipped`, `attn_pre_pass`, `attn_post_pass` (Exp 2 also `attn_orient_pass`), `n_back_blocked`, `n_load_errors` and `debrief_comment` (the optional comment on the final screen).
- **Every survey answer** as its own column.
- **`events_json`:** the session's complete event log (timestamps, kind and payload of every event), for any check not covered above.

Test sessions (`?test=1`) are excluded; the *including test* link keeps them — see [Test sessions and launch checklist](README.md#test-sessions-and-launch-checklist) in the README.

```
http://localhost:8000/admin/export_participants.csv?token=dev-admin-token
http://localhost:8000/admin/export_participants.csv?token=dev-admin-token&include_test=1
```

`events_json` can exceed Excel's 32,767-character cell limit for long sessions; read the file with R or pandas rather than Excel if you need it.

The `sessions` table also has an `ad_relevance_arm` column (`"relevant"` or `"irrelevant"`) that records the balanced relevance assignment.

Events logged per session:

| kind | when fired |
|------|-----------|
| `session_start` | Session created |
| `survey_page` | Each survey page submitted |
| `survey_complete` | Pre- or post-survey finished |
| `browse_open` | Participant reaches catalogue |
| `tile_click` | Title selected |
| `watch_start` / `watch_end` | Player opens / closes |
| `content_play` / `content_pause` / `content_seek` | Playback events |
| `content_ended` | Main clip finished |
| `ad_start` / `ad_end` | Ad playback — payload includes `ad_id`, `category`, `effective_relevance` |
| `timing_gate_shown` | A3: timing-choice gate displayed (start of deliberation window) |
| `ad_timing_chosen` | A3: participant picked a timing (payload: `choice` = preroll / midroll / postroll); latency = this ts − `timing_gate_shown` ts |
| `ad_prompt_shown` / `ad_prompt_clicked` / `ad_prompt_declined` | Exp-2 B-series user-initiated CTA events |
| `ad_schedule_resolved` | Mid-roll timing computed |
| `banner_shown` / `banner_hidden` / `banner_click` | Explanation/sponsor banner |
| `page_unload` | Browser tab closed / navigated away |

### 7. Clear test data before going live

QA leaves two kinds of rows behind: the tagged ones from steps 2–4 and the untagged ones from step 5b. Wipe both so the study starts from an empty database:

```bash
python scripts/purge_sessions.py --all
```

Confirm it worked — the balance panel should read 0 across the board and the header should report no test sessions:

```
http://localhost:8000/admin?token=dev-admin-token
```

If you only want to drop the tagged QA runs and keep real data (i.e. you are testing *during* a live study), use `--test-only` instead.

---

## Experiment 2 (explanations)

Experiment 2 has seven cells (B0, B1m, B1x, B1g, B2m, B2x, B2g), each with one forced mid-roll. In every cell the ad version is chosen from the clip's genre **and** three answers (`age`, `vod_days`, `vod_time`); only the explanation differs. Set `"active_experiment": "exp2"` in `config/experiment.json` to run it. A session is marked as Exp 2 at start but is assigned its cell only when the questionnaire before the video is complete (before the catalogue shows), balanced over the seven cells **within the participant's orientation group**, so every group gets matched, mismatched and generic in equal shares; ties go to the cell with the fewest sessions overall. Sessions abandoned before that get no cell. For testing: `?cond=exp2&test=1` runs that assignment, and `?cond=<cell>&test=1` forces a cell.

Still placeholders (marked in the files): all explanation texts (`config/explanations.json`, `"draft": true`), the products and their wording, including the scenes used for matching (`PRODUCTS` in `scripts/generate_ads_exp2.py`), and the selection settings (`exp2.selection`).

### 8. Run each cell with different answers

```
http://localhost:8000/?cond=B1m&test=1
```

For each cell, vary age, the two viewing-habit questions and the orientation answers, pick clips from different rows, and check in the session view (`/admin/session/<id>`, event `exp2_ad_resolved`):

1. **Ad version = clip match + profile.** `product_id` is one of the products in the clip's row, drawn with the logged `selection_probabilities` (computed from `selection_scores`, the weighted average of `selection_scores_by_space`), and `exp2_ad_id` is `<product_id>__<age_band>_<day_type>_<daypart>`; `ad_start` plays that ID. Opening the same clip in several sessions shows the split: a product with probability 0.9 should appear about 9 times in 10.
2. **The explanation cites exactly what chose the ad.** Content-based cells (B1·) say the ad matches the video's scenes and name its genre, and no answers; user-based cells (B2·) name the three profile details (age group, viewing days, time of day) without their values, and never the genre or gender. B0 shows no explanation and skips the explanation-quality page.
3. **Mismatched flips both dimensions.** With the same orientation answers, B·m and B·x give opposite `style_shown` on both parts (e.g. `elab-high_decision-support` vs `elab-low_persuasive`); B·g always shows `generic`.

With the TORS norms converted to 1–7 (means 5.24 / 5.66 / 5.14 for need for cognition / scepticism / susceptibility, cut-off 0 = their sample mean): the three `nfc_` items are **reverse-scored**, so answering **1** to the `nfc_` items, 7 to the `skep_` items and 1 to the `susc_` items gives `elab-high_pers-low`; 7 on `nfc_`, 1 on `skep_` and 7 on `susc_` gives `elab-low_pers-high`. A 5 on susceptibility is *below* their mean, so it counts as low.

### 8b. Assignment within orientation groups

Run `?cond=exp2&test=1` several times with orientation answers that put sessions in different groups (1s on `nfc_`, 7s on `skep_`, 1s on `susc_` → `elab-high_pers-low`; 7s on `nfc_`, 1s on `skep_`, 7s on `susc_` → `elab-low_pers-high`). Each session gets an `exp2_cell_assigned` event before the catalogue opens, and within each group the seven cells fill evenly (7 sessions in a group → one per cell). With `active_experiment` set to `exp2`, the admin page shows the counts by group × cell for real sessions.

### 9. Explanation layout

Four layouts (README, *Switching experiments and explanation layouts*); try each with `&layout=`, e.g. `/?cond=B1m&test=1&layout=after`:

- `banner`: the explanation sits over the lower part of the ad for the whole ad and disappears with it.
- `button`: a *Why this ad?* button on the ad opens a popover; `banner_click` and `banner_closed` with `open_ms` are logged.
- `panel`: a panel beside the player for the whole ad.
- `after`: nothing during the ad; when it ends, a card with the explanation and “Your video resumes in 5 s”. The video stays paused under it and resumes by itself after `exp2.after_card_seconds`, or at once on **Resume now**; `banner_closed` logs `open_ms` and `reason` (`timer` or `resume_now`).

In every layout B0 shows nothing. In the data download the row has `explanation_layout`, `explanation_layout_source` (`config` or `override`), `explanation_text`, `style_shown`, `why_clicks` and `why_open_ms`. The admin drop-down (Experiment 2 → *Settings*) changes the default for new sessions. The Experiment 2 columns appear only when the download contains Experiment 2 sessions, so an Experiment 1 download keeps its columns.

### 10. Experiment 1 is unaffected

Run A0–A3 as in steps 2–3: pages, events and download columns are the same as before Experiment 2 was added.

### Rendering the Exp 2 ads

`scripts/generate_ads_exp2.py` renders the 128 versions (16 products × 8; all by default, or `--only <id> …`; `--list` prints the IDs; `--stills DIR` writes preview frames instead of videos). After rendering, `--update-library` points each version whose video now exists in `static/ads/` at it and clears its `placeholder` flag; versions not rendered yet play an Exp 1 ad from the same row.

### Updating the selection vectors

After changing clips or a product's `description` or `scenes` (`PRODUCTS` in `scripts/generate_ads_exp2.py`), rebuild the vectors the live selection uses. It needs `.venv-embeddings` (from `requirements-embeddings.txt`) and Ollama with two local models (`ollama pull qwen3-vl:8b-instruct && ollama pull qwen3-embedding:4b`); nothing leaves the machine. Describing the frames takes about half an hour.

```bash
.venv-embeddings/bin/python scripts/exp2_match.py                    # → config/exp2_embeddings.json + data/embeddings/<run>/
.venv-embeddings/bin/python scripts/exp2_match.py --reuse-captions data/embeddings/<run>/captions.json   # only product texts changed: reuse the frame descriptions
.venv-embeddings/bin/python scripts/rematch_products.py data/embeddings/<run>/exp2_embeddings.json <new_run>   # only product texts changed: reuse that run's clip vectors exactly, re-embed the products
.venv-embeddings/bin/python scripts/exp2_match.py --preview-only     # table of pick probabilities under the current exp2.selection settings
.venv-embeddings/bin/python scripts/exp2_match.py --transcribe       # also transcribe the scene's dialogue (Whisper, local) and give it to the scene description
.venv-embeddings/bin/python scripts/exp2_match.py --run-name test_x --out data/embeddings/test_x/exp2_embeddings.json   # try a variant without touching the live file
```

**The live file** is run `exp2_match_v8`: `exp2_match.py --transcribe --reuse-captions data/embeddings/exp2_match_v3/captions.json --run-name exp2_match_v8 --out data/embeddings/exp2_match_v8/exp2_embeddings.json`, which reuses v3's descriptions for the clips it had and describes the two newer clips afresh. Its descriptions, vectors, previews and manifest are in `data/embeddings/exp2_match_v8/`. The new clips' descriptions come from the vision model, so to rebuild the live file exactly, reuse v8's `captions.json` rather than describing them again.

`--caption-text frames|scene|both` (default `both`) sets which descriptions make up the caption vector: the one-sentence frame descriptions, the whole-scene description, or their average. Before making a new run live, compare its `selection_preview.csv` with the current one.

The run folder holds the frame and scene descriptions and any transcript (`captions.json`), all vectors (`embeddings.npz`), clip × product scores per space (`scores.csv`), the pick probabilities per clip (`selection_preview.csv`) and a manifest (models with Ollama digests, prompts, sampling, git commit, video hashes). After changing `exp2.selection` (weights, `temperature`), `--preview-only` shows the effect without recomputing anything.

### Offline: scene fit

`scripts/scene_embeddings.py` (dependencies in `requirements-embeddings.txt`) samples each clip's scene before the mid-roll and each Exp 2 ad version, embeds them with an open image–text model (`--backend open_clip|siglip --model …`), and writes `data/scene_fit.csv` (clip–ad cosine similarity) and `data/scene_descriptions.json` (top-matching words per clip and row). For replication, each run also saves the embeddings themselves in `data/embeddings/<run>/`: `embeddings.npz` (every frame vector with its owner and timestamp, the averaged clip and ad vectors, the vocabulary's text vectors) and `manifest.json` (model and package versions, git commit, command, sampling settings, frame times and a SHA-256 of every video used). It calls no external service.
