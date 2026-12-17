// NBA Edge local app (FR-17). Read-only views over the local API; starred picks live in this browser only.
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (p, d = 0) => (p == null ? "–" : (p * 100).toFixed(d) + "%");
const MODE_NAME = { safe: "Safe", balanced: "Balanced", bold: "Bold" };
const odds = (o) => (o == null ? "–" : o.toFixed(2));
const rs = (v) => (v == null ? "–" : (v < 0 ? "−₹" : "₹") + Math.abs(v).toFixed(2));

const state = {
  tab: "today", meta: null, date: null, day: null, board: {}, record: null, ledgers: null, game: null,
  filters: { mode: localStorage.getItem("nbaedge.mode") || "safe", q: "", starred: false, top: true },
  stars: new Set(JSON.parse(localStorage.getItem("nbaedge.stars") || "[]")),
  sort: { key: "gap", dir: -1 },
};

async function api(path) {
  const r = await fetch(path, { cache: "no-store" });
  const j = await r.json();
  if (!r.ok || j.error) throw new Error(j.error || r.statusText);
  return j;
}

// ---------------------------------------------------------------- theme, help, tabs
const root = document.documentElement;
root.dataset.theme = localStorage.getItem("nbaedge.theme") ||
  (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
$("#theme-btn").onclick = () => {
  root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("nbaedge.theme", root.dataset.theme);
};
$("#help-btn").onclick = () => $("#help").showModal();

document.querySelectorAll(".tabs [role=tab]").forEach((b) => (b.onclick = () => go(b.dataset.tab)));
document.querySelector(".tabs").addEventListener("keydown", (e) => {
  if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
  const tabs = [...document.querySelectorAll(".tabs [role=tab]")];
  const i = tabs.findIndex((t) => t.getAttribute("aria-selected") === "true");
  const n = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
  n.focus(); go(n.dataset.tab);
});
window.addEventListener("hashchange", () => go(location.hash.slice(1) || "today", false));

function go(tab, push = true) {
  if (!["today", "games", "record", "ledgers"].includes(tab)) tab = "today";
  state.tab = tab;
  if (push && location.hash !== "#" + tab) history.replaceState(null, "", "#" + tab);
  document.querySelectorAll(".tabs [role=tab]").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === tab));
  $("#datebar").hidden = !(tab === "today" || tab === "games");
  render();
}

// ---------------------------------------------------------------- dates
function fmtDate(d) {
  const dt = new Date(d + "T12:00:00Z");
  return dt.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
}
function setDate(d) {
  state.date = d; state.day = null; state.board = {}; state.game = null;
  const ds = state.meta.dates, i = ds.indexOf(d);
  $("#date-main").textContent = fmtDate(d);
  $("#date-sub").textContent = `US game date ${d}${d === state.meta.today ? " · today" : ""}`;
  $("#prev-day").disabled = i <= 0;
  $("#next-day").disabled = i < 0 || i >= ds.length - 1;
  $("#today-btn").hidden = d === state.meta.today;
  load();
}
$("#prev-day").onclick = () => { const ds = state.meta.dates; setDate(ds[ds.indexOf(state.date) - 1]); };
$("#next-day").onclick = () => { const ds = state.meta.dates; setDate(ds[ds.indexOf(state.date) + 1]); };
$("#today-btn").onclick = () => setDate(state.meta.today);
$("#refresh-btn").onclick = () => { state.record = state.ledgers = null; state.board = {}; load(); };

async function load() {
  try {
    if (state.date) state.day = await api(`/api/day?date=${state.date}`);
    $("#updated").textContent = state.day ? `Updated ${state.day.updated_ist} IST` : "";
    render();
  } catch (e) { showError(e); }
}

function showError(e) {
  $("#view").innerHTML = `<div class="error" role="alert">Couldn't load data: ${esc(e.message)}</div>`;
}

