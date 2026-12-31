// The edits of the timeline editor against the specification (AC-A1 to AC-A5). Run: node --test tests/ops.test.js
const { test } = require("node:test");
const assert = require("node:assert");
const ops = require("../editor/studio/ops.js");
const { mediaTimeAt } = require("../editor/edit-ops.js");

const KINDS = ["dissolve", "wipe", "slide", "zoom", "blur", "glitch"]; // the transitions that overlap
const MEDIA = [["v10", "video", 10], ["v4", "video", 4], ["pic", "image", 5], ["song", "audio", 60], ["jingle", "audio", 7], ["word", "audio", 3]]
  .map(([id, kind, duration]) => ({ id, name: id, kind, src: `/${id}`, duration, width: 64, height: 36, fps: 24, audioChannels: 2 }));
const file = (duration, kind = "video") => ({ name: "new", src: "/new", kind, duration, width: 64, height: 36, fps: 24 });
const clip = (id, start, duration, more = {}) => ({ id, mediaId: "v10", kind: "video", track: "V1", start, in: 1, duration, name: id, props: {}, keyframes: {}, ...more });
const title = (id, start, duration) => clip(id, start, duration, { mediaId: null, kind: "text", track: "V2", in: 0, props: { text: id } });
const voice = (id, start, duration) => clip(id, start, duration, { mediaId: "word", kind: "audio", track: "A2", in: 0, props: { studio: { voice: "x" } } });
const song = (duration, more = {}) => clip("music", 0, duration, { mediaId: "song", kind: "audio", track: "A3", in: 0, ...more });
const make = (...clips) => ({ name: "t", width: 1000, height: 500, fps: 24, background: "#000", revision: 1, media: structuredClone(MEDIA), clips, markers: [] });
const abc = (...more) => make(clip("a", 0, 4), clip("b", 4, 3), clip("c", 7, 2), ...more);

const end = (item) => item.start + item.duration;
const speed = (item) => item.props.speed ?? 1;
const byId = (doc, id) => doc.clips.find((item) => item.id === id);
const row = (doc) => doc.clips.filter((item) => item.track === "V1" && ["video", "image"].includes(item.kind)).sort((a, b) => a.start - b.start);
const ids = (doc) => row(doc).map((item) => item.id).join("");
const stop = (doc) => Math.max(0, ...row(doc).map(end)); // the end of the video
const near = (a, b, why, by = 0.002) => assert.ok(Math.abs(a - b) <= by, `${why}: ${a} is not ${b}`);

// AC-A1. `gap` is the free time that was in the row before.
function sound(doc, gap = 0) {
  let last = 0, free = 0;
  row(doc).forEach((item, i, shots) => {
    free += Math.max(0, item.start - last);
    last = Math.max(last, end(item));
    const over = i ? Math.min(end(shots[i - 1]), end(item)) - item.start : 0;
    if (over > 0.002) near(over, item.transitionIn?.duration ?? 0, `overlap of ${shots[i - 1].id} and ${item.id} against their transition`);
    if (i > 1) assert.ok(end(shots[i - 2]) <= item.start + 0.002, `three shots at once: ${shots[i - 2].id} is under ${item.id}`);
  });
  assert.ok(free <= gap + 0.002, `a gap of ${free} s appeared`);
  for (const list of [doc.clips, doc.media]) assert.strictEqual(new Set(list.map((item) => item.id)).size, list.length, "an id is there twice");
  for (const item of doc.clips) {
    assert.ok(item.start >= 0 && item.duration > 0 && Number.isFinite(end(item)), `${item.id} is at ${item.start} for ${item.duration} s`);
    const media = doc.media.find((one) => one.id === item.mediaId), read = item.in + item.duration * speed(item);
    assert.ok(media || item.mediaId === null, `${item.id} has no media`);
    if (["video", "audio"].includes(item.kind)) assert.ok(item.in >= 0 && read <= media.duration + 0.01, `${item.id} reads to ${read} of ${media.duration} s`);
  }
}

function edit(doc, ...edits) {
  const before = structuredClone(doc), result = ops.apply(doc, edits);
  assert.deepStrictEqual(doc, before, "the given project changed");
  return result;
}
function done(doc, ...edits) {
  const result = edit(doc, ...edits);
  assert.deepStrictEqual(result.notes, []);
  sound(result.doc);
  return result.doc;
}

test("remove, move and order take titles and voices along (AC-A2, AC-A3)", () => {
  const doc = abc(title("ta", 1, 2), title("tb", 4.5, 1), voice("vb", 5, 2), title("tc", 7.5, 1));
  for (const [step, places] of [
    [{ op: "remove", ids: ["a"] }, { b: 0, c: 3, tb: 0.5, vb: 1, tc: 3.5 }], [{ op: "remove", ids: ["b"] }, { a: 0, c: 4, ta: 1, tc: 4.5 }],
    [{ op: "move", ids: ["c"], to: "a" }, { c: 0, a: 2, b: 6, ta: 3, tb: 6.5, vb: 7, tc: 0.5 }], [{ op: "move", ids: ["a"], to: "c" }, { b: 0, c: 3, a: 5, ta: 6, tb: 0.5, vb: 1, tc: 3.5 }],
    [{ op: "order", ids: ["c"] }, { c: 0, a: 2, b: 6, ta: 3, tb: 6.5, vb: 7, tc: 0.5 }]])
    assert.deepStrictEqual(Object.fromEntries(done(doc, step).clips.map((item) => [item.id, item.start])), places, JSON.stringify(step));
});

test("music that ended with the video still does, or earlier when its file is shorter (AC-A2)", () => {
  for (const [step, length] of [[{ op: "remove", ids: ["b"] }, 6], [{ op: "remove", ids: ["a", "b"] }, 2], [{ op: "speed", ids: ["a"], value: 0.5 }, 13], [{ op: "trim", ids: ["c"], start: 0, end: 1 }, 8]])
    assert.strictEqual(byId(done(abc(song(9)), step), "music").duration, length, JSON.stringify(step));
  const short = make(clip("a", 0, 2), clip("b", 2, 2), song(4, { mediaId: "jingle", in: 1 })); // 6 s of the file are left
  assert.strictEqual(byId(done(short, { op: "speed", ids: ["a", "b"], value: 0.5 }), "music").duration, 6);
});

for (const [step, length] of [[{ op: "speed", ids: ["a"], value: 0.5 }, 8], [{ op: "speed", ids: ["a"], value: 2 }, 2], [{ op: "remove", ids: ["a"] }, null]])
  test(`music under the only shot is music too: ${step.op} ${step.value ?? ""} (AC-A2)`, () => {
    const music = byId(done(make(clip("a", 0, 4), song(4)), step), "music");
    assert.ok(music, "removing a shot removed the music");
    if (length) assert.strictEqual(music.duration, length);
  });

// linear value of an animated property, held before the first and behind the last keyframe
function value(item, name, t) {
  const frames = item.keyframes[name], next = frames.findIndex((frame) => frame.t >= t);
  if (next <= 0) return frames.at(next).v;
  const [a, b] = [frames[next - 1], frames[next]];
  return a.v + (b.v - a.v) * (t - a.t) / (b.t - a.t);
}

test("split keeps what is seen (AC-A3)", () => {
  for (const [at, ...frames] of [[1.5, [0, 1], [4, 3]], [2, [0, 1], [1, 2]], [1, [2, 1], [4, 2]], [2, [0, 1], [2, 5], [4, 2]]]) { // keyframes on both sides, before, behind and on the cut
    const whole = clip("a", 0, 4, { props: { speed: 2 }, keyframes: { scale: frames.map(([t, v]) => ({ t, v, ease: "linear" })) } });
    const [first, second, after] = row(done(make(whole, clip("b", 4, 3)), { op: "split", ids: ["a"], at }));
    assert.deepStrictEqual([first.id, first.in, first.duration, second.in, second.duration, speed(second), after.id], ["a", 1, at, 1 + 2 * at, 4 - at, 2, "b"]);
    for (const t of [0, at / 2, at]) near(value(first, "scale", t), value(whole, "scale", t), `first part at ${t}`);
    for (const t of [0, (4 - at) / 2, 4 - at]) near(value(second, "scale", t), value(whole, "scale", at + t), `second part at ${t}`);
  }
});

test("trim counts seconds of the clip, also at another speed, and keeps the id (AC-A3)", () => {
  const doc = done(make(clip("a", 0, 4, { props: { speed: 2 } }), clip("b", 4, 3)), { op: "trim", ids: ["a"], start: 1, end: 3 });
  assert.deepStrictEqual(row(doc).map((item) => [item.id, item.start, item.in, item.duration]), [["a", 0, 3, 2], ["b", 2, 1, 3]]);
});

test("a trim of two pictures is made, or a note says that it was not", () => {
  const { doc, notes } = edit(abc(), { op: "trim", ids: ["a"], start: 0.08, end: 3.92 });
  if (!notes.length) assert.deepStrictEqual([byId(doc, "a").in, byId(doc, "a").duration], [1.08, 3.84]);
});

test("transitions overlap by their length, none takes them back, fade does not overlap (AC-A4)", () => {
  const doc = abc(title("tc", 7.5, 1), song(9)), change = (from, name, seconds) => done(from, { op: "transition", ids: ["c"], name, seconds });
  for (const name of KINDS) for (const [seconds, length] of [[0.5, 0.5], [1, 1], [9, 1]]) { // c is 2 s long, so 1 s is the most
    const joined = change(doc, name, seconds), c = byId(joined, "c");
    assert.deepStrictEqual([end(byId(joined, "b")) - c.start, byId(joined, "tc").start - c.start, end(byId(joined, "music"))], [length, 0.5, end(c)], name);
    assert.deepStrictEqual(change(joined, "none", 0), doc);
    assert.strictEqual(byId(change(joined, "fade", 1), "c").start, 7);
  }
});

