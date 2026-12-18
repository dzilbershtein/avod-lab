"""
AVOD-Lab backend.

Serves the streaming-catalogue stimulus, assigns each session a condition
and an ad-relevance arm by balanced minimisation, and logs every behavioural
and survey event the client emits to a SQLite database.

Run locally:
    pip install -r requirements.txt
    python app.py

Hosting:
    gunicorn -w 4 -b 0.0.0.0:8000 app:app
    (behind nginx or a managed PaaS — see README)
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
import random
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import (
    Flask,
    Response,
    abort,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

# --------------------------------------------------------------------------- #
#  Paths and config
# --------------------------------------------------------------------------- #

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config" / "experiment.json"
AD_LIBRARY_PATH = BASE_DIR / "config" / "ad_library.json"
EXPLANATIONS_PATH = BASE_DIR / "config" / "explanations.json"
DB_PATH = BASE_DIR / "data" / "events.sqlite"

app = Flask(__name__, static_folder="static", template_folder="templates")
app.config["JSON_SORT_KEYS"] = False
app.config["MAX_CONTENT_LENGTH"] = 1 * 1024 * 1024  # 1 MB per event POST is plenty

# Very simple admin token — replace in production.
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "dev-admin-token")

# A session counts toward balanced assignment once it has completed the
# post-survey, or while it may still be in progress: for this many minutes
# after the participant opened a video, or, before they have opened one, after
# the session started. Past that it is treated as abandoned and stops counting,
# so drop-outs do not leave their cell over-filled. From opening a video, the
# 8-minute clip, the ad and the post-survey take about 12 minutes.
ABANDON_AFTER_MIN = 30


def _counted_sql(alias: str = "") -> tuple[str, list]:
    """SQL condition (and its parameter) selecting sessions that count toward balance."""
    p = f"{alias}." if alias else ""
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=ABANDON_AFTER_MIN)).isoformat(
        timespec="seconds")
    return (f"({p}completed_at IS NOT NULL OR "
            f"COALESCE({p}video_opened_at, {p}created_at) >= ?)", [cutoff])


def load_config(
    condition_override: str | None = None,
    db: sqlite3.Connection | None = None,
    is_test: int = 0,
) -> dict:
    """Load experiment.json and resolve the session's condition.

    The active condition's ad slots are copied into cfg["ads"] (the shape
    the client expects); the player picks the creative for each slot from
    the ad library. Resolution order:

        1. `condition_override` (the `?cond=A2` query param) wins if it
           names a known condition, and the choice is flagged in cfg.
        2. ``condition_assignment_mode == "balanced"`` picks the arm with
           the fewest counted sessions (minimisation; see ABANDON_AFTER_MIN);
           requires *db*. Real
           sessions are balanced against real ones and test sessions against
           test ones, so testing neither skews the study nor gets stuck in
           whichever cell the real data leaves emptiest.
        3. ``condition_assignment_mode == "random"`` picks uniformly from
           ``random_pool`` (or all condition keys).
        4. Otherwise the static ``active_condition`` is used.
    """
    with CONFIG_PATH.open() as f:
        cfg = json.load(f)
    cfg["_ad_library"] = _load_ad_library()  # the player draws creatives from it

    conditions = cfg["conditions"]
    # Experiment 2: the session is marked as Exp 2 here, but its cell is only
    # assigned once the pre-survey is complete (/api/exp2/assign), balanced
    # within the participant's orientation group. ?cond=exp2 starts such a
    # session for testing; ?cond=<cell> still forces a cell.
    forced = condition_override and isinstance(conditions.get(condition_override), dict)
    if condition_override == "exp2" or (not forced and cfg.get("active_experiment") == "exp2"):
        slot = next(c for c in conditions.values()
                    if isinstance(c, dict) and c.get("experiment") == "exp2")["ads"]
        cfg["experiment"] = "exp2"
        cfg["exp2_cell"] = None
        cfg["active_condition_resolved"] = None
        cfg["active_condition_source"] = "exp2_pending"
        cfg["ads"] = [dict(s) for s in slot]
        return cfg
    chosen, source = _pick_condition(cfg, conditions, condition_override, db=db, is_test=is_test)
    cond_def = conditions.get(chosen, {})
    cfg["active_condition_resolved"] = chosen
    cfg["active_condition_source"] = source  # "override"|"balanced"|"random"|"fixed"
    cfg["active_condition_label"] = cond_def.get("label", chosen)
    cfg["active_condition_description"] = cond_def.get("description", "")
    base_label = cfg.get("condition_label", "phase2b")
    # Stamp the resolved code into the persisted condition_label so the
    # CSV export and admin views show which arm a session was on.
    if not base_label.endswith(f"-{chosen}"):
        cfg["condition_label"] = f"{base_label}-{chosen}"
    cfg["ads"] = [dict(slot) for slot in cond_def.get("ads", [])]
    if cond_def.get("experiment") == "exp2":  # a cell forced with ?cond=
        cfg["experiment"] = "exp2"
        cfg["exp2_cell"] = _exp2_cell_info(cfg, chosen)

    # Resolve ad_relevance arm if any ad slot uses "balanced" or "random".
    # Stored in cfg so the client player can use it without re-rolling.
    uses_dynamic_relevance = any(
        slot.get("ad_relevance") in ("balanced", "random")
        for slot in cond_def.get("ads", [])
    )
    if uses_dynamic_relevance:
        arm, arm_source = _pick_ad_relevance(chosen, db=db, is_test=is_test)
        cfg["resolved_ad_relevance"] = arm
        cfg["resolved_ad_relevance_source"] = arm_source
    return cfg


def _pick_condition(
    cfg: dict,
    conditions: dict,
    override: str | None,
    db: sqlite3.Connection | None = None,
    is_test: int = 0,
) -> tuple[str, str]:
    """Return (condition_id, source).

    source is one of: "override" | "balanced" | "random" | "fixed"
    """
    if override and isinstance(conditions.get(override), dict):
        return override, "override"

    mode = (cfg.get("condition_assignment_mode") or "fixed").lower()

    if mode == "balanced":
        pool = cfg.get("random_pool") or list(conditions.keys())
        pool = [c for c in pool if c in conditions]
        if pool and db is not None:
            counts = _count_condition_assignments(pool, db, is_test=is_test)
            min_n = min(counts.values())
            candidates = [c for c in pool if counts[c] == min_n]
            return random.choice(candidates), "balanced"
        # Fall back to simple random if DB is unavailable (e.g. GET / preview).
        if pool:
            return random.choice(pool), "random"

    if mode == "random":
        pool = cfg.get("random_pool") or list(conditions.keys())
        pool = [c for c in pool if c in conditions]
        if pool:
            return random.choice(pool), "random"

    fixed = cfg.get("active_condition")
    if fixed and fixed in conditions:
        return fixed, "fixed"
    # Last-resort fallback — first declared condition.
    return next(iter(conditions)), "fixed"


def _pick_ad_relevance(
    condition: str,
    db: sqlite3.Connection | None,
    is_test: int = 0,
) -> tuple[str, str]:
    """Return (arm, source) where arm is 'relevant' or 'irrelevant'.

    Uses balanced minimisation within each placement condition so that
    the (condition × relevance) cell counts stay as equal as possible
    across the study.  Falls back to simple random when the DB is not
    available (e.g. the preview GET / request before session start).
    """
    if db is None:
        return random.choice(["relevant", "irrelevant"]), "random"
    counts: dict[str, int] = {"relevant": 0, "irrelevant": 0}
    counted, params = _counted_sql()
    rows = db.execute(
        "SELECT ad_relevance_arm, COUNT(*) AS n FROM sessions "
        "WHERE condition = ? AND ad_relevance_arm IN ('relevant', 'irrelevant') "
        f"AND COALESCE(is_test, 0) = ? AND {counted} "
        "GROUP BY ad_relevance_arm",
        (condition, is_test, *params),
    ).fetchall()
    for row in rows:
        if row["ad_relevance_arm"] in counts:
            counts[row["ad_relevance_arm"]] = row["n"]
    min_n = min(counts.values())
    candidates = [k for k, v in counts.items() if v == min_n]
    return random.choice(candidates), "balanced"


def _count_condition_assignments(
    pool: list, db: sqlite3.Connection, is_test: int = 0
) -> dict:
    """Return {condition_code: n_sessions} for every code in pool.

    Counts real sessions by default, or test sessions when is_test=1, and
    skips abandoned ones (see ABANDON_AFTER_MIN).
    """
    counts = {c: 0 for c in pool}
    if not pool:
        return counts
    placeholders = ",".join("?" * len(pool))
    counted, params = _counted_sql()
    rows = db.execute(
        f"SELECT condition, COUNT(*) AS n FROM sessions "
        f"WHERE condition IN ({placeholders}) AND COALESCE(is_test, 0) = ? AND {counted} "
        f"GROUP BY condition",
        [*pool, is_test, *params],
    ).fetchall()
    for row in rows:
        if row["condition"] in counts:
            counts[row["condition"]] = row["n"]
    return counts


def _load_ad_library() -> dict:
    if AD_LIBRARY_PATH.exists():
        with AD_LIBRARY_PATH.open() as f:
            return json.load(f)
    return {"categories": [], "ads": []}


# --------------------------------------------------------------------------- #
#  Database
# --------------------------------------------------------------------------- #


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(_: Exception | None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            id                   TEXT PRIMARY KEY,
            created_at           TEXT NOT NULL,
            user_agent           TEXT,
            condition_label      TEXT,
            condition            TEXT,
            condition_source     TEXT,
            ad_relevance_arm     TEXT,
            config_snapshot      TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS events (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id  TEXT NOT NULL,
            ts_server   TEXT NOT NULL,
            ts_client   REAL NOT NULL,
            kind        TEXT NOT NULL,
            payload     TEXT NOT NULL,
            FOREIGN KEY(session_id) REFERENCES sessions(id)
        );

        CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id);
        CREATE INDEX IF NOT EXISTS idx_events_kind    ON events(kind);
        """
    )
    # Migrations: add new columns and indexes to pre-existing databases.
    # Each statement is attempted independently; OperationalError means it
    # already exists, which is fine.
    for migration in [
        "ALTER TABLE sessions ADD COLUMN condition TEXT",
        "ALTER TABLE sessions ADD COLUMN condition_source TEXT",
        "ALTER TABLE sessions ADD COLUMN ad_relevance_arm TEXT",
        "ALTER TABLE sessions ADD COLUMN is_test INTEGER DEFAULT 0",
        "ALTER TABLE sessions ADD COLUMN completed_at TEXT",
        "ALTER TABLE sessions ADD COLUMN video_opened_at TEXT",
        "ALTER TABLE sessions ADD COLUMN exp2_state TEXT",
        "ALTER TABLE sessions ADD COLUMN exp2_group TEXT",
        "CREATE INDEX IF NOT EXISTS idx_sessions_exp2 ON sessions(exp2_group, condition)",
        "CREATE INDEX IF NOT EXISTS idx_sessions_cond ON sessions(condition)",
        "CREATE INDEX IF NOT EXISTS idx_sessions_rel  ON sessions(condition, ad_relevance_arm)",
    ]:
        try:
            conn.execute(migration)
        except sqlite3.OperationalError:
            pass  # column / index already exists
    # Backfill completion for sessions logged before completed_at existed.
    conn.execute(
        "UPDATE sessions SET completed_at = ("
        "  SELECT MIN(e.ts_server) FROM events e WHERE e.session_id = sessions.id "
        "  AND e.kind = 'survey_complete' AND json_extract(e.payload, '$.survey') = 'post'"
        ") WHERE completed_at IS NULL"
    )
    # Same for the time the first video was opened.
    conn.execute(
        "UPDATE sessions SET video_opened_at = ("
        "  SELECT substr(MIN(e.ts_server), 1, 19) || '+00:00' FROM events e "
        "  WHERE e.session_id = sessions.id AND e.kind = 'watch_start'"
        ") WHERE video_opened_at IS NULL"
    )
    conn.commit()
    conn.close()


