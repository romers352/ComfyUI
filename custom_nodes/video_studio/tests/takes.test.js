// The earlier versions of a shot. Run: node --test tests/takes.test.js
const { test } = require("node:test");
const assert = require("node:assert");
const ops = require("../editor/studio/ops.js");
const { mediaTimeAt, forDoc: docOps } = require("../editor/edit-ops.js");

const file = (name, duration = 5, more = {}) => ({ name, src: `/${name}`, kind: "video", duration, width: 64, height: 36, fps: 24, audioChannels: 2, ...more });
const clip = (id, start, duration, more = {}) => ({ id, mediaId: "m1", kind: "video", track: "V1", start, in: 1, duration, name: id, props: { studio: { prompt: "first" } }, keyframes: {}, ...more });
const make = (...clips) => ({ name: "t", width: 1000, height: 500, fps: 24, revision: 1, media: [{ id: "m1", ...file("one", 10) }], clips, markers: [] });
const get = (doc, id) => doc.clips.find((other) => other.id === id);
const src = (doc, id = "a") => doc.media.find((item) => item.id === get(doc, id).mediaId).src;
const saved = (doc) => JSON.parse(JSON.stringify(doc)); // what a save and an undo step do
const show = (doc, at, id = "a") => { const next = saved(doc); ops.showTake(next, id, at); return saved(next); };
const again = (doc, media, studio = { prompt: media.name }, was = null, id = "a") => { const next = saved(doc); ops.replaceShot(next, id, media, studio, was); return saved(next); };
const shown = ({ in: from, duration, start, track, props: { takes, ...props }, keyframes }) => ({ in: from, duration, start, track, props, keyframes });
const end = ({ start, duration }) => start + duration;
const withoutTakes = (doc) => doc.clips.map(({ props: { takes, ...props }, ...rest }) => ({ ...rest, props })); // all of every clip
const near = (a, b, why = "") => assert.ok(Math.abs(a - b) < 0.002, `${why} ${a} is not ${b}`);

test("a shot that is made again keeps its earlier versions, and each one comes back as it was", () => {
  const speed = [{ t: 0, v: 1, ease: "linear" }, { t: 4, v: 1.4, ease: "linear" }];
  const first = make(clip("a", 0, 4, { props: { studio: { prompt: "first" }, fit: "cover", curve: "speed up", speed: 1.2 }, keyframes: { speed, scale: [{ t: 0, v: 1 }, { t: 4, v: 1.2 }] } }), clip("b", 4, 3));
  const second = again(first, file("two", 5)), third = again(second, file("three", 2));
  assert.deepStrictEqual([src(second), src(third), get(third, "a").props.takes.list.length, get(third, "a").props.takes.at], ["/two", "/three", 3, 2]);
  assert.ok(get(third, "a").duration < 2.01 && Math.abs(get(third, "b").start - get(third, "a").duration) < 0.002, "a shorter take closes the gap");
  for (const order of [[0, 2, 1, 0], [1, 0, 2]]) {
    let doc = third;
    for (const at of order) {
      doc = show(doc, at);
      const was = [first, second, third][at];
      assert.deepStrictEqual([src(doc), shown(get(doc, "a")), get(doc, "b").start], [src(was), shown(get(was, "a")), get(was, "b").start], `take ${at + 1} after ${order}`);
    }
  }
  assert.deepStrictEqual(get(show(third, 0), "a").props.studio, { prompt: "first" });
});

test("place, look, camera and neighbours stay when another take is shown", () => {
  const more = { props: { studio: { prompt: "p" }, brightness: 12, move: { name: "push in" } }, keyframes: { scale: [{ t: 0, v: 1 }, { t: 3, v: 1.3 }] }, transitionIn: { type: "fade", duration: 0.5 } };
  const doc = again(make(clip("x", 0, 4.5), clip("a", 4, 3, more), clip("b", 7, 2)), file("two", 5)), back = show(doc, 0), a = get(back, "a");
  assert.deepStrictEqual([a.start, a.duration, a.track, a.props.brightness, a.props.move, a.keyframes, a.transitionIn, back.clips.map(({ id }) => id)],
    [4, 3, "V1", 12, more.props.move, more.keyframes, more.transitionIn, ["x", "a", "b"]]);
  a.props.brightness = -5; // changed on this take, and it is the look of the clip
  assert.strictEqual(get(show(back, 1), "a").props.brightness, -5);
});

test("after a trim or a cut every take shows the same moment", () => {
  const doc = again(make(clip("a", 0, 4), clip("b", 4, 3)), file("two", 5)); // second 1 of the old file is second 0 of the new one
  docOps(doc).splitClipAt(get(doc, "a"), 2.5);
  const right = doc.clips.find(({ id, start }) => !["a", "b"].includes(id) && start === 2.5), now = saved(doc);
  near(get(now, right.id).in, 2.5);
  const other = show(now, 0, right.id);
  near(get(other, right.id).in, 3.5, "the right half");
  near(get(other, right.id).duration, 1.5);
  assert.deepStrictEqual([src(other, "a"), src(other, right.id)], ["/two", "/one"], "the halves have takes of their own");
  const left = show(now, 0, "a");
  near(get(left, "a").in, 1), near(get(left, "a").duration, 2.5);
  // three takes, trimmed two times on different ones
  let three = again(now, file("three", 5), { prompt: "3" }, null, right.id);
  const cut = (by) => { const item = get(three, right.id); Object.assign(item, { in: item.in + by, start: item.start + by, duration: item.duration - by }); };
  const start = get(three, right.id).in;
  cut(0.2); three = show(three, 1, right.id);
  near(get(three, right.id).in, 2.7, "take 2 after the first trim");
  cut(0.3); three = show(three, 0, right.id);
  near(get(three, right.id).in, 4, "take 1 after both");
  three = show(three, 2, right.id);
  near(get(three, right.id).in, start + 0.5, "take 3 after both");
});

