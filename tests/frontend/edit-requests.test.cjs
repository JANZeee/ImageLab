"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const {webcrypto} = require("node:crypto");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");

const script = readFileSync(join(__dirname, "../../frontend/edit-requests.js"), "utf8");
const scope = ["workspace-1", "dataset-1", "rally"];
const payload = {case_id: "case-a", frame: "after", instruction: "add a blue sign"};
const saved = {case: {id: "new-case", parent_case_id: "case-a"}};

function storage() {
  const entries = new Map();
  return {entries, getItem: k => entries.get(k) ?? null, setItem: (k,v) => entries.set(k,v), removeItem: k => entries.delete(k)};
}

function client(sessionStorage, crypto = webcrypto) {
  const ctx = vm.createContext({sessionStorage, crypto, TextEncoder});
  return vm.runInContext(script + "\nFrameEditRequests", ctx);
}

test("an unknown outcome keeps just the request token and digest, across a page reload", async () => {
  const store = storage();
  const original = client(store);
  let token;
  await assert.rejects(original.send(scope, payload, request => {
    token = request.request_id;
    throw Error("connection closed after server saved output");
  }), /connection closed/);
  assert.equal(store.entries.size, 1);
  const [[key, value]] = store.entries;
  assert.match(key, /^razerimagelab\.edit\.[a-f0-9]{64}$/);
  assert.equal(value, token);
  const reopened = client(store);
  const recovered = await reopened.send(scope, {...payload, instruction: "  " + payload.instruction + " "}, request => {
    assert.equal(request.request_id, token);
    return saved;
  });
  assert.equal(recovered, saved);
  assert.equal(store.entries.size, 0);
  await reopened.send(scope, payload, request => { assert.notEqual(request.request_id, token); return saved; });
});

test("concurrent requests for the same action use a common request identity", async () => {
  let release, started, hashedTwice, digestCalls = 0;
  const secondHash = new Promise(resolve => { hashedTwice = resolve; });
  const api = client(storage(), {randomUUID: () => webcrypto.randomUUID(), subtle: {
    async digest(...args) {
      const value = await webcrypto.subtle.digest(...args);
      if (++digestCalls === 2) hashedTwice();
      return value;
    },
  }});
  const waitForCall = new Promise(resolve => { started = resolve; });
  const gate = new Promise(resolve => { release = resolve; });
  const tokens = [];
  const submit = async request => { tokens.push(request.request_id); started(); await gate; return saved; };
  const first = api.send(scope, payload, submit);
  await waitForCall;
  const second = api.send(scope, payload, submit);
  await secondHash;
  await new Promise(resolve => setImmediate(resolve));
  release();
  await Promise.all([first, second]);
  assert.equal(new Set(tokens).size, 1);
});

test("source, frame, instructions, annotations, workspace, dataset and pack independently bind a pending token", async () => {
  const store = storage(), api = client(store), ids = [];
  async function leavePending(s, p) {
    await assert.rejects(api.send(s, p, request => { ids.push(request.request_id); throw Error("lost"); }), /lost/);
  }
  await leavePending(scope, payload);
  await leavePending(scope, {...payload, case_id: "another-case"});
  await leavePending(scope, {...payload, frame: "before"});
  await leavePending(scope, {...payload, instruction: "replace a sign"});
  await leavePending(scope, {...payload, annotate_people: true});
  await leavePending(["workspace-2", ...scope.slice(1)], payload);
  await leavePending([scope[0], "dataset-2", scope[2]], payload);
  await leavePending([scope[0], scope[1], "base"], payload);
  const upload = {frame: "upload", source_image: "data:image/png;base64,image1", instruction: "paint it blue"};
  await leavePending(scope, upload);
  await leavePending(scope, {...upload, source_image: "data:image/png;base64,image2"});
  assert.equal(new Set(ids).size, ids.length);
  assert.doesNotMatch(JSON.stringify([...store.entries]), /paint it|add a blue sign|base64|another-case/);
});

test("invalid result and in-progress conflict keep the attempt; explicit terminal failure releases it", async () => {
  const api = client(storage()), ids = [];
  for (const response of [
    () => ({case: {id: "unrelated", parent_case_id: "wrong-case"}}),
    () => { throw Object.assign(Error("in progress"), {status: 409}); },
    () => { throw Object.assign(Error("no output"), {status: 409, code: "edit_attempt_closed"}); },
  ]) {
    await assert.rejects(api.send(scope, payload, request => { ids.push(request.request_id); return response(); }));
  }
  assert.equal(ids.length, 3);
  assert.equal(new Set(ids).size, 1);
  await api.send(scope, payload, request => { assert.notEqual(request.request_id, ids[0]); return saved; });
});

test("an inaccessible session store cannot prevent local retry or a fresh request after success", async () => {
  const denied = () => { throw Error("storage disabled"); };
  const api = client({getItem: denied, setItem: denied, removeItem: denied});
  let original;
  await assert.rejects(api.send(scope, payload, request => { original = request.request_id; throw Error("timeout"); }));
  await api.send(scope, payload, request => { assert.equal(request.request_id, original); return saved; });
  await api.send(scope, payload, request => { assert.notEqual(request.request_id, original); return saved; });
});

test("a failed session-storage removal cannot revive a completed request in the open page", async () => {
  const store = storage(), api = client(store);
  let completedToken;
  store.removeItem = () => { throw Error("cannot modify storage"); };
  await api.send(scope, payload, request => { completedToken = request.request_id; return saved; });
  await api.send(scope, payload, request => { assert.notEqual(request.request_id, completedToken); return saved; });
});