# --------------------------------------------------------------------------- #
#  Routes — participant facing
# --------------------------------------------------------------------------- #


@app.route("/")
def index() -> str:
    """Render the player page.

    The condition resolved here is provisional — the random arm is finalised
    on /api/session/start so the experimenter sees the same condition the
    participant was actually assigned. The client refreshes cfg from the
    session_start response, so any difference is silently corrected.
    """
    cfg = load_config(condition_override=request.args.get("cond"))
    return render_template("index.html", config_json=json.dumps(cfg))


@app.post("/api/session/start")
def start_session():
    # URL param wins; JSON body is supported for parity with future fetch calls.
    body = request.get_json(silent=True) or {}
    override = request.args.get("cond") or body.get("cond")
    is_test = 1 if (request.args.get("test") or body.get("test")) in ("1", "true", True) else 0
    # Pass the DB so balanced assignment can query current cell counts.
    db = get_db()
    cfg = load_config(condition_override=override, db=db, is_test=is_test)
    sid = secrets.token_urlsafe(16)
    db.execute(
        "INSERT INTO sessions "
        "(id, created_at, user_agent, condition_label, condition, condition_source, "
        " ad_relevance_arm, is_test, config_snapshot) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            sid,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            request.headers.get("User-Agent", "")[:512],
            cfg.get("condition_label", "phase1-default"),
            cfg.get("active_condition_resolved"),       # clean code, e.g. "A2"
            cfg.get("active_condition_source"),         # "balanced"|"random"|"fixed"|"override"
            cfg.get("resolved_ad_relevance"),           # "relevant"|"irrelevant"|None
            is_test,
            json.dumps(cfg, separators=(",", ":")),
        ),
    )
    db.commit()
    return jsonify({"session_id": sid, "config": cfg, "is_test": bool(is_test)})


