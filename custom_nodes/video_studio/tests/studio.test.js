// The editor's connection to ComfyUI (shim.js), and edits that must not touch what the user locked or changed meanwhile.
const { test } = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const ops = require("../editor/studio/ops.js");
const templates = require("../editor/templates.js");

// ---------- shim.js on a page without a screen; time runs a thousand times faster ----------

function page(server) {
  const asked = [], store = new Map();
  const context = {
    URL, URLSearchParams, Response, AbortSignal, AbortController, crypto, Event, EventTarget, console, setTimeout: (work, ms) => setTimeout(work, ms / 1000),
    location: { href: "http://localhost:8188/video_studio/editor/index.html?project=abc", search: "?project=abc" },
    localStorage: { setItem: (key, value) => store.set(key, value), removeItem: (key) => store.delete(key) },
    innerWidth: 1200,
    fetch: async (url, init = {}) => {
      asked.push(`${init.method || "GET"} ${url}`);
      return server(url, init, asked.length);
    },
  };
  context.window = context;
  vm.createContext(context);
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../editor/studio/shim.js"), "utf8"), context);
  return { studio: vm.runInContext("Studio", context), fetch: context.fetch, asked, context };
}
const json = (value, status = 200) => new Response(JSON.stringify(value), { status });
const lost = () => { throw new TypeError("Failed to fetch"); };

test("a project that cannot be opened is reported, and only after the answer", async () => {
  for (const [answer, wanted] of [[() => json({ clips: [] }), true], [() => json({ error: "gone" }, 404), false], [lost, false]]) {
    const { studio, context } = page(answer), first = context.window.fetch("/api/project");
    let known = null;
    studio.opened.then((ok) => { known = ok; });
    assert.strictEqual(known, null);
    studio.release();
    assert.strictEqual(await studio.opened, wanted);
    assert.strictEqual((await first).ok, wanted);
  }
});

test("a long loss of the connection does not end the wait for work, and the page is told", async () => {
  const told = [], { studio } = page((url, init, count) => (count === 1 ? json({ job: "j" }) : count < 60 ? lost() : json({ lengths: [1] })));
  studio.onOffline = (off) => told.push(off);
  assert.deepStrictEqual(await studio.runJob("cut_to_beat", {}), { lengths: [1] });
  assert.ok(told.includes(true) && told.at(-1) === false);
});

test("other requests give up after a few tries with a message", async () => {
  const { studio, asked } = page(lost);
  await assert.rejects(studio.post("media_info", {}), /does not answer/);
  assert.strictEqual(asked.length, 7);
});

test("work whose answer was lost is never started twice", async () => {
  let queued = 0;
  const { studio } = page((url) => {
    if (url === "/api/prompt") { queued++; return lost(); }
    return queued ? json({ status: "pending" }) : json({}, 404);
  });
  await studio.queue({}, studio.uuid());
  assert.strictEqual(queued, 1);
});

test("work that never arrived is sent again, and a refusal is told at once", async () => {
  let count = 0;
  const again = page((url) => (url === "/api/prompt" ? (++count < 3 ? lost() : json({ prompt_id: "x" })) : json({}, 404)));
  await again.studio.queue({}, "id");
  assert.strictEqual(count, 3);
  const refused = page(() => json({ error: { message: "Value not in list" } }, 400));
  await assert.rejects(refused.studio.queue({}, "id"), /Value not in list/);
  assert.strictEqual(refused.asked.length, 1);
});

test("a stopped wait ends at once, also without a connection", async () => {
  const stop = new AbortController(), { studio } = page((url, { signal }) => (signal?.aborted ? Promise.reject(signal.reason) : lost()));
  const waiting = studio.json("/api/jobs/x", { patient: true, signal: stop.signal });
  setTimeout(() => stop.abort(), 20);
  await assert.rejects(waiting, { name: "AbortError" });
});

// ---------- locked lanes and changed clips ----------

const MEDIA = [{ id: "v", src: "/a.mp4", kind: "video", duration: 20, audioChannels: 2 }, { id: "m", src: "/m.mp3", kind: "audio", duration: 60, audioChannels: 2 }];
const clip = (id, start, duration, more = {}) => ({ id, mediaId: "v", kind: "video", track: "V1", start, in: 2, duration, name: id, props: {}, keyframes: {}, ...more });
const make = (...clips) => ({ name: "t", width: 640, height: 360, fps: 24, media: structuredClone(MEDIA), clips, markers: [] });
const title = (id, start, duration, more) => clip(id, start, duration, { mediaId: null, kind: "text", track: "V2", in: 0, props: { text: id }, ...more });
const song = (more) => clip("music", 0, 10, { mediaId: "m", kind: "audio", track: "A1", in: 0, ...more });
const byId = (doc, id) => doc.clips.find((item) => item.id === id);

test("own presets are kept under a name in any script, and never take the place of a built-in one", async () => {
  const kept = [];
  const { fetch, context } = page((url, init) => {
    if (init.method === "POST") kept.push(JSON.parse(init.body).item);
    return json(init.method === "POST" ? { name: kept.at(-1).name, file: "x" } : [...kept, { id: "damaged" }]);
  });
  context.FableCutTemplates = templates;
  const keys = { opacity: [{ t: 0, v: 0 }, { t: 1, v: 1 }] }, builtIn = templates.PRESETS[0];
  for (const name of ["मेरो फेड", "日本", builtIn.name]) {
    const preset = templates.normalizePreset({ name, anchor: "in", length: 1, keys });
    assert.strictEqual((await fetch("/api/presets", { method: "POST", body: JSON.stringify({ preset }) })).status, 200, name);
  }
  const found = await (await fetch("/api/presets")).json();
  assert.deepStrictEqual(found.map(({ name }) => name), ["मेरो फेड", "日本", `${builtIn.name} (saved)`]); // the damaged one is left out
  assert.strictEqual(new Set([...templates.PRESETS, ...found].map(({ id }) => id)).size, templates.PRESETS.length + 3);
});

test("a preset or a noise request the server refuses is told in its words", async () => {
  const { fetch, context } = page(() => json({ error: "This file has no sound" }, 400));
  context.FableCutTemplates = templates;
  for (const [path, body] of [["/api/presets", { preset: { id: "a", name: "A" } }], ["/api/denoise", { src: "/a", amount: "light" }]]) {
    const reply = await fetch(path, { method: "POST", body: JSON.stringify(body) });
    assert.deepStrictEqual([reply.ok, (await reply.json()).error], [false, "This file has no sound"], path);
  }
});

test("an edit never changes a locked clip or lane", () => {
  const doc = { ...make(clip("a", 0, 5), clip("b", 5, 5), title("t", 6, 1), song()), lockedTracks: ["V1"] };
  for (const edit of [{ op: "remove", ids: ["a"] }, { op: "speed", ids: ["b"], value: 2 }, { op: "volume", ids: ["a"], value: 0 }, { op: "transition", ids: ["b"], name: "dissolve", seconds: 1 }]) {
    const { doc: after, notes } = ops.apply(doc, [edit, { op: "music_volume", value: 0.5 }]);
    assert.deepStrictEqual([after.clips.filter((item) => item.track === "V1"), notes.length, byId(after, "music").props.volume], [doc.clips.slice(0, 2), 1, 0.5], edit.op);
    assert.match(notes[0], /locked/);
  }
  const single = make(clip("a", 0, 5), clip("b", 5, 5, { locked: true }));
  assert.strictEqual(ops.apply(single, [{ op: "remove", ids: ["a"] }]).notes.length, 1); // b would move
  const music = { ...make(clip("a", 0, 5), clip("b", 5, 5), song()), lockedTracks: ["A1"] };
  const { doc: after, notes } = ops.apply(music, [{ op: "remove", ids: ["a"] }]); // locked music stays as it is and does not stop other work
  assert.deepStrictEqual([notes, byId(after, "music"), after.clips.length], [[], byId(music, "music"), 2]);
});

