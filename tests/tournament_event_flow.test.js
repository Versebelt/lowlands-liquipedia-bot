const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "..", "apps-script", "Tournament.gs"), "utf8");

function sheet(name, headers, rows) {
  const values = [headers, ...rows.map((row) => headers.map((header) => row[header] ?? ""))];
  const ensure = (count) => { while (values.length < count) values.push(headers.map(() => "")); };
  return {
    values,
    getName: () => name,
    getLastRow: () => values.length,
    getLastColumn: () => headers.length,
    appendRow: (row) => { values.push(row); },
    getRange: (row, col, numRows = 1, numCols = 1) => ({
      getValues: () => { ensure(row - 1 + numRows); return values.slice(row - 1, row - 1 + numRows).map((line) => line.slice(col - 1, col - 1 + numCols)); },
      getDisplayValues: () => values.slice(row - 1, row - 1 + numRows).map((line) => line.slice(col - 1, col - 1 + numCols).map(String)),
      setValue: (value) => { ensure(row); values[row - 1][col - 1] = value; },
      setValues: (block) => { ensure(row - 1 + block.length); block.forEach((line, i) => line.forEach((value, j) => { values[row - 1 + i][col - 1 + j] = value; })); },
      setNumberFormat: () => {},
    }),
  };
}

const NK = "nk-2027";
const oq = (number, extra) => ({"Tournament ID": "nk27-oq" + number, "Tournament Name": "Open Qualifier " + number, Type: "Single Elimination",
  Status: "Registration", "Maximum Players": 64, Event: NK, "Event Phase": "oq" + number, "Event Qualifies": 3, "Open Registration": true, "Results Approved": true, ...extra});
const TOURNAMENTS = [
  {"Tournament ID": "oo", "Tournament Name": "Oliebollen Open", Status: "Registration", "Maximum Players": 64},
  oq(1), oq(2), oq(3, {"Maximum Players": 2}), oq(4, {"Open Registration": ""}),
  {"Tournament ID": "nk27-lcq", "Tournament Name": "Last Chance Qualifier", Type: "Single Elimination", Status: "Setup", "Maximum Players": 32,
    Event: NK, "Event Phase": "lcq", "Event Qualifies": 4, "Entry From": "nk27-oq1:4-8, nk27-oq2:4-8", "Auto-fill Entries": true},
  {"Tournament ID": "nk27-groups", "Tournament Name": "Group stage", Type: "Round Robin", Status: "Setup", "Maximum Players": 20,
    Event: NK, "Event Phase": "groups", "Entry From": "nk27-oq1:1-3, nk27-oq2:1-3, nk27-lcq:1-4, 900000001, 900000002", "Auto-fill Entries": true},
];
const person = (name, tournament, extra) => ({Player: name, "GeoGuessr User ID": "geo" + name + "0001", Discord: name.toLowerCase(),
  "Discord User ID": "1000" + name.charCodeAt(1), Country: "NL", Province: "Utrecht", Status: "Registered", "Tournament ID": tournament, ...extra});
const EIGHT = ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8"];
// P1 beats P2 in the final, P3 beats P4 for third place.
const bracket = (id, third) => [["R1-M1", "P1", "P8", "P1"], ["R1-M2", "P4", "P5", "P4"], ["R1-M3", "P2", "P7", "P2"], ["R1-M4", "P3", "P6", "P3"],
  ["R2-M1", "P1", "P4", "P1"], ["R2-M2", "P2", "P3", "P2"], ["R3-M1", "P1", "P2", "P1"], ["3P", "P4", "P3", third]]
  .map(([match, p1, p2, winner]) => ({"Match ID": id + "-" + match, "Player 1": p1, "Player 2": p2, Winner: winner, "Tournament ID": id}));