test("a take never reaches outside its file, and gives its length back", () => {
  const doc = again(make(clip("a", 0, 6, { in: 0 }), clip("b", 6, 3)), file("short", 2));
  assert.deepStrictEqual([get(doc, "a").duration, get(doc, "b").start], [2, 2]);
  const back = show(doc, 0);
  assert.deepStrictEqual([get(back, "a").duration, get(back, "b").start], [6, 6]);
  // the last second of a long take has no such moment in a short one: its last part is shown
  const late = saved(back);
  Object.assign(get(late, "a"), { in: 5, duration: 1 });
  const end = get(show(late, 1), "a");
  assert.ok(end.in >= 0 && end.in + end.duration <= 2.001 && end.duration > 0.9, JSON.stringify([end.in, end.duration]));
});

test("on a lane above, a take does not run into the next clip", () => {
  let doc = again(make(clip("base", 0, 20, { in: 0, mediaId: "m1" }), clip("a", 0, 6, { track: "V2", in: 0 })), file("short", 2));
  assert.strictEqual(get(doc, "a").duration, 2);
  doc.clips.push(clip("next", 3, 2, { track: "V2" }));
  doc = show(doc, 0);
  assert.deepStrictEqual([get(doc, "a").duration, get(doc, "next").start], [3, 3]);
});

test("a better version of a part of a clip is a take too", () => {
  const was = { src: "/one", in: 1, seconds: 4 }, doc = again(make(clip("a", 0, 4)), file("sharp", 4), null, was);
  assert.deepStrictEqual([get(doc, "a").in, get(doc, "a").props.studio.prompt], [0, "first"]);
  Object.assign(get(doc, "a"), { in: 1.5, duration: 2 });
  near(get(show(doc, 0), "a").in, 2.5);
});

test("a clip that plays backwards goes back to an earlier take, and comes back backwards", () => {
  const doc = again(make(clip("a", 0, 4)), file("two", 5)), turned = doc.media.find(({ src }) => src === "/two");
  ops.reverse(doc, "a", { ...file("owt", 4), reversed: { of: turned.id, sound: turned.id, in: 0, seconds: 4 } });
  assert.strictEqual(src(doc), "/owt");
  const other = show(doc, 0);
  assert.strictEqual(src(other), "/one"), near(get(other, "a").in, 1);
  assert.strictEqual(src(show(other, 1)), "/owt");
});

test("the separated sound goes with its picture, and the take is heard again", () => {
  const doc = make(clip("a", 0, 4, { linkGroup: "g", props: { volume: 0 } }), clip("s", 0, 4, { kind: "audio", track: "A1", linkGroup: "g", props: {} }), clip("b", 4, 3)), next = again(doc, file("two", 3));
  assert.deepStrictEqual(["a", "s"].map((id) => [src(next, id), get(next, id).start, get(next, id).in, get(next, id).duration]), [["/two", 0, 0, 3], ["/two", 0, 0, 3]]);
  assert.strictEqual(get(next, "a").props.volume, 0, "it is not heard twice");
  assert.deepStrictEqual(withoutTakes(show(next, 0)), withoutTakes(doc));
});

test("what cannot be done changes nothing", () => {
  const doc = again(make(clip("a", 0, 4), clip("b", 4, 2)), file("two", 5));
  for (const [change, id, at] of [[() => {}, "a", 2], [() => {}, "a", -1], [() => {}, "a", 0.5], [() => {}, "b", 0], [() => {}, "gone", 0], [(d) => { d.lockedTracks = ["V1"]; }, "a", 0], [(d) => { get(d, "a").locked = true; }, "a", 0],
    ...[5, [], { list: 5, at: 0 }, { list: [], at: 0 }, { list: [null, {}], at: 0 }, { list: [{ media: { src: 5 }, shift: 0 }], at: 0 }, { list: [{ media: { src: "/x" } }], at: 0 }].map((takes) => [(d) => { get(d, "a").props.takes = takes; }, "a", 0])]) {
    const copy = saved(doc);
    change(copy);
    const before = saved(copy);
    assert.throws(() => ops.attempt(copy, (draft) => ops.showTake(draft, id, at)), Error);
    assert.deepStrictEqual(saved(copy), before);
  }
  const broken = saved(doc);
  get(broken, "a").props.takes = { list: [null], at: 0 };
  assert.strictEqual(get(again(broken, file("three", 5)), "a").props.takes.list.length, 2, "damaged takes do not stop a new shot");
});

