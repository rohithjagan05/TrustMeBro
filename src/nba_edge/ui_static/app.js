// NBA Edge local app (FR-17). Read-only views over the local API; starred picks live in this browser only.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (p, d = 0) => (p == null ? "–" : (p * 100).toFixed(d) + "%");
const MODE_NAME = { safe: "Safe", balanced: "Balanced", bold: "Bold" };
const MODES = Object.keys(MODE_NAME);
const odds = (o) => (o == null ? "–" : o.toFixed(2));
const rs = (v) => (v == null ? "–" : (v < 0 ? "−₹" : "₹") + Math.abs(v).toFixed(2));
const hhmm = (ist) => String(ist ?? "").split(" ").pop();
const istTime = (utcMs) => new Date(utcMs).toLocaleString("en-GB", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false }).replace(",", "");
const ICON = {
  chev: `<svg class="chev" viewBox="0 0 20 20" aria-hidden="true"><path d="m8 5 5 5-5 5"/></svg>`,
  close: `<svg viewBox="0 0 20 20" aria-hidden="true"><path d="m5 5 10 10M15 5 5 15"/></svg>`,
  search: `<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="8.5" cy="8.5" r="5.5"/><path d="m13 13 4 4"/></svg>`,
  ball: `<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="M3 10h14M10 3v14M5.2 5.2c2.6 2.6 2.6 7 0 9.6M14.8 5.2c-2.6 2.6-2.6 7 0 9.6"/></svg>`,
  clock: `<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="M10 6v4l2.5 2"/></svg>`,
};

const state = {
  tab: "today", meta: null, date: null, day: null, board: {}, record: null, ledgers: null, game: null,
  filters: { mode: localStorage.getItem("nbaedge.mode") || "safe", q: "", starred: false, top: true },
  stars: new Set(JSON.parse(localStorage.getItem("nbaedge.stars") || "[]")),
  sort: { key: "gap", dir: -1 },
};
if (!MODE_NAME[state.filters.mode]) state.filters.mode = "safe";

// On the public website (D2) the same answers are static files written after every cloud run.
function staticPath(path) {
  const u = new URL(path, "http://x"), q = Object.fromEntries(u.searchParams);
  if (u.pathname === "/api/day") return `api/day/${q.date}.json`;
  if (u.pathname === "/api/board") return `api/board/${q.date}/${q.game}.json`;
  return `api/${u.pathname.split("/").pop()}.json`;
}
async function api(path) {
  if (window.NBA_STATIC) path = staticPath(path);
  const r = await fetch(path, { cache: "no-store" });
  if (window.NBA_STATIC && r.status === 404) throw new Error("not published yet");
  const j = await r.json();
  if (!r.ok || j.error) throw new Error(j.error || r.statusText);
  return j;
}