function load({players = [], matches = [], active = "oo", registration = "Closed", tournaments = TOURNAMENTS} = {}) {
  const context = vm.createContext({console});
  vm.runInContext(source, context);
  const H = vm.runInContext("TOURNAMENT", context);
  const make = (key, rows) => sheet(H.SHEETS[key], H.HEADERS[key], rows);
  const sheets = Object.fromEntries(Object.entries({
    CONFIG: [{Setting: "Active Tournament ID", Value: active}, {Setting: "Registration Status", Value: registration}],
    TOURNAMENTS: tournaments, PLAYERS: players, MATCHES: matches, GAMES: [], LOG: [],
  }).map(([key, rows]) => [H.SHEETS[key], make(key, rows)]));
  const locks = {taken: 0, released: 0, free: true};
  context.LockService = {getScriptLock: () => ({tryLock: () => { locks.taken += locks.free ? 1 : 0; return locks.free; }, releaseLock: () => { locks.released++; }})};
  context.SpreadsheetApp = {getActiveSpreadsheet: () => ({getSheetByName: (name) => sheets[name], toast: () => {}}), flush: () => {}};
  context.tournamentAuthorize_ = () => {};
  context.tournamentJson_ = (value) => value;
  const rows = (key, id) => {
    const [headers, ...values] = sheets[H.SHEETS[key]].values;
    return values.map((line) => Object.fromEntries(headers.map((header, index) => [header, line[index]])))
      .filter((row) => row[headers[key === "PLAYERS" ? 1 : 0]] && (!id || row["Tournament ID"] === id));
  };
  const post = (payload) => JSON.parse(JSON.stringify(context.doPost({postData: {contents: JSON.stringify({secret: "x", discord_user_id: "123", discord_name: "speler", ...payload})}})));
  return {context, H, rows, post, locks, automation: () => context.runTournamentBracketAutomation({triggerUid: "x"})};
}

const form = {player: "Speler", geoguessr_profile: "https://www.geoguessr.com/user/abcdef123456", country: "NL", province: "Utrecht"};
const names = (rows) => rows.filter((row) => row.Status !== "Withdrawn").map((row) => row.Player).sort();

test("Open Registration opens several tournaments next to the active one", () => {
  const {context, post, rows} = load();
  const index = context.doGet({parameter: {secret: "x", action: "public_index"}});
  assert.deepEqual([...index.tournaments].filter((t) => t.registration_open).map((t) => t.id), ["nk27-oq1", "nk27-oq2", "nk27-oq3"]);
  assert.equal(post({action: "register", tournament_id: "nk27-oq2", ...form}).ok, true);
  assert.equal(rows("PLAYERS", "nk27-oq2").length, 1);
  assert.equal(rows("PLAYERS", "oo").length, 0);
  assert.match(post({action: "register", tournament_id: "nk27-oq4", ...form}).error, /not open/);
  assert.equal(post({action: "my_registration", tournament_id: "nk27-oq2"}).data.player, "Speler");
  assert.equal(post({action: "unregister", tournament_id: "nk27-oq2"}).data.status, "Withdrawn");
});

test("Discord /register keeps to the active tournament and points to the website when that is closed", () => {
  const closed = load().post({action: "register", ...form});
  assert.match(closed.error, /Oliebollen Open is closed.*Open Qualifier 1, Open Qualifier 2/);
  const open = load({registration: "Open"});
  assert.equal(open.post({action: "register", ...form}).ok, true);
  assert.equal(open.rows("PLAYERS", "oo").length, 1);
});

test("a drawn or finished qualifier no longer takes sign-ups", () => {
  for (const extra of [{"Official Bracket Generated At": new Date()}, {Status: "Live"}, {Status: "Complete"}]) {
    const {post} = load({tournaments: [TOURNAMENTS[0], oq(1, extra)]});
    assert.equal(post({action: "register", tournament_id: "nk27-oq1", ...form}).ok, false);
  }
});

test("one form registers for several qualifiers; a full one does not block the rest", () => {
  const {post, rows, locks} = load({players: [person("P1", "nk27-oq3"), person("P2", "nk27-oq3")]});
  const answer = post({action: "register_event", event: NK, tournament_ids: ["nk27-oq1", "nk27-oq2", "nk27-oq3"], ...form});
  assert.deepEqual(answer.data.map((item) => item.ok), [true, true, false]);
  assert.match(answer.data[2].error, /full/);
  assert.equal(rows("PLAYERS").length, 4);
  const mine = post({action: "my_event", event: NK}).data;
  assert.deepEqual(mine.filter((item) => item.registration).map((item) => item.event_phase), ["oq1", "oq2"]);
  assert.equal(mine.find((item) => item.event_phase === "oq1").registration.province, "Utrecht");
  // Tournaments outside the event are refused.
  assert.equal(post({action: "register_event", event: NK, tournament_ids: ["oo"], ...form}).ok, false);
  assert.equal(locks.taken, locks.released);
});

test("sign-ups wait for each other and give up cleanly", () => {
  const {post, locks, rows} = load();
  locks.free = false;
  assert.match(post({action: "register", tournament_id: "nk27-oq1", ...form}).error, /Busy/);
  assert.equal(rows("PLAYERS").length, 0);
});

