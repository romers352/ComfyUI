// Loaded after the editor. Adds the Assistant panel and connects the editor to Video Studio.
// The editor's own names (project, state, els, toast...) are shared by all scripts of this page.
"use strict";

(() => {
  const el = (tag, props = {}, ...children) => {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (key in node) node[key] = value;
      else node.setAttribute(key, value);
    }
    node.append(...children.filter((child) => child !== null && child !== undefined && child !== false));
    return node;
  };
  const page = document.getElementById("studioPage");

  // ---------- name, saving, closing ----------

  const name = document.getElementById("studioName"), saved = document.getElementById("studioSaved");
  name.addEventListener("change", () => {
    project.name = name.value.trim() || "Untitled Project";
    if (state.compCtx) state.compCtx.root.name = project.name;
    syncCompCrumb();
    scheduleSave();
  });
  name.addEventListener("keydown", ({ key }) => { // the next keys are for the editor again
    if (key === "Escape") name.value = project.name;
    if (key === "Enter" || key === "Escape") name.blur();
  });
  // the editor writes the project name here whenever it changes
  new MutationObserver(() => { if (document.activeElement !== name) name.value = project.name; }).observe(els.projectName, { childList: true, characterData: true, subtree: true });

  let retry = 0;
  Studio.onSaved = (ok) => {
    clearTimeout(retry);
    saved.textContent = ok ? "Saved" : "Not saved. Trying again…";
    saved.classList.toggle("bad", !ok);
    if (!ok) retry = setTimeout(flushSave, 5000);
  };

  const unsaved = () => runtime.saveTimer || runtime.saveFailed || runtime.saveLine;
  const drawing = () => plans.some(({ list }) => list?.classList.contains("busy")); // the shots of a planned video
  const working = () => !!jobs.querySelector("button") || drawing(); // a download has no Stop button: it goes on without this page
  let gone = false, leaving = false; // the project could not be opened; its owner has agreed to go
  window.addEventListener("beforeunload", (event) => { if (!leaving && (unsaved() || exportBusy() || working())) event.preventDefault(); });
  const close = document.getElementById("studioClose");
  close.hidden = window.parent === window;
  async function mayLeave() {
    if (exportBusy() && !confirm("The export is still running. Leave this edit and stop it?")) return false;
    if (working() && !confirm("The AI is still working. Leave this edit and lose its result?")) return false;
    for (const { list } of plans) list?.stop();
    return gone || (await flushSave()) || confirm("Your last change could not be saved. Leave anyway and lose it?");
  }
  close.addEventListener("click", async () => {
    if (await mayLeave()) window.parent.postMessage({ type: "video_studio.close" }, location.origin);
  });

  // The workflow that a file was made with, on ComfyUI's canvas: the page around this one opens it
  Studio.openWorkflow = window.parent === window ? null : async (file) => {
    const { src, name: title } = getMedia(file.reversed?.of) || file; // a copy that runs backwards has none
    try {
      const found = await Studio.post("workflow", { src });
      if (await mayLeave()) window.parent.postMessage({ type: "video_studio.workflow", name: title, ...found }, location.origin);
    } catch ({ message }) {
      toast(message);
    }
  };

  const edits = document.getElementById("studioEdits");
  async function openEdit(find) {
    if (!(await mayLeave())) return;
    try {
      const id = await find();
      leaving = true;
      location.search = `?project=${encodeURIComponent(id)}`;
    } catch (error) {
      toast(error.message);
    }
  }
  edits.addEventListener("click", async () => {
    const others = (await Studio.json("projects").catch((error) => { toast(error.message); return []; })).filter(({ id }) => id !== Studio.key);
    const item = (label, note, find) => el("button", { type: "button", className: "ctx-item", onclick() { hideTrackCtxMenu(); openEdit(find); } }, el("span", {}, label), note && el("small", {}, note));
    const menu = el("div", { className: "ctx-menu studio-edits" }, item("New edit", "", async () => (await Studio.post("projects", { width: project.width, height: project.height, fps: projectFps() })).id), others.length > 0 && el("div", { className: "ctx-sep" }),
      ...others.map(({ id, name: title, clips, changed }) => item(title, `${clips} clip${clips === 1 ? "" : "s"} · ${new Date(changed * 1000).toLocaleDateString("en", { day: "numeric", month: "short" })}`, async () => id)));
    const box = edits.getBoundingClientRect();
    showPopover(menu, box.left, box.bottom + 4);
    menu.firstChild.focus();
  });

  // ---------- the Assistant panel ----------

  const setSideTab = window.setSideTab;
  window.setSideTab = (tab) => {
    setSideTab(tab);
    page.classList.toggle("hidden", tab !== "studio");
    if (tab === "studio") els.inspector.classList.add("hidden");
  };
  const showStudio = () => els.sideTabs.querySelector('[data-side="studio"]').click(); // in a narrow window this also opens its sheet

  // ---------- export: always made by ComfyUI, from pictures drawn here ----------

  window.pickMime = () => ""; // no recording inside the browser
  window.populateExportProfileSelect = () => {
    const chosen = els.exportProfileSel.value.slice(2) || getSetting("encodeProfile");
    els.exportProfileSel.replaceChildren(...Object.entries(encodeProfiles.profiles).map(([id, { label }]) => el("option", { value: `p:${id}` }, label)));
    els.exportProfileSel.value = `p:${encodeProfiles.profiles[chosen] ? chosen : encodeProfiles.default}`;
    window.syncExportChoiceUi("browser");
  };
  const syncExportName = window.syncExportName;
  window.syncExportName = () => {
    syncExportName();
    const note = document.getElementById("exportNameNote");
    note.textContent = note.textContent.replace(/exports\/(.*)\.\w+ · .*/, "output/video_studio/$1_00001_.mp4 · the number goes up with every export");
  };
  const watchdog = window.exportWatchdog;
  window.exportWatchdog = (seconds, onStall, options) => (Studio.watch = watchdog(seconds, onStall, { ...options, minMs: 300000 }));

  const postFrames = window.postFrames, sent = { id: "", number: 0 };
  window.postFrames = async (url, body, signal) => {
    const id = new URL(url, location.href).searchParams.get("id");
    if (sent.id !== id) Object.assign(sent, { id, number: 0 });
    const number = sent.number++;
    for (let left = 120; ; left--) { // four minutes: the pictures of a long export should survive a lost connection
      try {
        // numbered, so a part that arrives twice is only used once
        return await postFrames(`/api/video_studio/export/pictures?id=${id}&number=${number}`, body, signal);
      } catch (error) {
        if (error.message !== "frame upload failed" || !left) throw error;
        await Studio.pause(2000);
      }
    }
  };

  // Colab cannot show a download that starts by itself, so the finished file is offered in the tab instead
  const click = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function () {
    if (!this.pathname.startsWith("/api/video_studio/media/output/")) click.call(this);
  };
  const exportsList = el("div", { className: "studio-exports" }), MADE = `video-studio-exports-${Studio.key}`;
  const finished = () => { try { return JSON.parse(localStorage.getItem(MADE)) || []; } catch { return []; } };
  const showFinished = ({ file, src }) => exportsList.prepend(el("div", { className: "studio-done" },
    el("p", {}, `${file} is in ComfyUI's folder output/video_studio.`),
    el("video", { src, controls: true, preload: "metadata" }),
    el("a", { className: "btn tiny", href: src, download: file }, "Download")));
  if (finished().length) { // from earlier visits, if the file is still there
    Studio.json("media").then((found) => finished().filter(({ src }) => found.some((other) => other.src === src)).forEach(showFinished)).catch(() => {});
  }
  Studio.onExported = (file, src) => {
    showFinished({ file, src });
    try { localStorage.setItem(MADE, JSON.stringify([...finished(), { file, src }].slice(-10))); } catch { /* it is only for the next visit */ }
    showStudio();
    Studio.refreshPool();
    window.parent.postMessage({ type: "video_studio.exported", file, src }, location.origin);
  };

  window.appendOnlineSearch = () => {}; // the page asks no other server, so a search there finds nothing

  // ---------- changing the project ----------

  const current = () => JSON.parse(projectText());

  // A result waits here until it can be put in: not during an export, while the user drags or types,
  // or while another sequence or a composition is open than the one the work was started in
  const sequence = () => SeqLib.activeId(seqRoot());
  async function ready(task) {
    for (;;) {
      await atHome(task, "Finished", "it is added");
      if (!exportBusy() && !state.gesture && !handsOn()) return;
      if (exportBusy()) task?.show("Finished. It is added after the export");
      await Studio.pause(200);
    }
  }
  // Every step of a job also reads the sequence that the job was started in
  async function atHome(task, how = "Waiting", then = "it goes on") {
    const where = task?.where ?? sequence();
    for (;;) {
      task?.signal.throwIfAborted();
      if (!SeqLib.find(seqRoot(), where)) throw new Error("The sequence it was made for is gone. What is finished is in the list Generated.");
      if (!state.compCtx && sequence() === where) return;
      task?.show(`${how}. ${sequence() === where ? "Close the composition" : "Open the sequence it is for"}, and ${then}`);
      await Studio.pause(200);
    }
  }

  // Every change goes through here: it is made on a copy, and becomes one undo step
  async function change(edit, task = null) {
    await ready(task);
    const field = fieldInUse(); // redrawing the Inspector must not take the cursor away: the next letter would be a shortcut
    closeStylePicker();
    commitField();
    const doc = current(), done = edit(doc) || doc, before = undoSnapshot(), selected = [...state.selIds], main = state.selId;
    applyProject(done);
    pushUndo(before);
    setSelection(selected.filter(getClip), getClip(main) ? main : undefined); // the Inspector goes on showing the same clip
    renderBin();
    window.renderInspector(); // with what the add-on puts into it
    field?.();
    scheduleSave();
    probeMissingMeta(); // pictures and waveforms of files that are new here
  }

  // ---------- messages, downloads and jobs ----------

  // Whether the keyboard is at work in here. After a click with the mouse the editor lets go of the focus on purpose (focus.js)
  const keyed = (node) => node.contains(document.activeElement) && !FableCutFocus.spaceShouldPlay(document.activeElement);
  // Before a dialog of the browser: when that closes, a control that was clicked with the mouse would count as reached with the keyboard
  const letGo = (node) => { if (node.contains(document.activeElement) && !keyed(node)) document.activeElement.blur(); };
  const log = el("div", { className: "studio-log", role: "log", "aria-label": "Messages" });
  const clear = el("button", { type: "button", className: "btn tiny", hidden: true, onclick() {
    const next = keyed(clear) && [...messages.parentElement.querySelectorAll("button, summary, input, select, textarea")].find((item) => !item.disabled && item.checkVisibility() && item.compareDocumentPosition(clear) & Node.DOCUMENT_POSITION_PRECEDING);
    log.replaceChildren();
    clear.hidden = true;
    if (next) next.focus();
  } }, "Clear messages");
  const jobs = el("div", { className: "studio-jobs" });
  const offline = el("p", { className: "studio-message bad", role: "status" });
  Studio.onOffline = (lost) => { const text = lost ? "The connection to ComfyUI is lost. Trying again…" : ""; if (offline.textContent !== text) offline.textContent = text; };
  // Above the Assistant and the Transcript, so that what goes on is in view wherever it was started
  const messages = el("div", { className: "studio-messages" }, offline, jobs, log, clear);
  els.inspector.before(messages);
  let config = { qualities: {}, voices: [], max_seconds: 120 };

  function say(text, bad = false, ...extra) {
    if (!log.offsetParent) toast(text); // the messages are on another page
    log.prepend(el("div", { className: `studio-message${bad ? " bad" : ""}` }, el("p", {}, text), ...extra));
    while (log.children.length > 30) log.lastChild.remove();
    clear.hidden = false;
    messages.scrollTop = 0;
  }

  function complain(error) {
    if (!error.needs) return say(error.message, true);
    const button = el("button", { type: "button", className: "btn tiny primary", async onclick() {
      if (button.ariaDisabled === "true") return; // it keeps the keyboard
      button.ariaDisabled = "true";
      await download(error.needs);
      button.ariaDisabled = "false"; // it may have failed
    } }, `Download from Hugging Face${error.size && ` (${error.size})`}`);
    say(error.message, true, button, el("details", {}, el("summary", {}, "Files"), el("p", {}, error.missing.join(", "))));
  }

  // There is one download at a time, and one line for it. Without `wanted` it was started before this page was loaded, and nobody knows for which files
  let following = null;
  async function download(wanted) {
    try {
      if (wanted) await Studio.post("download", wanted);
    } catch (error) {
      return complain(error);
    }
    following ||= job("Downloading models", async (task) => {
      for (;;) {
        await Studio.pause(2000);
        const { files, download: { running, message, error } } = await Studio.post("models", wanted || {});
        task.show(message);
        if (error) throw new Error(error);
        if (!running) return say((wanted ? files.every((file) => file.installed) : message) ? "The download is complete. Start your request again." : "Some files are still missing. Start the download again."); // no message: ComfyUI was started again
      }
    }, false).finally(() => { following = null; });
    return following;
  }

  // Long work with a line that shows it is alive, and a way to stop it
  async function job(label, work, canStop = true, onTimeline = canStop) {
    if (onTimeline && state.compCtx) return say("Close the composition first. The AI works on the main timeline.", true);
    // only the text is read aloud, not the clock
    const text = el("span", { role: "status" }), clock = el("span", { className: "studio-clock", ariaHidden: "true" }), began = Date.now();
    const stop = new AbortController(), stopped = new Promise((_, fail) => stop.signal.addEventListener("abort", () => fail(stop.signal.reason)));
    const task = { signal: stop.signal, where: sequence(), show(message) { if (text.textContent !== (message || label)) text.textContent = message || label; } };
    const row = el("div", { className: "studio-job" }, text, clock, canStop && el("button", { type: "button", className: "btn tiny", "aria-label": `Stop: ${label}`, onclick: () => stop.abort() }, "Stop"));
    const timer = setInterval(() => { clock.textContent = `${Math.floor((Date.now() - began) / 1000)} s`; }, 1000);
    jobs.append(row);
    task.show(label);
    try {
      return await Promise.race([work(task), stopped]);
    } catch (error) {
      if (stop.signal.aborted) say(`Stopped: ${label}`);
      else complain(error);
    } finally {
      clearInterval(timer);
      const had = keyed(row);
      row.remove();
      if (had) clear.focus(); // next to what is said about it
    }
  }

  const { transcribeFromTab } = window;
  window.transcribeFromTab = () => job("Writing down what is said", transcribeFromTab, false); // it has its own Cancel on the Transcript tab

  // Run a workflow in ComfyUI's queue and return what its nodes report
  async function run(workflow, task) {
    task.signal.throwIfAborted();
    const id = Studio.uuid();
    // stopped here means stopped in ComfyUI too, also when the editor is closed right after it
    const cancel = () => Studio.reach(`/api/jobs/${id}/cancel`, { method: "POST", patient: true, keepalive: true }).catch(() => {});
    task.signal.addEventListener("abort", cancel);
    try {
      await Studio.queue(workflow, id);
      if (task.signal.aborted) cancel(); // the first request can have been there before the work
      for (;;) {
        await Studio.pause(1000);
        task.signal.throwIfAborted();
        const found = await Studio.json(`/api/jobs/${id}`, { patient: true, signal: task.signal });
        if (found.status === "failed") throw new Error(`That did not work: ${found.execution_error?.exception_message || "see the ComfyUI log."}`);
        if (found.status === "cancelled") throw new Error("This was stopped in ComfyUI.");
        if (found.status === "completed") return Object.assign({}, ...Object.values(found.outputs));
      }
    } finally {
      task.signal.removeEventListener("abort", cancel);
      Studio.refreshPool();
    }
  }

  async function make(kind, options, task) {
    const { workflow } = await Studio.post("task", { kind, ...options }), output = await run(workflow, task);
    const found = output.video_studio_media || output.video_studio_words || (await Studio.post("media_item", { name: output.text?.[0] })).video_studio_media;
    return JSON.parse(found[0]);
  }

  // ---------- the AI jobs ----------

  const used = (clip) => ({ src: getMedia(clip.mediaId).src, in: clip.in, seconds: mediaTimeAt(clip, StudioOps.end(clip)) - clip.in });
  const clipOf = (id) => {
    const clip = getClip(id);
    if (!clip) throw new Error("This clip is gone");
    if (!clip.mediaId) throw new Error("This works with video clips only");
    for (const part of StudioOps.withSound(project, clip)) checkLock(part);
    return clip;
  };
  function checkLock(clip) { // before the work starts, not after it
    if (clip && StudioOps.isLocked(current(), clip)) throw new Error("This lane is locked. Unlock it first");
  }
  // Tools on clips run one after another, so that the second one works on the result of the first
  let line = Promise.resolve();
  const inTurn = (work) => {
    const mine = line.then(work);
    line = mine.catch(() => {});
    return mine;
  };

  // Into the edit as it is now. What the user has locked meanwhile stays as it is
  const cleaned = (doc) => doc.clips.filter(({ mediaId }) => doc.media.some((item) => item.id === mediaId && item.derivedFrom)).length; // sounds with noise reduction
  const NOISE = "The noise reduction is off again. Choose it once more if you want it.";
  const putIn = (edit, task) => change((doc) => {
    try {
      const next = StudioOps.attempt(doc, edit);
      if (cleaned(next) < cleaned(doc)) say(NOISE);
      return next;
    } catch ({ message }) {
      throw new Error(message.includes("Generated") ? message : `${message[0].toUpperCase()}${message.slice(1)}. The result is in the list Generated.`);
    }
  }, task);
  // The same shot once or a few times. Each one is on the timeline as soon as it is ready, unless the user has changed the clip meanwhile. `add` puts the first one there, if there is no clip yet
  async function makeTakes(count, label, studio, seconds, task, id, add) {
    const { prompt: text, ...options } = studio;
    let was = id && StudioOps.shownNow(project, getClip(id)), waits = 0;
    for (let i = 1; i <= count; i++) {
      task.show(count > 1 ? `${label}: ${i} of ${count}` : label);
      const media = await make("shot", { text, ...options, seconds, width: project.width, height: project.height }, task);
      await putIn((doc) => {
        const clip = id ? StudioOps.replaceShot(doc, id, media, studio, was) : add(doc, media), { list, at } = clip.props.takes || {};
        id = clip.id;
        if (list && at < list.length - 1) waits++; else was = StudioOps.shownNow(doc, clip);
      }, task);
    }
    if (!waits) return count;
    say(`You changed the clip meanwhile, so it stays as it is. ${waits > 1 ? `${waits} new versions wait` : "The new version waits"} under Take in the Inspector.`);
    return 0;
  }

  const JOBS = {
    async new_shot({ prompt, after = null, at = null, seconds = 5, direct = {}, picture = "", takes = 1 }, task) {
      checkLock(StudioOps.shots(project)[0]);
      const quality = shotQuality.value, studio = { prompt, quality, direct, picture };
      return makeTakes(takes, "Making a shot", studio, seconds, task, null, (doc, media) => StudioOps.addShot(doc, media, { after: getClip(after) ? after : null, at, studio }));
    },
    async redo({ ids: [id], prompt, takes = 1, ...wanted }, task) {
      const clip = clipOf(id), { direct = {}, picture = "" } = { ...clip.props.studio, ...wanted }; // the assistant changes only the words
      const quality = [clip.props.studio?.quality, shotQuality.value].find((key) => config.qualities[key] && (!picture || config.qualities[key].picture)) || shotQuality.value;
      const seconds = Math.min(config.qualities[quality].longest, Math.max(1, clip.duration * (clip.props.speed || 1)));
      return makeTakes(takes, "Making the shot again", { prompt, quality, direct, picture }, seconds, task, id);
    },
    async improve({ ids, tool }, task) {
      const improveOne = (id) => inTurn(async () => {
        await atHome(task);
        const clip = clipOf(id), was = used(clip);
        if (clip.kind !== "video") throw new Error("This works with video clips only");
        task.show({ upscale: "Making the clip sharper", smooth: "Making the clip smoother", cutout: "Removing the background" }[tool]);
        const media = await make(tool, was, task);
        await putIn((doc) => { StudioOps.replaceShot(doc, id, media, null, was); }, task);
      });
      let done = 0;
      for (const { id, name } of ids.map((id) => ({ id, name: getClip(id)?.name }))) {
        try {
          await improveOne(id);
          done++;
        } catch (error) {
          task.signal.throwIfAborted();
          if (error.needs || ids.length === 1) throw error;
          say(`${name || "A clip"}: ${error.message}`, true); // the other clips can still be done
        }
      }
      return done;
    },
    reverse: ({ ids }, task) => inTurn(async () => {
      const copies = new Map();
      let noise = false;
      for (const id of ids) {
        await atHome(task);
        task.show();
        const clip = clipOf(id), sound = withLinked([clip]).find(({ kind }) => kind === "audio"), back = StudioOps.forwards(project, clip);
        checkLock(sound);
        if (back) { // back to its original: there is nothing to make
          const quiet = back.sound !== back.of; // it had noise reduction before it was turned, and has it again when that file is still there
          noise ||= !!sound && (quiet ? !getMedia(back.sound) : sound.mediaId !== clip.mediaId);
          continue;
        }
        const { src, in: from, seconds: long } = used(clip), seconds = Math.max(0.05, long), of = clip.mediaId, heard = sound?.mediaId ?? of; // after noise reduction the sound has a file of its own
        const copy = await Studio.runJob("reverse", { src, sound: getMedia(heard)?.src, in: from, seconds }, { signal: task.signal });
        copies.set(id, [{ ...copy, reversed: { of, sound: heard, in: from, seconds: copy.duration } }, seconds]);
      }
      await change((doc) => StudioOps.attempt(doc, (draft) => { for (const id of ids) StudioOps.reverse(draft, id, ...(copies.get(id) || [])); }), task);
      if (!noise) return 1;
      say(`${DONE.reverse} ${NOISE}`);
      return 0;
    }),
    async music({ prompt }, task) {
      task.show("Making music");
      const seconds = Math.min(240, Math.max(10, projectLength()));
      const media = await make("music", { text: prompt, seconds }, task);
      await change((doc) => {
        const speaks = doc.clips.some((clip) => clip.props.studio?.voice);
        StudioOps.addSound(doc, media, { duration: StudioOps.shots(doc).length ? projectLength() : null, name: "Music", props: { volume: speaks ? 0.25 : 0.8, studio: { music: prompt } }, fade: 1 });
      }, task);
    },
    async voice({ text, start }, task) {
      task.show("Making the voice");
      const media = await make("voice", { text, voice: voicePerson.value }, task);
      await change((doc) => {
        const clip = StudioOps.addSound(doc, media, { start, name: "Voice", props: { studio: { voice: text } } });
        // music steps back while somebody speaks
        for (const track of StudioOps.music(doc)) {
          if (track.start >= StudioOps.end(clip) || StudioOps.end(track) <= clip.start) continue;
          const spoken = doc.clips.filter((other) => other.props.studio?.voice && other.start < StudioOps.end(track) && StudioOps.end(other) > track.start).map((other) => [other.start, StudioOps.end(other)]).sort((a, b) => a[0] - b[0]);
          track.keyframes = { ...track.keyframes, duck: FableCutDucking.duckKeyframes(spoken, track, { amount: -12 }) };
        }
      }, task);
    },
    async subtitles(_, task) {
      const groups = transcriptGroups().filter(([clip]) => !clip.props.studio?.music && clip.name !== "Music");
      const spoken = groups.filter(([clip]) => clip.props.studio?.voice), songs = spoken.length ? StudioOps.music(project) : []; // a new song stays selected, and is not meant when there is a voice-over
      const chosen = groups.filter((group) => group.some((clip) => state.selIds.has(clip.id)) && !songs.includes(group[0]));
      const from = chosen.length ? chosen : spoken.length ? spoken : groups;
      if (!from.length) throw new Error("There is no clip with speech on the timeline");
      for (const src of new Set(from.map(([clip]) => getMedia(clip.mediaId).src))) {
        task.show("Listening to the words");
        if (!(await loadTranscript(src))) await transcribeFile(src, { model: subtitleModel.value, language: subtitleLanguage.value, task });
      }
      await ready(task);
      // the timeline may have changed while Whisper listened: use the clips as they are now
      const ids = new Set(from.flat().map((clip) => clip.id)), now = transcriptGroups().filter((group) => group.some((clip) => ids.has(clip.id)) && transcriptOf(getMedia(group[0].mediaId).src));
      const words = FableCutTranscribe.layout(now.map(([clip]) => ({ clip, words: transcriptOf(getMedia(clip.mediaId).src).words })));
      if (!words.length) throw new Error("I could not hear any words");
      const style = subtitleStyle.value, look = FableCutCaptions.metrics(style, project.width, project.height), field = fieldInUse();
      commitField();
      const cues = FableCutCaptions.cues(words, { chars: look.chars, lines: look.lines, words: look.words, maxDur: look.maxDur, fps: projectFps() }), stop = Math.max(...now.map(([clip]) => StudioOps.end(clip)));
      cues.at(-1).end = Math.min(cues.at(-1).end, stop); // it stayed a little longer than the last word, also behind the end of the film
      const middle = (clip) => clip.start + clip.duration / 2, over = (caption) => now.some(([clip]) => middle(caption) >= clip.start && middle(caption) < StudioOps.end(clip));
      placeCaptions(cues, style, "", (clip) => FableCutCaptions.isCaption(clip) && (!chosen.length || over(clip))); // those of the other clips stay
      field?.();
    },
    async cut_to_beat(_, task) {
      task.show("Cutting on the beat");
      const doc = current(), row = StudioOps.row(doc), music = StudioOps.music(doc).sort((a, b) => b.duration - a.duration)[0];
      if (!music) throw new Error("Add music first, then I can cut on its beat");
      checkLock(row[0]);
      const { lengths } = await Studio.runJob("cut_to_beat", {
        src: getMedia(music.mediaId).src, start: music.start - (row[0]?.start || 0), in: music.in, duration: music.duration, fps: project.fps || 30, // counted from the first shot
        lengths: row.map((clip) => clip.duration), overlaps: row.map((clip, i) => (i ? StudioOps.end(row[i - 1]) - clip.start : 0)),
      }, { signal: task.signal });
      await change((copy) => StudioOps.setLengths(copy, Object.fromEntries(row.map((clip, i) => [clip.id, lengths[i]]))), task);
    },
  };
  // Started with a button, a job also says that it is done and where the result is
  const DONE = {
    new_shot: "The new shot is on the timeline.", redo: "The shot is made again. The earlier one is still there: choose it under Take in the Inspector.", improve: "Done. The better version is in the place of the clip. Under Take in the Inspector you can go back.", reverse: "Done. The clip plays the other way round now.",
    music: "The music is on the timeline, under the shots.", voice: "The voice is on the timeline.", subtitles: "The subtitles are on the timeline.", cut_to_beat: "The shots change on the beat now.",
  };
  const start = (kind, label, options = {}) => job(label, async (task) => { if (await JOBS[kind](options, task) !== 0) say(DONE[kind]); });
  const projectLength = () => Math.max(0, ...StudioOps.row(project).map(StudioOps.end)) || 30;

  // The assistant's answer: quick edits together as one step, then the jobs that take time, in order
  async function perform({ ops, reply, notes }, task) {
    let edits = [];
    const flush = async () => {
      if (!edits.length) return;
      await change((doc) => {
        const result = StudioOps.apply(doc, edits);
        notes.push(...result.notes);
        return result.doc;
      }, task);
      edits = [];
    };
    for (const op of ops) {
      if (StudioOps.EDITS[op.op]) {
        edits.push(op);
        continue;
      }
      await flush();
      await atHome(task);
      try {
        await JOBS[op.op](op, task);
      } catch (error) {
        task.signal.throwIfAborted();
        complain(error);
      }
    }
    await flush();
    say([reply, ...notes].join(" "));
  }

  // ---------- subtitles: Whisper runs in ComfyUI, not in the browser ----------

  Object.assign(FableCutTranscribe.MODELS.base, { label: "Small", mb: 970 });
  Object.assign(FableCutTranscribe.MODELS.small, { label: "Large, more accurate", mb: 1630 });
  window.transcribeFile = async (src, { model, language, cancelled = () => false, onProgress = () => {}, task = null }) => {
    const stop = new AbortController(), timer = setInterval(() => cancelled() && stop.abort(), 500);
    try {
      const { duration } = project.media.find((item) => item.src === src) || {};
      const found = await make("subtitles", { src, in: 0, seconds: duration || 1e5, size: model === "small" ? "large" : "small", language: !language || language === "auto" ? "" : language }, task || { signal: stop.signal });
      const doc = FableCutTranscribe.validate({ src, model, language: found.language, duration, created: new Date().toISOString(), words: found.words });
      const saved = (await fetch(`/api/transcript?src=${encodeURIComponent(src)}`, { method: "POST", body: JSON.stringify(doc) })).ok;
      setTranscript(src, doc);
      onProgress(1);
      return { doc, saved };
    } catch (error) {
      if (error.needs && !task) complain(error); // the Transcript tab shows the text; the button for the download is here
      throw error;
    } finally {
      clearInterval(timer);
    }
  };

  // ---------- the Assistant panel ----------

  const field = (label, input) => el("label", { className: "studio-field" }, el("span", {}, label), input);
  const check = (label, checked) => {
    const input = el("input", { type: "checkbox", checked });
    return { input, row: el("label", { className: "studio-check" }, input, label) };
  };
  const pick = (options) => el("select", {}, ...Object.entries(options).map(([value, label]) => el("option", { value }, label)));
  const fill = (select, options) => select.replaceChildren(...Object.entries(options).map(([value, label]) => el("option", { value }, label)));
  const button = (label, onclick, primary = false) => el("button", { type: "button", className: `btn tiny${primary ? " primary" : ""}`, onclick }, label);
  const part = (title, open, ...children) => el("details", { className: "studio-part", open }, el("summary", {}, title), ...children);
  // What the user decides like a film director, one choice of each kind. The server puts the words for it behind the prompt (DIRECTOR in plan.py)
  const directors = [];
  function director() {
    const picks = {}, node = el("div", { className: "studio-direct" });
    directors.push((kinds) => {
      for (const [key, { label, names }] of Object.entries(kinds)) node.append(field(label, picks[key] = pick({ "": "Auto", ...Object.fromEntries(names.map((name) => [name, name[0].toUpperCase() + name.slice(1)])) })));
    });
    return { node, get value() { return Object.fromEntries(Object.entries(picks).map(([key, { value }]) => [key, value]).filter(([, value]) => value)); }, set value(wanted) { for (const [key, select] of Object.entries(picks)) select.value = wanted[key] || ""; } };
  }
  const words = (input) => {
    const text = input.value.trim();
    if (!text) input.focus();
    return text;
  };

  // assistant
  const MODES = {
    change: { name: "Change it", label: "What should change?", placeholder: "Remove shot 2, make everything warmer and add the title Mars at the start", go: "Ask the assistant" },
    auto: { name: "Edit for me", label: "What kind of video?", placeholder: "A calm travel film with a title at the start", go: "Edit my shots" },
    video: { name: "New video", label: "Describe the video", placeholder: "A lost robot finds a garden on Mars, soft morning light, hopeful", go: "Make the video" },
  };
  let mode = "change";
  const request = el("textarea", { rows: 4, maxLength: 8000 }), requestLabel = el("span"), go = el("button", { type: "submit", className: "btn primary" });
  const music = check("Make background music", true), beat = check("Change shots on the beat of the music", true), captions = check("Show what the voice says as subtitles", true);
  const FIRST = "video_studio.shots_first", ahead = check("Show me the shots first", localStorage.getItem(FIRST) !== "no");
  ahead.input.addEventListener("change", () => { setMode(mode); try { localStorage.setItem(FIRST, ahead.input.checked ? "yes" : "no"); } catch { /* then it is only for now */ } });
  const seconds = el("input", { type: "number", min: 1, max: 120, value: 15 }), videoQuality = pick({}), narrator = pick({ "": "No voice" });
  const videoDirector = director();
  const forVideo = [field("Length in seconds", seconds), field("Video model", videoQuality), field("Voice-over (English)", narrator), el("details", { className: "studio-more" }, el("summary", {}, "Camera, lens, light and film look"), videoDirector.node)];
  const modeButtons = Object.entries(MODES).map(([key, { name: label }]) => button(label, () => setMode(key)));

  function setMode(next) {
    mode = next;
    modeButtons.forEach((item, i) => item.setAttribute("aria-pressed", String(Object.keys(MODES)[i] === mode)));
    requestLabel.textContent = MODES[mode].label;
    request.placeholder = MODES[mode].placeholder;
    go.textContent = mode === "video" && ahead.input.checked ? "Plan the shots" : MODES[mode].go;
    ahead.row.hidden = mode !== "video";
    requestNames.hidden = mode === "auto";
    toShots.hidden = mode !== "video" || !plans.length;
    for (const row of [music.row, beat.row]) row.hidden = mode === "change";
    for (const row of forVideo) row.hidden = mode !== "video";
    captions.row.hidden = mode !== "video" || !narrator.value;
  }
  narrator.addEventListener("change", () => setMode(mode));

  const options = () => ({ quality: videoQuality.value, direct: videoDirector.value, music: music.input.checked, beat: beat.input.checked, voice: narrator.value, subtitles: captions.input.checked });
  function setOptions(wanted) {
    videoQuality.value = config.qualities[wanted.quality] ? wanted.quality : videoQuality.value;
    videoDirector.value = wanted.direct || {};
    narrator.value = config.voices.includes(wanted.voice) ? wanted.voice : "";
    for (const [{ input }, on] of [[music, wanted.music], [beat, wanted.beat], [captions, wanted.subtitles]]) input.checked = on !== false;
    setMode(mode);
  }

  // The planned shots of new videos: { id, plan, size, wanted }, and `kept`, what of that is in the browser's storage. They stay until the video is made or the user discards them, also when the browser is closed. Every browser tab with this edit has the same ones
  const PLANS = `video-studio-plans-${Studio.key}`, shotsBox = el("div", { hidden: true }), toShots = el("div", { className: "studio-row", hidden: true });
  const stored = () => { try { return JSON.parse(localStorage.getItem(PLANS)).filter(({ plan, size, wanted }) => plan.shots.length && size.length && wanted); } catch { return []; } };
  const text = ({ id, plan, size, wanted }) => JSON.stringify({ id, plan, size, wanted });
  function keep(item) { return Object.assign(item, { kept: text(item) }); }
  let plans = stored().map(keep), full = false;
  let formOf = plans.at(-1); // the plan whose choices the form shows
  function offerPlans() {
    const had = document.activeElement, inside = toShots.contains(had);
    for (const item of plans) {
      item.open ||= button("", () => showShots(item));
      item.open.textContent = plans.length > 1 ? `Go on with the shots of ${item.plan.title}` : "Go on with the planned shots";
    }
    if (toShots.children.length !== plans.length || plans.some(({ open }, i) => toShots.children[i] !== open)) toShots.replaceChildren(...plans.map(({ open }) => open));
    toShots.hidden = mode !== "video" || !plans.length;
    if (inside) (toShots.contains(had) ? had : request).focus(); // a button that is put in again loses the keyboard
  }
  function keepPlans() {
    offerPlans();
    try {
      if (plans.length) localStorage.setItem(PLANS, `[${plans.map(text)}]`); else localStorage.removeItem(PLANS);
      plans.forEach(keep);
      full = false;
    } catch {
      if (!full) say("Your browser has no room left to keep the planned shots. Make the video before you close this page, or your changes are lost.", true);
      full = true;
    }
  }
  window.addEventListener("storage", ({ key }) => { // another tab has changed, added or dropped plans
    if (key !== PLANS) return;
    const mine = (item) => item.kept !== text(item), theirs = stored(), shown = plans.find(({ list }) => list && shotsBox.contains(list)); // `mine`: it could not be stored, so the others do not know it
    for (const item of plans) {
      const other = theirs.find(({ id }) => id === item.id);
      if (mine(item)) continue;
      if (!other) item.list?.stop();
      else if (item.kept !== text(other)) {
        const { wanted, plan } = other, chosen = JSON.stringify(item.wanted) !== JSON.stringify(wanted);
        item.kept = text(other);
        item.wanted = wanted;
        if (item.list) item.list.take(plan.shots); else item.plan = plan;
        if (chosen && formOf === item && config.director) setOptions(wanted);
      }
    }
    plans = [...plans.filter((item) => mine(item) || theirs.some(({ id }) => id === item.id)), ...theirs.filter(({ id }) => !plans.some((item) => item.id === id)).map(keep)];
    if (plans.some(mine)) keepPlans(); else offerPlans();
    if (shown && !plans.includes(shown)) hideShots();
  });
  function dropPlan(item) {
    item.list?.stop();
    plans = plans.filter((one) => one !== item);
    keepPlans();
    if (shotsBox.contains(item.list)) hideShots();
  }
  function hideShots() {
    const had = shotsBox.contains(document.activeElement);
    shotsBox.replaceChildren();
    shotsBox.hidden = true;
    ask.hidden = false;
    if (had) request.focus();
  }
  async function showShots(item, focus = true) {
    const { plan, size } = item, { shotList } = await import("./shots.js");
    if (config.director) {
      if (formOf) Object.assign(formOf.wanted, options()); // what is chosen in the form counts, also if it was changed after the planning
      if (formOf !== item) setOptions((formOf = item).wanted); // but not for another video
    }
    item.list ||= shotList({
      plan, size, spoken: () => !!item.wanted.voice, by: () => JSON.stringify([item.wanted.quality, item.wanted.direct]), starts: () => !!config.qualities[item.wanted.quality]?.picture, most: config.max_seconds, failed: complain, changed: keepPlans,
      async draw(text, signal) {
        const [width, height] = config.qualities[item.wanted.quality]?.sizes[item.wanted.shape] || size; // of the model chosen now
        return (await make("picture", { text, quality: item.wanted.quality, direct: item.wanted.direct, width, height }, { signal, show() {} })).src;
      },
      async go(shots) {
        const now = () => text(item), sent = now();
        item.making = (item.making || 0) + 1;
        const made = await job(`Making the video ${plan.title}`, (task) => film({ ...item.wanted, plan: shots }, task));
        item.making--;
        if (made) (item.done ||= []).push(sent);
        if (!item.making && item.done?.includes(now())) dropPlan(item); // else it was changed for another version, or that is still being made
        if (!made) say(`The video ${plan.title} is not made.${plans.includes(item) ? " Its shots are still there, under New video." : ""}`);
      },
    });
    item.list.refresh(); // the lines of the voice come or go
    keepPlans();
    shotsBox.replaceChildren(el("p", {}, `${plan.title}. Change what you like, then make the video.`), item.list, el("div", { className: "studio-row" },
      button("Back", () => { hideShots(); setMode("video"); (item.open.isConnected ? item.open : request).focus(); }), button("Discard", () => { if (confirm(`Discard the shots of ${plan.title}?`)) dropPlan(item); })));
    shotsBox.hidden = false;
    ask.hidden = true;
    if (focus || !page.contains(document.activeElement)) shotsBox.scrollIntoView(); // from the first shot on, not where the button was
    if (focus) item.list.querySelector("textarea").focus();
  }
  async function film(wanted, task) {
    const { plan, notes, workflow } = await Studio.runJob("create", wanted, { signal: task.signal });
    if (!wanted.plan) say(`${plan.title}: ${plan.shots.length} shot${plan.shots.length > 1 ? "s" : ""}. ${notes.join(" ")}`, false, el("ol", {}, ...plan.shots.map((shot) => el("li", {}, shot.prompt))));
    task.show(wanted.plan ? null : "Making the video");
    const output = await run(workflow, task);
    const { project: made } = await Studio.post("projects", { timeline: JSON.parse(output.video_studio[0]), keep: false });
    await change((doc) => { StudioOps.addVideo(doc, made); }, task);
    say("The new video is on the timeline.");
    return true;
  }

  const ACTIONS = {
    change: async (text, task) => perform(await Studio.runJob("edit_project", { request: text, project: StudioOps.describe(current(), [...state.selIds], state.time) }, { signal: task.signal }), task),
    async auto(text, task) {
      if (!StudioOps.shots(project).length) {
        const videos = project.media.filter((item) => item.kind === "video" || item.kind === "image");
        if (!videos.length) throw new Error("Put some clips on the timeline first, or choose New video");
        await change((doc) => { for (const item of videos) StudioOps.addShot(doc, item); }, task);
      }
      const has = StudioOps.music(project).length > 0;
      await perform(await Studio.runJob("auto_edit", { request: text, project: StudioOps.describe(current(), [], state.time), music: music.input.checked && !has, beat: beat.input.checked && (has || music.input.checked) }, { signal: task.signal }), task);
    },
    async video(text, task) {
      const ratio = project.width / project.height, shape = ratio > 1.2 ? "landscape" : ratio < 0.8 ? "portrait" : "square";
      const wanted = { request: text, shape, seconds: seconds.valueAsNumber || 15, ...options() };
      if (!ahead.input.checked) return film(wanted, task);
      const before = formOf, item = formOf = { id: Studio.uuid(), wanted };
      try {
        const { notes, ...found } = await Studio.runJob("plan", wanted, { signal: task.signal });
        if (notes.length) say(notes.join(" "));
        while (handsOn()) await Studio.pause(200); // like every result: not in the middle of a word or a click
        task.signal.throwIfAborted();
        plans.push(Object.assign(item, found));
      } catch (error) {
        if (formOf === item) formOf = before; // there is no such video, so the choices are for the one before again
        throw error;
      }
      keepPlans();
      if (!shotsBox.hidden || (ask.contains(document.activeElement) && document.activeElement !== go)) return say(`The shots of ${item.plan.title} are planned. They are under New video.`); // the user is busy here
      if (!page.offsetParent) toast("The shots of your video are planned. They are on the AI page.");
      return showShots(item, document.activeElement === go);
    },
  };
  // the names of the cast under a text field, once cast.js is there
  const castRows = [], castNames = (input) => { const node = el("div"); castRows.push([node, input]); return node; };
  const requestNames = castNames(request);
  const ask = el("form", {
    async onsubmit(event) {
      event.preventDefault();
      if (go.getAttribute("aria-disabled") === "true") return;
      const text = mode === "auto" ? request.value.trim() : words(request);
      if (!text && mode !== "auto") return;
      const action = ACTIONS[mode];
      go.setAttribute("aria-disabled", "true"); // it keeps the keyboard, or the next key would change the timeline
      await job("The assistant is thinking", (task) => action(text, task));
      go.setAttribute("aria-disabled", "false");
    },
  }, el("div", { className: "studio-modes", role: "group", "aria-label": "What the assistant does" }, ...modeButtons),
  el("label", { className: "studio-field" }, requestLabel, request), requestNames, ...forVideo, music.row, beat.row, captions.row, ahead.row, go, toShots);

  // AI shot
  const shotPrompt = el("textarea", { rows: 3, maxLength: 1500, placeholder: "Wide shot of a red desert at sunrise, slow camera push" }), shotQuality = pick({});
  const shotSeconds = el("input", { type: "number", min: 1, max: 5, step: 0.5, value: 5 }), shotTakes = pick({ 1: "1", 2: "2", 3: "3", 4: "4" });
  const shotDirector = director();
  // The picture that the shot begins with, and the clip that it goes on from
  let first = { src: "", after: null };
  const firstRow = el("div", { className: "studio-first" }), place = el("p", { className: "studio-hint" });
  function setFirst(src = "", after = null, chosen = false) {
    first = { src, after, chosen };
    const able = Object.entries(config.qualities).filter(([, { picture }]) => picture).map(([key]) => key);
    for (const option of shotQuality.options) option.disabled = !!src && !able.includes(option.value);
    if (src && able.length && !able.includes(shotQuality.value)) shotQuality.value = able[0];
    firstRow.replaceChildren(...(src ? [el("img", { src, alt: "" }), el("span", {}, "Starts from this picture"), button("Remove", () => { setFirst(); shotPrompt.focus(); })]
      : [el("span", {}, "Start picture: none"), button("Use the picture at the playhead", () => fromPlayhead())]));
    place.textContent = after ? "It goes right behind the clip it continues." : "It goes into the free place at the playhead, or behind the last shot.";
  }
  async function saveFile(file) {
    const saved = await fetch(`/api/upload?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
    return saved.ok ? (await saved.json()).src : complain(new Error("The picture could not be saved."));
  }
  // A picture as it is, or one moment of a video: that is saved as a picture first
  async function stillOf(item, second) {
    if (item.kind !== "video") return item.src;
    const picture = await Studio.pictureOf(item, second);
    return picture && saveFile(picture);
  }
  async function beginWith(item, second, after = null) {
    const src = await stillOf(item, second);
    if (!src) return;
    showStudio();
    shot.open = true;
    setFirst(src, after, true);
    if (shotPrompt.value === filled) shotPrompt.value = filled = ""; // the user's own words stay
    shotPrompt.focus();
  }
  function fromPlayhead(use = beginWith) {
    const seen = (track) => project.clips.find((item) => item.track === track && ["video", "image"].includes(item.kind) && clipRenders(item) && state.time >= item.start && state.time < StudioOps.end(item));
    const clip = TRACKS.map(({ id }) => seen(id)).find(Boolean); // the highest track is on top
    if (clip) use({ ...getMedia(clip.mediaId), kind: clip.kind }, mediaTimeAt(clip, state.time)); else toast("Put the playhead on a video or a picture first");
  }
  const goOn = (clip) => beginWith({ ...getMedia(clip.mediaId), kind: clip.kind }, mediaTimeAt(clip, StudioOps.end(clip)) - 0.04, clip.id);
  Studio.poolActions = [
    { label: "New AI shot from this picture", fits: ({ kind }) => kind === "image", run: (file) => beginWith(file) },
    { label: "Continue this video with AI", fits: ({ kind }) => kind === "video", run: (file) => beginWith(file) },
    { label: "Add to the cast", fits: ({ kind }) => kind === "image" || kind === "video", run: (file) => showCast(file) },
    { label: "Open its workflow in ComfyUI", fits: () => Studio.openWorkflow, run: (file) => Studio.openWorkflow(file) },
  ];
  const redo = button("Redo the selected shot", () => {
    const [clip] = chosen(), prompt = words(shotPrompt);
    if (prompt) start("redo", "Making the shot again", { ids: [clip.id], prompt, direct: shotDirector.value, picture: first.src, takes: Number(shotTakes.value) });
  });
  const further = button("Continue the selected shot", () => goOn(chosen()[0]));
  const shot = part("AI shot", false, field("What happens in the shot", shotPrompt), castNames(shotPrompt), firstRow, shotDirector.node, field("Video model", shotQuality), el("div", { className: "studio-direct" }, field("Length in seconds", shotSeconds), field("Takes to choose from", shotTakes)), place,
    el("div", { className: "studio-row" }, button("Make a new shot", () => {
      const prompt = words(shotPrompt), at = state.time;
      if (prompt) start("new_shot", "Making a shot", { prompt, at, seconds: shotSeconds.valueAsNumber || 5, direct: shotDirector.value, picture: first.src, after: first.after, takes: Number(shotTakes.value) });
    }, true), redo, further));

  // The cast: people, places and things that look the same in every shot (cast.py)
  const castList = el("ul", { className: "studio-cast" }), castPicture = el("div", { className: "studio-first" }), castSave = el("button", { type: "submit", className: "btn tiny primary" }, "Save");
  const castName = el("input", { type: "text", maxLength: 40, required: true, placeholder: "Mia" }), castWords = el("textarea", { rows: 3, maxLength: 300, required: true, placeholder: "A woman of 30 with short red hair and a yellow raincoat" });
  const castFile = el("input", { type: "file", accept: ".png,.jpg,.jpeg,.webp,.gif,.bmp,.avif", hidden: true, onchange() {
    const [file] = this.files;
    if (file) faceFrom(saveFile(file));
    this.value = ""; // the same file can be chosen again
  } });
  // What the form holds, another object each time it is opened: { member, face, coming, saving }. `coming` is the work on a picture that is not there yet
  let form = null;
  function faceFrom(work) { // the last one that was chosen counts
    const mine = form;
    if (!mine) return;
    const coming = work.catch(complain).then((src) => {
      if (coming === mine.coming) setFace(src || mine.face, null, mine);
      return !!src;
    });
    setFace(mine.face, coming);
  }
  function setFace(face = "", coming = null, mine = form) {
    Object.assign(mine, { face, coming });
    if (mine !== form) return; // it is saved while the user is at another one
    const had = keyed(castPicture);
    castPicture.replaceChildren(...(face ? [el("img", { src: face, alt: "" }), el("span", {}, coming ? "The picture is coming…" : "Its picture"), button("Describe it", describe), button("Remove", () => setFace())]
      : [el("span", {}, coming ? "The picture is coming…" : "Picture: none"), button("From the playhead", () => fromPlayhead((item, second) => faceFrom(stillOf(item, second)))), button("From a file", () => { letGo(castPicture); castFile.click(); })]));
    if (had) castPicture.querySelector("button").focus(); // the pressed one is gone, and the next key would be a shortcut
  }
  const describe = () => job("Describing the picture", async ({ signal }) => {
    const before = castWords.value, mine = form, picture = mine.face, { words: found } = await Studio.runJob("cast/describe", { picture, name: castName.value }, { signal }), at = document.activeElement;
    if (mine !== form || mine.saving || picture !== mine.face || castWords.value !== before) return say(`The picture shows: ${found}`); // the user has gone on
    if (at === document.body || (castForm.contains(at) && at !== castName)) castWords.focus({ preventScroll: true });
    if (document.activeElement === castWords) { // not if it is on another page, or in a part that is closed
      castWords.select();
      document.execCommand("insertText", false, found); // Ctrl+Z in the field takes it back
      if (at === document.body) castWords.blur(); // the keys are for the timeline now
      return;
    }
    castWords.value = found; // the keyboard is busy in another place
    say(`The picture is described. The words are in the form under Cast.${before && ` Before, it said: ${before}`}`);
  }, true, false);
  // The form for a new member, or for one that is there: the shots know it by its name, so that stays
  function editMember(member = null) {
    form = { member, face: "", coming: null, saving: false };
    castForm.hidden = !(castAdd.hidden = true);
    castName.value = member?.name || "";
    castWords.value = member?.words || "";
    lockMember();
    setFace(member?.picture);
    (member ? castWords : castName).focus();
    castForm.scrollIntoView({ block: "nearest" });
  }
  function lockMember() { // while it is saved, nothing is typed that would be lost
    castName.readOnly = !!(form.member || form.saving);
    castWords.readOnly = !!form.saving;
    castSave.ariaDisabled = String(!!form.saving); // it keeps the keyboard
    castSave.textContent = form.saving ? "Saving…" : "Save";
  }
  function closeMember() {
    const had = keyed(castForm);
    form.saving = false; // Cancel, while a picture is on its way
    form = null;
    castForm.hidden = !(castAdd.hidden = false);
    if (had) castAdd.focus();
  }
  // Whether the member of this form is no longer as the form knew it. That is told if something would be lost or come back
  function overtaken(mine) {
    const was = mine.member, now = was && (castOf.find(was.name) || { name: was.name, words: null, picture: null }); // without words: gone, and it can come back
    if (!was || (now.words === was.words && now.picture === was.picture)) return false;
    const gone = now.words === null, own = mine.saving || mine !== form || gone || changed();
    mine.member = now;
    if (!own) {
      castWords.value = now.words;
      setFace(now.picture);
    } else if (mine !== form) say(`${was.name} was ${gone ? "removed" : "changed"} meanwhile, so what you saved before that is not used.`, true);
    else if (was.name !== ours) say(`${was.name} was ${gone ? "removed" : "changed"} in another browser tab. ${gone ? `If you save here, ${was.name} is in the cast again.` : "If you save here, that change is lost."}`, true);
    return own;
  }
  const changed = () => form.coming || form.face !== form.member.picture || castWords.value !== form.member.words;
  function showCast(file) { // from the media pool. A moment of a video, because many begin in black
    showStudio();
    cast.open = true;
    const { member, saving } = form || {};
    if (member && !saving && changed()) {
      castWords.focus();
      return say(`Save or cancel the changes of ${member.name} first.`, true);
    }
    if (!form || member || saving) editMember();
    else castName.focus();
    faceFrom(stillOf(file, 1));
  }
  const castAdd = button("Add to the cast", () => editMember());
  const castForm = el("form", { hidden: true, async onsubmit(event) {
    event.preventDefault();
    const mine = form, sent = { name: castName.value, words: castWords.value };
    if (mine.saving) return;
    mine.saving = true;
    lockMember();
    try {
      while (mine.coming) if (!(await mine.coming)) return mine.saving && mine !== form && say(`${sent.name} is not saved.`, true); // it is told why there is no picture
      if (!mine.saving || overtaken(mine)) return;
      sent.picture = mine.face;
      changeCast(await Studio.post("cast", { ...sent, change: !!mine.member?.words }), mine.member?.name);
      if (mine !== form) return;
      if (mine.face === sent.picture && !mine.coming) closeMember();
      else mine.member = castOf.find(sent.name); // another picture was chosen meanwhile: that is not saved yet
    } catch (error) {
      complain(error);
      if (mine !== form) say(`${sent.name} is not saved.`, true); // its words are gone from the form
      castOf.refresh().catch(() => {}); // what is wrong is told already. Another computer may have changed the cast
    } finally {
      mine.saving = false;
      if (mine === form) lockMember();
    }
  } }, field("Name", castName), field("How it looks", castWords), castPicture, castFile, el("div", { className: "studio-row" }, castSave, button("Cancel", closeMember)));
  async function removeMember({ name: gone }) {
    letGo(castList);
    if (!confirm(`Remove ${gone} from the cast? Shots that name @${gone} will not know the looks any more.`)) return;
    await Studio.post("cast/remove", { name: gone }).then((found) => {
      if (form?.saving && form.member?.name === gone) closeMember(); // the save waits for its picture, and would bring the member back
      changeCast(found, gone);
    }, complain);
  }
  const cast = part("Cast", false, el("p", { className: "studio-hint" }, "People, places and things that look the same in every shot. Write @ and the name where they appear. The models Fast, Standard and With sound also use the pictures: they start a shot from a drawing of them."), castList, castAdd, castForm);
  let castOf = { change() {}, find() {}, async refresh() {} }, ours = ""; // the member that this tab itself has just changed. The same answer can bring what another tab did to another one
  function changeCast(found, name) {
    ours = name;
    castOf.change(found);
    ours = "";
  }
  import("./cast.js").then(async (found) => {
    castOf = found;
    for (const [node, input] of castRows) node.append(found.names(() => input));
    found.watch(castList, (members) => {
      if (form && (!form.saving || form.member?.name === ours)) overtaken(form); // while it is saved, that is looked at right before it is sent
      const had = keyed(castList);
      castList.replaceChildren(...members.map((member) => el("li", {},
      member.picture ? el("img", { src: member.picture, alt: "", loading: "lazy", onerror() { this.replaceWith(el("span", { className: "studio-face", title: "The picture is gone" }, "?")); } }) : el("span", { className: "studio-face" }, [...member.name][0]),
      el("div", {}, el("b", {}, `@${member.name}`), el("p", { className: "studio-hint" }, member.words)),
      el("button", { type: "button", className: "btn tiny", ariaLabel: `Edit ${member.name}`, onclick: () => editMember(member) }, "Edit"),
      el("button", { type: "button", className: "btn tiny", ariaLabel: `Remove ${member.name}`, title: `Remove ${member.name}`, onclick: () => removeMember(member) }, "✕"))));
      if (had) (castAdd.hidden ? castWords : castAdd).focus();
    });
    await found.open(() => Studio.json("cast"));
  }).catch(complain);

  // selected clip
  const chosenText = el("p", { className: "studio-hint" });
  const tools = Object.entries({ upscale: "Sharper, 2x size", smooth: "Smoother motion", cutout: "Remove background" })
    .map(([tool, label]) => button(label, () => start("improve", label, { ids: chosen().map((clip) => clip.id), tool })));
  const improve = part("Improve the selected clip", false, chosenText, el("div", { className: "studio-row" }, ...tools), el("p", { className: "studio-hint" }, "Remove the background last, and put a picture or another clip on a lane below."));

  // sound
  const voiceText = el("textarea", { rows: 3, maxLength: 2000, placeholder: "Far from home, a small robot keeps walking." }), voicePerson = pick({});
  const voice = part("Voice-over", false, field("Text to read aloud, in English", voiceText), field("Voice", voicePerson), button("Add the voice at the playhead", () => {
    const text = words(voiceText), at = state.time;
    if (text) start("voice", "Making the voice", { text, start: at });
  }, true));
  const subtitleStyle = pick({ subtitle: "Plain", karaoke: "Karaoke", highlight: "Highlighted word", pop: "Word by word", boxed: "Boxed", neon: "Neon", yellow: "Bold yellow" });
  const subtitleModel = pick({ base: "Small, 1 GB", small: "Large, more accurate, 1.6 GB" });
  const subtitleLanguage = pick({ auto: "Find out", ...Object.fromEntries(Object.entries(FableCutTranscribe.LANGUAGES).sort((a, b) => a[1].localeCompare(b[1]))) });
  const subtitles = part("Subtitles", false, el("p", { className: "studio-hint" }, "For the selected clip. With nothing selected, or a clip without sound: for the voice-over, or else for all clips."), field("Look", subtitleStyle), field("Language", subtitleLanguage), field("Model", subtitleModel),
    button("Make subtitles", () => start("subtitles", "Listening to the words"), true));
  const musicPrompt = el("input", { type: "text", maxLength: 400, placeholder: "Slow warm piano, soft strings" });
  const sound = part("Music and beat", false, field("Style, mood and instruments", musicPrompt), el("div", { className: "studio-row" },
    button("Make music", () => { const prompt = words(musicPrompt); if (prompt) start("music", "Making music", { prompt }); }, true),
    button("Cut the shots on the beat", () => start("cut_to_beat", "Cutting on the beat"))));

  // ---------- the selected clip ----------

  const chosen = () => [...state.selIds].map(getClip).filter((clip) => clip?.mediaId && (clip.kind === "video" || clip.kind === "image"));
  let shown = null, filled = "";
  function selectionChanged() {
    const clips = chosen(), ids = clips.map((clip) => clip.id).join();
    if (ids === shown) return;
    shown = ids;
    redo.disabled = clips.length !== 1;
    further.disabled = clips.length !== 1 || clips[0].kind !== "video";
    for (const item of tools) item.disabled = !clips.length || clips.some((clip) => clip.kind !== "video");
    chosenText.textContent = clips.length ? `${clips.length === 1 ? clips[0].name || getMedia(clips[0].mediaId).name : `${clips.length} clips`} selected.` : "Click a video clip on the timeline first.";
    const { prompt, direct = {}, picture = "" } = (clips.length === 1 && clips[0].props.studio) || {};
    if (!prompt || ![filled, ""].includes(shotPrompt.value) || (first.chosen && first.src && !shotPrompt.value)) return; // never over the user's own words, or a picture chosen for a new shot
    shotPrompt.value = filled = prompt;
    shotDirector.value = direct;
    setFirst(picture);
  }
  // Backwards, or forwards again: the selected clips, also when only their separated sound is selected
  Studio.reverse = () => {
    const ids = withLinked(selectedClips()).filter(({ kind }) => kind === "video").map(({ id }) => id);
    if (ids.length) start("reverse", ids.length > 1 ? "Turning the clips around" : "Turning the clip around", { ids }); else toast("Select a video clip first");
  };
  function showDirection() {
    const speed = els.inspector.querySelector('input[data-k="speed"]')?.closest(".insp-row"), clip = getClip(state.selId), film = clip && withLinked([clip]).find(({ kind }) => kind === "video");
    if (!speed || !film || document.getElementById("studioReverse")) return;
    speed.after(el("div", { className: "insp-row" }, el("label", {}, "Direction"), el("span", { className: "insp-ctrls" },
      el("button", { type: "button", className: "btn tiny", id: "studioReverse", disabled: isGroupLocked(film), title: "Turns the picture and its sound around. The file stays as it is", onclick: Studio.reverse }, StudioOps.forwards(project, film) ? "Play forwards" : "Reverse"))));
  }
  // The earlier versions of a shot that was made again or improved
  function showTakes() {
    const clip = getClip(state.selId), film = clip && withLinked([clip]).find(({ kind }) => kind !== "audio"), takes = film && StudioOps.takesOf(film);
    if (!takes || document.getElementById("studioTakes")) return;
    const { list, at } = takes, go = (by) => async () => {
      if (state.compCtx) return toast("Close the composition first. Takes can be changed on the main timeline");
      const found = await fetch(list[at + by].media.src, { method: "HEAD", signal: AbortSignal.timeout(10000) }).catch(() => null);
      if (!found?.ok) return toast(found?.status === 404 ? "The file of this take is gone" : "ComfyUI does not answer. Try it again in a moment");
      await change((doc) => StudioOps.attempt(doc, (draft) => { StudioOps.showTake(draft, film.id, at + by); })).catch(({ message }) => toast(`${message[0].toUpperCase()}${message.slice(1)}`));
      const row = document.getElementById("studioTakes"), { activeElement } = document;
      if (state.selId !== clip.id || !(activeElement === document.body || row?.contains(activeElement))) return; // the user is somewhere else by now
      (row?.querySelector(`button[data-by="${by}"]:enabled`) || row?.querySelector("button:enabled"))?.focus();
    };
    const step = (label, by, text) => el("button", { type: "button", className: "btn tiny", "data-by": by, title: label, ariaLabel: label, disabled: !list[at + by] || isGroupLocked(film), onclick: go(by) }, text);
    els.inspector.querySelector(".insp-section > h3")?.after(el("div", { className: "insp-row", id: "studioTakes" }, el("label", {}, "Take"),
      el("span", { className: "insp-ctrls" }, step("Earlier take", -1, "‹"), el("span", { role: "status" }, `${at + 1} of ${list.length}`), step("Later take", 1, "›"))));
  }
  const { setMediaSource } = window;
  window.setMediaSource = (media, src, mode, ...rest) => { // the takes know their files by address, too
    const old = media.src, done = setMediaSource(media, src, mode, ...rest); // it has noted the step for Undo by now
    if (mode === "relink") for (const { props } of [project, ...(state.compCtx ? [state.compCtx.root] : []), ...(project.comps || []), ...SeqLib.others(seqRoot())].flatMap(({ clips }) => clips || [])) for (const take of props?.takes?.list || []) for (const file of [take?.media, take?.original]) if (file?.src === old) file.src = src;
    return done;
  };
  const renderInspector = window.renderInspector;
  window.renderInspector = (...args) => {
    const turned = document.activeElement?.id === "studioReverse", result = renderInspector(...args);
    selectionChanged();
    showDirection();
    if (turned) document.getElementById("studioReverse")?.focus(); // it is a new button
    showTakes();
    return result;
  };

  const showClipCtxMenu = window.showClipCtxMenu;
  window.showClipCtxMenu = (x, y, clip) => {
    showClipCtxMenu(x, y, clip);
    const menu = document.getElementById("trackCtxMenu"), file = getMedia(clip.mediaId);
    if (!menu || !file) return;
    const entry = (label, action) => menu.append(el("button", { type: "button", className: "ctx-item", onclick() { hideTrackCtxMenu(); action(); } }, el("span", {}, label)));
    if (clip.kind === "video") {
      entry("AI: continue this shot…", () => goOn(clip));
      entry("AI: redo this shot…", () => { showStudio(); shot.open = true; shotPrompt.focus(); });
      tools.forEach((item) => entry(`AI: ${item.textContent.toLowerCase()}`, () => { showStudio(); item.click(); }));
    }
    if (Studio.openWorkflow && ["video", "image", "svg", "audio"].includes(clip.kind)) entry("Open its workflow in ComfyUI", () => Studio.openWorkflow(file));
    menu.style.top = `${Math.max(6, Math.min(parseFloat(menu.style.top), window.innerHeight - menu.offsetHeight - 6))}px`;
  };

  // ---------- start ----------

  page.append(exportsList, part("Assistant", true, ask, shotsBox), cast, shot, improve, voice, subtitles, sound);
  setMode("change");
  setFirst();
  Studio.newVideo = () => setMode("video");
  keepPlans();
  if (plans.length) setMode("video"); // it was not made yet
  selectionChanged();
  Studio.json("config").then((found) => {
    config = found;
    const qualities = Object.fromEntries(Object.entries(found.qualities).map(([key, { label }]) => [key, label]));
    for (const select of [videoQuality, shotQuality]) fill(select, qualities);
    fill(voicePerson, Object.fromEntries(found.voices.map((person) => [person, person])));
    fill(narrator, { "": "No voice", ...Object.fromEntries(found.voices.map((person) => [person, person])) });
    seconds.max = found.max_seconds;
    for (const add of directors) add(found.director);
    setFirst(first.src, first.after, first.chosen);
    if (plans.length) setOptions(plans.at(-1).wanted);
    for (const { list } of plans) list?.refresh(); // it was opened before this was known
    return Studio.post("models", {});
  }).then(({ download: { running } }) => { if (running) download(); }).catch(complain);
  Studio.opened.then((ok) => {
    if (ok) return;
    gone = true;
    document.body.replaceChildren(el("main", { className: "studio-gone" }, el("p", { role: "alert" }, "This project could not be opened. Try again, or close the editor and open another one."),
      el("p", { className: "studio-row" }, el("button", { type: "button", className: "btn", onclick: () => location.reload() }, "Try again"), close)));
  });
})();