test("the result of a clip tool lands on what the clip shows now", () => {
  const was = { src: "/a.mp4", in: 2, seconds: 5 }, media = { name: "n", src: "/new.mp4", kind: "video", duration: 5, audioChannels: 2 };
  const replace = (now, more = was) => ops.replaceShot(make(now), "a", media, null, more);
  assert.deepStrictEqual([replace(clip("a", 0, 5)).in, replace(clip("a", 0, 5)).duration], [0, 5]);
  const trimmed = replace(clip("a", 0, 3, { in: 4 })); // the user cut 2 s off its beginning meanwhile
  assert.deepStrictEqual([trimmed.in, trimmed.duration], [2, 3]);
  const fast = replace(clip("a", 0, 1, { in: 5, props: { speed: 2 } }));
  assert.deepStrictEqual([fast.in, fast.duration], [3, 1]);
  for (const now of [clip("a", 0, 5, { in: 0 }), clip("a", 0, 9), clip("a", 0, 5, { mediaId: "m" })]) { // it shows something else than the tool worked on
    const doc = make(now), before = structuredClone(doc);
    assert.throws(() => ops.replaceShot(doc, "a", media, null, was), /changed while/);
    assert.deepStrictEqual(doc, before);
  }
});

test("a trim takes what lies on the shot along", () => {
  const doc = make(clip("a", 0, 6), clip("b", 6, 4), title("early", 0.2, 1), title("middle", 3, 1), title("late", 5, 0.9), title("next", 7, 1));
  const { doc: after } = ops.apply(doc, [{ op: "trim", ids: ["a"], start: 2, end: 4.5 }]);
  assert.deepStrictEqual(after.clips.filter((item) => item.kind === "text").map((item) => [item.id, item.start]), [["middle", 1], ["next", 3.5]]);
});

test("the user's own fade of the sound is never taken for ours", () => {
  const own = [{ t: 3, v: 1, ease: "linear" }, { t: 5, v: 0, ease: "linear" }];
  const doc = make(clip("a", 0, 5, { keyframes: { volume: own } }), clip("b", 5, 5), clip("c", 10, 5));
  const joined = ops.apply(doc, [{ op: "transition", ids: ["b", "c"], name: "dissolve", seconds: 1 }]).doc;
  assert.deepStrictEqual(byId(joined, "a").keyframes.volume, own);
  assert.strictEqual(byId(joined, "b").keyframes.volume.length, 2);
  const back = ops.apply(joined, [{ op: "transition", ids: ["b", "c"], name: "none", seconds: 0 }]).doc;
  assert.deepStrictEqual([byId(back, "a").keyframes.volume, byId(back, "b").keyframes.volume], [own, undefined]);
});

test("a shot that becomes the first one does not slide in over black", () => {
  const slide = { type: "slide-left", duration: 0.5 }; // without our mark, as in a video made by a workflow or by hand
  const doc = make(clip("a", 0, 5, { transitionIn: { type: "fade", duration: 1 } }), clip("b", 4.5, 5, { transitionIn: slide }), clip("c", 9, 5, { transitionIn: slide }));
  for (const edit of [{ op: "order", ids: ["b", "a", "c"] }, { op: "remove", ids: ["a"] }]) {
    const { doc: after, notes } = ops.apply(doc, [edit]);
    assert.deepStrictEqual([notes, byId(after, "b").start, byId(after, "b").transitionIn, byId(after, "c").transitionIn], [[], 0, undefined, slide], edit.op);
  }
  assert.deepStrictEqual(byId(ops.apply(doc, [{ op: "remove", ids: ["c"] }]).doc, "a").transitionIn, { type: "fade", duration: 1 }); // the user's own beginning
});

const places = (doc) => ops.shots(doc).map((item) => [item.id, item.start]);

test("compositions and title cards keep their place in the row of shots", () => {
  const comp = (id, start, duration) => ({ ...clip(id, start, duration), mediaId: null, compId: "x", kind: "comp", in: 0 });
  const doc = make(clip("a", 0, 5), clip("b", 5, 5), comp("c", 10, 5), clip("d", 15, 5));
  assert.deepStrictEqual(places(ops.apply(doc, [{ op: "remove", ids: ["a"] }]).doc), [["b", 0], ["c", 5], ["d", 10]]);
  const last = make(clip("a", 0, 5), comp("c", 5, 5));
  assert.strictEqual(ops.addShot(last, { name: "n", src: "/n.mp4", kind: "video", duration: 5 }, { at: 7 }).start, 10);
  const { doc: fast, notes } = ops.apply(doc, [{ op: "speed", ids: ["a", "b", "c", "d"], value: 2 }]);
  assert.deepStrictEqual([notes, places(fast), byId(fast, "c").props.speed], [[], [["a", 0], ["b", 2.5], ["c", 5], ["d", 10]], undefined]);
  assert.match(ops.apply(doc, [{ op: "speed", ids: ["c"], value: 2 }]).notes[0], /only videos/);
  const cards = make(clip("a", 0, 5), title("card", 5, 2, { track: "V1" }), clip("b", 7, 5));
  assert.deepStrictEqual(places(ops.apply(cards, [{ op: "trim", ids: ["a"], start: 0, end: 3 }]).doc), [["a", 0], ["b", 5]]);
  assert.strictEqual(byId(ops.apply(cards, [{ op: "trim", ids: ["a"], start: 0, end: 3 }]).doc, "card").start, 3);
  assert.deepStrictEqual(places(ops.apply(cards, [{ op: "remove_titles" }]).doc), [["a", 0], ["b", 5]]);
});

const all = (doc) => doc.clips.map((item) => [item.id, item.start, ops.end(item)]);

test("a title that lies over a shot on the same lane moves with that shot, and makes no hole", () => {
  for (const track of ["V1", "V2"]) {
    const doc = make(...[clip("a", 0, 10), clip("b", 10, 5), clip("c", 15, 5), title("t", 2, 4)].map((item) => ({ ...item, track })));
    assert.deepStrictEqual(all(ops.apply(doc, [{ op: "trim", ids: ["c"], start: 0, end: 4 }]).doc), [["a", 0, 10], ["b", 10, 15], ["c", 15, 19], ["t", 2, 6]]);
    assert.deepStrictEqual(all(ops.apply(doc, [{ op: "order", ids: ["b", "a", "c"] }]).doc), [["a", 5, 15], ["b", 0, 5], ["c", 15, 20], ["t", 7, 11]]);
    assert.strictEqual(ops.addShot(doc, { name: "n", src: "/n.mp4", kind: "video", duration: 5 }).start, 20);
    assert.deepStrictEqual(all(doc).slice(0, 4), [["a", 0, 10], ["b", 10, 15], ["c", 15, 20], ["t", 2, 6]]);
  }
});

test("title cards keep their places when the shots get a new order", () => {
  const card = (id, start) => title(id, start, 3, { track: "V1" }), doc = make(card("intro", 0), clip("a", 3, 5), clip("b", 8, 4), card("end", 12));
  assert.deepStrictEqual(ops.row(ops.apply(doc, [{ op: "order", ids: ["a", "b"] }]).doc).map((item) => item.id), ["intro", "a", "b", "end"]);
  assert.deepStrictEqual(all(ops.apply(doc, [{ op: "order", ids: ["b", "a"] }]).doc), [["intro", 0, 3], ["a", 7, 12], ["b", 3, 7], ["end", 12, 15]]);
  // a caption finds its shot wherever that is now
  const { doc: told } = ops.apply(doc, [{ op: "order", ids: ["b", "a"] }, { op: "title", text: "A", over: "a", start: 0, duration: 2, frames: [] }]);
  assert.strictEqual(told.clips.at(-1).start, 7);
});

test("removing the titles removes nothing else, and two voices never speak at once", () => {
  const voice = (id, start, more) => clip(id, start, 3, { kind: "audio", track: "A2", props: { studio: { voice: "v" } }, ...more }), card = (id, start, more) => title(id, start, 4, { track: "V1", ...more });
  const remove = (...clips) => { const { doc, notes } = ops.apply(make(...clips), [{ op: "remove_titles" }]); assert.deepStrictEqual(notes, []); return all(doc); };
  assert.deepStrictEqual(remove(card("intro", 0), clip("a", 4, 5), voice("v1", 5), title("t", 5, 1)), [["a", 0, 5], ["v1", 1, 4]]);
  for (const kept of [voice("on", 0.5), clip("on", 0.5, 3, { track: "V2" })]) { // the time of the card stays
    assert.deepStrictEqual(remove(card("intro", 0), kept, clip("a", 4, 5), voice("v1", 5), card("end", 9)), [["on", 0.5, 3.5], ["a", 4, 9], ["v1", 5, 8]]);
  }
});