@app.post("/api/event")
def log_event():
    data = request.get_json(silent=True) or {}
    sid = data.get("session_id")
    kind = data.get("kind")
    payload = data.get("payload", {})
    ts_client = float(data.get("ts_client", time.time() * 1000))
    if not sid or not kind:
        abort(400, "session_id and kind required")

    db = get_db()
    row = db.execute("SELECT 1 FROM sessions WHERE id = ?", (sid,)).fetchone()
    if row is None:
        abort(404, "unknown session")

    now = datetime.now(timezone.utc)
    db.execute(
        "INSERT INTO events (session_id, ts_server, ts_client, kind, payload) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            sid,
            now.isoformat(timespec="milliseconds"),
            ts_client,
            kind,
            json.dumps(payload, separators=(",", ":")),
        ),
    )
    if kind == "watch_start":
        db.execute(
            "UPDATE sessions SET video_opened_at = ? WHERE id = ? AND video_opened_at IS NULL",
            (now.isoformat(timespec="seconds"), sid),
        )
    if kind == "survey_complete" and isinstance(payload, dict) and payload.get("survey") == "post":
        db.execute(
            "UPDATE sessions SET completed_at = ? WHERE id = ? AND completed_at IS NULL",
            (now.isoformat(timespec="seconds"), sid),
        )
    db.commit()
    return jsonify({"ok": True})


# --------------------------------------------------------------------------- #
#  Experiment 2 — profile, orientation, ad version and explanation
# --------------------------------------------------------------------------- #
#
# In every Exp 2 cell the ad version is chosen from the clip's genre AND three
# profile answers (age, vod_days, vod_time), so both explanation types are
# true. Only the explanation shown differs between cells. All of it is decided
# here, on the server, and logged on the session (sessions.exp2_state) and as
# events (exp2_profile_resolved, exp2_ad_resolved).


def _read_json(path: Path) -> dict:
    with path.open() as f:
        return json.load(f)


def _survey_responses(db: sqlite3.Connection, sid: str, survey: str = "pre") -> dict:
    """Answers given so far in one questionnaire, merged from its page events."""
    responses: dict = {}
    for row in db.execute(
        "SELECT payload FROM events WHERE session_id = ? AND kind = 'survey_page' ORDER BY id",
        (sid,),
    ):
        try:
            data = json.loads(row["payload"])
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict) and data.get("survey") == survey:
            responses.update(data.get("responses") or {})
    return responses


def _exp2_profile(exp2: dict, responses: dict) -> dict:
    """Profile key from the three answers: age band, day type, daypart."""
    maps = exp2.get("profile", {})
    return {
        "age_band": maps.get("age", {}).get(responses.get("age")),
        "day_type": maps.get("vod_days", {}).get(responses.get("vod_days")),
        "daypart": maps.get("vod_time", {}).get(responses.get("vod_time")),
    }


def _exp2_orientation(exp2: dict, responses: dict) -> dict:
    """Subscale means, z-scores (config constants), and the orientation group.

    elaboration = mean(z(nfc), z(skep)); persuasion = z(susc). Each is "high"
    when at or above its cut-off. The constants are the TORS norms
    (Schellingerhout et al., 2026) in exp2.orientation, fixed before launch.
    """
    ori = exp2.get("orientation", {})
    points = ori.get("scale_points", 7)
    reverse = set(ori.get("reverse_items", []))
    out: dict = {}
    z = {}
    for name, norm in ori.get("subscales", {}).items():
        vals = []
        for k, v in responses.items():
            if k.startswith(f"{name}_") and isinstance(v, (int, float)):
                vals.append(points + 1 - v if k in reverse else v)
        mean = sum(vals) / len(vals) if vals else None
        out[f"{name}_mean"] = mean
        z[name] = None if mean is None else (mean - norm["mean"]) / norm["sd"]
    elab = None if z.get("nfc") is None or z.get("skep") is None else (z["nfc"] + z["skep"]) / 2
    pers = z.get("susc")
    cut = ori.get("cutoffs", {})
    out.update({
        "elaboration_z": elab,
        "persuasion_z": pers,
        "elaboration_group": None if elab is None else ("high" if elab >= cut.get("elaboration", 0) else "low"),
        "persuasion_group": None if pers is None else ("high" if pers >= cut.get("persuasion", 0) else "low"),
    })
    out["orientation_group"] = (
        f"elab-{out['elaboration_group']}_pers-{out['persuasion_group']}"
        if out["elaboration_group"] and out["persuasion_group"] else None)
    return out


def _exp2_style(cell_style: str | None, orientation: dict) -> str | None:
    """Explanation style for a cell: matched to the viewer's orientation,
    mismatched (both dimensions flipped) or generic. None for B0."""
    if not cell_style:
        return None
    if cell_style == "generic":
        return "generic"
    elab, pers = orientation.get("elaboration_group"), orientation.get("persuasion_group")
    if not elab or not pers:
        return "generic"  # orientation unknown; logged as such on the session
    if cell_style == "mismatched":
        elab = "low" if elab == "high" else "high"
        pers = "low" if pers == "high" else "high"
    return f"elab-{elab}_{'persuasive' if pers == 'high' else 'decision-support'}"


def _session_row(db: sqlite3.Connection, sid: str):
    return db.execute(
        "SELECT condition, condition_source, is_test, exp2_state FROM sessions WHERE id = ?", (sid,)
    ).fetchone()


