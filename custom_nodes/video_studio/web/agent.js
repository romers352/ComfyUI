// The agent: a chat on the right side of ComfyUI that builds and changes workflows and makes videos, with a model on this ComfyUI.
import { api } from "../../scripts/api.js";
import { app } from "../../scripts/app.js";
import { call, checked, el, finishedVideo, icon, mediaUrl, newProject, openProject, orStop, pause, reach, runJob } from "./common.js";
import { names as castNames, open as openCast } from "/video_studio/editor/studio/cast.js";
import { shotList } from "/video_studio/editor/studio/shots.js";
import { blocks } from "./format.js";
import { applyOps, freeName, here, modelFiles, openTemplate, placeFiles, problem, readGraph, selected, unfilled } from "./graph.js";

const CHOICES = "video_studio.choices", PANEL = "video_studio.agent", CHATS = "video_studio.chats", DELETED = "video_studio.deleted", MODE = "video_studio.mode", BIG = "video_studio.big";
const MAX_CHATS = 30, MAX_MESSAGES = 100, MAX_FILES = 20, MAX_PICTURES = 4;
const SHAPES = { landscape: "Wide (YouTube)", portrait: "Tall (Shorts, TikTok)", square: "Square" };
const UNDO = "Ctrl+Z takes the change back.", KEPT = "The workflow you had open is still in its own tab.";
const RUNS = { ask: ["Ask", "Ask first", "You look first and press Run, or Make the video, when you are ready."], auto: ["Auto-run", "Auto-run", "The agent starts it by itself. Only for workflows you trust. Nodes that cost credits still wait for you."] };
const BRAINS = { // short name, name, what it is, what the strip says when it is not there
  auto: ["Default", "Default", "The best one you have.", "The agent needs its model first: Gemma 4, about 5 GB."],
  small: ["Small", "Small", "Gemma 4 E2B, 5.2 GB. Quicker.", "The small model is not here yet: Gemma 4 E2B, 5.2 GB."],
  large: ["Large", "Large", "Gemma 4 E4B, 8.1 GB. Better answers, needs more memory.", "The large model is not here yet: Gemma 4 E4B, 8.1 GB."],
};

function load(key, other, storage = localStorage) {
  try {
    return JSON.parse(storage.getItem(key)) ?? other;
  } catch {
    return other;
  }
}

function save(key, value, storage = localStorage) {
  try {
    storage.setItem(key, JSON.stringify(value));
    return true;
  } catch { // the browser's storage is full or switched off: the chat goes on without it
    return false;
  }
}

// Workflows that need more memory than there is here, by their id, with the model files that make them so big. Kept until this browser tab is closed
const noteBig = async () => save(BIG, { ...load(BIG, {}, sessionStorage), [app.graph.id]: await modelFiles() }, sessionStorage);
async function tooBig() {
  const files = load(BIG, {}, sessionStorage)[app.graph.id] || [], now = files.length ? await modelFiles() : [];
  return files.length > 0 && files.every((name) => now.includes(name));
}

const button = (label, name, onclick, props = {}) => el("button", { type: "button", className: "vs-icon", title: label, "aria-label": label, onclick, ...props }, icon(name));
const cancel = async (id) => checked(await api.fetchApi(`/jobs/${id}/cancel`, { method: "POST" }));
const mode = () => { // what the user chose below the text
  const { run, brain } = load(MODE, {});
  return { run: Object.hasOwn(RUNS, run) ? run : "ask", brain: Object.hasOwn(BRAINS, brain) ? brain : "auto" };
};
const newChat = () => ({ id: window.LiteGraph.uuidv4(), title: "New chat", messages: [] });

// A message has an `id` that starts with the time it was made, and `at`, the time of its last change
const lacking = ({ needs, size }, again) => needs && { needs, size, again }; // the models that an error asks for, and what to do when they are there
const chats = () => [load(CHATS, [])].flat().filter((chat) => Array.isArray(chat?.messages)).map((chat) => ({ ...chat, messages: chat.messages.map((message, i) => ({ id: String(i), at: 0, ...message, files: [message?.files || []].flat().map((file) => (file?.name ? file : { name: String(file) })) })) }));

// The same chat can go on in two browser tabs: every message once, as it was changed last. The end of a video counts as one message.
function merged(mine, theirs = []) {
  const all = new Map(mine.map((message) => [message.of || message.id, message]));
  for (const message of theirs) if (!(all.get(message.of || message.id)?.at >= message.at)) all.set(message.of || message.id, message);
  return [...all.values()].sort((a, b) => parseInt(a.id) - parseInt(b.id));
}

const canStart = ({ kind, name }) => kind === "image" && /\.(png|jpe?g|gif|webp|bmp|avif)$/i.test(name); // a video, from this picture
const names = (files) => files.map((file) => file.name).join(", ");
const time = (seconds) => (seconds < 60 ? `${seconds} second${seconds === 1 ? "" : "s"}` : `${Math.floor(seconds / 60)} min ${seconds % 60} s`);

export class Agent {
  constructor(shown = () => {}) {
    this.shown = shown;
    this.state = { open: innerWidth >= 1200, width: 400, ...load(PANEL, {}) };
    this.loads = new Set(); // the messages whose models are being downloaded
    this.live = new Map(); // the chats of this visit: an answer still finds its chat when the user has looked at another one
    this.files = [];
    this.mode = mode();
    this.video = false; // the next message asks for a finished video
    this.work = null; // the answer that is being made
    this.build();
    this.open(newChat(), false);
    this.start();
    this.show(this.state.open, false);
    // videos that were being made, and models that were being downloaded, when the page was loaded again
    for (const chat of chats()) {
      if (chat.messages.some(({ job, lack }) => job || lack?.since)) this.live.set(chat.id, chat);
      this.resume(chat, chat.messages);
    }
    api.addEventListener("executed", ({ detail }) => {
      if (!detail?.output?.video_studio) return;
      const asked = [...this.live.values()].find(({ messages }) => messages.some(({ job }) => job === detail.prompt_id));
      this.ready(asked || this.chat, detail.prompt_id, detail.output); // the user can also run such a workflow without the agent
    });
    addEventListener("storage", ({ key, newValue }) => { // something happened in another browser tab
      if (key === DELETED) this.forget(JSON.parse(newValue), false);
      if (key === MODE) this.setMode(mode(), false);
      for (const other of key === CHATS ? chats() : []) {
        const mine = this.live.get(other.id);
        const now = merged(mine?.messages || [], other.messages), fresh = now.filter((message) => !mine?.messages.includes(message));
        if (!mine || !fresh.length) continue;
        for (const message of mine.messages) if (!now.includes(message)) message.list?.stop(); // a newer one takes its place
        Object.assign(mine, { title: other.title, messages: now });
        this.resume(mine, fresh);
        if (mine !== this.chat) continue;
        const near = this.near(), { scrollTop } = this.log;
        this.draw();
        if (!near) this.log.scrollTop = scrollTop; // the user reads or types further up
      }
    });
  }