test("random cuts, trims and takes never leave a file, and takes keep their distance", () => {
  let seed = 7;
  const random = (n) => (seed = (seed * 16807) % 2147483647) % n;
  for (let round = 0; round < 300; round++) {
    let doc = make(clip("a", 0, 4), clip("b", 4, 3));
    for (let step = 0, made = 0; step < 14; step++) {
      const pictures = doc.clips.filter(({ kind }) => kind === "video"), item = pictures[random(pictures.length)], takes = ops.takesOf(item);
      const what = random(5);
      if (what === 0 && (takes?.list.length || 0) < 4) doc = again(doc, file(`n${made++}`, 1 + random(8)), { prompt: "n" }, null, item.id);
      else if (what === 1 && item.duration > 0.6) { docOps(doc).splitClipAt(item, item.start + 0.25 + random(Math.floor((item.duration - 0.5) * 100)) / 100); doc = saved(doc); }
      else if (what === 2 && item.duration > 0.8) { const by = random(40) / 100; Object.assign(item, { in: item.in + by, duration: item.duration - by }); }
      else if (what === 3) item.keyframes = { ...item.keyframes, x: [{ t: 0, v: step }] };
      else if (takes) {
        const at = random(takes.list.length), there = show(doc, at, item.id), back = show(there, takes.at, item.id);
        assert.deepStrictEqual([src(back, item.id), shown(get(back, item.id))], [src(doc, item.id), shown(get(doc, item.id))], `there and back, round ${round}`);
        doc = there;
      }
      for (const one of doc.clips) {
        const media = doc.media.find(({ id }) => id === one.mediaId), stop = mediaTimeAt(one, one.start + one.duration);
        assert.ok(one.duration > 0 && one.in >= 0 && stop <= media.duration + 0.01, `round ${round}: ${one.id} reads ${one.in} to ${stop} of ${media.duration}`);
      }
    }
  }
});

// ---------- what testers found ----------

test("what is locked keeps its place: another take, a new version and a new shot are refused (T7)", () => {
  const doc = again(crowd(), file("short", 3));
  Object.assign(get(doc, "t"), { start: 7.5 }); // on the shot behind
  let refused = 0;
  for (const lane of ["V1", "V2", "V3", "V4", "A1", "A2"]) {
    const locked = { ...saved(doc), lockedTracks: [lane] }, before = saved(locked), on = (now) => others(now).filter(({ track }) => track === lane);
    for (const change of [(draft) => ops.showTake(draft, "a", 0), (draft) => ops.replaceShot(draft, "a", file("tiny", 1), { prompt: "t" }), (draft) => ops.addShot(draft, file("new", 2), { after: "a" })]) {
      try { assert.deepStrictEqual(on(ops.attempt(locked, change)), on(before), lane); } catch (error) { assert.match(error.message, /locked/); refused++; }
      assert.deepStrictEqual(saved(locked), before);
    }
    if (lane === "V1" || lane === "V2") assert.throws(() => ops.attempt(locked, (draft) => ops.showTake(draft, "a", 0)), /locked/, lane);
    if (lane === "V1") assert.throws(() => ops.attempt(locked, (draft) => ops.addShot(draft, file("new", 2))), /locked/);
  }
  assert.ok(refused >= 5, `${refused}`);
  assert.strictEqual(src(ops.attempt({ ...saved(doc), lockedTracks: ["V4"], clips: doc.clips.filter(({ track }) => track !== "V4") }, (draft) => { ops.showTake(draft, "a", 0); })), "/one", "an empty locked lane does not matter");
});

const title = (id, start, duration, more = {}) => ({ id, mediaId: null, kind: "text", track: "V2", start, in: 0, duration, name: id, props: { text: id }, keyframes: {}, ...more });
const sound = (id, start, duration, more = {}) => ({ id, mediaId: "m2", kind: "audio", track: "A1", start, in: 0, duration, name: id, props: {}, keyframes: {}, ...more });
const crowd = () => {
  const doc = make(clip("x", 0, 4.5, { in: 0 }), clip("a", 4, 10, { in: 0, transitionIn: { type: "fade", duration: 0.5 } }), clip("b", 12, 3, { transitionIn: { type: "fade", duration: 2 } }), clip("c", 15, 3),
    title("t", 11, 1), title("cap", 10.5, 2, { track: "V3", props: { text: "c", caption: true } }), clip("over", 11, 1, { track: "V4" }), sound("voice", 10, 2), sound("song", 0, 17.8, { track: "A2" }));
  doc.media[0].duration = 30;
  doc.media.push({ id: "m2", ...file("song", 60), kind: "audio" });
  doc.tracks = ["V4", "V3", "V2", "V1", "A1", "A2"].map((id) => ({ id, kind: id[0] === "V" ? "video" : "audio" }));
  ops.replaceShot(doc, "b", file("b2", 3), { prompt: "b2" }); // settles the row
  return saved(doc);
};
const others = (doc) => doc.clips.map(({ props: { takes, ...props }, mediaId, ...more }) => ({ ...more, props })).sort((a, b) => a.id.localeCompare(b.id));

test("there and back puts titles, voices, music, transitions and the shots behind where they were (T2, T3)", () => {
  const first = crowd(), second = again(first, file("short", 3)), third = again(second, file("shorter", 1)), seen = [first, second, third];
  assert.notDeepStrictEqual(others(second), others(first));
  let doc = third;
  for (const at of [0, 1, 0, 2, 1, 2, 0]) {
    doc = show(doc, at);
    assert.deepStrictEqual([src(doc), others(doc)], [src(seen[at]), others(seen[at])], `take ${at + 1}`);
  }
  get(doc, "a").props.brightness = 9, get(doc, "t").props.text = "new"; // no place changes with that
  const there = show(doc, 1);
  assert.deepStrictEqual([get(there, "a").props.brightness, get(there, "t").props.text, get(there, "t").start, get(there, "b").start], [9, "new", get(second, "t").start, get(second, "b").start]);
});