def _exp2_cell(cfg: dict, condition: str | None) -> dict | None:
    cond = (cfg.get("conditions") or {}).get(condition or "")
    return cond if isinstance(cond, dict) and cond.get("experiment") == "exp2" else None


def _exp2_cell_info(cfg: dict, code: str) -> dict:
    """What the browser needs to know about a cell (B0 skips the explanation pages)."""
    cell = _exp2_cell(cfg, code) or {}
    return {
        "code": code,
        "explanation_type": cell.get("explanation_type"),
        "explanation_style": cell.get("explanation_style"),
        "explanation_layout": _exp2_layout(cfg.get("exp2") or {}),
    }


# Experiment 2 explanation layouts (see README, "Explanation layouts").
EXP2_LAYOUTS = {
    "banner": "Banner on the ad, for the whole 15 seconds",
    "button": "'Why this ad?' button on the ad, opens on click",
    "panel": "Panel beside the player, for the whole ad",
    "after": "Card after the ad, before the video resumes",
}


def _exp2_layout(exp2: dict) -> str:
    layout = exp2.get("explanation_layout", "button")
    return layout if layout in EXP2_LAYOUTS else "button"


def _is_exp2_session(cfg: dict, row) -> bool:
    return row["condition_source"] == "exp2_pending" or _exp2_cell(cfg, row["condition"]) is not None


def _pick_exp2_cell(db: sqlite3.Connection, pool: list, group: str, is_test: int) -> str:
    """Balanced minimisation over the 7 cells within one orientation group.

    Fixed cut-offs make the groups unequal in size, so balancing works inside
    each group: every group gets matched, mismatched and generic in equal
    shares. Ties are broken by the fewest sessions in that cell overall, so the
    cells also stay even across groups, then at random. Counting follows the
    same rule as Experiment 1 (completed or in progress; abandoned sessions
    stop counting) and keeps real and test sessions apart.
    """
    counted, params = _counted_sql()
    placeholders = ",".join("?" * len(pool))

    def counts(extra_sql: str, extra: list) -> dict:
        c = {code: 0 for code in pool}
        for r in db.execute(
            f"SELECT condition, COUNT(*) AS n FROM sessions WHERE condition IN ({placeholders}) "
            f"AND COALESCE(is_test, 0) = ? AND {counted} {extra_sql} GROUP BY condition",
            [*pool, is_test, *params, *extra],
        ):
            c[r["condition"]] = r["n"]
        return c

    in_group = counts("AND exp2_group = ?", [group])
    overall = counts("", [])
    low = min(in_group.values())
    tied = [c for c in pool if in_group[c] == low]
    low_overall = min(overall[c] for c in tied)
    return random.choice([c for c in tied if overall[c] == low_overall])


def _exp2_assign(db: sqlite3.Connection, sid: str, now: datetime,
                 responses: dict | None = None) -> dict | None:
    """Profile, orientation, cell and style for an Exp 2 session.

    Called when the pre-survey is complete, before the catalogue shows. The
    cell is assigned the first time (unless forced with ?cond=); later calls
    only refresh the profile. Answers come from the logged survey pages, with
    the browser's copy of the pre-survey filling any page not yet logged.
    """
    row = _session_row(db, sid)
    if row is None:
        return None
    cfg = _read_json(CONFIG_PATH)
    if not _is_exp2_session(cfg, row):
        return None
    exp2 = cfg.get("exp2", {})
    answers = dict(responses or {})
    answers.update(_survey_responses(db, sid, "pre"))
    state = json.loads(row["exp2_state"]) if row["exp2_state"] else {}
    state.update(_exp2_profile(exp2, answers))
    state.update(_exp2_orientation(exp2, answers))
    group = state.get("orientation_group") or "unknown"

    cell_code = row["condition"] if _exp2_cell(cfg, row["condition"]) else None
    newly_assigned = cell_code is None
    if newly_assigned:
        cell_code = _pick_exp2_cell(db, exp2["random_pool"], group, row["is_test"] or 0)
        base_label = cfg.get("condition_label", "phase2b")
        db.execute(
            "UPDATE sessions SET condition = ?, condition_source = ?, condition_label = ? WHERE id = ?",
            (cell_code, "balanced_by_orientation", f"{base_label}-{cell_code}", sid),
        )
    cell = _exp2_cell(cfg, cell_code)
    state.update({
        "cell": cell_code,
        "explanation_type": cell.get("explanation_type"),
        "cell_style": cell.get("explanation_style"),
        "style_shown": _exp2_style(cell.get("explanation_style"), state),
        "explanation_layout": _exp2_layout(exp2),
        "explanation_layout_source": "config",
        "orientation_placeholder": bool(exp2.get("orientation", {}).get("placeholder")),
    })
    db.execute("UPDATE sessions SET exp2_state = ?, exp2_group = ? WHERE id = ?",
               (json.dumps(state), group, sid))
    db.execute(
        "INSERT INTO events (session_id, ts_server, ts_client, kind, payload) VALUES (?, ?, ?, ?, ?)",
        (sid, now.isoformat(timespec="milliseconds"), time.time() * 1000,
         "exp2_cell_assigned" if newly_assigned else "exp2_profile_resolved",
         json.dumps(state, separators=(",", ":"))),
    )
    return state


@app.post("/api/exp2/assign")
def exp2_assign():
    """Assign the cell when the pre-survey is complete; the browser waits for
    this before showing the catalogue."""
    data = request.get_json(silent=True) or {}
    sid = data.get("session_id")
    db = get_db()
    if not sid or _session_row(db, sid) is None:
        abort(404, "unknown session")
    state = _exp2_assign(db, sid, datetime.now(timezone.utc), data.get("responses"))
    if state is None:
        abort(400, "not an Experiment 2 session")
    db.commit()
    return jsonify({"cell": _exp2_cell_info(_read_json(CONFIG_PATH), state["cell"])})


_EMBEDDINGS_CACHE: dict = {}


def _exp2_vectors(path: str) -> dict | None:
    """Precomputed clip and product vectors, reloaded when the file changes."""
    full = BASE_DIR / path
    if not full.exists():
        return None
    mtime = full.stat().st_mtime
    if _EMBEDDINGS_CACHE.get("mtime") != mtime:
        _EMBEDDINGS_CACHE.update(mtime=mtime, data=_read_json(full))
    return _EMBEDDINGS_CACHE["data"]


