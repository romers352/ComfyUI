// The planned shots that several browser tabs share. Run: node --test tests/
const { test } = require("node:test"), assert = require("node:assert");
const { merge } = require("../editor/studio/shots.js");

const saved = (value) => JSON.parse(JSON.stringify(value));
const plan = (...words) => words.map((prompt) => ({ prompt, transition: "dissolve", caption: "", voice: "", seconds: 3 }));

test("a change of another tab leaves every other shot the same object, and changes the one in place", () => {
  const mine = plan("a", "b", "c"), [a, b, c] = mine, theirs = saved(mine);
  Object.assign(theirs[1], { picture: "/p", drawn: "b" });
  merge(mine, theirs);
  assert.ok(mine[0] === a && mine[1] === b && mine[2] === c);
  assert.deepStrictEqual(mine, theirs);
  delete theirs[1].picture; // removed there
  merge(mine, theirs);
  assert.ok(mine[1] === b && !("picture" in b));
});

test("a shot that is moved, added or removed in another tab", () => {
  const mine = plan("a", "b", "c"), [a, b, c] = mine, [ta, tb, tc] = saved(mine);
  merge(mine, [tb, ta, tc]);
  assert.ok(mine[0] === b && mine[1] === a && mine[2] === c);
  merge(mine, [tb, ta, tc, ...plan("d")]);
  assert.deepStrictEqual([mine.length, mine[3].prompt, mine[0] === b, mine[2] === c], [4, "d", true, true]);
  merge(mine, [tb, tc]);
  assert.ok(mine.length === 2 && mine[0] === b && mine[1] === c);
});

test("every shot has an object of its own, also when two are alike or one takes the place of another", () => {
  const alike = plan("", "", "a");
  merge(alike, saved(alike).reverse());
  assert.deepStrictEqual([alike.map(({ prompt }) => prompt), new Set(alike).size], [["a", "", ""], 3]);
  const mine = plan("a", "b"), [, b] = mine;
  merge(mine, saved([b, ...plan("new")]));
  assert.deepStrictEqual([mine.map(({ prompt }) => prompt), mine[0] === b, mine[1] === b], [["b", "new"], true, false]);
});

test("what was changed here in the last second stays, and only that", () => {
  const mine = plan("the sea at nigh", "b"), theirs = saved(mine), now = Date.now();
  Object.assign(theirs[0], { picture: "/p", drawn: "the sea", caption: "Sea" });
  mine[0].prompt = "the sea at night";
  merge(mine, theirs, new Map([[mine[0], { prompt: now, caption: now - 5000 }]]));
  assert.deepStrictEqual([mine[0].prompt, mine[0].caption, mine[0].picture], ["the sea at night", "Sea", "/p"]);
  merge(mine, theirs, new Map([[mine[0], { prompt: now - 5000 }]]));
  assert.strictEqual(mine[0].prompt, "the sea at nigh");
});

test("two tabs with any changes end with the same text and do not answer each other without end", () => {
  let seed = 7;
  const random = (n) => (seed = (seed * 48271) % 2147483647) % n;
  for (let round = 0; round < 3000; round++) {
    const tabs = [plan("a", "b", "c")]; tabs.push(saved(tabs[0]));
    let writes = 0;
    for (let step = 0; step < 6; step++) {
      const at = random(2), shots = tabs[at], i = random(shots.length), shot = shots[i];
      [() => { shot.prompt += "x"; }, () => { delete shot.picture; }, () => { shot.caption = `c${step}`; }, () => { Object.assign(shot, { picture: `/${step}`, drawn: shot.prompt }); },
        () => { shots.push(...plan(`n${step}`)); }, () => { if (shots.length > 1) shots.splice(i, 1); }, () => { shots.unshift(...shots.splice(i, 1)); }, () => { delete shot.voice; shot.voice = "later"; }][random(8)]();
      for (let from = at, sent = null; sent !== JSON.stringify(tabs[from]); from = 1 - from) { // each tab stores again when it has something else than what came
        sent = JSON.stringify(tabs[from]);
        assert.ok(++writes < 20, "without end");
        merge(tabs[1 - from], JSON.parse(sent));
      }
      assert.strictEqual(JSON.stringify(tabs[0]), JSON.stringify(tabs[1]));
    }
  }
});
