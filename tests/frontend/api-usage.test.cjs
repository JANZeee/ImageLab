"use strict";

const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = readFileSync(join(__dirname, "../../frontend/api-usage.js"), "utf8");
function create(extra = {}) {
  const ui = vm.createContext({apiProviders: {gemini:"Google Gemini"}, fmtDate: v=>v,
    h: text => String(text).replaceAll("&", "&amp;").replaceAll("<", "&lt;"), ...extra});
  vm.runInContext(source, ui);
  return ui;
}

function report(model) {
  const row = {provider:"gemini", model, kind:"video", created:123456789, historical:1, calls:2,
    priced:1, reported:1, input_tokens:1274, output_tokens:29442, total_tokens:30716,
    media_tokens:28960, thinking_tokens:482, cost_nano:353769000};
  return {totals: row, sources:{}, models:[row], recent:[row], prices:[], as_of:"2026-12-14"};
}

test("the usage view marks partial estimates, renders media as a subset and escapes model IDs", () => {
  const html = create().usageDashboard(report("<unsafe>"));
  assert.match(html, /30,716/);
  assert.match(html, /28,960/);
  assert.match(html, /0\.353769/);
  assert.match(html, /usage-warning/);
  assert.match(html, /1 \/ 2/);
  assert.match(html, /历史记录/);
  assert.doesNotMatch(html, /<unsafe>|NaN|undefined/);
});

test("no usage and missing rates never appear as free calls", () => {
  const data = report("compatible");
  Object.assign(data.totals, {priced:0, cost_nano:null});
  const ui = create();
  assert.doesNotMatch(ui.usageDashboard(data), /\$0\.0000/);
  data.totals = {calls:0, reported:0, priced:0};
  const html = ui.usageDashboard(data);
  assert.match(html, /usage-empty/);
  assert.doesNotMatch(html, /usage-warning|compatible|NaN/);
});

test("a slow previous period cannot overwrite the latest result", async () => {
  const pending = [], requestApiSettings = url => new Promise(resolve=>pending.push({url,resolve}));
  const node = id => ({id, isConnected:true, setAttribute(name,value){this[name]=value;}});
  const panel = node("api-usage"), toolbar = node("usage-controls"), result = node("usage-report");
  const tabs = [node("show-connections"),node("show-usage")], filter = {...node("week"),dataset:{period:"7"}};
  const nodes = {"#usage-report":result,"#api-usage":panel,"#usage-controls":toolbar};
  const ui = create({requestApiSettings, $: id=>nodes[id], $$: id=>id==="#api-tabs button"?tabs:[filter]});
  const settings = node("settings");
  ui.bindUsage(settings);
  tabs[1].onclick();
  assert.equal(settings.hidden,true);
  toolbar.onclick({target:{closest:()=>filter}});
  assert.deepEqual(pending.map(x=>x.url),["/usage?period=all","/usage?period=7"]);
  pending[1].resolve(report("last-week"));
  await new Promise(setImmediate);
  pending[0].resolve(report("all-time"));
  await new Promise(setImmediate);
  assert.match(result.innerHTML,/last-week/);
  assert.doesNotMatch(result.innerHTML,/all-time/);
  assert.equal(result["aria-busy"],"false");
  tabs[0].onclick();
  assert.equal(settings.hidden,false);
});
