const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "..", "apps-script", "Tournament.gs"), "utf8");

// Sheet stub that grows when a row past the end is written (registration appends a row).
function sheet(name, headers, rows) {
  const values = [headers, ...rows.map((row) => headers.map((header) => row[header] ?? ""))];
  const ensure = (count) => { while (values.length < count) values.push(headers.map(() => "")); };
  return {
    values,
    getName: () => name,
    getLastRow: () => values.length,
    getLastColumn: () => headers.length,
    getMaxColumns: () => headers.length,
    getMaxRows: () => values.length + 100,
    getRange: (row, col, numRows = 1, numCols = 1) => ({
      getValues: () => { ensure(row - 1 + numRows); return values.slice(row - 1, row - 1 + numRows).map((line) => line.slice(col - 1, col - 1 + numCols)); },
      getDisplayValues: () => values.slice(row - 1, row - 1 + numRows).map((line) => line.slice(col - 1, col - 1 + numCols).map(String)),
      setValue: (value) => { ensure(row); values[row - 1][col - 1] = value; },
      setValues: (block) => { ensure(row - 1 + block.length); block.forEach((line, i) => line.forEach((value, j) => { values[row - 1 + i][col - 1 + j] = value; })); },
    }),
  };
}

function load(allowedCountries, {registration = "Open"} = {}) {
  const context = vm.createContext({console});
  vm.runInContext(source, context);
  const H = vm.runInContext("TOURNAMENT", context);
  const sheets = {
    [H.SHEETS.CONFIG]: sheet(H.SHEETS.CONFIG, H.HEADERS.CONFIG, [
      {Setting: "Active Tournament ID", Value: "acnl-2026"}, {Setting: "Registration Status", Value: registration},
      {Setting: "Maximum Players", Value: 32},
    ]),
    [H.SHEETS.TOURNAMENTS]: sheet(H.SHEETS.TOURNAMENTS, H.HEADERS.TOURNAMENTS, [
      {"Tournament ID": "acnl-2026", "Tournament Name": "ACNL End-of-Year", Status: "Registration", "Maximum Players": 32, "Allowed Countries": allowedCountries},
      {"Tournament ID": "nk27-oq1", "Tournament Name": "NK 2027 OQ1", Status: "Registration", "Maximum Players": 64},
    ]),
    [H.SHEETS.PLAYERS]: sheet(H.SHEETS.PLAYERS, H.HEADERS.PLAYERS, []),
    [H.SHEETS.MATCHES]: sheet(H.SHEETS.MATCHES, H.HEADERS.MATCHES, []),
    [H.SHEETS.GAMES]: sheet(H.SHEETS.GAMES, H.HEADERS.GAMES, []),
    [H.SHEETS.LOG]: sheet(H.SHEETS.LOG, H.HEADERS.LOG, []),
  };
  context.SpreadsheetApp = {getActiveSpreadsheet: () => ({getSheetByName: (name) => sheets[name]}), flush: () => {}};
  context.tournamentAuthorize_ = () => {};
  context.tournamentJson_ = (value) => value;
  context.tournamentAvatarMap_ = () => ({});
  context.tournamentPlacements_ = () => [];
  context.tournamentAssertNotQualified_ = () => {};
  context.tournamentAssertEntryAllowed_ = () => {};
  context.tournamentRefreshBracketSize_ = () => {};
  context.tournamentLog_ = () => {};
  return {context, sheets, H};
}

const register = (context, extra = {}) => context.doPost({postData: {contents: JSON.stringify({
  secret: "x", action: "register", player: "Speler", geoguessr_profile: "https://www.geoguessr.com/user/abcdef123456",
  country: "NL", discord_user_id: "123", discord_name: "speler", ...extra,
})}});

test("countries: empty Allowed Countries keeps the Benelux rule", () => {
  const {context} = load("");
  assert.equal(register(context, {country: "BE"}).ok, true);
  const refused = register(context, {country: "DE", discord_user_id: "456", player: "Ander", geoguessr_profile: "zzzzzz999999"});
  assert.equal(refused.ok, false);
  assert.match(refused.error, /Country must be NL, BE or LU\./);
});

test("countries: ALL accepts any two-letter code but not nonsense", () => {
  const {context, sheets, H} = load("ALL");
  assert.equal(register(context, {country: "de"}).ok, true);
  const row = sheets[H.SHEETS.PLAYERS].values[1];
  assert.equal(row[H.HEADERS.PLAYERS.indexOf("Country")], "DE");
  const bad = register(context, {country: "Germany", discord_user_id: "789", player: "Derde", geoguessr_profile: "yyyyyy888888"});
  assert.equal(bad.ok, false);
  assert.match(bad.error, /two-letter country code/);
});

test("countries: an explicit list is enforced", () => {
  const {context} = load("NL, BE, DE");
  assert.equal(register(context, {country: "DE"}).ok, true);
  const refused = register(context, {country: "FR", discord_user_id: "456", player: "Ander", geoguessr_profile: "zzzzzz999999"});
  assert.match(refused.error, /Country must be NL, BE or DE\./);
});

