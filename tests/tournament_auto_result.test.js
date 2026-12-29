const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "..", "apps-script", "Tournament.gs"), "utf8");
const A = "a".repeat(24), B = "b".repeat(24), C = "c".repeat(24);

function sheet(name, headers, rows) {
  const values = [headers, ...rows.map((row) => headers.map((header) => row[header] ?? ""))];
  return {
    values, headers, getName: () => name, getLastRow: () => values.length, getLastColumn: () => headers.length,
    appendRow: (row) => values.push([...row]),
    row: (index) => Object.fromEntries(headers.map((header, i) => [header, values[index][i]])),
    getRange: (row, col, numRows = 1, numCols = 1) => ({
      getValues: () => values.slice(row - 1, row - 1 + numRows).map((line) => line.slice(col - 1, col - 1 + numCols)),
      getDisplayValues: () => values.slice(row - 1, row - 1 + numRows).map((line) => line.slice(col - 1, col - 1 + numCols).map(String)),
      setValue: (value) => { values[row - 1][col - 1] = value; }, setNumberFormat: () => {},
    }),
  };
}

function load(match = {}) {
  const context = vm.createContext({console});
  vm.runInContext(source, context);
  const H = vm.runInContext("TOURNAMENT", context), duels = {}, calls = {guest: 0, duel: 0}, store = {};
  const sheets = {
    [H.SHEETS.PLAYERS]: sheet(H.SHEETS.PLAYERS, H.HEADERS.PLAYERS, [["BURG·Y", A], ["Bas", B], ["Cor", C]].map(([Player, id]) => ({Player, "GeoGuessr User ID": id, "Discord User ID": {Bas: "222222", Cor: "333333"}[Player] || "111111", Discord: Player, "Tournament ID": "cup"}))),
    [H.SHEETS.MATCHES]: sheet(H.SHEETS.MATCHES, H.HEADERS.MATCHES, [
      {"Match ID": "cup-R1-M1", "Player 1": "BURG·Y", "Player 2": "Bas", "Best Of": 3, Status: "Live", "Series Score": "0-0", "Party URL": "x", "Next Match ID": "cup-R2-M1", "Next Slot": 2, "Tournament ID": "cup", ...match},
      {"Match ID": "cup-R2-M1", "Player 1": "Cor", "Player 2": "TBD", "Best Of": 3, Status: "Waiting for opponent", "Tournament ID": "cup"},
    ]),
    [H.SHEETS.GAMES]: sheet(H.SHEETS.GAMES, H.HEADERS.GAMES, []), [H.SHEETS.LOG]: sheet(H.SHEETS.LOG, H.HEADERS.LOG, []),
  };
  context.SpreadsheetApp = {getActiveSpreadsheet: () => ({getSheetByName: (name) => sheets[name]}), flush: () => {}};
  context.tournamentActiveId_ = () => "cup";
  context.tournamentActive_ = () => ({"Tournament ID": "cup", "Public Spreadsheet ID": "", "Start At": "2026-12-27T12:00:00Z"});
  context.tournamentTryTiebreaks_ = () => {};
  context.tournamentIsHidden_ = () => Boolean(context.hidden);
  context.PropertiesService = {getScriptProperties: () => ({getProperty: (key) => store[key] ?? null, setProperty: (key, value) => { store[key] = value; }})};
  const reply = (code, body, headers = {}) => ({getResponseCode: () => code, getContentText: () => JSON.stringify(body), getAllHeaders: () => headers});
  context.UrlFetchApp = {fetch: (url, options) => {
    if (url.endsWith("/guest-users")) { calls.guest++; return reply(200, {}, {"Set-Cookie": ["x=1; path=/", "_geoguessr_guest=guest" + calls.guest + "; path=/; HttpOnly"]}); }
    calls.duel++;
    if (context.expired && options.headers.Cookie.endsWith(context.expired)) return reply(401, {});
    const duel = duels[url.split("/").pop()];
    return duel ? reply(200, duel) : reply(500, {});
  }};
  let next = 0;
  const duel = (winner, extra = {}) => {
    const id = (++next).toString(16).padStart(24, "0"), players = extra.players || [A, B], mode = extra.mode || "Moving";
    // Team order differs from the sheet on purpose.
    duels[id] = {status: extra.status || "Finished", currentRoundNumber: 3, rounds: [{startTime: extra.start || "2026-12-27T12:1" + next + ":00Z"}],
      teams: [...players].reverse().map((p) => ({id: "t" + p, health: p === winner ? 4000 : 0, players: [{playerId: p, guesses: [{score: 5000}, {score: 4000}]}]})),
      options: {movementOptions: {forbidMoving: mode !== "Moving", forbidZooming: mode === "NMPZ", forbidRotating: mode === "NMPZ"}},
      result: {isDraw: !winner, winningTeamId: winner ? "t" + winner : null}};
    return "https://www.geoguessr.com/duels/" + id + "/summary?round=1";
  };
  const submit = (url) => context.tournamentHandleAction_({action: "result", match_id: "cup-R1-M1", discord_user_id: "222222", url});
  return {context, H, duels, calls, duel, submit, games: sheets[H.SHEETS.GAMES], matches: sheets[H.SHEETS.MATCHES], log: sheets[H.SHEETS.LOG]};
}