// ---------------------------------------------------------------- small components
function resultBadge(r) {
  if (!r || r.state === "pending") return "";
  if (r.state === "void") return `<span class="badge" title="He did not play: void">Did not play</span>`;
  const hit = r.state === "hit";
  return `<span class="badge ${hit ? "hit" : "miss"}">${hit ? "✓ Came true" : "✗ Missed"} · ${r.points} pts</span>`;
}
function gameState(gid) {
  const g = state.day?.games.find((x) => x.game_id === gid);
  if (!g) return "";
  if (g.state === "live") return `<span class="badge live">● Live</span>`;
  if (g.state === "final") return "";
  return `<span class="badge">Tips ${esc(g.tip_ist.split(" ").pop())} IST</span>`;
}
function spark(last10, mark) {
  if (!last10?.length) return "";
  const max = Math.max(mark * 1.4, ...last10);
  const bars = last10.map((v) => `<i class="${v >= mark ? "over" : ""}" style="height:${Math.max(8, (v / max) * 100)}%" title="${v} pts"></i>`).join("");
  const hits = last10.filter((v) => v >= mark).length;
  return `<div class="spark" role="img" aria-label="Last ${last10.length} games: reached ${mark} points in ${hits}">${bars}</div>
          <div class="spark-cap">Last ${last10.length} games, oldest first · reached ${mark}+ in ${hits}</div>`;
}
function ladder(ms, mark) {
  if (!ms) return "";
  const items = Object.entries(ms).map(([t, p]) => [Number(t), p]).filter(([t, p]) => p >= 0.03 && p <= 0.995 || t === mark);
  return `<div class="ladder" aria-label="Chance of reaching each mark">${items
    .map(([t, p]) => `<span class="${t === mark ? "sel" : ""}">${t}+ ${pct(p)}</span>`).join("")}</div>`;
}
function reasonsList(p) {
  const pro = p.why.map((s) => `<li class="pro"><span class="i" aria-hidden="true">+</span><span><span class="sr">For: </span>${esc(s)}</span></li>`);
  const con = p.watch.map((s) => `<li class="con"><span class="i" aria-hidden="true">!</span><span><span class="sr">Watch out: </span>${esc(s)}</span></li>`);
  const fallback = pro.length ? [] : [`<li class="pro"><span class="i">+</span><span>The bookmakers' line (${p.line}) sits well above this mark.</span></li>`];
  return `<ul class="reasons">${[...pro, ...fallback, ...con].join("")}</ul>`;
}
function starBtn(id) {
  const on = state.stars.has(id);
  return `<button class="star" data-star="${esc(id)}" aria-pressed="${on}" aria-label="${on ? "Remove from" : "Save to"} my picks" title="Save to my picks">${on ? "★" : "☆"}</button>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-star]");
  if (!b) return;
  const id = b.dataset.star;
  state.stars.has(id) ? state.stars.delete(id) : state.stars.add(id);
  localStorage.setItem("nbaedge.stars", JSON.stringify([...state.stars]));
  render();
});

function pickCard(p) {
  return `<article class="card pick" aria-label="${esc(p.pick)}, ${pct(p.p)}">
    <div class="pick-head">
      <span class="rank" title="${p.top ? "Rank in today's list" : "Outside today's top list"}">${p.rank ?? "·"}</span>
      <div class="pick-title"><div class="name">${esc(p.player)} <span class="faint">${p.mark}+ points</span></div>
        <div class="sub">${esc(p.game)} · ${esc(p.tip_ist)} IST · line ${p.line}</div></div>
      ${starBtn(p.id)}
    </div>
    <div class="conf">
      <div class="bar" role="progressbar" aria-valuenow="${Math.round(p.p * 100)}" aria-valuemin="0" aria-valuemax="100" aria-label="Confidence"><i style="width:${p.p * 100}%"></i></div>
      <span class="pct">${pct(p.p)}</span>
      <span class="lbl">${esc(p.level)} confidence · fair odds <strong class="num">${odds(p.fair_odds)}</strong> · model expects ${p.predicted ?? "–"} pts</span>
    </div>
    <div class="pick-foot">${resultBadge(p.result)} ${gameState(p.game_id)}</div>
    <details class="why"><summary>Why this pick</summary>${reasonsList(p)}${spark(p.last10, p.mark)}${ladder(p.milestones, p.mark)}</details>
  </article>`;
}

// ---------------------------------------------------------------- Today
function gamesStrip(selectable = true) {
  const gs = state.day.games;
  if (!gs.length) return "";
  return `<div class="games-strip" role="group" aria-label="Games">${gs.map((g) => {
    const dot = g.state === "live" ? "live" : g.board ? "ready" : "";
    const sub = g.state === "live" ? "Live" : g.state === "final" ? "Final"
      : g.has_picks ? "Picks ready" : g.board ? "Board only" : `Picks ~${g.picks_from_ist.split(" ").pop()}`;
    return `<button class="game-pill" ${selectable ? `data-game="${g.game_id}"` : ""} aria-pressed="${state.game === g.game_id}">
      <div class="m">${esc(g.matchup)}</div><div class="t"><span class="dot ${dot}"></span>${esc(g.tip_ist.split(" ").pop())} · ${esc(sub)}</div></button>`;
  }).join("")}</div>`;
}

function filtered() {
  const f = state.filters, q = f.q.trim().toLowerCase();
  return state.day.picks.filter((p) =>
    p.mode === f.mode && (!f.top || p.top) && (!f.starred || state.stars.has(p.id)) &&
    (!state.game || p.game_id === state.game) && (!q || p.player.toLowerCase().includes(q) || p.game.toLowerCase().includes(q)));
}

function renderToday() {
  const d = state.day;
  if (!d) return `<div class="empty">Loading…</div>`;
  let h = gamesStrip();
  if (!d.games.length) return h + `<div class="card empty"><strong>No games on this date</strong>Use the arrows to pick another day.</div>`;
  const tops = Object.keys(MODE_NAME).map((m) => [m, d.picks.find((p) => p.id === d.top_of?.[m])]);
  if (tops.some(([, p]) => p)) {
    h += `<div class="section-title"><h2>Top pick in each mode</h2><p>Safer picks win more often and pay less. Tap a mode to see its full list.</p></div>
      <div class="modes">${tops.map(([m, p]) => modeCard(m, p, d.modes[m])).join("")}</div>`;
  }
  const list = filtered();
  const f = state.filters;
  const mi = d.modes[f.mode];
  h += `<div class="section-title"><h2>${MODE_NAME[f.mode]} picks</h2><p>${esc(mi.text)}: the highest points mark each player reaches with ${modeRange(mi)} chance${mi.tested ? ` · in testing ${pct(mi.tested.stated)} stated, ${pct(mi.tested.actual)} came true (${mi.tested.n.toLocaleString()} picks)` : ""}</p></div>
    <div class="card filters" role="search">
      <div class="seg" role="radiogroup" aria-label="Mode">${Object.entries(MODE_NAME).map(([m, n]) =>
        `<button role="radio" data-mode="${m}" aria-checked="${f.mode === m}">${n} <span class="faint seg-range">${modeRange(d.modes[m])}</span></button>`).join("")}</div>
      <button class="chip" id="f-top" aria-pressed="${f.top}" title="Only the day's published top ${d.settings.top_n}, at most ${d.settings.per_game} per game">Top ${d.settings.top_n}</button>
      <button class="chip" id="f-star" aria-pressed="${f.starred}">★ My picks</button>
      ${state.game ? `<button class="chip" id="f-game" aria-pressed="true">${esc(d.games.find((g) => g.game_id === state.game)?.matchup)} ✕</button>` : ""}
      <input class="search" id="f-q" type="search" placeholder="Search player or team" value="${esc(f.q)}" aria-label="Search player or team">
      <span class="count">${list.length} of ${d.picks.filter((p) => p.mode === f.mode).length}</span>
    </div>`;
  if (!d.picks.length) {
    const next = d.games.find((g) => g.state === "upcoming" && !g.board);
    const old = d.games.filter((g) => g.board && !g.has_picks).length;
    h += `<div class="card empty"><strong>No picks yet</strong>${old ? `${old} game board(s) on this date were posted before confidence picks existed; see them under Games. ` : ""}${next
      ? `Picks appear 60–90 minutes before each tip-off; the next game's arrive around ${esc(next.picks_from_ist)} IST.`
      : ""}</div>`;
  } else if (!list.length) {
    h += `<div class="card empty"><strong>Nothing matches these filters</strong>Lower the confidence or clear the search.</div>`;
  } else {
    h += `<div class="grid">${list.map(pickCard).join("")}</div>`;
  }
  if (d.leans.length) {
    h += `<div class="section-title"><h2>Leans on the bookmakers' lines</h2><p>Near coin flips by design: which way each line tilts</p></div>
      <div class="card table-wrap"><table><thead><tr><th>Pick</th><th class="n">Chance</th><th>Level</th><th>Model agrees</th><th>Game</th><th>Result</th></tr></thead><tbody>
      ${d.leans.filter((l) => !state.game || l.game_id === state.game).map((l) => `<tr><td>${esc(l.pick)}</td><td class="n">${pct(l.p, 1)}</td><td>${esc(l.level)}</td>
        <td>${l.model_agrees ? "Yes" : "No"}</td><td>${esc(l.game)} · ${esc(l.tip_ist.split(" ").pop())}</td><td>${resultBadge(l.result) || '<span class="faint">–</span>'}</td></tr>`).join("")}
      </tbody></table></div>`;
  }
  return h;
}

function modeRange(mi) { return mi.hi >= 1 ? `${pct(mi.lo)}+` : `${pct(mi.lo)}–${pct(mi.hi)}`; }
function modeCard(m, p, mi) {
  const t = mi?.tested;
  const body = p ? `<div class="mc-pick">${esc(p.player)} <span>${p.mark}+ pts</span></div>
      <div class="mc-nums"><span class="mc-pct num">${pct(p.p)}</span><span class="mc-odds">fair odds <strong class="num">${odds(p.fair_odds)}</strong></span></div>
      <div class="mc-meta">${esc(p.game)} · ${esc(p.tip_ist.split(" ").pop())} IST · line ${p.line}</div>
      <div class="pick-foot">${resultBadge(p.result)} ${gameState(p.game_id)} ${starBtn(p.id)}</div>
      <details class="why"><summary>Why</summary>${reasonsList(p)}${spark(p.last10, p.mark)}</details>`
    : `<div class="mc-empty">No ${m} pick yet</div>`;
  return `<article class="card mode-card mode-${m}" aria-label="${MODE_NAME[m]} top pick">
    <button class="mc-head" data-mode="${m}" aria-pressed="${state.filters.mode === m}">
      <span class="mc-name">${MODE_NAME[m]}</span><span class="mc-range">${modeRange(mi)} · ${esc(mi.text.toLowerCase())}</span></button>
    ${body}
    ${t ? `<div class="mc-tested">Tested: ${pct(t.stated)} stated → <strong>${pct(t.actual)}</strong> came true</div>` : ""}
  </article>`;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-mode]");
  if (!b) return;
  state.filters.mode = b.dataset.mode;
  localStorage.setItem("nbaedge.mode", b.dataset.mode);
  render();
});

function bindToday() {
  const q = $("#f-q");
  if (q) q.oninput = () => { state.filters.q = q.value; rerenderList(); };
  const t = $("#f-top"); if (t) t.onclick = () => { state.filters.top = !state.filters.top; render(); };
  const s = $("#f-star"); if (s) s.onclick = () => { state.filters.starred = !state.filters.starred; render(); };
  const g = $("#f-game"); if (g) g.onclick = () => { state.game = null; render(); };
}
function rerenderList() {             // keep focus in the filter inputs while typing or sliding
  const grid = $(".grid"), list = filtered();
  $(".count").textContent = `${list.length} of ${state.day.picks.filter((p) => p.mode === state.filters.mode).length}`;
  const html = list.length ? list.map(pickCard).join("") : "";
  if (grid) grid.innerHTML = html; else if (list.length) render();
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-game]");
  if (!b) return;
  state.game = state.game === b.dataset.game ? null : b.dataset.game;
  render();
});

// ---------------------------------------------------------------- Games
async function renderGames() {
  const d = state.day;
  if (!d) return `<div class="empty">Loading…</div>`;
  const withBoard = d.games.filter((g) => g.board);
  if (!state.game && withBoard.length) state.game = withBoard[0].game_id;
  let h = gamesStrip() + `<div style="height:14px"></div>`;
  const g = d.games.find((x) => x.game_id === state.game);
  if (!g) return h + `<div class="card empty"><strong>No game boards yet</strong>Each game's board appears 60–90 minutes before tip-off.</div>`;
  if (!g.board) return h + `<div class="card empty"><strong>${esc(g.matchup)}: board not posted yet</strong>Expected around ${esc(g.picks_from_ist)} IST.</div>`;
  if (!state.board[g.game_id]) {
    try { state.board[g.game_id] = await api(`/api/board?date=${state.date}&game=${g.game_id}`); } catch (e) { return h + `<div class="error">${esc(e.message)}</div>`; }
  }
  const b = state.board[g.game_id];
  const rows = b.rows.filter((r) => r.model_over != null).map((r) => ({ ...r, gap: r.model_over - r.market_over }));
  const k = state.sort.key, dir = state.sort.dir;
  rows.sort((a, z) => ((a[k] ?? -1e9) > (z[k] ?? -1e9) ? 1 : (a[k] ?? -1e9) < (z[k] ?? -1e9) ? -1 : 0) * dir);
  const th = (key, label, n = true) => `<th class="${n ? "n" : ""}" aria-sort="${k === key ? (dir > 0 ? "ascending" : "descending") : "none"}"><button data-sort="${key}">${label}${k === key ? (dir > 0 ? " ▲" : " ▼") : ""}</button></th>`;
  const missing = b.rows.filter((r) => r.model_over == null);
  h += `<div class="section-title"><h2>${esc(b.matchup)}</h2><p>Tip ${esc(b.tip_ist)} IST · board frozen ${esc(b.written_ist)} IST · every player line</p></div>
    <div class="card table-wrap"><table><thead><tr>${th("player", "Player", false)}${th("line", "Line")}${th("predicted", "Model pts")}${th("recent10", "Last 10 avg")}
      ${th("market_over", "Books: Over")}${th("model_over", "Model: Over")}${th("gap", "Gap")}${th("books", "Books")}<th>Status</th>${th("points", "Scored")}</tr></thead><tbody>
    ${rows.map((r) => `<tr><td>${esc(r.player)}</td><td class="n">${r.line}</td><td class="n">${r.predicted}</td><td class="n">${r.recent10}</td>
      <td class="n">${pct(r.market_over)}</td><td class="n">${pct(r.model_over)}</td><td class="n">${Math.round(r.gap * 100) === 0 ? "0" : (r.gap > 0 ? "+" : "−") + Math.abs(Math.round(r.gap * 100))}</td>
      <td class="n">${r.books}</td><td>${r.status && r.status !== "not listed" ? `<span class="badge live">${esc(r.status)}</span>` : '<span class="faint">–</span>'}</td>
      <td class="n">${r.points == null ? (r.state === "void" ? "DNP" : "–") : `${r.points} <span class="faint">${r.points > r.line ? "O" : "U"}</span>`}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="faint" style="font-size:13px">“Books: Over” is the bookmakers' fair chance (the more accurate number). “Model: Over” is the model alone, shown for interest: in testing it was less accurate.${missing.length ? ` No prediction: ${missing.map((r) => `${esc(r.player)} (${esc(r.reason)})`).join("; ")}.` : ""}</p>`;
  return h;
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-sort]");
  if (!b) return;
  const k = b.dataset.sort;
  state.sort = { key: k, dir: state.sort.key === k ? -state.sort.dir : (k === "player" ? 1 : -1) };
  render();
});

