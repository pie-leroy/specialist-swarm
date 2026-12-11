/* L'atelier du Père Noël : interface (sans dépendance). Tout le texte inséré passe par textContent ou esc(). */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const AGENTS = {
    santa: {
      name: "Père Noël",
      short: "Le Père Noël",
      emoji: "🎅",
      img: "/static/img/santa.png",
    },
    profiler: {
      name: "Profiler",
      short: "Le Profiler",
      emoji: "🧝",
      img: "/static/img/profiler.png",
    },
    trend: {
      name: "Trend Hunter",
      short: "Trend Hunter",
      emoji: "🦌",
      img: "/static/img/trend.png",
    },
    grinch: {
      name: "Grinch",
      short: "Le Grinch",
      emoji: "😠",
      img: "/static/img/grinch.png",
    },
    user: { name: "Vous", short: "Vous", emoji: "🙂" },
  };
  const ACTIVITY = {
    santa: {
      thinking: "Réfléchit",
      speaking: "Vous parle",
      waiting: "Vous attend",
      idle: "Au repos",
    },
    profiler: { working: "Prépare sa question", idle: "Au repos" },
    trend: {
      working: "Prépare sa recherche",
      searching: "Cherche sur le web",
      tool: "Consulte une page",
      idle: "Au repos",
    },
    grinch: { working: "Ronchonne", idle: "Au repos" },
  };
  const STATUS_TEXT = {
    santa: {
      thinking: "🎅 Le Père Noël réfléchit…",
      speaking: "🎅 Le Père Noël vous répond…",
    },
    profiler: { working: "🧝 Le Profiler prépare sa question…" },
    trend: {
      working: "🦌 Trend Hunter prépare sa recherche…",
      searching: "🦌 Trend Hunter cherche sur le web…",
      tool: "🦌 Trend Hunter consulte une page…",
    },
    grinch: { working: "😠 Le Grinch ronchonne sur vos idées…" },
  };
  const END_TEXT = {
    completed: "Les trois idées sont prêtes. Joyeux Noël !",
    user_quit:
      "Conversation terminée. Vous pouvez recommencer quand vous voulez.",
    stopped_by_user: "Conversation arrêtée.",
    stream_ended: "La conversation s'est interrompue de façon inattendue.",
    session_terminated: "La session a été fermée côté serveur.",
    error: "Une erreur est survenue (détails ci-dessus).",
  };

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
      const t = line.trim();
      let m;
      if (!t) {
        flushPara();
        flushList();
        continue;
      }
      if ((m = t.match(/^(#{1,4})\s+(.*)$/))) {
        flushPara();
        flushList();
        out.push(`<p><strong>${inline(m[2])}</strong></p>`);
        continue;
      }
      if ((m = t.match(/^(\d+)[.)]\s+(.*)$/))) {
        flushPara();
        if (list !== "ol") {
          flushList();
          out.push("<ol>");
          list = "ol";
        }
        out.push(`<li>${inline(m[2])}</li>`);
        continue;
      }
      if ((m = t.match(/^[-*•]\s+(.*)$/))) {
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
        out.push(`<li>${inline(t)}</li>`);
        continue;
      } // continuation: nouvel item simple
      flushList();
      para.push(t);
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
    const a = AGENTS[agent];
    return a.img
      ? `<img class="${cls}" src="${a.img}" alt="" width="24" height="24" decoding="async">`
      : `<span aria-hidden="true">${a.emoji}</span>`;
  }

  function bubble(agent, htmlText, { report = false } = {}) {
    const a = AGENTS[agent];
    const root = make(
      report ? "article" : "article",
      `msg msg--${agent}${report ? " msg--report" : ""}`,
    );
    root
      .appendChild(make("div", "msg__avatar", icon(agent, "pixel")))
      .setAttribute("aria-hidden", "true");
    const body = make("div", "msg__bubble");
    const who = report ? `${a.short} répond à Santa` : a.name;
    body.appendChild(
      make("h3", "msg__who", esc(who) + '<span class="sr-only"> dit :</span>'),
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
    const summary = make(
      "summary",
      "",
      agent === "trend"
        ? "Voir les pistes trouvées par Trend Hunter"
        : "Voir la réponse du Profiler",
    );
    details.appendChild(summary);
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
    const title = make("h3", "", `Verdicts du Grinch, passage n°${v.round}`);
    card.appendChild(title);
    const list = make("ul", "verdicts");
    for (const it of v.items) {
      const li = make("li", it.accepted ? "verdict verdict--ok" : "verdict verdict--ko");
      const badge = make("span", "verdict__badge", it.accepted ? "✓ Accepté" : "✗ Rejeté");
      const body = make("div", "verdict__body");
      body.appendChild(make("strong", "", esc(it.name)));
      const bits = [];
      if (it.defects) bits.push(`Défauts : ${it.defects}`);
      if (it.reason) bits.push(it.reason);
      if (it.save) bits.push(`Pour le sauver : ${it.save}`);
      if (bits.length) body.appendChild(make("p", "", bits.map(esc).join(" · ")));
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
    card.appendChild(
      make(
        "h3",
        "",
        '<span aria-hidden="true">📝</span> Le profil du destinataire',
      ),
    ).id = "profile-title";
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
      '<span aria-hidden="true">🎁</span> Les idées du Père Noël',
    );
    h.id = "ideas-title";
    card.appendChild(h);
    card.appendChild(make("div", "", markdown(md)));
    return card;
  }

  /* ---------- Lutins, statut, étapes, jauges ---------- */
  function setElf(agent, activity) {
    for (const key of ["santa", "profiler", "trend"]) {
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
      node.querySelector(".elf__state-text").textContent = helperBusy
        ? "Attend ses lutins"
        : (ACTIVITY[key] || {})[act] || "Au repos";
    }
  }
  function quote(agent, text) {
    if (/<profile>/.test(text || ""))
      text = "J'ai tout ce qu'il me faut pour le profil !";
    const q = $(`elf-${agent}`).querySelector(".elf__quote");
    q.textContent = text
      ? `« ${text.replace(/\s+/g, " ").slice(0, 110)} »`
      : "";
  }
  function setStatus(text) {
    if (el.status.textContent !== text) el.status.textContent = text;
  }

  function showTyping(agent, activity) {
    const text = (STATUS_TEXT[agent] || {})[activity];
    if (!text) {
      el.typing.hidden = true;
      return;
    }
    el.typing.hidden = false;
    el.typing.querySelector(".typing__avatar").innerHTML = icon(agent, "pixel");
    el.typing.querySelector(".typing__text").textContent = text.replace(
      /^\S+\s/,
      "",
    );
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
      setStatus("Préparation de l'atelier, un instant…");
    },
    active(e) {
      const agent = e.agent;
      setElf(agent, e.activity);
      if (!agent) {
        el.typing.hidden = true;
        return;
      }
      showTyping(agent, e.activity);
      const t = (STATUS_TEXT[agent] || {})[e.activity];
      if (t) setStatus(t);
    },
    user_message(e) {
      append(bubble("user", `<p>${esc(e.text).replace(/\n/g, "<br>")}</p>`));
    },
    speak(e) {
      append(bubble(e.agent, markdown(e.text)));
      quote(e.agent, e.text);
    },
    thread(e) {
      if (seenThreads.has(e.agent)) return;
      seenThreads.add(e.agent);
      append(
        chip(
          icon(e.agent),
          `${AGENTS[e.agent].short} rejoint la conversation`,
          true,
        ),
      );
    },
    delegate(e) {
      const texts = {
        profiler: "Le Père Noël passe la parole au Profiler",
        trend: e.again
          ? "Le Père Noël renvoie les idées rejetées à Trend Hunter"
          : "Le Père Noël passe la parole à Trend Hunter",
        grinch: `Le Père Noël soumet les idées au Grinch (passage n°${e.round || 1})`,
      };
      append(chip(`${icon("santa")} ➜ ${icon(e.to)}`, texts[e.to], true));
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
      const label = /search/i.test(e.name)
        ? "lance une recherche web"
        : "consulte une page web";
      append(
        chip(
          /search/i.test(e.name) ? "🔍" : "📄",
          `${AGENTS[e.agent].short} ${label}${e.count > 1 ? ` (n°${e.count})` : ""}`,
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
      quote("santa", "Voici mes idées !");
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
      setStatus("À vous : répondez au Père Noël.");
      if (!replayLeft && document.activeElement !== el.answer)
        el.answer.focus({ preventScroll: false });
    },
    end(e) {
      el.typing.hidden = true;
      setElf(null, "idle");
      el.composer.hidden = true;
      el.restart.hidden = false;
      setStatus("");
      if (e.finished) {
        setStep(6);
      } else {
        append(
          chip("🛑", endText(e.reason)),
        );
      }
      if (source) {
        source.close();
        source = null;
      }
      window.setTimeout(() => {
        if (!document.getElementById("ideas-card")) el.again.focus();
      }, 80);
    },
    error(e) {
      showAlert(e.message);
    },
  };

  function endText(reason) {
    if (END_TEXT[reason]) return END_TEXT[reason];
    if (/^session_timeout_s/.test(reason || "")) {
      const limit = config ? config.limits.session_timeout_s : "?";
      return `Temps imparti écoulé : les lutins ont travaillé ${limit} s, la conversation est interrompue.`;
    }
    if (/^max_/.test(reason || "")) return `Limite atteinte (${reason.replace(/ exceeded$/, "")}) : la conversation est interrompue.`;
    return `Conversation terminée (${reason}).`;
  }

  function showAlert(message) {
    el.alert.hidden = false;
    el.alert.textContent = `⚠️ ${message}`;
  }

  function onEvent(message) {
    const e = JSON.parse(message.data);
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
    for (const key of ["santa", "profiler", "trend"]) quote(key, "");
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
    if (replayCount) el.log.setAttribute("aria-live", "off"); // pas d'annonce en rafale au rechargement
    source = new EventSource("/api/events");
    source.onmessage = onEvent;
    source.onerror = () => {
      if (source && source.readyState === EventSource.CLOSED)
        showAlert("Connexion perdue avec l'atelier.");
    };
  }

  async function post(path, body) {
    const r = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body || {}),
    });
    if (!r.ok) {
      let detail = `Erreur ${r.status}`;
      try {
        detail = (await r.json()).detail || detail;
      } catch (_) {
        /* corps non JSON */
      }
      throw new Error(typeof detail === "string" ? detail : "Requête invalide");
    }
    return r.json();
  }

  async function startRun() {
    resetView();
    showConversation();
    el.start.disabled = true;
    setStatus("Ouverture de l'atelier…");
    try {
      await post("/api/start");
      openStream();
    } catch (err) {
      showAlert(err.message);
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
      setStatus("Message envoyé, les lutins réfléchissent…");
    } catch (err) {
      showAlert(err.message);
      el.answer.disabled = false;
      el.send.disabled = false;
    }
  }

  async function stopRun() {
    el.stop.disabled = true;
    setStatus("Arrêt en cours…");
    try {
      await post("/api/stop");
    } catch (err) {
      showAlert(err.message);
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
    const set = (value) => {
      on = value;
      cancelAnimationFrame(raf);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      if (on && !document.hidden) {
        resize();
        frame();
      }
      const btn = $("snow-toggle");
      btn.setAttribute("aria-pressed", String(on));
      $("snow-state").textContent = on ? "activée" : "désactivée";
      try {
        localStorage.setItem("santa-snow", on ? "1" : "0");
      } catch (_) {
        /* stockage indisponible */
      }
    };
    document.addEventListener("visibilitychange", () => set(on));
    window.addEventListener("resize", () => {
      if (on) resize();
    });
    let saved = null;
    try {
      saved = localStorage.getItem("santa-snow");
    } catch (_) {
      /* ignoré */
    }
    set(saved === null ? !reduceMotion.matches : saved === "1");
    $("snow-toggle").addEventListener("click", () => set(!on));
  })();

  /* ---------- Démarrage ---------- */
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
    try {
      config = await (await fetch("/api/config")).json();
      const dl = $("settings-list");
      const add = (k, v) => {
        dl.appendChild(make("dt", "", esc(k)));
        dl.appendChild(make("dd", "", esc(String(v))));
      };
      for (const [key, a] of Object.entries(config.agents))
        add(`Modèle ${AGENTS[key].name}`, a.model);
      add("Questions max", config.limits.max_profiler_questions);
      add("Recherches max", config.limits.max_trend_searches);
      add("Passages devant le Grinch", config.limits.max_grinch_rounds);
      add("Idées proposées", config.output.num_ideas);
      add("Temps de travail max", `${config.limits.session_timeout_s} s`);
      $("demo-hint").hidden = !config.demo;
      if (config.demo) document.title = "L'atelier du Père Noël (démo)";

      const state = await (await fetch("/api/state")).json();
      if (state.events > 0) {
        // rechargement de page : on rejoue la conversation en cours ou terminée
        resetView();
        showConversation();
        openStream(state.events);
      }
    } catch (err) {
      showAlert("Impossible de joindre l'atelier. Le serveur est-il lancé ?");
    }
  })();
})();
