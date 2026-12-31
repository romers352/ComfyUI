// The names of the cast on a page. Run: node --test tests/cast.test.js
const { test } = require("node:test"), assert = require("node:assert");
const cast = require("../editor/studio/cast.js"), { change, looks, open, watch, write } = cast;
const MIA = { name: "Mia", words: "red hair", picture: "" }, WONG = { name: "Mia Wong", words: "blue dress", picture: "/p" }, ZOE = { name: "Zoë", words: "a sailor", picture: "" };

// a text field like the one of a browser: only the cursor and what is typed
let typed = null;
const field = (value, from, to = from, maxLength = -1) => ({ value, selectionStart: from, selectionEnd: to, maxLength, focus() {}, scrollIntoView() {}, setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; } });
globalThis.document = { execCommand: (what, _, text) => { typed = text; } };
globalThis.BroadcastChannel = class extends BroadcastChannel { constructor(name) { super(name); this.unref(); } }; // the page's own one stays open as long as the page
const after = (input, name) => { typed = null; write(input, name); return typed === null ? null : input.value.slice(0, input.selectionStart) + typed + input.value.slice(input.selectionEnd); };

// first of all: this page has no list yet
test("the list is asked for again when the first answer is lost", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let asked = 0, shown = 0;
  watch(globalThis, () => shown++);
  await assert.rejects(open(async () => { if (++asked < 3) throw new Error("lost"); return { cast: [] }; }), /lost/);
  assert.strictEqual(cast.ready, false, "a drawing is not out of date because nobody has answered");
  for (const [wait, wanted] of [[2999, 1], [1, 2], [5999, 2], [1, 3], [60000, 3]]) {
    t.mock.timers.tick(wait);
    await new Promise(setImmediate);
    assert.strictEqual(asked, wanted, `after ${wait} ms`);
  }
  assert.ok(cast.ready && shown === 2, "the page knows now that nobody is in the cast");
});

test("a drawing knows the looks of the members in its text, and nothing of the others", () => {
  assert.strictEqual(looks("@Mia"), "", "nobody is known yet");
  change({ cast: [MIA, WONG, ZOE] });
  for (const text of ["", "a cat", "Mia runs", "mail@home", "@Bob"]) assert.strictEqual(looks(text), "", text);
  const before = looks("@mia runs"), zoe = looks("@Zoe\u0308 swims");
  assert.ok(before.includes("red hair") && zoe.includes("a sailor") && !before.includes("sailor"));
  change({ cast: [{ ...MIA, words: "grey hair" }, WONG, ZOE] });
  assert.ok(looks("@mia runs") !== before && looks("@Zoë swims") === zoe);
  change({ cast: [WONG, ZOE] });
  assert.strictEqual(looks("@Mia runs"), "");
  change({ cast: [MIA, WONG, ZOE] });
  for (const text of ["@Miami", "anna@mia.com", "@Mia2", "@Mia\u0301", "@Bob"]) assert.strictEqual(looks(text), "", text); // the drawing of such a shot stays
  assert.ok(!looks("@MIA  WONG sleeps").includes("red hair") && looks("@MIA  WONG sleeps").includes("blue dress"), "the longest name counts");
  assert.strictEqual(looks("@Mia, @mia wong"), looks("@Mia Wong and @Mia's dog"));
});

test("a name is found in every way to write it, as in cast.py", () => {
  for (const [name, typed] of [["İpek", "ipek"], ["İpek", "i\u0307pek"], ["İpek", "IPEK"], ["Işık", "ışık"], ["Irmak", "ırmak"], ["ALİ", "ali"], ["Straße", "STRASSE"], ["STRASSE", "straße"], ["Straße", "STRA\u1e9eE"], ["ΟΔΟΣ", "οδος"], ["Οδος", "ΟΔΟΣ"], ["𠮷田", "𠮷田"]]) {
    change({ cast: [{ name, words: "w", picture: "" }] });
    for (const text of [`@${typed}`, `see @${typed}, who`, `𠮷 @${typed}`]) assert.ok(looks(text), `${name}: ${text}`);
    for (const text of [`@${typed}x`, `x@${typed}`, `@${[...typed].slice(0, -1).join("")}`]) assert.strictEqual(looks(text), "", `${name}: ${text}`);
  }
});

test("the beginning of a name with a space in it is completed", () => {
  change({ cast: [MIA, WONG, { name: "the old man", words: "w", picture: "" }] });
  for (const [value, name, wanted] of [["Let @Mia W", "Mia Wong", "Let @Mia Wong "], ["Let @mia wo", "Mia Wong", "Let @Mia Wong "], ["Let @the ol", "the old man", "Let @the old man "], ["Let @Mia", "Mia Wong", "Let @Mia Wong "],
    ["Let @Mia ", "Mia Wong", "Let @Mia @Mia Wong "], // Mia is somebody herself
    ["Let @the ", "the old man", "Let @the old man "], ["Let @Mia Wong ", "Mia Wong", "Let @Mia Wong @Mia Wong "], ["Let @Mia runs", "Mia Wong", "Let @Mia runs @Mia Wong "]]) assert.strictEqual(after(field(value, value.length), name), wanted, value);
});

