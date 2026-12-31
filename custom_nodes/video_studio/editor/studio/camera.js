// Loaded after pool.js. The Camera part of the Inspector: moves and speed curves for clips. They are keyframes made by ops.js, so they can be changed by hand.
"use strict";

(() => {
  const make = (tag, props, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children); return node; };
  const title = (name) => name[0].toUpperCase() + name.slice(1);
  const STRENGTHS = { 0.5: "Subtle", 1: "Normal", 1.8: "Strong" }, CURVES = { none: "Steady", "speed up": "Slow, then fast", "slow down": "Fast, then slow", "slow middle": "Slow in the middle", "fast middle": "Fast in the middle" };
  const films = () => withLinked(selectedClips()).filter(({ kind }) => kind === "video" || kind === "image");
  const moveOf = (clip) => (Object.keys(StudioOps.MOVES).includes(clip.props.move?.name) && Object.keys(clip.keyframes || {}).some((channel) => ["scale", "x", "y", "rotation", "shake", "blur"].includes(channel)) ? clip.props.move : null);

  function set(op, edit, field, keyboard = document.activeElement?.id === field) {
    const ids = films().map(({ id }) => id);
    if (!ids.length) return toast("Select a video or a picture on the timeline first");
    Studio.change((doc) => StudioOps.EDITS[op](doc, { ids, ...edit }));
    if (keyboard) document.getElementById(field)?.focus({ preventScroll: true }); // the Inspector is written anew. After a click the next keys are for the editor
  }
  const { scheduleSave } = window;
  window.scheduleSave = () => { // the video can have another size now, or a clip another fit or crop
    for (const clip of project.clips) if (clip.props?.move) StudioOps.refitCamera(project, clip);
    scheduleSave();
  };

  // A picture that does the move, as the editor will draw it
  function play(picture, name, strength) {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return null;
    const { width, height } = project, SECONDS = 2.5, STEPS = 60;
    const clip = { id: "x", kind: "image", track: "V1", start: 0, in: 0, duration: SECONDS, props: {}, keyframes: {} };
    StudioOps.EDITS.camera({ width, height, media: [], clips: [clip] }, { ids: ["x"], name, strength });
    return picture.animate(Array.from({ length: STEPS + 1 }, (_, i) => {
      const t = i / STEPS * SECONDS, at = (channel, rest) => kfChannel(clip, channel, t, rest), shake = at("shake", 0), turn = t * (clip.props.shakeSpeed || 8) * Math.PI * 2;
      const x = at("x", 0) + shake * (0.6 * Math.sin(turn * 1.3) + 0.4 * Math.sin(turn * 2.71)), y = at("y", 0) + shake * (0.5 * Math.cos(turn * 1.7) + 0.35 * Math.sin(turn * 3.13));
      return { transform: `translate(${x / width * 100}%, ${y / height * 100}%) rotate(${at("rotation", 0)}deg) scale(${at("scale", 1)})`, filter: `blur(${at("blur", 0) / height * picture.offsetHeight}px)` };
    }), { duration: SECONDS * 1000, iterations: Infinity });
  }

  function choose(button, clip) {
    const move = moveOf(clip), still = !StudioOps.motionOf(clip).length, strength = move?.strength || 1, media = getMedia(clip.mediaId), thumb = clip.kind === "image" ? media?.src : runtime.mediaAux.get(clip.mediaId)?.thumb;
    const list = make("div", { className: "ctx-menu studio-moves", ariaLabel: "Camera moves" }, ...["none", ...Object.keys(StudioOps.MOVES)].map((name) => {
      const picture = make("i", {}), tile = make("button", { type: "button", ariaPressed: String(name === (move?.name || (still && "none"))), onclick({ detail }) { hideTrackCtxMenu(); set("camera", { name, strength }, "studioMove", !detail); } }, make("span", {}, picture), title(name));
      if (thumb) picture.style.backgroundImage = `url("${CSS.escape(thumb)}")`;
      if (name === "none") return tile;
      let running = null;
      const start = () => { running ||= play(picture, name, strength); }, stop = () => { running?.cancel(); running = null; };
      if (matchMedia("(hover: none)").matches) setTimeout(start); // nothing can be pointed at there, so all of them move
      else for (const [event, act] of [["pointerenter", start], ["focus", start], ["pointerleave", stop], ["blur", stop]]) tile.addEventListener(event, act);
      return tile;
    }));
    const box = button.getBoundingClientRect();
    showPopover(list, box.right - 340, box.bottom + 4);
    (list.querySelector("[aria-pressed=true]") || list.firstChild).focus();
  }

  function section(clip) {
    const move = moveOf(clip), locked = isGroupLocked(clip), row = (label, id, field) => make("div", { className: "insp-row" }, make("label", { textContent: label, htmlFor: id }), Object.assign(field, { id, disabled: locked }));
    const pick = (options, value, onchange) => make("select", { onchange }, ...Object.entries(options).map(([key, label]) => make("option", { value: key, textContent: label, selected: key === String(value) })));
    const part = make("div", { className: "insp-section studio-camera" }, make("h3", { textContent: "Camera" }),
      row("Move", "studioMove", make("button", { type: "button", className: "btn tiny", textContent: move ? title(move.name) : StudioOps.motionOf(clip).length ? "Its own movement" : "None", ariaHasPopup: "menu", title: "Shows every move on this clip", onclick: ({ currentTarget }) => choose(currentTarget, clip) })));
    if (move) part.append(row("Strength", "studioStrength", pick(STRENGTHS, move.strength, ({ target }) => set("camera", { name: move.name, strength: +target.value }, "studioStrength"))));
    if (clip.kind === "video") part.append(row("Speed curve", "studioCurve", pick(CURVES, clip.keyframes?.speed?.length && CURVES[clip.props.curve] ? clip.props.curve : "none", ({ target }) => set("curve", { name: target.value }, "studioCurve"))));
    return part;
  }
  const { renderInspector, cmdkCollect } = window;
  window.renderInspector = (...args) => {
    const result = renderInspector(...args), chosen = getClip(state.selId), clip = chosen && withLinked([chosen]).find(({ kind }) => kind === "video" || kind === "image");
    if (clip && !els.inspector.querySelector(".studio-camera")) els.inspector.querySelector('[data-k="scale"]')?.closest(".insp-section")?.before(section(clip));
    return result;
  };
  window.cmdkCollect = () => [...cmdkCollect(), ...["none", ...Object.keys(StudioOps.MOVES)].map((name) => ({
    label: name === "none" ? "No camera move" : `Camera: ${title(name)}`, group: "Clip", hint: "For the selected clips", keywords: ["camera", "move", "zoom", "ken burns", "cinematic"], run: () => set("camera", { name, strength: 1 }, "studioMove"),
  }))];
})();