test("a caption ends with its shot when the cuts move to the beat", () => {
  const doc = make(clip("a", 0, 5), clip("b", 5, 5), title("t1", 0, 4.5, { keyframes: { opacity: [{ t: 0, v: 0 }, { t: 4.5, v: 1 }] } }), title("t2", 5, 2));
  ops.setLengths(doc, { a: 3, b: 4 });
  assert.deepStrictEqual(all(doc), [["a", 0, 3], ["b", 3, 7], ["t1", 0, 3], ["t2", 3, 5]]);
  assert.deepStrictEqual(byId(doc, "t1").keyframes.opacity.map((key) => key.t), [0, 3]); // it still fades
  // two captions are never seen at once, but a title that the user let go on into the transition still does
  const { doc: mixed } = ops.apply(make(clip("a", 0, 5), clip("b", 5, 5), clip("c", 10, 5)), [{ op: "transition", ids: ["b", "c"], name: "dissolve", seconds: 0.5 }]);
  mixed.clips.push(title("t1", 0, 4.5), title("t2", 4.5, 4.5), title("wide", 4.5, 5, { track: "V3" }));
  ops.setLengths(mixed, { a: 4, b: 3 });
  assert.deepStrictEqual(all(mixed), [["a", 0, 4], ["b", 3.5, 6.5], ["c", 6, 11], ["t1", 0, 3.5], ["t2", 3.5, 6], ["wide", 3.5, 6.5]]);
});

const { maskAt } = require("../editor/mask.js"), { itemAt, positionAt } = require("../editor/motion.js");
const near = (a, b, far = 0.01) => assert.ok(Math.abs(a - b) < far, `${a} is not ${b}`);

test("shapes go on as before after a cut, also when only some of their values have a key", () => {
  const shape = { type: "rect", x: 0, y: 0, w: 100, h: 100, keys: [{ t: 0, x: 0, y: 0 }, { t: 2, y: 50 }, { t: 4, x: 400, ease: "ease-in" }, { t: 5, y: 90, ease: "linear" }] };
  const doc = make(clip("a", 0, 5, { props: { shapes: [shape, { type: "group", items: [structuredClone(shape)] }] } }));
  for (const at of [1, 2.5]) {
    const [, { props }] = ops.shots(ops.apply(doc, [{ op: "split", ids: ["a"], at }]).doc);
    for (const cut of [props.shapes[0], props.shapes[1].items[0]]) {
      for (let t = at; t < 5; t += 0.05) for (const value of ["x", "y"]) near(itemAt(cut, t - at)[value], itemAt(shape, t)[value], 1.5);
    }
  }
});

test("a drawn path keeps its bends after a cut", () => {
  const x = [{ t: 0, v: -600, pout: 200 }, { t: 3, v: 600, pin: -200, pout: 100 }, { t: 5, v: 0, pin: 50 }], y = [{ t: 0, v: 200, pout: -600 }, { t: 3, v: 200, pin: -600, pout: 300 }, { t: 5, v: 0, pin: 80 }];
  const doc = make(clip("a", 0, 5, { keyframes: { x, y } })), whole = doc.clips[0];
  for (const at of [1.5, 3, 4]) {
    const [first, second] = ops.shots(ops.apply(doc, [{ op: "split", ids: ["a"], at }]).doc);
    for (let t = 0; t < 5; t += 1 / 24) {
      const now = t < at ? positionAt(first, t) : positionAt(second, t - at), right = positionAt(whole, t);
      near(now.x, right.x, 6);
      near(now.y, right.y, 6);
    }
  }
});

test("everything that moves in a clip keeps its place in the picture at another speed", () => {
  const keys = () => [{ t: 0, x: 0 }, { t: 4, x: 1 }], shape = () => ({ type: "rect", keys: keys() });
  const props = { masks: [{ shape: "ellipse", keys: keys() }], shapes: [shape(), { type: "group", items: [shape()] }], tracks: [{ id: "k", samples: [[0, 0.1, 0.1], [4, 0.9, 0.9]] }] };
  const [{ props: now, duration }] = ops.apply(make(clip("a", 0, 4, { props })), [{ op: "speed", ids: ["a"], value: 2 }]).doc.clips;
  const times = [now.masks[0].keys, now.shapes[0].keys, now.shapes[1].items[0].keys].map((list) => list.map((key) => key.t));
  assert.deepStrictEqual([duration, times, now.tracks[0].samples.map((sample) => sample[0])], [2, [[0, 2], [0, 2], [0, 2]], [0, 2]]);
});

test("a cut goes through curves and moving masks without a jump", () => {
  const { mediaTimeAt, kfChannel } = require("../editor/edit-ops.js");
  const mask = { shape: "ellipse", mode: "add", x: 0, y: 3, w: 8, h: 8, scale: 1, rotation: 0, feather: 0, expand: 0, opacity: 1, keys: [{ t: 0, x: 0 }, { t: 5, x: 5 }] };
  const curves = { speed: [{ t: 0, v: 1 }, { t: 5, v: 4 }], scale: [{ t: 1, v: 1 }, { t: 3, v: 2, ease: "ease-in" }, { t: 4, v: 1 }] }; // without a name it is the editor's own curve
  const doc = make(clip("a", 0, 5, { in: 0, keyframes: curves, props: { masks: [mask] } })), whole = doc.clips[0];
  for (const at of [0.7, 2, 3, 4.2]) {
    const [first, second] = ops.shots(ops.apply(doc, [{ op: "split", ids: ["a"], at }]).doc);
    near(mediaTimeAt(first, ops.end(first)), second.in);
    near(mediaTimeAt(second, ops.end(second)), mediaTimeAt(whole, 5));
    for (let t = 0; t < 5; t += 0.05) near(t < at ? kfChannel(first, "scale", t) : kfChannel(second, "scale", t - at), kfChannel(whole, "scale", t));
    for (let t = at; t < 5; t += 0.05) near(maskAt(second.props.masks[0], t - at).x, maskAt(mask, t).x, 0.02);
  }
  const { doc: cut } = ops.apply(doc, [{ op: "trim", ids: ["a"], start: 1, end: 5 }]);
  near(mediaTimeAt(cut.clips[0], 4), mediaTimeAt(whole, 5));
  assert.deepStrictEqual(cut.clips[0].keyframes.scale.map((key) => key.t), [0, 2, 3, 4]); // nothing to cut through: the user's own keys stay
});

test("a clip with a speed curve keeps what it shows", () => {
  const { mediaTimeAt } = require("../editor/edit-ops.js");
  const last = (item) => mediaTimeAt(item, ops.end(item)), near = (a, b) => assert.ok(Math.abs(a - b) < 0.02, `${a} is not ${b}`);
  const ramp = () => ({ keyframes: { speed: [{ t: 0, v: 1, ease: "linear" }, { t: 5, v: 3, ease: "linear" }] } }); // shows 10 s in 5 s
  const doc = make(clip("a", 0, 5, ramp()), clip("b", 5, 5));
  near(last(byId(doc, "a")), 12);
  near(last(byId(ops.apply(doc, [{ op: "speed", ids: ["a"], value: 2 }]).doc, "a")), 12);
  const cut = ops.apply(doc, [{ op: "split", ids: ["a"], at: 2 }]).doc, [first, second] = ops.shots(cut);
  near(last(first), second.in);
  near(last(second), 12);
  const better = structuredClone(doc), was = { src: "/a.mp4", in: 2, seconds: 10 };
  ops.replaceShot(better, "a", { name: "n", src: "/n.mp4", kind: "video", duration: 10 }, null, was);
  near(last(byId(better, "a")), 10);
  assert.strictEqual(byId(better, "a").duration, 5);
  const short = structuredClone(doc);
  assert.throws(() => ops.replaceShot(short, "a", { name: "n", src: "/n.mp4", kind: "video", duration: 5 }, null, { ...was, seconds: 5 }), /changed while/);
  ops.replaceShot(short, "a", { name: "n", src: "/n.mp4", kind: "video", duration: 5 }, { prompt: "p", quality: "small" }); // made anew
  assert.ok(last(byId(short, "a")) <= 5.01 && !byId(short, "a").keyframes.speed);
});