test("third place is only known after the third-place match", () => {
  const players = EIGHT.map((name) => person(name, "nk27-oq1"));
  const before = load({players, matches: bracket("nk27-oq1", "")}).context;
  assert.deepEqual([...before.tournamentPlacements_("nk27-oq1")], ["P1", "P2"]);
  const after = load({players, matches: bracket("nk27-oq1", "P3")}).context;
  assert.deepEqual([...after.tournamentPlacements_("nk27-oq1")], ["P1", "P2", "P3", "P4", "P8", "P5", "P7", "P6"]);
  // A top-3 qualifier whose third-place match is missing never lets the wrong semifinalist through.
  const missing = load({players, matches: bracket("nk27-oq1", "").slice(0, 7)}).context;
  assert.deepEqual([...missing.tournamentPlacements_("nk27-oq1")], ["P1", "P2"]);
});

test("after a qualifier: top 3 to the group stage, 4-8 to the LCQ, qualified players leave the next qualifiers", () => {
  const invited = person("Q9", "oo", {"Discord User ID": "900000001"});
  const env = load({
    players: [...EIGHT.map((name) => person(name, "nk27-oq1")), person("P1", "nk27-oq2"), person("P5", "nk27-oq2"), invited],
    matches: bracket("nk27-oq1", "P3"),
  });
  env.automation();
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-groups")), ["P1", "P2", "P3", "Q9"]);
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-lcq")), ["P4", "P5", "P6", "P7", "P8"]);
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-oq2")), ["P5"]);
  assert.match(env.rows("PLAYERS", "nk27-oq2")[0].Notes, /Geplaatst via Open Qualifier 1/);
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-oq1")), EIGHT, "the played qualifier itself stays as it was");
  assert.equal(env.rows("PLAYERS", "nk27-lcq")[0].Province, "Utrecht");
  // The invited player nobody knows yet is reported once.
  assert.equal(env.rows("LOG").filter((row) => row.Action === "entry_unknown").length, 1);

  // Running again changes nothing, and a player who withdrew stays out.
  const before = env.rows("PLAYERS").length;
  env.post({action: "unregister", tournament_id: "nk27-lcq", discord_user_id: person("P8")["Discord User ID"], discord_name: "p8"});
  env.automation();
  assert.equal(env.rows("PLAYERS").length, before);
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-lcq")), ["P4", "P5", "P6", "P7"]);
  assert.equal(env.rows("LOG").filter((row) => row.Action === "entry_unknown").length, 1);
});

// The same event, with other values for the first qualifier.
const withFirst = (extra) => TOURNAMENTS.map((row) => row["Tournament ID"] === "nk27-oq1" ? {...row, ...extra} : row);
const outOf = (...gone) => EIGHT.map((name) => person(name, "nk27-oq1", gone.includes(name) ? {Status: "Disqualified"} : {}));

test("nobody moves on until the results are approved", () => {
  const env = load({players: [...outOf(), person("P1", "nk27-oq2")], matches: bracket("nk27-oq1", "P3"), tournaments: withFirst({"Results Approved": ""})});
  env.automation();
  assert.equal(env.rows("PLAYERS", "nk27-groups").length, 0);
  assert.equal(env.rows("PLAYERS", "nk27-lcq").length, 0);
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-oq2")), ["P1"], "still registered while the check is running");
  const detail = env.context.doGet({parameter: {secret: "x", action: "public_index"}}).tournaments;
  assert.equal(detail.find((t) => t.id === "nk27-oq1").results_approved, false);
  assert.equal("results_approved" in detail.find((t) => t.id === "oo"), false);

  // The menu shows who moves on, and only a yes approves.
  const seen = [], ui = {Button: {OK: "ok", YES: "yes", NO: "no"}, ButtonSet: {}, answer: "no",
    prompt: (title, text) => { seen.push(text); return {getSelectedButton: () => "ok", getResponseText: () => "nk27-oq1"}; },
    alert: (title, text) => { seen.push(text); return ui.answer; }};
  env.context.SpreadsheetApp.getUi = () => ui;
  env.context.setupTournamentSystem = () => {};
  env.context.approveTournamentResults();
  assert.match(seen[1], /Direct place \(places 1-3\): P1, P2, P3/);
  assert.match(seen[1], /To Last Chance Qualifier \(places 4-8\): P4, P8, P5, P7, P6/);
  env.automation();
  assert.equal(env.rows("PLAYERS", "nk27-groups").length, 0);
  ui.answer = "yes";
  env.context.approveTournamentResults();
  env.automation();
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-groups")), ["P1", "P2", "P3"]);
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-lcq")), ["P4", "P5", "P6", "P7", "P8"]);
  assert.equal(names(env.rows("PLAYERS", "nk27-oq2")).length, 0);
  assert.equal(env.rows("LOG").filter((row) => row.Action === "results_approved").length, 1);
});

