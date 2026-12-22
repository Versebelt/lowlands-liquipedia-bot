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
    values, getName: () => name, getLastRow: () => values.length, getLastColumn: () => headers.length,
    getRange: (row, col, numRows = 1, numCols = 1) => ({
      getValues: () => { ensure(row - 1 + numRows); return values.slice(row - 1, row - 1 + numRows).map((l) => l.slice(col - 1, col - 1 + numCols)); },
      getDisplayValues: () => values.slice(row - 1, row - 1 + numRows).map((l) => l.slice(col - 1, col - 1 + numCols).map(String)),
      setNumberFormat: () => {},
      setValue: (value) => { ensure(row); values[row - 1][col - 1] = value; },
      setValues: (block) => { ensure(row - 1 + block.length); block.forEach((line, i) => line.forEach((v, j) => { values[row - 1 + i][col - 1 + j] = v; })); },
    }),
  };
}

// Group stage "g" with two groups of four; the last phase takes the group winners, the other one places 2 and 3.
function load({entries = ["g:1-2", "g:3-6"]} = {}) {
  const context = vm.createContext({console});
  vm.runInContext(source, context);
  const H = vm.runInContext("TOURNAMENT", context);
  const log = [];
  const tournaments = [{"Tournament ID": "g", Type: "Round Robin", Groups: 2}]
    .concat(entries.map((from, index) => ({"Tournament ID": "next" + index, Type: "Single Elimination", "Entry From": from})));
  const sheets = {
    [H.SHEETS.CONFIG]: sheet(H.SHEETS.CONFIG, H.HEADERS.CONFIG, [{Setting: "Active Tournament ID", Value: "g"}]),
    [H.SHEETS.TOURNAMENTS]: sheet(H.SHEETS.TOURNAMENTS, H.HEADERS.TOURNAMENTS, tournaments),
    [H.SHEETS.MATCHES]: sheet(H.SHEETS.MATCHES, H.HEADERS.MATCHES, []),
    [H.SHEETS.LOG]: sheet(H.SHEETS.LOG, H.HEADERS.LOG, []),
  };
  context.SpreadsheetApp = {getActiveSpreadsheet: () => ({getSheetByName: (name) => sheets[name]})};
  context.record = (...entry) => log.push(entry);
  vm.runInContext("tournamentFormat_ = () => {}; tournamentLog_ = record;", context);
  const matches = sheets[H.SHEETS.MATCHES], pairs = [[0, 1], [2, 3], [0, 2], [1, 3], [0, 3], [1, 2]];
  let row = 2;
  ["ABCD", "EFGH"].forEach((names, index) => pairs.forEach(([one, two], number) => {
    matches.getRange(row++, 1, 1, H.HEADERS.MATCHES.length).setValues([context.tournamentMatchRow_({
      id: "g-G" + "AB"[index] + "-S" + (Math.floor(number / 2) + 1) + "-M" + (number % 2 + 1), round: "Group " + "AB"[index],
      order: row, player1: names[one], player2: names[two], presets: ["Moving"], tournamentId: "g",
    })]);
  }));
  const rows = () => context.tournamentRowsFor_(matches, "g");
  // Confirms a result the way /resolvematch does; the score is written winner first here.
  const win = (winner, loser, maps = "2-0", tiebreak = false) => {
    const found = rows().filter((item) => [item["Player 1"], item["Player 2"]].includes(winner) && [item["Player 1"], item["Player 2"]].includes(loser)
      && /-T\d+-/.test(item["Match ID"]) === tiebreak).pop();
    assert.ok(found, winner + " - " + loser);
    context.tournamentResolve_(context.tournamentFindMatch_(found["Match ID"]), "admin", winner,
      found["Player 1"] === winner ? maps : maps.split("-").reverse().join("-"));
  };
  return {
    context, win, log, rows, tiebreaks: () => rows().filter((item) => /-T\d+-/.test(item["Match ID"])),
    order: (group) => Array.from(context.tournamentGroupStandings_(context.tournamentPublicMatchesFor_("g"))[group].standings, (item) => item.player).join(""),
    placements: () => Array.from(context.tournamentPlacements_("g")).join(""),
  };
}

// Three players beat each other in a circle with equal scores and all beat (or lose to) the fourth equally.
const circle = (env, [a, b, c], last, fourthWins = false) => {
  env.win(a, b); env.win(b, c); env.win(c, a);
  [a, b, c].forEach((name) => fourthWins ? env.win(last, name) : env.win(name, last));
};