test("a fade through black goes away with its second shot", () => {
  const faded = ops.apply(make(clip("a", 0, 5), clip("b", 5, 5), clip("c", 10, 5)), [{ op: "transition", ids: ["b"], name: "fade", seconds: 1 }]).doc;
  assert.strictEqual(byId(faded, "a").transitionOut.type, "fade");
  assert.strictEqual(byId(ops.apply(faded, [{ op: "remove", ids: ["b"] }]).doc, "a").transitionOut, undefined);
});

// ---------- by hand on the timeline: paste, duplicate, freeze, and one speed for a picture and its sound ----------

const film = { id: "f", src: "/f", name: "f", kind: "video", duration: 60, audioChannels: 2 };
const piece = (id, track, start, duration, more = {}) => ({ id, mediaId: "f", kind: track[0] === "A" ? "audio" : "video", track, start, in: 1, duration, name: id, props: {}, keyframes: {}, ...more });
const timeline = (...clips) => ({ width: 100, height: 100, media: [structuredClone(film)], clips, tracks: ["V3", "V2", "V1", "A1", "A2"].map((id) => ({ id, kind: id[0] === "V" ? "video" : "audio" })), lockedTracks: [] });
const stop = (clip) => clip.start + clip.duration, meets = (a, b) => a.track === b.track && a.start < stop(b) - 2e-3 && b.start < stop(a) - 2e-3;
const by = (doc, id) => doc.clips.find((clip) => clip.id === id);
const linked = (id, start, duration, more = {}) => [piece(id, "V1", start, duration, { linkGroup: `lg_${id}`, ...more }), piece(`${id}s`, "A1", start, duration, { linkGroup: `lg_${id}` })];

test("pasted clips cover nothing, keep their distances and the order of their lanes, and are linked only to each other", () => {
  let seed = 7;
  const next = (n) => (seed = (seed * 16807) % 2147483647) % n;
  for (let round = 0; round < 300; round++) {
    const clips = Array.from({ length: 2 + next(8) }, (_, i) => piece(`c${i}`, ["V1", "V2", "V3", "A1", "A2"][next(5)], next(200) / 10, 0.5 + next(60) / 10, { linkGroup: next(2) ? `g${next(3)}` : undefined, parent: next(3) ? undefined : `c${next(3)}`, locked: !next(4) || undefined }));
    const doc = timeline(...clips), was = structuredClone(doc), chosen = clips.filter((_, i) => i === 0 || next(2)), at = next(250) / 10;
    if (!next(3)) doc.lockedTracks = ["V2"];
    const done = ops.attempt(doc, (draft) => ops.paste(draft, structuredClone(chosen), at)), made = done.clips.filter(({ id }) => !by(was, id));
    assert.deepStrictEqual(doc.clips, was.clips);
    assert.deepStrictEqual(done.clips.filter(({ id }) => by(was, id)), was.clips);
    assert.strictEqual(made.length, chosen.length);
    assert.strictEqual(new Set(done.clips.map(({ id }) => id)).size, done.clips.length);
    assert.ok(Math.abs(Math.min(...made.map((clip) => clip.start)) - at) < 1e-3);
    const from = Math.min(...chosen.map((clip) => clip.start)), height = (clip) => Number(clip.track.slice(1));
    made.forEach((clip, i) => {
      assert.ok(Math.abs(clip.start - at - (chosen[i].start - from)) < 1e-3 && clip.duration === chosen[i].duration && !clip.locked);
      assert.ok(done.tracks.some(({ id, kind }) => id === clip.track && (kind === "audio") === (clip.kind === "audio")) && !doc.lockedTracks.includes(clip.track));
      assert.ok(!was.clips.some((old) => meets(old, clip)), "it lies on a clip that was there");
      assert.ok(height(clip) >= height(chosen[i]));
      assert.ok(!was.clips.some((old) => old.linkGroup && old.linkGroup === clip.linkGroup));
      if (clip.parent) assert.ok(by(done, clip.parent) && (!chosen.some(({ id }) => id === chosen[i].parent) || !by(was, clip.parent)));
      made.forEach((other, k) => {
        assert.strictEqual(!!clip.linkGroup && clip.linkGroup === other.linkGroup, !!chosen[i].linkGroup && chosen[i].linkGroup === chosen[k].linkGroup);
        if (clip.kind === other.kind) assert.strictEqual(Math.sign(height(clip) - height(other)), Math.sign(height(chosen[i]) - height(chosen[k])));
      });
    });
  }
});

test("a repeated shot stands right behind itself with its sound and title, and what follows makes room", () => {
  const doc = timeline(...linked("a", 0, 4), ...linked("b", 4, 3), piece("t", "V2", 5, 1, { kind: "text", mediaId: null })), done = ops.attempt(doc, (draft) => ops.duplicate(draft, ["a", "as"]));
  const made = done.clips.filter(({ id }) => !by(doc, id));
  assert.deepStrictEqual(made.map(({ track, start, duration }) => [track, start, duration]), [["V1", 4, 4], ["A1", 4, 4]]);
  assert.ok(made[0].linkGroup === made[1].linkGroup && made[0].linkGroup !== "lg_a");
  assert.deepStrictEqual(["a", "as", "b", "bs", "t"].map((id) => by(done, id).start), [0, 0, 8, 8, 9]);
  const title = ops.attempt(doc, (draft) => ops.duplicate(draft, ["t"])).clips.at(-1);
  assert.deepStrictEqual([title.track, title.start], ["V2", 6]);
  assert.throws(() => ops.attempt({ ...doc, clips: doc.clips.map((clip) => (clip.id === "b" ? { ...clip, locked: true } : clip)) }, (draft) => ops.duplicate(draft, ["a", "as"])), /locked/);
});

test("a freeze frame goes into the shot with the look of that moment", () => {
  const doc = timeline(...linked("a", 0, 4, { props: { saturation: 40 }, keyframes: { scale: [{ t: 0, v: 1, ease: "linear" }, { t: 4, v: 3, ease: "linear" }] } }), ...linked("b", 4, 3));
  const done = ops.attempt(doc, (draft) => ops.freeze(draft, "a", 1, { name: "still", src: "/still", kind: "image" })), row = ops.row(done), still = row[1];
  assert.deepStrictEqual(row.map(({ kind, start, duration }) => [kind, start, duration]), [["video", 0, 1], ["image", 1, 2], ["video", 3, 3], ["video", 6, 3]]);
  assert.deepStrictEqual([still.props.scale, still.props.saturation, still.keyframes, still.linkGroup], [1.5, 40, {}, undefined]);
  assert.strictEqual(row[2].in, 2);
  assert.throws(() => ops.attempt(doc, (draft) => ops.freeze(draft, "a", 4, { name: "still", src: "/still", kind: "image" })), /outside/);
});

test("the separated sounds of two shots blend with them, and a fade the user made stays", () => {
  const own = { type: "fade", duration: 0.3 }, doc = timeline(...linked("a", 0, 4), ...linked("b", 4, 4));
  by(doc, "as").transitionIn = own;
  const blended = ops.apply(doc, [{ op: "transition", ids: ["b"], name: "dissolve", seconds: 1 }]).doc;
  assert.deepStrictEqual([by(blended, "as").transitionOut, by(blended, "bs").transitionIn].map(({ type, duration }) => [type, duration]), [["fade", 1], ["fade", 1]]);
  assert.deepStrictEqual(by(blended, "as").transitionIn, own);
  const apart = ops.apply(blended, [{ op: "transition", ids: ["b"], name: "none", seconds: 1 }]).doc;
  assert.deepStrictEqual(apart.clips, doc.clips);
});

test("another speed changes picture and sound alike, and going back restores all of it", () => {
  const doc = timeline(...linked("a", 0, 4), ...linked("b", 4, 4)), fast = ops.apply(doc, [{ op: "speed", ids: ["a"], value: 2 }]).doc;
  assert.deepStrictEqual(["a", "as", "b", "bs"].map((id) => [by(fast, id).start, by(fast, id).duration, by(fast, id).props.speed ?? 1]), [[0, 2, 2], [0, 2, 2], [2, 4, 1], [2, 4, 1]]);
  const back = ops.apply(fast, [{ op: "speed", ids: ["a"], value: 1 }]).doc;
  assert.deepStrictEqual(["a", "as", "b", "bs"].map((id) => [by(back, id).start, by(back, id).duration]), [[0, 4], [0, 4], [4, 4], [4, 4]]);
});

