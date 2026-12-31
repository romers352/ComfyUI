// Loaded after timeline.js. Puts right the editor's own tools where they do not work, or cannot work inside ComfyUI.
"use strict";

(() => {
  const make = (tag, props, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children); return node; };
  const chosen = () => getClip(state.selId);

  // ---------- titles ----------

  function editText(clip) {
    selectClip(clip.id);
    els.sideTabs.querySelector('[data-side="inspector"]').click();
    setTimeout(() => { // the Inspector gets its folding headings first
      const field = els.inspector.querySelector('textarea[data-k="text"]'), heading = field?.closest(".insp-section").querySelector("h3");
      if (heading?.ariaExpanded === "false") heading.click();
      field?.focus();
      field?.select();
    });
  }
  const addTitle = window.addTitle;
  window.addTitle = () => {
    const had = project.clips.length;
    Studio.adding(addTitle);
    const clip = chosen();
    if (project.clips.length === had || !clip) return;
    setTime(clip.start + clip.duration / 2); // at its start an animated title is not there yet
    if (FableCutLayout.mode === "desktop") editText(clip);
  };
  // Escape closes the list of styles or of files or a menu, and the selection stays, or leaves the text. Before anything was typed, Undo means the title itself.
  // It also means the project once a number was taken over: the editor may have corrected it, which ends the field's own Undo
  let settled = null;
  for (const panel of [els.inspector, els.colorPage]) {
    panel.addEventListener("change", ({ target }) => { if (target.type === "number") settled = target; });
    panel.addEventListener("input", ({ target }) => { if (target === settled) settled = null; });
  }
  // The editor keeps the value for Undo when a field gets the focus. Enter ends one change, the next number is another step
  els.inspector.addEventListener("keydown", ({ target, key }) => { if (key === "Enter" && target.type === "number") setTimeout(() => target.dispatchEvent(new FocusEvent("focus"))); });
  window.addEventListener("keydown", (event) => {
    const { target, key } = event, back = (event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey && key.toLowerCase() === "z";
    if (key === "Escape" && (runtime.styleMenu || runtime.mediaMenu)) (runtime.styleMenu || runtime.mediaMenu).close();
    else if (key === "Escape" && trackCtxMenu?.matches(".ctx-menu:not(.bin-pop)")) hideTrackCtxMenu();
    else if ((back && target === settled) || (target.matches?.("#inspector textarea") && (key === "Escape" || (back && target.value === target.defaultValue)))) {
      target.blur();
      if (back) undo();
    } else return;
    event.preventDefault();
    event.stopImmediatePropagation();
  }, true);
  const loadSourceFromClip = window.loadSourceFromClip;
  window.loadSourceFromClip = (clip, ...rest) => (clip?.kind === "text" ? editText(clip) : loadSourceFromClip(clip, ...rest)); // a double click on the timeline
  els.preview.addEventListener("dblclick", (event) => {
    const clip = !isSourceMode() && !event.defaultPrevented && pickClipAt(canvasPt(event), els.preview.width, els.preview.height);
    if (clip?.kind === "text") editText(clip);
  });

  // A style is made for 720 lines. Subtitles keep their size and go on following the voice
  const applyTitleStyle = window.applyTitleStyle;
  window.applyTitleStyle = (clip, name, options) => {
    const { caption, fontSize, textAnim, wordTimes } = clip.props, share = Math.min(project.width || 1280, project.height || 720) / 720;
    applyTitleStyle(clip, name, options);
    if (caption) Object.assign(clip.props, { fontSize }, wordTimes?.length ? { textAnim } : {});
    else for (const key of ["fontSize", "letterSpacing", "strokeWidth"]) clip.props[key] = Math.round(clip.props[key] * share * 2) / 2;
  };

  // Only fonts that are here: the page asks no other server for more
  for (const group of Object.keys(GOOGLE_FONT_GROUPS)) delete GOOGLE_FONT_GROUPS[group];
  GOOGLE_FONTS.length = 0;
  const STAND_INS = {
    "Alfa Slab One": "Abril Fatface", Allura: "Caveat", "Baloo 2": "Rubik", "Cabin Sketch": "Caveat", Cinzel: "Playfair Display", "Cormorant Garamond": "Playfair Display",
    "DM Serif Display": "Playfair Display", Fredoka: "Rubik", "Great Vibes": "Pacifico", Monoton: "Righteous", Nunito: "Poppins", Orbitron: "Barlow", "Permanent Marker": "Bangers",
    "Press Start 2P": "Bungee", Quicksand: "Poppins", "Roboto Condensed": "Oswald", "Russo One": "Teko", "Saira Stencil One": "Bungee", "Space Grotesk": "DM Sans", "Special Elite": "Courier New", VT323: "Courier New",
  };
  const refont = (value) => {
    for (const [key, inner] of Object.entries(value)) {
      if (Object.hasOwn(STAND_INS, inner)) value[key] = STAND_INS[inner];
      else if (inner && typeof inner === "object") refont(inner);
    }
  };
  [TITLE_STYLES, FableCutCaptions.STYLES, FableCutTemplates.TEMPLATES].forEach(refont);

  // ---------- the Inspector's fields ----------

  // The editor keeps the value for Undo when a field gets the focus, but a browser moves the slider before that
  els.inspector.addEventListener("pointerdown", ({ target }) => {
    if (!target.matches("input:is([type=range], [type=color])[data-k]")) return;
    if (document.activeElement === target) target.blur(); // every drag is a step of its own
    target.focus();
  }, true);

  // The arrow keys move a slider that was reached with Tab. After a click they go on moving the playhead
  let tabbed = false;
  window.addEventListener("keydown", ({ key }) => { if (key === "Tab") tabbed = true; }, true);
  window.addEventListener("pointerdown", () => { tabbed = false; }, true);
  document.addEventListener("keydown", (event) => {
    if (tabbed && event.target.matches("input[type=range]") && !event.ctrlKey && !event.metaKey && !event.altKey && /^(Arrow|Page|Home$|End$)/.test(event.key)) {
      event.stopPropagation();
      if (!event.repeat && event.target.closest("#colorPage")) pushUndo(); // its sliders only make a step for the mouse
    }
  });

  // A double click on the number next to a slider: type it
  els.inspector.addEventListener("dblclick", ({ target }) => {
    const slider = target.matches(".val") && target.closest(".insp-row")?.querySelector("input[type=range]");
    if (!slider || slider.disabled) return;
    const box = make("input", { type: "text", inputMode: "decimal", className: "val-typed", value: slider.value, ariaLabel: "Type the value" });
    const done = (keep) => {
      if (!box.isConnected) return;
      const typed = parseFloat(box.value.replace(",", "."));
      box.onblur = null;
      box.replaceWith(target);
      if (!keep || Number.isNaN(typed) || typed === +slider.value) return;
      slider.focus();
      slider.value = typed; // the slider keeps it inside its limits
      for (const type of ["input", "change"]) slider.dispatchEvent(new Event(type, { bubbles: true }));
    };
    box.onblur = () => done(true);
    box.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === "Escape") { event.preventDefault(); event.stopPropagation(); done(event.key === "Enter"); }
    });
    target.replaceWith(box); // not inside it: the editor writes there with every picture
    box.select();
  });

  // A color for an outline of no width, or for a background nobody can see, makes it visible
  els.inspector.addEventListener("input", ({ target }) => {
    const [key, value] = { strokeColor: ["strokeWidth", 4], bgColor: ["bgOpacity", 0.8] }[target.dataset.k] || [];
    const slider = key && els.inspector.querySelector(`input[type=range][data-k="${key}"]`);
    if (!slider || +slider.value) return;
    slider.value = value;
    slider.dispatchEvent(new Event("input", { bubbles: true }));
  });

  // The Look menu forgets the look of a clip when another one is selected. A grade that is exactly a look is that look
  const { renderColorPage } = window, looks = new Map();
  let graded = null; // the clip its sliders write into. Undo and the edits of ops.js put a new object in its place
  window.renderColorPage = (...args) => {
    const clip = chosen(), { layers, ...grade } = clip?.props.grade || {}, sig = `${clip?.id}|${JSON.stringify(clip?.props.grade)}`;
    if (Object.keys(grade).length && !(colorState.look && colorState.lookSig === sig)) {
      if (!looks.size) for (const look of Object.keys(Color.LOOKS)) for (let lookStrength = 1; lookStrength <= 100; lookStrength++) looks.set(JSON.stringify(Color.normalizeGrade(Color.lookGrade(look, lookStrength / 100))), { look, lookStrength });
      if (looks.has(JSON.stringify(grade))) Object.assign(colorState, looks.get(JSON.stringify(grade)), { lookSig: sig });
    }
    if (!colorState.drag && !colorState.cdrag && !colorState.mdrag) {
      if (clip !== graded) args[0] = true;
      graded = clip;
    }
    renderColorPage(...args);
  };
  document.getElementById("colorPage").addEventListener("change", ({ target }) => { // "No look" takes the look off again
    const clip = chosen();
    if (!target.matches("[data-look]") || target.value || !colorState.look || !clip || isGroupLocked(clip)) return;
    pushUndo();
    const layers = clip.props.grade?.layers;
    if (layers) clip.props.grade = Color.normalizeGrade({ layers }); else delete clip.props.grade;
    scheduleSave();
  }, true);

  // ---------- keyframes: drag them on the timeline, or set their time and movement in the Inspector ----------

  const EASINGS = { "ease-in-out": "Starts and ends slowly", linear: "Steady", "ease-in": "Starts slowly", "ease-out": "Ends slowly" };
  const keysAt = (clip, t) => Object.entries(clip.keyframes || {}).flatMap(([channel, keys]) => (channel === "duck" || !Array.isArray(keys) ? [] : keys.filter((key) => Math.abs(key.t - t) < kfTimeEps()).map((key) => ({ key, keys }))));

  // They stay between the keyframes before and after them
  function moveKeys(clip, found, t) {
    const frame = 1 / projectFps(), others = found.flatMap(({ key, keys }) => keys.filter((other) => other !== key).map((other) => [other.t, other.t < key.t]));
    const low = Math.max(0, ...others.filter(([, before]) => before).map(([at]) => at + frame)), high = Math.min(clip.duration, ...others.filter(([, before]) => !before).map(([at]) => at - frame));
    const to = +Math.max(low, Math.min(high, Math.round((clip.start + t) / frame) * frame - clip.start)).toFixed(3);
    for (const { key } of found) key.t = to;
    keysChanged(clip, found);
    setTime(clip.start + to);
  }
  function keysChanged(clip, found) {
    const { speed } = clip.keyframes || {};
    if (found.some(({ keys }) => keys === speed)) for (const part of withLinked([clip])) if (part !== clip) part.keyframes = { ...part.keyframes, speed: structuredClone(speed) }; // its sound follows
    inspPropGen++;
    state.dirtyTimeline = true;
    scheduleSave();
  }

  els.tracksContent.addEventListener("pointerdown", (event) => {
    const mark = event.button === 0 && event.target.closest(".clip-kf"), clip = mark && getClip(mark.closest(".clip").dataset.id);
    if (!clip || isGroupLocked(clip)) return;
    const from = +mark.dataset.t, found = keysAt(clip, from), before = undoSnapshot(), { clientX, pointerId } = event;
    let moved = false;
    const move = (now) => {
      if (now.pointerId !== pointerId || (!moved && Math.abs(now.clientX - clientX) < 4)) return;
      if (!moved) pushUndo(before);
      moved = true;
      moveKeys(clip, found, from + (now.clientX - clientX) / state.pps);
    };
    const stop = (now) => {
      if (now.pointerId !== pointerId) return;
      for (const [type, listener] of [["pointermove", move], ["pointerup", stop], ["pointercancel", stop]]) window.removeEventListener(type, listener, true);
      if (moved) renderInspector();
    };
    for (const [type, listener] of [["pointermove", move], ["pointerup", stop], ["pointercancel", stop]]) window.addEventListener(type, listener, true);
  }, true);

  const time = make("input", { type: "number", min: 0, step: "any", ariaLabel: "Time of the keyframe, in seconds from the start of the clip" });
  const easing = make("select", { ariaLabel: "How the movement gets to this keyframe" }, ...Object.entries(EASINGS).map(([value, textContent]) => make("option", { value, textContent })));
  const remove = make("button", { type: "button", className: "btn tiny", textContent: "Delete", title: "Delete the keyframe at the playhead" });
  const bar = make("div", { className: "key-bar", hidden: true, role: "group", ariaLabel: "Keyframe at the playhead" }, make("span", { textContent: "Keyframe at" }), time, make("span", { textContent: "s" }), easing, remove);
  els.inspector.before(bar);
  const here = () => { const clip = chosen(); return clip ? keysAt(clip, state.time - clip.start) : []; };
  function syncBar() {
    const found = here();
    bar.hidden = !found.length || els.inspector.classList.contains("hidden");
    if (bar.hidden || bar.contains(document.activeElement)) return;
    time.value = +found[0].key.t.toFixed(2);
    easing.value = found[0].key.ease || "ease-in-out";
    easing.hidden = !found.some(({ key, keys }) => keys[0] !== key); // nothing moves to the first one
    for (const field of [time, easing, remove]) field.disabled = isGroupLocked(chosen());
  }
  const editing = (change) => () => {
    const clip = chosen(), found = here();
    if (!found.length || isGroupLocked(clip)) return;
    pushUndo();
    change(clip, found);
    keysChanged(clip, found);
    renderInspector();
  };
  time.addEventListener("input", () => { settled = null; });
  time.addEventListener("change", () => {
    settled = time; // Ctrl+Z means the project now, as in the Inspector
    if (time.value) editing((clip, found) => moveKeys(clip, found, +time.value))();
    const [found] = here();
    if (found) time.value = +found.key.t.toFixed(2); // where it really is now
  });
  easing.addEventListener("change", editing((clip, found) => { for (const { key } of found) if (easing.value === "ease-in-out") delete key.ease; else key.ease = easing.value; }));
  remove.addEventListener("click", editing((clip) => { for (const channel of Object.keys(clip.keyframes)) if (channel !== "duck" && kfAtPlayhead(clip, channel)) toggleKfAtPlayhead(clip, channel); }));
  bar.addEventListener("focusout", () => setTimeout(syncBar));

  // ---------- noise reduction runs in ComfyUI ----------

  const denoiseClips = window.denoiseClips, wanted = new Map();
  window.denoiseClips = async (clips, level) => {
    for (const { id } of clips) wanted.set(id, level);
    const waiting = setInterval(() => toast("Still reducing the noise. You can go on working"), 5000);
    try { await denoiseClips(clips, level); } finally { clearInterval(waiting); }
    const changed = clips.filter(({ id }) => wanted.get(id) !== level && getClip(id)); // something else was chosen while it ran
    if (changed.length) await window.denoiseClips(changed.map(({ id }) => getClip(id)), wanted.get(changed[0].id));
  };

  const { renderInspector, updateKfGraphs, showPopover, showMediaMenu, openProjectTabMenu, setBinTab } = window;
  window.updateKfGraphs = () => { updateKfGraphs(); syncBar(); }; // with every picture that is drawn
  window.renderInspector = (...args) => {
    renderInspector(...args);
    syncBar();
    for (const value of els.inspector.querySelectorAll(".insp-row .val:not([title])")) value.title = "Double-click to type a number";
    const noise = els.inspector.querySelector("[data-denoise]");
    if (noise) Object.assign(noise, { disabled: isGroupLocked(chosen()), title: "Takes hiss, hum and wind out of a copy of the sound. Off goes back to the original" });
  };

  fetchSaved("presets"); // the editor asks for them only after a message from FableCut's own server

  // ---------- Undo, also for the lanes, the mixer and the size, frame rate and crop of the video ----------

  const { undoSnapshot, restoreSnapshot } = window, SWITCHES = ["disabledTracks", "lockedTracks", "untargetedTracks"];
  const desk = () => JSON.stringify({ size: [project.width, project.height, project.fps], crop: project.exportFrame, master: project.master, buses: project.buses,
    lanes: serializeTracks(), switches: SWITCHES.map((key) => [...state[key]].sort()), solo: state.soloId });
  const deskIn = (json) => json.slice(json.lastIndexOf('"desk":'));
  window.undoSnapshot = (more) => `${undoSnapshot(more).slice(0, -1)},"desk":${desk()}}`;
  window.restoreSnapshot = (json) => {
    restoreSnapshot(json);
    project.clips.forEach(routeClipGain); // a sound that is on another lane now is heard through its fader
    const was = JSON.parse(json).desk;
    if (!was || JSON.stringify(was) === desk()) return;
    Object.assign(project, { fps: was.size[2], exportFrame: was.crop ?? null, master: was.master ?? null, buses: was.buses ?? [] });
    applyTracksFromProject(was.lanes);
    ensureTracksCoverClips(); // a clip never loses its lane
    SWITCHES.forEach((key, i) => { project[key] = was.switches[i]; state[key] = new Set(was.switches[i]); });
    state.soloId = was.solo;
    setCanvasSize(was.size[0], was.size[1]);
    els.btnExportFrame.classList.toggle("on", state.exportFrameView && !!getExportFrame());
    syncFpsSel();
    busesChanged();
    if (TRACKS.map(({ id }) => id).join() === [...els.tracks.children].map((row) => row.dataset.track).join()) syncAllTrackDisabledUI(); // the button that was pressed keeps the keyboard
    else buildTrackDOM();
    if (runtime.audio) applyMixLevels(runtime.audio, true);
  };
  // One step for each drag, click or choice that changed something there
  let before = null;
  const watch = ({ ctrlKey, metaKey }) => { if (!ctrlKey && !metaKey) before ??= window.undoSnapshot(); };
  const record = (was) => { if (deskIn(was) !== deskIn(window.undoSnapshot())) pushUndo(was); };
  const flush = () => { if (before) record(before); before = null; };
  const settle = () => setTimeout(() => { // after the editor has done its work
    flush();
    window.dispatchEvent(new Event("fablecut:selection")); // the Undo button of the narrow layouts looks again
  });
  for (const node of [els.mixer, els.aspectSel.parentElement, els.exportFrameOverlay]) {
    for (const type of ["pointerdown", "keydown", "change", "click", "dblclick"]) node.addEventListener(type, watch, true);
    for (const type of ["change", "click", "dblclick"]) node.addEventListener(type, settle, true);
  }
  for (const type of ["pointerup", "pointercancel", "keyup"]) window.addEventListener(type, () => { if (before) settle(); }, true);
  // A lane too: added, removed, silent or hidden, solo, locked, skipped by edits. An edit that needs a new lane adds it in its own step
  for (const id of ["btnAddV", "btnAddA"]) {
    const button = document.getElementById(id);
    let was;
    button.addEventListener("click", () => { flush(); was = window.undoSnapshot(); }, true);
    button.addEventListener("click", () => record(was)); // behind the editor's own
  }
  for (const name of ["toggleTrackEnabled", "toggleTrackSolo", "toggleTrackLocked", "toggleTrackTargeted", "removeTimelineTrack"]) {
    const run = window[name];
    window[name] = (id) => {
      flush(); // a level that was typed just before is a step of its own
      const was = window.undoSnapshot(), result = run(id);
      record(was);
      shown = timeline(); // a project gets its id only after it was shown for the first time
      return result;
    };
  }
  // The editor ends Solo whenever it shows a timeline again: after a composition, another sequence or a change from another tab
  const { applyProject } = window, solos = new Map(), timeline = () => [runtime.projectId, SeqLib.activeId(seqRoot()), ...(state.compCtx?.path || [])].join("|");
  let shown = null;
  window.applyProject = (...args) => {
    solos.set(shown, state.soloId);
    const result = applyProject(...args), solo = solos.get(shown = timeline());
    if (solo && TRACK_IDS.has(solo)) {
      state.soloId = solo;
      syncAllTrackDisabledUI();
    }
    return result;
  };
  // Keys that edit would put their step of Undo before the one of the clip that the mouse holds
  let held = false;
  for (const [type, on] of [["pointerdown", true], ["pointerup", false], ["pointercancel", false], ["blur", false]]) window.addEventListener(type, ({ target }) => { if (type !== "blur" || target === window) held = on; }, true); // a text field loses the keyboard too
  window.addEventListener("pointermove", ({ buttons }) => { held &&= buttons > 0; }, true); // let go outside the page
  for (const name of ["alert", "confirm", "prompt"]) { // or while a message box was open
    const ask = window[name];
    window[name] = (...args) => { held = false; return ask(...args); };
  }
  for (const name of ["startScrub", "startMarquee"]) { // these hold no clip
    const run = window[name];
    window[name] = (event) => { held = false; run(event); };
  }
  window.addEventListener("keydown", (event) => {
    if (!held || !state.gesture || ["Control", "Meta", "Shift", "Alt", "Escape", " "].includes(event.key)) return;
    event.preventDefault();
    event.stopImmediatePropagation();
  }, true);

  els.btnExportFrame.addEventListener("click", (event) => { // it chose a crop by itself, and the finished video was cut
    if (getExportFrame()) return;
    event.stopImmediatePropagation();
    toast("There is no crop. Choose one under “Crop when exporting”");
  }, true);

  // The crop keeps its shape and place in a new size, and a composition keeps the size that was chosen in it. Undo brings both back itself
  const { setCanvasSize } = window;
  let full = null; // a crop that fills a size of its own shape: it is back with the next size
  els.exportFrameSel.addEventListener("change", () => { full = null; });
  const place = () => `${exportContext()} ${project.width}x${project.height}`;
  window.setCanvasSize = (w, h) => {
    const kept = !getExportFrame() && full?.place === place() ? full : { crop: getExportFrame(), width: project.width, height: project.height };
    const { crop, width, height } = kept, shape = EXPORT_FRAME_ASPECTS[exportFrameAspectIndex(crop)];
    if (crop) {
      const by = Math.min(w / width, h / height), fit = shape ? fitExportFrameAspect(shape.w, shape.h, w, h) : { w: crop.w * by, h: crop.h * by };
      project.exportFrame = { w: fit.w, h: fit.h, x: (crop.x + crop.w / 2) * w / width - fit.w / 2, y: (crop.y + crop.h / 2) * h / height - fit.h / 2 };
    }
    if (state.compCtx) Object.assign(getComp(compCtxId()), { width: w, height: h });
    setCanvasSize(w, h);
    full = crop && !getExportFrame() ? { ...kept, place: place() } : null;
  };
  els.exportFrameSel.addEventListener("change", () => { state.exportFrameView = true; }); // "Full canvas" hid every later crop too
  els.inspector.addEventListener("click", ({ target }) => { if (target.closest("[data-tf-canvas]")) pushUndo(); }, true); // a template sets its size

  // The size of the clips can be chosen again after another one was
  const { syncAspectSel } = window, sizes = ASPECT_PRESETS.length;
  window.syncAspectSel = () => {
    ASPECT_PRESETS.length = sizes;
    for (const { width: w, height: h } of project.media) if (w && h && !(w % 2 || h % 2) && ASPECT_PRESETS.length < sizes + 4 && !ASPECT_PRESETS.some((size) => size.w === w && size.h === h)) ASPECT_PRESETS.push({ label: `Like your clips · ${w}×${h}`, w, h });
    syncAspectSel();
  };

  // ---------- small things that gave no answer, or an odd one ----------

  // What changed nothing is no step of Undo: a press on a volume line or a color wheel, a clip that snapped back, a number typed again
  for (const [area, begin, finish] of [[els.tracksContent, "pointerdown", "pointerup"], [document.getElementById("colorPage"), "pointerdown", "pointerup"], [els.inspector, "focusin", "focusout"]]) area.addEventListener(begin, () => {
    const [oldest] = runtime.undo, last = runtime.undo.at(-1), redo = [...runtime.redo];
    window.addEventListener(finish, () => setTimeout(() => {
      if (runtime.undo.at(-1) === last || runtime.undo.at(-2) !== last || runtime.redo.length || runtime.undo.at(-1) !== window.undoSnapshot()) return; // not one step more
      runtime.undo.pop();
      if (last && runtime.undo[0] !== oldest) runtime.undo.unshift(oldest); // the list was full, and the new step had pushed it out
      runtime.redo.push(...redo);
    }), { once: true });
  }, true);

  // A click on the timeline or the picture takes the keyboard back from whatever had it elsewhere
  for (const area of [els.timelineScroll, document.getElementById("monitorStage")]) {
    area.addEventListener("pointerdown", ({ target }) => { if (!target.closest("input, select, textarea, [contenteditable]") && !document.activeElement?.contains(target)) document.activeElement?.blur(); }, true);
  }

  const { setZoom } = window;
  window.setZoom = (pps, x) => { // around the playhead, as long as the mouse gives no place
    if (x != null || tlCentred()) return setZoom(pps, x);
    const view = els.timelineScroll, { left, width } = view.getBoundingClientRect(), at = state.time * state.pps - tlX(), seen = at >= 0 && at <= width;
    setZoom(pps, left + (seen ? at : width / 2));
    if (!seen) view.scrollLeft = Math.max(0, state.time * state.pps + tlPad() - width / 2);
  };

  // A dialog that was opened with the mouse gives the keyboard back to the editor: Space plays, and does not open it again
  let mouse = false;
  window.addEventListener("pointerdown", () => { mouse = true; }, true);
  window.addEventListener("keydown", () => { mouse = false; }, true);
  for (const overlay of document.querySelectorAll(".overlay")) {
    let byMouse = false, open = false;
    new MutationObserver(() => {
      if (open === !overlay.classList.contains("hidden")) return;
      open = !open;
      if (open) byMouse = mouse; else if (byMouse) setTimeout(() => FableCutFocus.release(document.activeElement));
    }).observe(overlay, { attributeFilter: ["class"] });
  }

  // Export is a page here, and the width of the window decides about the layout: these settings would do nothing, also in the search
  for (const id of ["setExportAsk", "setLayout"]) document.getElementById(id).closest(".settings-section").remove();

  els.inspector.addEventListener("change", ({ target }) => { // the length and the curve of a transition appear with it
    const { k } = target.dataset;
    if (!/^trans(In|Out)$/.test(k)) return;
    renderInspector();
    els.inspector.querySelector(`[data-k="${k}"]`)?.focus();
  });
  window.addEventListener("fablecut:imported", () => { if (state.binTab !== "project") window.setBinTab("project"); }); // that is where the files are
  document.getElementById("btnCancelExport").addEventListener("click", () => toast("The export was stopped"));

  // ---------- what needs FableCut's own server is not offered ----------

  const prune = (menu) => {
    for (const row of menu.querySelectorAll(".ctx-item, .ctx-opt, tr")) if (/^(Proxy|(Create|Delete) prox(y|ies)|Stop making the prox(y|ies)|Relink to another copy)/.test(row.textContent)) row.remove();
  };
  window.showPopover = (menu, ...place) => { if (!menu.matches(".studio-edits")) prune(menu); showPopover(menu, ...place); };
  window.setBinTab = (tab) => setBinTab(tab === "music" ? "sfx" : tab); // FableCut only searches for music online
  window.addEventListener("keydown", (event) => { // it saved a version there
    if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && !event.repeat && event.key.toLowerCase() === "s") toast("Every change is saved by itself");
  });
  window.showMediaMenu = (...args) => { showMediaMenu(...args); prune(trackCtxMenu); };
  window.openProjectTabMenu = (...at) => { openProjectTabMenu(...at); prune(runtime.binCtxMenu); };
})();
