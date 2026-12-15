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
    getMaxRows: () => values.length + 100,
    deleteRow: (row) => values.splice(row - 1, 1),
    getRange: (row, col, numRows = 1, numCols = 1) => ({
      getValues: () => { ensure(row - 1 + numRows); return values.slice(row - 1, row - 1 + numRows).map((l) => l.slice(col - 1, col - 1 + numCols)); },
      getDisplayValues: () => values.slice(row - 1, row - 1 + numRows).map((l) => l.slice(col - 1, col - 1 + numCols).map(String)),
      setValue: (value) => { ensure(row); values[row - 1][col - 1] = value; },
      setValues: (block) => { ensure(row - 1 + block.length); block.forEach((line, i) => line.forEach((v, j) => { values[row - 1 + i][col - 1 + j] = v; })); },
    }),
  };
}

function load(thirdPlace) {
  const context = vm.createContext({console});
  vm.runInContext(source, context);
  const H = vm.runInContext("TOURNAMENT", context);
  const players = Array.from({length: 8}, (_, i) => ({Seed: i + 1, Player: "P" + (i + 1), Status: "Checked In", "Checked In": true, "Tournament ID": "oo"}));
  const sheets = {
    [H.SHEETS.CONFIG]: sheet(H.SHEETS.CONFIG, H.HEADERS.CONFIG, [{Setting: "Active Tournament ID", Value: "oo"}, {Setting: "Default Best Of", Value: 3}]),
    [H.SHEETS.TOURNAMENTS]: sheet(H.SHEETS.TOURNAMENTS, H.HEADERS.TOURNAMENTS, [
      {"Tournament ID": "oo", "Tournament Name": "Oliebollen Open", Type: "Single Elimination", "Maximum Players": 32, "Third-Place Match": thirdPlace},
    ]),
    [H.SHEETS.PLAYERS]: sheet(H.SHEETS.PLAYERS, H.HEADERS.PLAYERS, players),
    [H.SHEETS.MATCHES]: sheet(H.SHEETS.MATCHES, H.HEADERS.MATCHES, []),
  };
  context.SpreadsheetApp = {getActiveSpreadsheet: () => ({getSheetByName: (name) => sheets[name]})};
  // Formatting, logging and the public copy are not under test.
  vm.runInContext("tournamentFormat_ = () => {}; tournamentLog_ = () => {}; tournamentRefreshBracketSize_ = () => {};", context);
  return {context, sheets, H};
}

const matchIds = ({sheets, H}) => sheets[H.SHEETS.MATCHES].values.slice(1).map((row) => row[0]).filter(Boolean);

test("Third-Place Match ticked: the official bracket gets the third-place match", () => {
  const env = load(true);
  env.context.tournamentGenerateOfficialBracket_(env.context.tournamentActive_(), {actor: "test"});
  const ids = matchIds(env);
  assert.ok(ids.includes("oo-3P"), ids.join(","));
  const col = env.H.HEADERS.MATCHES.indexOf("Loser Match ID");
  const semis = env.sheets[env.H.SHEETS.MATCHES].values.slice(1).filter((row) => row[1] === "Semifinal");
  assert.equal(semis.length, 2);
  semis.forEach((row) => assert.equal(row[col], "oo-3P"));
});

test("not ticked: no third-place match", () => {
  const env = load("");
  env.context.tournamentGenerateOfficialBracket_(env.context.tournamentActive_(), {actor: "test"});
  assert.ok(!matchIds(env).includes("oo-3P"));
});