test("a gap closes on its own lane: sound and titles go along, and a song below stays", () => {
  const song = piece("song", "A2", 0, 20), doc = timeline(...linked("a", 0, 4), ...linked("b", 6, 3), ...linked("c", 9, 2), piece("t", "V2", 6.5, 1, { kind: "text" }), piece("early", "V2", 1, 2, { kind: "text" }), song);
  const starts = (made) => Object.fromEntries(made.clips.map(({ id, start }) => [id, start]));
  for (const [track, at] of [["V1", 4], ["V1", 5.9], ["A1", 5]]) { // the gap in the sound is the gap in the picture
    assert.deepStrictEqual(starts(ops.attempt(doc, (draft) => ops.closeHole(draft, track, at))), { a: 0, as: 0, b: 4, bs: 4, c: 7, cs: 7, t: 4.5, early: 1, song: 0 });
  }
  assert.deepStrictEqual(starts(ops.attempt(doc, (draft) => ops.closeHole(draft, "V2", 4))), { ...starts(doc), t: 3 }); // only the title is on that lane
  const late = timeline(...linked("a", 2, 4), ...linked("b", 6, 3), piece("t", "V2", 7, 1, { kind: "text" }), piece("song", "A2", 0, 20));
  assert.deepStrictEqual(starts(ops.attempt(late, (draft) => ops.closeHole(draft, "V1", 1))), { a: 0, as: 0, b: 4, bs: 4, t: 5, song: 0 });
  for (const [track, at] of [["V1", 2], ["V1", 11.5], ["V3", 1], ["A2", 5]]) assert.throws(() => ops.attempt(doc, (draft) => ops.closeHole(draft, track, at)), /no gap/);
  assert.throws(() => ops.attempt({ ...doc, clips: doc.clips.map((clip) => (clip.id === "c" ? { ...clip, locked: true } : clip)) }, (draft) => ops.closeHole(draft, "V1", 5)), /locked/);
});

test("closing gaps one by one leaves a row without gaps, in the same order and with nothing on top of each other", () => {
  let seed = 11;
  const next = (n) => (seed = (seed * 16807) % 2147483647) % n;
  for (let round = 0; round < 200; round++) {
    let doc = timeline(), at = next(3);
    for (let i = 0; i < 2 + next(6); i++) {
      const length = 0.5 + next(40) / 10;
      doc.clips.push(...linked(`c${i}`, at, length));
      at = Math.round((at + length + (next(2) ? next(30) / 10 : 0)) * 1e4) / 1e4;
    }
    const was = structuredClone(doc.clips), pictures = () => doc.clips.filter(({ track }) => track === "V1");
    for (let left = 20; left; left--) {
      const row = pictures(), i = row.findIndex((clip, k) => clip.start - (k ? stop(row[k - 1]) : 0) > 0.01);
      if (i < 0) break;
      const from = i ? stop(row[i - 1]) : 0, by = row[i].start - from;
      const done = ops.attempt(doc, (draft) => ops.closeHole(draft, next(2) ? "V1" : "A1", from + by / 2));
      done.clips.forEach((clip, k) => near(clip.start, doc.clips[k].start - (k >= 2 * i ? by : 0), 1e-3));
      doc = done;
    }
    assert.deepStrictEqual(doc.clips.map(({ id, duration }) => [id, duration]), was.map(({ id, duration }) => [id, duration]));
    let time = 0;
    for (const clip of pictures()) { near(clip.start, time, 2e-3); near(by(doc, `${clip.id}s`).start, clip.start, 1e-3); time = stop(clip); }
  }
});

// ---------- what lies over a cut ----------

const text = (id, start, duration, more = {}) => piece(id, "V2", start, duration, { kind: "text", mediaId: null, in: 0, ...more });
const starts = (made) => Object.fromEntries(made.clips.map(({ id, start }) => [id, start]));
const close = (doc, track, at) => ops.attempt(doc, (draft) => ops.closeHole(draft, track, at));

test("everything that begins behind a gap moves up with the shots, also what reaches over a cut or past the end", () => {
  const doc = timeline(...linked("a", 0, 5), ...linked("b", 10, 5), ...linked("c", 15, 5), text("title", 12, 6), text("last", 18, 4), piece("broll", "V3", 13, 4), piece("effect", "A2", 14, 3), text("before", 3, 4), piece("song", "A3", 0, 20));
  const made = close(doc, "V1", 7);
  assert.deepStrictEqual(starts(made), { a: 0, as: 0, b: 5, bs: 5, c: 10, cs: 10, title: 7, last: 13, broll: 8, effect: 9, before: 3, song: 0 });
  assert.deepStrictEqual(made.clips.map(({ track }) => track), doc.clips.map(({ track }) => track));
  near(stop(by(made, "song")), 15); // it ended with the video
});

test("a logo over the whole video stays there and ends with it; a spoken text is never cut for that", () => {
  const doc = timeline(...linked("a", 0, 5), ...linked("b", 10, 5), text("logo", 0, 15), piece("voice", "A2", 0, 15, { props: { studio: { voice: "x" } } }));
  const closed = close(doc, "V1", 7);
  assert.deepStrictEqual([by(closed, "logo").start, by(closed, "logo").duration, by(closed, "voice").start, by(closed, "voice").duration], [0, 10, 0, 15]);
  const swapped = ops.attempt(timeline(...linked("a", 0, 5), ...linked("b", 5, 5), text("logo", 0, 10)), (draft) => ops.EDITS.order(draft, { ids: ["b", "a"] }));
  assert.deepStrictEqual([by(swapped, "logo").start, by(swapped, "logo").duration, by(swapped, "a").start], [0, 10, 5]);
});

test("in a new order a title goes with the shot it begins on, a long voice only with its shots together, and nothing is covered", () => {
  const doc = timeline(...linked("a", 0, 5), ...linked("b", 5, 5), ...linked("c", 10, 5), ...linked("d", 15, 5), text("t", 8, 4), text("mine", 1, 2), piece("voice", "A2", 1, 11, { props: { studio: { voice: "x" } } }));
  const order = (...ids) => ops.attempt(doc, (draft) => ops.EDITS.order(draft, { ids }));
  const back = order("b", "a", "c", "d"); // b 0-5 with the title at 3-7, a 5-10 with its own at 6-8
  assert.deepStrictEqual([by(back, "t").start, by(back, "mine").start, by(back, "voice").start], [3, 6, 1]);
  assert.ok(by(back, "t").track !== by(back, "mine").track, "one title lies on the other");
  assert.deepStrictEqual([by(order("d", "a", "b", "c"), "t").start, by(order("d", "a", "b", "c"), "voice").start], [13, 6]);
});

test("a caption that stays a moment longer than its shot belongs to it", () => {
  const caption = { props: { caption: true } }, doc = timeline(...linked("a", 0, 4), ...linked("b", 4, 3), text("cap", 5, 2.25, caption), text("next", 3.98, 1, caption));
  const swapped = ops.attempt(doc, (draft) => ops.EDITS.order(draft, { ids: ["b", "a"] }));
  near(by(swapped, "cap").start, 1);
  near(by(swapped, "next").start, 0, 0.03); // it begins a hair before its shot
  assert.deepStrictEqual(ops.attempt(doc, (draft) => ops.EDITS.remove(draft, { ids: ["b"] })).clips.map(({ id }) => id), ["a", "as"]);
});

test("a title that reaches into the next shot survives when its own shot goes, and stays with the next one", () => {
  const doc = timeline(...linked("a", 0, 4), ...linked("b", 4, 3), ...linked("c", 7, 5), text("t", 6, 4));
  assert.deepStrictEqual(starts(ops.attempt(doc, (draft) => ops.EDITS.remove(draft, { ids: ["b"] }))), { a: 0, as: 0, c: 4, cs: 4, t: 4 });
});