test("website: a registration for a tournament that is not active is refused", () => {
  const {context} = load("ALL");
  const refused = register(context, {tournament_id: "nk27-oq1"});
  assert.equal(refused.ok, false);
  assert.match(refused.error, /not open/);
  assert.equal(register(context, {tournament_id: "acnl-2026"}).ok, true);
});

test("public index: reports allowed countries and whether registration is open", () => {
  const {context} = load("ALL");
  const index = context.doGet({parameter: {secret: "x", action: "public_index"}});
  const byId = Object.fromEntries(index.tournaments.map((t) => [t.id, t]));
  assert.deepEqual([...byId["acnl-2026"].allowed_countries], ["*"]);
  assert.equal(byId["acnl-2026"].registration_open, true);
  assert.deepEqual([...byId["nk27-oq1"].allowed_countries], ["NL", "BE", "LU"]);
  assert.equal(byId["nk27-oq1"].registration_open, false);
});

test("public index: registration_open follows the Registration Status switch", () => {
  const {context} = load("ALL", {registration: "Closed"});
  const index = context.doGet({parameter: {secret: "x", action: "public_index"}});
  assert.equal(index.tournaments.find((t) => t.id === "acnl-2026").registration_open, false);
});

test("province: stored for NL, refused for other countries, kept by a later Discord /register", () => {
  const {context, sheets, H} = load("ALL");
  const column = H.HEADERS.PLAYERS.indexOf("Province");
  const first = register(context, {province: "overijssel"});
  assert.equal(first.ok, true);
  assert.equal(first.data.province, "Overijssel");
  assert.equal(sheets[H.SHEETS.PLAYERS].values[1][column], "Overijssel");
  assert.equal(register(context, {province: "Friesland"}).data.province, "Fryslân");
  assert.equal(register(context, {}).data.province, "Fryslân", "Discord /register sends no province and keeps it");
  assert.equal(register(context, {province: ""}).data.province, "", "the website can clear it");
  const foreign = register(context, {country: "DE", province: "Utrecht", discord_user_id: "456", player: "Ander", geoguessr_profile: "zzzzzz999999"});
  assert.match(foreign.error, /province can only be chosen with country NL/);
  const unknown = register(context, {province: "Texel", discord_user_id: "789", player: "Derde", geoguessr_profile: "yyyyyy888888"});
  assert.match(unknown.error, /Unknown province/);
});

const post = (context, payload) => context.doPost({postData: {contents: JSON.stringify({secret: "x", discord_user_id: "123", discord_name: "speler", ...payload})}});

test("website: own registration is found by Discord ID, withdraw and sign up again", () => {
  const {context} = load("ALL");
  assert.equal(post(context, {action: "my_registration", tournament_id: "acnl-2026"}).data, null);
  assert.equal(register(context, {tournament_id: "acnl-2026"}).ok, true);
  const mine = post(context, {action: "my_registration", tournament_id: "acnl-2026"});
  assert.equal(mine.data.player, "Speler");
  assert.equal(mine.data.status, "Registered");
  // Someone else never sees this registration.
  assert.equal(post(context, {action: "my_registration", tournament_id: "acnl-2026", discord_user_id: "999", discord_name: "ander"}).data, null);
  const out = post(context, {action: "unregister", tournament_id: "acnl-2026"});
  assert.equal(out.ok, true);
  assert.equal(out.data.status, "Withdrawn");
  assert.equal(post(context, {action: "unregister", tournament_id: "acnl-2026"}).ok, false);
  assert.equal(register(context, {tournament_id: "acnl-2026"}).ok, true);
  assert.equal(post(context, {action: "my_registration", tournament_id: "acnl-2026"}).data.status, "Registered");
});

test("website: withdrawing from a tournament that is not active is refused", () => {
  const {context} = load("ALL");
  register(context, {tournament_id: "acnl-2026"});
  assert.equal(post(context, {action: "unregister", tournament_id: "nk27-oq1"}).ok, false);
});

test("tournament role: stored once, returned with register/unregister, listed for the bot", () => {
  const {context} = load("ALL");
  assert.equal(register(context, {tournament_id: "acnl-2026", discord_user_id: "123456789"}).data.discord_role_id, "");
  assert.equal(post(context, {action: "set_role", discord_role_id: "nope"}).ok, false);
  assert.equal(post(context, {action: "set_role", discord_role_id: "555555555555", tournament_id: "acnl-2026"}).ok, true);
  const sync = post(context, {action: "role_sync"}).data;
  assert.equal(sync.name, "ACNL End-of-Year");
  assert.equal(sync.discord_role_id, "555555555555");
  assert.deepEqual(JSON.parse(JSON.stringify(sync.players)), [{discord_user_id: "123456789", player: sync.players[0].player, status: "Registered"}]);
  assert.equal(register(context, {tournament_id: "acnl-2026", discord_user_id: "123456789"}).data.discord_role_id, "555555555555");
  const out = post(context, {action: "unregister", tournament_id: "acnl-2026", discord_user_id: "123456789"}).data;
  assert.equal(out.status, "Withdrawn");
  assert.equal(out.discord_role_id, "555555555555");
});
