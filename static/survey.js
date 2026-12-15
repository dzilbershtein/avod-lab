/*
 * survey.js — Experiment 1 pre- and post-exposure questionnaire.
 *
 * Exposes window.experiment.Survey with:
 *   .openPre(onComplete)   renders the pre-exposure battery, calls onComplete()
 *   .openPost(onComplete)  renders the post-exposure battery, calls onComplete()
 *
 * Each survey page is logged as:
 *   Session.log("survey_page", { survey, page, responses })
 * The final page logs:
 *   Session.log("survey_complete", { survey, all_responses })
 *
 * Attention-check results are included in the page payload as
 *   { attn_pre_pass: true/false, attn_post_pass: true/false }
 *
 * Scales used
 * -----------
 *   Persuasion knowledge  : 3 items written for this study, informed by
 *                           Friestad & Wright (1994); pk_1 scepticism,
 *                           pk_2/pk_3 recognition of persuasive intent
 *   IUIPC                 : 9 items from Malhotra et al. (2004), 3 per subscale —
 *                           collection verbatim; awareness simplified but keeping
 *                           the original normative formulation; control keeps
 *                           ctl_3, with ctl_1/ctl_2 newly written. See README.
 *   Intrusiveness         : 7 items from Li, Edwards & Lee (2002), verbatim —
 *                           one stem ("When the ad played, I thought it was…")
 *                           and the seven adjectives, shown as a grid
 *   Irritation            : 5 items written for this study
 *   Ad / platform attitude: 3-item semantic differentials
 *   Consent form             : 6 required checkboxes (page 0 of pre-survey)
 *   Perceived ad-content fit : 3 items (rel_1–rel_3; H3b/H3c mediator)
 *   Skip intention           : 1 item
 *   Perceived control        : 3 items (ctrl_1–ctrl_3; page 5, all conditions) —
 *                              serves as both the A3 manipulation check and the
 *                              proposed mediator for H1a
 *   Relevance manipulation check : 1 item (manip_relevance; page 5, all conditions)
 *   Perceived tracking       : 2 items (track_1–track_2; page 5, all conditions) —
 *                              exploratory; the proposed route behind H2b
 *
 * Experiment 2 sessions (cfg.experiment === "exp2") additionally get, before
 * the video: vod_days and vod_time on the background page and a cognitive
 * orientation page (nfc, susc, skep: the TORS items, 1–7; with its own
 * attention check, attn_orient) in place of the persuasion-knowledge page; after the video: perceived transparency (tr_1–3,
 * all cells), explanation quality (exq_1–5, not B0), ad fit to "people like
 * me" with perceived privacy threat (pthr_1–3, pthr_2 reverse-scored) and
 * two manipulation checks. Exp 2 sessions do NOT get pk_1–3, ctrl_1–3, track_1–2, sat_1,
 * ad_att_1–3, plat_att_1–3, skip_1, manip_prior_ad or irr_1–5
 * (EXP2_DROPPED_ITEMS).
 * Experiment 1 pages are unchanged.
 */