test("what the editor writes into a clip when it takes over a project is no change by the user", () => {
  const applied = (doc) => ({ ...doc, clips: saved(doc).clips.map((one) => ({ ...one, props: { x: 0, volume: 1, speed: 1, ...one.props } })) });
  const first = applied(crowd()), was = saved(ops.shownNow(crowd(), get(crowd(), "a"))), second = applied(again(first, file("short", 3), { prompt: "s" }, was)), place = (doc) => others(doc).map(({ props, ...more }) => more);
  assert.strictEqual(src(second), "/short");
  assert.deepStrictEqual(place(applied(show(second, 0))), place(first));
  assert.deepStrictEqual(place(applied(show(applied(show(second, 0)), 1))), place(second));
});

test("what the user moved in between stays there, and nothing lies on another clip", () => {
  const second = again(crowd(), file("short", 3));
  const moves = [(doc) => { get(doc, "t").start = 0.5; get(doc, "t").track = "V3"; }, (doc) => { get(doc, "c").duration = 1; }, (doc) => { doc.clips.push(clip("new", ops.end(get(doc, "c")), 4)); }, (doc) => { doc.clips = doc.clips.filter(({ id }) => id !== "c"); }, (doc) => { get(doc, "a").duration = 2; get(doc, "b").start -= 1; get(doc, "c").start -= 1; }];
  for (const [i, move] of moves.entries()) {
    const doc = saved(second);
    move(doc);
    const back = show(doc, 0), row = ops.row(back);
    if (i === 0) assert.deepStrictEqual([get(back, "t").start, get(back, "t").track], [0.5, "V3"]);
    if (i === 1) assert.strictEqual(get(back, "c").duration, 1);
    if (i === 4) assert.ok(get(back, "a").duration < 2.01, "the cut goes for all takes");
    for (let k = 2; k < row.length; k++) assert.ok(ops.end(row[k - 1]) - row[k].start < (row[k].transitionIn?.duration || 0) + 0.01, `change ${i}: ${row[k - 1].id} and ${row[k].id}`);
  }
});

test("a copy of a clip does not move the clips around the one it was copied from", () => {
  const doc = again(crowd(), file("short", 3)), copy = { ...structuredClone(get(doc, "a")), id: "copy", start: ops.end(get(doc, "c")) };
  doc.clips.push(copy);
  const place = (now) => others(now).filter(({ id, track }) => id !== "copy" && track === "V1");
  assert.deepStrictEqual(place(show(doc, 0, "copy")), place(doc));
});

test("a curve and a shorter file never read behind the end of the file (T3)", () => {
  for (const [name, keys] of [["speed up", [0.5, 2]], ["slow down", [2, 0.5]]]) {
    const doc = again(make(clip("a", 0, 6, { in: 0, props: { curve: name }, keyframes: { speed: keys.map((v, i) => ({ t: i * 6, v, ease: "linear" })) } })), file("sharp", 4), null, { src: "/one", in: 0, seconds: 9 });
    const a = get(doc, "a");
    near(mediaTimeAt(a, a.start + a.duration), 4, name);
  }
});

test("on a lane above, a take never grows over a clip that lies on it already (T2)", () => {
  const doc = again(make(clip("base", 0, 30, { in: 0 }), clip("a", 0, 8, { track: "V2", in: 0 })), file("short", 4));
  doc.clips.push(clip("on", 3, 2, { track: "V2" }), clip("far", 9, 2, { track: "V2" }));
  assert.strictEqual(get(show(doc, 0), "a").duration, 4);
});

test("a picture between two videos does not lose the moment (T4)", () => {
  const doc = make(clip("a", 0, 8, { mediaId: "p", kind: "image", in: 0 }));
  doc.media.push({ id: "p", name: "p", src: "/p.png", kind: "image" });
  const now = again(doc, file("film", 8));
  docOps(now).splitClipAt(get(now, "a"), 4);
  const right = now.clips.find(({ id }) => id !== "a").id;
  let half = show(saved(now), 0, right);
  assert.deepStrictEqual([src(half, right), get(half, right).in], ["/p.png", 0]);
  get(half, right).duration = 3;
  half = show(half, 1, right);
  assert.deepStrictEqual([get(half, right).in, get(half, right).duration], [4, 3]);
});

test("a take is as loud as its separated sound was", () => {
  const keys = [{ t: 0, v: 0, ease: "linear" }, { t: 4, v: 1, ease: "linear" }];
  for (const part of [{ props: { volume: 0.2 } }, { props: { volume: 0 } }, { props: {}, disabled: true }, { props: { volume: 0.5 }, keyframes: { volume: keys } }]) {
    const old = make(clip("a", 0, 4, { linkGroup: "g", props: { volume: 0 } }), clip("s", 0, 4, { kind: "audio", track: "A1", linkGroup: "g", ...part })), doc = again(old, file("two", 5)), back = show(doc, 0);
    for (const now of [doc, back]) assert.deepStrictEqual([get(now, "a").props.volume, get(now, "s").props, get(now, "s").keyframes, get(now, "s").disabled], [0, part.props, part.keyframes || {}, part.disabled]);
    assert.deepStrictEqual(withoutTakes(back), withoutTakes(old));
  }
});

test("a take that plays backwards can play forwards again, also when its original has left the list of files", () => {
  const doc = again(make(clip("a", 0, 4)), file("two", 5)), of = doc.media.find(({ src }) => src === "/two").id;
  ops.reverse(doc, "a", { ...file("owt", 4), reversed: { of, sound: of, in: 0, seconds: 4 } });
  const other = show(doc, 0);
  other.media = other.media.filter(({ src }) => src === "/one");
  const back = show(other, 1);
  assert.ok(ops.forwards(back, get(back, "a")));
  ops.reverse(back, "a");
  assert.deepStrictEqual([src(back), get(back, "a").in], ["/two", 0]);
});

