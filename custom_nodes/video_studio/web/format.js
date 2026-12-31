// The agent's words as plain data. It knows bold, code and lists, and nothing that could load or run something: no HTML, links or pictures.

function pieces(line) {
  const found = [];
  let at = 0;
  for (const match of line.matchAll(/\*\*(.+?)\*\*|`([^`]+)`/g)) {
    if (match.index > at) found.push({ text: line.slice(at, match.index) });
    found.push(match[1] ? { tag: "strong", text: match[1] } : { tag: "code", text: match[2] });
    at = match.index + match[0].length;
  }
  if (at < line.length) found.push({ text: line.slice(at) });
  return found;
}

// [{ tag: "p" | "ul" | "ol", items: [pieces, ...] }]
export function blocks(text) {
  const found = [];
  let open = false; // a list goes on until an empty line or another kind of line
  for (const line of text.split("\n").map((line) => line.trim())) {
    const [, bullet, number, heading] = line.match(/^(?:([-*•])\s+|(\d+[.)])\s+|(#+)\s+)/) || [];
    const words = line.replace(/^(?:[-*•]|\d+[.)]|#+)\s+/, "");
    const tag = bullet ? "ul" : number ? "ol" : "p";
    if (!words) open = false;
    else if (open && tag !== "p" && found.at(-1).tag === tag) found.at(-1).items.push(pieces(words));
    else {
      found.push({ tag, items: [heading ? [{ tag: "strong", text: words }] : pieces(words)] });
      open = true;
    }
  }
  return found;
}