test("speed keeps the source range and the animation in proportion (AC-A5)", () => {
  const x = [{ t: 1, v: 0, ease: "linear" }, { t: 4, v: 100, ease: "linear" }];
  const doc = done(make(clip("a", 0, 4, { keyframes: { x } }), clip("b", 4, 3)), { op: "speed", ids: ["a"], value: 2 });
  assert.deepStrictEqual(row(doc).map((item) => [item.start, item.in, item.duration]), [[0, 1, 2], [2, 1, 3]]);
  assert.deepStrictEqual(byId(doc, "a").keyframes.x.map((frame) => frame.t), [0.5, 2]);
  assert.deepStrictEqual(byId(done(doc, { op: "speed", ids: ["a"], value: 1 }), "a").keyframes, { x });
});

for (const [name, change] of [ // b is 3 s long and joined to a and to c by 1 s each
  ["speed", { op: "speed", ids: ["b"], value: 4 }], ["a trim to less than the transition", { op: "trim", ids: ["a"], start: 0, end: 0.5 }], ["a trim inside the transition", { op: "trim", ids: ["a"], start: 0, end: 3.5 }],
  ["a split at the end of a", { op: "split", ids: ["a"], at: 3.5 }], ["a split at the begin of b", { op: "split", ids: ["b"], at: 0.5 }],
  ["setLengths", (doc) => ops.setLengths(doc, { b: 1.5 })], ["replaceShot", (doc) => ops.replaceShot(doc, "b", file(0.4))], ["addShot", (doc) => ops.addShot(doc, file(0.5), { after: "a" })]])
  test(`joined shots stay one row after ${name} (AC-A1)`, () => {
    let doc = done(abc(), { op: "transition", ids: ["b", "c"], name: "dissolve", seconds: 1 });
    if (change.op) doc = edit(doc, change).doc; else change(doc);
    sound(doc);
    assert.match(ids(doc), /^a.*b.*c$/);
  });

for (const bad of [{ op: "remove", ids: ["zz"] }, { op: "move", ids: ["a"], to: "zz" }, { op: "trim", ids: ["a"], start: 3, end: 1 }, { op: "split", ids: ["a"], at: 0 }, { op: "split", ids: ["a"], at: 4 }, { op: "music_volume", value: 1 },
  { op: "transition", ids: ["a"], name: "dissolve", seconds: 1 }, { op: "transition", ids: ["b"], name: "swirl", seconds: 1 }, { op: "speed", ids: ["a"], value: 0 }, { op: "speed", ids: ["a"], value: "fast" }, { op: "title", text: "x", start: 0, duration: 0 }])
  test(`cannot be made, so one note, and the next edit still happens: ${JSON.stringify(bad)}`, () => {
    assert.deepStrictEqual(edit(abc(), bad).doc, abc());
    const { doc, notes } = edit(abc(), bad, { op: "remove", ids: ["c"] });
    assert.deepStrictEqual([ids(doc), notes.length], ["ab", 1]);
  });

test("no value makes a known edit throw", () => {
  const good = { ids: ["b"], to: "a", start: 0.5, end: 2, at: 1, value: 0.5, name: "dissolve", seconds: 1, frames: [{ at: 0, scale: 1 }], text: "x", duration: 1, animation: "x" };
  for (const op of ["remove", "order", "move", "trim", "split", "speed", "transition", "look", "animate", "volume", "music_volume", "title", "remove_titles"])
    for (const key in good) for (const wrong of [undefined, null, NaN, Infinity, -1, 0, 1e9, "x", true, [], {}, [null], [["a"]], [{ at: "x" }]]) edit(abc(title("t", 1, 1), song(9)), { op, ...good, [key]: wrong });
});

// ---------- the functions beside apply ----------

test("addShot: behind a shot, into a gap, or behind the last one", () => {
  const place = (doc, media, options) => { const made = ops.addShot(doc, media, options); sound(doc, 2); return [made.start, made.duration, ids(doc).replace(made.id, "+")]; };
  const doc = abc(title("tb", 4.5, 1), song(9));
  assert.deepStrictEqual(place(doc, file(2), { after: "a" }), [4, 2, "a+bc"]);
  assert.deepStrictEqual([byId(doc, "b").start, byId(doc, "tb").start, end(byId(doc, "music"))], [6, 6.5, 11]);
  assert.deepStrictEqual(place(make(clip("a", 0, 4), clip("b", 6, 3)), file(5), { at: 5 }), [4, 2, "a+b"]);
  for (const options of [{ at: 5 }, {}]) assert.deepStrictEqual(place(abc(), file(2), options), [9, 2, "abc+"]);
});

test("replaceShot keeps place, id, look and motion; a shorter file closes the gap", () => {
  const more = { props: { speed: 2, look: "x" }, keyframes: { scale: [{ t: 0, v: 2, ease: "linear" }] } };
  for (const [length, now, next] of [[20, 3, 7], [1, 0.5, 4.5]]) {
    const doc = make(clip("a", 0, 4), clip("b", 4, 3, more), clip("c", 7, 2), title("tc", 7.5, 1)), made = ops.replaceShot(doc, "b", file(length));
    sound(doc);
    assert.deepStrictEqual([made.id, made.start, made.in, made.duration, made.props.look, made.keyframes], ["b", 4, 0, now, "x", more.keyframes]);
    assert.deepStrictEqual([byId(doc, "c").start, byId(doc, "tc").start, doc.media.find((one) => one.id === made.mediaId).src], [next, next + 0.5, "/new"]);
  }
});

test("sounds and titles get a free lane, never a locked one", () => {
  const doc = { ...abc(voice("v", 0, 3)), lockedTracks: ["A1", "V2"] }, rng = dice(3);
  for (let i = 0; i < 60; i++) {
    const start = rng.between(0, 9), made = i % 2 ? ops.addSound(doc, file(4, "audio"), { start, duration: rng.between(0.1, 9) }) : ops.addTitle(doc, { text: "x", start, duration: 2 });
    assert.ok(!["A1", "V2", "V1"].includes(made.track), `on ${made.track}`);
    for (const other of doc.clips) assert.ok(other === made || other.track !== made.track || end(other) <= start + 1e-6 || other.start >= end(made) - 1e-6, `${made.id} lies over ${other.id}`);
    sound(doc);
  }
});

test("addVideo puts a project behind the shots, twice too; an empty one takes over size and frame rate", () => {
  const second = () => ({ ...abc(title("tb", 4.5, 1), song(9)), width: 640, height: 360, fps: 30, media: MEDIA.map((one) => ({ ...one, src: `/2${one.src}` })) });
  const doc = abc(), empty = make();
  for (const total of [18, 27]) { ops.addVideo(doc, second()); sound(doc); near(end(row(doc).at(-1)), total, "length"); }
  assert.deepStrictEqual([doc.width, doc.fps, doc.clips.filter((item) => item.kind === "text").map((item) => item.start)], [1000, 24, [13.5, 22.5]]);
  assert.strictEqual(doc.media.find((one) => one.id === row(doc)[3].mediaId).src, "/2/v10");
  ops.addVideo(empty, second());
  assert.deepStrictEqual([empty.width, empty.height, empty.fps, row(empty).length], [640, 360, 30, 3]);
});

test("setLengths only shortens, describe and shots tell what is there", () => {
  const doc = abc(title("tc", 7.5, 1), song(9));
  ops.setLengths(doc, { a: 9, b: 1 });
  sound(doc);
  assert.deepStrictEqual([row(doc).map((item) => item.duration), byId(doc, "tc").start, end(byId(doc, "music"))], [[4, 1, 2], 5.5, 7]);
  const told = ops.describe(done(doc, { op: "transition", ids: ["b"], name: "wipe", seconds: 0.5 }), ["c"], 2);
  assert.deepStrictEqual([told.width, told.height, told.at, told.titles.length, told.sounds.length], [1000, 500, 2, 1, 1]);
  assert.deepStrictEqual(told.shots.map((item) => [item.id, item.start, item.duration, item.joined, item.selected]), [["a", 0, 4, false, false], ["b", 3.5, 1, true, false], ["c", 4.5, 2, false, true]]);
  const upper = make(clip("b", 4, 1, { track: "V2" }), clip("a", 0, 4, { track: "V2" }), clip("x", 0, 1, { track: "V3" }), title("t", 0, 1));
  assert.deepStrictEqual(ops.shots(upper).map((item) => item.id), ["a", "b"]); // the lowest lane that has any
});

// ---------- random projects and edits ----------

