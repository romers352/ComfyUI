// Loaded after panel.js. Working with clips on the timeline: a free place for new and dropped ones, copy and paste, transitions, freeze frames,
// one speed and length for a picture and its sound, solo, and a way back for a deleted sequence.
"use strict";

(() => {
  const make = (tag, props, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children); return node; };
  const chosen = () => getClip(state.selId);
  const end = (clip) => clip.start + clip.duration;
  const shared = (a, b) => Math.min(end(a), end(b)) - Math.max(a.start, b.start); // seconds; below 0 they do not meet
  const idsNow = () => new Set(project.clips.map(({ id }) => id));
  const tell = (lanes, more = "") => toast(`Put on ${lanes.join(" and ")}, where there is room for it${more}`);

  // ---------- a clip gets a free place, never one on top of other clips ----------

  function freeLane(clip) {
    const kind = clip.kind === "audio" ? "audio" : "video", lanes = TRACKS.filter((track) => track.kind === kind).map(({ id }) => id);
    if (kind === "video") lanes.reverse(); // pictures go up, in front of the others; sounds go down
    const free = (id) => !isTrackLocked(id) && !state.disabledTracks.has(id) && !project.clips.some((other) => other !== clip && other.track === id && shared(other, clip) > 0.001);
    const found = lanes.slice(Math.max(0, lanes.indexOf(clip.track))).find(free); // a composition or a tidied timeline can lack the lane it asks for
    return found || addTimelineTrack(kind)?.id || clip.track;
  }
  function place(clips, more) {
    const lanes = [];
    for (const clip of clips) {
      const lane = freeLane(clip);
      if (lane !== clip.track) lanes.push(clip.track = lane);
    }
    if (!lanes.length) return;
    state.dirtyTimeline = true;
    scheduleSave();
    renderInspector();
    tell(lanes, more);
  }
  // Clips that were moved may overlap a little, for a transition. One that hides more than half of another, or is hidden, moves to a free lane, and what lies over it goes up with it
  function placeMoved(clips) {
    const level = ({ track }) => TRACKS.findIndex(({ id }) => id === track); // 0 is in front of all
    const up = new Set(clips.filter((clip) => project.clips.some((other) => !clips.includes(other) && other.track === clip.track && shared(other, clip) > Math.min(other.duration, clip.duration) / 2)));
    for (const clip of up) for (const mate of clips) if (clip.kind !== "audio" && mate.kind !== "audio" && level(mate) < level(clip) && shared(mate, clip) > 0.001) up.add(mate); // also those that are added here
    if (!up.size) return true;
    const was = new Map([...up].map(({ id, track }) => [id, track]));
    if (!change((doc) => StudioOps.lift(doc, doc.clips.filter(({ id }) => was.has(id))), null)) return false;
    tell([...new Set([...was].map(([id, track]) => (getClip(id).track !== track ? getClip(id).track : null)).filter(Boolean))], ". To put it between the others: Undo, then drag it with Ctrl+Shift");
    return true;
  }
  // Do something that adds clips, and give them a free place
  Studio.adding = (add) => {
    const had = idsNow(), result = add();
    place(project.clips.filter(({ id }) => !had.has(id)));
    return result;
  };
  for (const name of ["addAdjust", "addCompClip", "addTemplateClip", "addShapeLayer", "addNull", "parentSelectionToNull"]) {
    const add = window[name];
    window[name] = (...args) => Studio.adding(() => add(...args));
  }
  const { addClipFromMedia, reconcileAudioChannels } = window;
  window.addClipFromMedia = (media, track, at) => {
    if (media.kind === "audio" && !track && at == null && document.getElementById("app").dataset.page === "media") { // no playhead in sight there: music starts with the video, or behind the last piece
      const last = StudioOps.music(project).sort((a, b) => end(b) - end(a))[0];
      [track, at] = [last?.track, last ? end(last) : 0];
    }
    const row = project.clips.filter((clip) => clip.track === "V1");
    // "+" puts a picture into the free place at the playhead, or behind the last one, so that clips added one by one play one by one
    const behind = !track && at == null && ["video", "image"].includes(media.kind) && row.some((clip) => shared(clip, { start: state.time, duration: media.duration || 5 }) > 0.001);
    const clip = Studio.adding(() => addClipFromMedia(media, track, behind ? Math.max(...row.map(end)) : at));
    if (clip && behind) { setTime(clip.start); revealTime(clip.start); }
    if (clip && document.getElementById("app").dataset.page !== "media") setMonitorMode("program"); // the clip where it is now, not the file that was looked at
    return clip;
  };
  window.reconcileAudioChannels = async (clip, ...rest) => { // more channels can be found after the file is read
    const had = idsNow(), media = getMedia(clip.mediaId);
    if (media?.kind === "video" && media.audioChannels == null) { // added before the server has said what is in the file
      const { info } = await Studio.post("media_info", { srcs: [media.src] }).catch(() => ({}));
      if (info?.[media.src]) media.audioChannels = info[media.src].audioChannels;
    }
    if (media?.audioChannels === 0) media.channels = 0; // known to be silent; the editor took that for "not known" and made two empty sound clips
    if (clip.props.takes?.channels == null) await reconcileAudioChannels(clip, ...rest); // it takes away the sounds of channels that the file does not have, and earlier takes need them
    if (!media || getClip(clip.id)?.mediaId !== media.id) return; // another file came meanwhile
    if (StudioOps.sides(project, getClip(clip.id))) {
      state.dirtyTimeline = true;
      scheduleSave();
      renderInspector();
    }
    place(project.clips.filter(({ id, linkGroup }) => !had.has(id) && linkGroup === clip.linkGroup));
  };

  // The left and the right sound of a clip both play a file that has only one channel
  const heard = (clip) => (clip.props?.audioChannel === 1 && (getMedia(clip.mediaId)?.channels ?? getMedia(clip.mediaId)?.audioChannels) === 1 ? { ...clip, props: { ...clip.props, audioChannel: 0 } } : clip);
  const { wireClipInput, clipWiringKey, ensureWave } = window;
  window.wireClipInput = (context, from, to, clip, count) => wireClipInput(context, from, to, heard(clip), count);
  window.clipWiringKey = (clip) => clipWiringKey(heard(clip));
  // A file without sound gets a flat line, not the pattern of a sound that is still being read
  window.ensureWave = (media) => { if (media.audioChannels === 0 || media.kind === "image") runtime.wavePeaks.set(media.id, new Float32Array(1)); else ensureWave(media); };

  // The "+" is a button inside a row that also takes a double click
  document.addEventListener("dblclick", (event) => { if (event.target.closest(".bin-item button")) event.stopPropagation(); }, true);

  // Files dropped on the timeline become clips there, one behind the other
  els.timelineScroll.addEventListener("drop", async (event) => {
    if (!event.dataTransfer?.files.length) return;
    event.preventDefault();
    event.stopPropagation(); // the window would only put them into the bin
    dragDepth = 0;
    document.body.classList.remove("file-drag");
    const { files } = event.dataTransfer, track = trackAtEvent(event), at = snapTime(timeAtEvent(event), null), next = {};
    for (const media of await importFiles(files)) {
      const lane = media.kind === "audio" ? "audio" : "video", start = next[lane] ?? at, clip = window.addClipFromMedia(media, track, start);
      next[lane] = start + (clip?.duration || 0);
    }
  });

  // ---------- dragging: the timeline scrolls along at its edges, and with Ctrl+Shift a shot goes in between others ----------

  const { startClipGesture } = window, cutMark = make("div", { className: "insert-mark" });
  window.startClipGesture = (event, clip, mode, ...rest) => {
    startClipGesture(event, clip, mode, ...rest);
    if (!state.gesture) return; // it is locked
    const group = withLinked(mode === "move" && state.selIds.has(clip.id) ? selectedClips() : [clip]), before = `${clip.track} ${clip.start}`, view = els.timelineScroll;
    const row = mode === "move" ? mainRow() : [], shots = row.filter((shot) => group.includes(shot)), others = row.filter((shot) => !shots.includes(shot)), was = group.map(({ start, track }) => ({ start, track }));
    const lane = row.find(({ kind }) => kind !== "text")?.track;
    let last = null, moved = false, cut = null; // with Ctrl+Shift the shots go in before others[cut]
    const kept = () => [...others.slice(0, cut), ...shots, ...others.slice(cut)].every((shot, i) => shot === row[i]);
    const aim = (now) => {
      const at = timeAtEvent(now), free = moved && shots.length > 0 && others.length > 0;
      cut = free && (now.ctrlKey || now.metaKey) && now.shiftKey ? others.filter((shot) => shot.start + shot.duration / 2 < at).length : null;
      if (cut === null || kept()) cutMark.remove();
      else {
        const line = els.tracks.querySelector(`[data-track="${lane}"]`), x = Math.min(cut ? end(others[cut - 1]) : Infinity, others[cut]?.start ?? Infinity);
        Object.assign(cutMark.style, { left: `${x * state.pps}px`, top: `${line.offsetTop}px`, height: `${line.offsetHeight}px` });
        els.tracksContent.append(cutMark);
      }
      if (cut !== null) showTrimReadout(now, kept() ? "Stays at its place" : "Goes in here");
      else if (free && now.pointerType !== "touch" && trackAtEvent(now) === lane && others.some((shot) => shot.start < at && end(shot) > at)) showTrimReadout(now, "Hold Ctrl+Shift to put it between the clips");
      else hideTrimReadout();
    };
    const follow = (now) => {
      last = now;
      moved ||= Math.abs(now.clientX - event.clientX) > 3 || Math.abs(now.clientY - event.clientY) > 3; // as the editor counts it
      aim(now);
    };
    const keys = ({ ctrlKey, metaKey, shiftKey }) => { // pressed or let go while the mouse stands still
      if (last) aim(last = { clientX: last.clientX, clientY: last.clientY, pointerType: last.pointerType, buttons: last.buttons, ctrlKey, metaKey, shiftKey });
    };
    const timer = setInterval(() => {
      const { left, right } = view.getBoundingClientRect(), by = last && !tlCentred() ? Math.max(0, last.clientX - right + 28) - Math.max(0, left + 28 - last.clientX) : 0, was = view.scrollLeft;
      if (by) view.scrollLeft += by / 2;
      if (view.scrollLeft !== was) window.dispatchEvent(new PointerEvent("pointermove", last)); // the clip goes on under the mouse
    }, 30);
    const stop = (up) => {
      clearInterval(timer);
      window.removeEventListener("pointermove", follow);
      for (const name of ["pointerup", "pointercancel"]) window.removeEventListener(name, stop);
      for (const name of ["keydown", "keyup"]) window.removeEventListener(name, keys);
      if (up.type === "pointerup") aim(up); // the keys as they are at this moment
      cutMark.remove();
      hideTrimReadout();
      if (up.type !== "pointerup" || mode !== "move") return;
      if (cut === null) {
        if (`${clip.track} ${clip.start}` === before || placeMoved(group)) return;
      }
      group.forEach((part, i) => Object.assign(part, was[i])); // back first: the others make room from there, or there is no place. The editor has its step of Undo already
      routeClipGain(clip);
      state.dirtyTimeline = true;
      renderInspector();
      if (cut !== null && !kept()) change((doc) => StudioOps.insert(doc, shots.map(({ id }) => id), others[cut]?.id), null);
    };
    window.addEventListener("pointermove", follow);
    for (const name of ["keydown", "keyup"]) window.addEventListener(name, keys);
    for (const name of ["pointerup", "pointercancel"]) window.addEventListener(name, stop);
  };

  // ---------- changes made by ops.js, as one step of Undo ----------

  Studio.change = change;
  function change(edit, before = undoSnapshot()) {
    const { clips, media, width, height } = project;
    let doc;
    try {
      doc = StudioOps.attempt({ clips, media, width, height, tracks: TRACKS.map(({ id, kind }) => ({ id, kind })), lockedTracks: [...state.lockedTracks], disabledTracks: [...state.disabledTracks] }, edit);
    } catch (error) {
      toast(`Not done: ${error.message}`);
      return false;
    }
    const more = doc.tracks.filter(({ id }) => !TRACK_IDS.has(id)).sort((a, b) => a.id.localeCompare(b.id, "en", { numeric: true })); // the editor gives them the next numbers
    for (const kind of ["video", "audio"]) {
      if ([...TRACKS, ...more].filter((lane) => lane.kind === kind).length <= MAX_TRACKS_PER_KIND || !more.some((lane) => lane.kind === kind)) continue;
      toast(`Not done: there is no free ${kind} track, and more than ${MAX_TRACKS_PER_KIND} are not possible`);
      return false;
    }
    for (const { kind } of more) addTimelineTrack(kind);
    if (before) pushUndo(before);
    project.clips = doc.clips;
    project.clips.forEach(routeClipGain); // a sound that went to another lane is heard through the fader there
    state.dirtyTimeline = true;
    scheduleSave();
    renderInspector();
    return true;
  }
  const picked = () => withLinked(selectedClips());

  // ---------- groups: selected together, and so moved, copied, cut and deleted together. A link is one picture and its own sound ----------

  const { serializeClip, selectClip } = window;
  window.serializeClip = (clip) => ({ ...serializeClip(clip), ...(clip.group && { group: clip.group }) });
  const together = (ids) => new Set(EDIT.withGroup([...ids].map(getClip).filter(Boolean)).map(({ id }) => id));
  window.addEventListener("fablecut:selection", () => { state.selIds = together(state.selIds); }, true); // a selection never holds a part of a group
  window.selectClip = (id, options) => { // Ctrl+click on a selected group takes all of it out
    if (!options?.toggle || !state.selIds.has(id)) return selectClip(id, options);
    const out = together([id]);
    state.transFocus = null;
    setSelection([...state.selIds].filter((other) => !out.has(other)));
  };
  function setGroup(on) {
    const clips = picked(), ids = new Set(clips.map(({ id }) => id)), name = `g_${uid()}`;
    if (on && (!clips.length || clips.length <= withLinked([clips[0]]).length)) return toast("Select two or more clips first");
    if (!on && !clips.some(({ group }) => group)) return toast("These clips are not in a group");
    if (!change((doc) => { for (const clip of doc.clips) if (ids.has(clip.id)) { if (on) clip.group = name; else delete clip.group; } })) return;
    toast(on ? "Grouped. A click on one selects them all" : "Ungrouped");
  }

  // ---------- copy, cut, paste, duplicate ----------

  let copied = [], theirs = []; // clips and their files, also for another sequence of this project
  function copyClips() {
    if (!state.selIds.size) return toast("Select a clip first");
    copied = structuredClone(picked());
    theirs = copied.map(({ mediaId }) => getMedia(mediaId)).filter(Boolean);
    toast(`Copied ${state.selIds.size === 1 ? "the clip" : `${state.selIds.size} clips`}. Ctrl+V puts it at the playhead`);
  }
  function cutClips() {
    if (picked().some(isClipLocked)) return toastLocked();
    copyClips();
    deleteSelected();
  }
  function added(edit) {
    const had = idsNow();
    if (!change(edit)) return;
    const made = project.clips.filter(({ id }) => !had.has(id)), main = made.find(({ kind }) => kind !== "audio") || made[0], stop = Math.max(...made.map(end));
    setSelection(made.map(({ id }) => id), main.id);
    setTime(stop); // the next one goes behind it
    revealTime(stop);
    return made;
  }
  function pasteClips(at = state.time) {
    if (!copied.length) return toast("Copy a clip first");
    for (const file of theirs) if (!getMedia(file.id)) runtime.looked.set(file.id, file); // it was taken out of the edit meanwhile: the pasted clip brings it back
    const lanes = new Set(copied.map(({ track }) => track)), other = added((doc) => StudioOps.paste(doc, copied, at))?.map(({ track }) => track).filter((id) => !lanes.has(id));
    if (other?.length) tell([...new Set(other)]);
  }
  function duplicateClips() {
    if (!state.selIds.size) return toast("Select a clip first");
    added((doc) => StudioOps.duplicate(doc, picked().map(({ id }) => id)));
  }
  window.addEventListener("keydown", (event) => {
    const run = (event.shiftKey ? { g: () => setGroup(false) } : { c: copyClips, x: cutClips, v: pasteClips, d: duplicateClips, g: () => setGroup(true) })[event.key.toLowerCase()];
    if (!run || !(event.ctrlKey || event.metaKey) || event.altKey || event.repeat || isTypingTarget(document.activeElement)) return;
    if (document.querySelector(".overlay:not(.hidden, #exportSetup), .bin-pop:has(input, select)") || (run === copyClips && String(getSelection()))) return; // text on the page can still be copied
    event.preventDefault();
    run();
  });

  // ---------- a still picture in the middle of a shot ----------

  // The picture of a video at one of its seconds, or its last one, as a file
  async function pictureOf({ src, name }, second = Infinity) {
    const film = make("video", { muted: true, preload: "auto", src }), sheet = make("canvas", {}), wait = (name) => new Promise((done, fail) => { film[`on${name}`] = done; film.onerror = fail; setTimeout(fail, 15000); });
    try {
      await wait("loadeddata");
      const sought = wait("seeked");
      film.currentTime = Math.max(0, Math.min(second, (film.duration < Infinity ? film.duration : 1e7) - 0.02)); // a recording made in a browser says no length: it stops at its end
      await sought;
      Object.assign(sheet, { width: film.videoWidth, height: film.videoHeight }).getContext("2d").drawImage(film, 0, 0);
    } catch {
      return toast("The picture could not be read from this video");
    }
    return new File([await new Promise((done) => sheet.toBlob(done, "image/png"))], `${name.replace(/\.[^.]*$/, "") || "video"} still.png`, { type: "image/png" });
  }
  Studio.pictureOf = pictureOf;
  async function freezeFrame(clip = chosen()) {
    const media = clip?.kind === "video" && getMedia(clip.mediaId), at = state.time - (clip?.start || 0);
    if (!media || !(at > 0.1 && at < clip.duration - 0.1)) return toast("Put the playhead in the middle of a video clip first");
    const picture = await pictureOf({ src: media.src, name: clip.name || "" }, mediaTimeAt(clip, state.time) + 0.001), [still] = picture ? await importFiles([picture]) : [];
    if (still) added((doc) => StudioOps.freeze(doc, clip.id, at, still));
  }

  // ---------- transitions ----------

  const TRANSITIONS_HERE = { dissolve: "Dissolve", wipe: "Wipe", slide: "Slide", zoom: "Zoom", blur: "Blur", glitch: "Glitch", fade: "Through black", none: "No transition" };
  function setTransition(name) {
    const row = StudioOps.row({ clips: project.clips, tracks: TRACKS }), clip = chosen(), at = row.indexOf(clip);
    if (clip && clip.kind !== "audio" && at < 0) { // a title or a picture on top comes and goes with it
      if (isGroupLocked(clip)) return toastLocked();
      pushUndo();
      for (const side of ["transitionIn", "transitionOut"]) if (name === "none") delete clip[side]; else clip[side] = { type: StudioOps.OVERLAPS[name] || "fade", duration: Math.min(0.5, clip.duration / 2) };
      state.dirtyTimeline = true;
      scheduleSave();
      renderInspector();
      return toast(`${TRANSITIONS_HERE[name]}: at both ends of this clip`);
    }
    // before the selected shot, else at the cut that is nearest to the playhead
    const next = at > 0 ? clip : at === 0 ? row[1] : row.slice(1).sort((a, b) => Math.abs(a.start - state.time) - Math.abs(b.start - state.time))[0];
    if (!next) return toast("A transition needs two clips, one behind the other");
    if (!change((doc) => StudioOps.EDITS.transition(doc, { ids: [next.id], name, seconds: 1 }))) return;
    setTime(getClip(next.id).start);
    revealTime(state.time);
    toast(name === "none" ? "The transition is gone" : `${TRANSITIONS_HERE[name]} added. Press Space to see it`);
  }
  const blend = make("button", { type: "button", id: "btnTransition", className: "btn tiny", textContent: "Transition", title: "Blend into the selected clip, or at the cut nearest to the playhead", ariaHasPopup: "menu", onclick() {
    const menu = make("div", { className: "ctx-menu" }, ...Object.entries(TRANSITIONS_HERE).map(([name, label]) => make("button", { type: "button", className: "ctx-item", onclick() { hideTrackCtxMenu(); setTransition(name); } }, make("span", { textContent: label }))));
    const box = blend.getBoundingClientRect();
    showPopover(menu, box.left, box.bottom + 4);
    menu.firstChild.focus();
  } });
  document.getElementById("btnSplit").after(blend);

  // ---------- the menus ----------

  const entry = (label, keys, run, why = null) => {
    const row = make("button", { type: "button", className: "ctx-item", disabled: !!why, title: why || "", onclick() { hideTrackCtxMenu(); run(); } }, make("span", { textContent: label }));
    if (keys) row.append(make("kbd", { textContent: keys }));
    return row;
  };
  const nothing = () => (copied.length ? null : "Copy a clip first");
  const mainRow = () => StudioOps.row({ clips: project.clips, tracks: TRACKS });
  const RARE = /^(Disable clip|Lock clip|Crossfade with|Auto-duck|Find silences|Parent to|Precompose|Reveal in)/;
  const { showClipCtxMenu, showSequenceMenu, deleteSequence } = window;
  window.showClipCtxMenu = (x, y, clip) => {
    showClipCtxMenu(x, y, clip);
    const menu = trackCtxMenu, locked = picked().some(isClipLocked) ? "Locked — unlock to change" : null;
    const row = mainRow(), at = row.indexOf(clip), swap = (other) => change((doc) => StudioOps.EDITS.move(doc, { ids: [clip.id], to: other.id }));
    menu.prepend(entry("Cut", "Ctrl+X", cutClips, locked), entry("Copy", "Ctrl+C", copyClips), entry("Paste at the playhead", "Ctrl+V", () => pasteClips(), nothing()), entry("Duplicate", "Ctrl+D", duplicateClips),
      entry("Delete", "Del", deleteSelected, locked), ...(picked().length > withLinked([clip]).length && !picked().every(({ group }) => group && group === clip.group) ? [entry("Group", "Ctrl+G", () => setGroup(true), locked)] : []),
      ...(picked().some(({ group }) => group) ? [entry("Ungroup", "Ctrl+Shift+G", () => setGroup(false), locked)] : []),
      ...(clip.kind === "video" ? [entry("Freeze frame at the playhead", "", () => freezeFrame(clip), locked), entry(StudioOps.forwards(project, clip) ? "Play forwards" : "Reverse", "", Studio.reverse, locked)] : []),
      ...(at > 0 ? [entry("Move before the previous clip", "", () => swap(row[at - 1]), locked)] : []), ...(at >= 0 && at < row.length - 1 ? [entry("Move behind the next clip", "", () => swap(row[at + 1]), locked)] : []),
      ...(clip.kind === "comp" ? [entry("Save as template", "", () => saveCompAsTemplate(getComp(clip.compId)))] : []), make("div", { className: "ctx-sep" }));
    const rare = [...menu.querySelectorAll(".ctx-item")].filter((row) => RARE.test(row.textContent)), fit = () => { menu.style.top = `${Math.max(6, Math.min(y, innerHeight - menu.offsetHeight - 6))}px`; };
    const more = make("button", { type: "button", className: "ctx-item", ariaExpanded: "false", onclick() { more.replaceWith(...rare); fit(); rare[0].focus(); } }, make("span", { textContent: "More…" }));
    for (const row of rare) row.remove();
    menu.append(make("div", { className: "ctx-sep" }), more);
    fit();
    menu.querySelector(".ctx-item:not(:disabled)").focus();
  };
  els.tracksContent.addEventListener("contextmenu", (event) => {
    if (event.target.closest(".clip")) return;
    event.preventDefault();
    const at = timeAtEvent(event), gap = gapAt(event.target.closest(".track")?.dataset.track, at);
    showPopover(make("div", { className: "ctx-menu" }, entry("Paste here", "", () => pasteClips(at), nothing()), ...(gap ? [entry("Close this gap", "", () => closeHole(gap))] : [])), event.clientX, event.clientY);
  });

  // ---------- a gap between clips: a click marks it, Delete closes it. A song below does not matter ----------

  const mark = make("div", { className: "gap-mark", textContent: "Delete closes this gap" });
  let hole = null;
  function gapAt(track, at) {
    const gap = track && EDIT.gapAt(track, at);
    if (!gap || !(gap.gapEnd < Infinity) || gap.gapEnd - gap.gapStart <= 0.01) return null;
    const next = project.clips.find((clip) => clip.track === track && clip.start === gap.gapEnd), shot = mainRow().find((clip) => clip !== next && withLinked([clip]).includes(next));
    return shot ? gapAt(shot.track, at) : { track, at, from: gap.gapStart, to: gap.gapEnd }; // the sound of a shot goes where the shot goes
  }
  function markHole(gap) {
    hole = gap && gapAt(gap.track, gap.at);
    const row = hole && els.tracks.querySelector(`[data-track="${hole.track}"]`);
    if (!row) return mark.remove();
    Object.assign(mark.style, { left: `${hole.from * state.pps}px`, width: `${(hole.to - hole.from) * state.pps}px`, top: `${row.offsetTop}px`, height: `${row.offsetHeight}px` });
    els.tracksContent.append(mark);
  }
  function closeHole({ track, at }) {
    markHole(null);
    if (change((doc) => StudioOps.closeHole(doc, track, at))) toast("The gap is closed");
  }
  let pressed = null;
  window.addEventListener("pointerdown", (event) => { pressed = event; if (!event.target.closest("#btnDelete")) markHole(null); }, true);
  els.tracksContent.addEventListener("click", (event) => { // a drag draws a box around clips instead
    if (event.target.closest(".clip") || !pressed || Math.hypot(event.clientX - pressed.clientX, event.clientY - pressed.clientY) > 4) return;
    markHole(gapAt(trackAtEvent(event), timeAtEvent(event)));
  });
  const { rebuildClips, closeGapAtPlayhead, goToNextGap } = window, deleteClips = window.deleteSelected;
  window.rebuildClips = () => { rebuildClips(); if (hole) markHole(state.selIds.size ? null : hole); };
  window.deleteSelected = () => (hole && !state.selIds.size ? closeHole(hole) : deleteClips());
  // Shift+Delete on shots: all that comes behind them moves up. The editor moved only the lanes of the deleted clips
  const { rippleDeleteSelected } = window;
  window.rippleDeleteSelected = () => {
    const shots = mainRow().filter(({ id }) => state.selIds.has(id));
    if (!shots.length || !EDIT.isEditTarget(shots[0].track)) return rippleDeleteSelected();
    const ids = picked().map(({ id }) => id);
    if (change((doc) => StudioOps.ripple(doc, ids))) setSelection([]);
  };
  // The editor's own two look for a gap on all lanes at once, which a song under the shots never leaves
  window.closeGapAtPlayhead = () => {
    const track = mainRow()[0]?.track, gap = track && EDIT.isEditTarget(track) && gapAt(track, state.time);
    if (gap) closeHole(gap); else closeGapAtPlayhead();
  };
  window.goToNextGap = () => {
    const row = mainRow(), gaps = row.map((clip, i) => gapAt(clip.track, i ? end(row[i - 1]) : 0)).filter(Boolean), next = gaps.find(({ from }) => from > state.time + 0.01) || gaps[0];
    if (!next) return goToNextGap();
    setSelection([]);
    setTime(next.from);
    revealTime(next.from);
    markHole(next);
  };
  for (const [id, name] of [["btnCloseGap", "closeGapAtPlayhead"], ["btnNextGap", "goToNextGap"]]) {
    document.getElementById(id).addEventListener("click", (event) => { event.stopImmediatePropagation(); window[name](); }, true);
  }

  // Search also finds each transition
  const { cmdkCollect } = window;
  window.cmdkCollect = () => [...cmdkCollect(), ...Object.entries(TRANSITIONS_HERE).map(([name, label]) => ({ label, group: "Transition", hint: "At the selected clip, or at the nearest cut", keywords: ["transition", "blend", "between clips"], run: () => setTransition(name) })),
    { label: "Reverse clip", group: "Clip", hint: "Picture and sound run backwards; again: forwards", keywords: ["backwards", "rewind", "direction", "play forwards"], run: Studio.reverse }];

  // ---------- speed, start and length in the Inspector: the separated sound follows the picture ----------

  // The slider of a clip with a speed curve is its mean speed. One with keyframes made by hand gets a key at the playhead
  const meanOf = (clip) => StudioOps.meanSpeed(clip, mediaTimeAt(clip, end(clip)) - clip.in), straight = (parts) => { for (const part of parts) delete part.props.curve; };
  const curved = (clip) => !!clip?.props.curve && clip.keyframes?.speed?.length > 0, { setAnimProp, propsAtPlayhead } = window;
  window.setAnimProp = (clip, key, value) => {
    if (key !== "speed" || !curved(clip)) return setAnimProp(clip, key, value);
    clip.props.speed = value;
    return true;
  };
  window.propsAtPlayhead = (clip) => (curved(clip) ? { ...propsAtPlayhead(clip), speed: before ? speedOf(clip) : meanOf(clip) } : propsAtPlayhead(clip));
  const speedOf = (clip) => clip?.props.speed ?? 1, partners = (clip) => withLinked([clip]).filter((other) => other !== clip);
  // A clip that is twice as fast is half as long, and what comes behind it moves up
  function retime(clip, { speed: was = 1 }) {
    if (!clip || !getClip(clip.id)) return;
    const curve = clip.keyframes?.speed, speed = speedOf(clip), bent = curve?.length && !curved(clip);
    if (bent) for (const part of partners(clip)) part.keyframes = { ...part.keyframes, speed: structuredClone(curve) };
    if (bent) return;
    clip.props.speed = was;
    if (speed === (curved(clip) ? meanOf(clip) : was)) return;
    const field = document.activeElement?.dataset?.k === "speed";
    if (!change((doc) => StudioOps.EDITS.speed(doc, { ids: [clip.id], value: speed }), null)) renderInspector();
    if (field) els.inspector.querySelector('input[data-k="speed"]')?.focus({ preventScroll: true });
  }
  let before = null; // holds the speed before the slider was moved. The lengths change when it is let go, so nothing jumps around meanwhile
  els.inspector.addEventListener("input", ({ target }) => { if (target.dataset.k === "speed") before ??= { speed: speedOf(chosen()) }; }, true);
  els.inspector.addEventListener("click", (event) => { // without its keys the clip runs steadily, shows the same part of its file, and its sound does too
    const film = event.target.closest('[data-kfclear="speed"]') && withLinked([chosen()]).find(({ kind }) => kind === "video");
    if (!film) return;
    event.stopPropagation();
    change((doc) => StudioOps.EDITS.curve(doc, { ids: [film.id], name: "none" }));
  }, true);
  els.inspector.addEventListener("input", ({ target }) => {
    if (!["start", "duration"].includes(target.dataset.k)) return;
    const clip = chosen();
    clip.duration = Math.min(clip.duration, EDIT.groupMaxDur(clip)); // the file ends there
    syncLinkedTiming(clip);
  });
  els.inspector.addEventListener("change", ({ target }) => {
    const { k } = target.dataset, clip = chosen(), was = before;
    before = null;
    if (k === "speed" && was) retime(clip, was);
    if (k !== "start" && k !== "duration") return;
    target.value = +clip[k].toFixed(2);
    placeMoved(withLinked([clip]));
  });
  const { applyInspectorReset, toggleKfAtPlayhead } = window;
  window.applyInspectorReset = (keys, ...how) => {
    const clip = chosen(), bent = clip?.keyframes?.speed?.length, was = { speed: bent ? meanOf(clip) : speedOf(clip) };
    applyInspectorReset(keys, ...how);
    if (!clip || !keys.includes("speed")) return;
    const parts = clip.keyframes?.speed?.length ? [] : withLinked([clip]); // with keys it still runs along them
    straight(parts);
    if (bent) for (const part of parts) { // the curve is gone: all of them run at its mean speed, and from there to the new one
      const { speed, ...others } = part.keyframes || {};
      part.keyframes = others;
      if (part !== clip) part.props.speed = was.speed;
    }
    retime(clip, was);
    renderInspector();
  };
  window.toggleKfAtPlayhead = (clip, key) => {
    const done = toggleKfAtPlayhead(clip, key);
    if (done && key === "speed") straight(withLinked([clip])); // its keys are made by hand now
    if (done && key === "speed") for (const part of partners(clip)) {
      const { speed, ...others } = part.keyframes || {};
      part.keyframes = clip.keyframes?.speed ? { ...others, speed: structuredClone(clip.keyframes.speed) } : others;
      part.props.speed = speedOf(clip);
    }
    return done;
  };

  // ---------- solo: only among pictures, or only among sounds, and never saved ----------

  window.isTrackEnabled = (id) => (state.soloId && id[0] === state.soloId[0] ? id === state.soloId : !state.disabledTracks.has(id));
  window.clearTrackSolo = () => { state.soloId = null; };
  window.toggleTrackSolo = (id) => {
    state.soloId = state.soloId === id ? null : id;
    syncAllTrackDisabledUI();
  };

  // ---------- a deleted sequence can come back ----------

  let gone = null;
  window.deleteSequence = async (id) => {
    const doc = JSON.parse(projectText()), top = SeqLib.activeId(doc) === id && Object.fromEntries(SeqLib.KEYS.filter((key) => key in doc).map((key) => [key, doc[key]])), kept = { ...SeqLib.find(doc, id), ...top };
    await deleteSequence(id);
    if (SeqLib.find(seqRoot(), id)) return;
    gone = kept;
    toast(`Deleted “${kept.name}”. The sequence menu brings it back, as long as the editor is open`);
  };
  function restoreSequence() {
    const doc = SeqLib.materialize(projectJSONHere());
    doc.sequences.push(gone);
    Object.assign(project, { sequences: doc.sequences, sequence: doc.sequence });
    const { id } = gone;
    gone = null;
    openSequence(id);
    syncCompCrumb();
    scheduleSave();
  }
  window.showSequenceMenu = (...at) => {
    showSequenceMenu(...at);
    if (gone && !state.compCtx) trackCtxMenu.append(entry(`Bring back “${gone.name}”`, "", restoreSequence));
  };
})();