test("ripple delete takes out only what was chosen, and all that comes behind moves up by its length", () => {
  const doc = timeline(...linked("a", 1, 4), ...linked("b", 7, 3), ...linked("c", 10, 2), ...linked("d", 14, 5), text("on", 8, 1), text("t", 15, 6), piece("song", "A2", 0, 30));
  const ripple = (...ids) => starts(ops.attempt(doc, (draft) => ops.ripple(draft, ids.flatMap((id) => [id, `${id}s`]))));
  assert.deepStrictEqual(ripple("b"), { a: 1, as: 1, c: 7, cs: 7, d: 11, ds: 11, on: 8, t: 12, song: 0 }); // the holes that were there stay
  assert.deepStrictEqual(ripple("b", "c"), { a: 1, as: 1, d: 9, ds: 9, on: 8, t: 10, song: 0 });
  assert.deepStrictEqual(ripple("a"), { b: 3, bs: 3, c: 6, cs: 6, d: 10, ds: 10, on: 4, t: 11, song: 0 });
  assert.deepStrictEqual(ripple("d"), { a: 1, as: 1, b: 7, bs: 7, c: 10, cs: 10, on: 8, t: 15, song: 0 });
  assert.throws(() => ops.attempt({ ...doc, clips: doc.clips.map((clip) => (clip.id === "d" ? { ...clip, locked: true } : clip)) }, (draft) => ops.ripple(draft, ["b", "bs"])), /locked/);
});

test("with any titles and effects, a closed gap moves all that begins behind it alike, leaves the rest, and covers nothing", () => {
  let seed = 5;
  const next = (n) => (seed = (seed * 16807) % 2147483647) % n;
  for (let round = 0; round < 300; round++) {
    const doc = timeline(), hole = 1 + next(4);
    let at = 0;
    const count = 2 + next(5), empty = 1 + next(count - 1);
    let from = 0;
    for (let i = 0; i < count; i++) {
      if (i === empty) { from = at; at += hole; }
      const length = 1 + next(40) / 10;
      doc.clips.push(...linked(`c${i}`, at, length));
      at = Math.round((at + length) * 1e4) / 1e4;
    }
    for (const track of ["V2", "V3", "A2"]) for (let time = next(50) / 10; time < at - 1; time += 0.5 + next(60) / 10) {
      const length = 0.3 + next(50) / 10;
      doc.clips.push(piece(`${track}-${time}`, track, Math.round(time * 1e4) / 1e4, length, track === "A2" ? { props: { studio: { voice: "x" } } } : { kind: "text", mediaId: null }));
      time += length;
    }
    const made = close(doc, "V1", from + hole / 2), was = (clip) => by(doc, clip.id);
    for (const clip of made.clips) {
      const behind = was(clip).start > from + hole - 1e-3, into = !behind && was(clip).start > from - 0.04 && stop(was(clip)) > from + hole + 0.05; // from the hole into the next shot
      near(clip.start, into ? from : was(clip).start - (behind ? hole : 0), 2e-3);
      if (into) continue;
      const over = was(clip).track !== "A2" && !behind && Math.abs(stop(was(clip)) - at) < 0.5; // it lay over the hole and to the end of the video
      near(stop(clip), stop(was(clip)) - (behind || over ? hole : 0), 3e-3);
    }
    const over = (a, b) => a !== b && meets(a, b);
    for (const clip of made.clips) assert.ok(!made.clips.some((other) => over(clip, other)), `round ${round}: ${clip.id} lies on another clip`);
  }
});

test("a cut and a trim keep every movement as it was, however often, and the rest comes back when the clip is made longer", () => {
  const { shiftKF, kfChannel } = require("../editor/edit-ops.js");
  let seed = 3;
  const next = (n) => (seed = (seed * 16807) % 2147483647) % n, eases = ["linear", "ease-in", "ease-out", undefined];
  for (let round = 0; round < 300; round++) {
    let time = -1;
    const keys = Array.from({ length: 1 + next(5) }, () => ({ t: (time += 0.2 + next(20) / 10), v: next(100) / 10, ease: eases[next(4)] })), whole = { keyframes: { scale: keys } };
    let from = 0, length = 10, part = whole;
    for (let cuts = 1 + next(3); cuts; cuts--) {
      const head = next(Math.floor(length * 5)) / 10, left = Math.max(0.2, (length - head) * (0.3 + next(7) / 10));
      part = { keyframes: shiftKF(part.keyframes, head, left) };
      from += head;
      length = left;
      for (let s = 0; s <= 20; s++) near(kfChannel(part, "scale", length * s / 20, 1), kfChannel(whole, "scale", from + length * s / 20, 1), 2e-3);
    }
  }
  const zoom = { scale: [{ t: 1, v: 1 }, { t: 4, v: 2 }, { t: 9, v: 3 }] };
  assert.deepStrictEqual(shiftKF(shiftKF(zoom, 0, 2.5), 0, 10), zoom);
  assert.strictEqual(shiftKF(undefined, 1, 2), undefined);
  const { fitTimed } = require("../editor/beats.js"); // Re-cut to the beat
  assert.deepStrictEqual(fitTimed({ keyframes: zoom, transitionIn: { type: "fade", duration: 3 } }, 2.5), { transitionIn: { type: "fade", duration: 2.5 } });
});

// ---------- round ten: what a second attack found ----------

const row3 = () => [...linked("a", 0, 4), ...linked("b", 4, 4), ...linked("c", 8, 4)], sound = (id, track, start, duration, more = {}) => piece(id, track, start, duration, { mediaId: "f2", ...more });
const film2 = (...clips) => { const doc = timeline(...clips); doc.media.push({ ...structuredClone(film), id: "f2", src: "/f2" }); return doc; };
const spans = (doc, ...ids) => ids.map((id) => { const clip = by(doc, id); return clip ? [clip.start, Math.round(stop(clip) * 1e3) / 1e3] : null; });
const edit = (doc, run) => ops.attempt(doc, run), twice = (id) => (draft) => ops.duplicate(draft, [id, `${id}s`]), taken = (id) => (draft) => ops.ripple(draft, [id, `${id}s`]), order = (...ids) => (draft) => ops.EDITS.order(draft, { ids });

test("an unlinked sound that reaches over the cut stays in step with its picture, and an effect with the shot it begins on", () => {
  const doc = film2(...linked("a", 0, 4), piece("b", "V1", 4, 3.5), piece("bs", "A1", 4, 4.5), ...linked("c", 7.5, 4), sound("whoosh", "A2", 7, 1));
  assert.deepStrictEqual(spans(edit(doc, order("b", "a", "c")), "b", "bs", "whoosh"), [[0, 3.5], [0, 4.5], [3, 4]]);
  assert.deepStrictEqual(spans(edit(doc, twice("a")), "b", "bs", "whoosh"), [[8, 11.5], [8, 12.5], [11, 12]]);
});

test("a short effect that hangs over the end keeps its length and goes with its shot", () => {
  const doc = film2(...linked("a", 0, 4), ...linked("b", 4, 3), ...linked("c", 7, 3), sound("bang", "A2", 8.3, 2));
  assert.deepStrictEqual([twice("a"), order("b", "a", "c"), taken("b")].map((run) => spans(edit(doc, run), "bang")[0]), [[12.3, 14.3], [8.3, 10.3], [5.3, 7.3]]);
});

test("without the first or the last shot, or a gap at the start, song and logo end with the video and the end title follows it", () => {
  const doc = film2(...row3(), text("ta", 1, 3), text("tb", 5.5, 2), text("theend", 12, 2), text("logo", 0, 12, { track: "V3" }), sound("song", "A2", 0, 12));
  const first = edit(doc, taken("a")), last = edit(doc, taken("c"));
  assert.deepStrictEqual(spans(first, "b", "c", "logo", "song", "theend", "tb"), [[0, 4], [4, 8], [0, 8], [0, 8], [8, 10], [1.5, 3.5]]);
  assert.notStrictEqual(by(first, "ta").track, by(first, "tb").track);
  assert.deepStrictEqual(spans(last, "a", "b", "logo", "song", "theend"), [[0, 4], [4, 8], [0, 8], [0, 8], [8, 10]]);
  const late = film2(...linked("a", 2, 4), ...linked("b", 6, 4), text("logo", 0, 10), sound("song", "A2", 0, 10));
  assert.deepStrictEqual(spans(close(late, "V1", 1), "a", "b", "logo", "song"), [[0, 4], [4, 8], [0, 8], [0, 8]]);
});