test("a new shot for a clip that was changed meanwhile waits as a take (README: never changes a clip that you changed meanwhile)", () => {
  const doc = make(clip("a", 0, 6), clip("b", 6, 3)), was = saved(ops.shownNow(doc, get(doc, "a"))), next = saved(doc);
  ops.replaceShot(next, "a", file("same", 5), { prompt: "n" }, was);
  assert.strictEqual(src(next), "/same", "nothing was changed: it is put in");
  Object.assign(get(doc, "a"), { in: 3, duration: 4 });
  Object.assign(get(doc, "b"), { start: 4 });
  const now = saved(doc);
  ops.replaceShot(now, "a", file("new", 6), { prompt: "n" }, was);
  assert.deepStrictEqual([others(now), get(now, "a").props.takes.list.length, get(now, "a").props.takes.at], [others(doc), 2, 0]);
  const other = show(now, 1);
  assert.deepStrictEqual([src(other), get(other, "a").in, get(other, "a").duration, get(other, "a").props.studio], ["/new", 2, 4, { prompt: "n" }]);
  assert.deepStrictEqual(others(show(other, 0)), others(doc));
  for (const change of [(a) => { a.props.speed = 2; }, (a) => { a.props.curve = "speed up"; }, (a) => { a.duration = 5; }]) {
    const changed = saved(make(clip("a", 0, 6)));
    change(get(changed, "a"));
    ops.replaceShot(changed, "a", file("new", 6), { prompt: "n" }, was);
    assert.strictEqual(src(changed), "/one");
  }
});

test("random: every take shows the same moments, forwards or backwards, after cuts, turns and better versions", () => {
  let seed = 11, turned = 0, better = 0;
  const random = (n) => (seed = (seed * 16807) % 2147483647) % n;
  for (let round = 0; round < 400; round++) {
    let doc = make(clip("a", 0, 6, { in: 100 }), clip("b", 6, 3));
    doc.media[0].duration = 300;
    const film = { "/one": (t) => t - 100 }; // the moment that second t of a file shows, by hand and not by the code
    const a = () => get(doc, "a"), read = () => { const from = a().in, to = mediaTimeAt(a(), a().start + a().duration); return [film[src(doc)](from), film[src(doc)](to)]; }, span = () => read().sort((x, y) => x - y);
    for (let step = 0, made = 0; step < 12; step++) {
      const takes = ops.takesOf(a()), what = random(6), name = `/n${made++}`, file = { name, src: name, kind: "video", duration: 300, audioChannels: 2 };
      if (what === 0) { const [low] = span(); film[name] = (t) => low + t; doc = again(doc, file); } // a new shot begins with what the old one began with
      else if (what === 1) { const { in: from } = a(), seconds = mediaTimeAt(a(), a().start + a().duration) - from, old = film[src(doc)]; film[name] = (t) => old(t + from); doc = again(doc, { ...file, duration: seconds }, null, { src: src(doc), in: from, seconds }); better++; }
      else if (what === 2 && !doc.media.find(({ id }) => id === a().mediaId).reversed) {
        const from = a().in, seconds = mediaTimeAt(a(), a().start + a().duration) - from, old = film[src(doc)];
        film[name] = (t) => old(from + seconds - t);
        ops.reverse(doc, "a", { ...file, duration: seconds, reversed: { of: a().mediaId, sound: a().mediaId, in: from, seconds } });
        doc = saved(doc), turned++;
      } else if (what === 3 && a().duration > 2) { const by = random(100) / 200, item = a(); if (random(2)) Object.assign(item, { in: item.in + by, duration: item.duration - by }); else item.duration -= by; }
      else if (takes) { const [low, high] = span(); doc = show(doc, random(takes.list.length)); const now = span(); near(now[0], low, `round ${round}, step ${step}, first moment:`), near(now[1], high, `round ${round}, step ${step}, last moment:`); }
    }
  }
  assert.ok(turned > 300 && better > 300);
});

const lane = (id, kind, track, props) => clip(id, 0, 5, { in: 0, kind, track, props, linkGroup: "g" });
const loudest = (doc) => Math.max(...doc.clips.map(({ disabled, props: { volume = 1, gain = 0 } }) => (disabled ? 0 : volume * 10 ** (gain / 20))));

test("a picture and the video made of it show the same moment, also after a change of the picture", () => {
  for (const change of [() => {}, (a) => { a.duration -= 0.1; }, (a) => { a.props.speed = 0.5; a.duration = 6; }]) {
    const picture = make(clip("a", 3, 3, { in: 3, kind: "image" })); // the right half of a picture that was cut at second 3
    picture.media[0].kind = "image";
    const film = again(picture, file("film", 5)), back = show(film, 0);
    near(get(film, "a").in, 0);
    change(get(back, "a"));
    near(get(show(back, 1), "a").in, 0, `after ${change}`);
  }
});

test("a take that was slipped and then turned around: the other takes show the new moment", () => {
  const doc = again(make(clip("a", 0, 3, { in: 0 })), file("two", 5));
  get(doc, "a").in = 1.5;
  const of = get(doc, "a").mediaId, turned = saved(doc);
  ops.reverse(turned, "a", file("owt", 3, { reversed: { of, sound: of, in: 1.5, seconds: 3 } }), 3);
  const other = get(show(turned, 0), "a");
  near(other.in, 1.5), near(other.duration, 3);
});

