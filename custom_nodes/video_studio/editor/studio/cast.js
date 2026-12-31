// The cast on a page: the buttons that write the name of a member, and how the others see a change.
// A module of its own, because the editor's AI page and the agent in ComfyUI both use it.
let members = [], longest = [], channel = null, load = null, asked = 0;
export let ready = false; // until the server has answered, nobody knows who is in the cast
const watchers = new Set(), acts = new WeakMap(); // they do not keep a list alive that is gone from the page

// `act` runs now and after each change of the cast, as long as there is this `node`
export function watch(node, act) {
  for (const old of watchers) if (!old.deref()) watchers.delete(old);
  watchers.add(new WeakRef(node));
  acts.set(node, act);
  act(members);
}
function show(found) {
  if (ready && JSON.stringify(found) === JSON.stringify(members)) return;
  [members, ready] = [found, true];
  longest = members.map((member) => ({ member, name: fold(member.name) })).sort((one, other) => other.name.length - one.name.length); // "@Mia Wong" is not Mia
  for (const node of watchers) acts.get(node.deref())?.(members);
}
// What the server has now. An answer that comes late never replaces a newer one
export async function refresh() {
  const mine = ++asked, { cast } = await load();
  if (mine === asked) show(cast);
}
// `how` asks the server. A change on another page, or in another browser tab, comes by itself
export function open(how) {
  load = how;
  channel = new BroadcastChannel("video_studio.cast");
  channel.onmessage = ({ data }) => { show(data); refresh().catch(() => {}); };
  const again = (wait) => setTimeout(() => ready || refresh().catch(() => again(wait * 2)), wait);
  return refresh().catch((error) => { again(3000); throw error; }); // one lost answer must not hide the cast
}
export function change({ cast }) {
  show(cast);
  channel?.postMessage(cast);
  if (load) refresh().catch(() => {}); // another page can have saved meanwhile
}

// As in cast.py: a text without upper and lower case, sign by sign. Straße is STRASSE, and İpek is ipek
const fold = (text) => [...text].map((sign) => sign.toLowerCase().toUpperCase().toLowerCase()).join("").replaceAll("\u0307", "");
const inWord = (sign) => /^[\p{L}\p{M}\p{N}_\u200c\u200d]$/u.test(sign || "");

// The member with this name, however it is typed
export const find = (name) => members.find((member) => fold(member.name) === fold(name.normalize().replace(/\s+/g, " ").trim()));

// How the members in a text look now: a drawing made with other looks is out of date. Nothing for a text without a member
export function looks(text) {
  if (!members.length || !text.includes("@")) return "";
  const signs = [...text.normalize().replace(/\s+/g, " ")], places = [], ends = new Map(), found = new Set();
  let whole = "";
  for (const sign of [...signs, ""]) {
    ends.set(whole.length, places.length);
    places.push(whole.length);
    whole += fold(sign);
  }
  signs.forEach((sign, at) => {
    if (sign !== "@" || inWord(signs[at - 1])) return;
    const start = places[at + 1];
    found.add(longest.find(({ name }) => whole.startsWith(name, start) && ends.has(start + name.length) && !inWord(signs[ends.get(start + name.length)]))?.member);
  });
  const named = members.filter((member) => found.has(member));
  return named.length ? JSON.stringify(named) : "";
}

// "@Mia" where the cursor is, with the spaces around it
export function write(input, name) {
  const { value, selectionStart, selectionEnd: to, maxLength } = input, at = value.slice(0, selectionStart).lastIndexOf("@"), typed = at < 0 ? "" : value.slice(at, selectionStart);
  const begun = typed && (typed === "@" || !inWord([...value.slice(0, at)].at(-1))) && fold(`@${name}`).startsWith(fold(typed)) && !(typed.endsWith(" ") && members.some((member) => fold(`@${member.name} `) === fold(typed))); // "@Mia " is Mia, not the beginning of Mia Wong, and me@mia is an address
  const from = begun ? at : selectionStart, before = value.slice(0, from), after = value.slice(to);
  const text = `${/[^\s"¿¡\p{Ps}\p{Pi}]$/u.test(before) ? " " : ""}@${name}${/^[\s.,;:!?…'"\p{Pe}\p{Pf}]/u.test(after) ? "" : " "}`;
  input.focus();
  if (maxLength < 0 || before.length + text.length + after.length <= maxLength) {
    input.setSelectionRange(from, to);
    document.execCommand("insertText", false, text); // unlike a new value, Ctrl+Z takes it back
  }
  input.scrollIntoView({ block: "nearest" }); // it can be a shot further down
}

// A button for each member. `field()` is the text field that gets the name
export function names(field) {
  const node = document.createElement("div");
  node.className = "cast-names";
  node.role = "group";
  node.ariaLabel = "Write a name from the cast";
  node.addEventListener("mousedown", (event) => event.preventDefault()); // the text field keeps the cursor
  watch(node, () => {
    const had = node.contains(document.activeElement) && document.activeElement.textContent;
    node.replaceChildren(...members.map(({ name, words }) => Object.assign(document.createElement("button"), { type: "button", className: "btn tiny", title: words, textContent: `@${name}`, onclick: () => write(field(), name) })));
    node.hidden = !members.length;
    if (had) ([...node.children].find(({ textContent }) => textContent === had) || field()).focus();
  });
  return node;
}