(() => {
  "use strict";

  // ── helpers ────────────────────────────────────────────────────────────────

  const L7  = (id, label, extra = {}) => ({ id, type: "likert7",  label, ...extra });
  const RDO = (id, label, options)    => ({ id, type: "radio",    label, options });
  const SD  = (id, left, right, grp)  => ({ id, type: "semdiff",  left, right, _group: grp || null });
  const CHK = (id, label)             => ({ id, type: "checkbox", label, _required: true });
  const ATT = (id, correct)           => L7(id,
    `Attention check — please select "${LABELS7[correct - 1]}" (${correct}) to confirm you are reading carefully.`,
    { _attn: true, _correct: correct });

  const LABELS7 = ["Strongly disagree","Disagree","Somewhat disagree",
                   "Neither agree nor disagree",
                   "Somewhat agree","Agree","Strongly agree"];
  const LABELS5 = ["Not at all","Slightly","Moderately","Quite a bit","Completely"];

  const isExp2 = () => (window.experiment.cfg || {}).experiment === "exp2";
  const exp2Cell = () => (window.experiment.cfg || {}).exp2_cell || {};

  // ── Pre-survey pages ────────────────────────────────────────────────────────

  const PRE_PAGES = [
    {
      id: "consent",
      title: "Statement of Consent",
      intro: "Designing Tolerable Ad Breaks: Placement, Relevance, and Explanatory Transparency in Ad-Supported Video Streaming · Maastricht University\n\nBefore participating, please confirm each of the following items by ticking the corresponding box. You will not be able to continue to the study until all required items are ticked.",
      items: [
        CHK("consent_read",
          "I confirm that I have read and understood the information about this study on the previous page and have had the opportunity to consider whether to participate."),
        CHK("consent_age",
          "I am at least 18 years of age."),
        CHK("consent_voluntary",
          "I understand that my participation is voluntary, and that I am free to withdraw at any time during the session by closing the browser tab, without giving a reason and without penalty."),
        CHK("consent_data",
          "I consent to the collection and processing of the data described on the previous page (my responses to the questionnaire and a record of my interactions with the streaming simulator), under the conditions described."),
        CHK("consent_deletion",
          "I understand that I may request deletion of my data within 14 days of participation by emailing the principal investigator, after which deletion is no longer technically possible."),
        CHK("consent_publication",
          "I consent to the anonymous publication of the research results, including possible deposit of fully anonymous data in a public scientific repository under a Creative Commons CC-BY 4.0 licence."),
      ],
    },
    {
      id: "demographics",
      title: "Background questions",
      intro: "Please answer a few short questions before you start. Your answers are kept confidential and used only for research purposes.",
      items: [
        RDO("age", "Your age group",
          ["18–24", "25–34", "35–44", "45–54", "55 or older"]),
        RDO("gender", "Gender",
          ["Male", "Female", "Non-binary / third gender", "Prefer not to say"]),
        RDO("vod_freq",
          "How often do you watch ad-supported streaming video (e.g. YouTube with ads, Netflix, Prime Video, etc.)?",
          ["Daily", "Several times a week", "Weekly", "Less than weekly",
           "Never or almost never"]),
      ],
    },
    {
      id: "persuasion_knowledge",
      title: "Your views on advertising",
      intro: "Please rate your agreement with each statement.\n(1 = Strongly disagree  ·  7 = Strongly agree)",
      items: [
        L7("pk_1", "Advertisers try to get people to buy things they don't really need."),
        L7("pk_2", "When I see an ad, I can tell it is designed to persuade me."),
        L7("pk_3", "I understand the techniques that advertisers use to influence people."),
      ],
    },
    {
      id: "privacy_concern",
      title: "Online privacy",
      intro: "Please rate your agreement with each statement.\n(1 = Strongly disagree  ·  7 = Strongly agree)",
      items: [
        L7("iuipc_col_1",
          "It bothers me to give personal information to so many online companies."),
        L7("iuipc_col_2",
          "I am concerned that online companies are collecting too much personal information about me."),
        L7("iuipc_col_3",
          "When online companies ask me for personal information, I sometimes think twice before providing it."),
        L7("iuipc_ctl_1",
          "Online companies should be required to get my permission before using my personal information for any purpose."),
        L7("iuipc_ctl_2",
          "I want to have complete control over what online companies do with my personal information."),
        L7("iuipc_ctl_3",
          "Consumer online privacy is really a matter of consumers' right to exercise control over how their information is collected, used, and shared."),
        L7("iuipc_awa_1",
          "Online companies should clearly disclose how they use the personal information they collect from me."),
        L7("iuipc_awa_2",
          "Online companies' privacy policies should be clear and easy to find."),
        L7("iuipc_awa_3",
          "It is very important to me to be aware of what online companies do with my personal information."),
        ATT("attn_pre", 6),
      ],
    },
  ];

  // ── Experiment 2: extra pre-survey items ────────────────────────────────────

  const EXP2_BACKGROUND_ITEMS = [
    RDO("vod_days", "When do you mostly watch streaming video?",
      ["Mostly on weekdays", "Mostly at weekends"]),
    RDO("vod_time", "At what time of day do you usually watch?",
      ["Daytime (9am–6pm)", "Evening or night (after 6pm or before 9am)"]),
  ];

  // ===== Cognitive orientation — TORS items ================================
  // The nine items kept by the confirmatory factor analysis of Schellingerhout
  // et al. (2026, Table 7; wording from their TORS repository): need for
  // cognition Q1, Q3, Q4 (Cacioppo & Petty, 1982; all three REVERSE-scored),
  // susceptibility to persuasion Q13, Q14, Q16 (Kaptein et al., 2009),
  // scepticism Q19, Q20, Q21 (Hurtt, 2010), plus the other two orientations,
  // measured for exploratory analyses only (they do not assign the cell):
  // need for closure Q8, Q11 (Webster & Kruglanski, 1994; both express LOW
  // closure, so reverse-score them in analysis) and AI expertise Q22-Q25.
  // Neither affected ad-explanation preferences in that paper. The server
  // scores only the subscales in exp2.orientation.subscales, so clos_ and
  // aiexp_ answers are stored but not used for assignment.
  // 1–7 agreement here (the paper used 1–5). Keep the ID prefixes: the server
  // scores each subscale by prefix and reverses the items listed in
  // exp2.orientation.reverse_items. These answers assign the cell, so the page
  // has its own attention check (attn_orient; the server ignores attn_ ids).
  const EXP2_ORIENTATION_ITEMS = [
    L7("nfc_1",  "When something I read confuses me, I just put it down and forget it."),
    L7("nfc_2",  "I have difficulty thinking in new and unfamiliar situations."),
    L7("nfc_3",  "Simply knowing the answer rather than understanding the reasons for the answer to a problem is fine with me."),
    L7("susc_1", "I always follow advice from my general practitioner."),
    L7("susc_2", "If someone from my social network notifies me about a good book, I tend to read it."),
    ATT("attn_orient", 2),
    L7("susc_3", "When I like someone, I am more inclined to believe them."),
    L7("skep_1", "I usually notice inconsistencies in explanations."),
    L7("skep_2", "I like to understand the reason for other people's behavior."),
    L7("skep_3", "I often reject statements unless I have proof that they are true."),
    L7("clos_1", "Even after I've made up my mind about something, I am always eager to consider a different opinion."),
    L7("clos_2", "When thinking about a problem, I consider as many different opinions on the issue as possible."),
    L7("aiexp_1", "I understand what artificial intelligence is."),
    L7("aiexp_2", "I know how AI differs from traditional algorithms."),
    L7("aiexp_3", "I know what types of tasks AI performs well on and what types it performs poorly on."),
    L7("aiexp_4", "AI can perform most tasks better than humans can."),
  ];
  // ===== END cognitive orientation ===========================================

  // Items Experiment 1 asks but Experiment 2 does not. Pages left empty by
  // this are dropped (persuasion_knowledge, irritation, secondary_attitudes).
  // Irritation (irr_1–5) is dropped because it correlated r = .85 with
  // intrusiveness in Exp 1 and has no published source; Exp 2's primary
  // outcome is the Li, Edwards & Lee (2002) intrusiveness scale alone.
  const EXP2_DROPPED_ITEMS = new Set([
    "pk_1", "pk_2", "pk_3",
    "ctrl_1", "ctrl_2", "ctrl_3",
    "track_1", "track_2",
    "sat_1", "ad_att_1", "ad_att_2", "ad_att_3",
    "plat_att_1", "plat_att_2", "plat_att_3",
    "skip_1", "manip_prior_ad",
    "irr_1", "irr_2", "irr_3", "irr_4", "irr_5",
  ]);
  const dropExp2Items = (pages) => pages
    .map((p) => ({ ...p, items: p.items.filter((i) => !EXP2_DROPPED_ITEMS.has(i.id)) }))
    .filter((p) => p.items.length > 0);

  function buildPrePages() {
    if (!isExp2()) return PRE_PAGES;
    // The orientation page takes the place of the persuasion-knowledge page.
    const pk = PRE_PAGES.findIndex((p) => p.id === "persuasion_knowledge");
    const pages = dropExp2Items(PRE_PAGES);
    pages.find((p) => p.id === "demographics").items.push(...EXP2_BACKGROUND_ITEMS);
    pages.splice(pk, 0, {
      id: "cognitive_orientation",
      title: "How you think",
      intro: "Please rate your agreement with each statement.\n(1 = Strongly disagree  ·  7 = Strongly agree)",
      items: EXP2_ORIENTATION_ITEMS,
    });
    return pages;
  }

  // ── Experiment 2: extra post-survey pages ───────────────────────────────────

  function exp2PostPages() {
    const pages = [];
    if (exp2Cell().explanation_type && exp2Cell().explanation_type !== "none") {
      pages.push({
        id: "explanation_quality",
        title: "About the explanation",
        intro: "The ad came with an explanation of why you saw it. Please rate your agreement.\n(1 = Strongly disagree  ·  7 = Strongly agree)",
        items: [
          // Criteria useful / transparent / trustworthy from Schellingerhout
          // et al. (2026); explanation aims of Tintarev & Masthoff (2007).
          L7("exq_1", "The explanation of why I saw this ad was useful."),
          L7("exq_2", "The explanation was transparent about why the ad was chosen."),
          L7("exq_3", "I trusted the explanation of why I saw this ad."),
          // Style manipulation checks (exq_4, exq_5):
          // persuasiveness aim, Tintarev & Masthoff (2007); wording as in
          // Chatti et al. (2022, UMAP).
          L7("exq_4", "The explanation was convincing."),
          // understandability, as in Lubos et al. (2024, UMAP Adjunct).
          L7("exq_5", "The explanation was easy to understand."),
        ],
      });
    }
    pages.push({
      id: "ad_and_you",
      title: "The ad and you",
      intro: "Please rate your agreement.\n(1 = Strongly disagree  ·  7 = Strongly agree)",
      items: [
        L7("fit_me_1", "This ad seemed to be meant for people like me."),
        // Perceived privacy threat (RQ5 route), all cells. pthr_1 and pthr_2:
        // Knijnenburg & Kobsa (2013, ACM TiiS 3(3)), "perceived privacy threats",
        // "the system" -> "the streaming service"; pthr_2 is REVERSE-scored.
        // pthr_3: Najafian et al. (2021, UMAP) item P4, adapted from "this group
        // explanation" to "this ad". Replaces the Perceived Surveillance Scale,
        // whose wording was too strong for ads chosen from three profile answers.
        L7("pthr_1", "The streaming service has too much information about me."),
        L7("pthr_2", "The streaming service does not know anything I would be uncomfortable sharing with it."),
        L7("pthr_3", "This ad used more information about me than I am comfortable with."),
      ],
    });
    return pages;
  }

  // Perceived transparency, all Exp 2 cells (B0 included).
  // Adapted from the transparency instrument of Hellmann, Hernandez-Bocanegra
  // & Ziegler (2022), Joint Proceedings of the ACM IUI Workshops 2022, CEUR
  // 3124: Input item 1, Output item 5, Functionality item 7; reworded from
  // 'items/recommendations' to 'this ad'; 7-point instead of 5-point.
  const EXP2_TRANSPARENCY_PAGE = {
    id: "transparency",
    title: "About the ad (continued)",
    intro: "Please rate your agreement.\n(1 = Strongly disagree  ·  7 = Strongly agree)",
    items: [
      L7("tr_1", "It was clear to me what kind of data the service used to choose this ad."),
      L7("tr_2", "I understood why the service determined that this ad would suit me."),
      L7("tr_3", "The service provided information to understand why this ad was shown."),
    ],
  };

  const EXP2_MANIP_ITEMS = [
    RDO("manip_reason", "What reason, if any, were you given for why you saw this ad?",
      ["No reason was given", "The video I chose", "My answers to the questions at the start",
       "I don't remember"]),
    L7("manip_answers", "The ad was chosen using my answers to the questions at the start."),
  ];

  // ── Post-survey pages ────────────────────────────────────────────────────────

  function buildPostPages() {
    const pages = [
      {
        id: "intrusiveness",
        title: "About the ad",
        // Li, Edwards & Lee (2002) verbatim: one stem, seven adjectives, in the
        // published order. Ids keep their earlier mapping to the adjectives.
        intro: "When the ad played, I thought it was…\n(1 = Strongly disagree  ·  7 = Strongly agree)",
        matrix: true,
        items: [
          L7("int_7", "distracting"),
          L7("int_4", "disturbing"),
          L7("int_2", "forced"),
          L7("int_6", "interfering"),
          L7("int_1", "intrusive"),
          L7("int_3", "invasive"),
          L7("int_5", "obtrusive"),
        ],
      },
      {
        id: "irritation",
        title: "About the ad (continued)",
        intro: "Please rate your agreement.\n(1 = Strongly disagree  ·  7 = Strongly agree)",
        items: [
          L7("irr_1", "I found the ad irritating."),
          L7("irr_2", "I found the ad annoying."),
          L7("irr_3", "I found the ad frustrating."),
          L7("irr_4", "I found the ad unpleasant."),
          L7("irr_5", "I was bothered by the ad."),
        ],
      },
      {
        id: "secondary_attitudes",
        title: "Your experience",
        intro: "Please answer the following questions about your experience.",
        items: [
          L7("sat_1", "Overall, I was satisfied with the viewing experience."),
          SD("ad_att_1",   "Bad",          "Good",        "My overall attitude toward the ad:"),
          SD("ad_att_2",   "Unfavourable", "Favourable",  null),
          SD("ad_att_3",   "Negative",     "Positive",    null),
          SD("plat_att_1", "Bad",          "Good",        "My overall attitude toward this platform:"),
          SD("plat_att_2", "Unfavourable", "Favourable",  null),
          SD("plat_att_3", "Untrustworthy","Trustworthy", null),
        ],
      },
      {
        id: "skip_intention",
        title: "About the ad (continued)",
        intro: "Please rate your agreement.\n(1 = Strongly disagree  ·  7 = Strongly agree)",
        items: [
          L7("rel_1", "The advertised product was relevant to the video I watched."),
          L7("rel_2", "The ad fit well with the content I chose."),
          L7("rel_3", "It made sense to show this particular ad with this video."),
          L7("skip_1", "If I could have skipped this ad, I would have."),
          ATT("attn_post", 5),
        ],
      },
      {
        id: "manip_checks",
        title: "A few more questions",
        intro: null,
        items: buildManipItems(),
      },
    ];
    if (!isExp2()) return pages;
    // Exp 2: drop the Exp 1-only items, add transparency right after the
    // intrusiveness page, its own pages before the last one, and its checks on
    // the last page.
    const out = dropExp2Items(pages);
    // Without skip_1 that page holds only ad-content fit and attn_post, so Exp 2
    // logs it as "ad_content_fit". Exp 1 keeps "skip_intention", as in its data.
    out.find((p) => p.id === "skip_intention").id = "ad_content_fit";
    out.splice(out.findIndex((p) => p.id === "intrusiveness") + 1, 0, EXP2_TRANSPARENCY_PAGE);
    out.splice(out.length - 1, 0, ...exp2PostPages());
    out[out.length - 1].items.push(...EXP2_MANIP_ITEMS);
    return out;
  }

  function buildManipItems() {
    const items = [];
    items.push(
      L7("ctrl_1", "I felt in control of when the ad played."),
      L7("ctrl_2", "It was up to me how the ad fit into my viewing."),
      L7("ctrl_3", "I had a say in how the advertising interrupted my video."),
      RDO("manip_ad_seen",
        "Did an ad play at any point while you were watching?",
        ["Yes, and I watched it", "Yes, but I did not pay much attention to it", "No"]),
      RDO("manip_prior_ad",
        "Had you seen this specific advertisement before today?",
        ["Yes", "No", "Not sure"]),
      L7("manip_relevance",
        "The ad appeared to be chosen based on the type of video I watched."),
      // perceived tracking (exploratory; the route behind H2b)
      L7("track_1", "This ad seemed to use personal information about me, beyond the video I chose."),
      L7("track_2", "Seeing this ad made me feel watched by the service.")
    );
    return items;
  }

  // ── Renderer ────────────────────────────────────────────────────────────────

  function renderPage(container, page, responses) {
    container.innerHTML = "";

    const h2 = el("h2", "survey-title", page.title);
    container.appendChild(h2);

    if (page.intro) {
      const p = el("p", "survey-intro" + (page.matrix ? " survey-stem" : ""));
      p.textContent = page.intro;
      container.appendChild(p);
    }

    if (page.matrix) {
      container.appendChild(renderMatrix(page.items, responses));
      return;
    }

    for (const item of page.items) {
      if (item._group) {
        container.appendChild(el("p", "survey-group-label", item._group));
      }
      container.appendChild(renderItem(item, responses));
    }
  }

  // One stem, several short 7-point items: a grid with one row per item and the
  // scale points as columns, so it reads as a single question.
  function renderMatrix(items, responses) {
    const table = el("div", "likert-matrix");
    const head = el("div", "matrix-row matrix-head");
    head.appendChild(el("span", "matrix-label"));
    for (let v = 1; v <= 7; v++) head.appendChild(el("span", "matrix-cell", String(v)));
    table.appendChild(head);
    for (const item of items) {
      const row = el("div", "matrix-row survey-item");
      row.dataset.id = item.id;
      row.appendChild(el("span", "matrix-label", item.label));
      for (let v = 1; v <= 7; v++) {
        const cell = el("label", "matrix-cell");
        const inp = document.createElement("input");
        inp.type = "radio";
        inp.name = item.id;
        inp.value = v;
        inp.setAttribute("aria-label", `${item.label}: ${v}`);
        if (responses[item.id] === v) inp.checked = true;
        cell.appendChild(inp);
        row.appendChild(cell);
      }
      table.appendChild(row);
    }
    const anchors = el("div", "matrix-row matrix-anchors");
    anchors.appendChild(el("span", "matrix-label"));
    anchors.appendChild(el("span", "matrix-anchor-left", LABELS7[0]));
    anchors.appendChild(el("span", "matrix-anchor-right", LABELS7[6]));
    table.appendChild(anchors);
    return table;
  }

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls)  e.className = cls;
    if (text) e.textContent = text;
    return e;
  }

  function renderItem(item, responses) {
    const wrap = el("div", "survey-item");
    wrap.dataset.id = item.id;

    if (item.type === "likert7" || item.type === "likert5") {
      const labels = item.labels || (item.type === "likert7" ? LABELS7 : LABELS5);
      const n = labels.length;
      const lbl = el("p", "survey-item-label" + (item._attn ? " attn-check" : ""), item.label);
      wrap.appendChild(lbl);

      const row = el("div", "likert-radios");
      row.dataset.n = n;
      for (let v = 1; v <= n; v++) {
        const cell = el("label", "likert-cell");
        const inp  = document.createElement("input");
        inp.type  = "radio";
        inp.name  = item.id;
        inp.value = v;
        if (responses[item.id] === v) inp.checked = true;
        cell.appendChild(inp);
        cell.appendChild(el("span", "likert-val", String(v)));
        row.appendChild(cell);
      }

      const anchors = el("div", "likert-anchors");
      anchors.appendChild(el("span", null, labels[0]));
      anchors.appendChild(el("span", null, labels[n - 1]));

      wrap.appendChild(row);
      wrap.appendChild(anchors);
      return wrap;
    }

    if (item.type === "semdiff") {
      const row = el("div", "semdiff-row");
      row.appendChild(el("span", "semdiff-pole semdiff-left", item.left));
      const radios = el("div", "semdiff-radios");
      for (let v = 1; v <= 7; v++) {
        const cell = el("label", "semdiff-cell");
        const inp  = document.createElement("input");
        inp.type  = "radio";
        inp.name  = item.id;
        inp.value = v;
        if (responses[item.id] === v) inp.checked = true;
        cell.appendChild(inp);
        cell.appendChild(el("span", "semdiff-val", String(v)));
        radios.appendChild(cell);
      }
      row.appendChild(radios);
      row.appendChild(el("span", "semdiff-pole semdiff-right", item.right));
      wrap.appendChild(row);
      return wrap;
    }

    if (item.type === "checkbox") {
      const lbl = el("label", "checkbox-option" + (item._required ? "" : " checkbox-optional"));
      const inp = document.createElement("input");
      inp.type  = "checkbox";
      inp.name  = item.id;
      inp.id    = item.id;
      if (responses[item.id] === true) inp.checked = true;
      lbl.appendChild(inp);
      lbl.appendChild(el("span", null, item.label));
      wrap.appendChild(lbl);
      return wrap;
    }

    if (item.type === "radio") {
      wrap.appendChild(el("p", "survey-item-label", item.label));
      const opts = el("div", "radio-options");
      for (const opt of item.options) {
        const lbl  = el("label", "radio-option");
        const inp  = document.createElement("input");
        inp.type  = "radio";
        inp.name  = item.id;
        inp.value = opt;
        if (responses[item.id] === opt) inp.checked = true;
        lbl.appendChild(inp);
        lbl.appendChild(el("span", null, opt));
        opts.appendChild(lbl);
      }
      wrap.appendChild(opts);
      return wrap;
    }

    return wrap;
  }

  // ── Response collection ─────────────────────────────────────────────────────

  function collectPage(container, page, responses) {
    for (const item of page.items) {
      if (item.type === "checkbox") {
        const cb = container.querySelector(`input[name="${item.id}"]`);
        if (cb) responses[item.id] = cb.checked;
        continue;
      }
      const checked = container.querySelector(`input[name="${item.id}"]:checked`);
      if (checked) {
        responses[item.id] = (item.type === "semdiff" ||
                              item.type === "likert7"  ||
                              item.type === "likert5")
          ? parseInt(checked.value, 10) : checked.value;
      }
    }
  }

  function validatePage(container, page, responses) {
    const missing = [];
    for (const item of page.items) {
      const isMissing = item.type === "checkbox"
        ? (item._required && responses[item.id] !== true)
        : (responses[item.id] == null);
      if (isMissing) {
        missing.push(item.id);
        container.querySelector(`.survey-item[data-id="${item.id}"]`)
          ?.classList.add("missing");
      } else {
        container.querySelector(`.survey-item[data-id="${item.id}"]`)
          ?.classList.remove("missing");
      }
    }
    return missing;
  }

  // ── Survey runner ───────────────────────────────────────────────────────────

  function runSurvey({ bodyEl, backBtn, nextBtn, progressEl, pages, surveyId, step, lastLabel, finalLabel, onComplete }) {
    let pageIdx = 0;
    const responses = {};

    function goTo(idx) {
      pageIdx = idx;
      renderPage(bodyEl, pages[idx], responses);
      // Where this questionnaire sits in the whole study (the intro's three
      // steps), how far through it the participant is, and when it ends.
      if (step) {
        const last = idx === pages.length - 1;
        const header = el("div", "survey-step-header");
        header.appendChild(el("p", "survey-step",
          `${step} · ${last ? lastLabel : `page ${idx + 1} of ${pages.length}`}`));
        const bar = el("div", "survey-step-bar");
        const fill = el("div", "survey-step-fill");
        fill.style.width = `${((idx + 1) / pages.length) * 100}%`;
        bar.appendChild(fill);
        header.appendChild(bar);
        bodyEl.prepend(header);
      }
      window.scrollTo(0, 0);
      backBtn.classList.toggle("hidden", idx === 0);
      nextBtn.textContent = idx < pages.length - 1 ? "Next →" : (finalLabel || "Submit");
      if (progressEl) progressEl.textContent = step ? "" : `Page ${idx + 1} of ${pages.length}`;
    }

    backBtn.onclick = () => {
      collectPage(bodyEl, pages[pageIdx], responses);
      goTo(pageIdx - 1);
    };

    nextBtn.onclick = () => {
      collectPage(bodyEl, pages[pageIdx], responses);
      const missing = validatePage(bodyEl, pages[pageIdx], responses);
      if (missing.length) {
        let errEl = bodyEl.querySelector(".survey-error");
        if (!errEl) {
          errEl = el("p", "survey-error", "Please answer all questions before continuing.");
          bodyEl.prepend(errEl);
        } else {
          errEl.textContent = "Please answer all questions before continuing.";
        }
        window.scrollTo(0, 0);
        return;
      }

      const page = pages[pageIdx];
      const payload = { survey: surveyId, page: page.id, responses: {} };
      for (const item of page.items) {
        if (responses[item.id] != null) {
          payload.responses[item.id] = responses[item.id];
          if (item._attn)
            payload.responses[`${item.id}_pass`] = (responses[item.id] === item._correct);
        }
      }
      window.experiment.Session.log("survey_page", payload);

      if (pageIdx < pages.length - 1) {
        goTo(pageIdx + 1);
      } else {
        window.experiment.Session.log("survey_complete",
          { survey: surveyId, all_responses: responses });
        onComplete(responses);
      }
    };

    goTo(0);
  }

  // ── Public API ──────────────────────────────────────────────────────────────

  const Survey = {
    openPre(onComplete) {
      runSurvey({
        bodyEl:     document.getElementById("pre-survey-body"),
        backBtn:    document.getElementById("pre-back"),
        nextBtn:    document.getElementById("pre-next"),
        progressEl: document.getElementById("pre-progress"),
        pages:      buildPrePages(),
        surveyId:   "pre",
        step:       "Step 1 of 3 · Questions before the video",
        lastLabel:  "last page before the video",
        finalLabel: "Continue to the video →",
        onComplete,
      });
    },
    openPost(onComplete) {
      runSurvey({
        bodyEl:     document.getElementById("post-survey-body"),
        backBtn:    document.getElementById("post-back"),
        nextBtn:    document.getElementById("post-next"),
        progressEl: document.getElementById("post-progress"),
        pages:      buildPostPages(),
        surveyId:   "post",
        step:       "Step 3 of 3 · Questions about your experience",
        lastLabel:  "last page",
        finalLabel: "Submit and finish the study",
        onComplete,
      });
    },
  };

  window.experiment = window.experiment || {};
  window.experiment.Survey = Survey;
})();