def _exp2_spaces(vectors: dict | None) -> dict:
    """Embedding spaces in the runtime file. Format 2 holds several ("image",
    "caption"); the older single-space file is read as one space, "image"."""
    if not vectors:
        return {}
    if "spaces" in vectors:
        return vectors["spaces"]
    return {"image": {"model": vectors.get("model"), "clips": vectors.get("clips", {}),
                      "products": vectors.get("products", {})}}


def _exp2_space_scores(space: dict, title_id: str, candidates: list, use_z: bool) -> dict | None:
    """Each candidate's score for this clip in one space (cosine or calibrated
    z), or None when a vector or calibration is missing."""
    clip, prods = space.get("clips", {}).get(title_id), space.get("products", {})
    if clip is None or any(c not in prods for c in candidates):
        return None
    scores = {}
    for c in candidates:
        cos = sum(a * b for a, b in zip(clip, prods[c]["vector"]))
        if use_z:
            cal = prods[c].get("calibration") or {}
            if not cal.get("sd"):
                return None
            cos = (cos - cal["mean"]) / cal["sd"]
        scores[c] = cos
    return scores


def _exp2_pick_product(exp2: dict, title_id: str, category: str) -> tuple[str | None, dict]:
    """Product for this clip, chosen live from precomputed vectors.

    In each embedding space, the clip's scene is scored against each product in
    the clip's row (dot product of unit vectors = cosine). With score "z" each
    product's cosine is standardised by that product's mean and sd over all
    clips, so a product that is close to every clip does not win everywhere.
    Spaces are combined by their configured weights. The rule then picks:
    "best" (highest score), "margin" (random among those within the margin of
    the best) or "softmax" (random, with probability ∝ exp(score / temperature)).
    Returns the product ID and what to log."""
    candidates = (exp2.get("products") or {}).get(category) or []
    if isinstance(candidates, str):
        candidates = [candidates]
    if not candidates:
        return None, {"selection_fallback": "no products for this row"}
    sel = exp2.get("selection") or {}
    spaces = _exp2_spaces(_exp2_vectors(sel.get("embeddings_file", "config/exp2_embeddings.json")))
    weights = {s: float(w) for s, w in (sel.get("spaces") or {"image": 1.0}).items() if float(w) > 0}
    use_z = sel.get("score", "raw") == "z"
    by_space = {s: _exp2_space_scores(spaces.get(s) or {}, title_id, candidates, use_z) for s in weights}
    if not weights or any(v is None for v in by_space.values()):
        return candidates[0], {"selection_fallback": "no vectors; first product in the row",
                               "selection_candidates": candidates}

    total = sum(weights.values())
    combined = {c: sum(weights[s] * by_space[s][c] for s in by_space) / total for c in candidates}
    best = max(combined.values())
    rule = sel.get("rule", "margin")
    log = {
        "selection_method": "embedding",
        "selection_rule": rule,
        "selection_score_type": "z" if use_z else "cosine",
        "selection_scores": {c: round(v, 6) for c, v in combined.items()},
        "selection_scores_by_space": {s: {c: round(v, 6) for c, v in sc.items()}
                                      for s, sc in by_space.items()},
        "selection_weights": weights,
        "selection_model": {s: (spaces[s].get("model")) for s in by_space},
    }
    if rule == "softmax":
        temp = float(sel.get("temperature", 1.0))
        expo = {c: math.exp((v - best) / temp) for c, v in combined.items()}
        norm = sum(expo.values())
        probs = {c: e / norm for c, e in expo.items()}
        choice = random.choices(candidates, weights=[probs[c] for c in candidates])[0]
        log.update(selection_temperature=temp, selection_kept=candidates,
                   selection_probabilities={c: round(p, 6) for c, p in probs.items()})
    elif rule == "best":
        choice = max(candidates, key=lambda c: combined[c])
        log.update(selection_kept=[choice],
                   selection_probabilities={c: float(c == choice) for c in candidates})
    else:
        margin = float(sel.get("margin", 0.0))
        keep = [c for c in candidates if combined[c] >= best - margin]
        choice = keep[0] if len(keep) == 1 else random.choice(keep)
        log.update(selection_margin=margin, selection_kept=keep,
                   selection_probabilities={c: (1 / len(keep) if c in keep else 0.0)
                                            for c in candidates})
    return choice, log


def _exp2_explanation(state: dict, category: str, n_products: int | None = None) -> str | None:
    """The exact explanation text for this session, or None for B0.

    Content texts fill {genre}, {n_products} in the collection, {scene}
    (config scene_text, per clip), and {chance}, the logged probability
    with which this product was selected.
    All texts fill {brand}, {brand_poss} and {product_type}. Call it after the
    product is chosen and its selection fields are in `state`.
    """
    style = state.get("style_shown")
    kind = state.get("explanation_type")
    if not style or kind not in ("content", "user"):
        return None
    texts = _read_json(EXPLANATIONS_PATH)
    # {brand} and {product_type} come from the ad's library title, "BRAND — product type (...)".
    ad = next((a for a in _load_ad_library().get("ads", []) if a.get("id") == state.get("exp2_ad_id")), {})
    brand, _, ptype = (ad.get("title") or "").split(" (")[0].partition(" — ")
    # Titles write brands in capitals; running text uses title case, keeping
    # short acronyms such as "VR" as they are.
    brand = " ".join(w if len(w) <= 2 else w.capitalize() for w in brand.split())
    names = {"brand": brand or "this product", "product_type": ptype.strip()}
    # {brand_poss}: "Cragwell's", but "Capstan Voyages'" for names ending in s.
    names["brand_poss"] = names["brand"] + ("'" if names["brand"].endswith("s") else "'s")
    if kind == "content":
        p = (state.get("selection_probabilities") or {}).get(state.get("product_id"))
        fill = {
            "genre": texts.get("genre_text", {}).get(category, ""),
            "n_products": n_products if n_products is not None else "several",
            "chance": f"{round(p * 100)}%" if isinstance(p, (int, float)) else "a",
            # {scene}: a short hand-written phrase for the clip's pre-break scene.
            "scene": texts.get("scene_text", {}).get(state.get("title_id"), "what happened on screen"),
        }
        fill.update(names)
        return texts["content"][category][style]["text"].format_map(fill)
    if not all(state.get(k) for k in ("age_band", "day_type", "daypart")):
        return None  # cannot cite answers that are missing; the session is flagged ad_fallback
    slots = {
        "age_text": state.get("age_band"), "age_short": state.get("age_band"),
        "days_text": state.get("day_type"), "days_short": state.get("day_type"),
        "daypart_text": state.get("daypart"), "daypart_short": state.get("daypart"),
    }
    fill = {k: texts["profile_text"][k].get(v, "") for k, v in slots.items()}
    fill.update(names)
    return texts["user"][style]["text"].format_map(fill)