// ---------------------------------------------------------------- theme, help, tabs
const root = document.documentElement;
root.dataset.theme = localStorage.getItem("nbaedge.theme") ||
  (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark");
function toggleTheme() {
  root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("nbaedge.theme", root.dataset.theme);
}
$("#theme-btn").onclick = toggleTheme;
function openHelp() {
  const m = state.day?.modes || state.record?.modes;
  $("#help-modes").innerHTML = m ? MODES.map((k) => {
    const t = m[k]?.tested;
    return `<div class="m-${k}"><span class="mode-tag">${MODE_NAME[k]} · ${modeRange(m[k])}</span>
      <span class="num faint">${t ? `${pct(t.stated, 1)} said → ${pct(t.actual, 1)} true` : "not tested yet"}</span></div>`;
  }).join("") : "";
  $("#help").showModal();
}
$("#help-btn").onclick = openHelp;

$$(".tabs [role=tab]").forEach((b) => (b.onclick = () => go(b.dataset.tab)));
$(".tabs").addEventListener("keydown", (e) => {
  if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
  const tabs = $$(".tabs [role=tab]");
  const i = tabs.findIndex((t) => t.getAttribute("aria-selected") === "true");
  const n = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
  n.focus(); go(n.dataset.tab);
});
window.addEventListener("hashchange", () => go(location.hash.slice(1) || "today", false));
window.addEventListener("resize", () => { placeInk(); placeSegInk(); });

function placeInk() {
  const b = $(".tabs [aria-selected=true]"), ink = $(".tab-ink");
  if (!b || !ink) return;
  ink.style.width = b.offsetWidth + "px";
  ink.style.transform = `translateX(${b.offsetLeft}px)`;
}
function placeSegInk() {
  const seg = $(".seg"), b = seg && $("[aria-checked=true]", seg), ink = seg && $(".seg-ink", seg);
  if (!b || !ink) return;
  ink.style.width = b.offsetWidth + "px";
  ink.style.transform = `translateX(${b.offsetLeft - 3}px)`;
}

function go(tab, push = true) {
  if (!["today", "games", "record", "ledgers"].includes(tab)) tab = "today";
  const changed = state.tab !== tab;
  state.tab = tab;
  if (push && location.hash !== "#" + tab) history.replaceState(null, "", "#" + tab);
  $$(".tabs [role=tab]").forEach((b) => { b.setAttribute("aria-selected", b.dataset.tab === tab); b.tabIndex = b.dataset.tab === tab ? 0 : -1; });
  $("#datebar").hidden = !(tab === "today" || tab === "games");
  placeInk();
  render(changed);
}

// ---------------------------------------------------------------- dates
function fmtDate(d) {
  const dt = new Date(d + "T12:00:00Z");
  return dt.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
}
function setDate(d) {
  if (!d) return;
  state.date = d; state.day = null; state.board = {}; state.game = null;
  const ds = state.meta.dates, i = ds.indexOf(d);
  $("#date-main").textContent = fmtDate(d);
  $("#date-sub").textContent = `US ${d}${d === state.meta.today ? " · today" : ""}`;
  $("#prev-day").disabled = i <= 0;
  $("#next-day").disabled = i < 0 || i >= ds.length - 1;
  $("#today-btn").hidden = d === state.meta.today;
  render(true);
  load();
}
const stepDay = (k) => { const ds = state.meta.dates, i = ds.indexOf(state.date) + k; if (i >= 0 && i < ds.length) setDate(ds[i]); };
$("#prev-day").onclick = () => stepDay(-1);
$("#next-day").onclick = () => stepDay(1);
$("#today-btn").onclick = () => setDate(state.meta.today);
function refresh() {
  const b = $("#refresh-btn");
  b.classList.remove("spin"); void b.offsetWidth; b.classList.add("spin");
  state.record = state.ledgers = null; state.board = {};
  load();
}
$("#refresh-btn").onclick = refresh;

async function load() {
  try {
    const fresh = !state.day;
    if (state.date) state.day = await api(`/api/day?date=${state.date}`);
    $("#updated").innerHTML = state.day ? `<span class="u-lbl">Updated</span> <span class="num">${esc(state.day.updated_ist)}</span> IST` : "";
    render(fresh);
  } catch (e) { showError(e); }
}
function showError(e) {
  $("#view").innerHTML = `<div class="error" role="alert"><strong>Couldn't load data.</strong> ${esc(e.message)}</div>`;
}

// ---------------------------------------------------------------- small components
function resultBadge(r) {
  if (!r || r.state === "pending") return "";
  if (r.state === "void") return `<span class="badge" title="He did not play: void">Did not play</span>`;
  const hit = r.state === "hit";
  return `<span class="badge ${hit ? "hit" : "miss"}"><span class="ic" aria-hidden="true">${hit ? "✓" : "✗"}</span>${hit ? "Came true" : "Missed"} · <span class="num">${r.points}</span> pts</span>`;
}
function mixedStages() {
  const s = new Set((state.day?.picks || []).map((p) => p.stage));
  return s.has("early") && s.has("final");
}
function stageBadge(p, always = true) {
  if (p.stage !== "early" || (!always && !mixedStages())) return "";
  return `<span class="badge early" title="From odds and injury news of ${esc(p.odds_ist)} IST. Final picks replace it 60–90 min before tip-off.">Early</span>`;
}
function gameState(gid) {
  const g = state.day?.games.find((x) => x.game_id === gid);
  if (!g || g.state === "final") return "";
  if (g.state === "live") return `<span class="badge live">Live</span>`;
  return `<span class="badge"><span class="num">${esc(hhmm(g.tip_ist))}</span> IST</span>`;
}
function liveBadge(gid) {
  return state.day?.games.find((x) => x.game_id === gid)?.state === "live" ? `<span class="badge live">Live</span>` : "";
}
function mini(last10, mark) {
  if (!last10?.length) return "";
  const max = Math.max(mark * 1.4, ...last10);
  const hits = last10.filter((v) => v >= mark).length;
  return `<div class="mini" role="img" aria-label="Last ${last10.length} games: reached ${mark} points in ${hits}">${last10
    .map((v) => `<i class="${v >= mark ? "over" : ""}" style="height:${Math.max(10, (v / max) * 100)}%" title="${v} pts"></i>`).join("")}</div>`;
}
function bars(last10, mark) {
  if (!last10?.length) return `<p class="faint">No recent games.</p>`;
  const max = Math.max(mark * 1.35, ...last10);
  const hits = last10.filter((v) => v >= mark).length;
  return `<div class="bars" role="img" aria-label="Last ${last10.length} games, oldest first: ${last10.join(", ")} points. Reached ${mark}+ in ${hits}."
      style="grid-template-columns:repeat(${last10.length},1fr)">
      ${last10.map((v, i) => `<div class="b ${v >= mark ? "over" : ""} ${i === last10.length - 1 ? "lastg" : ""}" title="${v} pts"><span>${v}</span>
        <i style="height:${Math.max(3, (v / max) * 100)}%;--i:${i}"></i></div>`).join("")}
      <div class="markline" style="bottom:calc(${mark / max} * (100% - 16px))"><em>${mark}+</em></div>
    </div>
    <div class="axis-cap"><span>Oldest</span><span>Reached ${mark}+ in <strong class="num">${hits}</strong> of ${last10.length}</span><span>Latest</span></div>`;
}
function curve(ms, mark) {
  if (!ms) return "";
  const items = Object.entries(ms).map(([t, p]) => [Number(t), p]).filter(([t, p]) => (p >= 0.02 && p <= 0.995) || t === mark);
  const sel = items.find(([t]) => t === mark);
  return `<div class="curve" data-curve aria-hidden="true">${items.map(([t, p]) =>
      `<div class="c ${t === mark ? "sel" : ""}" data-t="${t}" data-p="${p}" title="${t}+ points: ${pct(p)}"><i style="height:${Math.max(2, p * 100)}%"></i></div>`).join("")}</div>
    <div class="curve-tip" data-curve-tip><span>${items[0]?.[0] ?? ""}+ pts</span>
      <span>${sel ? `<span class="num">${mark}+</span> ${pct(sel[1])}` : ""}</span><span>${items.at(-1)?.[0] ?? ""}+ pts</span></div>
    <ul class="sr">${items.map(([t, p]) => `<li>${t}+ points: ${pct(p)}</li>`).join("")}</ul>`;
}
document.addEventListener("mouseover", (e) => {
  const c = e.target.closest(".curve .c");
  if (!c) return;
  const tip = c.closest(".d-section")?.querySelector("[data-curve-tip] span:nth-child(2)");
  if (tip) tip.innerHTML = `<span class="num">${c.dataset.t}+</span> ${pct(Number(c.dataset.p))}`;
});
function reasonsList(p) {
  const pro = p.why.map((s) => `<li class="pro"><span class="i" aria-hidden="true">+</span><span><span class="sr">For: </span>${esc(s)}</span></li>`);
  const con = p.watch.map((s) => `<li class="con"><span class="i" aria-hidden="true">!</span><span><span class="sr">Watch out: </span>${esc(s)}</span></li>`);
  const fallback = pro.length ? [] : [`<li class="pro"><span class="i" aria-hidden="true">+</span><span>The bookmakers' line (${p.line}) sits well above this mark.</span></li>`];
  return `<ul class="reasons">${[...pro, ...fallback, ...con].join("")}</ul>`;
}
function starBtn(id) {
  const on = state.stars.has(id);
  return `<button class="star" data-star="${esc(id)}" aria-pressed="${on}" aria-label="${on ? "Remove from" : "Save to"} my picks" title="${on ? "Saved" : "Save to my picks"}">${on ? "★" : "☆"}</button>`;
}
function modeRange(mi) { return !mi ? "" : mi.hi >= 1 ? `${pct(mi.lo)}+` : `${pct(mi.lo)}–${pct(mi.hi)}`; }
function empty(title, body, icon = ICON.ball) {
  return `<div class="surface empty rise"><div class="glyph">${icon}</div><strong>${title}</strong>${body}</div>`;
}

// ---------------------------------------------------------------- one delegated click handler
document.addEventListener("click", (e) => {
  const star = e.target.closest("[data-star]");
  if (star) {
    e.stopPropagation();
    const id = star.dataset.star;
    state.stars.has(id) ? state.stars.delete(id) : state.stars.add(id);
    localStorage.setItem("nbaedge.stars", JSON.stringify([...state.stars]));
    $$(`[data-star="${CSS.escape(id)}"]`).forEach((b) => (b.outerHTML = starBtn(id)));
    if (state.filters.starred && state.tab === "today") rerenderList();
    return;
  }
  const mode = e.target.closest("[data-mode]");
  if (mode) { setMode(mode.dataset.mode); return; }
  const game = e.target.closest("[data-game]");
  if (game) { state.game = state.game === game.dataset.game ? null : game.dataset.game; render(); return; }
  const sort = e.target.closest("[data-sort]");
  if (sort) {
    const k = sort.dataset.sort;
    state.sort = { key: k, dir: state.sort.key === k ? -state.sort.dir : (k === "player" ? 1 : -1) };
    render(); return;
  }
  const pick = e.target.closest("[data-pick]");
  if (pick && !e.target.closest("a, input")) { openPick(pick.dataset.pick); return; }
  if (e.target.closest("[data-close]")) $("#drawer").close();
});

function setMode(m) {
  if (!MODE_NAME[m]) return;
  state.filters.mode = m;
  localStorage.setItem("nbaedge.mode", m);
  if (state.tab !== "today") return go("today");
  $$(".mtile").forEach((t) => t.setAttribute("aria-pressed", t.dataset.mode === m));
  $$(".seg [role=radio]").forEach((b) => b.setAttribute("aria-checked", b.dataset.mode === m));
  placeSegInk();
  const mi = state.day?.modes?.[m];
  if ($("#list-title")) $("#list-title").textContent = `${MODE_NAME[m]} picks`;
  if ($("#list-desc")) $("#list-desc").innerHTML = listDesc(mi);
  rerenderList(true);
}

// ---------------------------------------------------------------- Today
function gamesStrip() {
  const gs = state.day.games;
  if (!gs.length) return "";
  return `<div class="strip" role="group" aria-label="Games: tap one to filter">${gs.map((g, i) => {
    const [away, home] = g.matchup.split(" @ ");
    const dot = g.state === "live" ? "live" : g.state === "final" ? "done" : g.stage === "early" ? "early" : g.board ? "final" : "";
    const sub = g.state === "live" ? "Live" : g.state === "final" ? "Final"
      : g.has_picks ? (g.stage === "early" ? "Early picks" : "Final picks") : g.board ? "Board only" : nextDue(g);
    return `<button class="game rise" style="--i:${i}" data-game="${g.game_id}" aria-pressed="${state.game === g.game_id}"
      aria-label="${esc(g.matchup)}, tip ${esc(g.tip_ist)} IST">
      <span class="m">${esc(away)}<i>@</i>${esc(home)}</span>
      <span class="t"><span class="sdot ${dot}"></span><span class="mono">${esc(hhmm(g.tip_ist))}</span> · ${sub}</span></button>`;
  }).join("")}</div>`;
}

function nextDue(g) {                 // what arrives next for a game with no picks yet: early picks, then final
  const d = state.day, first = Math.min(...d.games.map((x) => Date.parse(x.tip_utc)));
  const early = d.early_from_hours ? first - d.early_from_hours * 3600e3 : null;
  return early && Date.now() < early ? `Early ~<span class="mono">${esc(hhmm(istTime(early)))}</span>`
    : `Final ~<span class="mono">${esc(hhmm(g.picks_from_ist))}</span>`;
}
function filtered() {
  const f = state.filters, q = f.q.trim().toLowerCase();
  return state.day.picks.filter((p) =>
    p.mode === f.mode && (!f.top || p.top) && (!f.starred || state.stars.has(p.id)) &&
    (!state.game || p.game_id === state.game) && (!q || p.player.toLowerCase().includes(q) || p.game.toLowerCase().includes(q)));
}

function earlyNotice(d) {
  const early = d.picks.filter((p) => p.stage === "early");
  if (!early.length) return "";
  const n = new Set(early.map((p) => p.game_id)).size;
  const at = early.map((p) => p.odds_ist).filter(Boolean).sort().at(-1);
  return `<div class="notice rise" role="note"><span class="dot" aria-hidden="true"></span><div><strong>Early picks for ${n} game${n > 1 ? "s" : ""}.</strong>
    Built from odds and injury news of <span class="num">${esc(at)}</span> IST. Each game switches to final picks from fresh odds 60–90 minutes before its tip-off.</div></div>`;
}

function hero(d) {
  let p = d.picks.find((x) => x.id === d.pick_of_day), label = "Pick of the day";
  if (!p) { const m = MODES.find((k) => d.top_of?.[k]); p = m && d.picks.find((x) => x.id === d.top_of[m]); label = m ? `Top ${m} pick` : ""; }
  if (!p) return "";
  const t = d.modes?.[p.mode]?.tested;
  return `<article class="surface hero m-${p.mode} rise" aria-label="${esc(label)}: ${esc(p.pick)}, ${pct(p.p)}">
    <div class="hero-top"><p class="eyebrow">${esc(label)}</p><div class="d-tags">${stageBadge(p)}<span class="mode-tag">${MODE_NAME[p.mode]}</span>${starBtn(p.id)}</div></div>
    <div class="hero-main">
      <div class="score" aria-label="${pct(p.p)} chance">${Math.round(p.p * 100)}<sup>%</sup></div>
      <div><h2 class="hero-name">${esc(p.player)}<span class="hero-mark">${p.mark}+ points</span></h2>
        <div class="hero-meta"><span>${esc(p.game)}</span><span>Tip <span class="num">${esc(hhmm(p.tip_ist))}</span> IST</span><span>${esc(p.level)} confidence</span></div></div>
    </div>
    <div class="hero-stats">
      <div><div class="stat-k">Fair odds</div><div class="stat-v">${odds(p.fair_odds)}</div></div>
      <div><div class="stat-k">Books' line</div><div class="stat-v">${p.line} <small>${pct(p.market_over)} over</small></div></div>
      <div><div class="stat-k">Mode tested</div><div class="stat-v">${t ? `${pct(t.actual)} <small>came true</small>` : "–"}</div></div>
    </div>
    ${p.why.length ? `<ul class="hero-why">${p.why.slice(0, 3).map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : ""}
    <div class="hero-foot">${resultBadge(p.result)} ${gameState(p.game_id)}
      <button class="btn ghost" data-pick="${esc(p.id)}">Full reasoning</button></div>
  </article>`;
}

function modeTile(m, p, mi, i) {
  const t = mi?.tested;
  return `<button class="mtile m-${m} rise" style="--i:${i + 1}" data-mode="${m}" aria-pressed="${state.filters.mode === m}"
      aria-label="${MODE_NAME[m]} mode, ${modeRange(mi)}${p ? `, top pick ${esc(p.pick)} ${pct(p.p)}` : ""}">
    <div class="mtile-head"><span class="mode-tag">${MODE_NAME[m]}</span><span class="mtile-range">${modeRange(mi)}</span></div>
    <div class="mtile-body">${p ? `<span class="mtile-pick">${esc(p.player)} <span>${p.mark}+</span></span><span class="mtile-pct">${pct(p.p)}</span>`
      : `<span class="mtile-pick faint">No ${m} pick yet</span>`}</div>
    <div class="mtile-foot"><span>${p ? `fair odds <span class="mono">${odds(p.fair_odds)}</span>` : esc(mi?.text || "")}</span>
      <span>${t ? `tested <span class="mono">${pct(t.actual)}</span>` : ""}</span></div>
  </button>`;
}

function listDesc(mi) {
  if (!mi) return "";
  return `${esc(mi.text)}: the highest points mark each player reaches with ${modeRange(mi)} chance.${mi.tested
    ? ` On past games: ${pct(mi.tested.stated, 1)} said, ${pct(mi.tested.actual, 1)} came true (${mi.tested.n.toLocaleString()} picks).` : ""}`;
}

function pickRow(p, i) {
  return `<div class="prow m-${p.mode} ${p.rank === 1 ? "top1" : ""} rise" style="--i:${i}" data-pick="${esc(p.id)}">
    <span class="rank" title="${p.top ? "Rank in today's list" : "Outside today's top list"}">${p.rank ?? "·"}</span>
    <div class="p-main">
      <div class="p-name"><button class="link-btn" data-pick="${esc(p.id)}" aria-label="${esc(p.pick)}, ${pct(p.p)}. Open reasoning">${esc(p.player)}</button><span class="mk">${p.mark}+ pts</span></div>
      <div class="p-sub"><span>${esc(p.game)}</span><span class="mono">${esc(hhmm(p.tip_ist))}</span><span>line <span class="mono">${p.line}</span></span>${stageBadge(p, false)}</div>
    </div>
    <div class="meter" role="meter" aria-valuenow="${Math.round(p.p * 100)}" aria-valuemin="0" aria-valuemax="100" aria-label="Chance">
      <span class="track"><i style="width:${p.p * 100}%"></i></span><span class="pv">${pct(p.p)}</span></div>
    <div class="p-odds"><span class="mono">${odds(p.fair_odds)}</span><small>fair odds</small></div>
    <div class="mini-wrap">${mini(p.last10, p.mark)}</div>
    <div class="p-state">${resultBadge(p.result)}${liveBadge(p.game_id)}${starBtn(p.id)}</div>
    ${ICON.chev}
  </div>`;
}

function listHTML() {
  const d = state.day, list = filtered();
  if (!d.picks.length) {
    const up = d.games.filter((g) => g.state === "upcoming");
    const first = up.length ? Math.min(...up.map((g) => Date.parse(g.tip_utc))) : null;
    const old = d.games.filter((g) => g.board && !g.has_picks).length;
    const earlyAt = first && d.early_from_hours ? istTime(first - d.early_from_hours * 3600e3) : null;
    return empty("No picks yet", `<p>${old ? `${old} game board(s) on this date were posted before confidence picks existed; see them under Games. ` : ""}${first
      ? `Early picks arrive the evening before${earlyAt ? `, from about <span class="num">${esc(earlyAt)}</span> IST` : ""}, once bookmakers post their lines. Final picks follow 60–90 minutes before each tip-off.` : ""}</p>`, ICON.clock);
  }
  if (!list.length) {
    const why = state.filters.starred ? "No saved picks in this mode. Tap ☆ on a pick to save it." : state.filters.top
      ? "Nothing in the top list matches. Turn off Top 10 or clear the search." : "Nothing matches. Clear the search or pick another game.";
    return empty("Nothing matches", `<p>${why}</p>`, ICON.search);
  }
  return `<div class="list" role="list">
    <div class="list-head" aria-hidden="true"><span>#</span><span>Player · mark</span><span>Chance</span><span class="r">Fair odds</span><span class="h-last">Last 10</span><span class="r">Status</span><span></span></div>
    ${list.map(pickRow).join("")}</div>`;
}

function renderToday() {
  const d = state.day;
  if (!d) return skeletonToday();
  let h = earlyNotice(d) + gamesStrip();
  if (!d.games.length) return h + empty("No games on this date", "<p>Use the arrows to pick another day.</p>");
  const tops = MODES.map((m) => d.picks.find((p) => p.id === d.top_of?.[m]));
  if (tops.some(Boolean)) {
    h += `<div class="bento">${hero(d)}<div class="mode-stack" role="group" aria-label="Modes">${MODES.map((m, i) => modeTile(m, tops[i], d.modes[m], i)).join("")}</div></div>`;
  }
  const f = state.filters, mi = d.modes[f.mode];
  h += `<div class="section"><div class="section-head"><div><h2 id="list-title">${MODE_NAME[f.mode]} picks</h2><p id="list-desc">${listDesc(mi)}</p></div></div>
    <div class="toolbar" role="search">
      <div class="seg" role="radiogroup" aria-label="Mode"><span class="seg-ink" aria-hidden="true"></span>${MODES.map((m) =>
        `<button role="radio" class="m-${m}" data-mode="${m}" aria-checked="${f.mode === m}">${MODE_NAME[m]} <span class="seg-range">${modeRange(d.modes[m])}</span></button>`).join("")}</div>
      <button class="chip" id="f-top" aria-pressed="${f.top}" title="Only the day's published top ${d.settings.top_n}, at most ${d.settings.per_game} per game">Top ${d.settings.top_n}</button>
      <button class="chip" id="f-star" aria-pressed="${f.starred}">★ My picks</button>
      ${state.game ? `<button class="chip" id="f-game" aria-pressed="true">${esc(d.games.find((g) => g.game_id === state.game)?.matchup)} ✕</button>` : ""}
      <label class="search">${ICON.search}<input id="f-q" type="search" placeholder="Search player or team" value="${esc(f.q)}" aria-label="Search player or team"></label>
      <span class="count" aria-live="polite"></span>
    </div>
    <div id="plist">${listHTML()}</div></div>`;
  if (d.leans.length) {
    const ls = d.leans.filter((l) => !state.game || l.game_id === state.game);
    h += `<div class="section"><div class="section-head"><div><h2>Leans on the bookmakers' lines</h2><p>Near coin flips by design: which way each line tilts. Model agreement is shown for interest only.</p></div></div>
      <div class="table-wrap"><table><thead><tr><th>Pick</th><th class="n">Chance</th><th>Level</th><th>Model agrees</th><th>Game</th><th>Result</th></tr></thead><tbody>
      ${ls.map((l) => `<tr><td>${esc(l.pick)}</td><td class="n">${pct(l.p, 1)}</td><td>${esc(l.level)}</td>
        <td>${l.model_agrees ? "Yes" : "No"}</td><td>${esc(l.game)} · <span class="num">${esc(hhmm(l.tip_ist))}</span></td><td>${resultBadge(l.result) || '<span class="faint">–</span>'}</td></tr>`).join("")
        || `<tr><td colspan="6" class="faint">No leans for this game.</td></tr>`}
      </tbody></table></div></div>`;
  }
  return h;
}

function skeletonToday() {
  const row = `<div class="sk" style="height:58px"></div>`;
  return `<div class="strip">${'<div class="sk" style="height:56px;min-width:132px"></div>'.repeat(5)}</div>
    <div class="bento"><div class="sk" style="height:340px;border-radius:18px"></div>
      <div class="mode-stack"><div class="sk" style="border-radius:18px;min-height:96px"></div><div class="sk" style="border-radius:18px;min-height:96px"></div><div class="sk" style="border-radius:18px;min-height:96px"></div></div></div>
    <div class="section sk-row">${row.repeat(6)}</div>`;
}

function updateCount() {
  const c = $(".count");
  if (c) c.textContent = `${filtered().length} of ${state.day.picks.filter((p) => p.mode === state.filters.mode).length}`;
}
function bindToday() {
  const q = $("#f-q");
  if (q) q.oninput = () => { state.filters.q = q.value; rerenderList(); };
  const t = $("#f-top"); if (t) t.onclick = () => { state.filters.top = !state.filters.top; t.setAttribute("aria-pressed", state.filters.top); rerenderList(); };
  const s = $("#f-star"); if (s) s.onclick = () => { state.filters.starred = !state.filters.starred; s.setAttribute("aria-pressed", state.filters.starred); rerenderList(); };
  const g = $("#f-game"); if (g) g.onclick = () => { state.game = null; render(); };
  updateCount();
  requestAnimationFrame(placeSegInk);
}
function rerenderList(animate = false) {   // only the list changes, so the search box keeps focus while typing
  const box = $("#plist");
  if (!box || !state.day) return render();
  box.innerHTML = listHTML();
  if (!animate) stillRows(box);
  updateCount();
}
function stillRows(el) { $$(".rise", el).forEach((x) => x.classList.toggle("rise", false)); }

// ---------------------------------------------------------------- pick drawer
function findPick(id) {
  return state.day?.picks.find((p) => p.id === id) || state.record?.recent.find((p) => p.id === id);
}
function openPick(id) {
  const p = findPick(id);
  if (!p) return;
  const mi = (state.day?.modes || state.record?.modes)?.[p.mode], t = mi?.tested;
  $("#drawer-body").innerHTML = `<div class="m-${p.mode}" style="display:grid;gap:22px">
    <div class="d-top"><div class="d-tags"><span class="mode-tag">${MODE_NAME[p.mode]} · ${modeRange(mi)}</span>${stageBadge(p)}${p.rank ? `<span class="badge">#${p.rank} today</span>` : ""}</div>
      <div class="d-tags">${starBtn(p.id)}<button class="icon-btn" data-close aria-label="Close">${ICON.close}</button></div></div>
    <div><h2 class="d-title" id="drawer-title">${esc(p.player)}<span>${p.mark}+ points</span></h2>
      <div class="d-sub">${esc(p.game)} · tip <span class="num">${esc(p.tip_ist)}</span> IST${p.stage === "early" ? ` · early pick, odds of <span class="num">${esc(p.odds_ist)}</span> IST` : ""}</div></div>
    <div class="d-big"><div class="score">${Math.round(p.p * 100)}<sup>%</sup></div>
      <div class="d-facts">
        <div><div class="stat-k">Fair odds</div><div class="stat-v">${odds(p.fair_odds)}</div></div>
        <div><div class="stat-k">Confidence</div><div class="stat-v" style="font-family:var(--font-ui);font-weight:600">${esc(p.level)}</div></div>
        <div><div class="stat-k">Books' line</div><div class="stat-v">${p.line} <small>${pct(p.market_over)} over</small></div></div>
        <div><div class="stat-k">Model expects</div><div class="stat-v">${p.predicted ?? "–"} <small>pts</small></div></div>
      </div></div>
    ${p.result && p.result.state !== "pending" ? `<div>${resultBadge(p.result)}</div>` : ""}
    <div class="d-section"><h3>Why this pick</h3>${reasonsList(p)}</div>
    <div class="d-section"><h3>Last ${p.last10?.length || 10} games</h3>${bars(p.last10, p.mark)}</div>
    ${p.milestones ? `<div class="d-section"><h3>Chance of reaching each mark</h3>${curve(p.milestones, p.mark)}</div>` : ""}
    <div class="d-foot"><span>${t ? `${MODE_NAME[p.mode]} picks on past games: ${pct(t.stated, 1)} said → ${pct(t.actual, 1)} came true` : ""}</span>
      <span>A prediction to follow, not a bet.</span></div>
  </div>`;
  const dlg = $("#drawer");
  if (!dlg.open) dlg.showModal();
  $("[data-close]", dlg).focus();
}
$("#drawer").addEventListener("click", (e) => { if (e.target === e.currentTarget) e.currentTarget.close(); });

// ---------------------------------------------------------------- Games
async function renderGames() {
  const d = state.day;
  if (!d) return skeletonToday();
  const withBoard = d.games.filter((g) => g.board);
  if (!state.game && withBoard.length) state.game = withBoard[0].game_id;
  let h = gamesStrip();
  const g = d.games.find((x) => x.game_id === state.game);
  if (!g) return h + empty("No game boards yet", "<p>Early boards appear the evening before; final boards 60–90 minutes before each tip-off.</p>", ICON.clock);
  if (!g.board) return h + empty(`${esc(g.matchup)}: not posted yet`, `<p>Final board expected around <span class="num">${esc(g.picks_from_ist)}</span> IST.</p>`, ICON.clock);
  if (!state.board[g.game_id]) {
    try { state.board[g.game_id] = await api(`/api/board?date=${state.date}&game=${g.game_id}`); }
    catch (e) { return h + `<div class="error">${esc(e.message)}</div>`; }
  }
  const b = state.board[g.game_id];
  const rows = b.rows.filter((r) => r.model_over != null).map((r) => ({ ...r, gap: r.model_over - r.market_over }));
  const k = state.sort.key, dir = state.sort.dir;
  rows.sort((a, z) => ((a[k] ?? -1e9) > (z[k] ?? -1e9) ? 1 : (a[k] ?? -1e9) < (z[k] ?? -1e9) ? -1 : 0) * dir);
  const th = (key, label, n = true) => `<th class="${n ? "n" : ""}" aria-sort="${k === key ? (dir > 0 ? "ascending" : "descending") : "none"}"><button data-sort="${key}">${label}${k === key ? (dir > 0 ? " ▲" : " ▼") : ""}</button></th>`;
  const missing = b.rows.filter((r) => r.model_over == null);
  const gapCell = (gp) => { const v = Math.round(gp * 100); return v === 0 ? "0" : `${v > 0 ? "+" : "−"}${Math.abs(v)}`; };
  h += `<div class="section-head rise"><div><h2>${esc(b.matchup)}</h2><p>Tip <span class="num">${esc(b.tip_ist)}</span> IST · ${b.stage === "early"
      ? `<span class="badge early">Early board</span> odds of <span class="num">${esc(b.odds_ist)}</span> IST, replaced at pick time`
      : `<span class="badge final">Final board</span> frozen <span class="num">${esc(b.written_ist)}</span> IST`} · every player line</p></div></div>
    <div class="table-wrap rise" style="--i:1"><table><thead><tr>${th("player", "Player", false)}${th("line", "Line")}${th("predicted", "Model pts")}${th("recent10", "Last 10 avg")}
      ${th("market_over", "Books: Over")}${th("model_over", "Model: Over")}${th("gap", "Gap")}${th("books", "Books")}<th>Status</th>${th("points", "Scored")}</tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${esc(r.player)}</td><td class="n">${r.line}</td><td class="n">${r.predicted}</td><td class="n">${r.recent10}</td>
      <td class="n">${pct(r.market_over)}</td><td class="n">${pct(r.model_over)}</td><td class="n">${gapCell(r.gap)}</td>
      <td class="n">${r.books}</td><td>${r.status && r.status !== "not listed" ? `<span class="badge live">${esc(r.status)}</span>` : '<span class="faint">–</span>'}</td>
      <td class="n">${r.points == null ? (r.state === "void" ? "DNP" : "–") : `${r.points} <span class="faint">${r.points > r.line ? "O" : "U"}</span>`}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="note-line">“Books: Over” is the bookmakers' fair chance (the more accurate number). “Model: Over” is the model alone, shown for interest: in testing it was less accurate.${missing.length ? ` No prediction: ${missing.map((r) => `${esc(r.player)} (${esc(r.reason)})`).join("; ")}.` : ""}</p>`;
  return h;
}

// ---------------------------------------------------------------- Track record
async function renderRecord() {
  if (!state.record) state.record = await api("/api/record");
  const r = state.record, L = r.live;
  const diff = L.n ? L.actual - L.stated : null;
  let h = `<div class="section-head rise" style="margin-top:4px"><div><p class="eyebrow">Live check</p><h2>Does the confidence come true?</h2>
      <p>Each day's published top picks, checked against box scores.</p></div></div>
    <div class="kpis">
      <div class="surface kpi rise" style="--i:1"><div class="k">Picks settled</div><div class="v">${L.n}</div><div class="s"><span class="num">${L.pending}</span> still to play</div></div>
      <div class="surface kpi rise" style="--i:2"><div class="k">Stated chance</div><div class="v">${pct(L.stated)}</div><div class="s">average of settled picks</div></div>
      <div class="surface kpi rise" style="--i:3"><div class="k">Came true</div><div class="v ${diff == null ? "" : diff >= -0.03 ? "pos" : "neg"}">${pct(L.actual)}</div>
        <div class="s">${diff == null ? "no settled picks yet" : `<span class="num">${diff >= 0 ? "+" : "−"}${Math.abs(diff * 100).toFixed(1)}</span> points vs stated`}</div></div>
    </div>`;
  if (L.n && L.n < 100) h += `<p class="note-line">With fewer than about 100 settled picks, the live rate can swing by ±10 points by chance alone.</p>`;
  const legend = `<div class="legend"><span><i class="la"></i>came true</span><span><i class="ls"></i>stated chance</span></div>`;
  h += `<div class="section"><div class="section-head"><div><h2>By mode</h2><p>Live picks only.</p></div>${legend}</div><div class="surface calib">
    ${r.bands.map((b, i) => `<div class="calib-row m-${b.level} rise" style="--i:${i}"><div class="lbl"><strong class="mode-tag">${MODE_NAME[b.level] || esc(b.level)}</strong><span>${esc(b.range)}</span></div>
      <div class="dual" role="img" aria-label="${esc(b.level)}: stated ${pct(b.stated)}, came true ${pct(b.actual)}">${b.n ? `<span class="a" style="width:${b.actual * 100}%"></span><span class="s" style="left:${b.stated * 100}%"></span>` : ""}</div>
      <div class="t">${b.n ? `<span class="mono">${pct(b.actual)}</span> of <span class="num">${b.n}</span> <span class="faint">· stated ${pct(b.stated)}</span>` : '<span class="faint">no settled picks</span>'}</div></div>`).join("")}</div></div>`;
  if (r.backtest) {
    h += `<div class="section"><div class="section-head"><div><p class="eyebrow">Backtest</p><h2>Tested on past games</h2><p>This season's real bookmaker lines, before the app existed.</p></div>${legend}</div>
      <div class="surface calib">${r.backtest.table.filter((t) => t.stated >= 0.5).map((t, i) => `<div class="calib-row rise" style="--i:${i}"><div class="lbl"><strong class="num">${pct(t.stated)}</strong><span>stated</span></div>
        <div class="dual" role="img" aria-label="stated ${pct(t.stated)}, came true ${pct(t.actual)}"><span class="a" style="width:${t.actual * 100}%"></span><span class="s" style="left:${t.stated * 100}%"></span></div>
        <div class="t"><span class="mono">${pct(t.actual)}</span> came true <span class="faint">· ${t.n.toLocaleString()}</span></div></div>`).join("")}</div>
      <div class="kpis" style="margin-top:12px">${MODES.filter((m) => r.backtest.modes?.[m]).map((m, i) => { const t = r.backtest.modes[m];
        return `<div class="surface kpi m-${m} rise" style="--i:${i}"><div class="k mode-tag">${MODE_NAME[m]} picks, past games</div>
        <div class="v">${pct(t.actual, 1)}</div><div class="s">came true · stated ${pct(t.stated, 1)} · <span class="num">${t.n.toLocaleString()}</span> picks · fair odds ~<span class="num">${odds(t.fair_odds)}</span></div></div>`; }).join("")}</div></div>`;
  }
  h += `<div class="section"><div class="section-head"><div><h2>By day</h2></div></div><div class="table-wrap"><table><thead><tr><th>US date</th><th class="n">Picks</th><th class="n">Settled</th><th class="n">Came true</th><th class="n">Stated</th></tr></thead><tbody>
    ${r.days.map((d) => `<tr><td>${esc(fmtDate(d.date))} <span class="faint num">${d.date}</span></td><td class="n">${d.n}</td><td class="n">${d.settled}</td>
      <td class="n">${d.settled ? `${d.hits} (${pct(d.hits / d.settled)})` : "–"}</td><td class="n">${pct(d.stated)}</td></tr>`).join("") || `<tr><td colspan="5" class="faint">No days yet</td></tr>`}</tbody></table></div></div>`;
  if (r.recent.length) h += `<div class="section"><div class="section-head"><div><h2>Recent picks</h2><p>Tap a pick for its reasoning.</p></div></div><div class="table-wrap"><table><thead><tr><th>Date</th><th>Mode</th><th>Pick</th><th class="n">Chance</th><th class="n">Fair odds</th><th>Game</th><th>Result</th></tr></thead><tbody>
    ${r.recent.map((p) => `<tr class="m-${p.mode}"><td class="num">${esc(p.date)}</td><td><span class="mode-tag">${MODE_NAME[p.mode]}</span></td>
      <td><button class="link-btn" data-pick="${esc(p.id)}">${esc(p.pick)}</button> ${stageBadge(p)}</td><td class="n">${pct(p.p)}</td><td class="n">${odds(p.fair_odds)}</td><td>${esc(p.game)}</td>
      <td>${resultBadge(p.result) || '<span class="faint">to play</span>'}</td></tr>`).join("")}</tbody></table></div></div>`;
  return h;
}

// ---------------------------------------------------------------- Ledgers
async function renderLedgers() {
  if (!state.ledgers) state.ledgers = await api("/api/ledgers");
  const l = state.ledgers, mc = l.market_comparison;
  let h = `<div class="section-head rise" style="margin-top:4px"><div><p class="eyebrow">Virtual money only</p><h2>Paper ledgers</h2>
    <p>Three portfolios that keep testing, with virtual rupees, whether anything beats the bookmakers.</p></div></div>`;
  if (mc) h += `<div class="notice honest rise" role="note"><span class="dot" aria-hidden="true"></span><div><strong>Honest note.</strong> On <span class="num">${mc.lines.toLocaleString()}</span> real lines from this season, the model alone was
    less accurate than the bookmakers (log loss <span class="num">${mc.logloss_model.toFixed(3)}</span> vs <span class="num">${mc.logloss_market.toFixed(3)}</span>), and its value bets lost <span class="num">${pct(Math.abs(mc.clv), 1)}</span> against closing prices.</div></div>`;
  l.books.forEach((b, bi) => {
    h += `<div class="book"><div class="section-head"><div><h2>${esc(b.label)}</h2><p>${b.name === "model_only" ? "Flat ₹10 on the model's 5 biggest disagreements a day." :
      b.name === "market_only" ? "Quarter-Kelly when bookmaker prices disagree by 3%+." : "5 random bets a day at ₹5: the luck benchmark."}</p></div></div>`;
    if (!b.started) { h += empty("Not started yet", "<p>Bets appear here once this portfolio places its first one.</p>") + "</div>"; return; }
    h += `<div class="kpis"><div class="surface kpi rise" style="--i:${bi}"><div class="k">Balance</div><div class="v">${rs(b.balance)}</div><div class="s">of ₹<span class="num">${b.deposited.toFixed(0)}</span> virtual</div></div>
      <div class="surface kpi rise" style="--i:${bi + 1}"><div class="k">Profit / loss</div><div class="v ${b.pl > 0 ? "pos" : b.pl < 0 ? "neg" : ""}">${rs(b.pl)}</div><div class="s">settled bets</div></div>
      <div class="surface kpi rise" style="--i:${bi + 2}"><div class="k">In open bets</div><div class="v">${rs(b.open)}</div><div class="s"><span class="num">${b.bets.filter((x) => x.result === "open").length}</span> open</div></div></div>`;
    if (b.bets.length) h += `<div class="table-wrap"><table><thead><tr><th>Date</th><th>Bet</th><th>Book</th><th class="n">Price</th><th class="n">Stake</th><th class="n">Prob</th><th>Result</th><th class="n">P/L</th></tr></thead><tbody>
      ${b.bets.map((x) => `<tr><td class="num">${esc(x.date)}</td><td>${esc(x.pick)}</td><td>${esc(x.book)}</td><td class="n">${x.price}</td><td class="n">${rs(x.stake)}</td><td class="n">${pct(x.prob)}</td>
        <td>${x.result === "open" ? '<span class="badge">Open</span>' : x.result === "win" ? '<span class="badge hit"><span class="ic">✓</span>Won</span>' : x.result === "loss" ? '<span class="badge miss"><span class="ic">✗</span>Lost</span>' : `<span class="badge">${esc(x.result)}</span>`}</td>
        <td class="n ${x.pl > 0 ? "gap-pos" : x.pl < 0 ? "gap-neg" : ""}">${x.pl == null ? "–" : rs(x.pl)}</td></tr>`).join("")}</tbody></table></div>`;
    h += "</div>";
  });
  return h;
}

// ---------------------------------------------------------------- command bar (Ctrl+K or /)
const kbar = { items: [], sel: 0 };
function kbarItems() {
  const cmd = (label, run, hint = "", kw = "") => ({ group: "Commands", label, run, hint, kw });
  const items = [
    cmd("Go to Today", () => go("today"), "Tab"), cmd("Go to Games", () => go("games"), "Tab"),
    cmd("Go to Track record", () => go("record"), "Tab"), cmd("Go to Ledgers", () => go("ledgers"), "Tab"),
    ...MODES.map((m) => cmd(`Show ${MODE_NAME[m]} picks`, () => setMode(m), modeRange(state.day?.modes?.[m]), "mode")),
    cmd("Previous game day", () => stepDay(-1), "Date"), cmd("Next game day", () => stepDay(1), "Date"),
    cmd("Back to today", () => setDate(state.meta.today), "Date"),
    cmd("Switch light or dark theme", toggleTheme, "Theme"), cmd("How the numbers work", openHelp, "Help"),
    cmd("Refresh data", refresh, "Data"),
  ];
  for (const p of state.day?.picks || []) items.push({ group: "Picks", label: `${p.player} ${p.mark}+ points`, mode: p.mode,
    hint: `${MODE_NAME[p.mode]} · <span class="mono">${pct(p.p)}</span>`, kw: `${p.game} ${p.mode}`,
    run: () => { if (state.tab !== "today") go("today"); openPick(p.id); } });
  for (const g of state.day?.games || []) items.push({ group: "Games", label: g.matchup, hint: `<span class="mono">${esc(hhmm(g.tip_ist))}</span> IST`,
    kw: "game board", run: () => { state.game = g.game_id; go("games"); } });
  return items;
}
function openKbar() {
  const d = $("#kbar");
  if (d.open) return;
  $("#kbar-q").value = "";
  drawKbar();
  d.showModal();
  $("#kbar-q").focus();
}
function drawKbar() {
  const q = $("#kbar-q").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const all = kbarItems();
  const rank = q.length ? { Picks: 0, Games: 1, Commands: 2 } : { Commands: 0, Picks: 1, Games: 2 };
  kbar.items = all.filter((it) => q.every((w) => `${it.label} ${it.kw} ${it.group}`.toLowerCase().includes(w)))
    .sort((a, b) => rank[a.group] - rank[b.group]).slice(0, 40);
  kbar.sel = 0;
  let last = "", html = "";
  kbar.items.forEach((it, i) => {
    if (it.group !== last) { html += `<li class="grp" role="presentation">${it.group}</li>`; last = it.group; }
    html += `<li role="option" id="k-${i}" data-k="${i}" aria-selected="${i === 0}" ${it.mode ? `class="m-${it.mode}"` : ""}>
      <span class="kdot" aria-hidden="true"></span><span>${esc(it.label)}</span><span class="k-r">${it.hint}</span></li>`;
  });
  $("#kbar-list").innerHTML = html || `<li class="none">No matches</li>`;
  $("#kbar-q").setAttribute("aria-activedescendant", kbar.items.length ? "k-0" : "");
}
function moveKbar(k) {
  if (!kbar.items.length) return;
  kbar.sel = (kbar.sel + k + kbar.items.length) % kbar.items.length;
  $$("#kbar-list [role=option]").forEach((li) => li.setAttribute("aria-selected", Number(li.dataset.k) === kbar.sel));
  const el = $(`#k-${kbar.sel}`); el?.scrollIntoView({ block: "nearest" });
  $("#kbar-q").setAttribute("aria-activedescendant", `k-${kbar.sel}`);
}
function runKbar(i) {
  const it = kbar.items[i];
  if (!it) return;
  $("#kbar").close();
  it.run();
}
$("#kbar-btn").onclick = openKbar;
$("#kbar-q").addEventListener("input", drawKbar);
$("#kbar-q").addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown") { e.preventDefault(); moveKbar(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); moveKbar(-1); }
  else if (e.key === "Enter") { e.preventDefault(); runKbar(kbar.sel); }
});
$("#kbar-list").addEventListener("click", (e) => { const li = e.target.closest("[data-k]"); if (li) runKbar(Number(li.dataset.k)); });
$("#kbar-list").addEventListener("mousemove", (e) => { const li = e.target.closest("[data-k]"); if (li && Number(li.dataset.k) !== kbar.sel) moveKbar(Number(li.dataset.k) - kbar.sel); });
$("#kbar").addEventListener("click", (e) => { if (e.target === e.currentTarget) e.currentTarget.close(); });
document.addEventListener("keydown", (e) => {
  const typing = e.target.closest?.("input, textarea, [contenteditable]");
  if ((e.key === "k" || e.key === "K") && (e.ctrlKey || e.metaKey)) { e.preventDefault(); openKbar(); }
  else if (e.key === "/" && !typing && !document.querySelector("dialog[open]")) { e.preventDefault(); openKbar(); }
});

