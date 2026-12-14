"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const ui = vm.createContext({});
vm.runInContext(readFileSync(join(__dirname, "../../frontend/gameplay-fidelity.js"), "utf8"), ui);
const supported = ["cs2", "pubg", "asphalt", "supertuxkart"];

test("a road surface never opts an unrelated game into Asphalt reference review", () => {
  for (const prompt of [
    "Cyberpunk 2077 gameplay in Night City. Wet asphalt reflects neon lights.",
    "Forza Horizon 5 driving along a wide asphalt road",
    "路面材质为 asphalt，赛博朋克街景",
    "asphalt road",
  ]) assert.equal(ui.inferFidelityGame(prompt, supported), "", prompt);
  assert.equal(ui.inferFidelityGame("SuperTuxKart on asphalt", supported), "supertuxkart");
});

test("explicit Asphalt titles and manual selection still request the correct review", () => {
  for (const prompt of ["Asphalt Legends", "Asphalt 9: Legends", "狂野飙车9", "asphalt", "Asphalt gameplay"])
    assert.equal(ui.inferFidelityGame(prompt, supported), "asphalt", prompt);
  assert.equal(ui.inferFidelityGame("Asphalt Legends", ["pubg"]), "");
});