@app.post("/api/exp2/ad")
def exp2_ad():
    """Choose the ad version (clip genre + profile key) and the explanation for
    an Exp 2 session when the participant opens a clip."""
    data = request.get_json(silent=True) or {}
    sid, title_id = data.get("session_id"), data.get("title_id")
    db = get_db()
    row = _session_row(db, sid) if sid else None
    if row is None:
        abort(404, "unknown session")
    cfg = _read_json(CONFIG_PATH)
    if not _is_exp2_session(cfg, row):
        abort(400, "not an Experiment 2 session")
    title = cfg["catalog"]["titles"].get(title_id)
    if not isinstance(title, dict):
        abort(400, "unknown title")

    now = datetime.now(timezone.utc)
    state = _exp2_assign(db, sid, now)  # assigns the cell if the browser's call never arrived
    exp2 = cfg.get("exp2", {})
    if data.get("layout") in EXP2_LAYOUTS:  # ?layout= on the study URL, for testing
        state.update(explanation_layout=data["layout"], explanation_layout_source="override")
    category = title.get("relevant_ad_category")
    product, selection = _exp2_pick_product(exp2, title_id, category)
    key = f"{state.get('age_band')}_{state.get('day_type')}_{state.get('daypart')}"
    ads = {a["id"]: a for a in _load_ad_library().get("ads", [])}
    ad = ads.get(f"{product}__{key}")
    fallback = ad is None
    if fallback:  # profile incomplete: any version of the chosen product, flagged
        ad = next((a for a in ads.values() if a.get("product_id") == product), None)

    state.update({
        "title_id": title_id,
        "genre": category,
        "product_id": product,
        **selection,
        "profile_key": key,
        "exp2_ad_id": ad["id"] if ad else None,
        "ad_placeholder": bool(ad and ad.get("placeholder")),
        "ad_fallback": fallback,
    })
    state["explanation_text"] = _exp2_explanation(
        state, category, len((exp2.get("products") or {}).get(category) or []) or None)
    db.execute("UPDATE sessions SET exp2_state = ? WHERE id = ?", (json.dumps(state), sid))
    db.execute(
        "INSERT INTO events (session_id, ts_server, ts_client, kind, payload) VALUES (?, ?, ?, ?, ?)",
        (sid, now.isoformat(timespec="milliseconds"), time.time() * 1000,
         "exp2_ad_resolved", json.dumps(state, separators=(",", ":"))),
    )
    db.commit()
    return jsonify({
        "ad": {
            "id": ad["id"], "url": ad["video_url"], "fallback_urls": ad.get("fallback_urls", []),
            "duration_sec": ad.get("duration_sec"), "category": ad.get("category"),
            "source": ad.get("source"), "click_url": ad.get("click_url", ""),
        } if ad else None,
        "cell": _exp2_cell_info(cfg, state["cell"]),
        "explanation": None if not state["explanation_text"] else {
            "type": state["explanation_type"],
            "style": state["style_shown"],
            "layout": state["explanation_layout"],
            "after_seconds": exp2.get("after_card_seconds", 5),
            "text": state["explanation_text"],
        },
    })


# --------------------------------------------------------------------------- #
#  Routes — admin / data export
# --------------------------------------------------------------------------- #


def _require_admin() -> None:
    token = request.args.get("token") or request.headers.get("X-Admin-Token")
    if token != ADMIN_TOKEN:
        abort(401, "admin token required")


ADMIN_EXPERIMENTS = {
    "exp1": "Experiment 1 — ad timing × relevance",
    "exp2": "Experiment 2 — ad explanations",
}


@app.post("/admin/exp2_layout")
def admin_set_exp2_layout():
    """Set the default Exp 2 explanation layout (exp2.explanation_layout in
    config/experiment.json). Applies to sessions assigned from now on."""
    _require_admin()
    layout = request.form.get("layout")
    if layout not in EXP2_LAYOUTS:
        abort(400, "unknown layout")
    text = CONFIG_PATH.read_text()
    new, n = re.subn(r'("explanation_layout"\s*:\s*)"[^"]*"', lambda m: f'{m.group(1)}"{layout}"', text, count=1)
    if n != 1:
        abort(500, "exp2.explanation_layout not found in config/experiment.json")
    json.loads(new)  # never write a broken config
    CONFIG_PATH.write_text(new)
    return redirect(url_for("admin", token=request.args.get("token"), exp="exp2",
                            data=request.args.get("data") or "real"))


@app.get("/admin")
def admin():
    """Admin overview for one experiment at a time (?exp=exp1|exp2, default:
    the active experiment), for real or test sessions (?data=real|test)."""
    _require_admin()
    db = get_db()
    cfg = load_config()
    active = cfg.get("active_experiment", "exp1")
    exp = request.args.get("exp") if request.args.get("exp") in ADMIN_EXPERIMENTS else active
    data = "test" if request.args.get("data") == "test" else "real"
    is_test = 1 if data == "test" else 0

    rows = db.execute(
        "SELECT id, created_at, condition_label, condition, condition_source, "
        "ad_relevance_arm, is_test, user_agent, exp2_state, exp2_group, "
        "(SELECT COUNT(*) FROM events e WHERE e.session_id = s.id) AS n_events "
        "FROM sessions s ORDER BY created_at DESC"
    ).fetchall()
    sessions = [r for r in rows if _is_exp2_session(cfg, r) == (exp == "exp2")][:200]
    n_test_sessions = sum(1 for r in rows if r["is_test"] and _is_exp2_session(cfg, r) == (exp == "exp2"))

    view = _admin_exp2(db, cfg, is_test) if exp == "exp2" else _admin_exp1(db, cfg, is_test)
    if exp == "exp2":
        sessions = [{**dict(r), "state": json.loads(r["exp2_state"]) if r["exp2_state"] else {}}
                    for r in sessions]
    return render_template(
        "admin.html",
        exp=exp,
        data=data,
        experiments=ADMIN_EXPERIMENTS,
        active_experiment=active,
        sessions=sessions,
        token=ADMIN_TOKEN,
        conditions_meta=cfg.get("conditions", {}),
        n_test_sessions=n_test_sessions,
        abandon_after_min=ABANDON_AFTER_MIN,
        **view,
    )


