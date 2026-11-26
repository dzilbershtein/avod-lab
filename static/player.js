/*
 * player.js — playback + ad scheduling + banner + Exp 2 explanations.
 * Exposes window.experiment.Player.openTitle(titleId) and teardown(reason).
 *
 * Robustness notes:
 *  - Both the main video and the ad video have a URL fallback chain
 *    (primary + fallback_urls).  An error event walks the chain.
 *  - Visible on-player errors surface when a URL fails so the experimenter
 *    can see what went wrong without opening devtools.
 *  - Autoplay: the click on a tile counts as a user gesture; we still mute
 *    the ad video as a belt-and-braces measure and unmute on first frame
 *    (no audible artefact, just guarantees play() resolves).
 */

(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);

  // DOM
  const content = $("content");
  const adVideo = $("ad-video");
  const adControls = $("ad-controls");
  const adCountdown = $("ad-countdown");
  const banner = $("banner");
  const playerControls = $("player-controls");
  const playPauseBtn = $("play-pause");
  const seekBar = $("seek-bar");
  const timeReadout = $("time-readout");
  const backBtn = $("back-to-browse");
  const nowWatching = $("now-watching");
  const timingChoice = $("timing-choice"); // A3 viewer-chosen timing gate
  // Exp 2 explanation layouts: "banner" (on the ad for the whole ad),
  // "button" (button + popover on the ad), "panel" (beside the player for the
  // whole ad) or "after" (a card once the ad ends, before the video resumes).
  const whyBtn = $("why-ad-btn");
  const whyPopover = $("why-ad-popover");
  const whyPopoverText = $("why-ad-text");
  const whyClose = $("why-ad-close");
  const whyPanel = $("why-ad-panel");
  const whyPanelText = $("why-ad-panel-text");
  const whyBanner = $("why-ad-banner");
  const whyBannerText = $("why-ad-banner-text");
  const whyAfter = $("why-ad-after");
  const whyAfterText = $("why-ad-after-text");
  const whyAfterCount = $("why-ad-after-count");
  const whyAfterResume = $("why-ad-after-resume");

  // Drawn icons: the ▶ / ▮▮ characters render as emoji or at odd sizes on some systems.
  const ICON_PLAY = '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="M8 5v14l11-7z" fill="currentColor"/></svg>';
  const ICON_PAUSE = '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="M7 5h4v14H7zM13 5h4v14h-4z" fill="currentColor"/></svg>';

  // Lazy-created status banner so the participant sees real errors instead
  // of a black box.
  let statusEl = null;
  function setStatus(msg, kind /* 'info' | 'error' | null */) {
    if (!statusEl) {
      statusEl = document.createElement("div");
      statusEl.id = "player-status";
      content.parentElement.appendChild(statusEl);
    }
    if (!msg) {
      statusEl.classList.add("hidden");
      statusEl.textContent = "";
      return;
    }
    statusEl.classList.remove("hidden");
    statusEl.dataset.kind = kind || "info";
    statusEl.textContent = msg;
  }

  // How far from the extreme an ad may score and still stay in the rotation.
  // The irrelevant arm draws from twelve ads and already has variety, so it
  // takes the worst fit outright.
  //
  // The relevant margin is capped at 0.20 to protect the floor of the
  // manipulation, not just its average: at 0.25 or above the weakest ad a
  // participant can draw falls to 0.25, barely better than the unranked pool
  // averaged. At 0.20 every relevant draw scores at least 0.50, and every
  // creative is still reachable in both arms.
  const RELEVANT_FIT_MARGIN = 0.20;
  const IRRELEVANT_FIT_MARGIN = 0;

  // Share of the smaller tag set that the two sets have in common. Preferred
  // over Jaccard, which divides by the union and so penalises an ad for
  // carrying more tags — that ranked a generic action ad above the classic-film
  // ad for a screwball comedy purely on tag count.
  function tagFit(videoTags, adTags) {
    const video = new Set(videoTags || []);
    const ad = new Set(adTags || []);
    if (video.size === 0 || ad.size === 0) return 0;
    let shared = 0;
    for (const tag of ad) if (video.has(tag)) shared++;
    return shared / Math.min(video.size, ad.size);
  }

  // state
  let sessionVideoCount = 0;    // incremented each time a title is opened; rotates the creative
  // Both locked in on first ad resolution so all videos in one session share
  // the same relevance arm and the same random creative-rotation starting point.
  let sessionAdRelevance = null;
  let sessionCreativeOffset = null; // random offset added to sessionVideoCount before pool index

  let queue = [];          // midrolls; start_at_sec resolved on loadedmetadata
  let preroll = null;
  let postroll = null;     // A0 control: plays after content ends, before "done" view
  let userChoice = null;   // A3: gate resolved into a concrete placement on choice
  let adStartedInTitle = false; // reset per title; true once any ad begins playing
  let currentAd = null;
  let whyOpenedAt = null;  // Exp 2 button layout: when the popover was opened
  let adDurationCap = null; // duration_target_sec for the currently playing ad
  let bannerTimers = [];
  let adCountdownInterval = null;
  let listenersAttached = false;
  let activeTitle = null;

  // Resolve an ad slot that carries ad_relevance by picking from the library.
  // relevant   → ad category matches the title's relevant_ad_category
  // irrelevant → ad category does NOT match
  // balanced   → server assigned via balanced minimisation; read from
  //              cfg.resolved_ad_relevance (set in /api/session/start response).
  //              Falls back to a client-side coin flip locked for the session
  //              if the server value is not yet available (page-load preview).
  // Picks a synthetic ad from the relevance-filtered pool. The index combines
  // sessionVideoCount (rotates across titles in one session) and
  // sessionCreativeOffset (randomised once per session so different participants
  // in the same cell don't all start at pool[0] — avoids creative-confound).
  function resolveAdByRelevance(slot, title) {
    if (!slot || !slot.ad_relevance) return slot;
    let relevance = slot.ad_relevance;
    if (relevance === "balanced" || relevance === "random") {
      const serverArm = window.experiment.cfg.resolved_ad_relevance;
      if (serverArm) {
        relevance = serverArm;
      } else {
        // Fallback before session start response arrives: lock in random.
        if (sessionAdRelevance === null) {
          sessionAdRelevance = Math.random() < 0.5 ? "relevant" : "irrelevant";
        }
        relevance = sessionAdRelevance;
      }
    }
    // Randomise the starting position in the pool once per session.
    if (sessionCreativeOffset === null) {
      sessionCreativeOffset = Math.floor(Math.random() * 997); // large prime keeps distribution flat
    }
    const lib = ((window.experiment.cfg._ad_library || {}).ads || []);
    const titleCat = (title && title.relevant_ad_category) || null;
    const synthetic = lib.filter((a) => a.source === "synthetic_v3");
    let pool = relevance === "relevant"
      ? synthetic.filter((a) => a.category === titleCat)
      : synthetic.filter((a) => a.category !== titleCat);
    if (pool.length === 0) pool = synthetic; // fallback: any synthetic ad

    // Narrow the pool by how well each ad's tags fit this specific video:
    // the relevant arm takes the best fits, the irrelevant arm the worst, so
    // the two arms sit as far apart as the library allows.
    const videoTags = (title && title.context_tags) || [];
    if (videoTags.length > 0 && pool.length > 1) {
      const scored = pool.map((a) => ({ ad: a, fit: tagFit(videoTags, a.context_tags) }));
      const fits = scored.map((s) => s.fit);
      const keep = relevance === "relevant"
        ? (f) => f >= Math.max(...fits) - RELEVANT_FIT_MARGIN
        : (f) => f <= Math.min(...fits) + IRRELEVANT_FIT_MARGIN;
      pool = scored.filter((s) => keep(s.fit)).map((s) => s.ad);
    }

    const entry = pool[(sessionCreativeOffset + sessionVideoCount) % pool.length];
    const resolved = {
      id: entry.id,
      url: entry.video_url,
      fallback_urls: entry.fallback_urls || [],
      duration_sec: entry.duration_sec,
      click_url: entry.click_url || "",
      category: entry.category,
      source: entry.source,
      ad_relevance: slot.ad_relevance,
      effective_relevance: relevance,  // logged in ad_start payload
    };
    // Slot-level fields (placement, timing, banner, duration_target_sec, etc.) override.
    // If the slot has no banner, store the library default_banner text but keep show: false
    // so banners only appear when the slot config explicitly enables them (e.g. Exp 2 B conditions).
    if (!slot.banner && entry.default_banner) {
      resolved.banner = {
        show: false,
        text: entry.default_banner,
        show_at_ad_sec: 0,
        hide_at_ad_sec: entry.duration_sec || 12,
      };
    }
    return Object.assign(resolved, { placement: slot.placement },
      Object.fromEntries(
        Object.entries(slot).filter(([k]) => k !== "ad_relevance")
      )
    );
  }

  const Player = {
    canLeave() {
      // Free to leave before any ad plays in this title; locked in once ad starts.
      return !adStartedInTitle;
    },
    openTitle(titleId) {
      const { cfg, Session, show } = window.experiment;
      const title = cfg.catalog.titles[titleId];
      if (!title) return;
      activeTitle = title;
      sessionVideoCount++;
      Session.log("watch_start", { title_id: title.id });
      nowWatching.innerHTML = `
        <span class="now-watching-label">Now watching</span>
        <strong>${title.title}</strong>
        <span class="now-watching-meta">${title.genre} · ${title.year}</span>`;
      show("stage");
      setStatus(null);
      setupContent(title);
      if (userChoice) {
        showTimingChoice();
      } else if (preroll) {
        playAd(preroll);
      } else {
        playContent();
      }
    },

    teardown(reason) {
      const { Session } = window.experiment;
      if (activeTitle) {
        Session.log("watch_end", {
          title_id: activeTitle.id,
          t_content: content.currentTime,
          reason: reason || "manual",
        });
      }
      if (cancelAfterCard) cancelAfterCard();
      hardStopAd();
      content.pause();
      content.removeAttribute("src");
      content.load();
      setStatus(null);
      queue = [];
      preroll = null;
      postroll = null;
      userChoice = null;
      adStartedInTitle = false;
      activeTitle = null;
      if (timingChoice) timingChoice.classList.add("hidden");
    },
  };
  window.experiment.Player = Player;

  // ---------------------------------------------------------------- content
  function setupContent(title) {
    const { cfg, Session } = window.experiment;

    // Build the URL chain: primary + fallbacks.
    // When content_version is "short", clips are served from /static/content_short/
    // (trimmed to exactly 8 minutes) instead of the full originals.
    let primaryUrl = title.video_url || "";
    if ((cfg.content_version || "full") === "short") {
      primaryUrl = primaryUrl.replace("/static/content/", "/static/content_short/");
    }
    content._urlChain = [primaryUrl, ...(title.fallback_urls || [])].filter(Boolean);
    content._urlIndex = 0;
    loadCurrentContentUrl();
    content.classList.remove("hidden");
    seekBar.value = 0;
    timeReadout.textContent = "0:00 / 0:00";

    // Bucket placements into their respective trigger paths.
    // Resolve ad_relevance slots against this title.
    const ads = cfg.ads || [];
    // Exp 2 slots (ad_relevance "exp2") get their ad version and explanation
    // from the server; every other slot is resolved here as before.
    const resolveSlot = (slot) => {
      if (!slot) return null;
      if (slot.ad_relevance === "exp2") return resolveExp2Slot(slot, title);
      return resolveAdByRelevance(slot, title);
    };
    preroll = resolveSlot(ads.find((a) => a.placement === "preroll") || null);
    postroll = resolveSlot(ads.find((a) => a.placement === "postroll") || null);
    userChoice = resolveSlot(ads.find((a) => a.placement === "user_choice") || null);
    queue = ads
      .filter((a) => a.placement === "midroll")
      .map((a) => Object.assign(resolveSlot(a), { fired: false }));
    resolveQueueTimings(); // best-effort before metadata — re-runs after.

    if (listenersAttached) return;
    listenersAttached = true;

    // Fallback handler on the *main* content video.
    content.addEventListener("error", () => {
      const idx = content._urlIndex || 0;
      const chain = content._urlChain || [];
      const failedUrl = chain[idx];
      Session.log("video_source_error", {
        title_id: titleId(),
        url: failedUrl,
        error_code: content.error ? content.error.code : null,
      });
      if (idx + 1 < chain.length) {
        content._urlIndex = idx + 1;
        Session.log("video_source_fallback", {
          title_id: titleId(),
          from: failedUrl,
          to: chain[idx + 1],
        });
        setStatus(`Could not load ${shortUrl(failedUrl)} — trying fallback…`, "info");
        loadCurrentContentUrl();
        content.play().catch(() => {});
      } else {
        setStatus(
          `Could not load video. Last URL: ${shortUrl(failedUrl)}. ` +
          `Try a different title from the catalogue.`,
          "error"
        );
      }
    });

    // Fallback handler on the *ad* video — same shape, distinct chain.
    adVideo.addEventListener("error", onAdError);

    content.addEventListener("play", () =>
      Session.log("content_play", { title_id: titleId(), t: content.currentTime })
    );
    content.addEventListener("pause", () =>
      Session.log("content_pause", { title_id: titleId(), t: content.currentTime })
    );
    content.addEventListener("seeked", () =>
      Session.log("content_seek", { title_id: titleId(), t: content.currentTime })
    );
    content.addEventListener("ended", () => {
      Session.log("content_ended", { title_id: titleId(), t: content.currentTime });
      // A0 post-roll: play the ad before showing the done view.
      if (postroll) {
        const ad = postroll;
        postroll = null; // fire-once
        playAd(ad);
      } else {
        Player.teardown("content_ended");
        window.experiment.show("done");
      }
    });
    content.addEventListener("timeupdate", onContentTimeUpdate);
    content.addEventListener("loadedmetadata", () => {
      updateReadout();
      setStatus(null);
      resolveQueueTimings();
    });
    content.addEventListener("loadstart", () =>
      setStatus(`Loading ${shortUrl(content.currentSrc || content.src)}…`, "info")
    );
    content.addEventListener("canplay", () => setStatus(null));

    playPauseBtn.addEventListener("click", () => {
      if (content.paused) playContent();
      else content.pause();
    });
    content.addEventListener("play", () => {
      playPauseBtn.innerHTML = ICON_PAUSE;
      playPauseBtn.setAttribute("aria-label", "Pause");
    });
    content.addEventListener("pause", () => {
      playPauseBtn.innerHTML = ICON_PLAY;
      playPauseBtn.setAttribute("aria-label", "Play");
    });

  }

  function titleId() {
    return activeTitle ? activeTitle.id : null;
  }

  function loadCurrentContentUrl() {
    const chain = content._urlChain || [];
    const idx = content._urlIndex || 0;
    if (chain[idx]) {
      content.src = chain[idx];
      content.load();
    }
  }

  function playContent() {
    const p = content.play();
    if (p && typeof p.catch === "function") {
      p.catch((err) => {
        window.experiment.Session.log("content_play_blocked", { reason: String(err) });
        setStatus(
          "Browser blocked autoplay. Click the Play button to start.",
          "info"
        );
      });
    }
  }

  function updateReadout() {
    timeReadout.textContent = `${formatTime(content.currentTime)} / ${formatTime(content.duration)}`;
    if (isFinite(content.duration) && content.duration > 0) {
      seekBar.value = content.currentTime / content.duration;
    }
  }

  function formatTime(s) {
    if (!isFinite(s)) return "0:00";
    const m = Math.floor(s / 60);
    const r = Math.floor(s % 60).toString().padStart(2, "0");
    return `${m}:${r}`;
  }

  function shortUrl(u) {
    if (!u) return "";
    try {
      const p = new URL(u, location.href);
      const path = p.pathname.length > 30 ? "…" + p.pathname.slice(-28) : p.pathname;
      return p.host + path;
    } catch (_) {
      return u.length > 50 ? u.slice(0, 50) + "…" : u;
    }
  }

  function onContentTimeUpdate() {
    updateReadout();
    if (currentAd) return;
    const t = content.currentTime;
    for (const ad of queue) {
      // An Exp 2 ad still waiting for the server plays as soon as it arrives.
      if (!ad.fired && !ad._pending && ad.start_at_sec != null && t >= ad.start_at_sec) {
        ad.fired = true;
        playAd(ad);
        break;
      }
    }
  }

  // Resolve start_at_frac + start_at_cap_sec into an absolute start_at_sec
  // once content metadata (and therefore duration) is known. Idempotent —
  // safe to call multiple times; explicit start_at_sec values are preserved.
  function resolveQueueTimings() {
    const dur = content.duration;
    if (!isFinite(dur) || dur <= 0) return;
    for (const ad of queue) {
      if (ad.start_at_sec != null) continue;
      const frac = ad.start_at_frac;
      const cap = ad.start_at_cap_sec;
      if (frac == null && cap == null) continue;
      let t = frac != null ? frac * dur : dur;
      if (cap != null) t = Math.min(t, cap);
      ad.start_at_sec = t;
    }
    queue.sort((a, b) => (a.start_at_sec ?? 0) - (b.start_at_sec ?? 0));
    if (window.experiment && window.experiment.Session) {
      window.experiment.Session.log("ad_schedule_resolved", {
        title_id: titleId(),
        duration_sec: dur,
        schedule: queue.map((a) => ({
          id: a.id || null,
          placement: a.placement,
          start_at_sec: a.start_at_sec,
        })),
      });
    }
  }

  // ------------------------------------------------------ viewer-chosen timing (A3)
  // Presents the three-button gate before playback begins. Once the participant
  // clicks, the slot is re-dispatched as a concrete preroll/midroll/postroll so
  // all downstream scheduling logic is reused verbatim. Choice is locked for
  // the title session (the gate is hidden and userChoice cleared on dispatch).
  function showTimingChoice() {
    const { Session } = window.experiment;
    const slot = userChoice;
    if (!slot || !timingChoice) return;
    timingChoice.classList.remove("hidden");
    Session.log("timing_gate_shown", {
      title_id: titleId(),
      ad_id: slot.id || null,
      effective_relevance: slot.effective_relevance || null,
    });

    timingChoice.querySelectorAll("button[data-choice]").forEach((btn) => {
      btn.onclick = () => {
        const choice = btn.dataset.choice; // "preroll" | "midroll" | "postroll"
        timingChoice.classList.add("hidden");
        userChoice = null; // lock — no re-choosing

        Session.log("ad_timing_chosen", {
          choice,
          title_id: titleId(),
          ad_id: slot.id || null,
          effective_relevance: slot.effective_relevance || null,
        });

        if (choice === "preroll") {
          preroll = { ...slot, placement: "preroll" };
          playAd(preroll);
        } else if (choice === "midroll") {
          const midSlot = {
            ...slot,
            placement: "midroll",
            start_at_frac: slot.midroll_start_at_frac ?? 0.5,
            fired: false,
          };
          queue.push(midSlot);
          resolveQueueTimings(); // re-resolve now that metadata may be available
          playContent();
        } else {
          // postroll
          postroll = { ...slot, placement: "postroll" };
          playContent();
        }
      };
    });
  }

  // ------------------------------------------------------ Experiment 2
  // The server picks the ad version (clip genre + profile answers) and the
  // explanation text, and logs both. The slot is filled in place when the
  // answer arrives; the mid-roll waits for it if it is somehow still pending.
  function resolveExp2Slot(slot, title) {
    const { cfg, Session } = window.experiment;
    const resolved = { ...slot, _pending: true, effective_relevance: "exp2" };
    fetch("/api/exp2/ad", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      // ?layout= on the study URL tries one explanation layout without changing the config.
      body: JSON.stringify({
        session_id: Session.id, title_id: title.id,
        layout: new URLSearchParams(window.location.search).get("layout") || undefined,
      }),
    })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((data) => {
        Object.assign(resolved, data.ad || {}, { explanation: data.explanation || null });
        if (data.cell) cfg.exp2_cell = data.cell; // in case the assignment call after the pre-survey failed
      })
      .catch((err) => {
        // Fall back to the product's base video so the session can go on.
        const product = ((cfg.exp2 || {}).products || {})[title.relevant_ad_category];
        const base = ((cfg._ad_library || {}).ads || []).find((a) => a.id === product);
        if (base) Object.assign(resolved, { id: base.id, url: base.video_url, category: base.category, source: base.source });
        Session.log("exp2_resolve_failed", { title_id: title.id, reason: String(err), fallback_ad: base ? base.id : null });
      })
      .finally(() => { resolved._pending = false; });
    return resolved;
  }

  function renderExplanation(target, text) {
    target.innerHTML = "";
    let list = null;
    for (const line of String(text).split("\n")) {
      const trimmed = line.trim();
      if (!trimmed) { list = null; continue; }
      if (trimmed.startsWith("• ")) {
        if (!list) { list = document.createElement("ul"); target.appendChild(list); }
        const li = document.createElement("li");
        li.textContent = trimmed.slice(2);
        list.appendChild(li);
      } else {
        list = null;
        const para = document.createElement("p");
        para.textContent = trimmed;
        target.appendChild(para);
      }
    }
  }

  function showExplanation(ad) {
    const ex = ad.explanation;
    if (!ex || !ex.text) return;
    const { Session } = window.experiment;
    const info = { ad_id: ad.id, title_id: titleId(), layout: ex.layout, type: ex.type, style: ex.style, text: ex.text };
    if (ex.layout === "after") return; // shown by finishAd once the ad ends
    if (ex.layout === "panel") {
      renderExplanation(whyPanelText, ex.text);
      whyPanel.classList.remove("hidden");
    } else if (ex.layout === "banner") {
      renderExplanation(whyBannerText, ex.text);
      whyBanner.classList.remove("hidden");
    } else {
      renderExplanation(whyPopoverText, ex.text);
      whyBtn.classList.remove("hidden");
      whyBtn.setAttribute("aria-expanded", "false");
      whyBtn.onclick = () => (whyOpenedAt === null ? openWhy(info) : closeWhy("toggle"));
      whyClose.onclick = () => closeWhy("close_button");
    }
    Session.log("banner_shown", info);
  }

  function openWhy(info) {
    whyOpenedAt = performance.now();
    whyPopover.classList.remove("hidden");
    whyBtn.setAttribute("aria-expanded", "true");
    window.experiment.Session.log("banner_click", info);
  }

  function closeWhy(reason) {
    if (whyOpenedAt === null) return;
    const openMs = Math.round(performance.now() - whyOpenedAt);
    whyOpenedAt = null;
    whyPopover.classList.add("hidden");
    whyBtn.setAttribute("aria-expanded", "false");
    window.experiment.Session.log("banner_closed", { title_id: titleId(), open_ms: openMs, reason });
  }

  function hideExplanation() {
    closeWhy("ad_end");
    whyBtn.classList.add("hidden");
    whyBtn.onclick = null;
    whyPanel.classList.add("hidden");
    whyBanner.classList.add("hidden");
  }

  // "after" layout: the card stays for ex.after_seconds (or until Resume now),
  // then `next` resumes the video. Logged like the other layouts: banner_shown,
  // then banner_closed with how long it was open and why it closed.
  let cancelAfterCard = null; // set while the after card is open; teardown closes it without resuming
  function showAfterCard(ad, next) {
    const ex = ad.explanation;
    const { Session } = window.experiment;
    const info = { ad_id: ad.id, title_id: titleId(), layout: "after", type: ex.type, style: ex.style, text: ex.text };
    renderExplanation(whyAfterText, ex.text);
    whyAfter.classList.remove("hidden");
    playerControls.classList.add("hidden");
    const shownAt = performance.now();
    const total = Number(ex.after_seconds) > 0 ? Number(ex.after_seconds) : 5;
    let left = total;
    const render = () => { whyAfterCount.textContent = `Your video resumes in ${left} s`; };
    render();
    Session.log("banner_shown", info);
    let done = false;
    const close = (reason) => {
      if (done) return;
      done = true;
      clearInterval(timer);
      whyAfter.classList.add("hidden");
      whyAfterResume.onclick = null;
      playerControls.classList.remove("hidden");
      cancelAfterCard = null;
      Session.log("banner_closed", { title_id: titleId(), layout: "after", open_ms: Math.round(performance.now() - shownAt), reason });
      if (reason !== "teardown") next();
    };
    cancelAfterCard = () => close("teardown");
    const timer = setInterval(() => { left -= 1; if (left <= 0) close("timer"); else render(); }, 1000);
    whyAfterResume.onclick = () => close("resume_now");
    whyAfterResume.focus({ preventScroll: true });
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeWhy("escape");
  });

  // ---------------------------------------------------------------- ads
  function playAd(ad) {
    const { Session } = window.experiment;
    currentAd = ad;
    // duration_target_sec hard-caps playback length so the protocol's
    // 15-second ad is enforced regardless of asset length.
    adDurationCap =
      typeof ad.duration_target_sec === "number" ? ad.duration_target_sec : null;
    adStartedInTitle = true;
    Session.log("ad_start", {
      ad_id: ad.id,
      placement: ad.placement,
      category: ad.category || null,
      source: ad.source || null,
      effective_relevance: ad.effective_relevance || null,
      duration_target_sec: adDurationCap,
      title_id: titleId(),
      t_content: content.currentTime,
    });

    content.pause();
    content.classList.add("hidden");
    playerControls.classList.add("hidden");

    // Build an ad URL chain — primary + ad.fallback_urls if present.
    const adChain = [ad.url, ...(ad.fallback_urls || [])].filter(Boolean);
    adVideo._urlChain = adChain;
    adVideo._urlIndex = 0;
    loadCurrentAdUrl();
    adVideo.classList.remove("hidden");
    adControls.classList.remove("hidden");

    // Belt-and-braces: start muted to dodge autoplay policies, unmute on
    // first frame so the participant still hears the ad audio.
    adVideo.muted = true;
    const unmuteOnFirstFrame = () => {
      adVideo.muted = false;
      adVideo.removeEventListener("playing", unmuteOnFirstFrame);
    };
    adVideo.addEventListener("playing", unmuteOnFirstFrame);

    showBannerIfConfigured(ad);
    showExplanation(ad);

    startAdCountdown(ad);

    adVideo.onended = () => finishAd("complete");
    adVideo.onclick = () => {
      Session.log("ad_click", {
        ad_id: ad.id,
        category: ad.category || null,
        title_id: titleId(),
        t_ad: adVideo.currentTime,
      });
      if (ad.click_url) window.open(ad.click_url, "_blank", "noopener");
    };

    const p = adVideo.play();
    if (p && typeof p.catch === "function") {
      p.catch((err) => {
        Session.log("ad_play_blocked", { ad_id: ad.id, reason: String(err) });
        setStatus("Autoplay blocked for ad — click anywhere on the player.", "info");
      });
    }
  }

  function loadCurrentAdUrl() {
    const chain = adVideo._urlChain || [];
    const idx = adVideo._urlIndex || 0;
    if (chain[idx]) {
      adVideo.src = chain[idx];
      adVideo.load();
    }
  }

  function onAdError() {
    if (!currentAd) return;
    const { Session } = window.experiment;
    const idx = adVideo._urlIndex || 0;
    const chain = adVideo._urlChain || [];
    const failedUrl = chain[idx];
    Session.log("ad_source_error", {
      ad_id: currentAd.id,
      url: failedUrl,
      error_code: adVideo.error ? adVideo.error.code : null,
    });
    if (idx + 1 < chain.length) {
      adVideo._urlIndex = idx + 1;
      Session.log("ad_source_fallback", {
        ad_id: currentAd.id,
        from: failedUrl,
        to: chain[idx + 1],
      });
      loadCurrentAdUrl();
      adVideo.play().catch(() => {});
    } else {
      // No more fallbacks — skip the ad and return to content so the
      // experiment doesn't deadlock.
      Session.log("ad_skipped_due_to_error", { ad_id: currentAd.id });
      setStatus(`Ad asset unavailable (${shortUrl(failedUrl)}) — skipping ad.`, "error");
      finishAd("source_error");
      setTimeout(() => setStatus(null), 3500);
    }
  }

  function startAdCountdown(ad) {
    // Target length = duration cap if set (the protocol's 15 s), else
    // the asset's natural duration. The cap also terminates the ad early.
    const target =
      adDurationCap != null
        ? adDurationCap
        : (ad.duration_sec || 0);
    const tick = () => {
      const remaining = Math.max(0, target - adVideo.currentTime);
      adCountdown.textContent = `Ad: ${Math.ceil(remaining)}s`;
      if (adDurationCap != null && adVideo.currentTime >= adDurationCap) {
        // Enforce the spec-mandated duration even if the asset is longer.
        finishAd("duration_cap");
      }
    };
    tick();
    adCountdownInterval = setInterval(tick, 250);
  }

  function finishAd(reason) {
    if (!currentAd) return;
    const ad = currentAd;
    window.experiment.Session.log("ad_end", {
      ad_id: ad.id,
      placement: ad.placement,
      category: ad.category || null,
      source: ad.source || null,
      duration_target_sec: adDurationCap,
      title_id: titleId(),
      reason,
      t_ad: adVideo ? adVideo.currentTime : null,
    });
    const placement = ad.placement;
    hardStopAd();
    const next = () => {
      if (placement === "preroll" || placement === "midroll") {
        content.classList.remove("hidden");
        playContent();
      } else if (placement === "postroll") {
        // A0: content already ended; ad finished — tear down and show done.
        Player.teardown("postroll_complete");
        window.experiment.show("done");
      }
    };
    const ex = ad.explanation;
    if (ex && ex.text && ex.layout === "after" && reason !== "source_error") showAfterCard(ad, next);
    else next();
  }

  function hardStopAd() {
    if (adCountdownInterval) {
      clearInterval(adCountdownInterval);
      adCountdownInterval = null;
    }
    clearBanner();
    hideExplanation();
    adControls.classList.add("hidden");
    adVideo.pause();
    adVideo.removeAttribute("src");
    adVideo.classList.add("hidden");
    playerControls.classList.remove("hidden");
    currentAd = null;
    adDurationCap = null;
  }

  // ---------------------------------------------------------------- banner
  function showBannerIfConfigured(ad) {
    if (!ad.banner || !ad.banner.show) return;
    const { Session } = window.experiment;
    const showAt = ad.banner.show_at_ad_sec ?? 0;
    const hideAt = ad.banner.hide_at_ad_sec ?? ad.duration_sec ?? 10;

    bannerTimers.push(
      setTimeout(() => {
        banner.textContent = ad.banner.text || "";
        banner.classList.remove("hidden");
        Session.log("banner_shown", {
          ad_id: ad.id,
          title_id: titleId(),
          text: ad.banner.text,
        });
      }, showAt * 1000)
    );
    bannerTimers.push(
      setTimeout(() => {
        banner.classList.add("hidden");
        Session.log("banner_hidden", { ad_id: ad.id, title_id: titleId() });
      }, hideAt * 1000)
    );
    banner.onclick = () =>
      Session.log("banner_click", {
        ad_id: ad.id,
        title_id: titleId(),
        text: ad.banner.text,
      });
  }

  function clearBanner() {
    bannerTimers.forEach((id) => clearTimeout(id));
    bannerTimers = [];
    banner.classList.add("hidden");
    banner.textContent = "";
  }
})();