  // ---------- the panel ----------

  build() {
    this.title = el("span", {});
    this.log = el("div", { className: "vs-chat", role: "log", "aria-label": "Chat", tabIndex: 0, onscroll: () => this.scrolled() });
    this.down = button("Go to the newest message", "arrow-down", () => this.log.scrollTo({ top: this.log.scrollHeight, behavior: "smooth" }), { className: "vs-icon vs-down", hidden: true });
    this.strip = el("div", { className: "vs-strip", role: "status" });
    this.trouble = el("div", { className: "vs-strip", hidden: true }, el("span", {}, "The last run had a problem."), el("button", { type: "button", onclick: () => this.send("What went wrong in the last run, and how do I fix it?", false) }, "Ask why"));
    this.options = el("details", { className: "vs-options", hidden: true });
    this.cast = el("div", { hidden: true }, castNames(() => this.input));
    openCast(async () => (await call("cast")).json()).catch(() => {}); // the editor shows it and says what is wrong with it
    this.chips = el("div", { className: "vs-chips" });
    this.input = el("textarea", { rows: 1, maxLength: 8000, "aria-label": "Message to the agent", oninput: () => { this.typed = true; this.controls(); },
      onpaste: (event) => { if (!event.clipboardData.types.includes("text/plain")) this.attach(event.clipboardData.files, event); } }); // a table comes as words and as a picture of them
    this.input.addEventListener("keydown", (event) => {
      const key = event.key.toLowerCase(), control = event.ctrlKey || event.metaKey;
      if (!control || key !== "s") event.stopPropagation(); // Ctrl+S saves the workflow; ComfyUI would also group nodes on Ctrl+G, for example
      if (control && (key === "z" || key === "y") && !this.typed && !this.input.value) { // nothing to take back here, so the workflow is meant
        event.preventDefault();
        app.extensionManager.command.execute(key === "y" || event.shiftKey ? "Comfy.Redo" : "Comfy.Undo");
      }
      if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
      event.preventDefault();
      if (!this.work) this.send();
    });
    this.picker = el("input", { type: "file", multiple: true, accept: "image/*,video/*,audio/*", hidden: true, onchange: () => { this.attach(this.picker.files); this.picker.value = ""; } });
    this.film = el("button", { type: "button", className: "vs-toggle", title: "Make a finished video from your words: shots, transitions, music, voice", onclick: () => this.setVideo(!this.video) }, icon("video"), "Video");
    const radio = (name, value, [, label, about]) => el("label", { className: "vs-choice" }, el("input", { type: "radio", name: `vs-${name}`, value, onchange: () => this.setMode({ [name]: value }) }), el("span", {}, label, el("small", {}, about)));
    const group = (legend, name, options) => el("fieldset", {}, el("legend", {}, legend), ...Object.entries(options).map(([value, words]) => radio(name, value, words)));
    this.modes = el("div", { className: "vs-pop", popover: "auto" }, group("When a workflow or the shots of a video are ready", "run", RUNS), this.brains = group("Model", "brain", BRAINS));
    this.modeButton = el("button", { type: "button", className: "vs-toggle vs-mode", title: "The model, and whether the agent starts workflows", popoverTargetElement: this.modes, onclick: (event) => this.place(this.modes, event) });
    this.go = el("button", { type: "button", className: "vs-go", onclick: () => (this.work ? this.work.stop() : this.send()) });
    this.history = el("div", { className: "vs-pop", popover: "auto" });
    this.about = el("div", { className: "vs-pop", popover: "auto" },
      el("p", {}, "This agent runs on your own ComfyUI with the open model Gemma 4. Your messages and workflows are not sent anywhere else."),
      el("p", {}, "It can build and change workflows, explain nodes and errors, and make videos. It sees the pictures you attach, but no videos and no results. It starts a workflow only if you choose Auto-run below the text."));
    this.wide = button("Make the panel wider", "window-maximize", () => { this.state.wide = !this.state.wide; this.size(); });
    this.edge = el("div", { className: "vs-edge", role: "separator", tabIndex: 0, "aria-orientation": "vertical", "aria-label": "Width of the panel", "aria-valuemin": 320, "aria-valuemax": 900 });
    this.root = el("aside", { className: "vs-agent", "aria-label": "Agent", ondragover: (event) => { if (event.dataTransfer.types.includes("Files")) event.preventDefault(); }, ondrop: (event) => this.attach(event.dataTransfer.files, event) },
      this.edge,
      el("header", {}, el("h2", {}, "Agent"), button("About the agent", "info-circle", (event) => this.place(this.about, event), { popoverTargetElement: this.about }), el("span", { className: "vs-pill" }, "LOCAL"),
        el("span", { className: "vs-space" }), button("New chat", "plus", () => this.open(newChat())), this.wide, button("Close the agent", "times", () => this.show(false))),
      el("div", { className: "vs-title" }, el("button", { type: "button", title: "Your chats", popoverTargetElement: this.history, onclick: (event) => { this.list(); this.place(this.history, event); } }, icon("history"), this.title, icon("chevron-down"))),
      el("div", { className: "vs-scroll" }, this.log, this.down),
      this.trouble, this.strip,
      el("form", { className: "vs-composer", onsubmit: (event) => event.preventDefault() },
        this.options, this.chips, this.input, this.cast, this.picker,
        el("div", { className: "vs-bar" }, button("Attach pictures, videos or sounds", "plus", () => this.picker.click()), this.film, this.modeButton, el("span", { className: "vs-space" }), this.go)),
      this.history, this.about, this.modes);
    this.setMode({}, false);
    this.edge.addEventListener("pointerdown", (event) => {
      this.edge.setPointerCapture(event.pointerId);
      this.edge.onpointermove = ({ clientX }) => this.resize(this.root.getBoundingClientRect().right - clientX);
      this.edge.onlostpointercapture = () => { this.edge.onpointermove = null; };
    });
    this.edge.addEventListener("keydown", ({ key }) => {
      if (key === "ArrowLeft" || key === "ArrowRight") this.resize(this.root.getBoundingClientRect().width + (key === "ArrowLeft" ? 20 : -20));
    });
    // Delete, Ctrl+Enter and the like belong to the canvas, not to a button of this panel
    this.root.addEventListener("keydown", (event) => { if (event.key === "Enter" || (!event.ctrlKey && !event.metaKey)) event.stopPropagation(); });
    app.bodyRight.append(this.root);
    setInterval(() => { // ComfyUI has no event for a refused run
      if (this.state.open) this.trouble.hidden = !problem() || !!this.work;
    }, 1000);
  }