test("a level circle for the group win gets tiebreaks, repeats while level and holds back who advances", () => {
  const env = load();
  circle(env, "ABC", "D");
  const first = env.tiebreaks();
  assert.deepEqual(first.map((row) => row["Match ID"]), ["g-GA-T1-M1", "g-GA-T1-M2", "g-GA-T1-M3"]);
  first.forEach((row) => {
    assert.equal(row["Best Of"], 1);
    assert.equal(row.Round, "Group A");
    assert.equal(row.Status, "Waiting for players");
  });
  // Everyone hosts once.
  assert.deepEqual(first.map((row) => row["Player 1"]).sort(), ["A", "B", "C"]);
  env.win("E", "F"); env.win("E", "G"); env.win("E", "H"); env.win("F", "G"); env.win("F", "H"); env.win("G", "H");
  assert.equal(env.placements(), "", "nobody advances while the tie is open");
  // Running it again adds nothing.
  assert.equal(env.context.tournamentAddTiebreaks_(env.context.tournamentActive_()), 0);
  env.win("A", "B", "1-0", true); env.win("B", "C", "1-0", true);
  assert.equal(env.tiebreaks().length, 3, "a half-played round decides nothing");
  env.win("C", "A", "1-0", true);
  assert.deepEqual(env.tiebreaks().slice(3).map((row) => row["Match ID"]), ["g-GA-T2-M1", "g-GA-T2-M2", "g-GA-T2-M3"]);
  env.win("C", "A", "1-0", true); env.win("C", "B", "1-0", true); env.win("B", "A", "1-0", true);
  assert.equal(env.tiebreaks().length, 6);
  assert.equal(env.order(0), "CBAD");
  assert.equal(env.placements(), "CEBFAGDH");
  const table = env.context.tournamentGroupStandings_(env.context.tournamentPublicMatchesFor_("g"))[0].standings;
  assert.deepEqual(Array.from(table, (row) => row.played), [3, 3, 3, 3], "tiebreaks do not count in the table");
});

test("a tie below or between the cuts needs no tiebreak", () => {
  // Places 2, 3 and 4 are level. Only the group winner advances: nothing to decide.
  const harmless = load({entries: ["g:1-2"]});
  circle(harmless, "BCD", "A", true);
  assert.equal(harmless.tiebreaks().length, 0);
  // With places 2 and 3 going to another phase, the cut after place 3 does matter.
  const deciding = load();
  circle(deciding, "BCD", "A", true);
  assert.equal(deciding.tiebreaks().length, 3);
});

test("ties settled by the regular order never get a tiebreak", () => {
  const env = load();
  env.win("A", "B", "2-1"); env.win("B", "C"); env.win("C", "A"); // Circle, but B has the best map difference.
  ["A", "B", "C"].forEach((name) => env.win(name, "D"));
  assert.equal(env.tiebreaks().length, 0);
  assert.equal(env.order(0), "BCAD");
});

test("a corrected result cancels tiebreaks that have not started", () => {
  const env = load();
  circle(env, "ABC", "D");
  assert.equal(env.tiebreaks().length, 3);
  env.win("A", "C"); // Was a win for C: A now has three wins, B two.
  assert.ok(env.tiebreaks().every((row) => row["Player 1"] === "TBD" && row["Player 2"] === "TBD"));
  assert.equal(env.order(0), "ABCD");
  // Corrected back: the tie returns and so do its matches.
  env.win("C", "A");
  assert.equal(env.tiebreaks().filter((row) => row["Player 1"] !== "TBD").length, 3);
  assert.equal(new Set(env.tiebreaks().map((row) => row["Match ID"])).size, 6);
});

test("a result typed into the sheet is picked up by the automation, and a failure never blocks a result", () => {
  const env = load();
  env.context.tournamentTryTiebreaks_ = () => 0;
  circle(env, "ABC", "D");
  assert.equal(env.tiebreaks().length, 0);
  assert.equal(env.context.tournamentAddTiebreaks_(env.context.tournamentActive_()), 3);
  const failing = load();
  failing.context.tournamentAddTiebreaks_ = () => { throw Error("boom"); };
  circle(failing, "ABC", "D");
  assert.equal(failing.rows().filter((row) => row.Winner).length, 6);
  assert.ok(failing.log.some((entry) => entry[1] === "tiebreak_error"));
});

test("cuts follow Entry From for the NK set-up", () => {
  const {context} = load({entries: ["g:5-12", "g:1-4, other:1-4"]});
  assert.deepEqual(Array.from(context.tournamentGroupCuts_({"Tournament ID": "g"}, 4)).sort(), [1, 3]);
  assert.deepEqual(Array.from(context.tournamentGroupCuts_({"Tournament ID": "unknown"}, 4)), [1]);
});