test("a submitted link is read at once: 1-0, then the winner moves on", () => {
  const t = load();
  assert.equal(t.submit(t.duel(A)).series_score, "1-0");
  assert.equal(t.matches.row(1).Status, "Live");
  assert.deepEqual([t.games.row(1)["Player 1 Score"], t.games.row(1)["Player 2 Score"], t.games.row(1).Winner, t.games.row(1).Status], [4000, 0, "BURG·Y", "Confirmed (automatic)"]);
  const done = t.submit(t.duel(A, {mode: "NM"}));
  assert.deepEqual([done.status, done.series_score, done.winner], ["Complete", "2-0", "BURG·Y"]);
  assert.equal(t.games.row(2).Mode, "No Move");
  assert.deepEqual([t.matches.row(2)["Player 2"], t.matches.row(2).Status], ["BURG·Y", "Waiting for players"]);
  assert.equal(t.calls.guest, 1, "one guest session for all duels");
});

test("1-2: the score is written from player 1's side", () => {
  const t = load();
  t.submit(t.duel(A)); t.submit(t.duel(B, {mode: "NM"}));
  const done = t.submit(t.duel(B, {mode: "NMPZ"}));
  assert.deepEqual([done.series_score, done.winner], ["1-2", "Bas"]);
});

test("a duel of others or from before the tournament never counts", () => {
  const t = load();
  t.submit(t.duel(A));
  assert.equal(t.submit(t.duel(A, {players: [A, C]})).status, "Pending result");
  t.submit(t.duel(A, {start: "2026-12-20T12:00:00Z"}));
  assert.match(t.games.row(2).Notes, /^Check: duel between other players/);
  assert.match(t.games.row(3).Notes, /^Check: duel from before/);
  assert.equal(t.matches.row(1).Winner, "");
  assert.equal(t.submit(t.duel(A, {mode: "NM"})).status, "Complete", "two valid wins still decide the match");
});

test("the same duel through another link counts once", () => {
  const t = load(), url = t.duel(A);
  t.submit(url); t.submit(url.replace("?round=1", ""));
  assert.equal(t.games.row(2).Status, "Duplicate");
  assert.equal(t.matches.row(1)["Series Score"], "1-0");
});

test("GeoGuessr down: the link is kept and the 5-minute check finishes it", () => {
  const t = load(), url = t.duel(A), id = url.match(/duels\/(\w+)/)[1], saved = t.duels[id];
  delete t.duels[id];
  assert.equal(t.submit(url).status, "Pending result");
  assert.equal(t.games.row(1).Status, "Pending review");
  t.duels[id] = saved;
  assert.deepEqual({...t.context.tournamentAutoResults_()}, {matches: 1, done: 1});
  assert.deepEqual([t.matches.row(1).Status, t.matches.row(1)["Series Score"]], ["Live", "1-0"]);
});

test("an expired guest session is renewed once", () => {
  const t = load();
  t.submit(t.duel(A));
  t.context.expired = "guest1";
  assert.equal(t.submit(t.duel(A, {mode: "NM"})).status, "Complete");
  assert.equal(t.calls.guest, 2);
});

test("a highlighted or closed match gets its game scores but is not changed", () => {
  for (const match of [{Highlighted: true}, {Status: "Complete", Winner: "Bas", "Series Score": "0-2"}]) {
    const t = load(match), before = {...t.matches.row(1)};
    for (const url of [t.duel(A), t.duel(A)]) t.games.appendRow(t.H.HEADERS.GAMES.map((header) => ({"Match ID": "cup-R1-M1", "Result URL": url, Status: "Pending review", "Tournament ID": "cup"})[header] ?? ""));
    t.context.tournamentAutoResults_();
    assert.equal(t.games.row(2).Status, "Confirmed (automatic)");
    assert.deepEqual(t.matches.row(1), before);
    assert.equal(t.matches.row(2)["Player 2"], "TBD");
  }
});

test("the player hears what happened to the link, and whom the bot may tell", () => {
  const t = load(), url = t.duel(A), first = t.submit(url);
  assert.deepEqual([first.you, first.opponent_discord_user_id, first.submission.status, first.submission.winner, first.submission.mode], [2, "111111", "Confirmed (automatic)", "BURG·Y", "Moving"]);
  assert.equal(t.submit(url.replace("?round=1", "")).submission.status, "Duplicate");
  assert.equal(t.submit(t.duel(A, {players: [A, C]})).submission.problem, "duel between other players");
  t.context.hidden = true;
  assert.equal(t.context.tournamentMatchForUser_("222222").opponent_discord_user_id, "", "a hidden practice run messages nobody");
});

test("a replay link counts just like the summary", () => {
  const t = load();
  assert.equal(t.submit(t.duel(A).replace("/summary", "/replay")).series_score, "1-0");
});
