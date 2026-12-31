// The planned shots of a video: read and change them, draw them, and only then make the video.
// A module of its own, because the editor's AI page and the agent in ComfyUI both show it.
import { looks, names, ready, watch } from "./cast.js";

const CUT = 0.5, MOST_SHOTS = 40; // seconds two shots share in a transition, and how many there can be: as in plan.py

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key in node) node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter(Boolean));
  return node;
}

// A switched-off button keeps the keyboard, or the next key would be a shortcut of the page around the list
const isOff = (item) => item.getAttribute("aria-disabled") === "true";
const button = (label, act, props = {}) => el("button", { type: "button", className: "btn tiny", onclick(event) { if (!isOff(this)) act.call(this, event); }, ...props }, label);
const off = (item, yes) => item.setAttribute("aria-disabled", String(yes));

// `shots` were changed in another browser tab to `theirs`. Every shot stays the object it is here, with its row, its cursor and its drawing.
// `fresh`, { key: when } of a shot: what was changed here in the last second stays, because the other tab could not know that yet
export function merge(shots, theirs, fresh = new Map()) {
  const left = new Set(shots), next = theirs.map((shot) => {
    const same = [...left].find((one) => JSON.stringify(one) === JSON.stringify(shot));
    left.delete(same);
    return same;
  });
  theirs.forEach((shot, i) => {
    if (next[i]) return;
    const mine = next[i] = left.delete(shots[i]) ? shots[i] : {}, own = Object.entries(fresh.get(mine) || {}).filter(([, when]) => Date.now() - when < 1000).map(([key]) => [key, mine[key]]);
    for (const key of Object.keys(mine)) delete mine[key];
    Object.assign(mine, shot, Object.fromEntries(own)); // in the order of the other tab: the texts of both are compared
  });
  shots.splice(0, shots.length, ...next);
}