test("a clip that was trimmed and turned around while a new version was made: that version shows the moments of the clip", () => {
  const doc = make(clip("a", 0, 5)), was = saved(ops.shownNow(doc, get(doc, "a")));
  Object.assign(get(doc, "a"), { in: 3, duration: 3 });
  ops.reverse(doc, "a", file("eno", 3, { reversed: { of: "m1", sound: "m1", in: 3, seconds: 3 } }), 3);
  const waiting = again(doc, file("new", 5), { prompt: "n" }, was);
  assert.strictEqual(src(waiting), "/eno", "the user's own change stays");
  const other = get(show(waiting, 1), "a");
  near(other.in, 2), near(other.duration, 3); // second 0 of the new file is second 1 of the old one
  const second = again(make(clip("a", 0, 5)), file("two", 5)), then = saved(ops.shownNow(second, get(second, "a"))); // the third one is made of the second one
  Object.assign(get(second, "a"), { in: 2, duration: 3 });
  const third = again(second, file("three", 5), { prompt: "3" }, then);
  near(get(show(third, 2), "a").in, 2), near(get(show(third, 0), "a").in, 3);
});

test("a new version is as loud as the shot was, also with the sound on lanes of its own", () => {
  for (const [left, right] of [[{ gain: -20 }, { gain: -20 }], [{ volume: 0 }, {}], [{}, { volume: 0 }], [{ volume: 0.2 }, { volume: 0.2 }], [{ volume: 0 }, { volume: 0 }]]) {
    const doc = make(lane("a", "video", "V1", { volume: 0 }), lane("l", "audio", "A1", { audioChannel: 0, pan: -1, ...left }), lane("r", "audio", "A2", { audioChannel: 1, pan: 1, ...right }));
    const second = again(doc, file("two", 5));
    near(loudest(second), loudest(doc), JSON.stringify([left, right])), near(loudest(show(second, 0)), loudest(doc), "and back");
  }
});

const part = (id, track, audioChannel, { props, ...own } = {}) => ({ ...lane(id, "audio", track, { audioChannel, pan: audioChannel ? 1 : -1, volume: 1, ...props }), ...own });
const split = (left, right, more) => ({ ...make({ ...lane("a", "video", "V1", { volume: 0 }), start: 1 }, { ...part("l", "A1", 0, left), start: 1 }, { ...part("r", "A2", 1, right), start: 1 }), ...more });
const hears = (doc) => doc.clips.filter(({ kind }) => kind === "audio").map(({ track, props: { audioChannel, pan } }) => [track, audioChannel, pan]);

test("what was done to the separated sound is still there in a new version, and back in the earlier one", () => {
  const keys = [{ t: 0, v: 0.5, ease: "linear" }, { t: 5, v: 1, ease: "linear" }], fade = { type: "fade", duration: 1, curve: "exp" };
  for (const [left, right, more] of [
    [{}, {}], [{ props: { gain: -24 } }, {}], [{ keyframes: { volume: keys, duck: keys } }, { disabled: true }], [{}, {}, { disabledTracks: ["A1", "A2"] }],
    [{ props: { pan: -0.6 }, fx: [{ type: "lowpass", freq: 900 }] }, {}], [{ transitionIn: fade, transitionOut: fade }, { transitionIn: fade }],
  ]) {
    const doc = split(left, right, more), sounds = (one) => one.clips.filter(({ kind }) => kind === "audio").map(({ mediaId, ...rest }) => rest);
    for (const seconds of [5, 3]) {
      const next = again(doc, file("two", seconds)), ends = (list) => list.map((sound) => ({ ...sound, duration: seconds }));
      assert.deepStrictEqual(sounds(next), ends(sounds(saved(doc))));
      assert.ok(next.clips.every((other) => src(next, other.id) === "/two"));
      assert.deepStrictEqual(withoutTakes(show(next, 0)), withoutTakes(saved(doc)));
    }
  }
});

test("the blend with the next shot is heard in a new version, and a fade by hand stays", () => {
  const fade = { type: "fade", duration: 1 }, doc = split({ transitionIn: fade, keyframes: { volume: [{ t: 0, v: 0.4, ease: "linear" }, { t: 5, v: 1, ease: "linear" }] } }, {});
  doc.clips.push(clip("b", 6, 5));
  const { doc: blended } = ops.apply(doc, [{ op: "transition", ids: ["b"], name: "dissolve", seconds: 1 }]), next = again(blended, file("two", 4));
  for (const now of [blended, next, show(next, 0)]) assert.deepStrictEqual([get(now, "l").transitionIn, get(now, "l").transitionOut?.duration, get(now, "r").transitionOut?.duration, end(get(now, "a")) - get(now, "b").start], [fade, 1, 1, 1]);
});

const FILES = { silent: { audioChannels: 0 }, mono: { audioChannels: 1 }, two: {}, six: { audioChannels: 6 }, still: { kind: "image", duration: undefined, audioChannels: undefined } };
const other = (name) => file(name, 5, FILES[name]);
const only = (doc) => doc.clips.filter(({ kind }) => kind === "audio").map(({ mediaId, ...rest }) => rest);

