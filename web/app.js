/* DraftDesk — client app.
 *
 * Everything runs from static JSON built by `python -m draftdesk build`:
 *   data/overview.json   coverage, league champion table, model report + weights
 *   data/teams/<id>.json one team's champion tendencies and players
 *
 * The draft room re-implements the Fearless rules and the value model in the
 * browser so a coach can draft against an opponent without a server round trip.
 */

const DATA_ROOT = "data";

const DRAFT_TEMPLATE = [
  ["blue", "ban"], ["red", "ban"], ["blue", "ban"], ["red", "ban"], ["blue", "ban"], ["red", "ban"],
  ["blue", "pick"], ["red", "pick"], ["red", "pick"], ["blue", "pick"], ["blue", "pick"], ["red", "pick"],
  ["red", "ban"], ["blue", "ban"], ["red", "ban"], ["blue", "ban"],
  ["red", "pick"], ["blue", "pick"], ["blue", "pick"], ["red", "pick"],
];

const pickSeq = new Set([7, 8, 9, 10, 11, 12, 17, 18, 19, 20]);

const state = {
  overview: null,
  teams: [],
  teamCache: new Map(),
  selectedTeamId: null,
  filters: { side: "all", patch: "all", minPicks: 1, sort: "threat", search: "" },
  draft: null,
};

/* ── small helpers ───────────────────────────────────────── */

const $ = (sel) => document.querySelector(sel);