  size() {
    this.root.style.setProperty("--vs-width", `${this.state.width}px`);
    this.root.classList.toggle("vs-wide", !!this.state.wide);
    const label = this.state.wide ? "Make the panel narrower" : "Make the panel wider";
    this.wide.title = this.wide.ariaLabel = label;
    this.wide.replaceChildren(icon(this.state.wide ? "window-minimize" : "window-maximize"));
    this.edge.ariaValueNow = this.state.width;
    save(PANEL, this.state);
  }

  resize(width) {
    this.state.wide = false;
    this.state.width = Math.round(Math.min(900, Math.max(320, width)));
    this.size();
  }

  show(open = !this.state.open, focus = true) {
    const back = this.back;
    if (open) this.back = document.activeElement;
    this.state.open = open;
    this.root.hidden = !open;
    this.shown(open);
    this.size();
    if (open) this.checkModels();
    if (focus) (open ? this.input : back)?.focus?.();
  }

  place(box, { currentTarget }) {
    const { left, top, bottom } = currentTarget.getBoundingClientRect(), panel = this.root.getBoundingClientRect(), above = top > innerHeight / 2;
    Object.assign(box.style, { left: `${Math.max(panel.left, Math.min(left, panel.right - 312))}px`, top: above ? "auto" : `${bottom + 4}px`, bottom: above ? `${innerHeight - top + 4}px` : "auto" });
  }

  setMode(change, keep = true) {
    Object.assign(this.mode, change);
    if (keep) save(MODE, this.mode);
    const { run, brain } = this.mode;
    this.modeButton.replaceChildren(el("span", {}, this.video ? RUNS[run][0] : `${BRAINS[brain][0]} · ${RUNS[run][0]}`), icon("chevron-down"));
    this.brains.hidden = this.video; // a video has its own models
    for (const input of this.modes.querySelectorAll("input")) input.checked = input.value === this.mode[input.name.slice(3)];
    this.checkModels();
  }

  // ---------- the chats ----------

  open(chat, focus = true) {
    const known = this.live.get(chat.id);
    this.chat = known || chats().find(({ id }) => id === chat.id) || chat; // another browser tab may have gone on with it since the list was opened
    this.live.set(chat.id, this.chat);
    if (!known) this.resume(this.chat, this.chat.messages);
    this.draw();
    if (focus) this.input.focus();
  }

  list() {
    const stored = chats(), kept = [...[...this.live.values()].filter((chat) => chat.messages.length && !stored.some(({ id }) => id === chat.id)), ...stored]; // the browser's storage can be full
    this.history.replaceChildren(el("h3", {}, "Your chats"), ...(kept.length ? kept.map((chat) => el("div", { className: "vs-line" },
      el("button", { type: "button", "aria-current": String(chat.id === this.chat.id), onclick: () => { this.history.hidePopover(); if (chat.id !== this.chat.id) this.open(chat); } }, chat.title),
      button(`Delete the chat ${chat.title}`, "trash", () => {
        save(CHATS, chats().filter(({ id }) => id !== chat.id));
        save(DELETED, chat.id); // tells the other browser tabs
        this.forget(chat.id);
        this.list();
        this.history.querySelector("button")?.focus();
      }))) : [el("p", {}, "Your chats are kept here, in this browser.")]));
  }

  forget(id, focus) {
    const live = this.live.get(id);
    if (!live) return;
    live.gone = true; // an answer that is on its way does not bring it back
    for (const { list } of live.messages) list?.stop();
    this.live.delete(id);
    if (live === this.work?.chat) this.work.stop();
    if (live === this.chat) this.open(newChat(), focus);
  }

  keep(chat) {
    if (chat.gone) return;
    const stored = chats();
    const said = merged(chat.messages, stored.find(({ id }) => id === chat.id)?.messages).slice(-MAX_MESSAGES).map(({ id, at, of, role, text, files, steps, seconds, error, film, shots, job, project, lack, busy, waiting }) => (
      busy ? { id, at, role, job, text: text || "This answer is not ready. If you have loaded the page again, it will not come: please ask once more." }
        : { id, at, of, role, text: waiting || text, files, steps, seconds, error, film, shots, job, project, lack }));
    let kept = [{ ...chat, messages: said }, ...stored.filter(({ id }) => id !== chat.id)].slice(0, MAX_CHATS);
    while (kept.length && !save(CHATS, kept)) kept = kept.slice(0, -1);
  }

  post(chat, message) {
    const at = Date.now();
    Object.assign(message, { id: `${at}-${Math.random()}`, at });
    if (message.role === "user" && !chat.messages.some(({ role }) => role === "user")) chat.title = message.text.slice(0, 60);
    chat.messages.push(message);
    this.keep(chat);
    if (chat !== this.chat) return;
    this.title.textContent = chat.title;
    if (chat.messages.length === 1) this.log.replaceChildren();
    const near = this.near();
    this.log.append(message.view = this.render(message));
    if (near || message.role === "user") this.log.scrollTop = this.log.scrollHeight;
    this.scrolled();
  }

  update(chat, message) {
    if (!message.busy) {
      message.at = Date.now();
      this.keep(chat);
    }
    if (chat !== this.chat) return;
    const near = this.near(), old = message.view;
    message.view = this.render(message);
    this.steady(() => old?.replaceWith(message.view));
    if (near) this.log.scrollTop = this.log.scrollHeight;
    this.scrolled();
  }

  // When `act` takes away what had the keyboard, the message box gets it, or ComfyUI would get the next key
  steady(act) {
    const at = document.activeElement, had = this.root.contains(at);
    act();
    if (had && !this.root.contains(document.activeElement)) (this.root.contains(at) ? at : this.input).focus({ preventScroll: true }); // the shots of a plan are put back as they were
  }

  near() {
    return this.log.scrollHeight - this.log.scrollTop - this.log.clientHeight < 60;
  }

  scrolled() {
    this.down.hidden = this.near();
  }

  // ---------- what the chat shows ----------

  draw() {
    this.title.textContent = this.chat.title;
    this.steady(() => this.log.replaceChildren(...(this.chat.messages.length ? this.chat.messages.map((message) => (message.view = this.render(message))) : [this.welcome()])));
    this.log.scrollTop = this.log.scrollHeight;
    this.scrolled();
    this.controls();
  }