test("the end of an address is not the beginning of a name", () => {
  change({ cast: [WONG, { name: "Sun City", words: "w", picture: "" }] });
  for (const [value, name] of [["The sign says bob@mia ", "Mia Wong"], ["write to info@sun ", "Sun City"], ["bob@m", "Mia Wong"], ["Zoë@mia w", "Mia Wong"]]) assert.strictEqual(after(field(value, value.length), name), `${value.trimEnd()} @${name} `, value);
  change({ cast: [MIA, WONG] });
});

test("a member is found by its name, however it is typed", () => {
  change({ cast: [MIA, WONG, ZOE] });
  for (const [name, wanted] of [["Mia", MIA], [" mia   WONG ", WONG], ["Zoe\u0308", ZOE], ["Mi", undefined], ["", undefined]]) assert.strictEqual(cast.find(name), wanted, name);
  change({ cast: [MIA, WONG] });
});

test("a name is written with the spaces it needs", () => {
  for (const [value, from, to, wanted] of [["", 0, 0, "@Mia "], ["Let", 3, 3, "Let @Mia "], ["Let ", 4, 4, "Let @Mia "], ["Let  run", 4, 4, "Let @Mia run"], ["run", 0, 0, "@Mia run"], ["(", 1, 1, "(@Mia "], ["see , run", 4, 4, "see @Mia, run"],
    ["see her run", 4, 7, "see @Mia run"], ["a\n", 2, 2, "a\n@Mia "], ["Zoë", 3, 3, "Zoë @Mia "], ["@Zoë", 4, 4, "@Zoë @Mia "],
    ["Let @", 5, 5, "Let @Mia "], ["Let @ run", 5, 5, "Let @Mia run"], ["me@", 3, 3, "me @Mia "], ["Let @m", 6, 6, "Let @Mia "], ["Let @Mia", 8, 8, "Let @Mia "], ["Let @x", 6, 6, "Let @x @Mia "], ["[]", 1, 1, "[@Mia]"], ["¿", 1, 1, "¿@Mia "], ["'s dog", 0, 0, "@Mia's dog"], ["@Zoë", 0, 0, "@Mia @Zoë"]]) assert.strictEqual(after(field(value, from, to), "Mia"), wanted, value);
});

test("half a name is never written at the end of the room", () => {
  assert.strictEqual(after(field("x".repeat(94), 94, 94, 100), "Mia"), "x".repeat(94) + " @Mia ");
  assert.strictEqual(after(field("x".repeat(95), 95, 95, 100), "Mia"), null);
  assert.strictEqual(after(field("x".repeat(100), 0, 5, 100), "Mia"), `@Mia ${"x".repeat(95)}`);
});

// a server and two pages: `server` is what it has, `wait` how long the next answer needs
const pause = (ms) => new Promise((go) => setTimeout(go, ms)), until = async (done) => { for (let left = 200; left && !done(); left--) await pause(10); };
test("the other pages see a change, and this one sees theirs", async () => {
  let server = [MIA], wait = 0;
  const other = new BroadcastChannel("video_studio.cast"), told = [];
  other.onmessage = ({ data }) => told.push(data);
  await open(async () => { const cast = server; await pause(wait); return { cast }; });
  assert.ok(looks("@Mia").includes("red hair"));
  change({ cast: server = [ZOE] });
  assert.ok(looks("@Zoë"), "at once");
  await until(() => told.length);
  assert.deepStrictEqual(told, [[ZOE]]);
  other.postMessage(server = [WONG]);
  await until(() => looks("@Mia Wong"));
  assert.ok(looks("@Mia Wong").includes("blue dress"));

  // a page asks for the list, and is answered late: after another one has saved
  wait = 60;
  change({ cast: server });
  wait = 0;
  other.postMessage(server = [MIA, WONG]);
  await pause(150);
  assert.ok(looks("@Mia").includes("red hair"), "a late answer does not bring the older list back");
  change({ cast: [WONG] }); // the late answer to a save that came before Mia's
  await until(() => looks("@Mia"));
  assert.ok(looks("@Mia").includes("red hair"));
  other.close();
});

test("a list that is gone from the page is forgotten", async () => {
  require("node:v8").setFlagsFromString("--expose-gc");
  const gc = require("node:vm").runInNewContext("gc"), kept = {};
  let calls = 0;
  watch(kept, () => calls++);
  for (let i = 0; i < 300; i++) { const list = { i }; watch(list, () => { calls += list.i < 300; }); }
  await pause(20); // a WeakRef holds what it points at until the task is over
  gc();
  calls = 0;
  change({ cast: [ZOE] });
  assert.strictEqual(calls, 1);
});