// ---------------------------------------------------------------- render loop
async function render(enter = false) {
  const v = $("#view");
  try {
    let html;
    if (state.tab === "today") html = renderToday();
    else if (state.tab === "games") html = await renderGames();
    else if (state.tab === "record") html = await renderRecord();
    else html = await renderLedgers();
    v.innerHTML = html;
    if (enter) { v.classList.remove("view-enter"); void v.offsetWidth; v.classList.add("view-enter"); }
    else stillRows(v);                                                  // refreshes stay still
    if (state.tab === "today") bindToday();
  } catch (e) { showError(e); }
}

// ---------------------------------------------------------------- cloud health (website only)
const STALE_HOURS = 8;   // the cloud runs at least every 5 h, so older data means the runs have stopped
function showHealth() {
  const m = state.meta, el = $("#health");
  if (!window.NBA_STATIC || !m.built_utc) { el.hidden = true; return; }
  const age = (Date.now() - Date.parse(m.built_utc)) / 3.6e6, items = [];
  if (age > STALE_HOURS) items.push(`The cloud last updated this page ${Math.round(age)} hours ago, so the runs have stopped. Picks below may be out of date.`);
  for (const p of (m.health && m.health.problems) || []) items.push(p);
  el.hidden = !items.length;
  if (items.length) el.innerHTML = `<div class="notice alarm"><span class="dot" aria-hidden="true"></span><div><strong>Something needs fixing.</strong>
    <ul>${items.map((t) => `<li>${esc(t)}</li>`).join("")}</ul></div></div>`;
}

(async function init() {
  try {
    state.meta = await api("/api/meta");
    showHealth();
    go(location.hash.slice(1) || "today", false);
    if (state.meta.today) setDate(state.meta.today);
    else $("#view").innerHTML = empty("No games logged yet", "<p>The logger fills this in as the schedule arrives.</p>");
    requestAnimationFrame(placeInk);
    document.fonts?.ready.then(() => { placeInk(); placeSegInk(); });
    setInterval(async () => { if (!document.hidden) { try { state.meta = await api("/api/meta"); showHealth(); } catch (e) { /* keep the last */ } state.record = state.ledgers = null; state.board = {}; load(); } }, 5 * 60 * 1000);
  } catch (e) { showError(e); }
})();
