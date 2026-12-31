// The agent's words as page elements: node --test custom_nodes/video_studio/tests/format.test.js
const { test } = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");

const source = readFileSync(path.join(__dirname, "../web/format.js"), "utf8");
const { blocks } = new Function(`${source.replaceAll("export function", "function")}\nreturn { blocks };`)();
const flat = (text) => blocks(text).map(({ tag, items }) => [tag, ...items.map((item) => item.map((piece) => (piece.tag ? `${piece.tag}:${piece.text}` : piece.text)).join("|"))]);

test("paragraphs, lists, headings, bold and code", () => {
  assert.deepEqual(flat("# Title\nI set **steps** to `30`.\n\n- one\n- **two** more\n1. first\n2) second"), [
    ["p", "strong:Title"], ["p", "I set |strong:steps| to |code:30|."], ["ul", "one", "strong:two| more"], ["ol", "first", "second"]]);
});

test("an empty line ends a list, and half of a mark stays as it is", () => {
  assert.deepEqual(flat("- a\n\n- b\n**open\n* c"), [["ul", "a"], ["ul", "b"], ["p", "**open"], ["ul", "c"]]);
  assert.deepEqual(flat(""), []);
  assert.deepEqual(flat("3.5 GB and -5"), [["p", "3.5 GB and -5"]]);
});

test("HTML, links and pictures stay plain words", () => {
  const text = "<img src=x onerror=alert(1)> [a](http://x) ![b](http://y)";
  assert.deepEqual(flat(text), [["p", text]]);
});

test("no words are lost and no other tag comes out, whatever the text", () => {
  const bits = ["**", "`", "- ", "1. ", "# ", "\n", "\n\n", " ", "word", "<b>", "*", "é日"];
  let seed = 7;
  const next = (n) => (seed = (seed * 48271) % 2147483647) % n;
  const letters = (text) => (text.match(/word|<b>|é日/g) || []).join();
  for (let i = 0; i < 3000; i++) {
    const text = Array.from({ length: 1 + next(14) }, () => bits[next(bits.length)]).join("");
    const found = blocks(text);
    assert.ok(found.every(({ tag, items }) => ["p", "ul", "ol"].includes(tag) && items.every((item) => item.every((piece) => [undefined, "strong", "code"].includes(piece.tag)))), text);
    assert.equal(letters(found.flatMap(({ items }) => items.flat().map((piece) => piece.text)).join("")), letters(text), JSON.stringify(text));
  }
});
