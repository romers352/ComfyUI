// Loaded after repairs.js. The pool: everything ComfyUI has made, and its folder with assets, beside the files of this edit.
// The files stay where they are. One becomes part of the edit (project.media) when a clip uses it, so an edit does not grow with the pool.
"use strict";

(() => {
  const make = (tag, props, ...children) => { const node = Object.assign(document.createElement(tag), props); node.append(...children); return node; };
  const PLACES = {
    generated: { root: "output", empty: "Nothing yet. Every video, picture and sound that ComfyUI makes appears here by itself." },
    assets: { root: "input", empty: "Nothing yet. What you import here or load into ComfyUI appears in this folder." },
  };
  const KINDS = { "": "All files", video: "Videos", image: "Pictures", audio: "Sounds", unused: "Not used yet" };
  const MEDIA = "/api/video_studio/media/", STEP = 120;
  const smallOf = (src, changed) => src.replace(MEDIA, "/api/video_studio/small/") + (changed ? `?v=${changed}` : "");
  const looked = runtime.looked = new Map(); // files that were looked at but are in no clip; getMedia finds them too
  const cards = new Map(), facts = new Map(); // by state of a file: what is on the page, and what the server knows about it
  const stateOf = (file) => `${file.src}|${file.changed}`;
  let files = [], left = {}, answer = "", loading = null, problem = "", dragging = false, folder = "", shown = [], placed = 0;

  // ---------- a file of the pool and the edit ----------

  function mediaOf(file) {
    let media = [...project.media, ...looked.values()].find(({ src }) => src === file.src);
    if (!media) looked.set((media = { id: `m_${uid()}`, name: file.name, kind: file.kind, src: file.src, folderId: null }).id, media);
    if (looked.has(media.id)) Object.assign(media, facts.get(stateOf(file)));
    return media;
  }
  function join(media) {
    if (!looked.delete(media.id)) return;
    if (!project.media.some(({ id }) => id === media.id)) project.media.push(media); // Undo can have brought it back
    window.renderBin();
    probeMissingMeta(); // its picture and its sound wave
  }
  const { scheduleSave, renderBin, mediaForLibraryItem, addLibraryItem, fetchLibrary, renderLibrary, grabThumb } = window;
  let marking = 0;
  window.scheduleSave = () => { // after every change, however it was made
    if (looked.size) for (const clip of [project, ...(project.comps || [])].flatMap(({ clips }) => clips)) {
      const media = looked.get(clip.mediaId), same = media && project.media.find(({ id, src }) => src === media.src && id !== media.id);
      if (same) clip.mediaId = same.id; // the file is in the edit already, under another id
      else if (media) join(media);
    }
    scheduleSave();
    clearTimeout(marking);
    marking = setTimeout(() => (kinds.value === "unused" && !dragging ? draw() : mark()), 200);
  };
  window.renderBin = () => { renderBin(); mark(); };
  window.mediaForLibraryItem = (item) => {
    const known = [...looked.values()].find(({ src }) => src === item.src);
    if (known) join(known);
    return mediaForLibraryItem(item);
  };
  window.addLibraryItem = async (item, ...place) => { // a drop on the timeline
    const known = [...looked.values()].find(({ src }) => src === item.src);
    try {
      if (known) await ready(known);
    } catch {
      return toast(`${item.name} cannot be read`);
    }
    return addLibraryItem(item, ...place);
  };
  window.grabThumb = async (media) => { // the server's small picture; the editor loaded the whole video for it
    if (!media.src?.startsWith(MEDIA)) return grabThumb(media);
    const aux = runtime.mediaAux.get(media.id) || {}, thumb = smallOf(media.src);
    if (aux.thumb === thumb) return;
    runtime.mediaAux.set(media.id, { ...aux, thumb });
    scheduleThumbRender();
  };

  async function ready(file) { // its length is needed to show it and to add it
    const media = mediaOf(file);
    if (media.duration == null && media.kind !== "image") await loadMediaMetadata(media);
    return media;
  }
  let asked = null; // the file that was clicked last: one that loads slowly does not come up after it
  async function preview(file) {
    asked = file;
    try {
      const media = await ready(file);
      if (asked !== file) return;
      if (state.source.mediaId === media.id && !state.source.fromClipId) setMonitorMode("source"); else loadSourceFromMedia(media);
      mark();
    } catch {
      toast(`${file.name} cannot be read`);
    }
  }
  async function add(file) {
    try {
      const media = await ready(file);
      Studio.tellAdded();
      window.addClipFromMedia(media);
    } catch {
      toast(`${file.name} cannot be read`);
    }
  }

  // ---------- a card ----------

  function menu(file, x, y) {
    const item = (label, run) => make("button", { type: "button", className: "ctx-item", onclick() { hideTrackCtxMenu(); run(); } }, make("span", { textContent: label }));
    const list = make("div", { className: "ctx-menu" }, item("Preview", () => preview(file)), item("Add to the timeline", () => add(file)), ...(Studio.poolActions || []).filter(({ fits }) => fits(file)).map(({ label, run }) => item(label, () => run(file))),
      item("Download", () => make("a", { href: file.src, download: file.name }).click()));
    showPopover(list, x, y);
    list.firstChild.focus();
  }
  function card(file) {
    const known = cards.get(stateOf(file));
    if (known) return known;
    const picture = make("div", { className: "bin-thumb pool-thumb", tabIndex: 0, role: "button", ariaLabel: `Show ${file.name}` }), note = make("div", { className: "bin-sub" });
    const kind = make("span", { innerHTML: mediaKindIcon(file.kind, "video") });
    if (file.kind === "audio") picture.append(kind);
    else picture.append(make("img", { loading: "lazy", alt: "", draggable: false, onerror() { this.replaceWith(kind); }, src: file.kind === "svg" ? file.src : smallOf(file.src, file.changed) }));
    const more = make("button", { type: "button", className: "btn tiny pool-more", textContent: "⋯", title: "More", ariaLabel: `More for ${file.name}`, onclick() { const box = more.getBoundingClientRect(); menu(file, box.left, box.bottom + 4); } });
    const node = make("div", { className: "bin-item lib-item pool-item", draggable: true, title: `${file.folder}/${file.name}` }, picture,
      make("div", { className: "bin-meta" }, make("div", { className: "bin-name", textContent: file.name }), note), more,
      make("button", { type: "button", className: "btn tiny bin-add", textContent: "＋", title: "Add to the timeline", ariaLabel: `Add ${file.name} to the timeline`, onclick: () => add(file) }));
    Object.assign(node, { file, note });
    node.addEventListener("click", ({ target }) => { if (!target.closest("button")) preview(file); });
    picture.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); event.stopPropagation(); preview(file); } });
    node.addEventListener("contextmenu", (event) => { event.preventDefault(); menu(file, event.clientX, event.clientY); });
    node.addEventListener("dragstart", (event) => {
      dragging = true;
      event.dataTransfer.setData("text/fablecut-media", mediaOf(file).id);
      event.dataTransfer.effectAllowed = "copy";
    });
    node.addEventListener("dragend", () => { dragging = false; draw(); }); // what came in meanwhile
    if (file.kind === "video") scrub(picture, file);
    seen.observe(node);
    cards.set(stateOf(file), node);
    return node;
  }
  function scrub(picture, { src }) { // the pointer runs through the video, once it rests on it for a moment
    let film = null, wait = 0, at = 0;
    const show = () => { if (film?.duration && !film.seeking) film.currentTime = at * film.duration; };
    picture.addEventListener("pointermove", ({ pointerType, offsetX }) => {
      if (pointerType !== "mouse") return;
      at = Math.min(0.99, Math.max(0, offsetX / picture.offsetWidth));
      if (film) return show();
      wait ||= setTimeout(() => {
        film = make("video", { src, muted: true, preload: "auto", onloadedmetadata: show, onseeked: () => film?.classList.add("on") });
        picture.append(film);
      }, 200);
    });
    picture.addEventListener("pointerleave", () => {
      clearTimeout(wait);
      if (film) { film.removeAttribute("src"); film.load(); film.remove(); }
      film = null;
      wait = 0;
    });
  }

  // Length and size are asked for when a card comes into view, many at once
  let asking = [], soon = 0;
  const seen = new IntersectionObserver((entries) => {
    for (const { isIntersecting, target } of entries) {
      if (!isIntersecting) continue;
      if (target === rest) { grow(); continue; }
      seen.unobserve(target);
      asking.push(target);
    }
    if (asking.length) soon ||= setTimeout(describe, 60);
  });
  async function describe() {
    const batch = asking;
    asking = [];
    soon = 0;
    const { info } = await Studio.post("media_info", { srcs: batch.map(({ file }) => file.src) }).catch(() => ({ info: {} }));
    for (const node of batch) {
      const { size, ...known } = info[node.file.src] || {};
      facts.set(stateOf(node.file), known);
      node.note.textContent = [known.duration && MediaLib.fmtDur(known.duration), known.width && `${known.width}×${known.height}`].filter(Boolean).join(" · ") || new Date(node.file.changed).toLocaleTimeString("en", { hour: "2-digit", minute: "2-digit", hour12: false });
    }
  }
  function mark() { // which files this edit uses, and which one is in the monitor
    els.binTabs.querySelector('[data-tab="project"] small').textContent = project.media.length;
    if (!PLACES[state.binTab]) return;
    const times = MediaLib.usageCounts(usageDoc()), used = new Map(project.media.map(({ id, src }) => [src, times.get(id) || 0])), open = getMedia(state.source.mediaId)?.src;
    for (const node of els.libList.querySelectorAll(".pool-item")) {
      node.classList.toggle("selected", node.file.src === open);
      node.classList.toggle("used", used.get(node.file.src) > 0);
    }
  }

  // ---------- the list ----------

  const search = make("input", { type: "search", className: "bin-search", placeholder: "Search by name", ariaLabel: "Search by name", spellcheck: false, autocomplete: "off", oninput: () => draw(true) });
  const kinds = make("select", { ariaLabel: "Show", onchange: () => draw(true) }, ...Object.entries(KINDS).map(([value, textContent]) => make("option", { value, textContent })));
  const folders = make("nav", { className: "pool-folders", ariaLabel: "Folders" }), tools = make("div", { className: "pool-tools" }, search, kinds, folders);
  const rest = make("div", { className: "pool-rest" }), says = make("p", { className: "pool-says", role: "status" });
  els.libList.before(tools);

  const day = (time) => {
    const date = new Date(time), ago = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(time).setHours(0, 0, 0, 0)) / 86400000);
    return ago === 0 ? "Today" : ago === 1 ? "Yesterday" : date.toLocaleDateString("en", { day: "numeric", month: "long", ...(date.getFullYear() !== new Date().getFullYear() && { year: "numeric" }) });
  };
  const days = new Map(), older = make("p", { className: "pool-says" });
  function grow(count = placed + STEP) { // thousands of files are put on the page part by part, while the list is scrolled
    const want = [says], list = els.libList;
    placed = Math.min(shown.length, count);
    let last = null;
    for (const file of shown.slice(0, placed)) {
      const date = new Date(file.changed).setHours(0, 0, 0, 0), name = date !== last && day(file.changed);
      last = date;
      if (name && !days.has(name)) days.set(name, make("h3", { className: "pool-day", textContent: name }));
      if (name) want.push(days.get(name));
      want.push(card(file));
    }
    want.push(rest, older);
    // Only what is new or gone is touched, because a list of thousands takes seconds to be put on the page again
    const keep = new Set(want);
    for (const node of [...list.children]) if (!keep.has(node)) node.remove();
    let at = list.firstElementChild;
    for (const node of want) if (node === at) at = at.nextElementSibling; else list.insertBefore(node, at);
    rest.hidden = placed >= shown.length;
    seen.unobserve(rest);
    if (!rest.hidden) seen.observe(rest);
    mark();
  }
  function draw(fresh = false) {
    const place = PLACES[state.binTab], list = els.libList;
    list.classList.toggle("pool", !!place);
    tools.hidden = !place;
    if (!place) return;
    const here = files.filter((file) => file.folder === place.root || file.folder.startsWith(`${place.root}/`)), count = new Map();
    for (const file of here) count.set(file.folder, (count.get(file.folder) || 0) + 1);
    if (!count.has(folder)) folder = "";
    folders.hidden = count.size < 2;
    folders.replaceChildren(...[["", here.length], ...[...count].sort(([a], [b]) => a.localeCompare(b))].map(([path, number]) => make("button", {
      type: "button", ariaPressed: String(path === folder), title: path || "Files of all folders", onclick() { folder = path; draw(true); folders.querySelector("[aria-pressed=true]").focus(); },
    }, path ? path.slice(place.root.length + 1) || "Main folder" : "All", make("small", { textContent: number }))));
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean), times = MediaLib.usageCounts(usageDoc()), used = new Set(project.media.filter(({ id }) => times.get(id)).map(({ src }) => src));
    shown = here.filter((file) => (!folder || file.folder === folder) && (!kinds.value || (kinds.value === "unused" ? !used.has(file.src) : (file.kind === "svg" ? "image" : file.kind) === kinds.value)) && words.every((word) => file.name.toLowerCase().includes(word)));
    const top = fresh ? 0 : list.scrollTop, focus = document.activeElement?.closest(".pool-item"), nth = [...list.querySelectorAll(".pool-item")].indexOf(focus);
    says.textContent = problem || (!answer ? "Looking for your files…" : !here.length ? place.empty : !shown.length ? "No file like this here." : "");
    says.hidden = !says.textContent;
    older.textContent = left[place.root] ? `${left[place.root]} older files are not listed.` : "";
    older.hidden = !older.textContent;
    grow(fresh ? STEP : Math.max(STEP, placed));
    list.scrollTop = top;
    if (focus && !focus.isConnected) (list.querySelectorAll(".pool-thumb")[nth] || search).focus({ preventScroll: true }); // the one that took its place
  }

  const load = () => (loading ||= (async () => {
    try {
      const response = await Studio.reach("files", { cache: "no-store" }), text = await response.text();
      if (!response.ok) throw new Error(`The server answered ${response.status}`);
      const again = !!problem;
      problem = "";
      if (text === answer) return again;
      ({ files, more: left } = JSON.parse(answer = text));
      const now = new Set(files.map(stateOf));
      for (const key of cards.keys()) if (!now.has(key)) { seen.unobserve(cards.get(key)); cards.delete(key); }
      for (const [tab, { root }] of Object.entries(PLACES)) els.binTabs.querySelector(`[data-tab="${tab}"] small`).textContent = files.filter((file) => file.folder.split("/")[0] === root).length;
      return true;
    } catch (error) {
      problem = `The files could not be listed: ${error.message}`;
      return true;
    } finally {
      loading = null;
    }
  })());
  Studio.refreshPool = async () => { if ((await load()) && !dragging) draw(); };

  // The two places are tabs of the bin, beside the files of this edit and FableCut's library
  window.fetchLibrary = (dir) => (PLACES[dir] ? load() : fetchLibrary(dir));
  window.renderLibrary = () => { if (PLACES[state.binTab]) { if (!dragging) draw(); } else renderLibrary(); };
  const { setBinTab } = window;
  Studio.place = "generated";
  window.setBinTab = (tab) => {
    const moved = tab !== state.binTab;
    if (PLACES[tab] || tab === "project") Studio.place = tab;
    setBinTab(tab);
    if (moved) { folder = ""; draw(true); } // what is known already is there at once
  };
  setInterval(() => { if (!document.hidden && PLACES[state.binTab]) Studio.refreshPool(); }, 10000);
  window.addEventListener("focus", () => Studio.refreshPool());
  window.setBinTab("generated");
})();