test("titles on black go with the shots when one is repeated, made shorter, moved or removed, and a title in an older gap stays in it", () => {
  const doc = film2(...linked("a", 0, 4), ...linked("b", 4, 4), ...linked("c", 11, 4), text("chapter", 8.3, 2.4), text("theend", 15, 2));
  assert.deepStrictEqual(spans(edit(doc, twice("a")), "b", "c", "chapter", "theend"), [[8, 12], [15, 19], [12.3, 14.7], [19, 21]]);
  assert.deepStrictEqual(spans(edit(doc, taken("b")), "c", "chapter", "theend"), [[7, 11], [4.3, 6.7], [11, 13]]);
  assert.deepStrictEqual(spans(edit(doc, (draft) => ops.EDITS.trim(draft, { ids: ["a"], start: 0, end: 2 })), "c", "chapter", "theend"), [[9, 13], [6.3, 8.7], [13, 15]]);
  assert.deepStrictEqual(spans(edit(doc, (draft) => ops.EDITS.remove(draft, { ids: ["c"] })), "theend")[0][0] <= 11, true);
});

test("nothing lies on another clip afterwards, captions go with their shot, and no hidden lane is used", () => {
  const caption = (id, start) => text(id, start, 1.8, { props: { caption: true } }), captions = film2(...row3(), caption("b1", 4.2), caption("b2", 6), caption("c1", 8.2), caption("c2", 10));
  const cut = edit(captions, taken("b"));
  assert.deepStrictEqual(spans(cut, "b1", "b2", "c1", "c2"), [null, null, [4.2, 6], [6, 7.8]]);
  const doc = film2(...linked("a", 0, 4), piece("b", "V1", 4, 4), sound("voice", "A1", 4.5, 3, { props: { studio: { voice: "x" } } }), ...linked("c", 8, 4)), spoken = edit(doc, (draft) => ops.ripple(draft, ["b"]));
  assert.ok(!spoken.clips.some((clip) => spoken.clips.some((other) => other !== clip && meets(clip, other))));
  const hidden = film2(...row3(), text("early", 3, 3), text("late", 8.2, 2));
  hidden.disabledTracks = ["V3"];
  const moved = edit(hidden, taken("b"));
  assert.ok(!["V2", "V3"].every((id) => [by(moved, "early").track, by(moved, "late").track].includes(id)) && by(moved, "early").track !== by(moved, "late").track);
  const tidy = film2(...row3(), text("tb", 5, 2), text("tc", 9.5, 2), text("logo", 0, 12, { track: "V3" }));
  assert.strictEqual(edit(tidy, (draft) => ops.EDITS.remove(draft, { ids: ["b"] })).tracks.length, 5);
});

test("a song that ends earlier or later still fades out, and a logo from the second second ends with the video too", () => {
  const { kfChannel } = require("../editor/edit-ops.js"), fade = { volume: [{ t: 9, v: 1 }, { t: 12, v: 0 }] };
  const doc = film2(...row3(), sound("song", "A2", 0, 12, { keyframes: fade }), text("logo", 1, 11, { track: "V3" }));
  for (const [run, long] of [[taken("b"), 8], [twice("a"), 16]]) {
    const made = edit(doc, run), song = by(made, "song");
    assert.deepStrictEqual(spans(made, "song", "logo"), [[0, long], [1, long]]);
    near(kfChannel(song, "volume", long, 1), 0);
    near(kfChannel(song, "volume", long - 3, 1), 1);
    near(kfChannel(song, "volume", long - 1.5, 1), 0.5, 0.02);
  }
});

test("an older gap stays as long as it was, also behind a shot that blends with the one before", () => {
  const doc = film2(piece("a", "V1", 0, 4), piece("b", "V1", 3, 4, { transitionIn: { type: "dissolve", duration: 1 } }), piece("c", "V1", 9, 4));
  assert.deepStrictEqual(spans(edit(doc, (draft) => ops.ripple(draft, ["b"])), "a", "c"), [[0, 4], [6, 10]]);
});

test("a clip made shorter and long again is as it was, and its masks, layers and effects go on after a cut", () => {
  const { shiftKF, shiftMasks, sourceIn, mediaTimeAt } = require("../editor/edit-ops.js"), fades = { opacity: [{ t: 0, v: 0 }, { t: 0.6, v: 1 }, { t: 3.6, v: 1 }, { t: 4.25, v: 0 }] };
  assert.deepStrictEqual(shiftKF(shiftKF(fades, 0, 2), 0, 4.25), fades);
  assert.deepStrictEqual(shiftKF(shiftKF(fades, 2, 2.25), -2, 4.25), fades);
  const clip = { props: {}, fx: [{ type: "lowpass", keys: { freq: [{ t: 1, v: 8000 }, { t: 8, v: 300 }] } }], keyframes: {} }, was = structuredClone(clip.fx);
  const other = { ...clip };
  shiftMasks(other, 4);
  assert.deepStrictEqual(other.fx[0].keys.freq.map(({ t }) => t), [-3, 4]);
  assert.deepStrictEqual(clip.fx, was); // the other half has the same list
  const ramp = { kind: "video", start: 0, in: 1, duration: 4, props: {}, keyframes: { speed: [{ t: 0, v: 3 }, { t: 4, v: 0.5 }] } };
  const cut = { ...ramp, start: 0.8, in: sourceIn(ramp, 0.8), duration: 3.2, keyframes: shiftKF(ramp.keyframes, 0.8, 3.2) };
  for (const time of [1, 2, 3]) near(mediaTimeAt(cut, time), mediaTimeAt(ramp, time), 0.02);
  near(sourceIn(cut, -0.8), 1, 0.02);
});

test("the fade of a transition is taken off again, also when the user has put a key before it", () => {
  const doc = film2(piece("a", "V1", 0, 4), piece("b", "V1", 4, 4)), blend = (name) => (draft) => ops.EDITS.transition(draft, { ids: ["b"], name, seconds: 1 });
  const made = edit(doc, blend("dissolve")), a = by(made, "a");
  assert.ok(a.keyframes.volume.some(({ studio }) => studio));
  a.keyframes.volume.unshift({ t: 1, v: 0.4 });
  assert.deepStrictEqual(by(edit(made, blend("none")), "a").keyframes.volume, [{ t: 1, v: 0.4 }]);
});

test("music that follows the first piece stays behind it, whatever happens to the shots, also on a locked lane", () => {
  const doc = film2(...row3(), sound("one", "A2", 0, 20), sound("two", "A2", 20, 20));
  const runs = [twice("b"), taken("c"), order("b", "a", "c"), (draft) => ops.EDITS.transition(draft, { ids: ["b"], name: "dissolve", seconds: 1 }), (draft) => ops.EDITS.speed(draft, { ids: ["b"], value: 2 })];
  for (const lockedTracks of [[], ["A2"]]) for (const run of runs) {
    const made = edit({ ...structuredClone(doc), lockedTracks }, run);
    assert.deepStrictEqual([...spans(made, "one", "two"), by(made, "two").track], [[0, 20], [20, 40], "A2"]);
  }
});

test("what lies in the gap before a shot stays there when the shot is taken out", () => {
  const doc = film2(piece("a", "V1", 0, 4), piece("b", "V1", 8, 4), piece("c", "V1", 12, 4), ...[[4.2, 1.2], [5.5, 1], [6.6, 1.2]].map(([start, long], i) => text(`t${i}`, start, long, { props: { text: "x", caption: true } })));
  assert.deepStrictEqual(spans(edit(doc, (draft) => ops.ripple(draft, ["b"])), "t0", "t1", "t2", "c"), [[4.2, 5.4], [5.5, 6.5], [6.6, 7.8], [8, 12]]);
  const voices = film2(piece("a", "V1", 0, 4), piece("b", "V1", 8, 4), piece("c", "V1", 12, 4), sound("v1", "A2", 4.2, 1.5), sound("v2", "A2", 5.8, 2));
  const made = edit(voices, (draft) => ops.EDITS.remove(draft, { ids: ["b"] }));
  assert.ok(!meets(by(made, "v1"), by(made, "v2")) && by(made, "v1").start < by(made, "v2").start, JSON.stringify(spans(made, "v1", "v2")));
});