test("a file with other channels: the sounds stay as they are, and the earlier version is exactly as before", () => {
  const doc = split({ props: { gain: -6 } }, { props: { pan: 0.4 } });
  for (const name of Object.keys(FILES)) {
    const next = again(doc, other(name)), own = next.clips.filter(({ kind }) => kind === "audio");
    assert.deepStrictEqual(only(next).slice(0, 2), only(saved(doc)), name); // also with a file that has no such channel: that is silence
    assert.ok(own.every((sound) => sound.mediaId === get(next, "a").mediaId), name);
    assert.deepStrictEqual(withoutTakes(show(next, 0)), withoutTakes(saved(doc)), name);
    for (const later of Object.keys(FILES)) assert.deepStrictEqual(withoutTakes(show(again(next, other(later)), 0)), withoutTakes(saved(doc)), `${name}, ${later}`);
  }
  const wrong = split({}, {}); // a file whose channels are not known, or not rightly: what lies there stays
  wrong.clips.push({ ...part("c", "A3", 2), start: 1 });
  for (const known of [1, 2, undefined]) {
    wrong.media[0].audioChannels = known;
    assert.deepStrictEqual(withoutTakes(show(again(wrong, other("two")), 0)), withoutTakes(saved(wrong)));
  }
  const six = hears(again(split({}, {}), other("six")));
  assert.deepStrictEqual([six.map(([, ch, pan]) => [ch, pan]), new Set(six.map(([track]) => track)).size], [[[0, -1], [1, 1], [2, 0], [3, 0], [4, 0], [5, 0]], 6]);
});

test("the only sound of a film with one channel plays all of a new version, where it lies and as loud as it was", () => {
  for (const [pan, more] of [[0, {}], [-1, {}], [0.3, { disabledTracks: ["A1"] }]]) {
    const doc = { ...make(lane("a", "video", "V1", { volume: 0 }), { ...part("l", "A1", 0), props: { audioChannel: 0, pan, gain: 3 } }), ...more };
    doc.media[0].audioChannels = 1;
    for (const name of Object.keys(FILES)) {
      const next = again(doc, other(name));
      assert.deepStrictEqual(only(next).map(({ track, props }) => [track, props.audioChannel, props.pan, props.gain]), [["A1", ["two", "six"].includes(name) ? undefined : 0, pan, 3]], name); // without a channel it is the whole file
      for (const later of Object.keys(FILES)) assert.deepStrictEqual(withoutTakes(show(again(next, other(later)), 0)), withoutTakes(saved(doc)), `${name}, ${later}`);
    }
  }
});

test("what the user does while a version without sound is shown goes for the earlier one, too", () => {
  const fades = { transitionIn: { type: "fade", duration: 1 }, transitionOut: { type: "fade", duration: 1 } }, same = (doc) => doc.clips.map(({ id, linkGroup, mediaId, props: { takes, ...props }, ...rest }) => ({ ...rest, props })).sort((a, b) => a.track.localeCompare(b.track) || a.start - b.start);
  const steps = [(doc) => ops.apply(doc, [{ op: "split", ids: ["a"], at: 3 }]).doc, (doc) => ops.apply(doc, [{ op: "trim", ids: ["a"], start: 1, end: 4 }]).doc, (doc) => ops.apply(doc, [{ op: "speed", ids: ["a"], value: 2 }]).doc,
    (doc) => { const next = saved(doc); for (const one of next.clips) one.disabled = true; return next; }]; // Shift+E
  for (const name of ["silent", "mono"]) for (const step of steps) {
    const doc = split(fades, fades);
    let now = step(again(doc, other(name)));
    for (const { id, kind } of now.clips) if (kind !== "audio") now = saved(ops.attempt(now, (draft) => { ops.showTake(draft, id, 0); }));
    assert.deepStrictEqual(same(now), same(saved(step(doc))));
  }
  const without = split({}, {});
  without.clips = without.clips.filter(({ id }) => id !== "r"); // the user has deleted the right one
  for (const name of Object.keys(FILES)) assert.deepStrictEqual(hears(show(again(without, other(name)), 0)), [["A1", 0, -1]]);
});

test("the sounds of two shots that blend stay on their lanes", () => {
  const doc = split({}, {});
  doc.clips.push(...[["b", "video", "V1"], ["bl", "audio", "A1"], ["br", "audio", "A2"]].map(([id, kind, track], i) => clip(id, 6, 4, { kind, track, linkGroup: "other", props: kind === "audio" ? { audioChannel: i - 1, pan: 2 * i - 3 } : { volume: 0 } })));
  const { doc: joined } = ops.apply(doc, [{ op: "transition", ids: ["b"], name: "dissolve", seconds: 1 }]), next = again(joined, other("two"));
  assert.ok(end(get(next, "l")) > get(next, "bl").start + 0.9);
  for (const now of [joined, next, show(next, 0)]) assert.deepStrictEqual(["l", "r", "bl", "br"].map((id) => get(now, id).track), ["A1", "A2", "A1", "A2"]);
});

test("a sound that gets longer again does not lie on that of a clip on another lane", () => {
  const doc = split({}, {}), short = saved(ops.attempt(doc, (draft) => { get(draft, "a").track = "V2"; ops.replaceShot(draft, "a", file("short", 2), { prompt: "s" }); }));
  short.clips.push(...[["b", "video", "V1"], ["bl", "audio", "A1"], ["br", "audio", "A2"]].map(([id, kind, track], i) => clip(id, 4, 5, { kind, track, linkGroup: "other", props: kind === "audio" ? { audioChannel: i - 1, pan: 2 * i - 3 } : { volume: 0 } })));
  const back = show(short, 0), on = (track) => back.clips.filter((one) => one.track === track).sort((x, y) => x.start - y.start);
  assert.strictEqual(get(back, "a").duration, 5);
  for (const track of new Set(back.clips.map((one) => one.track))) on(track).reduce((before, one) => { assert.ok(end(before) <= one.start + 1e-3, track); return one; });
  assert.deepStrictEqual(["bl", "br"].map((id) => get(back, id).track), ["A1", "A2"]); // the other one stays where it was
});