// `plan` is changed in place, and `changed` is called then. `starts()`: the video model can start from a picture. `spoken()`: a voice reads the lines.
// `most`: the longest video in seconds. `by()`: what else a picture is drawn with, such as the model. `draw(words, signal)` returns the address of a picture. `go(plan)` makes the video, or returns false if that cannot be now.
// The list has three functions for the page around it: `refresh`, `take` for shots that were changed elsewhere, and `stop` for the drawing (it has the class `busy` as long as that runs)
export function shotList({ plan, size, starts, spoken, most, by = () => "", draw, go, changed, failed }) {
  const { shots } = plan, [{ seconds }] = shots, rows = new Map();
  let work = null, busy = null, skip = null, making = ""; // stops the drawing; the shot that is being drawn, and what stops only that; the plan that a video is made of
  const length = (count) => seconds * count - CUT * (count - 1);
  const written = (shot) => !!shot.prompt.trim();
  const plain = (shot) => shot.prompt + by(), asked = (shot) => plain(shot) + looks(shot.prompt);
  const old = (shot) => (ready || !shot.prompt.includes("@") ? shot.drawn !== asked(shot) : !shot.drawn.startsWith(plain(shot))); // the cast can come later than the shots
  const wanting = (shot) => written(shot) && (!shot.picture || (shot.drawn !== undefined && old(shot))); // a picture the user has chosen stays
  const now = () => JSON.stringify(plan);
  const fresh = new Map(); // shot: { key: when it was changed here }
  const put = (shot, values) => { // these came into being here
    Object.assign(shot, values);
    fresh.set(shot, { ...fresh.get(shot), ...Object.fromEntries(Object.keys(values).map((key) => [key, Date.now()])) });
  };

  const sum = el("p", { role: "status" }), list = el("ol"), note = el("p", { className: "shots-note" });
  const add = button("Add a shot", () => {
    const shot = { prompt: "", transition: "dissolve", animation: "none", caption: "", voice: "", seconds };
    shots.push(shot);
    update();
    rows.get(shot).words.focus();
  });
  const all = button("", ({ detail }) => { // the second click of a double click does not stop it again
    if (!work) drawShots(shots.filter(wanting));
    else if (detail < 2) work.abort();
  });
  const make = button("", async () => {
    const result = go({ ...plan, shots: shots.filter(written).map(({ drawn, picture, ...shot }) => ({ ...shot, ...(starts() && picture && { picture }) })) }), mine = now();
    if (result === false) return;
    work?.abort();
    making = mine;
    refresh();
    await result;
    if (making === mine) making = "";
    refresh();
  }, { className: "btn primary vs-main" });

  function rowOf(shot) {
    const text = (key, lines, maxLength) => el("textarea", { value: shot[key] || "", rows: lines, maxLength, oninput() { put(shot, { [key]: this.value }); refresh(); changed(); } });
    const labelled = (label, input) => el("label", {}, el("span", { className: "shots-note" }, label), input);
    const words = text("prompt", 3, 1500), caption = text("caption", 1, 200), voice = text("voice", 2, 400), onScreen = labelled("Text on screen", caption), says = labelled("The voice says", voice);
    onScreen.hidden = !shot.caption;
    const title = button("Text", () => { onScreen.hidden = false; refresh(); caption.focus(); });
    const number = el("b"), one = button("Draw", () => drawShots([shot]));
    const move = (by) => function () {
      const at = shots.indexOf(shot);
      shots.splice(at + by, 0, ...shots.splice(at, 1));
      update();
      this.focus(); // a moved button loses the keyboard
    };
    const up = button("↑", move(-1)), down = button("↓", move(1));
    const out = button("✕", () => {
      const at = shots.indexOf(shot);
      shots.splice(at, 1);
      if (busy === shot) skip.abort();
      update();
      rows.get(shots[Math.min(at, shots.length - 1)]).words.focus();
    });
    const image = el("img", { alt: "" }), picture = el("button", { type: "button", className: "shots-picture", onclick: () => { node.classList.toggle("large"); refresh(); } }, image);
    const away = button("Remove the picture", () => {
      delete shot.picture;
      delete shot.drawn;
      node.classList.remove("large");
      update();
      words.focus();
    });
    const node = el("li", {}, el("div", { className: "shots-head" }, number, title, one, up, down, out), picture, words, says, onScreen, away);
    return { node, words, refresh(at) {
      const name = `shot ${at + 1}`;
      number.textContent = `Shot ${at + 1}`;
      for (const [field, value] of [[words, shot.prompt], [caption, shot.caption], [voice, shot.voice]]) if (field.value !== (value || "")) field.value = value || "";
      says.hidden = !spoken();
      onScreen.hidden &&= !shot.caption;
      words.ariaLabel = `What happens in ${name}`;
      for (const [item, label, no] of [[up, `Move ${name} up`, !at], [down, `Move ${name} down`, at === shots.length - 1], [out, `Remove ${name}`, shots.length === 1], [title, `Text on screen: ${name}`, false]]) {
        Object.assign(item, { title: label, ariaLabel: label });
        off(item, no);
      }
      title.hidden = !onScreen.hidden;
      one.textContent = busy === shot ? "Drawing…" : shot.picture ? "Draw again" : "Draw";
      one.ariaLabel = `${one.textContent.replace("…", "")}: ${name}`;
      off(one, !!work || !written(shot));
      node.classList.toggle("drawn", !!shot.picture);
      picture.hidden = !shot.picture;
      away.hidden = !shot.picture || !node.classList.contains("large");
      picture.title = picture.ariaLabel = `${node.classList.contains("large") ? "Show the picture small" : "Show the picture large"}: ${name}`;
      if (shot.picture && image.getAttribute("src") !== shot.picture) image.src = shot.picture;
    } };
  }

  function refresh() {
    const count = shots.filter(written).length, made = !!making && making === now();
    const text = `${count} shot${count === 1 ? "" : "s"}, about ${Math.round(count && length(count))} seconds${shots.includes(busy) ? `. Drawing shot ${shots.indexOf(busy) + 1}` : ""}`;
    if (sum.textContent !== text) sum.textContent = text; // it is read aloud each time it is written
    shots.forEach((shot, i) => rows.get(shot).refresh(i));
    off(add, shots.length >= MOST_SHOTS || length(shots.length + 1) > most);
    all.textContent = work ? "Stop drawing" : "Draw the shots";
    off(all, !work && !shots.some(wanting));
    make.textContent = made ? "Making the video…" : "Make the video";
    off(make, !count || made);
    node.classList.toggle("busy", !!work);
    const left = shots.some((shot) => !written(shot) && (shot.caption?.trim() || (spoken() && shot.voice?.trim()))) ? "A shot without a description is not made. " : "";
    note.textContent = left + (!shots.some(({ picture }) => picture) ? "" : starts() ? "A shot with a picture starts from it." : "The pictures show how your words look. This video model cannot start from a picture, so the shots will look different.");
  }
  function arrange() {
    for (const shot of shots) if (!rows.has(shot)) rows.set(shot, rowOf(shot));
    const nodes = shots.map((shot) => rows.get(shot).node), had = list.contains(document.activeElement) && document.activeElement;
    if (nodes.length !== list.children.length || nodes.some((row, i) => list.children[i] !== row)) list.replaceChildren(...nodes);
    if (had && document.activeElement !== had) (had.isConnected ? had : add).focus({ preventScroll: true }); // a row that is moved or gone loses the keyboard
    refresh();
  }
  // After another order or number of shots. Only showing the list is no change: another browser tab with the same list would show it again for that, and this one then, without end
  function update() {
    arrange();
    changed();
  }

  function take(theirs) {
    merge(shots, theirs, fresh);
    if (busy && !shots.includes(busy)) skip.abort();
    arrange();
  }

  async function drawShots(wanted) {
    work = new AbortController();
    const { signal } = work;
    for (const shot of wanted) {
      if (signal.aborted || !shots.includes(shot) || !written(shot)) continue; // changed meanwhile
      busy = shot;
      skip = new AbortController();
      refresh();
      const words = shot.prompt, text = plain(shot), known = ready ? looks(words) : null, stop = AbortSignal.any([signal, skip.signal]);
      try { // a drawing that is stopped is over at once, also when ComfyUI does not answer
        const picture = await Promise.race([draw(words, stop), new Promise((_, over) => stop.addEventListener("abort", over))]);
        put(shot, { picture, drawn: text + (known ?? looks(words)) }); // the cast can come while it is drawn
        changed();
      } catch (error) {
        if (stop.aborted) continue;
        failed(error);
        break;
      }
    }
    work = busy = null;
    refresh();
  }

  let last = null; // the description of the shot that had the cursor
  list.addEventListener("focusin", ({ target }) => { last = shots.map((shot) => rows.get(shot)).find((row) => row.node.contains(target))?.words || last; });
  const node = el("section", { className: "shots", "aria-label": `The shots of ${plan.title}` }, sum, names(() => (last?.isConnected ? last : rows.get(shots[0]).words)), list, el("div", { className: "shots-row" }, add, all), note, make);
  node.style.setProperty("--shape", size.join(" / "));
  node.addEventListener("keyup", ({ key, target }) => { if (key === "Tab") target.scrollIntoView({ block: "nearest" }); }); // the browser does not see that the names lie over it
  node.addEventListener("keydown", (event) => { // what is typed here is not a shortcut of the page around it
    const typing = event.target.matches("textarea");
    if (typing ? !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "s" : event.key === "Enter" || event.key === " ") event.stopPropagation();
  });
  arrange();
  watch(node, refresh); // a drawing can be out of date now
  return Object.assign(node, { refresh, take, stop: () => work?.abort() });
}