def _admin_exp1(db: sqlite3.Connection, cfg: dict, is_test: int) -> dict:
    """Experiment 1: counts per timing condition and per timing × relevance cell."""
    conditions_meta = cfg.get("conditions", {})
    exp1_pool = [c for c in cfg.get("random_pool", []) if c in conditions_meta]
    cell_counts = _count_condition_assignments(exp1_pool, db, is_test) if exp1_pool else {}
    cell8_counts: dict[tuple, int] = {}
    if exp1_pool:
        placeholders = ",".join("?" * len(exp1_pool))
        counted, params = _counted_sql()
        for row in db.execute(
            f"SELECT condition, ad_relevance_arm, COUNT(*) AS n FROM sessions "
            f"WHERE condition IN ({placeholders}) AND ad_relevance_arm IS NOT NULL "
            f"AND COALESCE(is_test, 0) = ? AND {counted} "
            f"GROUP BY condition, ad_relevance_arm",
            [*exp1_pool, is_test, *params],
        ).fetchall():
            cell8_counts[(row["condition"], row["ad_relevance_arm"])] = row["n"]
    return {"exp1_pool": exp1_pool, "cell_counts": cell_counts, "cell8_counts": cell8_counts}


def _admin_exp2(db: sqlite3.Connection, cfg: dict, is_test: int) -> dict:
    """Experiment 2: cells by orientation group, the ads shown per clip against
    what the logged pick probabilities predict, and the current settings."""
    exp2 = cfg.get("exp2") or {}
    pool = exp2.get("random_pool", [])
    counts = _count_condition_assignments(pool, db, is_test) if pool else {}
    counted, params = _counted_sql()
    by_group: dict[str, dict] = {}
    if pool:
        placeholders = ",".join("?" * len(pool))
        for r in db.execute(
            f"SELECT exp2_group, condition, COUNT(*) AS n FROM sessions "
            f"WHERE condition IN ({placeholders}) AND COALESCE(is_test, 0) = ? AND {counted} "
            f"GROUP BY exp2_group, condition",
            [*pool, is_test, *params],
        ):
            by_group.setdefault(r["exp2_group"] or "unknown", {})[r["condition"]] = r["n"]
    n_pending = db.execute(
        f"SELECT COUNT(*) AS n FROM sessions WHERE condition_source = 'exp2_pending' "
        f"AND COALESCE(is_test, 0) = ? AND {counted}", [is_test, *params]).fetchone()["n"]

    # Ads shown: every resolved ad (all sessions, not only those still counted).
    titles = cfg.get("catalog", {}).get("titles", {})
    row_name: dict[str, str] = {}  # each clip's genre row (its first row after "Featured")
    for r in cfg.get("catalog", {}).get("rows", []):
        if r.get("name") != "Featured":
            for tid in r.get("title_ids", []):
                row_name.setdefault(tid, r["name"])
    clips: dict[str, dict] = {}
    products: dict[str, dict] = {}
    n_fallback = 0
    for r in db.execute("SELECT exp2_state FROM sessions WHERE exp2_state IS NOT NULL "
                        "AND COALESCE(is_test, 0) = ?", [is_test]):
        st = json.loads(r["exp2_state"])
        tid, pid = st.get("title_id"), st.get("product_id")
        if not tid or not pid:
            continue
        n_fallback += 1 if st.get("selection_fallback") or st.get("ad_fallback") else 0
        clip = clips.setdefault(tid, {"title": (titles.get(tid) or {}).get("title", tid),
                                      "row": row_name.get(tid, (titles.get(tid) or {}).get("relevant_ad_category", "")),
                                      "n": 0, "shown": {}, "expected": {}})
        clip["n"] += 1
        clip["shown"][pid] = clip["shown"].get(pid, 0) + 1
        for p, prob in (st.get("selection_probabilities") or {pid: 1.0}).items():
            clip["expected"][p] = clip["expected"].get(p, 0.0) + float(prob)
        products.setdefault(pid, {"shown": 0, "expected": 0.0})["shown"] += 1
    for clip in clips.values():
        for p, e in clip["expected"].items():
            products.setdefault(p, {"shown": 0, "expected": 0.0})["expected"] += e

    sel = exp2.get("selection") or {}
    vectors = _exp2_vectors(sel.get("embeddings_file", "config/exp2_embeddings.json")) or {}
    models = {}
    for name, space in _exp2_spaces(vectors).items():
        m = space.get("model") or {}
        if "captioner" in m:
            models[name] = f"{m['captioner'].get('model')} + {m.get('text_embedding', {}).get('model')}"
        else:
            models[name] = m.get("model") if isinstance(m, dict) else str(m)
    return {
        "exp2_pool": pool,
        "exp2_counts": counts,
        "exp2_by_group": by_group,
        "exp2_pending": n_pending,
        "exp2_target": exp2.get("target_per_cell"),
        "exp2_layout": _exp2_layout(exp2),
        "exp2_layouts": EXP2_LAYOUTS,
        "exp2_after_seconds": exp2.get("after_card_seconds", 5),
        "exp2_clips": dict(sorted(clips.items(), key=lambda kv: (kv[1]["row"], kv[1]["title"]))),
        "exp2_products": dict(sorted(products.items())),
        "exp2_fallback": n_fallback,
        "exp2_selection": {k: v for k, v in sel.items() if not k.startswith("_")},
        "exp2_vectors": {"created": vectors.get("created_utc"), "run": vectors.get("run"), "models": models},
    }


@app.get("/admin/session/<sid>")
def admin_session(sid: str):
    _require_admin()
    db = get_db()
    session_row = db.execute("SELECT * FROM sessions WHERE id = ?", (sid,)).fetchone()
    if session_row is None:
        abort(404)
    events = db.execute(
        "SELECT id, ts_server, ts_client, kind, payload FROM events "
        "WHERE session_id = ? ORDER BY id ASC",
        (sid,),
    ).fetchall()
    return render_template(
        "session.html", session=session_row, events=events, token=ADMIN_TOKEN
    )


