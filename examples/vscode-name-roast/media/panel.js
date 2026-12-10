// 面板的畫面：只負責顯示與動畫，所有動作都用 postMessage 交給 extension.js（面板不直接連後端）。
// LLM 的輸出一律用 textContent 放進畫面（不用 innerHTML），模型回了 HTML 也只會被當成文字。
//
// 流程：等待中 → 分數揭曉（拉霸 → 落地 → 銳評打字 → 其他區塊滑進來）
//       → 換你取名（程式邊打字邊檢查 → 送出後 AI 用同一把尺評分 → 你的 vs 原本，再對照 AI 的建議）
// 右上角「動畫」可以關掉所有動畫（存在設定 nameRoast.animations）；點一下畫面或按任一鍵可以跳過開場動畫。
(function () {
  "use strict";
  const vscode = acquireVsCodeApi();
  const app = document.getElementById("app");
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  const SKIP = Symbol("skip");

  let settings = { animations: true, explicit: false, speed: "normal" };
  const SPEED = { fast: 0.5, normal: 1, slow: 1.6 }; // 開場動畫的時間乘上這個數字
  const pace = () => SPEED[settings.speed] || 1;
  let view = null; // 目前的結果畫面：{ msg, els, mine, applied }
  let intro = null; // 正在播的開場動畫
  const timers = new Set();

  // 沒有特別設定過時，系統開了「減少動態效果」就不播動畫
  const animOn = () => (settings.explicit ? settings.animations : settings.animations && !reduceMotion.matches);
  const send = (type, extra) => vscode.postMessage({ type, ...extra });

  // 下一次更新畫面的時機：requestAnimationFrame 和 setTimeout 誰先到用誰。
  // VS Code 的面板有時會被瀏覽器當成「背景」，setTimeout 被放慢到一秒才跑一次；
  // 所以動畫一律照「經過了多少時間」決定畫面，而不是「每一步等多久」，被放慢時也不會越拖越久。
  function nextFrame() {
    return new Promise((ok) => {
      let done = false;
      const go = () => {
        if (done) return;
        done = true;
        cancelAnimationFrame(raf);
        clearTimeout(timer);
        ok();
      };
      const raf = requestAnimationFrame(go);
      const timer = setTimeout(go, 16);
    });
  }

  // 在 ms 毫秒內，把進度 p（0→1）交給 step；still() 回傳 false 就停下來
  async function tween(ms, step, still = () => true) {
    const t0 = performance.now();
    for (;;) {
      if (!still()) throw SKIP;
      const p = ms <= 0 ? 1 : Math.min(1, (performance.now() - t0) / ms);
      step(p);
      if (p >= 1) return;
      await nextFrame();
    }
  }
  const rnd = (a, b) => a + Math.random() * (b - a);

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "class") el.className = v;
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) {
      if (kid !== undefined && kid !== null && kid !== false && kid !== "") el.append(kid instanceof Node ? kid : String(kid));
    }
    return el;
  }

  function every(ms, fn) {
    const id = setInterval(fn, ms);
    timers.add(id);
    return id;
  }

  function stop(id) {
    clearInterval(id);
    timers.delete(id);
  }

  function render(...nodes) {
    timers.forEach(clearInterval);
    timers.clear();
    if (intro) intro.hint.remove();
    intro = null; // 正在播的開場動畫會在下一步自己停下來
    fx.clear();
    syncMotion();
    app.replaceChildren(...nodes);
  }

  const motionValue = () => (animOn() ? settings.speed || "normal" : "off");

  function syncMotion() {
    document.body.classList.toggle("no-anim", !animOn());
    document.querySelectorAll(".toggle select").forEach((s) => (s.value = motionValue()));
  }

  // 右上角的「動畫」：關、快、一般、慢（存在設定 nameRoast.animations 和 nameRoast.animationSpeed）
  function header(right) {
    const sel = h("select", { "aria-label": "動畫" },
      [["off", "關"], ["fast", "快"], ["normal", "一般"], ["slow", "慢"]].map(([v, label]) => h("option", { value: v }, label)));
    sel.value = motionValue();
    sel.addEventListener("change", () => {
      const on = sel.value !== "off";
      settings = { animations: on, explicit: true, speed: on ? sel.value : settings.speed };
      syncMotion();
      if (!on) {
        skipIntro();
        fx.clear();
      }
      send("setAnimations", { on, speed: settings.speed });
    });
    return h("header", { class: "top" },
      h("h1", {}, "函式命名銳評"),
      h("div", { class: "top-right" }, right,
        h("label", { class: "toggle", title: "分數揭曉的拉霸、彩帶、火焰、震動等動畫" }, "動畫", sel)));
  }

  function checkLog(log, attempts, seconds) {
    if (!log || !log.length) return "";
    return h("details", { class: "log" },
      h("summary", {}, `程式檢查紀錄${attempts ? `（${attempts} 次、${seconds} 秒）` : ""}`),
      h("ol", {}, log.map((x) => h("li", {}, x))));
  }

  function tier(score) {
    if (score <= 3) return { key: "bad", label: "💀 慘烈" };
    if (score <= 5) return { key: "meh", label: "😬 堪用" };
    if (score <= 7) return { key: "meh", label: "🙂 還不錯" };
    if (score <= 9) return { key: "good", label: "✨ 漂亮" };
    return { key: "good", label: "🏆 完美" };
  }

  // ---------------------------------------------------------------------------
  // 等待中、錯誤
  // ---------------------------------------------------------------------------
  const QUIPS = ["正在讀你選的函式…", "正在猜這個名字想表達什麼…", "正在醞釀一句毒舌…", "正在磨刀…", "正在幫你想更好的名字…", "快好了，再等一下…"];

  function idle() {
    render(header(), h("p", { class: "muted" }, "在 C++ 檔案裡選一個函式，按右鍵 →「銳評這個函式名稱」。"));
  }

  function loading(msg) {
    view = null;
    const secs = h("span", {}, "0");
    const quip = h("span", {}, QUIPS[0]);
    render(header(),
      h("div", { class: "loading" },
        h("div", { class: "flame", "aria-hidden": "true" }, "🔥"),
        h("p", { class: "quip" }, quip),
        h("p", { class: "muted" }, "已等 ", secs, " 秒　·　dry-run 幾乎馬上回來；接上模型通常要 5～30 秒")));
    every(500, () => {
      const s = Math.round((Date.now() - msg.startedAt) / 1000);
      secs.textContent = String(s);
      quip.textContent = QUIPS[Math.min(QUIPS.length - 1, Math.floor(s / 3))];
    });
  }

  function error(message, log, extra = {}) {
    view = null;
    const noServer = /連不到後端|後端沒有啟動/.test(message);
    const setup = extra.setup && (extra.callFailed || !extra.setup.ready) ? setupCard(extra.setup) : "";
    render(header(), setup,
      h("section", { class: "card error" },
        h("h2", {}, extra.title || "沒拿到銳評"),
        h("p", {}, message),
        extra.hint && h("p", { class: "hint" }, `👉 ${extra.hint}`),
        noServer && h("p", { class: "muted" }, "後端由擴充套件自動啟動；失敗的原因會印在「輸出」面板的「函式命名銳評」頻道。"),
        checkLog(log),
        h("div", { class: "actions" }, h("button", { onclick: () => send("retry") }, "再試一次"))));
  }

  // ---------------------------------------------------------------------------
  // 接上 LLM：告訴使用者用的是哪一份 .env、還缺哪些欄位，按鈕直接帶去設定
  // ---------------------------------------------------------------------------
  let setupEl = null;
  const FIELDS = [
    ["LLM_PROVIDER", "一定要填：anthropic 或 openai（OpenAI 相容服務也填 openai）"],
    ["ANTHROPIC_API_KEY", "用 anthropic 時必填"],
    ["OPENAI_API_KEY", "用 openai 時必填；本機的 Ollama 不用"],
    ["LLM_MODEL", "用 openai 時必填；anthropic 可以留空，用預設的模型"],
    ["OPENAI_BASE_URL", "不是 OpenAI 官方服務才填，例如 http://localhost:11434/v1"],
  ];

  function setupCard(s, test) {
    const connected = Boolean(test && test.ok);
    const title = connected ? "✓ 已經接上 LLM" : s.ready ? "LLM 設定看起來齊了" : "還沒接上 LLM：現在顯示的是範例（dry-run）";
    setupEl = h("section", { class: `setup${connected ? " done" : ""}` },
      h("h2", {}, title),
      h("p", { class: "muted" }, "設定檔：", s.env_exists ? h("code", {}, s.env_file) : "還沒有 .env"),
      s.problems.length > 0 && h("ul", { class: "problems" }, s.problems.map((x) => h("li", {}, x))),
      test && (connected
        ? h("p", { class: "ok" }, `連線成功：${test.provider} · ${test.model}（${test.seconds} 秒）。按「再銳評一次」就是真的銳評。`)
        : h("p", { class: "bad" }, `連線失敗：${test.error}`, test.hint && h("br"), test.hint && `👉 ${test.hint}`)),
      h("div", { class: "actions" },
        h("button", { onclick: () => send("setupLlm") }, s.env_exists ? "打開 .env" : "設定 LLM…"),
        s.ready && h("button", { class: "secondary", onclick: () => send("testLlm") }, "測試連線"),
        connected && h("button", { class: "secondary", onclick: () => send("retry") }, "再銳評一次"),
        h("button", { class: "link", onclick: () => send("walkthrough") }, "使用引導")),
      h("details", { class: "fields", open: !s.env_exists },
        h("summary", {}, ".env 要填哪些欄位？"),
        h("table", {}, h("tbody", {}, FIELDS.map(([k, v]) => h("tr", {},
          h("td", {}, h("code", {}, k), s.filled && s.filled[k] && h("span", { class: "ok", title: "已經填了" }, " ✓")),
          h("td", {}, v))))),
        h("p", { class: "muted" }, "一行一個「欄位=值」，# 開頭是註解。存檔後會自動重新啟動後端並測試連線。")));
    return setupEl;
  }

  function onSetup(msg) {
    if (!setupEl || !setupEl.isConnected) return;
    setupEl.replaceWith(setupCard(msg.setup, msg.test));
  }

  // ---------------------------------------------------------------------------
  // 結果
  // ---------------------------------------------------------------------------
  function result(msg) {
    const r = msg.result;
    if (!r.ok) {
      const callFailed = /LLM API 錯誤|連不到 LLM|沒有設定|請設定|逾時/.test(r.error);
      return error(callFailed ? r.error : `AI 的回答沒有通過程式檢查：${r.error}`, r.log,
        { setup: r.setup, hint: r.hint, callFailed, title: callFailed ? "呼叫 LLM 失敗" : "沒拿到銳評" });
    }
    const d = r.data;
    const t = r.target;
    const tr = tier(d.score);
    const badge = r.dry_run
      ? h("span", { class: "badge warn", title: "還沒接上 LLM，顯示的是範例資料；設定方法在下方" }, "dry-run 範例")
      : h("span", { class: "badge" }, r.model || "LLM");
    const els = {};
    els.target = h("section", { class: "target" },
      h("code", { class: "fn" }, t.kind === "lambda" ? `${t.name}（lambda）` : `${t.name}()`),
      h("button", { class: "link", title: "跳到這個函式", onclick: () => send("reveal") }, `${msg.fileName} 第 ${t.line} 行`),
      r.problem && h("span", { class: "muted" }, `題目 ${r.problem.id} ${r.problem.title}`));
    els.num = h("strong", {}, String(d.score));
    els.segs = Array.from({ length: 10 }, (_, i) => h("i", { class: i < d.score ? "on" : "" }));
    els.tier = h("span", { class: "tier" }, tr.label);
    els.score = h("section", { class: `score ${tr.key}`, role: "img", "aria-label": `${d.score} 分（滿分 10 分）` },
      h("div", { class: "num", "aria-hidden": "true" }, els.num, h("span", {}, "/ 10")),
      h("div", { class: "bar", "aria-hidden": "true" }, els.segs),
      els.tier);
    els.roast = h("blockquote", { class: "roast" }, d.roast);
    els.mine = h("div", { class: "mine-box" });
    els.rest = [
      h("section", { class: "compare" },
        h("div", {}, h("h3", {}, "光看名字，會以為…"), h("p", {}, d.guess)),
        h("div", {}, h("h3", {}, "讀完本體，它其實…"), h("p", {}, d.actual))),
      h("section", {}, h("h2", {}, "為什麼"), h("ul", {}, d.reasons.map((x) => h("li", {}, x)))),
      els.mine,
      h("div", { class: "actions" }, h("button", { class: "secondary", onclick: () => send("retry") }, "再銳評一次")),
      checkLog(r.log, r.attempts, r.seconds),
    ].filter(Boolean);
    setupEl = null;
    const setup = r.setup && (r.dry_run || !r.setup.ready) ? setupCard(r.setup) : "";
    render(header(badge), setup, els.target, els.score, els.roast, ...els.rest);
    view = { msg, els, applied: msg.applied || null, mine: { phase: "guess", draft: "", seq: 0, tries: [] } };
    renderMine();
    if (animOn()) playIntro(els, d, tr);
  }

  // 開場動畫：拉霸 → 落地（依分數放火焰、火花或彩帶）→ 分數條一格一格亮 → 銳評打字 → 其他區塊滑進來
  // 「一般」速度大約 3 秒；每一段都照經過的時間計算，計時器被放慢時也會在差不多的時間內播完
  async function playIntro(els, d, tr) {
    const me = { hint: h("div", { class: "skip-hint" }, "點一下或按任一鍵跳過") };
    intro = me;
    document.body.append(me.hint);
    const hidden = [els.tier, els.roast, ...els.rest];
    hidden.forEach((el) => el.classList.add("hidden"));
    const k = pace();
    const still = () => intro === me;
    const run = (ms, step) => tween(ms * k, step, still);
    me.finish = () => {
      if (intro !== me) return;
      intro = null;
      me.hint.remove();
      els.num.textContent = String(d.score);
      els.num.className = "";
      els.segs.forEach((s, i) => (s.className = i < d.score ? "on" : ""));
      els.roast.textContent = d.roast;
      els.roast.classList.remove("typing");
      hidden.forEach((el) => el.classList.remove("hidden"));
    };
    try {
      await run(100, () => {});
      // 1. 拉霸：數字亂跳、分數條像等化器一樣閃，越跳越慢
      els.num.classList.add("spinning");
      let last = -1e9;
      let prev = 0;
      await run(900, (p) => {
        const now = performance.now();
        if (now - last < (40 + p * 160) * k) return;
        last = now;
        let n;
        do n = 1 + Math.floor(Math.random() * 10); while (n === prev);
        prev = n;
        els.num.textContent = String(n);
        els.segs.forEach((s, i) => (s.className = i < n ? "flicker" : ""));
      });
      // 2. 落地：數字蓋章、衝擊波，分數條一格一格亮
      els.num.textContent = String(d.score);
      els.num.className = "stamp";
      els.segs.forEach((s) => (s.className = ""));
      impact(els.num, tr.key);
      await run(40 * d.score, (p) => {
        const n = Math.ceil(p * d.score);
        els.segs.forEach((s, i) => i < n && !s.classList.contains("on") && (s.className = "on pop"));
      });
      els.tier.classList.remove("hidden");
      els.tier.classList.add("pop-in");
      await run(250, () => {});
      // 3. 銳評一個字一個字打出來（標點後面停一下；整句最多 1 秒）
      const chars = Array.from(d.roast);
      const cost = chars.map((c) => (/[，。！？、；：,.!?]/.test(c) ? 90 : 18));
      const total = cost.reduce((a, b) => a + b, 0);
      els.roast.textContent = "";
      els.roast.classList.remove("hidden");
      els.roast.classList.add("typing");
      await run(Math.min(total, 1000), (p) => {
        let n = 0;
        for (let acc = 0; n < chars.length && acc + cost[n] <= p * total + 1e-6; n++) acc += cost[n];
        els.roast.textContent = chars.slice(0, p >= 1 ? chars.length : n).join("");
      });
      els.roast.classList.remove("typing");
      await run(150, () => {});
      // 4. 其他區塊依序滑進來
      await run(70 * els.rest.length, (p) => {
        els.rest.slice(0, Math.ceil(p * els.rest.length)).forEach((el) => {
          if (!el.classList.contains("hidden")) return;
          el.classList.remove("hidden");
          el.classList.add("slide-in");
        });
      });
      me.finish();
    } catch (e) {
      if (e !== SKIP) throw e;
    }
  }

  function skipIntro() {
    if (intro) intro.finish();
  }

  // 分數落地的衝擊：衝擊波＋依分數不同的特效
  function impact(el, key) {
    const r = el.getBoundingClientRect();
    const x = r.left + r.width / 2;
    const y = r.top + r.height / 2;
    const ring = h("span", { class: `shock ${key}`, "aria-hidden": "true" });
    ring.style.left = `${x}px`;
    ring.style.top = `${y}px`;
    document.body.append(ring);
    setTimeout(() => ring.remove(), 900);
    if (key === "bad") {
      shake(app);
      flash("bad");
      fx.flames(x, y);
    } else if (key === "meh") {
      fx.sparks(x, y, 44);
    } else {
      flash("good");
      fx.confetti();
      fx.sparks(x, y, 30);
    }
  }

  function shake(el) {
    el.classList.remove("shake");
    void el.offsetWidth; // 重新觸發動畫
    el.classList.add("shake");
    setTimeout(() => el.classList.remove("shake"), 600);
  }

  function flash(key) {
    const f = h("div", { class: `flash ${key}`, "aria-hidden": "true" });
    document.body.append(f);
    setTimeout(() => f.remove(), 800);
  }

  // ---------------------------------------------------------------------------
  // 換你取名
  // ---------------------------------------------------------------------------
  function renderMine() {
    if (!view) return;
    const m = view.mine;
    const d = view.msg.result.data;
    const t = view.msg.result.target;
    stop(m.timer);
    let body;
    if (m.phase === "guess") body = guessView(m, t);
    else if (m.phase === "rating") body = ratingView(m);
    else if (m.phase === "compare") body = compareView(m, d, t);
    else if (m.phase === "error") body = mineErrorView(m);
    else body = revealedView(m, d);
    view.els.mine.replaceChildren(body, appliedNote(m));
  }

  function guessView(m, t) {
    const input = h("input", { class: "guess", type: "text", value: m.draft, placeholder: "例如 maxSubarraySum",
      spellcheck: "false", autocomplete: "off", "aria-label": "你想的新名字" });
    const hint = "邊打字，程式邊檢查這個名字能不能用（不呼叫 AI）。";
    const status = h("p", { class: "check muted", "aria-live": "polite" }, hint);
    const go = h("button", { disabled: true }, "送出，看 AI 怎麼評");
    const submit = () => {
      const name = input.value.trim();
      if (!name || go.disabled) return;
      Object.assign(m, { phase: "rating", pending: name, startedAt: Date.now() });
      renderMine();
      send("rateName", { name });
    };
    input.addEventListener("input", () => {
      m.draft = input.value;
      go.disabled = true;
      clearTimeout(m.debounce);
      const name = input.value.trim();
      m.seq++; // 之前送出的檢查結果都不算數了
      status.className = "check muted";
      status.textContent = name ? "檢查中…" : hint;
      if (name) m.debounce = setTimeout(() => send("checkName", { name, seq: m.seq }), 160);
    });
    input.addEventListener("keydown", (e) => e.key === "Enter" && submit());
    go.addEventListener("click", submit);
    m.ui = { input, status, go };
    if (m.draft.trim()) setTimeout(() => input.dispatchEvent(new Event("input")));
    return h("section", { class: "mine" },
      h("h2", {}, "換你取名"),
      h("p", { class: "muted" }, "看 AI 的建議之前，先想一個比 ", h("code", {}, t.name), " 更好的名字。"),
      h("div", { class: "guess-row" }, input, go),
      status,
      triesLine(m),
      h("button", { class: "link", onclick: () => { m.phase = "revealed"; renderMine(); } }, "想不到，直接看 AI 的建議 →"));
  }

  function onNameCheck(msg) {
    const m = view && view.mine;
    if (!m || m.phase !== "guess" || !m.ui || msg.seq !== m.seq) return;
    m.ui.status.className = `check ${msg.ok ? "ok" : "bad"}`;
    m.ui.status.textContent = msg.ok ? `✓ ${msg.name} 可以用：合法、不撞名、風格一致` : `✗ ${msg.problem}`;
    m.ui.go.disabled = !msg.ok;
  }

  function ratingView(m) {
    const secs = h("span", {}, "0");
    m.timer = every(500, () => (secs.textContent = String(Math.round((Date.now() - m.startedAt) / 1000))));
    return h("section", { class: "mine" },
      h("h2", {}, "換你取名"),
      h("div", { class: "rating" },
        h("span", { class: "flame small", "aria-hidden": "true" }, "🔥"),
        h("p", {}, "AI 正在用同一把尺評 ", h("code", {}, m.pending), "…　已等 ", secs, " 秒")));
  }

  function onRated(msg) {
    const m = view && view.mine;
    if (!m || m.phase !== "rating" || msg.name !== m.pending) return;
    const r = msg.result;
    if (!r.ok) {
      Object.assign(m, { phase: "error", error: `AI 的回答沒有通過程式檢查：${r.error}`, log: r.log });
    } else {
      m.tries.push({ name: r.mine, data: r.data, log: r.log, attempts: r.attempts, seconds: r.seconds });
      Object.assign(m, { phase: "compare", fresh: true });
    }
    renderMine();
  }

  function onRateError(msg) {
    const m = view && view.mine;
    if (!m || m.phase !== "rating" || msg.name !== m.pending) return;
    Object.assign(m, { phase: "error", error: msg.message, log: null });
    renderMine();
  }

  function compareView(m, d, t) {
    const cur = m.tries[m.tries.length - 1];
    const before = d.score;
    const after = cur.data.score;
    const delta = after - before;
    const num = h("strong", { class: `sc ${tier(after).key}` }, String(after));
    const badge = h("span", { class: `delta ${delta > 0 ? "up" : delta < 0 ? "down" : "same"}` },
      delta > 0 ? `+${delta}` : delta < 0 ? String(delta) : "±0");
    const col = h("div", { class: "col mine-col" },
      h("span", { class: "label" }, "你的"), h("code", {}, cur.name), h("div", { class: "sc-row" }, num, badge));
    const again = () => {
      Object.assign(m, { phase: "guess", draft: cur.name });
      renderMine();
      m.ui.input.focus();
      m.ui.input.select();
    };
    const section = h("section", { class: "mine" },
      h("h2", {}, "你的名字 vs 原本的"),
      h("div", { class: "vs" },
        h("div", { class: "col" }, h("span", { class: "label" }, "原本"), h("code", {}, t.name),
          h("div", { class: "sc-row" }, h("strong", { class: `sc ${tier(before).key}` }, String(before)))),
        h("div", { class: "vs-arrow", "aria-hidden": "true" }, "→"),
        col),
      h("blockquote", { class: "roast small" }, cur.data.comment),
      h("ul", { class: "pros" }, h("li", {}, "👍 ", cur.data.good), h("li", {}, "💡 ", cur.data.tip)),
      h("div", { class: "actions" }, applyButton(cur.name, "套用我的名字"),
        h("button", { class: "secondary", onclick: again }, "換一個再試")),
      triesLine(m),
      checkLog(cur.log, cur.attempts, cur.seconds),
      h("h2", {}, "對照 AI 的建議"),
      suggestionList(d.suggestions));
    if (m.fresh) {
      m.fresh = false;
      if (animOn()) requestAnimationFrame(() => celebrate(num, badge, col, before, after));
    }
    return section;
  }

  // 你的分數從原本的分數跳到新分數；進步很多就放彩帶，退步就晃一下
  async function celebrate(num, badge, col, before, after) {
    const delta = after - before;
    badge.classList.add("hidden");
    let shown = null;
    try {
      await tween(Math.min(700, Math.abs(delta) * 140) * pace(), (p) => {
        const v = before + Math.sign(delta) * Math.round(p * Math.abs(delta));
        if (v === shown) return;
        shown = v;
        num.textContent = String(v);
        num.classList.remove("tick");
        void num.offsetWidth;
        num.classList.add("tick");
      }, () => num.isConnected);
    } catch (e) {
      if (e !== SKIP) throw e;
      return;
    }
    if (!num.isConnected || !animOn()) return badge.classList.remove("hidden");
    badge.classList.remove("hidden");
    badge.classList.add("pop-in");
    const r = num.getBoundingClientRect();
    const x = r.left + r.width / 2;
    const y = r.top + r.height / 2;
    if (after >= 8 || delta >= 3) {
      flash("good");
      fx.confetti();
      fx.sparks(x, y, 30);
    } else if (delta > 0) {
      fx.sparks(x, y, 40);
    } else if (delta < 0) {
      shake(col);
      fx.drops(x, y);
    }
  }

  function revealedView(m, d) {
    return h("section", { class: "mine" },
      h("h2", {}, "AI 的建議"),
      suggestionList(d.suggestions),
      h("button", { class: "link", onclick: () => { m.phase = "guess"; renderMine(); } }, "← 其實我想到了，換我取名"));
  }

  function mineErrorView(m) {
    const retry = () => {
      Object.assign(m, { phase: "rating", startedAt: Date.now() });
      renderMine();
      send("rateName", { name: m.pending });
    };
    return h("section", { class: "mine card error" },
      h("h2", {}, "沒拿到 AI 對你的名字的評分"),
      h("p", {}, m.error),
      checkLog(m.log),
      h("div", { class: "actions" },
        h("button", { onclick: retry }, "再試一次"),
        h("button", { class: "secondary", onclick: () => { Object.assign(m, { phase: "guess", draft: m.pending }); renderMine(); } }, "換一個名字"),
        h("button", { class: "link", onclick: () => { m.phase = "revealed"; renderMine(); } }, "直接看 AI 的建議")));
  }

  function triesLine(m) {
    if (m.tries.length < 2 && !(m.phase === "guess" && m.tries.length)) return "";
    return h("p", { class: "tries muted" }, "你試過：", m.tries.map((x) => h("span", { class: "chip" }, `${x.name} · ${x.data.score} 分`)));
  }

  function applyButton(name, label = "套用到這個檔案") {
    return h("button", { class: "apply", disabled: Boolean(view.applied || view.msg.stale),
      onclick: () => send("apply", { name }) }, label);
  }

  function suggestionList(list) {
    if (!list.length) return h("p", { class: "muted" }, "AI 覺得原本的名字已經夠好，不用改。");
    return h("div", { class: "sugs" }, list.map((s) =>
      h("div", { class: "sug" },
        h("div", { class: "sug-head" },
          h("code", {}, s.name),
          h("span", { class: "sug-actions" }, applyButton(s.name),
            h("button", { class: "secondary", onclick: () => send("copy", { name: s.name }) }, "複製"))),
        h("p", {}, s.why))));
  }

  function appliedNote(m) {
    if (view.applied) {
      const a = view.applied;
      return h("p", { class: "ok" }, `已把 ${a.from} 改成 ${a.to}（${a.count} 處），按 ${a.undo} 可以復原。`);
    }
    if (!["compare", "revealed"].includes(m.phase)) return "";
    if (view.msg.stale) return h("p", { class: "muted" }, "檔案在銳評之後改過了，要套用請先再銳評一次。");
    return h("p", { class: "muted" }, "套用會把這個檔案裡同名的識別字一起改掉（註解和字串不動），之後可以復原。");
  }

  function onApplied(msg) {
    if (!view) return;
    view.applied = msg.applied;
    renderMine();
    const note = view.els.mine.querySelector(".ok");
    if (note && animOn()) {
      const r = note.getBoundingClientRect();
      fx.sparks(r.left + 40, r.top + r.height / 2, 36);
    }
  }

  // ---------------------------------------------------------------------------
  // 粒子特效：彩帶、火焰、火花、掉落（一張蓋在最上層、不擋滑鼠的 canvas，播完就拿掉）
  // ---------------------------------------------------------------------------
  const fx = (() => {
    let canvas = null;
    let ctx = null;
    let parts = [];
    let raf = 0;
    let last = 0;

    function size() {
      if (!canvas) return;
      const dpr = window.devicePixelRatio || 1;
      canvas.width = Math.round(innerWidth * dpr);
      canvas.height = Math.round(innerHeight * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }
    window.addEventListener("resize", size);

    function palette() {
      const cs = getComputedStyle(document.documentElement);
      const vars = ["red", "yellow", "green", "blue", "purple", "orange"].map((c) => cs.getPropertyValue(`--vscode-charts-${c}`).trim());
      return vars.every(Boolean) ? vars : ["#f14c4c", "#cca700", "#89d185", "#3794ff", "#b180d7", "#d18616"];
    }

    function add(p) {
      if (!animOn()) return;
      if (!canvas) {
        canvas = h("canvas", { class: "fx", "aria-hidden": "true" });
        document.body.append(canvas);
        ctx = canvas.getContext("2d");
        size();
      }
      parts.push(p);
      if (!raf) {
        last = 0;
        raf = requestAnimationFrame(step);
      }
    }

    function step(now) {
      const dt = last ? Math.min(0.05, (now - last) / 1000) : 1 / 60;
      last = now;
      ctx.clearRect(0, 0, innerWidth, innerHeight);
      parts = parts.filter((p) => (p.life -= dt) > 0 && p.y < innerHeight + 80);
      for (const p of parts) {
        const k = Math.pow(p.drag, dt * 60);
        p.vx *= k;
        p.vy = p.vy * k + p.g * dt;
        p.x += p.vx * dt;
        p.y += p.vy * dt;
        p.rot += p.vr * dt;
        draw(p);
      }
      if (parts.length) raf = requestAnimationFrame(step);
      else clear();
    }

    function draw(p) {
      ctx.save();
      ctx.globalAlpha = Math.max(0, Math.min(1, p.life / p.fade));
      ctx.translate(p.x, p.y);
      ctx.rotate(p.rot);
      if (p.kind === "paper") { // 彩帶紙片：一邊轉一邊翻面
        ctx.scale(1, 0.2 + 0.8 * Math.abs(Math.cos(p.rot * 1.7)));
        ctx.fillStyle = p.color;
        ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
      } else if (p.kind === "emoji") {
        ctx.font = `${p.size}px "Apple Color Emoji","Segoe UI Emoji","Noto Color Emoji",sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(p.text, 0, 0);
      } else {
        ctx.fillStyle = p.color;
        ctx.shadowColor = p.color;
        ctx.shadowBlur = 8;
        ctx.beginPath();
        ctx.arc(0, 0, p.size, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }

    function clear() {
      parts = [];
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
      if (canvas) canvas.remove();
      canvas = null;
      ctx = null;
    }

    function confetti() { // 左下、右下兩門彩帶砲
      const cols = palette();
      for (const side of [-1, 1]) {
        for (let i = 0; i < 80; i++) {
          const a = (rnd(55, 82) * Math.PI) / 180;
          const sp = rnd(520, 1000);
          add({ kind: "paper", x: side < 0 ? -8 : innerWidth + 8, y: innerHeight * 0.92, vx: -side * Math.cos(a) * sp,
            vy: -Math.sin(a) * sp, g: 900, drag: 0.985, rot: rnd(0, 6.28), vr: rnd(-12, 12), w: rnd(6, 11), h: rnd(9, 16),
            color: cols[i % cols.length], life: rnd(2.2, 3.2), fade: 0.7 });
        }
      }
    }

    function sparks(x, y, n = 36, cols = null) {
      cols = cols || palette();
      for (let i = 0; i < n; i++) {
        const a = rnd(0, Math.PI * 2);
        const sp = rnd(160, 460);
        add({ kind: "dot", x, y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, g: 380, drag: 0.94, rot: 0, vr: 0,
          size: rnd(1.6, 3.4), color: cols[i % cols.length], life: rnd(0.5, 1.0), fade: 0.4 });
      }
    }

    function flames(x, y) { // 低分：火焰炸開，往上噴再灑落到整個面板
      for (let i = 0; i < 22; i++) {
        const a = (rnd(-165, -15) * Math.PI) / 180;
        const sp = rnd(220, 560);
        add({ kind: "emoji", text: i % 7 === 0 ? "💥" : "🔥", x: x + rnd(-12, 12), y: y + rnd(-6, 6), vx: Math.cos(a) * sp,
          vy: Math.sin(a) * sp, g: 560, drag: 0.985, rot: rnd(-0.4, 0.4), vr: rnd(-3, 3), size: rnd(16, 32),
          life: rnd(1.3, 2.1), fade: 0.6 });
      }
      sparks(x, y, 30, ["#ff6b3d", "#ffb02e", "#f14c4c"]);
    }

    function drops(x, y) { // 退步：往下掉
      for (let i = 0; i < 6; i++) {
        add({ kind: "emoji", text: "📉", x: x + rnd(-30, 30), y, vx: rnd(-60, 60), vy: rnd(-160, -60), g: 700, drag: 0.99,
          rot: rnd(-0.3, 0.3), vr: rnd(-1, 1), size: rnd(16, 22), life: 1.4, fade: 0.5 });
      }
    }

    return { confetti, sparks, flames, drops, clear };
  })();

  // ---------------------------------------------------------------------------
  // 訊息
  // ---------------------------------------------------------------------------
  function onSettings() {
    syncMotion();
    if (!animOn()) {
      skipIntro();
      fx.clear();
    }
  }

  window.addEventListener("message", (e) => {
    const m = e.data;
    if (m.settings) settings = m.settings;
    if (m.type === "loading") loading(m);
    else if (m.type === "result") result(m);
    else if (m.type === "error") error(m.message);
    else if (m.type === "settings") onSettings();
    else if (m.type === "nameCheck") onNameCheck(m);
    else if (m.type === "rated") onRated(m);
    else if (m.type === "rateError") onRateError(m);
    else if (m.type === "applied") onApplied(m);
    else if (m.type === "setup") onSetup(m);
  });

  // 開場動畫播放中：點一下畫面（動畫開關除外）或按任一鍵就直接看結果
  document.addEventListener("pointerdown", (e) => intro && !e.target.closest(".toggle") && skipIntro(), true);
  document.addEventListener("keydown", () => intro && skipIntro(), true);
  reduceMotion.addEventListener("change", onSettings);

  idle();
  send("ready");
})();