// ---------------------------------------------------------------- Track record
async function renderRecord() {
  if (!state.record) state.record = await api("/api/record");
  const r = state.record, L = r.live;
  const diff = L.n ? L.actual - L.stated : null;
  let h = `<div class="section-title"><h2>Does the confidence come true?</h2><p>The published top picks of each day, checked against box scores</p></div>
    <div class="kpis">
      <div class="card kpi"><div class="k">Picks settled</div><div class="v">${L.n}</div><div class="s">${L.pending} still to play</div></div>
      <div class="card kpi"><div class="k">Stated confidence</div><div class="v">${pct(L.stated)}</div><div class="s">average of settled picks</div></div>
      <div class="card kpi"><div class="k">Came true</div><div class="v ${diff == null ? "" : diff >= -0.03 ? "pos" : "neg"}">${pct(L.actual)}</div>
        <div class="s">${diff == null ? "no settled picks yet" : `${diff >= 0 ? "+" : ""}${(diff * 100).toFixed(1)} points vs stated`}</div></div>
    </div>`;
  if (L.n && L.n < 100) h += `<p class="faint" style="font-size:13px">With fewer than about 100 settled picks, the live rate can swing by ±10 points by chance alone.</p>`;
  h += `<div class="section-title"><h2>By mode</h2><p>Bar = how often picks came true · line = stated confidence</p></div><div class="card" style="padding:6px 18px">
    ${r.bands.map((b) => `<div class="calib-row"><div><strong>${MODE_NAME[b.level] || esc(b.level)}</strong><div class="faint" style="font-size:12px">${esc(b.range)}</div></div>
      <div class="dual" aria-label="${esc(b.level)}: stated ${pct(b.stated)}, came true ${pct(b.actual)}">${b.n ? `<span class="a" style="width:${b.actual * 100}%"></span><span class="s" style="left:${b.stated * 100}%"></span>` : ""}</div>
      <div class="t num">${b.n ? `${pct(b.actual)} of ${b.n} <span class="faint">(stated ${pct(b.stated)})</span>` : '<span class="faint">no settled picks</span>'}</div></div>`).join("")}</div>`;
  if (r.backtest) {
    h += `<div class="section-title"><h2>Tested on past games</h2><p>This season's real bookmaker lines, before the app existed</p></div>
      <div class="card" style="padding:6px 18px">${r.backtest.table.filter((t) => t.stated >= 0.5).map((t) => `<div class="calib-row"><div class="num">${pct(t.stated)}</div>
        <div class="dual"><span class="a" style="width:${t.actual * 100}%"></span><span class="s" style="left:${t.stated * 100}%"></span></div>
        <div class="t num">${pct(t.actual)} came true <span class="faint">(${t.n.toLocaleString()})</span></div></div>`).join("")}</div>
      <div class="kpis" style="margin-top:12px">${Object.keys(MODE_NAME).filter((m) => r.backtest.modes?.[m]).map((m) => [m, r.backtest.modes[m]]).map(([m, t]) => `<div class="card kpi"><div class="k">${MODE_NAME[m]} picks, past games</div>
        <div class="v">${pct(t.actual, 1)}</div><div class="s">came true · stated ${pct(t.stated, 1)} · ${t.n.toLocaleString()} picks · fair odds ~${odds(t.fair_odds)}</div></div>`).join("")}</div>`;
  }
  h += `<div class="section-title"><h2>By day</h2></div><div class="card table-wrap"><table><thead><tr><th>US date</th><th class="n">Picks</th><th class="n">Settled</th><th class="n">Came true</th><th class="n">Stated</th></tr></thead><tbody>
    ${r.days.map((d) => `<tr><td>${esc(fmtDate(d.date))} <span class="faint">${d.date}</span></td><td class="n">${d.n}</td><td class="n">${d.settled}</td>
      <td class="n">${d.settled ? `${d.hits} (${pct(d.hits / d.settled)})` : "–"}</td><td class="n">${pct(d.stated)}</td></tr>`).join("") || `<tr><td colspan="5" class="faint">No days yet</td></tr>`}</tbody></table></div>`;
  if (r.recent.length) h += `<div class="section-title"><h2>Recent picks</h2></div><div class="card table-wrap"><table><thead><tr><th>Date</th><th>Mode</th><th>Pick</th><th class="n">Confidence</th><th class="n">Fair odds</th><th>Game</th><th>Result</th></tr></thead><tbody>
    ${r.recent.map((p) => `<tr><td>${esc(p.date)}</td><td>${MODE_NAME[p.mode]}</td><td>${esc(p.pick)}</td><td class="n">${pct(p.p)}</td><td class="n">${odds(p.fair_odds)}</td><td>${esc(p.game)}</td><td>${resultBadge(p.result) || '<span class="faint">to play</span>'}</td></tr>`).join("")}</tbody></table></div>`;
  return h;
}