test("a caption or a title over the last cut keeps its length when the end of the video moves", () => {
  const doc = film2(...linked("a", 0, 4), ...linked("b", 4, 4), ...linked("c", 8, 2), text("cap", 7.5, 2.1, { props: { text: "x", caption: true } }), text("next", 9.6, 0.6, { props: { text: "y", caption: true } }), text("thanks", 6.5, 3.5, { track: "V3" }));
  assert.deepStrictEqual(spans(edit(doc, twice("c")), "cap", "next", "thanks"), [[7.5, 9.6], [9.6, 10.2], [6.5, 10]]);
  const late = film2(...row3(), piece("d", "V1", 12, 4), text("thanks", 11, 5, { track: "V3" }));
  assert.deepStrictEqual(spans(edit(late, (draft) => ops.EDITS.order(draft, { ids: ["c", "d", "a", "b"] })), "thanks"), [[3, 8]]);
});

test("a blend fades the sound also behind the user's own keyframes, before and after other edits", () => {
  const { kfChannel } = require("../editor/edit-ops.js"), blend = (id) => (draft) => ops.EDITS.transition(draft, { ids: [id], name: "dissolve", seconds: 1 });
  const doc = edit(film2(...["a", "b", "c", "d"].map((id, i) => piece(id, "V1", i * 4, 4))), blend("b"));
  by(doc, "a").keyframes.volume.unshift({ t: 1, v: 1 }, { t: 2.5, v: 0.5 });
  const a = by(edit(doc, (draft) => ops.ripple(draft, ["d"])), "a");
  near(kfChannel(a, "volume", 3, 1), 0.5);
  near(kfChannel(a, "volume", 3.5, 1), 0.25);
  near(kfChannel(a, "volume", 4, 1), 0);
});

test("only a short fall at the end of the music is a fade: its level under a voice stays where it is", () => {
  const { kfChannel } = require("../editor/edit-ops.js"), keys = [{ t: 0, v: 0.3 }, { t: 5, v: 0.3 }, { t: 6, v: 1 }, { t: 12, v: 0.6 }];
  const doc = film2(...linked("a", 0, 5), ...linked("b", 5, 4), ...linked("c", 9, 3), sound("song", "A2", 0, 12, { keyframes: { volume: keys } }));
  for (const run of [taken("c"), (draft) => ops.EDITS.transition(draft, { ids: ["b"], name: "dissolve", seconds: 1 })]) {
    const song = by(edit(doc, run), "song");
    for (const t of [1, 3, 5, 6]) near(kfChannel(song, "volume", t, 1), t < 6 ? 0.3 : 1);
  }
});

test("a caption gives way to new ones: it keeps the words outside them, and one typed by hand keeps all of its words", () => {
  const { outside, clip: made } = require("../editor/captions.js");
  const old = { id: "x", ...made({ start: 0, end: 6, words: ["far", "from", "home", "a", "small", "robot"].map((w, i) => ({ w, s: i, e: i + 0.8 })), text: "far from home\na small robot" }, { style: "subtitle", width: 1280, height: 720, track: "V3" }) };
  const flat = (cues, clip = old) => outside(clip, cues, 1280, 720).map(({ start, duration, props }) => [start, duration, props.text.replace(/\s+/g, " "), props.wordTimes?.length]);
  assert.deepStrictEqual(flat([{ start: 6, end: 8 }]), [[0, 6, "far from home a small robot", 6]]);
  assert.deepStrictEqual(flat([{ start: 4, end: 7 }]), [[0, 4, "far from home a", 4]]);
  assert.deepStrictEqual(flat([{ start: 0, end: 1.5 }, { start: 1.5, end: 3 }]), [[3, 3, "a small robot", 3]]);
  assert.deepStrictEqual(outside(old, [{ start: 0, end: 3 }], 1280, 720)[0].props.wordTimes, [[0, 0.8], [1, 1.8], [2, 2.8]]);
  assert.deepStrictEqual(flat([{ start: 0, end: 6 }]), []);
  assert.deepStrictEqual(flat([{ start: 4, end: 7 }], { ...old, props: { ...old.props, text: "my own words", wordTimes: undefined } }), [[0, 4, "my own words", undefined]]);
  assert.strictEqual(old.duration, 6);
});

test("a WebVTT file keeps every word, also signs that mean something in it (FableCut #206)", () => {
  const { toVTT, toSRT, parse } = require("../editor/captions.js"), cues = ["a < b & c > d", "<b>not a tag</b>", "&amp; as it is", "1 --> 2"].map((text, i) => ({ start: i, end: i + 1, text }));
  const file = toVTT(cues);
  assert.match(file, /a &lt; b &amp; c &gt; d/);
  assert.deepStrictEqual(parse(file), cues, "written and read again");
  assert.deepStrictEqual(parse("\n\nWEBVTT\n\n00:01.000 --> 00:02.000\n<i>Tom</i> &amp; &#74;erry &#x110000;\n\n00:03.000 --> 00:04.000\n&nbsp;\n"), [{ start: 1, end: 2, text: "Tom & Jerry &#x110000;" }], "tags go, signs come back once, an empty line is no caption");
  assert.strictEqual(parse(toSRT([{ start: 0, end: 1, text: "Tom &amp; Jerry" }]))[0].text, "Tom &amp; Jerry", "SubRip has no such signs");
});

// ---------- the buttons Colab and Agent of ComfyUI's top bar ----------

function topBar({ host = "localhost", settings = {}, bars = [] } = {}) {
  let extension, changed;
  const put = function (...nodes) { for (const node of nodes) { if (node.parentNode) node.parentNode.nodes = node.parentNode.nodes.filter((other) => other !== node); node.parentNode = this; } this.nodes.unshift(...nodes); };
  const context = {
    URL, location: { hostname: host }, window: { addEventListener() {} }, icon: () => null, Agent: class {},
    el: (tag, props) => ({ tag, ...props, get isConnected() { return !!this.parentNode; } }),
    app: { registerExtension: (made) => { extension = made; }, extensionManager: { setting: { get: (name) => settings[name] }, registerSidebarTab() {} } },
    document: { head: { append() {} }, querySelector: () => bars[0] || null, querySelectorAll: () => bars },
    MutationObserver: class { constructor(work) { changed = work; } observe() {} },
  };
  const source = fs.readFileSync(path.join(__dirname, "../web/studio.js"), "utf8").replace(/^import .*$/gm, "").replaceAll("import.meta.url", '"http://localhost/"');
  vm.runInNewContext(source, context);
  extension.setup();
  return { changed: () => changed(), names: (bar) => bar.nodes.map((node) => node["aria-label"]), runBar: () => extension.actionBarButtons.map((button) => button.label), bar: () => ({ nodes: [], prepend: put }) };
}
const LAYOUT = "Comfy.UI.TabBarLayout", TABS = "Comfy.Workflow.WorkflowTabsPosition", BOTH = ["Open in Google Colab", "Agent"];

test("the Colab button is only missing where ComfyUI already runs in Colab", () => {
  const shown = (host) => topBar({ host, settings: { [LAYOUT]: "Legacy" } }).runBar().includes("Colab");
  for (const name of ["8188-gpu-t4-s-abc.us-central1-0.prod.colab.dev", "abc-8188-colab.googleusercontent.com", "some-four-random-words.trycloudflare.com"]) assert.ok(!shown(name), name);
  for (const name of ["localhost", "127.0.0.1", "192.168.1.5", "", "colab.dev.example.com", "evilcolab.dev", "mygoogleusercontent.com", "trycloudflare.com.example.com", "comfy.example.com"]) assert.ok(shown(name), name);
});

test("the buttons move to the bar that is shown, and back", () => {
  const bars = [], page = topBar({ bars }), graph = page.bar(), appMode = page.bar();
  bars.push(graph);
  page.changed();
  assert.deepEqual(page.names(graph), BOTH);
  bars.push(appMode); // the App mode: ComfyUI keeps the bar of the graph, but hides it
  page.changed();
  page.changed();
  assert.deepEqual([page.names(graph), page.names(appMode)], [[], BOTH]);
  bars.pop();
  page.changed();
  assert.deepEqual(page.names(graph), BOTH);
});

test("without a bar for workflow tabs at the top, the buttons are in the Run bar", () => {
  assert.deepEqual(topBar({ settings: { [LAYOUT]: "Default", [TABS]: "Topbar" } }).runBar(), []);
  assert.deepEqual(topBar({ settings: { [LAYOUT]: "Legacy", [TABS]: "Topbar" } }).runBar(), ["Colab", "Agent"]);
  assert.deepEqual(topBar({ settings: { [LAYOUT]: "Default", [TABS]: "Sidebar" } }).runBar(), ["Colab", "Agent"]);
});