test("the separated sound keeps step with its picture: speed curve, and a blend that gets shorter", () => {
  const together = (doc) => doc.clips.filter(({ linkGroup }) => linkGroup === "g").map(({ start, in: from, duration, props: { speed, curve }, keyframes }) => ({ start, from, duration, speed, curve, keys: keyframes?.speed }));
  const curved = ops.apply(split({}, {}), [{ op: "curve", ids: ["a"], name: "speed up" }]).doc;
  const joined = split({}, {});
  joined.clips.push(clip("before", 0, 1.5)); // 0.5 s of blend, then a new version of 0.6 s
  get(joined, "a").transitionIn = { type: "dissolve", duration: 0.5 };
  for (const [doc, seconds] of [[curved, 5], [joined, 0.6]]) {
    const next = again(doc, file("two", seconds)), back = show(next, 0);
    assert.notDeepStrictEqual(together(next)[0], together(saved(doc))[0]);
    for (const now of [next, back]) for (const sound of together(now)) assert.deepStrictEqual(sound, together(now)[0]);
    assert.deepStrictEqual(together(back), together(saved(doc)));
  }
});

test("the only channel of a film is in the middle, also after the editor's own Replace", () => {
  const put = (channels, left, right, more = {}) => { // as the editor leaves it: the sound of the left channel, and that of the right one if the file has it
    const doc = split({ props: { pan: left } }, { props: { pan: right } });
    Object.assign(doc.media.find(({ id }) => id === get(doc, "a").mediaId), { audioChannels: channels, channels });
    if (right == null) doc.clips = doc.clips.filter(({ id }) => id !== "r");
    Object.assign(get(doc, "a").props, more);
    return [ops.sides(doc, get(doc, "a")), ...hears(doc).map(([, , pan]) => pan)];
  };
  assert.deepStrictEqual([put(1, -1), put(1, -0.5), put(2, -1, 1), put(2, 0, 1), put(2, 0, 0), put(2, -1)], [[true, 0], [false, -0.5], [false, -1, 1], [true, -1, 1], [false, 0, 0], [false, -1]]);
  const mono = again(split({}, {}), other("mono")), media = other("two");
  mono.media.push({ ...media, id: "x", src: "/x" }); // Replace: another file in the picture and in all that is linked to it
  for (const one of mono.clips) one.mediaId = "x";
  assert.strictEqual(ops.sides(mono, get(mono, "a")), false);
  assert.deepStrictEqual(hears(show(mono, 0)), [["A1", 0, -1], ["A2", 1, 1]]);
});

test("a sound with less noise has it again in the earlier version", () => {
  const doc = split({}, {});
  doc.media.push({ id: "m2", src: "/clean", name: "clean", kind: "audio", duration: 10, derivedFrom: "m1", denoise: "strong" });
  for (const id of ["l", "r"]) get(doc, id).mediaId = "m2";
  const next = again(doc, file("two", 5));
  assert.deepStrictEqual([src(next, "l"), src(next, "r")], ["/two", "/two"]);
  assert.deepStrictEqual(withoutTakes(show(next, 0)), withoutTakes(saved(doc)));
});

test("a shot that is made again twice at the same time shows the newest version", () => {
  for (const doc of [make(clip("a", 0, 5)), again(make(clip("a", 0, 5)), file("early", 5))]) {
    const was = saved(ops.shownNow(doc, get(doc, "a"))), has = get(doc, "a").props.takes?.list.length || 1;
    const first = again(doc, file("two", 5), { prompt: "2" }, was), second = again(first, file("three", 5), { prompt: "3" }, was);
    assert.deepStrictEqual([src(first), src(second), get(second, "a").props.takes.list.length], ["/two", "/three", has + 2]);
    for (const change of [(a) => { a.duration = 3; }, ...(has > 1 ? [(a, d) => { ops.showTake(d, "a", 0); }] : [])]) { // but not if the user has changed it, or chosen another one
      const other = saved(first);
      change(get(other, "a"), other);
      const shows = src(other);
      assert.strictEqual(src(again(other, file("three", 5), { prompt: "3" }, was)), shows);
    }
    const own = saved(ops.shownNow(first, get(first, "a"))); // two orders of two versions each: 1, 1, 2, 2 and 1, 2, 1, 2
    for (const order of [[own, was], [was, own]]) assert.strictEqual(src(order.reduce((now, then, i) => again(now, file(`late${i}`, 5), { prompt: "l" }, then), first)), "/late1");
    const cut = saved(first); // changed, made again, and only then comes the second version of the first order
    Object.assign(get(cut, "a"), { in: 2, duration: 3 });
    const then = saved(ops.shownNow(cut, get(cut, "a"))), late = again(again(cut, file("newer", 5), { prompt: "n" }, then), file("three", 5), { prompt: "3" }, was);
    assert.strictEqual(src(late), "/newer", "the clip was changed since the first order");
  }
});

test("music stays as it is when a new version is as long as the shot was", () => {
  for (const seconds of [10.45, 9.55]) {
    const doc = make(clip("a", 0, 5), clip("b", 5, 5), clip("music", 0, seconds, { kind: "audio", track: "A1", in: 0, mediaId: "m2", props: {} }));
    doc.media.push({ id: "m2", ...file("song", 60, { kind: "audio" }) });
    assert.strictEqual(get(again(doc, file("two", 5)), "music").duration, seconds);
    assert.strictEqual(get(again(doc, file("two", 3)), "music").duration, 8, "but it still ends with the video when that gets shorter");
  }
});