// ---------------------------------------------------------------- Ledgers
async function renderLedgers() {
  if (!state.ledgers) state.ledgers = await api("/api/ledgers");
  const l = state.ledgers, mc = l.market_comparison;
  let h = "";
  if (mc) h += `<div class="callout" role="note"><strong>Honest note.</strong> On ${mc.lines.toLocaleString()} real lines from this season, the model alone was
    less accurate than the bookmakers (log loss ${mc.logloss_model.toFixed(3)} vs ${mc.logloss_market.toFixed(3)}), and its value bets lost ${pct(Math.abs(mc.clv), 1)} against closing prices.
    These paper ledgers keep measuring that with virtual money.</div>`;
  for (const b of l.books) {
    h += `<div class="section-title"><h2>${esc(b.label)}</h2><p>${b.name === "model_only" ? "Flat ₹10 on the model's 5 biggest disagreements a day" :
      b.name === "market_only" ? "Quarter-Kelly when bookmaker prices disagree by 3%+" : "5 random bets a day at ₹5, the luck benchmark"}</p></div>`;
    if (!b.started) { h += `<div class="card empty">Not started yet.</div>`; continue; }
    h += `<div class="kpis"><div class="card kpi"><div class="k">Balance</div><div class="v">${rs(b.balance)}</div><div class="s">of ₹${b.deposited.toFixed(0)} virtual</div></div>
      <div class="card kpi"><div class="k">Profit / loss</div><div class="v ${b.pl > 0 ? "pos" : b.pl < 0 ? "neg" : ""}">${rs(b.pl)}</div><div class="s">settled bets</div></div>
      <div class="card kpi"><div class="k">In open bets</div><div class="v">${rs(b.open)}</div><div class="s">${b.bets.filter((x) => x.result === "open").length} open</div></div></div>`;
    if (b.bets.length) h += `<div class="card table-wrap" style="margin-top:12px"><table><thead><tr><th>Date</th><th>Bet</th><th>Book</th><th class="n">Price</th><th class="n">Stake</th><th class="n">Prob</th><th>Result</th><th class="n">P/L</th></tr></thead><tbody>
      ${b.bets.map((x) => `<tr><td>${esc(x.date)}</td><td>${esc(x.pick)}</td><td>${esc(x.book)}</td><td class="n">${x.price}</td><td class="n">${rs(x.stake)}</td><td class="n">${pct(x.prob)}</td>
        <td>${x.result === "open" ? '<span class="badge">Open</span>' : x.result === "win" ? '<span class="badge hit">Won</span>' : x.result === "loss" ? '<span class="badge miss">Lost</span>' : `<span class="badge">${esc(x.result)}</span>`}</td>
        <td class="n">${x.pl == null ? "–" : rs(x.pl)}</td></tr>`).join("")}</tbody></table></div>`;
  }
  return h;
}

// ---------------------------------------------------------------- render loop
async function render() {
  const v = $("#view");
  try {
    if (state.tab === "today") { v.innerHTML = renderToday(); bindToday(); }
    else if (state.tab === "games") v.innerHTML = await renderGames();
    else if (state.tab === "record") v.innerHTML = await renderRecord();
    else v.innerHTML = await renderLedgers();
  } catch (e) { showError(e); }
}

(async function init() {
  try {
    state.meta = await api("/api/meta");
    go(location.hash.slice(1) || "today", false);
    if (state.meta.today) setDate(state.meta.today);
    else $("#view").innerHTML = `<div class="card empty"><strong>No games logged yet</strong>The logger fills this in as the schedule arrives.</div>`;
    setInterval(() => { if (!document.hidden) { state.record = state.ledgers = null; state.board = {}; load(); } }, 5 * 60 * 1000);
  } catch (e) { showError(e); }
})();