  welcome() {
    const idea = (name, text, act) => el("button", { type: "button", onclick: act || (() => this.send(text, false)) }, icon(name), text);
    return el("div", { className: "vs-welcome" },
      el("h3", {}, "What do you want to make?"),
      el("p", {}, "Describe it in your own words. I build the workflow on the canvas, change the one that is open, or make a whole video."),
      idea("video", "Make a short film from an idea", () => {
        const own = this.input.value.trim();
        if (!own) this.input.value = "A lost robot finds a garden on Mars, soft morning light, hopeful";
        this.setVideo(true);
        if (own) this.input.focus();
        else this.input.select();
      }),
      idea("image", "Build an image-to-video workflow"),
      idea("sparkles", "Build a text-to-image workflow"),
      idea("question-circle", "Explain this workflow"),
      idea("info-circle", "Explain the selected node"));
  }

  render(message) {
    if (message.role === "user") {
      return el("div", { className: "vs-user" }, message.text, message.files?.length ? el("small", {}, icon("paperclip"), ` ${names(message.files)}`) : null);
    }
    const parts = [];
    if (message.steps?.length || message.busy) {
      const busy = message.busy;
      const fold = el("details", { className: "vs-work", open: message.unfolded ?? !!busy, ontoggle: () => { if (busy === message.busy) message.unfolded = fold.open; } }, // this event comes late
        el("summary", {}, message.busy ? el("span", {}, "Working ", message.clock = el("span", { "aria-hidden": "true" }, message.clock?.textContent || "")) : `Worked for ${time(message.seconds)}`),
        el("ul", {}, ...message.steps.map((step) => el("li", {}, step))));
      parts.push(fold);
    }
    const words = (found) => found.map(({ tag, text }) => (tag ? el(tag, {}, text) : text));
    for (const { tag, items } of blocks(message.text || "")) parts.push(tag === "p" ? el("p", {}, ...words(items[0])) : el(tag, {}, ...items.map((item) => el("li", {}, ...words(item)))));
    if (message.film) parts.push(...this.player(message));
    if (message.shots && this.quality) parts.push(this.planned(message));
    if (message.actions?.length) parts.push(el("div", { className: "vs-actions" }, ...message.actions));
    if (message.lack) parts.push(el("div", { className: "vs-actions" }, this.offer(message)));
    return el("div", { className: `vs-agent-says${message.error ? " vs-error" : ""}`, role: message.error ? "alert" : null }, ...parts);
  }

  // The shots of a video that is not made yet. They are changed in the message itself
  planned(message) {
    const { plan, size, wanted, made } = message.shots, { chat } = this, keep = () => { message.at = Date.now(); this.keep(chat); };
    message.list ||= shotList({
      plan, size, spoken: () => !!wanted.voice, starts: () => this.qualities[wanted.quality]?.picture, most: Number(this.seconds.max), changed: keep,
      failed: (error) => {
        const lack = lacking(error, "Press Draw again."), last = chat.messages.at(-1);
        if (!lack) return this.notice(error.message);
        if (last.text !== error.message) this.post(chat, { role: "agent", text: error.message, error: true, lack });
        if (chat === this.chat) this.log.scrollTop = this.log.scrollHeight; // the shot can be far above
        return this.tell(chat, "warn", error.message);
      },
      draw: (text, signal) => this.sketch(text, signal, message.shots),
      go: (changed) => {
        if (this.work) return this.notice("Wait until the agent is ready");
        message.shots.made = true;
        keep();
        this.answer(chat, () => this.produce({ ...wanted, plan: changed }), "Open “The shots” above and press Make the video again.");
        this.draw();
      },
    });
    return made ? el("details", {}, el("summary", {}, "The shots"), message.list) : message.list;
  }

  // The button for models that are missing. The line above the message box shows how far the download is
  offer(message) {
    const { chat } = this, { lack, id } = message;
    const get = this.action(`Download from Hugging Face${lack.size && ` (${lack.size})`}`, "download", () => { this.fetchModels(chat, id, lack); });
    get.disabled = this.loads.has(id);
    return get;
  }

  // Downloads the models that a message asks for, and tells how that ended. `since`: when it began, also on another tab. `runs`: before the page was loaded again
  async fetchModels(chat, id, { needs, size, again = "Send your request again.", since }, runs = false) {
    const kept = () => chat.messages.find((one) => one.id === id), keep = (lack) => { // another browser tab can have changed the message
      const message = kept();
      if (message?.lack) this.update(chat, Object.assign(message, { lack }));
    };
    this.loads.add(id);
    let end;
    try {
      if (!runs) {
        await call("download", needs);
        since ||= Date.now();
        keep({ needs, size, again, since });
      }
      this.checkModels();
      let found;
      do {
        await pause(2000);
        found = await call("models", needs).then((answer) => answer.json(), () => found); // the connection can be gone for a moment
      } while (!found || found.download.running);
      if (found.download.error) throw new Error(found.download.error);
      if (!found.files.every(({ installed }) => installed)) throw new Error("Some files are still missing. Start the download again.");
      end = { text: `The download is complete. ${again}` };
    } catch ({ message }) {
      end = { text: message, error: true };
    }
    this.loads.delete(id);
    since = kept()?.lack?.since || since; // it can have been started again meanwhile
    keep(end.error && { needs, size, again });
    const told = this.finished(chat, `${id} ${since || Date.now()}`, end);
    if (told && (chat.gone || chat !== this.chat || !this.state.open || !this.near())) this.notice(end.text, end.error ? "error" : "success"); // it is not in view
    this.checkModels();
  }

  // Goes on with what was begun before the page was loaded, or in another browser tab, which can be closed by now
  resume(chat, messages) {
    for (const message of messages) {
      if (message.job) this.follow(chat, message);
      else if (message.lack?.since && !this.loads.has(message.id)) this.fetchModels(chat, message.id, message.lack, true);
    }
  }

