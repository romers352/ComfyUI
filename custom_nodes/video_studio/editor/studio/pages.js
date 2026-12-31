// Loaded last. Splits the editor into pages, one for each step of the work, like DaVinci Resolve.
// The panels stay where they are: `data-page` on #app names the open page and pages.css shows its panels.
// Narrow windows keep FableCut's own layout with one sheet at a time (compact.js).
"use strict";

(() => {
  // `tabs`: what the right panel may show. `bin`: the page has the media bin. `tall`: the timeline's share of the window.
  const PAGES = {
    media: { label: "Media", hint: "Import, sort and preview your files", tabs: [], bin: true, icon: "M1.75 3h12.5v10H1.75zM4.75 3v10M11.25 3v10M1.75 6.3h3M1.75 9.7h3M11.25 6.3h3M11.25 9.7h3" },
    edit: { label: "Edit", hint: "Cut, move and title your clips", tabs: ["inspector"], bin: true, tall: 0.42, icon: "M5.6 5.2 13.5 13M5.6 10.8 13.5 3M6 4a2 2 0 1 1-4 0a2 2 0 0 1 4 0M6 12a2 2 0 1 1-4 0a2 2 0 0 1 4 0" },
    ai: { label: "AI", hint: "The assistant, new shots, voice, subtitles and music", tabs: ["studio", "transcript"], tall: 0.36, icon: "M7 2.2 8.5 6.5 12.8 8 8.5 9.5 7 13.8 5.5 9.5 1.2 8 5.5 6.5zM13 1.5v3M11.5 3h3" },
    color: { label: "Color", hint: "Grade the selected clip", tabs: ["color"], tall: 0.3, icon: "M11.2 5.8a3.2 3.2 0 1 1-6.4 0a3.2 3.2 0 0 1 6.4 0M8.8 10a3.2 3.2 0 1 1-6.4 0a3.2 3.2 0 0 1 6.4 0M13.6 10a3.2 3.2 0 1 1-6.4 0a3.2 3.2 0 0 1 6.4 0" },
    audio: { label: "Audio", hint: "Mix the sound and add effects", tabs: ["mixer", "inspector"], bin: true, tall: 0.42, icon: "M3.5 2v12M8 2v12M12.5 2v12M2 9.5h3M6.5 5h3M11 10.8h3" },
    export: { label: "Export", hint: "Make the finished video file", tabs: ["studio"], tall: 0.3, icon: "M8 2v8M4.8 6.8 8 10l3.2-3.2M2.5 10.5v3h11v-3" },
  };
  const HOME = { inspector: "edit", studio: "ai", transcript: "ai", color: "color", mixer: "audio" };
  const NAMES = Object.keys(PAGES), app = document.getElementById("app"), setup = els.exportSetup;
  const wide = () => FableCutLayout.mode === "desktop";
  const make = (tag, props, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children); return node; };
  const remembered = (key) => { try { return JSON.parse(localStorage.getItem(key)) || {}; } catch { return {}; } };
  const remember = (key, value) => { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* it is only for the next visit */ } };
  const marked = () => `${project.inPoint} ${project.outPoint}`;
  let page = "", moving = false, marks = "";

  // ---------- the bar ----------

  const bar = make("nav", { className: "page-bar", ariaLabel: "Pages" });
  NAMES.forEach((name, i) => {
    const { label, hint, icon } = PAGES[name], button = make("button", { type: "button", title: `${hint} (Shift+${i + 1})`, onclick: () => open(name) });
    button.dataset.page = name;
    button.innerHTML = `<svg viewBox="0 0 16 16" aria-hidden="true"><path fill="none" stroke="currentColor" stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round" d="${icon}"/></svg><span>${label}</span>`;
    bar.append(button);
  });
  const empty = make("div", { className: "page-empty" }, make("h2", { textContent: "Nothing to export yet" }), make("p", { textContent: "Put some clips on the timeline first." }),
    make("button", { type: "button", className: "btn primary", textContent: "Go to Edit", onclick: () => open("edit") }));
  app.append(bar, empty);

  function showLane(id) {
    const row = els.tracks.querySelector(`[data-track="${id}"]`), view = els.timelineScroll;
    if (row) view.scrollTop = row.offsetTop - (view.clientHeight - row.offsetHeight) / 2;
  }
  function open(name, tab = PAGES[name].tabs[0]) {
    const was = page;
    page = app.dataset.page = name;
    history.replaceState(null, "", `#${name}`);
    for (const button of bar.children) button.ariaCurrent = button.dataset.page === name ? "page" : null;
    setup.querySelector("[role=dialog]").ariaModal = String(!wide());
    if (!wide()) return;
    moving = true;
    setWorkspace(name === "color" ? "color" : "edit");
    if (tab) window.setSideTab(tab);
    moving = false;
    if (name !== was) {
      hideTrackCtxMenu();
      if (name === "audio") setBinTab("sfx");
      else if (was === "audio" || name === "media") setBinTab(Studio.place);
      setMonitorMode(name === "media" ? "source" : "program");
    }
    fit();
    if (name !== was) { // the lane this page works on is in view, also in a low window
      showLane(name === "audio" ? "A1" : getClip(state.selId)?.track || "V1");
    }
    app.classList.toggle("nothing", !project.clips.length);
    marks = marked();
    if (name !== "export") setup.classList.add("hidden");
    else if (project.clips.length) openExportSetup();
  }

  const busy = () => isTypingTarget(document.activeElement) || document.querySelector(".overlay:not(.hidden, #exportSetup), .bin-pop:has(input, select)");
  window.addEventListener("keydown", (event) => {
    const digit = /^Digit([1-6])$/.exec(event.code);
    if (!digit || !event.shiftKey || event.ctrlKey || event.altKey || event.metaKey || event.repeat || !wide() || !page) return;
    if (busy()) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    open(NAMES[digit[1] - 1]);
  }, true);
  window.addEventListener("keydown", (event) => {
    if (event.key !== "?" || !wide() || busy()) return;
    event.preventDefault(); // or it is typed into the search field of the list
    document.getElementById("btnHelp").click();
  });

  // The Media page has no timeline in sight: a key that would change it there only says so
  document.addEventListener("keydown", (event) => {
    const { key } = event, edits = event.ctrlKey || event.metaKey ? /^[xvdl]$/i : /^(Delete|Backspace|[sStTgGmED[\],.;'])$/;
    if (page !== "media" || !wide() || busy() || !edits.test(key)) return;
    event.preventDefault();
    event.stopPropagation();
    toast(/^(Delete|Backspace)$/.test(key) ? "The timeline is on the Edit page. To take a file out, right-click it" : "The timeline is on the Edit page");
  });

  // Whatever asks for a panel (search, a menu, the end of a job) also gets the page it is on
  const setSideTab = window.setSideTab, setBinTab = window.setBinTab;
  window.setSideTab = (tab) => (wide() && page && !moving && !PAGES[page].tabs.includes(tab) ? open(HOME[tab], tab) : setSideTab(tab));
  window.setBinTab = (tab) => {
    if (wide() && page && !PAGES[page].bin) open("edit");
    setBinTab(tab);
  };

  const goToPlacement = window.goToPlacement;
  window.goToPlacement = (place) => { // "Find timeline instances": the Media page has no timeline
    if (wide() && page === "media") open("edit");
    goToPlacement(place);
    showLane(getClip(place.clipId)?.track);
  };

  const revealInProject = window.revealInProject;
  window.revealInProject = (clip) => { // the AI, Color and Export pages have no list of files
    if (wide() && !PAGES[page].bin) open("edit");
    revealInProject(clip);
  };

  // On the Media page one click plays a file on the right, and what is added there is out of sight
  const tellAdded = Studio.tellAdded = () => {
    const had = project.clips.length;
    setTimeout(() => { if (page === "media" && project.clips.length > had) toast(`Added to the timeline at ${fmt(getClip(state.selId)?.start || 0)}. It is on the Edit page`); });
  };
  els.binList.addEventListener("click", (event) => {
    const item = event.target.closest(".bin-item[data-media-id]");
    if (!item || !wide() || page !== "media" || event.ctrlKey || event.metaKey || event.shiftKey) return;
    if (event.target.closest(".bin-add")) tellAdded();
    else if (!event.target.closest("button, .bin-del") && state.source.mediaId !== item.dataset.mediaId) loadSourceFromMedia(getMedia(item.dataset.mediaId));
  }, true);
  els.binList.addEventListener("click", ({ target, detail }) => { // a folder opens with a click anywhere on it, not only on its arrow
    const row = detail === 1 && !target.closest("button, [contenteditable=true]") && target.closest(".bin-folder");
    if (row) row.querySelector(".bin-folder-twist").click();
  });
  // "Add to timeline" there works like the "+": inserting at a playhead that is out of sight would cut the clip and the music under it
  document.getElementById("btnInsert").addEventListener("click", (event) => {
    const part = page === "media" && wide() && sourceInsertWindow();
    if (!part) return; // the editor says what is missing
    event.stopImmediatePropagation();
    tellAdded();
    const clip = window.addClipFromMedia(part.m);
    if (!clip) return;
    for (const piece of withLinked([clip])) Object.assign(piece, { in: part.inn, duration: part.duration });
    state.dirtyTimeline = true;
    scheduleSave();
  }, true);

  // On the Color page the picture shows the clip that is chosen, with its look. A double click would show the file without it
  let choosing = false, shown = ""; // the clips in the picture. What is chosen by hand, or let go, stays so until others are there
  els.tracksContent.addEventListener("pointerdown", ({ target, button }) => {
    if (page !== "color" || !wide() || button || !target.closest(".clip")) return;
    choosing = true;
    const show = () => setTimeout(() => {
      const clip = getClip(state.selId);
      if (clip && clip.kind !== "audio" && (state.time < clip.start || state.time >= clip.start + clip.duration)) setTime(clip.start + clip.duration / 2);
      choosing = false;
      shown = null;
    });
    for (const end of ["pointerup", "pointercancel"]) window.addEventListener(end, show, { once: true });
  });
  const { updateKfGraphs } = window;
  window.updateKfGraphs = () => { // with every picture that is drawn
    updateKfGraphs();
    if (page !== "color" || !wide()) { shown = ""; return; }
    if (choosing || state.gesture || document.querySelector(".ctx-menu") || isSourceMode() || (state.selIds.size > 1 && state.selIds.size > EDIT.withGroup(selectedClips().slice(0, 1)).length) || document.getElementById("colorPage").matches(":active")) return;
    const seen = project.clips.filter((clip) => isGradable(clip) && clipRenders(clip) && state.time >= clip.start && state.time < clip.start + clip.duration).sort((a, b) => b.start - a.start);
    const clip = getClip(state.selId), was = shown;
    shown = seen.map(({ id }) => id).join();
    if (was === null || was === shown) return;
    if (seen.length && !seen.includes(clip)) selectClip((seen.find(({ track }) => track === clip?.track) || seen.find(({ kind }) => kind !== "adjust") || seen[0]).id);
  };
  els.tracksContent.addEventListener("dblclick", (event) => {
    if (page === "color" && wide() && getClip(event.target.closest(".clip")?.dataset.id)?.kind !== "comp") event.stopPropagation();
  }, true);

  // ---------- the height of the timeline, for each page ----------

  const HEIGHTS = "video-studio-heights", split = document.getElementById("splitUpperTimeline");
  let heights = remembered(HEIGHTS);
  const natural = window.defaultTimelineHeight, room = window.availableTimelineMax;
  window.defaultTimelineHeight = () => (wide() && page ? Math.min(natural(), Math.round(window.innerHeight * (PAGES[page].tall || 0.4))) : natural());
  window.availableTimelineMax = () => room() - bar.offsetHeight;
  const fit = () => setTimelineHeight(heights[page] || window.defaultTimelineHeight());
  const keep = (height) => {
    if (height) heights[page] = height; else delete heights[page];
    remember(HEIGHTS, heights);
  };
  split.addEventListener("pointerup", () => keep(Math.round(els.timelineScroll.closest(".timeline-panel").offsetHeight)));
  split.addEventListener("dblclick", () => { keep(0); fit(); });
  window.addEventListener("fablecut:layout", () => page && open(page));
  window.addEventListener("resize", () => { // the same rule as in shim.js, for a window that changes while it is open
    const mode = window.innerWidth >= 700 ? "desktop" : null;
    if (FableCutLayout.override !== mode) FableCutLayout.set(mode);
  });

  // ---------- export is a page, not a dialog ----------

  document.getElementById("btnExport").addEventListener("click", (event) => {
    if (!wide()) return;
    event.stopImmediatePropagation();
    open("export");
  }, true);
  const closeExportSetup = window.closeExportSetup, getSetting = window.getSetting;
  window.closeExportSetup = () => { if (!wide() || page !== "export") closeExportSetup(); };
  window.getSetting = (key) => key === "exportAsk" || getSetting(key); // opening the page must not start an export
  // It opens a moment after it was asked for; by then another page can be open. A dialog takes the keyboard, a page does not
  new MutationObserver(() => {
    if (!wide() || setup.classList.contains("hidden")) return;
    if (page !== "export") setup.classList.add("hidden");
    else if (setup.contains(document.activeElement)) document.activeElement.blur();
  }).observe(setup, { attributeFilter: ["class"] });

  // The page follows what is changed on the timeline below it: clips, IN and OUT, the name, the crop
  const { scheduleSave, syncExportRangeUi } = window;
  let counting = 0;
  window.scheduleSave = () => {
    scheduleSave();
    app.classList.toggle("nothing", !project.clips.length);
    clearTimeout(counting);
    counting = setTimeout(count, 200);
    if (wide() && page === "export" && !exportBusy()) queueMicrotask(follow);
  };
  function count() { // how often each file is used; the editor wrote it only when it drew the whole list
    const used = MediaLib.usageCounts(usageDoc());
    for (const badge of els.binList.querySelectorAll(".bin-item[data-media-id] .bin-uses")) {
      const times = used.get(badge.closest(".bin-item").dataset.mediaId) || 0;
      Object.assign(badge, { textContent: times, title: times ? `Used ${times}× — click to find every instance` : "Not used on the timeline" });
      badge.classList.toggle("none", !times);
    }
  }
  function follow() {
    if (!project.clips.length) return setup.classList.add("hidden");
    if (setup.classList.contains("hidden")) return openExportSetup();
    if (marks === marked()) syncExportRangeSelect(); else fillExportRangeSelect();
    marks = marked();
    window.syncExportRangeUi();
    window.syncExportName();
  }
  window.syncExportRangeUi = () => {
    syncExportRangeUi();
    const crop = getExportFrame();
    if (crop) document.getElementById("exportRangeNote").textContent += ` · cropped to ${crop.w}×${crop.h}`;
  };

  // ---------- tools that are not needed all the time ----------

  const MORE = ["btnCloseGap", "btnNextGap", "btnRippleDelete", "btnLift", "btnExtract", "btnTrimIO", "btnWorkAreaPlay", "btnAudioHold", "btnAdjust"];
  const more = make("button", { type: "button", id: "btnMoreTools", className: "btn tiny", textContent: "More", title: "More timeline tools", ariaHasPopup: "menu", onclick() {
    const menu = make("div", { className: "ctx-menu" }), box = more.getBoundingClientRect();
    const item = (label, keys, title, run, on = null) => {
      const row = make("button", { type: "button", className: "ctx-item", title, onclick() { hideTrackCtxMenu(); run(); } }, make("span", { textContent: `${on ? "✓ " : ""}${label}` }));
      if (on !== null) row.ariaPressed = String(on);
      if (keys) row.append(make("kbd", { textContent: keys }));
      menu.append(row);
    };
    for (const button of MORE.map((id) => document.getElementById(id)).filter((found) => !found.classList.contains("hidden"))) {
      const [, label, keys = ""] = /^(.*?)(?: \((.*?)\).*| — .*)?$/.exec(button.title);
      item(label, keys.length < 6 ? keys : "", button.title, () => button.click(), button.classList.contains("toggle") ? button.classList.contains("on") : null);
    }
    for (const [size, label] of Object.entries({ s: "Small tracks", m: "Medium tracks", l: "Large tracks" })) item(label, "", "Height of the tracks", () => { setTrackSize(size, { fitPane: false }); fit(); }, state.trackSize === size);
    item("Reset the layout", "", "All panels as they were at first", () => { heights = {}; keep(0); restoreDefaultLayout(); });
    showPopover(menu, box.left, box.bottom + 4);
    menu.firstChild.focus();
  } });
  document.getElementById("btnMarkers").after(more);

  document.getElementById("btnImport").after(make("button", { type: "button", id: "btnNewFolder", className: "btn tiny", textContent: "New folder", title: "A folder to sort your files into", onclick() { setBinTab("project"); addFolder(); } }));

  // The size and frame rate of the video, behind one button that shows them
  const canvas = document.querySelector(".panel.monitor .panel-head-actions");
  canvas.id = "canvasSettings";
  for (const [id, label] of [["aspectSel", "Size of the video"], ["fpsSel", "Frames per second"], ["exportFrameSel", "Crop when exporting"]]) document.getElementById(id).before(make("label", { className: "canvas-label", htmlFor: id, textContent: label }));
  const format = make("button", { type: "button", id: "btnCanvas", className: "btn tiny", title: "Size and frame rate of the video, crop and guides", onclick: () => showFormat(!canvas.classList.contains("open")) }, els.monitorRes);
  format.setAttribute("aria-controls", canvas.id);
  const showFormat = (on) => { if (on) window.syncAspectSel(); canvas.classList.toggle("open", on); format.ariaExpanded = String(on); };
  showFormat(false);
  canvas.before(format);
  window.addEventListener("pointerdown", ({ target }) => { if (!target.closest("#canvasSettings, #btnCanvas, .fc-select-list")) showFormat(false); }, true);
  canvas.addEventListener("keydown", (event) => { if (event.key === "Escape") { showFormat(false); format.focus(); } });

  // ---------- the Inspector's sections fold ----------

  const FOLDS = "video-studio-folds", folds = remembered(FOLDS), OPEN = /^(Clip|Camera|Transform|Text$|Audio \/ Time|Shape layer|Template|Composition|Adjustment)/;
  const nameOf = (heading) => heading.firstChild.textContent.replace(/ — .*/, "").trim();
  function fold(heading, on) {
    heading.ariaExpanded = String(on);
    folds[nameOf(heading)] = on;
    remember(FOLDS, folds);
  }
  const dress = new MutationObserver(() => { // the Inspector and the color panel write themselves anew after every edit
    for (const heading of els.inspector.querySelectorAll(".insp-section > h3:not([aria-expanded])")) Object.assign(heading, { tabIndex: 0, role: "button", ariaExpanded: String(folds[nameOf(heading)] ?? OPEN.test(nameOf(heading))) });
    for (const field of document.querySelectorAll(".panel.inspector .insp-row > :is(input, select):not([aria-label], [title], [id])")) field.ariaLabel = field.parentElement.querySelector("label")?.textContent.trim() || null;
  });
  for (const panel of [els.inspector, document.getElementById("colorPage")]) dress.observe(panel, { childList: true, subtree: true });
  const folding = (event) => {
    const heading = wide() && !event.target.closest("button, input, select, label") && event.target.closest(".insp-section > h3");
    if (heading) fold(heading, heading.ariaExpanded !== "true");
    return heading;
  };
  els.inspector.addEventListener("click", folding);
  els.inspector.addEventListener("keydown", (event) => { if (["Enter", " "].includes(event.key) && event.target.matches("h3") && folding(event)) { event.preventDefault(); event.stopPropagation(); } });
  const cmdkFlash = window.cmdkFlash;
  window.cmdkFlash = (found) => { // search shows what it found
    const heading = found?.querySelector?.(":scope > h3[aria-expanded=false]");
    if (heading) fold(heading, true);
    cmdkFlash(found);
  };

  // Search also finds the pages, the tools that are on another page, the size of the video and the looks
  const { cmdkCollect } = window, AWAY = { edit: ["btnTitle", "btnSplit", "btnTransition"], media: ["btnImport", "btnNewFolder"] }, WORDS = { "Improve the selected clip": ["upscale", "enlarge", "interpolate"], Subtitles: ["captions"], "AI shot": ["generate", "text to video"] };
  window.cmdkCollect = () => {
    const found = cmdkCollect();
    if (!wide()) return found;
    for (const item of found) { // what was found is on another page
      const { group, run } = item;
      if (group === "Clip") item.run = () => { if (page === "media") open("edit"); run(); showLane(getClip(state.selId)?.track); };
    }
    const tools = [...document.querySelectorAll("#studioPage .studio-part")].map((part) => ({
      label: part.querySelector("summary").textContent, group: "AI", hint: "AI page", keywords: ["ai", ...(WORDS[part.querySelector("summary").textContent] || []), ...[...part.querySelectorAll("button, label")].map(({ textContent }) => textContent)],
      run() { open("ai"); part.open = true; part.scrollIntoView({ block: "nearest" }); cmdkFlash(part); part.querySelector("textarea, select, input, button")?.focus(); },
    }));
    const looks = { label: "Looks", group: "Color", hint: "Color page", keywords: ["filter", "preset", "grade", "style", "sepia", "black and white"], run() { open("color"); setTimeout(() => document.querySelector("#colorPage .cp-looks select")?.focus()); } };
    const clip = getClip(state.selId), more = clip ? [
      ...(els.inspector.querySelector("#studioCurve") ? [{ label: "Speed curve", group: "Clip", hint: "Inspector", keywords: ["speed up", "slow down", "ramp"], run() { open("edit"); setSideTab("inspector"); const field = els.inspector.querySelector("#studioCurve"); cmdkFlash(field?.closest(".insp-row")); field?.focus(); } }] : []),
      ...(Studio.openWorkflow && getMedia(clip.mediaId) ? [{ label: "Open its workflow in ComfyUI", group: "Clip", hint: "The selected clip", keywords: ["nodes", "graph"], run: () => Studio.openWorkflow(getMedia(clip.mediaId)) }] : []),
    ] : [];
    const pages = NAMES.map((name) => ({ label: PAGES[name].label, group: "Page", hint: PAGES[name].hint, keywords: ["page", "open"], run: () => open(name) }));
    const away = Object.entries(AWAY).flatMap(([name, ids]) => ids.filter((id) => !found.some(({ key }) => key === `a:${id}`)).map((id) => {
      const button = document.getElementById(id);
      return { label: button.textContent.replace(/^\W+/, ""), group: "Action", hint: `${PAGES[name].label} page`, keywords: [button.title], run() { open(name); button.click(); } };
    }));
    const size = [...canvas.querySelectorAll(".canvas-label")].map(({ textContent, control }) => ({
      label: textContent, group: "Action", hint: "Edit page", keywords: ["canvas", "resolution", "format", "aspect", "fps", "frame rate"],
      run() { open("edit"); showFormat(true); control.focus(); },
    }));
    return [...pages, ...more, ...found.filter(({ key = "" }) => !key.startsWith("Panel|wsSwitch|")), ...away, ...size, ...tools, looks]; // FableCut's own switch is hidden, the pages took its place
  };

  const { findSilences } = window;
  window.findSilences = async (...args) => { // the buttons that cut them are in the Inspector
    await findSilences(...args);
    if (!wide() || !["edit", "audio"].includes(page)) return;
    window.setSideTab("inspector");
    const section = els.inspector.querySelector("[data-sil-find]")?.closest(".insp-section");
    if (!section) return;
    fold(section.querySelector("h3"), true);
    section.scrollIntoView({ block: "nearest" });
  };

  // ---------- start: once the project is on the page ----------

  const start = els.binEmpty.querySelector(".hint");
  start.replaceWith(make("div", { className: "bin-start" }, make("p", { textContent: "No clips yet? Describe a video and the AI makes one." }),
    make("button", { type: "button", className: "btn", textContent: "Make a video with AI", onclick() { if (wide()) open("ai"); else window.setSideTab("studio"); Studio.newVideo(); document.querySelector("#studioPage textarea").focus(); } })));

  const initSequencesUi = window.initSequencesUi;
  window.initSequencesUi = () => {
    initSequencesUi();
    const asked = location.hash.slice(1);
    open(NAMES.includes(asked) ? asked : "edit");
    if (!project.clips.length && !project.media.length) Studio.newVideo();
    if (!wide()) window.setSideTab("studio");
  };
  Studio.release();
})();
