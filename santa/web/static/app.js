/* L'atelier du Père Noël : interface (sans dépendance). Tout le texte inséré passe par textContent ou esc(). */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const DICT = window.I18N;
  const LANGS = ["fr", "en"];
  const IMG = {
    santa: "/static/img/santa.png",
    profiler: "/static/img/profiler.png",
    trend: "/static/img/trend.png",
    grinch: "/static/img/grinch.png",
  };
  const EMOJI = {
    santa: "🎅",
    profiler: "🧝",
    trend: "🦌",
    grinch: "😠",
    user: "🙂",
  };

  /* ---------- Langue ---------- */
  function store(key, value) {
    try {
      if (value === undefined) return localStorage.getItem(key);
      localStorage.setItem(key, value);
    } catch (_) {
      /* stockage indisponible */
    }
    return null;
  }
  let lang = (() => {
    const saved = store("santa-lang");
    if (LANGS.includes(saved)) return saved;
    return (navigator.language || "fr").toLowerCase().startsWith("en")
      ? "en"
      : "fr";
  })();

  function t(key, vars) {
    let s = (DICT[lang] && DICT[lang][key]) ?? DICT.fr[key] ?? key;
    if (vars)
      for (const [k, v] of Object.entries(vars)) s = s.replaceAll(`{${k}}`, v);
    return s;
  }
  const name = (agent) => t(`a.${agent}`);
  const short = (agent) => t(`short.${agent}`);

  /* ---------- Session du navigateur : un identifiant par onglet, jamais partagé ---------- */
  const sid = (() => {
    try {
      let v = sessionStorage.getItem("santa-sid");
      if (!v) {
        const b = crypto.getRandomValues(new Uint8Array(16));
        v = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
        sessionStorage.setItem("santa-sid", v);
      }
      return v;
    } catch (_) {
      return Math.random().toString(16).slice(2).padEnd(16, "0");
    }
  })();

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const el = {
    welcome: $("welcome"),
    conversation: $("conversation"),
    log: $("log"),
    typing: $("typing"),
    composer: $("composer"),
    answer: $("answer"),
    send: $("send"),
    stop: $("stop"),
    status: $("status"),
    restart: $("restart"),
    again: $("again"),
    start: $("start"),
    alert: $("alert"),
    steps: $("steps"),
    meters: $("meters"),
  };
  let config = null;
  let source = null;
  let replayLeft = 0;
  let seenThreads = new Set();
  let received = []; // tous les événements du run en cours : sert à re-rendre après un changement de langue
  let alertKey = null;

  /* ---------- Rendu sûr du texte (Markdown minimal) ---------- */
  const esc = (s) =>
    s.replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );

  function inline(raw) {
    let s = esc(raw);
    s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>");
    s = s.replace(
      /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>',
    );
    s = s.replace(
      /(^|[\s(>])(https?:\/\/[^\s<)]+[^\s<).,;:])/g,
      '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>',
    );
    return s;
  }

  function markdown(src) {
    const out = [];
    let list = null;
    let para = [];
    const flushPara = () => {
      if (para.length) {
        out.push(`<p>${para.map(inline).join("<br>")}</p>`);
        para = [];
      }
    };
    const flushList = () => {
      if (list) {
        out.push(`</${list}>`);
        list = null;
      }
    };
    for (const line of src.replace(/\r/g, "").split("\n")) {
      const tl = line.trim();
      let m;
      if (!tl) {
        flushPara();
        flushList();
        continue;
      }
      if ((m = tl.match(/^(#{1,4})\s+(.*)$/))) {
        flushPara();
        flushList();
        out.push(`<p><strong>${inline(m[2])}</strong></p>`);
        continue;
      }
      if ((m = tl.match(/^(\d+)[.)]\s+(.*)$/))) {
        flushPara();
        if (list !== "ol") {
          flushList();
          out.push("<ol>");
          list = "ol";
        }
        out.push(`<li>${inline(m[2])}</li>`);
        continue;
      }
      if ((m = tl.match(/^[-*•]\s+(.*)$/))) {
        flushPara();
        if (list !== "ul") {
          flushList();
          out.push("<ul>");
          list = "ul";
        }
        out.push(`<li>${inline(m[1])}</li>`);
        continue;
      }
      if (list && /^\s/.test(line)) {
        out.push(`<li>${inline(tl)}</li>`);
        continue;
      }
      flushList();
      para.push(tl);
    }
    flushPara();
    flushList();
    return out.join("");
  }

  /* ---------- Journal ---------- */
  function nearBottom() {
    const l = el.log;
    return l.scrollHeight - l.scrollTop - l.clientHeight < 140;
  }
  function append(node) {
    const stick = nearBottom();
    el.log.appendChild(node);
    if (stick) el.log.scrollTop = el.log.scrollHeight;
  }
  function make(tag, cls, html) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html !== undefined) n.innerHTML = html;
    return n;
  }

  /* Pixel art d'un agent (décoratif : le nom est toujours écrit à côté). */
  function icon(agent, cls = "chip-icon") {
    return IMG[agent]
      ? `<img class="${cls}" src="${IMG[agent]}" alt="" width="24" height="24" decoding="async">`
      : `<span aria-hidden="true">${EMOJI[agent]}</span>`;
  }

  function bubble(agent, htmlText, { report = false } = {}) {
    const root = make(
      "article",
      `msg msg--${agent}${report ? " msg--report" : ""}`,
    );
    root
      .appendChild(make("div", "msg__avatar", icon(agent, "pixel")))
      .setAttribute("aria-hidden", "true");
    const body = make("div", "msg__bubble");
    const who = report ? t("replies_to", { who: short(agent) }) : name(agent);
    body.appendChild(
      make(
        "h3",
        "msg__who",
        `${esc(who)}<span class="sr-only">${esc(t("says"))}</span>`,
      ),
    );
    body.appendChild(make("div", "msg__text", htmlText));
    root.appendChild(body);
    return root;
  }

  function chip(glyph, text, isHtml = false) {
    const p = make("p", "event");
    p.innerHTML = `<span aria-hidden="true">${isHtml ? glyph : esc(glyph)}</span> ${esc(text)}`;
    return p;
  }

  function reportBubble(agent, text) {
    const long = text.length > 260;
    const root = bubble(agent, "", { report: true });
    const bodyBubble = root.querySelector(".msg__bubble");
    const who = bodyBubble.querySelector(".msg__who");
    const content = markdown(text);
    if (!long) {
      bodyBubble.querySelector(".msg__text").innerHTML = content;
      return root;
    }
    const details = make("details");
    details.appendChild(
      make(
        "summary",
        "",
        esc(t(agent === "trend" ? "show_trend" : "show_profiler")),
      ),
    );
    details.appendChild(make("div", "msg__text", content));
    bodyBubble.replaceChildren(who, details);
    return root;
  }

  function firstSentence(text) {
    const flat = text
      .replace(/^#+\s.*$/gm, "")
      .replace(/[*_`]/g, "")
      .replace(/\s+/g, " ")
      .trim();
    const m = flat.match(/^(.{20,160}?[.!?…])(\s|$)/);
    return m ? m[1] : flat.slice(0, 110);
  }

  function verdictCard(v) {
    const card = make("section", "card card--verdict");
    card.appendChild(make("h3", "", esc(t("verdicts", { n: v.round }))));
    const list = make("ul", "verdicts");
    for (const it of v.items) {
      const li = make(
        "li",
        it.accepted ? "verdict verdict--ok" : "verdict verdict--ko",
      );
      const badge = make(
        "span",
        "verdict__badge",
        esc(t(it.accepted ? "accepted" : "rejected")),
      );
      const body = make("div", "verdict__body");
      body.appendChild(make("strong", "", esc(it.name)));
      const bits = [];
      if (it.defects) bits.push(t("flaws", { x: it.defects }));
      if (it.reason) bits.push(it.reason);
      if (it.save) bits.push(t("to_save", { x: it.save }));
      if (bits.length)
        body.appendChild(make("p", "", bits.map(esc).join(" · ")));
      li.append(badge, body);
      list.appendChild(li);
    }
    card.appendChild(list);
    return card;
  }

  function profileCard(md) {
    const card = make("section", "card card--profile");
    card.setAttribute("aria-labelledby", "profile-title");
    card.id = "profile-card";
    const h = make(
      "h3",
      "",
      `<span aria-hidden="true">📝</span> ${esc(t("profile_title"))}`,
    );
    h.id = "profile-title";
    card.appendChild(h);
    const rows = [];
    for (const raw of md.split("\n")) {
      const m = raw.trim().match(/^[-*]\s+([^:]+?)\s*:\s*(.+)$/);
      if (m) rows.push([m[1], m[2]]);
    }
    if (rows.length) {
      const dl = make("dl", "profile-grid");
      for (const [k, v] of rows) {
        dl.appendChild(make("dt", "", esc(k)));
        dl.appendChild(make("dd", "", inline(v)));
      }
      card.appendChild(dl);
    } else {
      card.appendChild(make("div", "", markdown(md)));
    }
    return card;
  }

  function ideasCard(md) {
    const card = make("section", "card card--ideas");
    card.setAttribute("aria-labelledby", "ideas-title");
    card.tabIndex = -1;
    card.id = "ideas-card";
    const h = make(
      "h3",
      "",
      `<span aria-hidden="true">🎁</span> ${esc(t("ideas_title"))}`,
    );
    h.id = "ideas-title";
    card.appendChild(h);
    card.appendChild(make("div", "", markdown(md)));
    return card;
  }

  /* ---------- Lutins, statut, étapes, jauges ---------- */
  function setElf(agent, activity) {
    for (const key of ["santa", "profiler", "trend", "grinch"]) {
      const node = $(`elf-${key}`);
      const mine = key === agent;
      const act = mine ? activity : "idle";
      node.classList.toggle(
        "is-active",
        mine && activity !== "idle" && activity !== "waiting",
      );
      node.classList.toggle("is-waiting", mine && activity === "waiting");
      const helperBusy =
        key === "santa" && ["profiler", "trend", "grinch"].includes(agent);
      const label = helperBusy
        ? t("act.helpers")
        : act === "idle"
          ? t("act.idle")
          : t(`act.${key}.${act}`);
      node.querySelector(".elf__state-text").textContent = label;
    }
  }
  function quote(agent, text) {
    if (/<profile>/.test(text || "")) text = t("quote_profile");
    const q = $(`elf-${agent}`).querySelector(".elf__quote");
    q.textContent = text
      ? `« ${text.replace(/\s+/g, " ").slice(0, 110)} »`
      : "";
  }
  function setStatus(text) {
    if (el.status.textContent !== text) el.status.textContent = text;
  }

  function showTyping(agent, activity) {
    const key = `st.${agent}.${activity}`;
    if (!(key in DICT.fr)) {
      el.typing.hidden = true;
      return;
    }
    el.typing.hidden = false;
    el.typing.querySelector(".typing__avatar").innerHTML = icon(agent, "pixel");
    el.typing.querySelector(".typing__text").textContent = t(key);
  }

  function setStep(step) {
    for (const li of el.steps.children) {
      const n = Number(li.dataset.step);
      li.classList.toggle("is-done", n < step);
      li.classList.toggle("is-current", n === step);
      if (n === step) li.setAttribute("aria-current", "step");
      else li.removeAttribute("aria-current");
    }
  }

  function setMeter(key, value, max) {
    $(`m-${key}`).max = max;
    $(`m-${key}`).value = Math.min(value, max);
    $(`m-${key}-txt`).textContent = `${value} / ${max}`;
  }

  /* ---------- Machine à événements ---------- */
  const handlers = {
    bootstrap() {
      setStatus(t("bootstrap"));
    },
    active(e) {
      setElf(e.agent, e.activity);
      if (!e.agent) {
        el.typing.hidden = true;
        return;
      }
      showTyping(e.agent, e.activity);
      const key = `st.${e.agent}.${e.activity}`;
      if (key in DICT.fr) setStatus(t(key));
    },
    user_message(e) {
      append(bubble("user", `<p>${esc(e.text).replace(/\n/g, "<br>")}</p>`));
      el.answer.disabled = true;
      el.send.disabled = true;
    },
    speak(e) {
      append(bubble(e.agent, markdown(e.text)));
      quote(e.agent, e.text);
    },
    thread(e) {
      if (seenThreads.has(e.agent)) return;
      seenThreads.add(e.agent);
      append(chip(icon(e.agent), t("joins", { who: short(e.agent) }), true));
    },
    delegate(e) {
      const key =
        e.to === "trend" && e.again ? "del.trend_again" : `del.${e.to}`;
      append(
        chip(
          `${icon("santa")} ➜ ${icon(e.to)}`,
          t(key, { n: e.round || 1 }),
          true,
        ),
      );
    },
    reply(e) {
      if (e.agent === "grinch") {
        append(bubble("grinch", markdown(e.text)));
        quote("grinch", firstSentence(e.text));
        return;
      }
      append(reportBubble(e.agent, e.text));
      quote(e.agent, e.text);
    },
    verdict(e) {
      append(verdictCard(e));
    },
    tool(e) {
      const search = /search/i.test(e.name);
      append(
        chip(
          search ? "🔍" : "📄",
          `${short(e.agent)} ${t(search ? "tool.search" : "tool.fetch")}${e.count > 1 ? ` (#${e.count})` : ""}`,
        ),
      );
    },
    progress(e) {
      setStep(e.step);
    },
    profile(e) {
      append(profileCard(e.markdown));
    },
    final(e) {
      const card = ideasCard(e.markdown);
      append(card);
      quote("santa", t("quote_ideas"));
      if (replayLeft > 0) return;
      window.setTimeout(() => card.focus({ preventScroll: true }), 50);
      card.scrollIntoView({
        block: "nearest",
        behavior: reduceMotion.matches ? "auto" : "smooth",
      });
    },
    stats(e) {
      if (!config) return;
      const l = config.limits;
      el.meters.hidden = false;
      setMeter("turns", e.turns, l.max_total_turns);
      setMeter("questions", e.questions, l.max_profiler_questions);
      setMeter("searches", e.searches, l.max_trend_searches);
      setMeter("rounds", e.rounds, l.max_grinch_rounds);
    },
    clock(e) {
      el.meters.hidden = false;
      $("m-time").max = e.limit;
      $("m-time").value = Math.min(e.elapsed, e.limit);
      $("m-time-txt").textContent = `${e.elapsed} s / ${e.limit} s`;
    },
    waiting() {
      el.typing.hidden = true;
      setElf("santa", "waiting");
      el.answer.disabled = false;
      el.send.disabled = false;
      setStatus(t("your_turn"));
      if (!replayLeft && document.activeElement !== el.answer)
        el.answer.focus({ preventScroll: false });
    },
    end(e) {
      el.typing.hidden = true;
      setElf(null, "idle");
      el.composer.hidden = true;
      el.restart.hidden = false;
      setStatus("");
      if (e.finished) setStep(6);
      else append(chip("🛑", endText(e.reason)));
      if (source) {
        source.close();
        source = null;
      }
      if (!replayLeft)
        window.setTimeout(() => {
          if (!document.getElementById("ideas-card")) el.again.focus();
        }, 80);
    },
    error(e) {
      showAlert(e.message, true);
    },
  };

  function endText(reason) {
    const known = [
      "completed",
      "user_quit",
      "stopped_by_user",
      "stream_ended",
      "session_terminated",
      "error",
    ];
    if (known.includes(reason)) return t(`end.${reason}`);
    if (/^session_timeout_s/.test(reason || ""))
      return t("end.timeout", {
        n: config ? config.limits.session_timeout_s : "?",
      });
    if (/^max_/.test(reason || ""))
      return t("end.limit", { x: reason.replace(/ exceeded$/, "") });
    return t("end.other", { x: reason });
  }

  /* Un message d'alerte vient soit du serveur (texte brut), soit de l'interface (clé traduisible). */
  function showAlert(message, raw = false) {
    alertKey = raw ? null : message;
    el.alert.hidden = false;
    el.alert.textContent = `⚠️ ${raw ? message : t(message)}`;
  }

  function onEvent(message) {
    const e = JSON.parse(message.data);
    received.push(e);
    if (replayLeft > 0 && --replayLeft === 0)
      el.log.setAttribute("aria-live", "polite");
    const fn = handlers[e.type];
    if (fn) fn(e);
  }

  /* ---------- Cycle de vie ---------- */
  function resetView() {
    el.log.replaceChildren();
    el.alert.hidden = true;
    el.restart.hidden = true;
    el.meters.hidden = true;
    el.typing.hidden = true;
    seenThreads = new Set();
    for (const key of ["santa", "profiler", "trend", "grinch"]) quote(key, "");
    setElf(null, "idle");
    setStep(0);
    el.answer.value = "";
    el.answer.disabled = true;
    el.send.disabled = true;
    el.stop.disabled = false;
  }

  function showConversation() {
    el.welcome.hidden = true;
    el.conversation.hidden = false;
    el.composer.hidden = false;
  }

  function openStream(replayCount = 0) {
    if (source) source.close();
    replayLeft = replayCount;
    if (replayCount) el.log.setAttribute("aria-live", "off"); // pas de rafale d'annonces au rechargement
    source = new EventSource(`/api/events?sid=${sid}`);
    source.onmessage = onEvent;
    source.onerror = () => {
      if (source && source.readyState === EventSource.CLOSED) showAlert("lost");
    };
  }

  async function post(path, body) {
    const r = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Session-Id": sid },
      body: JSON.stringify(body || {}),
    });
    if (!r.ok) {
      let detail = t("http_error", { n: r.status });
      try {
        detail = (await r.json()).detail || detail;
      } catch (_) {
        /* corps non JSON */
      }
      throw new Error(typeof detail === "string" ? detail : t("invalid"));
    }
    return r.json();
  }

  async function startRun() {
    resetView();
    received = [];
    showConversation();
    el.start.disabled = true;
    setStatus(t("opening"));
    try {
      await post("/api/start", { lang });
      openStream();
    } catch (err) {
      showAlert(err.message, true);
      el.welcome.hidden = false;
      el.conversation.hidden = true;
      el.composer.hidden = true;
    } finally {
      el.start.disabled = false;
    }
  }

  async function sendAnswer() {
    const text = el.answer.value.trim();
    if (!text || el.send.disabled) return;
    el.answer.disabled = true;
    el.send.disabled = true;
    try {
      await post("/api/answer", { text });
      el.answer.value = "";
      setStatus(t("sent"));
    } catch (err) {
      showAlert(err.message, true);
      el.answer.disabled = false;
      el.send.disabled = false;
    }
  }

  async function stopRun() {
    el.stop.disabled = true;
    setStatus(t("stopping"));
    try {
      await post("/api/stop");
    } catch (err) {
      showAlert(err.message, true);
    }
  }

  /* ---------- Neige (désactivable, coupée si mouvement réduit) ---------- */
  const snow = (() => {
    const canvas = $("snow");
    const ctx = canvas.getContext("2d");
    let flakes = [];
    let raf = 0;
    let on = false;
    const resize = () => {
      const r = canvas.parentElement.getBoundingClientRect();
      const d = window.devicePixelRatio || 1;
      canvas.width = r.width * d;
      canvas.height = r.height * d;
      ctx.setTransform(d, 0, 0, d, 0, 0);
      const n = Math.round(Math.min(90, r.width / 14));
      flakes = Array.from({ length: n }, () => ({
        x: Math.random() * r.width,
        y: Math.random() * r.height,
        r: 1 + Math.random() * 2.4,
        v: 0.3 + Math.random() * 0.8,
        s: Math.random() * Math.PI * 2,
      }));
    };
    const frame = () => {
      const w = canvas.width / (window.devicePixelRatio || 1);
      const h = canvas.height / (window.devicePixelRatio || 1);
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = "rgba(255,255,255,.85)";
      for (const f of flakes) {
        f.y += f.v;
        f.s += 0.01;
        f.x += Math.sin(f.s) * 0.35;
        if (f.y > h + 4) {
          f.y = -4;
          f.x = Math.random() * w;
        }
        ctx.beginPath();
        ctx.arc(f.x, f.y, f.r, 0, 6.283);
        ctx.fill();
      }
      raf = requestAnimationFrame(frame);
    };
    const label = () => {
      $("snow-state").textContent = t(on ? "on" : "off");
    };
    const set = (value) => {
      on = value;
      cancelAnimationFrame(raf);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      if (on && !document.hidden) {
        resize();
        frame();
      }
      $("snow-toggle").setAttribute("aria-pressed", String(on));
      label();
      store("santa-snow", on ? "1" : "0");
    };
    document.addEventListener("visibilitychange", () => set(on));
    window.addEventListener("resize", () => {
      if (on) resize();
    });
    const saved = store("santa-snow");
    set(saved === null ? !reduceMotion.matches : saved === "1");
    $("snow-toggle").addEventListener("click", () => set(!on));
    return { label };
  })();

  /* ---------- Textes statiques, réglages et changement de langue ---------- */
  function renderSettings() {
    const dl = $("settings-list");
    dl.replaceChildren();
    if (!config) return;
    const add = (k, v) => {
      dl.appendChild(make("dt", "", esc(k)));
      dl.appendChild(make("dd", "", esc(String(v))));
    };
    for (const [key, a] of Object.entries(config.agents))
      add(t("set.model", { agent: name(key) }), a.model);
    add(t("set.questions"), config.limits.max_profiler_questions);
    add(t("set.searches"), config.limits.max_trend_searches);
    add(t("set.rounds"), config.limits.max_grinch_rounds);
    add(t("set.ideas"), config.output.num_ideas);
    add(t("set.time"), `${config.limits.session_timeout_s} s`);
    $("fact-questions").textContent = t("w.questions", {
      n: config.limits.max_profiler_questions,
    });
    $("fact-time").textContent = t("w.time", {
      n: config.limits.session_timeout_s,
    });
  }

  function applyLang() {
    document.documentElement.lang = lang;
    for (const node of document.querySelectorAll("[data-i18n]"))
      node.textContent = t(node.dataset.i18n);
    for (const node of document.querySelectorAll("[data-i18n-aria]"))
      node.setAttribute("aria-label", t(node.dataset.i18nAria));
    document.title = t(config && config.demo ? "doc_title_demo" : "doc_title");
    document
      .querySelector('meta[name="description"]')
      .setAttribute("content", t("description"));
    for (const b of document.querySelectorAll(".lang__btn"))
      b.setAttribute("aria-pressed", String(b.dataset.lang === lang));
    snow.label();
    renderSettings();
    if (alertKey) showAlert(alertKey);
  }

  /* Re-rend le journal dans la nouvelle langue : on rejoue les événements déjà reçus. */
  function setLang(next) {
    if (next === lang || !LANGS.includes(next)) return;
    lang = next;
    store("santa-lang", lang);
    applyLang();
    const events = received;
    resetView();
    received = [];
    if (!events.length) return;
    showConversation();
    replayLeft = events.length;
    el.log.setAttribute("aria-live", "off");
    for (const e of events) onEvent({ data: JSON.stringify(e) });
  }

  /* ---------- Démarrage ---------- */
  for (const b of document.querySelectorAll(".lang__btn"))
    b.addEventListener("click", () => setLang(b.dataset.lang));
  el.start.addEventListener("click", startRun);
  el.again.addEventListener("click", startRun);
  el.stop.addEventListener("click", stopRun);
  el.composer.addEventListener("submit", (ev) => {
    ev.preventDefault();
    sendAnswer();
  });
  el.answer.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
      ev.preventDefault();
      sendAnswer();
    }
  });

  (async function init() {
    applyLang();
    try {
      config = await (await fetch("/api/config")).json();
      $("demo-hint").hidden = !config.demo;
      applyLang();

      const state = await (
        await fetch("/api/state", { headers: { "X-Session-Id": sid } })
      ).json();
      if (state.events > 0) {
        // rechargement de page : on rejoue la conversation de CET onglet, en cours ou terminée
        resetView();
        showConversation();
        openStream(state.events);
      }
    } catch (err) {
      showAlert("unreachable");
    }
  })();
})();