  // One picture of a shot, drawn by the video model, or by the one that knows the pictures of the cast
  async sketch(text, signal, { size: [width, height], wanted: { quality, direct } }) {
    const { workflow } = await (await call("task", { kind: "picture", text, quality, direct, width, height })).json(), id = window.LiteGraph.uuidv4();
    signal.throwIfAborted();
    const stop = () => cancel(id).catch(() => {});
    signal.addEventListener("abort", stop);
    try {
      await checked(await orStop(reach("/prompt", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt: workflow, prompt_id: id, client_id: api.clientId }) }), signal, stop));
      const made = await orStop(finishedVideo(id, "video_studio_media"), signal);
      if (!made) throw new Error("The drawing was stopped.");
      return JSON.parse(made.video_studio_media[0]).src;
    } finally {
      signal.removeEventListener("abort", stop);
    }
  }

  player(message) {
    const { timeline, name, source } = message.film, { chat } = this;
    const project = async () => { // made once, so that later clicks open the same edit
      if (message.project && (await reach(`/video_studio/projects/${message.project}`)).status !== 404) return message.project;
      message.project = await newProject({ timeline, name: name.replace(/_?\.\w+$/, "") });
      message.at = Date.now();
      this.keep(chat);
      return message.project;
    };
    const edit = () => (message.opening ||= project()).then(openProject).catch((error) => this.say(error.message, true)).finally(() => { message.opening = null; });
    const video = el("video", { src: mediaUrl(source), controls: true, preload: "metadata" });
    video.style.aspectRatio = `${timeline.width} / ${timeline.height}`; // its place is right before it has loaded
    return [video,
      el("div", { className: "vs-actions" }, this.action("Edit on timeline", "sliders-h", edit, false), el("a", { href: mediaUrl(source), download: name }, "Download"))];
  }

  // A button under an answer. It works once, unless `act` returns false.
  action(label, name, act, once = true) {
    const made = el("button", { type: "button", className: "vs-main", onclick: () => {
      const done = act() !== false && once;
      made.disabled = done;
      if (done) this.input.focus();
    } }, icon(name), label);
    return made;
  }

  say(text, error = false, more = {}) {
    this.post(this.chat, { role: "agent", text, error, ...more });
  }

  // ---------- the composer ----------

  controls() {
    const ready = this.input.value.trim() && !this.files.some((file) => file.busy);
    this.go.disabled = !this.work && !ready;
    this.go.replaceChildren(icon(this.work ? "stop" : "arrow-up"));
    this.go.title = this.go.ariaLabel = this.work ? "Stop" : "Send";
    this.film.ariaPressed = String(this.video);
    this.input.placeholder = this.work && this.work.chat !== this.chat ? "The agent is still answering in another chat" : this.video ? "Describe your video: who, where, what happens" : "Describe what you want to create or change";
    this.steady(() => this.chips.replaceChildren(...this.files.map((file) => el("span", { className: "vs-chip" }, icon(file.busy ? "spin pi-spinner" : file.kind === "image" ? "image" : file.kind === "video" ? "video" : "volume-up"), el("span", {}, file.name),
      button(`Remove ${file.name}`, "times", () => { this.files = this.files.filter((other) => other !== file); this.controls(); this.input.focus(); })))));
  }

  async attach(list, event) {
    const wanted = [...(list || [])].map((file) => [file, file.type.split("/")[0]]).filter(([, kind]) => ["image", "video", "audio"].includes(kind));
    if (!wanted.length) return;
    event?.preventDefault();
    const room = MAX_FILES - this.files.length;
    if (wanted.length > room) this.say(`One message takes ${MAX_FILES} files. I left out the last ${wanted.length - room}.`, true);
    await Promise.all(wanted.slice(0, room).map(async ([file, kind]) => {
      const entry = { name: file.name, kind, busy: true };
      this.files.push(entry);
      this.controls();
      try {
        const body = new FormData();
        body.append("image", file); // ComfyUI takes every kind of file under this name
        const { name, subfolder } = await (await checked(await reach("/upload/image", { method: "POST", body }))).json();
        Object.assign(entry, { name: subfolder ? `${subfolder}/${name}` : name, busy: false });
      } catch (error) {
        this.files = this.files.filter((other) => other !== entry);
        this.say(`${file.name} could not be attached: ${error.message}`, true);
      }
      this.controls();
    }));
  }

  setVideo(on) {
    this.video = on;
    this.setMode({}, false);
    this.options.hidden = !on || !this.quality;
    this.cast.hidden = !on;
    this.controls();
    if (on && !this.quality) this.start(); // they did not load with the page
    else this.checkModels();
  }

  // The options of "Video" come from the server
  async start() {
    let config;
    try {
      config = await (await call("config")).json();
    } catch (error) {
      this.strip.replaceChildren(el("span", {}, `Video Studio did not load: ${error.message}`), el("button", { type: "button", onclick: () => this.start() }, "Try again"));
      return;
    }
    const saved = load(CHOICES, {});
    const pick = (options, value) => el("select", { onchange: () => this.chosen() }, ...options.map(([key, label]) => el("option", { value: key, selected: key === value }, label)));
    const tick = (value) => el("input", { type: "checkbox", checked: value ?? true, onchange: () => this.chosen() });
    this.qualities = config.qualities;
    this.quality = pick(Object.entries(config.qualities).map(([key, { label }]) => [key, label]), saved.quality || "small");
    this.shape = pick(config.shapes.map((shape) => [shape, SHAPES[shape]]), saved.shape);
    this.seconds = el("input", { type: "number", min: 1, max: config.max_seconds, step: 1, value: saved.seconds || 10, onchange: () => this.chosen() });
    this.music = tick(saved.music);
    this.beat = tick(saved.beat);
    this.voice = pick([["", "No voice"], ...config.voices.map((voice) => [voice, voice])], saved.voice);
    this.subtitles = tick(saved.subtitles);
    this.director = Object.entries(config.director).map(([key, { label, names }]) => [key, label, pick([["", "Auto"], ...names.map((name) => [name, name[0].toUpperCase() + name.slice(1)])], saved.direct?.[key])]);
    this.hint = el("p", {});
    this.beatRow = el("label", { className: "vs-check" }, this.beat, "Change shots on the beat");
    this.subtitlesRow = el("label", { className: "vs-check" }, this.subtitles, "Show the words as subtitles");
    this.summary = el("summary", {});
    const field = (label, control) => el("label", { className: "vs-field" }, el("span", {}, label), control);
    this.options.replaceChildren(this.summary, field("Video model", this.quality), this.hint, field("Shape", this.shape), field("Length in seconds", this.seconds),
      el("label", { className: "vs-check" }, this.music, "Make background music"), this.beatRow, field("Voice-over (English)", this.voice), this.subtitlesRow,
      ...this.director.map(([, label, control]) => field(label, control)));
    this.chosen();
    this.setVideo(this.video);
    if (this.chat.messages.some(({ shots }) => shots)) this.draw(); // they need to know the models
  }

  get choices() {
    const seconds = Math.min(Number(this.seconds.max), Math.max(1, Math.round(this.seconds.valueAsNumber || 10)));
    return { quality: this.quality.value, shape: this.shape.value, seconds, music: this.music.checked, beat: this.beat.checked, voice: this.voice.value, subtitles: this.subtitles.checked,
      direct: Object.fromEntries(this.director.map(([key, , { value }]) => [key, value]).filter(([, value]) => value)) };
  }

  chosen() {
    const { quality, shape, seconds, music, voice, direct } = this.choices;
    this.seconds.value = seconds;
    save(CHOICES, this.choices);
    this.beatRow.hidden = !music;
    this.subtitlesRow.hidden = !voice;
    this.hint.textContent = this.qualities[quality].about;
    this.summary.textContent = [`${seconds} s`, SHAPES[shape].split(" ")[0], this.qualities[quality].label.split(":")[0], music && "music", voice && `voice ${voice}`, ...Object.values(direct)].filter(Boolean).join(" · ");
    this.checkModels();
  }

  // ---------- the models ----------

  get wanted() {
    if (!this.video || !this.quality) return { tools: [this.mode.brain === "auto" ? "assistant" : `assistant_${this.mode.brain}`] };
    const { quality, music, voice } = this.choices;
    return { quality, music, tools: voice ? ["voice"] : [] };
  }

  async checkModels() {
    clearTimeout(this.timer);
    if (!this.state.open) return;
    const wanted = this.wanted, again = (label, act) => el("button", { type: "button", onclick: act }, label);
    try {
      const { files, download } = await (await call("models", wanted)).json();
      if (JSON.stringify(wanted) !== JSON.stringify(this.wanted)) return; // an older answer
      const missing = files.filter((file) => !file.installed);
      this.steady(() => this.strip.replaceChildren(...(download.running ? [el("span", {}, download.message)] : missing.length ? [
        el("details", {}, el("summary", {}, this.video ? `This video needs ${missing.length} more model file${missing.length > 1 ? "s" : ""}.` : BRAINS[this.mode.brain][3]), el("ul", {}, ...missing.map((file) => el("li", {}, file.name)))),
        again("Download", async () => {
          await call("download", wanted).catch((error) => this.say(error.message, true));
          this.checkModels();
        })] : []), ...(download.error && missing.length ? [el("span", { className: "vs-error" }, download.error)] : [])));
      if (download.running) this.timer = setTimeout(() => this.checkModels(), 2000);
    } catch (error) {
      this.steady(() => this.strip.replaceChildren(el("span", { className: "vs-error" }, `Could not check the models: ${error.message}`), again("Try again", () => this.checkModels())));
    }
  }

  // ---------- the work ----------

  async send(text = this.input.value.trim(), video = this.video) {
    if (this.work || !text || this.files.some((file) => file.busy)) return;
    const { chat, files } = this;
    const said = chat.messages.filter((message) => message.text && !message.error).slice(-8).map(({ role, text, files }) => ({ role, text: `${files?.length ? `(With the files ${names(files)}) ` : ""}${text}` }));
    const recent = files.length ? files : chat.messages.findLast((message) => message.files?.length)?.files || []; // "build a workflow with it"
    const shown = (list) => list.filter(({ kind, unread }) => kind === "image" && !unread).map(({ name }) => name), now = shown(files);
    const pictures = (now.length ? now : shown(chat.messages.slice(-8).flatMap((message) => message.files || []))).filter((name, i, all) => all.lastIndexOf(name) === i).slice(-MAX_PICTURES);
    for (const message of chat.messages.filter((other) => other.actions?.length && !other.job && !other.waiting)) { // "Run" belongs to the newest answer
      message.actions = [];
      this.update(chat, message);
    }
    this.post(chat, { role: "user", text, files: files.map(({ name, kind }) => ({ name, kind })) });
    if (text === this.input.value.trim()) this.input.value = "";
    this.files = [];
    this.typed = false;
    return this.answer(chat, () => (video ? this.makeVideo(text, files) : this.help(text, said, files, recent, pictures)));
  }

  // A new answer in the chat, that `act` works on
  async answer(chat, act, again) {
    const stop = new AbortController(), started = Date.now(), answer = { role: "agent", text: "", steps: [], busy: true, actions: [] };
    this.work = {
      chat, answer,
      signal: stop.signal,
      stop: () => stop.abort(new Error("Stopped.")),
      step: (...steps) => { answer.steps.push(...steps); this.update(chat, answer); },
    };
    this.controls();
    this.input.focus(); // or the keyboard would go to the canvas, because the pressed button is another one now or gone
    this.post(chat, answer);
    const clock = setInterval(() => { answer.clock.textContent = `${Math.round((Date.now() - started) / 1000)} s`; }, 1000);
    try {
      await act();
    } catch (error) {
      Object.assign(answer, { text: [answer.text, error.message].filter(Boolean).join("\n\n"), error: error !== stop.signal.reason, lack: lacking(error, again) });
    }
    clearInterval(clock);
    this.work = null;
    Object.assign(answer, { busy: false, unfolded: undefined, seconds: Math.max(1, Math.round((Date.now() - started) / 1000)) });
    this.update(chat, answer);
    if (document.activeElement === this.go) this.input.focus();
    this.controls();
    if (!stop.signal.aborted) this.tell(chat, answer.error ? "error" : "success", answer.error ? "The agent could not do that" : "The agent has answered");
    return !answer.error;
  }

  // Tells why nothing happened; false keeps the button that was pressed
  notice(summary, severity = "warn") {
    app.extensionManager.toast.add({ severity, summary, life: 5000 });
    return false;
  }

  // Only when the user cannot see the chat
  tell(chat, severity, summary) {
    if (chat.gone || (this.state.open && chat === this.chat)) return;
    app.extensionManager.toast.add({ severity, summary, detail: this.state.open ? `It is in the chat “${chat.title}”.` : "Open the Agent to read more.", life: 6000 });
  }

  async help(text, history, files, recent, pictures) {
    const { chat, answer, step, signal } = this.work;
    let place = here();
    const graph = readGraph(place);
    const count = Object.keys(graph).length;
    step(count ? `Read the workflow (${count} node${count > 1 ? "s" : ""})` : "The canvas is empty", `Asked the model${pictures.length ? ` about ${pictures.join(", ")}` : ""}. The first answer takes longer, because the model has to load.`);
    const question = { request: text, history, files: files.map((file) => file.name), selected: selected(), pictures, brain: this.mode.brain };
    let found = await runJob("chat", { ...question, graph, problem: problem() }, signal);
    for (const message of chat.messages) {
      for (const file of message.files || []) {
        if (!file.unread && found.unread.includes(file.name)) file.unread = message.at = Date.now(); // it is told once, also in another tab
      }
    }
    const template = found.ops.find(({ op }) => op === "open_template"), facts = [], list = (notes) => notes.map((note) => `- ${note}`).join("\n");
    let waiting = [];
    const missing = () => (here().workflow === place.workflow ? (waiting = unfilled()) : waiting); // the user can look at another workflow meanwhile
    const summary = () => { // of a ready-made workflow
      const names = template ? missing() : [];
      return [...facts, names.length && `- **Still to do:** choose your own file in ${names.join(" and ")}.`].filter(Boolean).join("\n");
    };
    if (template) {
      await openTemplate(template);
      step(`Opened the ready-made workflow “${template.title}” in a new tab`);
      place = here();
      const { placed, left } = await placeFiles(recent.filter(({ name, unread }) => !unread && !found.unread.includes(name)), place);
      if (placed.length) step(`Put in ${placed.join(", ")}`);
      facts.push(`- **Workflow:** ${template.title}`);
      if (template.size) facts.push(`- **Model files:** about ${template.size} GB.${template.size > template.memory ? ` That is more than the ${template.memory} GB of memory here, so it can be very slow or fail.` : ""} ComfyUI shows at the top right which ones are missing.`);
      if (placed.length) facts.push(`- **Your files:** ${placed.join(", ")}`);
      if (left.length && files.length) facts.push(`- **Not used:** ${left.join(", ")}. This workflow has no place for ${left.length > 1 ? "them" : "it"}.`);
      if (template.size > template.memory) await noteBig();
      answer.text = [found.reply, list(found.notes), summary(), `I have not run it. ${KEPT}`].filter(Boolean).join("\n\n"); // stays if the next question fails or is stopped
      answer.actions = [this.run(place)];
      step("Asked the model to put in your words");
      const { notes, unread } = found; // of the first answer
      found = await runJob("chat", { ...question, pictures: pictures.filter((name) => !unread.includes(name)), files: [], graph: readGraph(place), selected: [], opened: template.name }, signal);
      found.notes.unshift(...notes);
      found.unread.push(...unread);
    }
    const idea = found.ops.find(({ op }) => op === "make_video");
    if (idea) {
      answer.text = [found.reply, list(found.notes), `The idea for the video: ${idea.request}`].filter(Boolean).join("\n\n");
      const seen = (list) => list.filter(({ name, unread }) => !unread && !found.unread.includes(name)), make = (label, own, named) => this.action(label, "video", () => {
        if (this.work || this.files.some((file) => file.busy)) return this.notice("Wait until the agent is ready");
        if (named && this.quality && !this.qualities[this.choices.quality].picture) return this.notice(`Press Video and choose a video model that can start from a picture, like ${Object.values(this.qualities).find(({ picture }) => picture).label.split(":")[0]}`);
        const before = this.video, box = this.files;
        if (this.quality) {
          this.seconds.value = idea.seconds;
          this.chosen();
        }
        this.setVideo(true);
        if (named || !box.length) this.files = own;
        this.send(idea.request, true).then((good) => good && this.setVideo(before)); // the next message is a question again
        if (!named) return;
        this.files = box; // it waits for the next message
        this.controls();
      });
      // A picture of an earlier question may be meant or not, so the user decides
      const earlier = !files.length && seen(recent).find((file) => canStart(file) && pictures.includes(file.name));
      answer.actions = [make(`Make this video (${idea.seconds} seconds)`, seen(files)), ...(earlier ? [make(`Start it from ${earlier.name}`, [earlier], true)] : [])];
      return;
    }
    const changes = found.ops.filter(({ op }) => op !== "run");
    const finish = async () => {
      answer.waiting = undefined;
      const { done, failed, notes, changed: edited } = await applyOps(changes, place), changed = edited || template;
      const skipped = [...found.notes, ...notes, ...failed.map((why) => `Not done: ${why}.`)];
      const reply = changes.length && !done.length ? "I could not make this change." : found.reply;
      const ready = changed || found.ops.length > changes.length, empty = missing();
      const stay = found.notes.length > found.unread.length || failed.length ? "not everything worked out"
        : empty.length ? `nobody has chosen the file in ${empty.join(" and ")} yet. Choose one, or press Run if the one it shows is right`
          : (template ? template.size > template.memory : await tooBig()) ? "it needs more memory than there is here" : "";
      const tell = (end) => {
        answer.text = [reply, list(skipped), summary(), [end, template ? KEPT : changed && UNDO].filter(Boolean).join(" ")].filter(Boolean).join("\n\n");
      };
      tell(changed && "I have not run it.");
      answer.actions = ready ? [this.run(place)] : [];
      if (ready && this.mode.run === "auto") {
        if (!stay) { // what the chat shows on the way
          answer.actions = [];
          tell("I am starting it.");
        }
        const { started, said } = stay ? { said: `I have not started it: ${stay}.` } : await this.launch(place, signal).catch((error) => ({ said: `I could not start it: ${error.message}` }));
        if (!started) answer.actions = [this.run(place)];
        tell(said);
      }
      step(...done);
    };
    if (changes.length && here().workflow !== place.workflow) {
      const why = template ? `${answer.text}\n\nYour words are not in it yet, because you opened another workflow.` : "You opened another workflow while I was working, so I have changed nothing yet.";
      answer.text = `${why} Go back to “${place.name}” and press Apply.`;
      answer.waiting = `${why} Please ask again.`; // what is kept: the button is gone when the page is loaded again
      answer.actions = [this.action("Apply", "check", () => this.at(place, finish)), ...answer.actions];
      return;
    }
    await finish();
  }

  // Does something only while the workflow it belongs to is open
  at(place, act) {
    return here().workflow === place.workflow ? act() : this.notice(`Go back to “${place.name}” first`);
  }

  // Starts the workflow for "Auto-run". ComfyUI's page tells what became of a run that has an id: "accepted", "rejected", or "unknown" when the answer got lost.
  async launch(place, signal) {
    const not = (why) => ({ said: `I have not started it: ${why}.` }), front = () => here().workflow === place.workflow;
    const { output } = await app.graphToPrompt(), kinds = window.LiteGraph.registered_node_types, id = window.LiteGraph.uuidv4();
    if (signal.aborted) return not("you stopped me");
    if (Object.values(output).some((node) => kinds[node.class_type]?.nodeData?.api_node)) return not("it has a node that costs credits");
    if (!front()) return not("you opened another workflow");
    const known = api.clientId;
    api.clientId ||= id; // without a live connection, which Colab can block, ComfyUI's page takes no run with an id
    let fault = "", state;
    const told = new Promise((settle) => {
      (async () => app.queuePrompt(0, 1, { submission: { promptId: id, prepare: (prompt) => prompt, settle } }))()
        .catch((error) => { fault = error.message; }) // of a node from an add-on, for example
        .then(() => app.queueSubmission?.processingQueue || settle()); // still busy: it comes behind another run
    });
    try {
      state = await orStop(told, signal, (late) => late !== "rejected" && cancel(id));
    } catch {
      const queue = app.queueSubmission?.queueItems || [], i = queue.findIndex(({ submission }) => submission?.promptId === id);
      if (i >= 0) queue.splice(i, 1); // it was not sent yet
      return not("you stopped me");
    } finally {
      if (api.clientId === id) api.clientId = known;
    }
    await pause(0); // for `fault`
    const unsure = "I do not know whether it has started, because ComfyUI does not answer. Look at its queue before you press Run.";
    if (state === "unknown") {
      const { status } = await api.fetchApi(`/jobs/${id}`, { signal: AbortSignal.any([signal, AbortSignal.timeout(20000)]) }).catch(() => ({}));
      if (signal.aborted) {
        cancel(id).catch(() => {}); // not waited for
        return { said: `You stopped me. ${unsure}` };
      }
      if (status === 404) return not("the connection broke off, and the run is not in ComfyUI's queue");
      state = status === 200 && "accepted";
    }
    if (state === "rejected") return not(front() ? ["ComfyUI did not take it", (fault || problem()).slice(0, 300)].filter(Boolean).join(": ") : "you opened another workflow");
    if (state !== "accepted") return { said: unsure };
    const left = front() && problem(true).slice(0, 300);
    return { started: true, said: left ? `I have started it, but ComfyUI left out a part: ${left}.` : "I have started it." };
  }

  // Without "Auto-run" the user starts the workflow: words inside a workflow somebody else made could have told the model to do it
  run(place) {
    return this.action("Run the workflow", "play", () => this.at(place, () => { app.queuePrompt(0); }));
  }

  async makeVideo(request, files) {
    const { answer, step, signal } = this.work;
    if (!this.quality) await this.start();
    if (!this.quality) throw new Error("The options did not load yet. Try again in a moment.");
    step("Asked the model to plan the shots. The first answer takes longer, because the model has to load.");
    const choices = this.choices, first = files.find(canStart), able = this.qualities[choices.quality].picture, left = files.filter((file) => file !== first || !able);
    const wanted = { request, ...choices, ...(first && able && { picture: first.name }) }, notes = [];
    if (first && able) notes.push(`The first shot starts from ${first.name}.`);
    if (left.length) notes.push(`Not used: ${names(left)}. ${able ? "A video can start from one picture." : `Only these video models can start from a picture: ${Object.values(this.qualities).filter(({ picture }) => picture).map(({ label }) => label.split(":")[0]).join(", ")}.`}`);
    if (this.mode.run === "auto") return this.produce(wanted, notes);
    const { plan, notes: said, size } = await runJob("plan", wanted, signal);
    answer.text = [`**${plan.title}**: these are the shots. Change what you like, then make the video.`, [...said, ...notes].map((note) => `- ${note}`).join("\n")].filter(Boolean).join("\n\n");
    answer.shots = { plan, size, wanted };
    step(`Planned ${plan.shots.length} shot${plan.shots.length > 1 ? "s" : ""}`);
  }

  // Builds the workflow of a video and starts it
  async produce(wanted, said = []) {
    const { chat, answer, step, signal } = this.work;
    const { plan, notes, workflow } = await runJob("create", wanted, signal);
    await app.loadApiJson(workflow, freeName(plan.title, "Video"));
    const prompt = await app.graphToPrompt(), id = window.LiteGraph.uuidv4();
    signal.throwIfAborted();
    notes.push(...said);
    answer.text = [`**${plan.title}** is being made. You can go on working; the video appears here when it is ready.`, plan.shots.map((shot, i) => `${i + 1}. ${shot.prompt}`).join("\n"), notes.map((note) => `- ${note}`).join("\n")].filter(Boolean).join("\n\n");
    answer.job = id;
    this.keep(chat); // before it is sent, so that the video finds its chat also when the page is loaded again right now
    try {
      await orStop(api.queuePrompt(0, prompt, { promptId: id }), signal, () => cancel(id));
    } catch (error) {
      if (signal.aborted || !(error instanceof TypeError)) { // a TypeError is a lost connection: the video can be in the queue
        Object.assign(answer, { text: "", job: undefined });
        throw signal.aborted ? error : new Error(`ComfyUI refused the workflow. ${error}`);
      }
    }
    step(`Planned ${plan.shots.length} shot${plan.shots.length > 1 ? "s" : ""}`, "Built the workflow in a new tab and started it");
    this.follow(chat, answer);
  }

  // Waits for a video, also after the page was loaded again
  follow(chat, answer) {
    const id = answer.job;
    let stopped = false;
    const halt = this.action("Stop the video", "stop", () => {
      stopped = true;
      cancel(id).catch((error) => {
        stopped = halt.disabled = false;
        this.post(chat, { role: "agent", text: `The video could not be stopped: ${error.message}`, error: true });
      });
    });
    answer.actions = [halt];
    const end = (act) => (value) => {
      answer.job = undefined;
      answer.actions = [];
      this.update(chat, answer);
      act(value);
    };
    finishedVideo(id).then(
      end((output) => {
        if (output) this.ready(chat, id, output);
        else this.finished(chat, id, { text: output === null || stopped ? "The video was stopped." : "ComfyUI does not know this video any more. If it was finished, it is in the folder output/video_studio. If not, please ask for it again." });
      }),
      end((error) => {
        if (this.finished(chat, id, { text: `The video failed: ${error.message}`, error: true })) this.tell(chat, "error", "The video failed");
      }));
  }

  // The end of a video or a download is told once, although more than one tab can wait for it
  finished(chat, id, message) {
    if (chat.messages.some(({ of }) => of === id)) return false;
    this.post(chat, { role: "agent", of: id, ...message });
    return true;
  }

  ready(chat, id, output) {
    if (chat.gone) { // the user has deleted the chat that asked
      if (chats().some(({ messages }) => messages.some(({ of }) => of === id))) return; // another browser tab has shown it
      chat = this.chat;
    }
    const [video] = output.images;
    const film = { timeline: JSON.parse(output.video_studio[0]), name: video.filename, source: `${video.subfolder}/${video.filename} [output]` };
    if (this.finished(chat, id, { text: "Your video is ready.", film })) this.tell(chat, "success", "Your video is ready");
  }
}