test("an unfinished qualifier cannot be approved", () => {
  const env = load({players: outOf(), matches: bracket("nk27-oq1", ""), tournaments: withFirst({"Results Approved": ""})});
  const seen = [];
  env.context.SpreadsheetApp.getUi = () => ({Button: {}, ButtonSet: {}, alert: (title) => seen.push(title)});
  env.context.setupTournamentSystem = () => {};
  env.context.approveTournamentResults();
  assert.deepEqual(seen, ["Nothing to approve"]);
});

test("a disqualified player loses the place and the rest moves up", () => {
  const env = load({players: outOf("P2"), matches: bracket("nk27-oq1", "P3")});
  env.automation();
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-groups")), ["P1", "P3", "P4"]);
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-lcq")), ["P5", "P6", "P7", "P8"]);
  assert.equal(env.rows("PLAYERS").filter((row) => row.Player === "P2").length, 1);
});

test("no place is given by chance to one of several players who went out in the same round", () => {
  // Two of the top four are out: one direct place is left for the four losing quarterfinalists.
  const env = load({players: outOf("P2", "P4"), matches: bracket("nk27-oq1", "P3")});
  env.automation();
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-groups")), ["P1", "P3"]);
  assert.equal(env.rows("PLAYERS", "nk27-lcq").length, 0);
  const oq1 = env.context.tournamentById_("nk27-oq1");
  assert.match(env.context.tournamentApprovalText_(oq1), /P1, P3\n   1 place\(s\) not filled automatically/);
  // A losing quarterfinalist who is disqualified only leaves an empty LCQ place.
  const one = load({players: outOf("P7"), matches: bracket("nk27-oq1", "P3")});
  one.automation();
  assert.deepEqual(names(one.rows("PLAYERS", "nk27-groups")), ["P1", "P2", "P3"]);
  assert.deepEqual(names(one.rows("PLAYERS", "nk27-lcq")), ["P4", "P5", "P6", "P8"]);
});

test("an LCQ player who qualifies directly later leaves the LCQ; a second LCQ place counts once", () => {
  // Second qualifier: P5 wins, P6 second, P7 third, P8 fourth.
  const swap = {P1: "P5", P2: "P6", P3: "P7", P4: "P8", P5: "P1", P6: "P2", P7: "P3", P8: "P4"};
  const second = bracket("nk27-oq2", "P3").map((match) => ({...match, "Player 1": swap[match["Player 1"]], "Player 2": swap[match["Player 2"]], Winner: swap[match.Winner]}));
  const players = EIGHT.flatMap((name) => [person(name, "nk27-oq1"), person(name, "nk27-oq2")]);
  const env = load({players: [...players, person("P5", "nk27-lcq"), person("P4", "nk27-lcq")], matches: [...bracket("nk27-oq1", "P3"), ...second]});
  env.automation();
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-lcq")), ["P4", "P8"]);
  assert.deepEqual(names(env.rows("PLAYERS", "nk27-groups")), ["P1", "P2", "P3", "P5", "P6", "P7"]);
});

test("a stage that already has matches is never changed, and other tournaments are left alone", () => {
  const env = load({
    players: [...EIGHT.map((name) => person(name, "nk27-oq1")), person("P1", "oo")],
    matches: [...bracket("nk27-oq1", "P3"), {"Match ID": "nk27-lcq-R1-M1", "Player 1": "A", "Player 2": "B", "Tournament ID": "nk27-lcq"}],
  });
  env.automation();
  assert.equal(env.rows("PLAYERS", "nk27-lcq").length, 0);
  assert.deepEqual(names(env.rows("PLAYERS", "oo")), ["P1"]);
  // Prepared but still Hidden: no work, no lock, nothing public, and no sign-ups even with the box ticked.
  const hidden = load({tournaments: TOURNAMENTS.map((row) => row.Event ? {...row, Visibility: "Hidden"} : row), registration: "Open",
    players: EIGHT.map((name) => person(name, "nk27-oq1")), matches: bracket("nk27-oq1", "P3")});
  hidden.automation();
  assert.equal(hidden.locks.taken, 0);
  assert.equal(hidden.rows("PLAYERS").length, 8);
  assert.deepEqual([...hidden.context.doGet({parameter: {secret: "x", action: "public_index"}}).tournaments].map((t) => t.id), ["oo"]);
  assert.equal(hidden.post({action: "register", tournament_id: "nk27-oq2", ...form}).ok, false);
  assert.equal(hidden.post({action: "register", ...form}).ok, true);
  // Check-in never waits for the sign-up lock.
  hidden.locks.free = false;
  assert.doesNotMatch(String(hidden.post({action: "checkin"}).error), /Busy/);
  const plain = load({tournaments: [TOURNAMENTS[0]], players: [person("P1", "oo")]});
  plain.automation();
  assert.equal(plain.locks.taken, 0);
});