function h(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "html") node.innerHTML = value;
    else if (key === "text") node.textContent = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "disabled") node.disabled = Boolean(value);
    else if (key === "title") node.title = value;
    else node.setAttribute(key, value);
  }
  for (const child of [].concat(children)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

const pct = (value, digits = 0) => (value === null || value === undefined || Number.isNaN(value)
  ? "—"
  : `${(value * 100).toFixed(digits)}%`);
const num = (value, digits = 0) => (value === null || value === undefined ? "—" : value.toFixed(digits));
const signed = (value, digits = 1) => `${value > 0 ? "+" : ""}${(value * 100).toFixed(digits)}`;
const sigmoid = (z) => 1 / (1 + Math.exp(-z));

function bar(value, max, warm = false) {
  const width = Math.max(0, Math.min(1, max ? value / max : 0)) * 100;
  return h("div", { class: `bar${warm ? " warm" : ""}`, role: "img", "aria-label": pct(max ? value / max : 0) }, [
    h("span", { style: `width:${width}%` }),
  ]);
}

async function fetchJson(path) {
  const response = await fetch(path, { cache: "no-cache" });
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

/* ── boot ────────────────────────────────────────────────── */

async function boot() {
  try {
    state.overview = await fetchJson(`${DATA_ROOT}/overview.json`);
  } catch (error) {
    document.body.insertBefore(h("p", { class: "empty-state", text: `Could not load data (${error.message}).` }), $("main"));
    return;
  }
  state.teams = [...state.overview.teams].sort((a, b) => b.games - a.games || a.name.localeCompare(b.name));
  renderChip();
  $("#teamSearch").addEventListener("input", renderTeamList);
  renderTeamList();
  initDraftRoom();
  renderEvidence();
  routeFromHash();
}

function renderChip() {
  const coverage = state.overview.coverage;
  $("#dataChip").textContent = `${coverage.games.toLocaleString()} drafts · ${coverage.series} series · ${coverage.teams} teams · GRID`;
  $("#dataChip").title = `${coverage.date_from.slice(0, 10)} → ${coverage.date_to.slice(0, 10)} · ${coverage.champions} champions · ${coverage.patches} patches`;
}

/* ── tabs ────────────────────────────────────────────────── */

function routeFromHash() {
  const target = (location.hash || "#scout").replace("#", "");
  const name = ["scout", "draft", "evidence"].includes(target) ? target : "scout";
  for (const view of document.querySelectorAll(".view")) view.hidden = view.id !== `view-${name}`;
  for (const tab of document.querySelectorAll(".tab")) tab.classList.toggle("is-active", tab.dataset.tab === name);
}

window.addEventListener("hashchange", routeFromHash);

/* ── scout ───────────────────────────────────────────────── */

function renderTeamList() {
  const list = $("#teamList");
  const query = ($("#teamSearch").value || "").trim().toLowerCase();
  const rows = state.teams.filter((team) => {
    if (!query) return true;
    return team.name.toLowerCase().includes(query)
      || team.events.some((event) => event.toLowerCase().includes(query));
  });
  $("#teamCount").textContent = `${rows.length}/${state.teams.length}`;
  list.replaceChildren(...rows.map((team) => h("button", {
    class: `team-row${team.id === state.selectedTeamId ? " is-active" : ""}`,
    role: "option",
    "aria-selected": team.id === state.selectedTeamId ? "true" : "false",
    onclick: () => selectTeam(team.id),
  }, [
    h("span", { class: "nm", text: team.name }),
    h("span", { class: "elo", text: num(team.elo, 0) }),
    h("span", { class: "sub", text: `${team.games} games · ${pct(team.win_rate)} WR` }),
  ])));
  if (!rows.length) list.append(h("p", { class: "muted", text: "No team matches that search." }));
}

async function selectTeam(teamId) {
  state.selectedTeamId = teamId;
  state.filters = { side: "all", patch: "all", minPicks: 1, sort: "threat", search: "" };
  renderTeamList();
  const main = $("#scoutMain");
  main.replaceChildren(h("p", { class: "empty-state", text: "Loading team…" }));
  try {
    if (!state.teamCache.has(teamId)) {
      state.teamCache.set(teamId, await fetchJson(`${DATA_ROOT}/teams/${teamId}.json`));
    }
    renderScout(state.teamCache.get(teamId));
  } catch (error) {
    main.replaceChildren(h("p", { class: "empty-state", text: `Could not load that team (${error.message}).` }));
  }
}

function championRows(team) {
  const { side, patch, minPicks, search } = state.filters;
  const rows = [];
  for (const row of team.champions) {
    let picks = row.picks;
    let wins = row.wins;
    let early = row.early_picks;
    let bansAgainst = row.bans_against;
    let ownBans = row.own_bans;
    if (patch !== "all") {
      const bucket = row.per_patch[patch] || [0, 0, 0, 0];
      picks = bucket[0]; wins = bucket[1]; ownBans = bucket[2] || 0; bansAgainst = bucket[3] || 0;
      early = 0;
    }
    if (side !== "all") {
      const sidePicks = side === "blue" ? row.blue_picks : row.red_picks;
      const sideWins = side === "blue" ? row.blue_wins : row.red_wins;
      const share = row.picks ? sidePicks / row.picks : 0;
      picks = patch === "all" ? sidePicks : Math.round(picks * share);
      wins = patch === "all" ? sideWins : Math.round(wins * share);
      bansAgainst = Math.round(bansAgainst * 0.5);
      early = Math.round(early * share);
    }
    if (picks < minPicks) continue;
    if (search && !row.champion.toLowerCase().includes(search.toLowerCase())) continue;
    rows.push({
      champion: row.champion,
      picks,
      wins,
      winRate: picks ? wins / picks : null,
      pickRate: picks / Math.max(1, team.games),
      bansAgainst,
      ownBans,
      presence: (picks + bansAgainst) / Math.max(1, team.games),
      threat: row.threat,
      early,
    });
  }
  rows.sort((a, b) => {
    switch (state.filters.sort) {
      case "picks": return b.picks - a.picks || b.threat - a.threat;
      case "bans": return b.bansAgainst - a.bansAgainst || b.picks - a.picks;
      case "win": return (b.winRate ?? -1) - (a.winRate ?? -1) || b.picks - a.picks;
      case "name": return a.champion.localeCompare(b.champion);
      default: return b.threat - a.threat || b.picks - a.picks;
    }
  });
  return rows;
}

function renderScout(team) {
  const main = $("#scoutMain");
  const index = state.overview.teams.find((t) => t.id === team.id) || {};
  const patches = [...new Set(team.champions.flatMap((row) => Object.keys(row.per_patch)))].sort();

  const hero = h("div", { class: "panel team-hero" }, [
    h("div", {}, [
      h("h2", { class: "hero-name", text: team.name }),
      h("p", { class: "hero-meta", text: `${team.series} series · ${team.games} games · ${team.wins}W-${team.losses}L${index.elo ? ` · Elo ${num(index.elo, 0)}` : ""}` }),
      h("p", { class: "hero-meta", text: (team.events ? Object.keys(team.events).slice(0, 4).join(" · ") : "") }),
    ]),
    h("div", { class: "stat-tile" }, [h("div", { class: "k", text: "Win rate" }), h("div", { class: "v", text: pct(team.win_rate) }), h("div", { class: "s", text: `${team.games} games` })]),
    h("div", { class: "stat-tile" }, [h("div", { class: "k", text: "Blue side" }), h("div", { class: "v", text: pct(team.blue.wins / Math.max(1, team.blue.games)) }), h("div", { class: "s", text: `${team.blue.games} games` })]),
    h("div", { class: "stat-tile" }, [h("div", { class: "k", text: "Red side" }), h("div", { class: "v", text: pct(team.red.wins / Math.max(1, team.red.games)) }), h("div", { class: "s", text: `${team.red.games} games` })]),
  ]);

  const base = championRows(team);
  const threats = base.slice(0, 6);
  const banMagnet = [...base].sort((a, b) => b.bansAgainst - a.bansAgainst).slice(0, 10);
  const earlyPicks = [...base].filter((r) => r.early >= 3).sort((a, b) => b.early - a.early);
  const bestWin = [...base].filter((r) => r.picks >= 8 && r.winRate !== null).sort((a, b) => b.winRate - a.winRate)[0];

  const insights = h("div", { class: "insight-grid" }, [
    threats[0] ? h("div", { class: "insight" }, [
      h("div", { class: "tag", text: "Priority threat" }),
      h("p", { html: `<strong>${threats[0].champion}</strong> is their highest-value comfort pick.` }),
      h("div", { class: "ev", text: `picked in ${pct(threats[0].pickRate)} of games · ${threats[0].picks} picks · ${pct(threats[0].winRate)} WR` }),
    ]) : null,
    banMagnet[0] ? h("div", { class: "insight" }, [
      h("div", { class: "tag", text: "Opponent ban magnet" }),
      h("p", { html: `Opponents remove <strong>${banMagnet[0].champion}</strong> from this team most often.` }),
      h("div", { class: "ev", text: `${banMagnet[0].bansAgainst} bans against · ${pct(banMagnet[0].presence)} presence` }),
    ]) : null,
    earlyPicks[0] ? h("div", { class: "insight" }, [
      h("div", { class: "tag", text: "First-rotation tell" }),
      h("p", { html: `<strong>${earlyPicks[0].champion}</strong> is their most common first-rotation pick.` }),
      h("div", { class: "ev", text: `${earlyPicks[0].early} of ${earlyPicks[0].picks} picks inside the first rotation` }),
    ]) : null,
    bestWin ? h("div", { class: "insight" }, [
      h("div", { class: "tag", text: "Best conversion" }),
      h("p", { html: `<strong>${bestWin.champion}</strong> is where their drafts convert best (8+ picks).` }),
      h("div", { class: "ev", text: `${pct(bestWin.winRate)} WR over ${bestWin.picks} picks` }),
    ]) : null,
  ]);

  const selectField = (label, options, current, onChange) => {
    const select = h("select", { onchange: (event) => onChange(event.target.value) },
      options.map(([value, text]) => h("option", { value, text })));
    select.value = current;
    return h("label", { class: "field" }, [h("span", { text: label }), select]);
  };

  const filters = h("div", { class: "filters" }, [
    selectField("Side", [["all", "Both sides"], ["blue", "Blue"], ["red", "Red"]], state.filters.side, (value) => {
      state.filters.side = value; updateTable();
    }),
    selectField("Patch", [["all", "All patches"], ...patches.map((patch) => [patch, patch])], state.filters.patch, (value) => {
      state.filters.patch = value; updateTable();
    }),
    selectField("Min picks", [["1", "1+"], ["3", "3+"], ["5", "5+"], ["8", "8+"]], String(state.filters.minPicks), (value) => {
      state.filters.minPicks = Number(value); updateTable();
    }),
    selectField("Sort", [["threat", "Threat"], ["picks", "Picks"], ["bans", "Bans against"], ["win", "Win rate"], ["name", "Name"]], state.filters.sort, (value) => {
      state.filters.sort = value; updateTable();
    }),
    h("input", {
      class: "search", id: "champFilter", type: "search", placeholder: "Filter champion…",
      value: state.filters.search, style: "max-width:200px;margin:0",
      oninput: (event) => { state.filters.search = event.target.value; updateTable(); event.target.focus(); },
    }),
    h("span", { class: "muted", id: "tableCount" }),
  ]);

  const tableHost = h("div", { id: "tableHost" });

  function updateTable() {
    const rows = championRows(team);
    $("#tableCount").textContent = `${rows.length} champions · samples from ${team.games} games`;
    tableHost.replaceChildren(h("div", { class: "table-wrap" }, [
      h("table", { class: "grid" }, [
        h("thead", {}, [h("tr", {}, [
          h("th", { text: "Champion" }),
          h("th", { class: "num", text: "Picks" }),
          h("th", { text: "Pick rate" }),
          h("th", { class: "num", text: "WR" }),
          h("th", { class: "num", text: "Bans vs" }),
          h("th", { class: "num", text: "Threat" }),
        ])]),
        h("tbody", {}, rows.slice(0, 80).map((row) => h("tr", {}, [
          h("td", {}, [h("strong", { text: row.champion })]),
          h("td", { class: "num", text: String(row.picks) }),
          h("td", {}, [bar(row.pickRate, 1)]),
          h("td", { class: "num", text: row.winRate === null ? "—" : pct(row.winRate) }),
          h("td", { class: "num", text: String(row.bansAgainst) }),
          h("td", { class: "num", text: num(row.threat, 2) }),
        ]))),
      ]),
    ]));
  }

  const banChips = h("div", { class: "tagline" }, banMagnet.map((row) => h("span", { class: "chip hot" }, [
    h("b", { text: row.champion }), `${row.bansAgainst} bans`,
  ])));

  const players = h("div", { class: "players" }, (team.players || []).slice(0, 6).map((player) => h("div", { class: "player" }, [
    h("div", { class: "pn", text: player.name }),
    h("div", { class: "pool", html: player.champions.map((champ) => `<span>${champ.c}</span> ${champ.n}`).join(" · ") }),
  ])));

  main.replaceChildren(
    hero,
    insights,
    h("div", { class: "split-2" }, [
      h("div", { class: "panel" }, [
        h("div", { class: "panel-head" }, [h("h2", { text: "Threat board" }), h("span", { class: "muted", text: "comfort × conversion" })]),
        filters,
        tableHost,
      ]),
      h("div", {}, [
        h("div", { class: "panel", style: "margin-bottom:16px" }, [
          h("div", { class: "panel-head" }, [h("h2", { text: "Bans they draw" })]),
          banChips,
        ]),
        h("div", { class: "panel" }, [
          h("div", { class: "panel-head" }, [h("h2", { text: "Lineup pools" }), h("span", { class: "muted", text: "champion · games" })]),
          players,
        ]),
      ]),
    ]),
  );
  updateTable();
}

/* ── draft room ──────────────────────────────────────────── */

function initDraftRoom() {
  const ourSelect = $("#ourTeam");
  const oppSelect = $("#oppTeam");
  const options = state.teams.map((team) => h("option", { value: team.id, text: team.name }));
  ourSelect.replaceChildren(...options.map((node) => node.cloneNode(true)));
  oppSelect.replaceChildren(...options.map((node) => node.cloneNode(true)));

  const cloud9 = state.teams.find((team) => team.name.toLowerCase().includes("cloud9")) || state.teams[0];
  ourSelect.value = cloud9.id;
  const opponent = state.teams.find((team) => team.id !== cloud9.id && team.games > 20) || state.teams[1];
  oppSelect.value = opponent.id;

  const gameSelect = $("#gameNumber");
  gameSelect.replaceChildren(...[1, 2, 3, 4, 5].map((value) => h("option", { value: String(value), text: `Game ${value}` })));

  state.draft = {
    ourTeamId: cloud9.id,
    oppTeamId: opponent.id,
    ourSide: "blue",
    format: 5,
    game: 1,
    fearless: true,
    steps: [],
    log: [],
  };

  for (const id of ["#ourTeam", "#oppTeam", "#seriesFormat", "#gameNumber", "#ourSide", "#fearlessToggle"]) {
    $(id).addEventListener("change", () => {
      state.draft.ourTeamId = ourSelect.value;
      state.draft.oppTeamId = oppSelect.value;
      state.draft.ourSide = $("#ourSide").value;
      state.draft.format = Number($("#seriesFormat").value);
      state.draft.game = Number(gameSelect.value);
      state.draft.fearless = $("#fearlessToggle").checked;
      resetSteps();
      renderDraft();
    });
  }
  $("#resetDraft").addEventListener("click", () => { state.draft.log = []; state.draft.game = 1; gameSelect.value = "1"; resetSteps(); renderDraft(); });
  $("#endGame").addEventListener("click", endGame);
  $("#autoOpponent").addEventListener("click", autoDraftOpponent);
  $("#champSearch").addEventListener("input", renderChampionGrid);
  $("#hideUnplayed").addEventListener("change", renderChampionGrid);

  resetSteps();
  renderDraft();
}

function resetSteps() {
  const draft = state.draft;
  draft.steps = DRAFT_TEMPLATE.map(([side, action], index) => ({
    seq: index + 1,
    side,
    action,
    teamId: side === draft.ourSide ? draft.ourTeamId : draft.oppTeamId,
    champion: null,
  }));
}

function burnedChampions() {
  const draft = state.draft;
  const burned = new Set();
  if (!draft.fearless) return burned;
  for (const game of draft.log) {
    for (const champion of [...game.ourPicks, ...game.theirPicks]) burned.add(champion);
  }
  return burned;
}

function championUniverse() {
  return state.overview.league.champions.map((row) => row.c);
}

function legalChampions() {
  const draft = state.draft;
  const used = new Set(burnedChampions());
  for (const step of draft.steps) if (step.champion) used.add(step.champion);
  return championUniverse().filter((champion) => !used.has(champion));
}

function currentStep() {
  return state.draft.steps.find((step) => !step.champion) || null;
}

function teamById(id) {
  return state.teams.find((team) => team.id === id);
}

async function teamData(id) {
  if (!state.teamCache.has(id)) {
    state.teamCache.set(id, await fetchJson(`${DATA_ROOT}/teams/${id}.json`));
  }
  return state.teamCache.get(id);
}

function comfortMap(team) {
  const map = new Map();
  for (const row of team.champions) map.set(row.champion, row.comfort ?? 0);
  return map;
}

function threatMap(team) {
  const map = new Map();
  for (const row of team.champions) map.set(row.champion, row.threat ?? 0);
  return map;
}

function weightMap() {
  if (state._weights) return state._weights;
  const map = new Map();
  for (const row of state.overview.model.coefficients.champions) map.set(row.c, row.w);
  state._weights = map;
  return map;
}

function choiceDistribution(comfort, available, temperature = 0.35) {
  const scores = new Map();
  let min = Infinity;
  for (const champion of available) {
    const value = Math.max(comfort.get(champion) ?? 0, 0);
    const scaled = Math.pow(value, 1 / temperature);
    scores.set(champion, scaled);
    if (scaled < min) min = scaled;
  }
  const floor = Number.isFinite(min) ? min * 0.05 : 0;
  let total = 0;
  for (const value of scores.values()) total += value + floor;
  const out = new Map();
  if (total <= 0) {
    for (const champion of available) out.set(champion, 1 / Math.max(1, available.length));
    return out;
  }
  for (const [champion, value] of scores) out.set(champion, (value + floor) / total);
  return out;
}

function expectedPicks(distribution, weights) {
  let total = 0;
  for (const [champion, probability] of distribution) {
    total += probability * (weights.get(champion) ?? 0);
  }
  return total;
}

function baseProbability(ourElo, theirElo) {
  const model = state.overview.model.coefficients;
  return sigmoid(model.intercept + model.form_slope * ((ourElo - theirElo) / 400));
}

function draftProbability(ourPicks, theirPicks, ourElo, theirElo) {
  const weights = weightMap();
  const model = state.overview.model.coefficients;
  let score = model.intercept + model.form_slope * ((ourElo - theirElo) / 400);
  for (const champion of ourPicks) score += weights.get(champion) ?? 0;
  for (const champion of theirPicks) score -= weights.get(champion) ?? 0;
  return sigmoid(score);
}

async function renderDraft() {
  const draft = state.draft;
  const ourTeam = teamById(draft.ourTeamId);
  const theirTeam = teamById(draft.oppTeamId);
  if (!ourTeam || !theirTeam) return;

  const ourData = await teamData(draft.ourTeamId);
  const theirData = await teamData(draft.oppTeamId);

  const ourPicks = draft.steps.filter((s) => s.action === "pick" && s.teamId === draft.ourTeamId && s.champion).map((s) => s.champion);
  const theirPicks = draft.steps.filter((s) => s.action === "pick" && s.teamId === draft.oppTeamId && s.champion).map((s) => s.champion);

  $("#usSide").replaceChildren(
    h("span", { text: ourTeam.name }),
    h("span", { class: `badge ${draft.ourSide}`, text: draft.ourSide.toUpperCase() }),
  );
  $("#themSide").replaceChildren(
    h("span", { text: theirTeam.name }),
    h("span", { class: `badge ${draft.ourSide === "blue" ? "red" : "blue"}`, text: (draft.ourSide === "blue" ? "RED" : "BLUE") }),
  );

  const step = currentStep();
  const done = draft.steps.filter((s) => s.champion).length;
  $("#draftProgress").style.width = `${(done / 20) * 100}%`;
  $("#draftStepText").textContent = step
    ? `Step ${step.seq}/20 · ${step.action === "ban" ? "ban phase" : "pick phase"} · ${draft.game}.${step.seq}`
    : "Draft complete — end the game to burn these champions.";

  if (step) {
    const owner = step.teamId === draft.ourTeamId ? "Your" : `${theirTeam.name}`;
    $("#turnLabel").textContent = `${owner} ${step.action} · ${step.side.toUpperCase()}`;
  } else {
    $("#turnLabel").textContent = "Draft complete";
  }

  $("#usCol").replaceChildren(renderColumn(draft.ourTeamId, ourData));
  $("#themCol").replaceChildren(renderColumn(draft.oppTeamId, theirData));
  renderChampionGrid();

  const ourElo = ourTeam.elo ?? 1500;
  const theirElo = theirTeam.elo ?? 1500;
  const base = baseProbability(ourElo, theirElo);
  const current = draftProbability(ourPicks, theirPicks, ourElo, theirElo);
  const swing = current - base;
  $("#winFill").style.width = `${current * 100}%`;
  $("#winText").textContent = `${pct(current, 1)} win probability`;
  $("#winSource").textContent = `${ourTeam.name} vs ${theirTeam.name}`;
  $("#winBreakdown").replaceChildren(
    h("div", {}, [h("span", { text: "Before draft (team form)" }), h("b", { text: pct(base, 1) })]),
    h("div", {}, [h("span", { text: "Draft swing" }), h("b", { text: `${signed(swing)} pts` })]),
    h("div", {}, [h("span", { text: "Picks on the board" }), h("b", { text: `${ourPicks.length} vs ${theirPicks.length}` })]),
    h("div", {}, [h("span", { text: "Model holdout AUC" }), h("b", { text: num(state.overview.model.combined.auc, 3) })]),
  );

  renderRecommendations(step, ourData, theirData, ourPicks, theirPicks, base);
  renderFearlessPanel(ourData, theirData);
  renderSeriesLog();
}

function renderColumn(teamId, team) {
  const draft = state.draft;
  const step = currentStep();
  const isUs = teamId === draft.ourTeamId;
  const bans = draft.steps.filter((s) => s.teamId === teamId && s.action === "ban");
  const picks = draft.steps.filter((s) => s.teamId === teamId && s.action === "pick");

  const slotList = (items, action) => h("div", { class: "slots" }, items.map((item) => {
    const active = step && step.seq === item.seq;
    return h("div", { class: `slot${item.champion ? " filled" : ""}${action === "ban" ? " banned" : ""}${active ? " current" : ""}` }, [
      h("span", { class: "idx", text: String(item.seq) }),
      h("span", { class: "nm", text: item.champion || (active ? (isUs ? "your turn" : "their turn") : "—") }),
      h("span", { class: "threat", text: item.champion ? "" : "" }),
    ]);
  }));

  return h("div", { class: "draft-col" }, [
    h("div", { class: "slotgroup" }, [h("h3", { text: `Bans (${bans.filter((b) => b.champion).length}/5)` }), slotList(bans, "ban")]),
    h("div", { class: "slotgroup" }, [h("h3", { text: `Picks (${picks.filter((p) => p.champion).length}/5)` }), slotList(picks, "pick")]),
  ]);
}

function renderChampionGrid() {
  const grid = $("#champGrid");
  if (!grid) return;
  const legal = new Set(legalChampions());
  const step = currentStep();
  const query = ($("#champSearch").value || "").trim().toLowerCase();
  const onlyPlayed = $("#hideUnplayed").checked;

  const footer = state.overview.league.champions;
  const played = new Set();
  if (onlyPlayed) {
    const ours = state.teamCache.get(state.draft.ourTeamId);
    const theirs = state.teamCache.get(state.draft.oppTeamId);
    for (const team of [ours, theirs]) {
      if (!team) continue;
      for (const row of team.champions) if (row.picks > 0) played.add(row.champion);
    }
  }

  const rows = footer
    .filter((row) => legal.has(row.c))
    .filter((row) => !onlyPlayed || played.has(row.c))
    .filter((row) => !query || row.c.toLowerCase().includes(query))
    .sort((a, b) => b.p - a.p);

  grid.replaceChildren(...rows.map((row) => h("button", {
    class: "champ",
    disabled: !step,
    title: `${row.c} · ${row.p} picks · ${pct(row.wr)} WR · ${row.b} bans`,
    onclick: () => placeChampion(row.c),
  }, [h("span", { text: row.c }), h("span", { class: "cw", text: `${pct(row.wr)} WR · ${row.p}p` })])));

  if (!rows.length) grid.append(h("p", { class: "muted", text: "No legal champion matches." }));
}

async function placeChampion(champion) {
  const step = currentStep();
  if (!step) return;
  step.champion = champion;
  await renderDraft();
}

async function autoDraftOpponent() {
  const draft = state.draft;
  const theirData = await teamData(draft.oppTeamId);
  const comfort = comfortMap(theirData);
  let guard = 0;
  let step = currentStep();
  while (step && step.teamId === draft.oppTeamId && guard < 20) {
    const available = legalChampions();
    const distribution = choiceDistribution(comfort, available);
    // sample from the distribution so the auto draft is a plausible opponent, not always the same pick
    let roll = Math.random();
    let choice = available[0];
    for (const [champion, probability] of distribution) {
      roll -= probability;
      if (roll <= 0) { choice = champion; break; }
    }
    step.champion = choice;
    guard += 1;
    step = currentStep();
  }
  await renderDraft();
}

function endGame() {
  const draft = state.draft;
  const ourPicks = draft.steps.filter((s) => s.action === "pick" && s.teamId === draft.ourTeamId && s.champion).map((s) => s.champion);
  const theirPicks = draft.steps.filter((s) => s.action === "pick" && s.teamId === draft.oppTeamId && s.champion).map((s) => s.champion);
  if (ourPicks.length || theirPicks.length) {
    draft.log.push({ game: draft.game, ourPicks, theirPicks, side: draft.ourSide });
  }
  draft.game = Math.min(draft.format, draft.game + 1);
  draft.ourSide = draft.ourSide === "blue" ? "red" : "blue";
  $("#gameNumber").value = String(draft.game);
  $("#ourSide").value = draft.ourSide;
  resetSteps();
  renderDraft();
}

async function renderRecommendations(step, ourData, theirData, ourPicks, theirPicks, base) {
  const list = $("#recList");
  const title = $("#recTitle");
  const hint = $("#recHint");
  list.replaceChildren();
  if (!step) {
    title.textContent = "Draft complete";
    hint.textContent = "";
    list.append(h("li", { class: "muted", text: "End the game to record it and burn these champions for Fearless." }));
    return;
  }

  const available = legalChampions();
  const weights = weightMap();
  const ourComfort = comfortMap(ourData);
  const theirComfort = comfortMap(theirData);
  const ourTeam = teamById(state.draft.ourTeamId);
  const theirTeam = teamById(state.draft.oppTeamId);
  const ours = step.teamId === state.draft.ourTeamId;

  $("#winSource").textContent = `${ourTeam.name} vs ${theirTeam.name}`;

  if (!ours) {
    title.textContent = step.action === "ban" ? "Their ban priorities" : "Their likely picks";
    hint.textContent = `${theirTeam.name} · auto-draft fills these`;
    const source = step.action === "ban"
      ? new Map(theirData.champions.map((row) => [row.champion, row.own_bans]))
      : theirComfort;
    const distribution = choiceDistribution(source, available);
    const ranked = [...distribution.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5);
    list.append(...ranked.map(([champion, probability], index) => h("li", { class: "rec", onclick: () => placeChampion(champion) }, [
      h("span", { class: "rank", text: String(index + 1) }),
      h("span", {}, [h("div", { class: "nm", text: champion }), h("div", { class: "why", text: step.action === "ban" ? `${theirData.champions.find((r) => r.champion === champion)?.own_bans ?? 0} bans by them` : `${pct(probability)} chance next pick` })]),
      h("span", { class: "delta", text: pct(probability) }),
    ])));
    return;
  }

  if (step.action === "ban") {
    title.textContent = "Ban targets";
    hint.textContent = "value removed from their pool";
    const distribution = choiceDistribution(theirComfort, available);
    const valueBefore = expectedPicks(distribution, weights);
    const rows = [];
    for (const champion of available) {
      const without = choiceDistribution(theirComfort, available.filter((c) => c !== champion));
      const drop = valueBefore - expectedPicks(without, weights);
      const replacement = [...without.entries()].sort((a, b) => b[1] - a[1])[0];
      rows.push({ champion, drop, pickProbability: distribution.get(champion) ?? 0, replacement });
    }
    rows.sort((a, b) => b.drop - a.drop);
    const probability = draftProbability(ourPicks, theirPicks, ourTeam.elo ?? 1500, theirTeam.elo ?? 1500);
    list.append(...rows.slice(0, 6).map((row, index) => h("li", { class: "rec", onclick: () => placeChampion(row.champion) }, [
      h("span", { class: "rank", text: String(index + 1) }),
      h("span", {}, [
        h("div", { class: "nm", text: row.champion }),
        h("div", { class: "why", text: `they take it ${pct(row.pickProbability)} → ${row.replacement ? row.replacement[0] : "—"} (${pct(row.replacement ? row.replacement[1] : 0)})` }),
      ]),
      h("span", { class: "delta", text: `${signed((probability * (1 - probability) * row.drop * 5))} pts` }),
    ])));
    return;
  }

  title.textContent = "Best available picks";
  hint.textContent = "our comfort × model value";
  const ourThreat = new Map(ourData.champions.map((row) => [row.champion, (row.comfort ?? 0) * (1 + 2 * (row.edge ?? 0))]));
  const distribution = choiceDistribution(ourThreat, available);
  const rows = [...distribution.entries()]
    .map(([champion, probability]) => ({ champion, probability, value: weights.get(champion) ?? 0 }))
    .sort((a, b) => b.probability * Math.max(b.value, 0.001) - a.probability * Math.max(a.value, 0.001))
    .slice(0, 6);
  list.append(...rows.map((row, index) => h("li", { class: "rec", onclick: () => placeChampion(row.champion) }, [
    h("span", { class: "rank", text: String(index + 1) }),
    h("span", {}, [h("div", { class: "nm", text: row.champion }), h("div", { class: "why", text: `our comfort ${pct(row.probability)} · model value ${num(row.value, 2)}` })]),
    h("span", { class: "delta", text: num(row.value, 2) }),
  ])));
}

async function renderFearlessPanel(ourData, theirData) {
  const panel = $("#fearlessPanel");
  const draft = state.draft;
  const burned = burnedChampions();
  $("#poolHint").textContent = draft.fearless ? `${burned.size} burned in ${draft.log.length} games` : "off";

  if (!draft.fearless) {
    panel.replaceChildren(h("p", { class: "muted", text: "Fearless Draft is off: every game starts from the full pool." }));
    return;
  }

  const remaining = (team) => {
    let before = 0;
    let after = 0;
    for (const row of team.champions) {
      const comfort = row.comfort ?? 0;
      before += comfort;
      if (!burned.has(row.champion)) after += comfort;
    }
    return before ? after / before : 1;
  };

  const topBurn = (team) => team.champions
    .filter((row) => burned.has(row.champion))
    .sort((a, b) => (b.threat ?? 0) - (a.threat ?? 0))
    .slice(0, 8)
    .map((row) => row.champion);

  const rows = [
    h("div", { class: "row" }, [
      h("div", { class: "lbl", text: `${teamById(draft.ourTeamId).name} comfort left` }),
      h("div", {}, `${pct(remaining(ourData), 0)} of full-pool comfort · ${pct(1 - remaining(ourData), 0)} burned`),
    ]),
    h("div", { class: "row" }, [
      h("div", { class: "lbl", text: `${teamById(draft.oppTeamId).name} comfort left` }),
      h("div", { text: `${pct(remaining(theirData), 0)} of full-pool comfort · ${pct(1 - remaining(theirData), 0)} burned` }),
    ]),
  ];

  if (burned.size) {
    rows.push(h("div", { class: "row" }, [
      h("div", { class: "lbl", text: "Their best burned" }),
      h("div", { class: "burned" }, topBurn(theirData).map((champion) => h("span", { text: champion }))),
    ]));
  } else {
    rows.push(h("p", { class: "muted", text: "Game 1: nothing burned yet. Record a game to see the pool shrink." }));
  }
  panel.replaceChildren(...rows);
}

function renderSeriesLog() {
  const log = $("#seriesLog");
  const draft = state.draft;
  if (!draft.log.length) {
    log.replaceChildren(h("p", { class: "muted", text: "No games recorded yet." }));
    return;
  }
  log.replaceChildren(...draft.log.map((game) => h("div", { class: "g" }, [
    h("b", { text: `Game ${game.game} · ${game.side.toUpperCase()}` }),
    h("p", { text: `us: ${game.ourPicks.join(", ") || "—"}` }),
    h("p", { text: `them: ${game.theirPicks.join(", ") || "—"}` }),
  ])));
}

/* ── evidence ────────────────────────────────────────────── */

function renderEvidence() {
  const data = state.overview;
  const report = data.model;
  const coverage = data.coverage;
  const rolling = data.rolling;

  const metric = (key, value, sub, tone = "") => h("div", { class: `metric ${tone}` }, [
    h("div", { class: "k", text: key }),
    h("div", { class: "v", text: value }),
    h("div", { class: "s", text: sub }),
  ]);

  const header = h("div", { class: "ev-grid" }, [
    metric("Games modelled", coverage.games.toLocaleString(), `${coverage.series} series · ${coverage.teams} teams`),
    metric("Draft actions parsed", coverage.draft_actions.toLocaleString(), "picks and bans, GRID event feeds"),
    metric("Season holdout AUC", num(report.combined.auc, 3), `form only ${num(report.form_only.auc, 3)} · draft only ${num(report.draft_only.auc, 3)}`, "accent"),
    metric("Draft's added AUC", `+${num(report.draft_gain_auc, 3)}`, `over ${report.split.test_n} held-out games`, "warm"),
  ]);

  const rollingCards = h("div", { class: "ev-grid", style: "margin-top:14px" }, [
    metric("Pick shortlist top-3", pct(rolling.pick_rates["3"], 1), `${rolling.games.toLocaleString()} team-games · ${rolling.window}-game window`),
    metric("Pick shortlist top-5", pct(rolling.pick_rates["5"], 1), "an actual pick inside the five"),
    metric("Ban prediction top-3", pct(rolling.ban_rates["3"], 1), "opponent really spent a ban", "accent"),
    metric("Ban prediction top-5", pct(rolling.ban_rates["5"], 1), "champions they remove from you"),
  ]);

  const modelTable = h("table", { class: "grid" }, [
    h("thead", {}, [h("tr", {}, ["Fit", "AUC", "Log loss", "Accuracy", "Baseline"].map((label) => h("th", { text: label })))]),
    h("tbody", {}, [
      ["Team form only", report.form_only],
      ["Draft only", report.draft_only],
      ["Form + draft", report.combined],
    ].map(([label, row]) => h("tr", {}, [
      h("td", {}, [h("strong", { text: label })]),
      h("td", { class: "num", text: num(row.auc, 3) }),
      h("td", { class: "num", text: num(row.log_loss, 3) }),
      h("td", { class: "num", text: pct(row.accuracy, 1) }),
      h("td", { class: "num", text: row.baseline_accuracy ? pct(row.baseline_accuracy, 1) : "—" }),
    ]))),
  ]);

  const calib = h("div", { class: "calib" }, report.combined.calibration.map((bucket) => h("div", { class: "col" }, [
    h("div", { class: "pair" }, [
      h("div", { class: "b pred", style: `height:${Math.max(2, bucket.predicted * 110)}px`, title: `predicted ${pct(bucket.predicted)}` }),
      h("div", { class: "b act", style: `height:${Math.max(2, bucket.actual * 110)}px`, title: `actual ${pct(bucket.actual)}` }),
    ]),
    h("div", { class: "lab", text: `${bucket.range[0].toFixed(1)}-${bucket.range[1].toFixed(1)} (${bucket.n})` }),
  ])));

  const pools = data.series_pools;
  const doc = h("div", { class: "doc" }, [
    h("h2", { text: "How DraftDesk works" }),
    h("p", { text: "DraftDesk turns the GRID event feed into three coach-facing answers: what an opponent actually drafts, what a Fearless series will take away from both teams, and what a given draft is worth in win probability. Nothing here is a chat prompt: every view is a chart or a table with the sample size attached." }),
    h("h3", { text: "1. Scouting from real drafts" }),
    h("p", { text: "For every team the pipeline counts picks, bans they draw, bans they spend, first-rotation picks, side splits and per-patch splits. Rates are shrunk toward the league average with a prior worth six team-games, so a 2-pick sample never outranks a 30-pick one. The threat score is comfort × (1 + 2 × edge), where edge is the team's win-rate delta on that champion shrunk with a prior of eight picks." }),
    h("h3", { text: "2. Fearless pool planning" }),
    h("p", { text: `In the ${pools.series} best-of-three-or-more series in the drop, the average number of champions burned by game four or later is ${pools.mean_burned} (max ${pools.max_burned}). The Draft Room keeps that bookkeeping for you: it knows the legal pool, shows how much comfort each side has left, and projects which comfort picks die first if both teams draft to their habits.` }),
    h("h3", { text: "3. Draft value and ban impact" }),
    h("p", { text: "Two models are fitted together: a chronological Elo for team form, and one L2-regularised weight per champion for the draft. Team form carries most of the signal (" + num(report.form_only.auc, 3) + " AUC); champions alone barely beat chance forward in time (" + num(report.draft_only.auc, 3) + ") because champion value moves with every patch; together they reach " + num(report.combined.auc, 3) + ". That is why the ban board ranks on opponent tendency instead of pretending champion weights are certainty, and why every recommendation shows how much of the opponent's pool it removes." }),
    h("h3", { text: "4. What the numbers do not say" }),
    h("ul", {}, [
      h("li", { text: "No player-level skill term: a lineup change inside a series is invisible to the model." }),
      h("li", { text: "Champion weights are fitted across all patches; the patch filter on the scout view is the honest way to read a specific patch." }),
      h("li", { text: "Ban impact is an expectation over the opponent's habits, not a causal claim. It answers “what do they lose”, not “what will happen”." }),
      h("li", { text: "The GRID drop is licensed for this hackathon only, so the site ships aggregates and coefficients, never match rows or raw events." }),
    ]),
    h("h3", { text: "Data coverage" }),
    h("p", { text: `${coverage.date_from.slice(0, 10)} → ${coverage.date_to.slice(0, 10)} · ${coverage.series} series · ${coverage.games} games with a complete 10-pick/10-ban draft · ${coverage.champions} champions · ${coverage.patches} patches · blue side wins ${pct(coverage.blue_win_rate, 1)}.` }),
    h("p", { text: coverage.events.slice(0, 8).map((event) => `${event.name} (${event.games})`).join(" · ") }),
    h("h3", { text: "Reproduce it" }),
    h("pre", {}, [
      h("code", { text: "git clone https://github.com/kim006z/draftdesk && cd draftdesk\ngit clone --filter=blob:none --sparse https://github.com/cloud9esports/stl-hackathon-2026-grid-starter\ncd stl-hackathon-2026-grid-starter && git sparse-checkout set lol meta && cd ..\npython3 -m draftdesk build --data-dir ../stl-hackathon-2026-grid-starter\npython3 -m http.server 8000 --directory web" }),
    ]),
  ]);

  $("#evidenceBody").replaceChildren(
    header,
    rollingCards,
    h("div", { class: "split-2", style: "margin-top:16px" }, [
      h("div", { class: "panel" }, [
        h("div", { class: "panel-head" }, [h("h2", { text: "Forward validation" }), h("span", { class: "muted", text: `${report.split.train_n} train → ${report.split.test_n} test` })]),
        modelTable,
        h("p", { class: "muted", style: "margin-top:10px", text: `Train: ${report.split.train_n.toLocaleString()} games to ${report.split.train_until.slice(0, 10)} · test: the ${report.split.test_n} games after it.` }),
      ]),
      h("div", { class: "panel" }, [
        h("div", { class: "panel-head" }, [h("h2", { text: "Calibration" }), h("span", { class: "muted", text: "predicted vs actual" })]),
        calib,
        h("p", { class: "muted", style: "margin-top:8px", text: "Bars are win-probability buckets on the held-out games; a well-calibrated model keeps the two bars level." }),
      ]),
    ]),
    h("div", { class: "panel", style: "margin-top:16px" }, doc),
  );
}

boot();