function dice(seed) { // mulberry32
  const next = () => { seed = (seed + 0x6d2b79f5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32; };
  const between = (low, high) => Math.round((low + next() * (high - low)) * 1000) / 1000;
  return { next, between, one: (list) => list[Math.floor(next() * list.length)], some: (list) => list.filter(() => next() < 0.4) };
}

function project(rng) {
  const clips = [];
  let start = 0;
  for (let i = 0, count = 2 + Math.floor(rng.next() * 5); i < count; i++) {
    const media = rng.one(MEDIA.slice(0, 3)), still = media.id === "pic", fast = still ? 1 : rng.one([1, 1, 0.5, 2, 3]), from = still ? 0 : rng.between(0, media.duration / 2);
    const duration = rng.between(0.3, (media.duration - from) / fast), linked = !still && rng.next() < 0.3;
    const shot = clip(`s${i}`, start, duration, { mediaId: media.id, kind: media.kind, in: from, props: fast === 1 ? {} : { speed: fast }, ...(linked && { linkGroup: `g${i}` }) });
    clips.push(shot);
    if (linked) clips.push({ ...structuredClone(shot), id: `l${i}`, kind: "audio", track: "A1" });
    if (rng.next() < 0.5) clips.push(title(`t${i}`, start + duration * 0.2, duration * 0.5));
    if (rng.next() < 0.5) clips.push(voice(`w${i}`, start + duration * 0.1, Math.min(3, duration * 0.8)));
    start += duration;
  }
  return make(...clips, ...(rng.next() < 0.6 ? [song(start)] : []));
}

function randomEdit(rng, doc) {
  const all = row(doc).map((item) => item.id), id = rng.one(all), long = byId(doc, id).duration, few = rng.some(all).concat(id);
  const [from, to] = long > 1 ? [rng.between(0.15, long * 0.4), rng.between(long * 0.5, long * 0.85)] : [0, long / 2]; // a cut close to the edge has its own test above
  return rng.one([
    { op: "remove", ids: all.length > 2 ? [id] : ["zz"] }, { op: "order", ids: few.reverse() }, { op: "move", ids: [id], to: rng.one(all) }, { op: "trim", ids: [id], start: from, end: to }, { op: "split", ids: [id], at: rng.between(0, long) },
    { op: "speed", ids: few, value: rng.between(0.25, 4) }, { op: "transition", ids: few, name: rng.one([...KINDS, "none", "fade"]), seconds: rng.between(0.1, 3) }, { op: "volume", ids: few, value: 0.5 },
    { op: "animate", ids: few, frames: [{ at: 0, scale: 1, x: 0 }, { at: 0.7, scale: 2, x: 0.1 }] }, { op: "title", text: "x", start: rng.between(0, 9), duration: 1 }]);
}

// what the specification says about the project behind one edit, compared with the project before it
function check(before, step) {
  const { doc: after, notes } = edit(before, step);
  if (notes.length) {
    assert.deepStrictEqual([after, notes.length], [before, 1], "a note, but not without a change");
    return after;
  }
  const was = row(before), now = row(after), chosen = new Set(step.ids), names = was.map((item) => item.id), rest = names.filter((id) => !chosen.has(id));
  const wanted = { remove: rest, order: [...chosen, ...rest], move: rest.toSpliced(names.indexOf(step.to), 0, ...chosen) }[step.op] ?? names;
  assert.deepStrictEqual(now.map((item) => item.id).filter((id) => step.op !== "split" || names.includes(id)), wanted, "wrong order");
  now.forEach((item, i) => {
    const old = byId(before, item.id), own = chosen.has(item.id);
    if (!old) return; // the second part of a split
    const from = old.in + (own && step.op === "trim" ? step.start * speed(old) : 0), length = own && step.op === "trim" ? step.end - step.start : own && step.op === "split" ? step.at : old.duration;
    near(item.in, from, `${item.id} begins elsewhere in its file`, 0.01);
    near(item.duration * speed(item), length * speed(old), `${item.id} plays another length of its file`, 0.01);
    if (own && step.op === "transition" && i) near(end(now[i - 1]) - item.start, KINDS.includes(step.name) ? Math.min(step.seconds, item.duration / 2, now[i - 1].duration / 2) : 0, `overlap of ${item.id}`);
  });
  for (const item of before.clips.filter((one) => one.kind === "text" || one.props.studio?.voice)) {
    const under = was.filter((shot) => shot.start < end(item) && end(shot) > item.start), [shot] = under, now = byId(after, item.id);
    if (under.length !== 1 || item.start < shot.start || end(item) > end(shot)) continue; // not on one shot alone
    if (chosen.has(shot.id) && step.op === "remove") assert.ok(!now, `${item.id} is still there without its shot`);
    else if (!chosen.has(shot.id) || !["trim", "split", "speed"].includes(step.op)) near(now.start - byId(after, shot.id).start, item.start - shot.start, `${item.id} left ${shot.id}`);
  }
  for (const item of now.filter((one) => one.linkGroup)) // separated sound stays with its picture
    assert.ok(after.clips.some((one) => one.kind === "audio" && one.linkGroup === item.linkGroup && ["start", "in", "duration"].every((key) => Math.abs(one[key] - item[key]) < 0.002)), `${item.id} lost its sound`);
  const old = byId(before, "music"), music = byId(after, "music");
  if (old) assert.ok(music, "the music is gone");
  if (old && Math.abs(end(old) - stop(before)) < 0.002) near(end(music), Math.min(60, stop(after)), "the music does not end with the video");
  sound(after);
  return after;
}

for (const joined of [false, true])
  test(`random edits of random projects, ${joined ? "with" : "without"} transitions (AC-A1 to AC-A5)`, () => {
    for (let seed = 1; seed <= 1500; seed++) {
      const rng = dice(seed), log = [];
      let doc = project(rng);
      sound(doc);
      for (let i = 0; i < 8; i++) {
        const step = randomEdit(rng, doc);
        if (step.op === "transition" && !joined) continue;
        log.push(JSON.stringify(step));
        try { doc = check(doc, step); } catch (error) { throw new Error(`seed ${seed}: ${log.join(" ")}\n${error.message}`); }
      }
    }
  });

// ---------- by hand: a shot goes between others, groups, backwards ----------

const places = (doc) => Object.fromEntries(doc.clips.map((item) => [item.id, item.start]));
const attempt = (doc, act) => { const before = structuredClone(doc), after = ops.attempt(doc, act); assert.deepStrictEqual(doc, before, "the given project changed"); return after; };
const linked = (id, start, duration, more = {}) => [clip(id, start, duration, { linkGroup: `l${id}`, ...more }), clip(`${id}s`, start, duration, { kind: "audio", track: "A1", linkGroup: `l${id}`, ...more })];

test("a shot goes in before another one or to the end, with its sound (AC6)", () => {
  const doc = make(...linked("a", 0, 4), ...linked("b", 4, 4), ...linked("c", 8, 4));
  for (const [list, before, wanted] of [[["a"], "c", { b: 0, a: 4, c: 8 }], [["c"], "a", { c: 0, a: 4, b: 8 }], [["a"], undefined, { b: 0, c: 4, a: 8 }], [["a", "b"], undefined, { c: 0, a: 4, b: 8 }], [["b"], "c", { a: 0, b: 4, c: 8 }]]) {
    const now = attempt(doc, (draft) => ops.insert(draft, list, before));
    sound(now);
    for (const [id, start] of Object.entries(wanted)) assert.deepStrictEqual([places(now)[id], places(now)[`${id}s`], byId(now, `${id}s`).track], [start, start, "A1"], `${list} before ${before}`);
  }
});

test("an older hole stays where it is, and one with a title on black goes along (AC6)", () => {
  const doc = () => make(clip("a", 0, 4), clip("b", 6, 3), clip("c", 9, 2));
  assert.deepStrictEqual(places(attempt(doc(), (draft) => ops.insert(draft, ["b"]))), { a: 0, c: 6, b: 8 });
  assert.deepStrictEqual(places(ops.apply(doc(), [{ op: "move", ids: ["b"], to: "c" }]).doc), { a: 0, c: 6, b: 8 }); // the menu and the assistant do the same
  const titled = make(clip("a", 0, 4), title("t", 4.5, 1), clip("b", 6, 3), clip("c", 9, 2)), now = places(attempt(titled, (draft) => ops.insert(draft, ["b"])));
  near(now.b - now.t, 1.5, "the title on black left its shot");
});

test("an insert that would move something locked changes nothing (AC6)", () => {
  const doc = make(clip("a", 0, 4), clip("b", 4, 3, { locked: true }), clip("c", 7, 2));
  assert.throws(() => ops.attempt(doc, (draft) => ops.insert(draft, ["a"])), /locked/);
  assert.throws(() => ops.attempt(doc, (draft) => ops.insert(draft, ["c"], "gone")), /./);
});

test("random inserts keep every rule of a move (AC6)", () => {
  for (let seed = 1; seed <= 1500; seed++) {
    const rng = dice(seed), doc = project(rng), shots = ops.shots(doc).map((item) => item.id);
    if (shots.length < 2) continue;
    const moved = rng.one(shots), rest = shots.filter((id) => id !== moved), at = Math.floor(rng.next() * (rest.length + 1));
    const now = attempt(doc, (draft) => ops.insert(draft, [moved], rest[at]));
    assert.deepStrictEqual(ops.shots(now).map((item) => item.id), rest.toSpliced(at, 0, moved), `seed ${seed}`);
    assert.strictEqual(now.clips.length, doc.clips.length, `seed ${seed}: a clip is gone`);
    sound(now);
  }
});

test("a copy of a group is a group of its own (AC7)", () => {
  const doc = make(clip("a", 0, 4, { group: "g1" }), title("t", 1, 1), clip("b", 4, 3, { group: "g2" }));
  byId(doc, "t").group = "g1";
  for (const act of [(draft) => ops.duplicate(draft, ["a", "t", "b"]), (draft) => ops.paste(draft, structuredClone(doc.clips), 20)]) {
    const now = attempt(doc, act), made = now.clips.filter(({ id }) => !byId(doc, id)), groups = made.map(({ group }) => group);
    assert.strictEqual(made.length, 3);
    assert.strictEqual(new Set(groups).size, 2);
    assert.ok(groups.every((group) => group && group !== "g1" && group !== "g2"));
    assert.strictEqual(made.find(({ kind }) => kind === "text").group, made.find(({ duration }) => duration === 4).group);
    assert.deepStrictEqual(["a", "t", "b"].map((id) => byId(now, id).group), ["g1", "g1", "g2"]);
  }
});

const copyOf = (of, from, seconds, more = {}) => ({ name: "back", src: `/back-${of}-${from}-${seconds}`, kind: "video", duration: seconds, width: 64, height: 36, fps: 24, reversed: { of, sound: of, in: from, seconds, ...more } });
const moment = (item, local) => mediaTimeAt(item, item.start + local); // the second of its file that a clip shows

test("a clip turned around shows the same moments in the opposite order, and again as it was (AC8)", () => {
  const curve = { speed: [{ t: 0, v: 1 }, { t: 1, v: 2, ease: "ease-in" }, { t: 3, v: 0.5, ease: "linear" }], scale: [{ t: 0, v: 1 }, { t: 2, v: 2, ease: "linear" }] };
  for (const more of [{}, { props: { speed: 2 } }, { keyframes: curve }]) {
    const doc = make(clip("x", 0, 2), ...linked("a", 2, 4, structuredClone(more)), clip("z", 6, 1), title("t", 3, 1)), was = byId(doc, "a"), long = moment(was, 4) - was.in;
    const back = attempt(doc, (draft) => ops.reverse(draft, "a", copyOf("v10", was.in, long + 0.02))), now = byId(back, "a"), file = back.media.find(({ id }) => id === now.mediaId);
    assert.ok(file.reversed && byId(back, "as").mediaId === now.mediaId && byId(back, "as").in === now.in, "picture and sound play different files");
    assert.deepStrictEqual(places(back), places(doc));
    assert.deepStrictEqual([now.duration, now.keyframes.scale], [4, was.keyframes.scale]);
    for (const local of [0, 0.5, 1, 2.2, 4]) near(was.in + long + 0.02 - moment(now, local), moment(was, 4 - local), `second ${local} with ${JSON.stringify(more)}`, 0.02);
    const again = attempt(back, (draft) => ops.reverse(draft, "a")), first = byId(again, "a");
    assert.strictEqual(first.mediaId, "v10");
    assert.strictEqual(byId(again, "as").mediaId, "v10");
    near(first.in, was.in, "the clip begins at another moment");
    for (const local of [0, 1, 2.2, 4]) near(moment(first, local), moment(was, local), `again, second ${local}`, 0.01);
  }
});

test("a part of a turned clip goes back to its own moments (AC8)", () => {
  const doc = make(...linked("a", 0, 6)), back = attempt(doc, (draft) => ops.reverse(draft, "a", copyOf("v10", 1, 6))); // shows 1 to 7
  const cut = ops.apply(back, [{ op: "trim", ids: ["a"], start: 1, end: 3 }]).doc, now = byId(attempt(cut, (draft) => ops.reverse(draft, "a")), "a"); // shows 6 down to 4
  near(now.in, 4, "the part begins elsewhere");
  assert.strictEqual(now.duration, 2);
});

test("the cleaned sound comes back with the original (AC8)", () => {
  const doc = make(...linked("a", 0, 4));
  doc.media.push({ id: "clean", name: "clean", kind: "audio", src: "/clean.flac", duration: 10, derivedFrom: "v10" });
  byId(doc, "as").mediaId = "clean";
  const back = attempt(doc, (draft) => ops.reverse(draft, "a", copyOf("v10", 1, 4, { sound: "clean" }))), again = attempt(back, (draft) => ops.reverse(draft, "a"));
  assert.deepStrictEqual([byId(again, "a").mediaId, byId(again, "as").mediaId], ["v10", "clean"]);
});

test("a clip that was changed while the server worked stays as it is, unless its part is still in the copy (AC8)", () => {
  const doc = make(...linked("a", 0, 4)), copy = copyOf("v10", 1, 4);
  const shorter = ops.apply(doc, [{ op: "trim", ids: ["a"], start: 1, end: 3 }]).doc;
  near(byId(attempt(shorter, (draft) => ops.reverse(draft, "a", copy)), "a").in, 1, "the shorter clip");
  for (const change of [(item) => { item.in = 0; }, (item) => { item.mediaId = "v4"; }, (item) => { item.duration = 5; }]) {
    const other = structuredClone(doc);
    change(byId(other, "a"));
    assert.throws(() => ops.attempt(other, (draft) => ops.reverse(draft, "a", copy)), /changed/);
  }
  assert.throws(() => ops.attempt(doc, (draft) => ops.reverse(draft, "a")), /./); // it was never turned around, and there is no copy
});

test("what belongs to a moment of the film turns around with it (AC8)", () => {
  const props = { masks: [{ id: "m", keys: [{ t: 0, x: 0 }, { t: 4, x: 100, ease: "ease-in" }] }], grade: { layers: [{ mask: { keys: [{ t: 1, x: 5 }] } }, {}] }, tracks: [{ id: "p", samples: [[0, 1, 1], [1, 2, 2], [4, 3, 3]] }] };
  const doc = make(clip("a", 0, 4, { props })), now = byId(attempt(doc, (draft) => ops.reverse(draft, "a", copyOf("v10", 1, 4))), "a").props;
  assert.deepStrictEqual(now.masks[0].keys, [{ t: 0, x: 100 }, { t: 4, x: 0, ease: "ease-out" }]);
  assert.deepStrictEqual(now.grade.layers[0].mask.keys, [{ t: 3, x: 5 }]);
  assert.deepStrictEqual(now.tracks[0].samples, [[0, 3, 3], [3, 2, 2], [4, 1, 1]]);
  // the halves of a cut can share the same mask; only one of them is turned
  const shared = clip("b", 4, 4, { props: byId(doc, "a").props }), both = attempt(make(byId(doc, "a"), shared), (draft) => ops.reverse(draft, "a", copyOf("v10", 1, 4)));
  assert.deepStrictEqual(byId(both, "b"), byId(doc, "a") && shared);
});

// ---------- found by the independent testers ----------

test("clips that touch have no hole and no overlap, whatever the rounding of their numbers says (AC6)", () => {
  // as after a cut: starts have 4 digits, lengths have all of them
  const third = 5 / 3, doc = make(clip("a", 0, third), clip("b", 3.9583, 17 / 6), clip("c", 6.7916, 2.375, { transitionIn: { type: "fade", duration: 0.3646 } }), clip("d", 9.1666, 3.6));
  const one = attempt(doc, (draft) => ops.insert(draft, ["b"])), two = attempt(one, (draft) => ops.insert(draft, ["c"]));
  near(places(one).c, 3.9583, "the hole behind a is gone after the first move");
  near(places(two).d, 3.9583, "the hole behind a is gone after the second move");
  for (const now of [one, two]) assert.deepStrictEqual(byId(now, "c").transitionIn, { type: "fade", duration: 0.3646 }, "the fade of a clip was changed");
  const other = attempt(doc, (draft) => ops.insert(draft, ["d"], "a"));
  assert.strictEqual(byId(other, "c").transitionIn.duration, 0.3646, "a fade at another cut was changed");
});

test("the hole behind the first shot stays when that shot goes away (AC6)", () => {
  const doc = make(clip("a", 0, 4), clip("b", 6, 3), clip("c", 9, 2), clip("d", 11, 2));
  assert.deepStrictEqual(places(attempt(doc, (draft) => ops.insert(draft, ["a"], "c"))), { b: 2, a: 5, c: 9, d: 11 });
  assert.deepStrictEqual(places(attempt(doc, (draft) => ops.insert(draft, ["a"]))), { b: 2, c: 5, d: 7, a: 9 });
  assert.deepStrictEqual(places(attempt(doc, (draft) => ops.insert(draft, ["a", "b"]))), { c: 2, d: 4, a: 6, b: 10 });
  assert.deepStrictEqual(places(attempt(doc, (draft) => ops.insert(draft, ["a", "c"], "b"))), { a: 0, c: 4, b: 8, d: 11 });
});

test("an overlap without a transition does not hide the end of a new neighbour (AC6)", () => {
  const doc = make(clip("a", 0, 4), clip("b", 3.3, 4), clip("c", 8, 4));
  assert.deepStrictEqual(places(attempt(doc, (draft) => ops.insert(draft, ["c"], "b"))), { a: 0, c: 4, b: 8 });
  assert.deepStrictEqual(places(attempt(doc, (draft) => ops.insert(draft, ["c"], "a"))), { c: 0, a: 4, b: 7.3 }); // these two stay together
  byId(doc, "b").transitionIn = { type: "fade", duration: 0.7 };
  assert.deepStrictEqual(places(attempt(doc, (draft) => ops.insert(draft, ["c"], "b"))), { a: 0, c: 4, b: 7.3 }); // a transition goes along
});

test("a picture that needs a free lane takes what lies over it along (AC7)", () => {
  const doc = make(clip("a", 0, 4), clip("b", 1, 4), title("t", 2, 1), title("far", 7, 1));
  const now = attempt(doc, (draft) => ops.lift(draft, draft.clips.filter(({ id }) => id === "b" || id === "t")));
  assert.deepStrictEqual(Object.fromEntries(now.clips.map((item) => [item.id, item.track])), { a: "V1", b: "V2", t: "V3", far: "V2" });
  assert.deepStrictEqual(now.clips.map(({ id }) => id), ["a", "b", "t", "far"]);
});

test("a mask that goes on behind the end of a cut clip stays at its place in the film, and comes back whole (AC8)", () => {
  const { maskAt, normalizeMask } = require("../editor/mask.js"), { normalizeGrade } = require("../editor/color.js"), { normalizeTracks, trackAt } = require("../editor/tracker.js");
  const mask = normalizeMask({ shape: "rect", keys: [{ t: 0, x: 0 }, { t: 4, x: 1, ease: "ease-in" }] }), [point] = normalizeTracks([{ name: "p", samples: [[0, 0, 0], [1, 0.5, 0], [4, 1, 0]] }]), doc = make(clip("x", 0, 2, { props: { masks: [mask], grade: { layers: [{ exposure: 1, mask }] }, tracks: [point] } }));
  const saved = (now) => { // as the editor writes and reads it
    const { props } = byId(now, "x");
    props.masks = props.masks.map((item) => normalizeMask(item));
    props.grade = normalizeGrade(props.grade);
    props.tracks = normalizeTracks(props.tracks);
    return now;
  };
  const back = saved(attempt(doc, (draft) => ops.reverse(draft, "x", copyOf("v10", 1, 2)))), { props } = byId(back, "x");
  for (const turned of [props.masks[0], props.grade.layers[0].mask]) for (const t of [0, 0.7, 1.5, 2]) near(maskAt(turned, t).x, maskAt(mask, 2 - t).x, `the mask at second ${t}`);
  for (const t of [0, 0.7, 1.5, 2]) near(trackAt(props.tracks[0], t).x, trackAt(point, 2 - t).x, `the tracked point at second ${t}`);
  const again = byId(saved(attempt(back, (draft) => ops.reverse(draft, "x"))), "x").props;
  assert.deepStrictEqual([again.masks[0].keys, again.grade.layers[0].mask.keys, again.tracks], [mask.keys, mask.keys, [point]]);
});

test("a group is chosen together, and becomes two when it is cut (AC7)", () => {
  const { forDoc } = require("../editor/edit-ops.js"), doc = make(...linked("a", 0, 4, { group: "g" }), title("t", 1, 1), title("u", 2.5, 1), ...linked("b", 4, 3), clip("c", 7, 2, { group: "h" }));
  for (const id of ["t", "u"]) byId(doc, id).group = "g";
  const edits = forDoc(doc), chosen = (...from) => edits.withGroup(from.map((id) => byId(doc, id))).map(({ id }) => id).sort().join();
  assert.deepStrictEqual([chosen("a"), chosen("as"), chosen("t"), chosen("b"), chosen("c"), chosen("b", "t")], ["a,as,t,u", "a,as,t,u", "a,as,t,u", "b", "c", "a,as,b,t,u"]);
  assert.strictEqual(edits.splitAt(2).split, 2);
  const groupOf = (id) => byId(doc, id).group, right = doc.clips.filter((item) => item.start === 2);
  assert.strictEqual(right.length, 2);
  assert.ok(groupOf("a") === "g" && groupOf("as") === "g" && groupOf("t") === "g" && groupOf("c") === "h" && !groupOf("b"));
  assert.ok(groupOf("u") && groupOf("u") !== "g" && right.every(({ group }) => group === groupOf("u")));
});

test("a clip that was made longer meanwhile stays as it is, also by one picture (AC8)", () => {
  const doc = make(clip("x", 0, 2)), copy = copyOf("v10", 1, 2.04); // the copy ends on a whole picture, so it is a little longer than was asked
  near(byId(attempt(doc, (draft) => ops.reverse(draft, "x", copy, 2)), "x").in, 0.04, "it begins at another moment");
  for (const change of [{ duration: 2 + 1 / 60 }, { in: 1 - 1 / 60, duration: 2 + 1 / 60 }]) {
    const longer = structuredClone(doc);
    Object.assign(longer.clips[0], change);
    assert.throws(() => ops.attempt(longer, (draft) => ops.reverse(draft, "x", copy, 2)), /changed while/);
  }
});

// ---------- found by the second independent testers ----------

const fade = (duration) => ({ transitionIn: { type: "fade", duration } });

test("the hole in front of a dragged shot stays, also when the next shot blended with it (AC6)", () => {
  for (const more of [fade(1), {}]) {
    const doc = make(clip("a", 0, 4), clip("b", 6, 4), clip("c", 9, 4, more), clip("d", 13, 2)), now = attempt(doc, (draft) => ops.insert(draft, ["b"]));
    assert.deepStrictEqual([places(now), byId(now, "c").transitionIn], [{ a: 0, c: 6, d: 10, b: 12 }, undefined]);
  }
  // b and c stay next to each other: their transition and the hole in front of them stay too
  const doc = make(clip("a", 0, 4), clip("x", 4, 2), clip("b", 8, 4), clip("c", 11, 4, fade(1))), now = attempt(doc, (draft) => ops.insert(draft, ["a", "b"], "c"));
  assert.deepStrictEqual([places(now), byId(now, "c").transitionIn], [{ x: 0, a: 2, b: 8, c: 11 }, fade(1).transitionIn]);
});

test("a shot with a title on black before it keeps both when it goes to the front (AC6)", () => {
  const doc = make(clip("a", 0, 4), title("t", 4.5, 1), clip("c", 6, 3), clip("d", 9, 2)), now = attempt(doc, (draft) => ops.insert(draft, ["c"], "a"));
  assert.deepStrictEqual({ ...places(now), t: byId(now, "t").start }, { c: 2, a: 5, d: 9, t: 0.5 });
});

test("a cut moves nothing, and a still makes room for its own length, also under an overlap (AC6)", () => {
  const doc = make(clip("a", 0, 4), clip("b", 3.5, 4), clip("c", 8, 4));
  assert.deepStrictEqual(row(attempt(doc, (draft) => ops.EDITS.split(draft, { ids: ["a"], id: "a", at: 2 }))).map(({ start }) => start), [0, 2, 3.5, 8]);
  assert.deepStrictEqual(row(attempt(doc, (draft) => ops.freeze(draft, "a", 1.5, file(0, "image")))).map(({ start }) => start), [0, 1.5, 3.5, 5.5, 10]);
});

test("a fade the user made keeps its length when its cut stays as it is (AC6)", () => {
  const doc = make(clip("a", 0, 4), clip("b", 3.5, 4, fade(1)), clip("c", 7.5, 3), clip("d", 10.5, 2)), now = attempt(doc, (draft) => ops.insert(draft, ["d"], "c"));
  assert.deepStrictEqual([places(now), byId(now, "b").transitionIn.duration], [{ a: 0, b: 3.5, d: 7.5, c: 9.5 }, 1]);
});

test("clips far apart go to a lane that is free where they are (AC7)", () => {
  const doc = make(clip("a", 0, 4), clip("c", 12, 4), clip("p", 1, 3), clip("q", 12.5, 3), title("t", 7, 2)), now = attempt(doc, (draft) => ops.lift(draft, draft.clips.filter(({ id }) => id === "p" || id === "q")));
  assert.deepStrictEqual(["p", "q", "t"].map((id) => byId(now, id).track), ["V2", "V2", "V2"]);
});

test("a mask whose keys hold different values turns around on its path (AC8)", () => {
  const { maskAt, normalizeMask } = require("../editor/mask.js");
  // as Track writes them: places beside the keys the user made, whose curves are slow at both ends
  const mask = normalizeMask({ shape: "rect", x: 0.1, y: 0.5, w: 0.2, h: 0.2, keys: [{ t: 0, x: 0.1, w: 0.2, h: 0.2 }, { t: 0.05, w: 0.25, ease: "ease-in" }, ...[1, 1.5, 2].map((t) => ({ t, x: t / 4, y: t / 3, ease: "linear" })), { t: 3, x: 0.9, w: 0.8, h: 0.4 }] });
  const doc = make(clip("x", 0, 4, { props: { masks: [mask] } })), back = attempt(doc, (draft) => ops.reverse(draft, "x", copyOf("v10", 1, 4))), again = attempt(back, (draft) => ops.reverse(draft, "x"));
  for (let t = 0; t <= 4; t += 0.05) {
    for (const [now, at] of [[back, 4 - t], [again, t]]) {
      const right = maskAt(mask, t), found = maskAt(normalizeMask(byId(now, "x").props.masks[0]), at);
      for (const name of ["x", "y", "w", "h"]) near(found[name], right[name], `${name} of the mask at second ${t}`, 0.01);
    }
  }
});

test("a head that is trimmed and pulled out again gives back all masks and tracked points (AC8)", () => {
  const { shiftMasks } = require("../editor/edit-ops.js"), mask = { shape: "rect", keys: [{ t: 0, x: 0.1 }, { t: 4, x: 0.9, ease: "ease-in" }] }, point = { name: "p", samples: [[0, 0, 0], [0.5, 0.5, 0], [4, 1, 0]] };
  const item = clip("x", 0, 4, { props: { masks: [mask], tracks: [point], grade: { layers: [{ mask }] } } }), was = structuredClone(item.props);
  shiftMasks(item, 1);
  assert.deepStrictEqual([item.props.masks[0].keys[0].t, item.props.tracks[0].samples[1][0]], [-1, -0.5]);
  shiftMasks(item, -1);
  assert.deepStrictEqual(item.props, was);
});

test("a copy that was made with another sound is refused (AC8)", () => {
  const doc = make(...linked("x", 0, 4)), copy = copyOf("v10", 1, 4);
  byId(doc, "xs").mediaId = "song"; // noise reduction gave it a file of its own while the copy was made
  assert.throws(() => ops.attempt(doc, (draft) => ops.reverse(draft, "x", copy)), /changed while/);
  copy.reversed.sound = "song";
  const now = attempt(doc, (draft) => ops.reverse(draft, "x", copy));
  assert.strictEqual(byId(now, "xs").mediaId, byId(now, "x").mediaId);
});

test("a clip turned around twice has the keys of its masks as they were, unless one key would need two kinds of movement (AC8)", () => {
  const { maskAt, normalizeMask } = require("../editor/mask.js");
  const twice = (keys) => {
    const mask = normalizeMask({ shape: "rect", keys }), doc = make(clip("x", 0, 8, { in: 0, props: { masks: [mask] } })), keysOf = (now) => byId(now, "x").props.masks[0];
    const back = attempt(doc, (draft) => ops.reverse(draft, "x", copyOf("v10", 0, 8)));
    for (let t = 0; t <= 8; t += 0.25) for (const name of ["x", "w"]) near(maskAt(normalizeMask(keysOf(back)), 8 - t)[name], maskAt(mask, t)[name], `${name} at second ${t}`, 0.01);
    return [mask.keys, keysOf(attempt(back, (draft) => ops.reverse(draft, "x"))).keys];
  };
  for (const ease of [undefined, "linear", "ease-in"]) {
    const [was, now] = twice([{ t: 0, x: 0, w: 0.2 }, { t: 4, w: 0.6, ease }, { t: 8, x: 1, w: 0.3, ease }]);
    assert.deepStrictEqual(now, was, `with ${ease}`);
  }
  const [was, now] = twice([{ t: 0, x: 0, w: 0.2 }, { t: 4, w: 0.6, ease: "ease-in" }, { t: 8, x: 1, w: 0.3, ease: "linear" }]);
  assert.ok(now.length > was.length);
});

test("a shape whose head is trimmed and pulled out again has all of its keys", () => {
  const { shiftMasks } = require("../editor/edit-ops.js"), { normalizeShapes, shapesAt } = require("../editor/motion.js");
  const shapes = normalizeShapes([{ type: "group", keys: [{ t: 0, x: 0 }, { t: 4, x: 9 }], items: [{ type: "rect", keys: [{ t: 0, x: 0 }, { t: 1, x: 50 }, { t: 4, x: 100, ease: "ease-in" }] }] }]);
  const item = clip("s", 0, 6, { mediaId: null, kind: "shape", props: { shapes } }), was = structuredClone(item.props);
  shiftMasks(item, 2);
  const saved = normalizeShapes(item.props.shapes); // as the editor writes and reads it
  for (const t of [0, 0.5, 1.5, 3]) near(shapesAt(saved, t)[0].items[0].x, shapesAt(shapes, t + 2)[0].items[0].x, `x at second ${t}`);
  item.props.shapes = saved;
  shiftMasks(item, -2);
  assert.deepStrictEqual(item.props, was);
});

// ---------- camera moves and speed curves ----------

const { kfChannel, shiftKF, sourceIn, timeFor } = require("../editor/edit-ops.js");
const FRAMES = [[1920, 1080], [832, 480], [1080, 1920], [1000, 1000], [2560, 1080]], CHANNELS = { scale: 1, x: 0, y: 0, rotation: 0, shake: 0, blur: 0 };
const camera = (doc, name, strength, ids = ["a"]) => attempt(doc, (draft) => ops.EDITS.camera(draft, { ids, name, ...(strength && { strength }) }));
const curve = (doc, name, ids = ["a"]) => attempt(doc, (draft) => ops.EDITS.curve(draft, { ids, name }));

// The corners of the frame, seen from the picture as the editor draws it: moved, turned, shaken, then scaled. Says where one lies outside
function bare(doc, item) {
  const { width, height } = doc, { width: w, height: h } = doc.media.find(({ id }) => id === item.mediaId), { fit = "contain", cropL = 0, cropR = 0, cropT = 0, cropB = 0 } = item.props;
  const cw = w * (1 - (cropL + cropR) / 100), ch = h * (1 - (cropT + cropB) / 100), size = Math[fit === "cover" ? "max" : "min"](width / cw, height / ch);
  for (let i = 0; i <= item.duration * 30; i++) {
    const t = i / 30, now = Object.fromEntries(Object.entries(CHANNELS).map(([channel, rest]) => [channel, kfChannel(item, channel, t, item.props[channel] ?? rest)]));
    const tt = (item.start + t) * (item.props.shakeSpeed ?? 8) * Math.PI * 2, a = now.shake;
    const dx = Math.sin(tt * 1.3) * a * 0.6 + Math.sin(tt * 2.71) * a * 0.4, dy = Math.cos(tt * 1.7) * a * 0.5 + Math.sin(tt * 3.13) * a * 0.35, turn = now.rotation * Math.PI / 180, sway = Math.sin(tt * 0.9) * a * 0.0022;
    for (const [cx, cy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
      const [px, py] = [cx * width / 2 - now.x, cy * height / 2 - now.y], [qx, qy] = [px * Math.cos(turn) + py * Math.sin(turn) - dx, py * Math.cos(turn) - px * Math.sin(turn) - dy];
      const [rx, ry] = [qx * Math.cos(sway) + qy * Math.sin(sway), qy * Math.cos(sway) - qx * Math.sin(sway)];
      if (Math.abs(rx) > cw * size * now.scale / 2 + 0.6 || Math.abs(ry) > ch * size * now.scale / 2 + 0.6) return `an edge at second ${t}: ${rx}, ${ry}, scale ${now.scale}`;
    }
  }
  return "";
}
const sized = (width, height, w, h, item = clip("a", 2, 3)) => {
  const doc = { ...make(item), width, height };
  Object.assign(doc.media[0], { width: w, height: h });
  return doc;
};
const similar = (w, h, width, height) => Math.max(w / h / (width / height), width / height / (w / h)) < 1.15; // quite another shape keeps its bars

test("a camera move never shows an edge of the picture", () => {
  for (const [width, height] of FRAMES) for (const name of Object.keys(ops.MOVES)) for (const strength of [0.5, 1, 1.8]) for (const [w, h] of [[width, height], [832, 480]]) {
    if (similar(w, h, width, height)) assert.strictEqual(bare(...((doc) => [doc, byId(doc, "a")])(camera(sized(width, height, w, h), name, strength))), "", `${name} x${strength} at ${width}x${height}`);
  }
});

test("it shows no edge either after a crop, over a movement of the clip's own, or when size, fit or crop change later", () => {
  const pan = { scale: [{ t: 0, v: 1.15 }], x: [{ t: 0, v: -58, ease: "linear" }, { t: 3, v: 58, ease: "linear" }], rotation: [{ t: 1, v: 9 }] };
  for (const name of Object.keys(ops.MOVES)) for (const strength of [0.5, 1.8]) {
    const crop = camera(sized(1280, 720, 832, 480, clip("a", 2, 3, { props: { cropT: 5, cropB: 5 } })), name, strength);
    assert.strictEqual(bare(crop, byId(crop, "a")), "", `${name}, cropped`);
    const over = camera(sized(832, 480, 832, 480, clip("a", 2, 3, { keyframes: pan, props: { fit: "cover" } })), name, strength);
    assert.strictEqual(bare(over, byId(over, "a")), "", `${name}, over a pan`);
    for (const [change, more] of [[{ width: 1280, height: 720 }], [{ width: 640, height: 360 }], [{ width: 3840, height: 2160 }], [{ width: 1080, height: 1920 }, { fit: "cover" }], [{ width: 1440, height: 1440 }, { fit: "cover" }], [{}, { cropL: 6 }], [{}, { cropT: 4, cropB: 7 }]]) {
      for (const piece of [false, true]) {
        const doc = camera(sized(1920, 1080, 832, 480), name, strength), later = piece ? attempt(doc, (draft) => ops.EDITS.trim(draft, { ids: ["a"], start: 0.7, end: 2.1 })) : doc;
        Object.assign(later, change);
        Object.assign(byId(later, "a").props, more);
        ops.refitCamera(later, byId(later, "a"));
        assert.strictEqual(bare(later, byId(later, "a")), "", `${name} x${strength}${piece ? ", a piece" : ""}, then ${JSON.stringify([change, more])}`);
        const once = structuredClone(later);
        ops.refitCamera(later, byId(later, "a"));
        assert.deepStrictEqual(later, once, "it is converted once");
      }
    }
  }
});

test("a crop that is no crop for a moment while it is typed does not harm a camera move", () => {
  for (const name of Object.keys(ops.MOVES)) for (const typed of [{ cropT: 120 }, { cropL: 60, cropR: 60 }, { cropT: -3 }, { cropT: 97 }, { cropL: NaN }, { cropL: "" }, { cropL: null }, { cropT: 95, cropB: 95, cropL: 95, cropR: 95 }]) {
    const doc = camera(sized(1920, 1080, 832, 480), name), item = byId(doc, "a"), before = structuredClone(item.keyframes);
    Object.assign(item.props, typed);
    ops.refitCamera(doc, item);
    for (const keys of Object.values(item.keyframes)) assert.ok(keys.every(({ v }) => Number.isFinite(v)), `${name}: ${JSON.stringify(typed)}`);
    for (const key of Object.keys(typed)) delete item.props[key];
    ops.refitCamera(doc, item);
    for (const [channel, keys] of Object.entries(before)) keys.forEach(({ v }, i) => near(item.keyframes[channel][i].v, v, `${name}: ${channel} after ${JSON.stringify(typed)}`, 1e-3 * Math.max(1, Math.abs(v))));
  }
});

test("a place found anew for the clip is not undone when the camera stops", () => {
  const old = [{ t: 0, v: 300 }, { t: 4, v: -300 }], fresh = [{ t: 0, v: 90 }, { t: 4, v: 10 }], follow = { props: { reframe: "follow", fit: "cover" }, keyframes: { x: old } };
  for (const name of Object.keys(ops.MOVES)) for (const x of [fresh, null]) {
    const doc = camera(make(clip("a", 0, 4, follow)), name), item = byId(doc, "a"), { x: _, y: __, ...others } = item.keyframes;
    item.keyframes = x ? { ...others, x } : others; // as the editor's reframeClips leaves it
    item.props.reframe = x ? "follow" : "centre";
    ops.reframed(item);
    const places = ["pan left", "pan right", "tilt up", "tilt down", "drift"].includes(name); // it needs the place itself, so it is over
    assert.strictEqual(item.props.move?.name, places ? undefined : name);
    if (places) assert.deepStrictEqual(item.keyframes, x ? { x } : {}, name);
    if (x) { // without a visit to the disk in between: each key is stretched once, and one that is taken off stays off
      const slow = byId(attempt(doc, (draft) => ops.EDITS.speed(draft, { ids: ["a"], value: 0.5 })), "a"), cleared = structuredClone(doc);
      assert.deepStrictEqual([slow.duration, slow.keyframes.x], [8, [{ t: 0, v: 90 }, { t: 8, v: 10 }]], `${name} at half the speed`);
      delete byId(cleared, "a").keyframes.x;
      for (const next of [name, "none"]) assert.strictEqual(places ? undefined : byId(camera(cleared, next, 1.5), "a").keyframes.x, undefined, `${name}, then ${next}: x was cleared`);
    }
    const now = byId(camera(doc, "none"), "a");
    assert.deepStrictEqual([now.keyframes, now.props.move], [x ? { x } : {}, undefined], `${name}, ${x ? "followed" : "centred"} again`);
  }
});

test("a followed clip that is reversed during a camera move still follows, and the move stays as it is", () => {
  const x = [{ t: 0, v: -300 }, { t: 1, v: -300, ease: "linear" }, { t: 4, v: 500, ease: "linear" }], doc = make(clip("a", 0, 4, { props: { reframe: "follow", fit: "cover" }, keyframes: { x } }));
  const turned = (project) => attempt(project, (draft) => ops.reverse(draft, "a", { ...file(4), reversed: { of: "v10", in: 1, seconds: 4, sound: "v10" } }));
  for (const name of Object.keys(ops.MOVES)) {
    const during = turned(camera(doc, name)), channels = Object.keys(byId(camera(make(clip("a", 0, 4)), name), "a").keyframes);
    for (const channel of channels) assert.deepStrictEqual(byId(during, "a").keyframes[channel], byId(camera(doc, name), "a").keyframes[channel], `${name}: ${channel}`);
    assert.deepStrictEqual(byId(camera(during, "none"), "a").keyframes.x, byId(turned(doc), "a").keyframes.x, name);
  }
});

test("a move that was changed by hand is converted to a new size, not made anew", () => {
  const doc = camera(sized(1920, 1080, 1920, 1080), "pan left"), item = byId(doc, "a");
  item.keyframes.x[1].v = 100;
  Object.assign(doc, { width: 1280, height: 720 });
  ops.refitCamera(doc, item);
  near(item.keyframes.x[1].v, 100 * 1280 / 1920, "the key that was moved");
});

test("a camera move starts from the clip's own place and size, and none gives the clip back", () => {
  const own = { props: { scale: 0.5, x: 300, rotation: 10, opacity: 0.8 }, keyframes: { opacity: [{ t: 0, v: 0 }, { t: 1, v: 0.8 }], brightness: [{ t: 0, v: 90 }] } }, doc = make(clip("a", 0, 4, own));
  for (const name of Object.keys(ops.MOVES)) {
    const now = camera(doc, name), item = byId(now, "a");
    assert.deepStrictEqual([item.keyframes.opacity, item.keyframes.brightness, item.props.move.name], [own.keyframes.opacity, own.keyframes.brightness, name]);
    assert.ok(item.keyframes.scale[0].v >= 0.5 && item.keyframes.scale[0].v < 1);
    assert.deepStrictEqual(camera(now, "none"), doc, name);
    assert.deepStrictEqual(camera(camera(now, "roll", 1.8), "push in"), camera(doc, "push in"), `${name}, roll, push in`);
  }
  near(byId(camera(doc, "pan left"), "a").keyframes.x[0].v, 300 - 0.1 * 1000 * 0.5, "the pan begins at its own place");
  assert.deepStrictEqual(camera(doc, "none"), doc);
});

test("pan left turns the camera to the left, tilt up turns it up", () => {
  const at = (name, channel) => byId(camera(abc(), name), "a").keyframes[channel].map(({ v }) => v);
  assert.ok(at("pan left", "x")[0] < at("pan left", "x")[1] && at("pan right", "x")[0] > at("pan right", "x")[1]); // the picture goes the other way
  assert.ok(at("tilt up", "y")[0] < at("tilt up", "y")[1] && at("tilt down", "y")[0] > at("tilt down", "y")[1]);
});

test("the assistant's animations and camera moves take each other's place", () => {
  const frames = [{ at: 0, scale: 1 }, { at: 1, scale: 1.2 }], animated = attempt(abc(), (draft) => ops.EDITS.animate(draft, { ids: ["a"], frames }));
  assert.deepStrictEqual(attempt(camera(abc(), "handheld"), (draft) => ops.EDITS.animate(draft, { ids: ["a"], frames })), animated);
  const over = camera(animated, "push in");
  assert.deepStrictEqual(byId(over, "a").keyframes, byId(camera(abc(), "push in"), "a").keyframes);
  assert.deepStrictEqual(camera(over, "none"), animated); // the camera stops, and the clip moves as before
  assert.deepStrictEqual(ops.motionOf(byId(camera(animated, "none"), "a")), []); // "None" once more takes that away too
});

test("none gives back the clip's own movement and shake, also of a piece and at another speed", () => {
  const own = { props: { shake: 6, shakeSpeed: 20 }, keyframes: { scale: [{ t: 0, v: 1 }, { t: 4, v: 2 }], x: [{ t: 1, v: 5 }], rotation: [{ t: 0, v: 0 }, { t: 4, v: 8 }], opacity: [{ t: 0, v: 0 }, { t: 1, v: 1 }] } }, doc = make(clip("a", 0, 4, own));
  const trim = (project) => attempt(project, (draft) => ops.EDITS.trim(draft, { ids: ["a"], start: 1, end: 3 })), fast = (project) => attempt(project, (draft) => ops.EDITS.speed(draft, { ids: ["a"], value: 2 }));
  const second = (project) => { // the part behind a cut, under the old name
    const now = attempt(project, (draft) => ops.EDITS.split(draft, { ids: ["a"], at: 1.5 }));
    return { ...now, clips: [{ ...row(now)[1], id: "a" }] };
  };
  for (const name of Object.keys(ops.MOVES)) {
    assert.deepStrictEqual(camera(camera(camera(doc, name), "roll"), "none"), doc, name);
    for (const [change, what] of [[trim, "trimmed"], [fast, "faster"], [second, "cut"]]) {
      const [now, plain] = [camera(change(camera(doc, name)), "none"), change(doc)].map((project) => byId(project, "a"));
      for (const channel of ["scale", "x", "rotation", "opacity"]) for (let t = 0; t <= plain.duration; t += 0.1) near(kfChannel(now, channel, t, 0), kfChannel(plain, channel, t, 0), `${channel} after ${name}, ${what}, at ${t}`, 0.02);
      assert.deepStrictEqual([now.props.shake, now.props.shakeSpeed], [6, 20]);
    }
  }
});

test("somebody who is followed stays in the picture during a move", () => {
  const x = [{ t: 0, v: 300 }, { t: 4, v: -300 }], doc = make(clip("a", 0, 4, { props: { reframe: "follow", fit: "cover" }, keyframes: { x } }));
  assert.deepStrictEqual([byId(camera(doc, "push in"), "a").keyframes.x, camera(doc, "none")], [x, doc]);
});

test("a speed curve keeps the length of the clip and the part of its file, also for its separated sound", () => {
  for (const name of Object.keys(ops.CURVES)) for (const speed of [undefined, 0.25, 0.5, 1, 2, 4]) for (const duration of [0.1, 0.5, 2.3]) {
    const more = { linkGroup: "g", in: 0.2, ...(speed && { props: { speed } }) }, doc = make(clip("a", 1, duration, more), clip("s", 1, duration, { ...more, kind: "audio", track: "A1" }));
    const now = curve(doc, name);
    for (const id of ["a", "s"]) {
      const item = byId(now, id), was = byId(doc, id);
      assert.deepStrictEqual([item.start, item.duration, item.in], [was.start, was.duration, was.in]);
      near(mediaTimeAt(item, item.start + duration), mediaTimeAt(was, was.start + duration), `${name} at ${speed}x for ${duration} s`, 0.01);
      assert.ok(item.keyframes.speed.every(({ v }) => v >= 0.1 && v <= 8), `${name} at ${speed}x`);
    }
    assert.deepStrictEqual(curve(now, "none"), doc);
    assert.deepStrictEqual(curve(now, "speed up"), curve(doc, "speed up"));
  }
});

test("a piece of a clip with a speed curve, or one with keys made by hand, shows the same part of its file with another curve", () => {
  const more = { linkGroup: "g", in: 0.2 }, hand = { speed: [{ t: 0, v: 0.5, ease: "linear" }, { t: 5, v: 2.5, ease: "linear" }] };
  const whole = make(clip("a", 1, 5, more), clip("s", 1, 5, { ...more, kind: "audio", track: "A1" }));
  const byHand = make(clip("a", 1, 5, { ...more, keyframes: hand }), clip("s", 1, 5, { ...more, kind: "audio", track: "A1", keyframes: hand }));
  for (const name of Object.keys(ops.CURVES)) for (const start of [curve(whole, name), byHand]) {
    const cut = attempt(start, (draft) => ops.EDITS.split(draft, { ids: ["a"], at: 2.5 }));
    for (const { id } of row(cut)) for (const next of ["none", ...Object.keys(ops.CURVES)]) {
      const now = curve(cut, next, [id]);
      for (const was of cut.clips) near(mediaTimeAt(byId(now, was.id), end(was)), mediaTimeAt(was, end(was)), `${name}, cut, ${next}: the end of ${was.kind} ${was.id}`, 0.012);
    }
  }
});

test("a piece of a clip with a speed curve gets the speed that is asked for, and shows the same part of its file", () => {
  for (const name of Object.keys(ops.CURVES)) for (const by of ["hand", "assistant"]) for (const value of [0.5, 1, 2]) {
    const doc = curve(make(clip("a", 0, 8, { linkGroup: "g" }), clip("s", 0, 8, { kind: "audio", track: "A1", linkGroup: "g" })), name);
    const cut = by === "assistant" ? attempt(doc, (draft) => ops.EDITS.trim(draft, { ids: ["a"], start: 3.3, end: 5.5 }))
      : { ...doc, clips: doc.clips.map((item) => ({ ...item, start: 3.3, in: sourceIn(item, 3.3), duration: 2.2, keyframes: shiftKF(item.keyframes, 3.3, 2.2) })) };
    const before = byId(cut, "a"), film = mediaTimeAt(before, end(before)) - before.in;
    near(ops.meanSpeed(before), film / 2.2, `${name}: what the slider says`, 1e-4);
    const now = attempt(cut, (draft) => ops.EDITS.speed(draft, { ids: ["a"], value }));
    for (const item of now.clips) {
      near(ops.meanSpeed(item), value, `${name}, cut by ${by}, at ${value}x: the speed of the ${item.kind}`, 2e-3);
      near(mediaTimeAt(item, end(item)) - item.in, film, `${name}, cut by ${by}, at ${value}x: the part of the file`, 5e-3);
    }
  }
});

test("a piece at the highest speed keeps its part of the file, although nothing runs faster than 8x", () => {
  let capped = 0;
  for (const name of Object.keys(ops.CURVES)) for (const [from, to] of [[12, 45], [15, 30], [0, 20], [40, 60]]) for (const value of [3, 3.5, 4]) {
    const doc = curve(make(clip("a", 0, 60)), name), piece = { ...byId(doc, "a"), start: from, in: sourceIn(byId(doc, "a"), from), duration: to - from, keyframes: shiftKF(byId(doc, "a").keyframes, from, to - from) };
    const film = mediaTimeAt(piece, to) - piece.in, now = byId(attempt({ ...doc, clips: [piece] }, (draft) => ops.EDITS.speed(draft, { ids: ["a"], value })), "a");
    near(mediaTimeAt(now, end(now)) - now.in, film, `${name}, ${from} to ${to} s at ${value}x`, 0.02);
    capped += now.keyframes.speed.some(({ v }) => v > 8);
  }
  assert.ok(capped); // or this has tested nothing
});

test("a picture and its sound stay together when a key was moved on only one of them", () => {
  for (const name of Object.keys(ops.CURVES)) for (const ids of [["a"], ["s"], ["a", "s"]]) {
    let doc = curve(make(clip("a", 0, 8, { linkGroup: "g" }), clip("s", 0, 8, { kind: "audio", track: "A1", linkGroup: "g" })), name);
    byId(doc, "a").keyframes.speed.at(-1).t = 6.5;
    const film = mediaTimeAt(byId(doc, "a"), 8) - byId(doc, "a").in;
    for (const value of [2, 0.5, 1]) {
      doc = attempt(doc, (draft) => ops.EDITS.speed(draft, { ids, value }));
      near(byId(doc, "s").duration, byId(doc, "a").duration, `${name} of ${ids} at ${value}x: the length`, 1e-3);
      near(byId(doc, "a").duration, film / value, `${name} of ${ids} at ${value}x: the picture's length`, 0.01);
    }
    doc = curve(doc, "none");
    assert.strictEqual(byId(doc, "s").props.speed, byId(doc, "a").props.speed, name);
  }
});

test("how long a part of the file lasts is right when two speed keys lie at one time", () => {
  for (const [keys, back] of [[[[1.2, 1], [1.2, 4]]], [[[0.5, 2], [1.2, 1], [1.2, 4]]], [[[1.2, 1], [1.2, 4], [3, 0.5]]], [[[-1.2, 4], [-1.2, 1]], true], [[[-3, 0.5], [-1.2, 4], [-1.2, 1]], true]]) {
    const item = clip("a", 0, 60, { keyframes: { speed: keys.map(([t, v]) => ({ t, v, ease: "linear" })) } });
    for (const time of [0.6, 1.1, 1.5, 4, 9]) {
      const shown = (t) => (back ? item.in - sourceIn(item, -t) : mediaTimeAt(item, t) - item.in), film = shown(time);
      near(shown(timeFor(item, film, back)), film, `${JSON.stringify(keys)}, ${time} s${back ? " back" : ""}`, 0.015);
    }
  }
});

test("steady after a curve and any speed is exactly that speed", () => {
  for (const name of Object.keys(ops.CURVES)) for (let value = 0.25; value <= 4; value += 0.05) for (const duration of [0.4, 5.062, 60]) {
    const speed = +value.toFixed(2), now = attempt(curve(make(clip("a", 0, duration)), name), (draft) => ops.EDITS.speed(draft, { ids: ["a"], value: speed }));
    assert.strictEqual(byId(curve(now, "none"), "a").props.speed, speed, `${name} at ${speed}x for ${duration} s`);
  }
});

test("an AI shot in place of one with a speed curve has none", () => {
  const now = attempt(curve(abc(), "speed up"), (draft) => ops.replaceShot(draft, "a", file(4), { prompt: "x" }));
  assert.deepStrictEqual([byId(now, "a").props.curve, byId(now, "a").keyframes.speed], [undefined, undefined]);
});

test("a curve that would run faster or slower than a clip can is refused", () => {
  const cut = attempt(curve(make(clip("a", 0, 8, { props: { speed: 0.25 } })), "slow middle"), (draft) => ops.EDITS.trim(draft, { ids: ["a"], start: 3.5, end: 5 }));
  assert.throws(() => curve(cut, "slow middle"), /too slow or too fast/);
});

test("how long a part of the file lasts, with and without a speed curve", () => {
  for (const name of ["none", ...Object.keys(ops.CURVES)]) for (const speed of [0.5, 1, 3]) {
    const item = byId(curve(make(clip("a", 2, 3, { props: { speed } })), name), "a"), longer = { ...item, duration: 9 };
    for (const t of [0.05, 0.4, 1.5, 3, 7.77]) near(timeFor(longer, mediaTimeAt(longer, 2 + t) - item.in), t, `${name} at ${speed}x, ${t} s on`, 0.01);
    for (const t of [0.3, 2]) near(timeFor(item, item.in - sourceIn(item, -t), true), t, `${name} at ${speed}x, ${t} s back`, 0.01);
    // the start of a clip that was cut can be pulled out as far as the cut took away, whatever the speed was there
    const whole = byId(curve(make(clip("a", 0, 5, { props: { speed } })), name), "a");
    const piece = { ...whole, start: 3, in: sourceIn(whole, 3), duration: 2, keyframes: shiftKF(whole.keyframes, 3, 2) };
    near(timeFor(piece, piece.in - whole.in, true), 3, `${name} at ${speed}x, the start of a piece`, 0.02);
  }
});

test("a clip that is reversed has the curve that it shows", () => {
  for (const [name, turned] of [["speed up", "slow down"], ["slow down", "speed up"], ["slow middle", "slow middle"]]) {
    const doc = curve(make(clip("a", 0, 4)), name), item = byId(doc, "a"), seconds = mediaTimeAt(item, 4) - item.in;
    const copy = { ...file(seconds), reversed: { of: "v10", in: item.in, seconds, sound: "v10" } }, now = attempt(doc, (draft) => ops.reverse(draft, "a", copy));
    assert.strictEqual(byId(now, "a").props.curve, turned);
    assert.deepStrictEqual(byId(now, "a").keyframes.speed.map(({ v }) => v), byId(curve(make(clip("a", 0, 4)), turned), "a").keyframes.speed.map(({ v }) => v));
  }
});

test("a shot that goes on from a clip on an upper lane comes right behind that clip", () => {
  const doc = abc(clip("top", 1, 2, { track: "V2" })), before = structuredClone(row(doc));
  const now = attempt(doc, (draft) => ops.addShot(draft, file(3), { after: "top" })), made = now.clips.at(-1);
  assert.deepStrictEqual([made.start, made.track, row(now)], [3, "V2", before]);
  const full = attempt(abc(clip("top", 1, 2, { track: "V2" }), clip("next", 3.5, 2, { track: "V2" })), (draft) => ops.addShot(draft, file(3), { after: "top" })).clips.at(-1);
  assert.deepStrictEqual([full.start, full.track], [3, "V3"]);
});

test("a still picture out of a clip with a move stands still", () => {
  const now = attempt(camera(abc(), "push in"), (draft) => ops.freeze(draft, "a", 2, file(null, "image"))), still = now.clips.find(({ kind }) => kind === "image");
  assert.deepStrictEqual([still.props.move, still.keyframes, still.props.scale > 1], [undefined, {}, true]);
  assert.deepStrictEqual(attempt(now, (draft) => ops.EDITS.camera(draft, { ids: [still.id], name: "none" })), now);
});

test("what the camera cannot do is said, and a locked clip stays as it is", () => {
  for (const name of ["orbit", "", "constructor", "toString", undefined, null]) {
    assert.throws(() => camera(abc(), name), /camera cannot/);
    assert.throws(() => curve(abc(), name), /does not exist/);
  }
  assert.throws(() => curve(make(clip("a", 0, 4, { mediaId: "pic", kind: "image" })), "speed up"), /only videos/);
  assert.throws(() => camera(make(clip("a", 0, 4, { locked: true })), "push in"), /locked/);
  assert.throws(() => curve(make(clip("a", 0, 4, { linkGroup: "g" }), clip("s", 0, 4, { linkGroup: "g", kind: "audio", track: "A1", locked: true })), "speed up"), /locked/);
});
