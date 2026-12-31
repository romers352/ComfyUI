// Shared by the agent and the icon: page elements, the server, and the door to the timeline editor.
import { api } from "../../scripts/api.js";

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key in node) node[key] = value;
    else if (value !== null) node.setAttribute(key, value);
  }
  node.append(...children.filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}

export const icon = (name) => el("i", { className: `pi pi-${name}`, "aria-hidden": "true" });

export const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function checked(response) {
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}));
    throw Object.assign(new Error(problem.error?.message || problem.error || `The server answered ${response.status}`), { needs: problem.needs, size: problem.size }); // models to download
  }
  return response;
}

// A lost connection is a TypeError with other words in each browser
export const reach = (path, options) => api.fetchApi(path, options).catch((error) => { throw error instanceof TypeError ? new Error("The connection to ComfyUI was lost. Try it again.") : error; });

export async function call(path, body) {
  return checked(await reach(`/video_studio/${path}`, body && {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }));
}

// Waits for `promise`, but only until `signal` is aborted. What comes after that goes to `late`.
export function orStop(promise, signal, late) {
  return Promise.race([promise, new Promise((_, no) => signal?.addEventListener("abort", () => no(signal.reason)))]).catch((error) => {
    if (signal?.aborted) promise.then(late).catch(() => {});
    throw error;
  });
}

// One lost request should not end the wait for a long job
async function ask(path, signal, tries = 100) { // five minutes
  for (let left = tries; left; left--) {
    const response = await api.fetchApi(path, { signal }).catch(() => null);
    signal?.throwIfAborted();
    if (response && response.status < 502) return response;
    await pause(3000);
  }
  throw new Error("ComfyUI does not answer. It may have stopped.");
}

// Slow work runs as a job on the server; ask until it is done. Aborting `signal` stops the job too.
export async function runJob(path, body, signal) {
  signal?.throwIfAborted();
  let answer = await orStop(call(path, body).then((response) => response.json()), signal, ({ job }) => job && call("stop", { job }));
  while (answer.job) {
    const { job } = answer;
    await pause(1000);
    try {
      answer = await (await checked(await ask(`/video_studio/job/${job}`, signal))).json();
    } finally {
      if (signal?.aborted) call("stop", { job }).catch(() => {}); // not waited for: the server may be gone
    }
  }
  signal?.throwIfAborted();
  return answer;
}

// Wait for a queued workflow and return the finished video, null when it was cancelled, or undefined when ComfyUI does not have it (any more).
// Colab can block the live connection, so this never relies on its events. A connection that is gone does not end the video, so it waits for it.
export async function finishedVideo(id, result = "video_studio") {
  for (let tries = 10, waited = false; ; await pause(1000)) {
    const response = await ask(`/jobs/${id}`, null, Infinity);
    if (response.status === 404) { // a page that was loaded again can ask before the video is in the queue
      if (!--tries) return waited ? null : undefined; // taken out of the queue, that leaves no trace
      continue;
    }
    tries = 1;
    const job = await (await checked(response)).json();
    waited = job.status === "pending";
    if (job.status === "cancelled") return null;
    if (job.status === "failed") throw new Error(job.execution_error?.exception_message || "See the ComfyUI log.");
    if (job.status === "completed") return Object.values(job.outputs).find((output) => output[result]);
  }
}

export function mediaUrl(source) {
  const [, path, type] = source.match(/^(.*?)(?: \[(output|input|temp)\])?$/);
  const cut = path.lastIndexOf("/");
  return api.apiURL(`/view?${new URLSearchParams({ filename: path.slice(cut + 1), subfolder: path.slice(0, Math.max(0, cut)), type: type || "input" })}`);
}

// ---------- the timeline editor: a page of its own, shown over ComfyUI ----------

const editor = el("dialog", { className: "vs-editor", ariaLabel: "Video Studio editor" });
editor.addEventListener("cancel", (event) => event.preventDefault()); // Escape must not throw away an unsaved change
editor.addEventListener("close", () => { if (editor.firstChild) editor.showModal(); });
window.addEventListener("message", ({ origin, source, data }) => {
  if (origin !== location.origin || !editor.firstChild || source !== editor.firstChild.contentWindow || !["video_studio.close", "video_studio.workflow"].includes(data?.type)) return;
  editor.replaceChildren();
  editor.close();
  if (data.type === "video_studio.workflow") window.dispatchEvent(new CustomEvent("video_studio.workflow", { detail: data }));
});

export function openProject(id) {
  const frame = el("iframe", { src: `/video_studio/editor/index.html?project=${encodeURIComponent(id)}`, title: "Video Studio editor", allow: "fullscreen; clipboard-write" });
  frame.addEventListener("load", () => frame.contentWindow.focus());
  if (!editor.isConnected) document.body.append(editor);
  editor.replaceChildren(frame);
  if (!editor.open) editor.showModal();
}

export const newProject = async (body) => (await (await call("projects", body)).json()).id;

let opening = null; // two quick clicks must not start two edits

// The edit that was changed last. The first time there is none, so an empty one is made.
export const openEditor = () => (opening ||= (async () => {
  const [last] = await (await call("projects")).json();
  openProject(last ? last.id : await newProject({}));
})().finally(() => { opening = null; }));