@app.get("/admin/export_participants.csv")
def admin_export_participants_csv():
    """All data in one file, one row per session: session metadata, behaviour
    derived from the event log, every survey answer, and the session's full
    event log as JSON in `events_json`.

    Test sessions (started with ?test=1) are excluded by default.
    Pass ?include_test=1 to include them (e.g. to inspect your own test runs),
    and ?exp=exp1 or ?exp=exp2 for one experiment's sessions only.
    """
    _require_admin()
    db = get_db()
    include_test = request.args.get("include_test") == "1"
    query = ("SELECT id, condition, condition_source, ad_relevance_arm, condition_label, "
             "created_at, video_opened_at, completed_at, is_test, exp2_state FROM sessions")
    if not include_test:
        query += " WHERE (is_test IS NULL OR is_test = 0)"
    query += " ORDER BY created_at ASC"
    sessions = db.execute(query).fetchall()
    only = request.args.get("exp")
    if only in ADMIN_EXPERIMENTS:
        cfg = _read_json(CONFIG_PATH)
        sessions = [s for s in sessions if _is_exp2_session(cfg, s) == (only == "exp2")]

    meta_cols = [
        "session_id", "condition", "condition_source", "ad_relevance_arm", "is_test",
        "condition_label", "created_at", "video_opened_at", "post_survey_complete", "completed_at",
        # behaviour, derived from the event log
        "hero_title", "title_watched", "watch_duration_sec", "ad_id_shown", "ad_category",
        "ad_effective_relevance", "ad_placement", "ad_start_t_content",
        "ad_view_duration_sec", "ad_end_reason", "ad_timing_chosen", "ad_skipped",
        "attn_pre_pass", "attn_post_pass", "n_back_blocked", "n_load_errors",
        "debrief_comment",
    ]
    # Experiment 2 columns, added only when the export contains Exp 2 sessions,
    # so an Experiment 1 export keeps exactly its columns.
    exp2_cols = [
        "cell", "age_band", "day_type", "daypart", "profile_key",
        "nfc_mean", "skep_mean", "susc_mean", "elaboration_z", "persuasion_z",
        "elaboration_group", "persuasion_group", "orientation_group", "attn_orient_pass",
        "explanation_type", "cell_style", "style_shown", "explanation_layout", "explanation_layout_source",
        "explanation_text", "product_id", "selection_method", "selection_rule", "selection_score_type",
        "selection_scores", "selection_scores_by_space", "selection_probabilities", "selection_kept",
        "exp2_ad_id", "ad_placeholder", "ad_fallback",
        "why_clicks", "why_open_ms",
    ]
    exp2_states = {s["id"]: json.loads(s["exp2_state"]) for s in sessions if s["exp2_state"]}
    if exp2_states:
        meta_cols = meta_cols + exp2_cols
    rows: dict[str, dict] = {}
    logs: dict[str, list] = {}
    for s in sessions:
        sid = s["id"]
        rows[sid] = dict.fromkeys(meta_cols, "")
        rows[sid].update({
            "session_id": sid,
            "condition": s["condition"],
            "condition_source": s["condition_source"],
            "ad_relevance_arm": s["ad_relevance_arm"],
            "is_test": s["is_test"] or 0,
            "condition_label": s["condition_label"],
            "created_at": s["created_at"],
            "video_opened_at": s["video_opened_at"] or "",
            "post_survey_complete": 1 if s["completed_at"] else 0,
            "completed_at": s["completed_at"] or "",
            "n_back_blocked": 0,
            "n_load_errors": 0,
        })
        if sid in exp2_states:
            rows[sid].update({k: json.dumps(v) if isinstance(v, (dict, list)) else v
                              for k, v in exp2_states[sid].items() if k in exp2_cols})
            rows[sid].update({"why_clicks": 0, "why_open_ms": 0})
        logs[sid] = []

    events = db.execute(
        "SELECT session_id, ts_server, ts_client, kind, payload FROM events ORDER BY id ASC"
    ).fetchall()

    for ev in events:
        sid = ev["session_id"]
        if sid not in rows:
            continue
        row = rows[sid]
        kind = ev["kind"]
        try:
            data = json.loads(ev["payload"])
        except (json.JSONDecodeError, TypeError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        logs[sid].append({"ts_server": ev["ts_server"], "ts_client": ev["ts_client"],
                          "kind": kind, "payload": data})

        if kind == "hero_shown":
            row["hero_title"] = data.get("title_id", "")
        elif kind == "watch_start":
            row["title_watched"] = data.get("title_id", "")
        elif kind == "watch_end":
            row["watch_duration_sec"] = data.get("t_content", "")
        elif kind == "ad_start":
            row["ad_id_shown"] = data.get("ad_id", "")
            row["ad_category"] = data.get("category", "")
            row["ad_effective_relevance"] = data.get("effective_relevance", "")
            row["ad_placement"] = data.get("placement", "")
            row["ad_start_t_content"] = data.get("t_content", "")
            row["ad_skipped"] = False
        elif kind == "ad_end":
            row["ad_view_duration_sec"] = data.get("t_ad", "")
            row["ad_end_reason"] = data.get("reason", "")
        elif kind == "debrief_comment":
            row["debrief_comment"] = data.get("text", "")
        elif kind == "ad_timing_chosen":
            row["ad_timing_chosen"] = data.get("choice", "")
        elif kind == "ad_prompt_declined":
            row["ad_skipped"] = True
        elif kind == "back_blocked":
            row["n_back_blocked"] += 1
        elif kind in ("video_source_error", "ad_source_error"):
            row["n_load_errors"] += 1
        elif kind == "banner_click" and sid in exp2_states:
            row["why_clicks"] += 1
        elif kind == "banner_closed" and sid in exp2_states:
            row["why_open_ms"] += data.get("open_ms") or 0
        elif kind == "survey_page":
            for k, v in (data.get("responses") or {}).items():
                if k in ("attn_pre_pass", "attn_post_pass", "attn_orient_pass"):
                    row[k] = v
        elif kind == "survey_complete":
            responses = data.get("all_responses", data.get("responses", {}))
            if isinstance(responses, dict):
                for k, v in responses.items():
                    row[k] = v

    survey_keys = sorted({k for row in rows.values() for k in row if k not in meta_cols})
    all_cols = meta_cols + survey_keys + ["events_json"]

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(all_cols)
    for sid, row in rows.items():
        row["events_json"] = json.dumps(logs[sid], separators=(",", ":"))
        writer.writerow([row.get(c, "") for c in all_cols])

    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=avod_lab_data"
                 f"{'_' + only if only in ADMIN_EXPERIMENTS else ''}.csv"},
    )


# --------------------------------------------------------------------------- #
#  Boilerplate
# --------------------------------------------------------------------------- #


@app.get("/healthz")
def healthz():
    return jsonify({"ok": True, "ts": datetime.now(timezone.utc).isoformat()})


if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "8000")), debug=True)
