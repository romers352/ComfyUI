// Loaded before the editor. The editor expects FableCut's own server at /api/...;
// this sends each of those requests to Video Studio inside ComfyUI instead.
"use strict";

const Studio = (() => {
  const BASE = "/api/video_studio/";
  const PART = 8 * 1024 * 1024; // proxies such as Colab's refuse very large requests
  const key = new URLSearchParams(location.search).get("project") || "";
  const send = window.fetch.bind(window);
  const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const studio = { key, pause, watch: null, onSaved: () => {}, onExported: () => {}, onOffline: () => {} };
  let opened;
  studio.opened = new Promise((resolve) => { opened = resolve; }); // whether the project could be loaded
  studio.uuid = () => crypto.randomUUID?.() || "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) => (c ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (c / 4)))).toString(16));

  // ---------- requests ----------

  // One lost request should not end long work: ask again while the server cannot be reached.
  // `patient` is for questions about work that goes on without us: those are repeated for ten minutes.
  studio.reach = async (path, { patient = false, tries = patient ? 300 : 7, ...init } = {}) => {
    for (let count = 1; ; count++) {
      try {
        const signal = patient ? AbortSignal.any([AbortSignal.timeout(30000), ...(init.signal ? [init.signal] : [])]) : init.signal;
        const response = await send(path.startsWith("/") ? path : BASE + path, { ...init, signal });
        if (response.status < 502) studio.onOffline(false);
        if (response.status < 502 || count >= tries) return response;
      } catch (error) {
        if (init.signal?.aborted) throw error;
        if (count >= tries) throw new Error("ComfyUI does not answer. It may have stopped.");
      }
      if (count > 2) studio.onOffline(true);
      await pause(2000);
    }
  };

  studio.json = async (path, init) => {
    const response = await studio.reach(path, init);
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      const problem = data?.error;
      throw Object.assign(new Error((typeof problem === "string" ? problem : problem?.message) || `The server answered ${response.status}`), { needs: data?.needs, missing: data?.missing, size: data?.size }); // models to download
    }
    return data;
  };

  studio.post = (path, body, init = {}) => studio.json(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), ...init });

  // Slow work runs as a job on the server; ask until it is done
  studio.runJob = async (path, body, init) => {
    const signal = path === "export/end" ? null : init?.signal; // an export has its own way to end
    signal?.throwIfAborted();
    const first = studio.post(path, body, signal ? { ...init, signal: undefined } : init); // it is not broken off: only its answer names the job that is to stop
    let answer = await (signal ? Promise.race([first, new Promise((_, stop) => signal.addEventListener("abort", () => {
      first.then(({ job }) => job && studio.post("stop", { job })).catch(() => {});
      stop(signal.reason);
    }))]) : first);
    while (answer.job) {
      await pause(1000);
      answer = await studio.json(`job/${answer.job}`, { ...init, patient: true });
    }
    return answer;
  };

  // Put a workflow into ComfyUI's queue under an id of our own, so a lost answer never starts it twice
  studio.queue = async (workflow, id) => {
    for (let left = 6; ; left--) {
      const response = await studio.reach("/api/prompt", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt: workflow, prompt_id: id }), tries: 1 }).catch(() => null);
      if (response?.ok) return;
      if (response && response.status < 502) throw new Error((await response.json().catch(() => null))?.error?.message || `The server answered ${response.status}`);
      if ((await studio.reach(`/api/jobs/${id}`, { patient: true })).ok) return; // it did arrive
      if (!left) throw new Error("ComfyUI does not take the work. It may have stopped.");
      await pause(2000);
    }
  };

  // A file in parts. `path(offset, last)` names the address of each part.
  studio.sendParts = async (blob, path, signal) => {
    let answer = {}, offset = 0;
    do {
      const last = offset + PART >= blob.size;
      answer = await studio.json(path(offset, last), { method: "POST", body: blob.slice(offset, offset + PART), signal });
      studio.watch?.moved();
      offset += PART;
    } while (offset < blob.size);
    return answer;
  };

  // ---------- the editor's requests ----------

  let release;
  const ready = new Promise((resolve) => { release = resolve; });
  studio.release = release; // the project is handed over once studio/pages.js has prepared the page

  const answer = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { "Content-Type": "application/json" } });
  const query = (url, name) => new URL(url, location.href).searchParams.get(name);

  // the user's own presets and templates
  const saved = (kind, check) => async (url, init) => {
    if (init?.method !== "POST") return answer((await studio.json(`saved/${kind}`)).map((item) => FableCutTemplates[check](item)).filter(Boolean));
    return answer(await studio.post(`saved/${kind}`, { item: FableCutTemplates.asSaved(Object.values(JSON.parse(init.body))[0], kind) }));
  };

  const requests = {
    async "/api/project"(url, init) {
      const saving = init?.method === "PUT";
      if (saving) {
        const response = await studio.reach(`projects/${encodeURIComponent(key)}`, init);
        studio.onSaved(response.ok || response.status === 409);
        return response;
      }
      const response = await studio.reach(`projects/${encodeURIComponent(key)}`, { cache: "no-store" }).catch(() => null);
      opened(!!response?.ok);
      await ready;
      return response || answer({ error: "ComfyUI does not answer" }, 507);
    },
    // thumbnails and sound pictures are made in the page, so only the export asks for the server's encoder
    "/api/export/ffmpeg": (url, init) => answer({ available: init?.cache !== "no-store" }),
    "/api/export/profiles": () => answer({
      default: "best",
      profiles: {
        best: { label: "MP4, best quality", description: "For YouTube and for keeping", jpegQuality: 0.98, extension: ".mp4" },
        small: { label: "MP4, smaller file", description: "For sending to other people", jpegQuality: 0.9, extension: ".mp4" },
      },
    }),
    "/api/export/presets": () => answer({ encoders: [], saved: {} }),
    "/api/export/begin": async (url, init) => answer(await studio.post("export/begin", JSON.parse(init.body), { signal: init.signal })),
    "/api/export/audio": async (url, init) => answer(await studio.sendParts(init.body, (offset) => `export/sound?id=${query(url, "id")}&offset=${offset}`, init.signal)),
    async "/api/export/end"(url, init) {
      if (query(url, "discard")) return answer(await studio.post("export/cancel", { id: query(url, "id") }));
      const { file, src } = await studio.runJob("export/end", { id: query(url, "id") }, { signal: init.signal });
      studio.onExported(file, src);
      return answer({ ok: true, src, outputs: [{ file, ok: true, src }] });
    },
    "/api/library": (url) => studio.reach(`library_list/${encodeURIComponent(query(url, "dir"))}`),
    "/api/media-info": (url, init) => studio.reach("media_info", init),
    async "/api/upload"(url, init) {
      const id = studio.uuid();
      const name = encodeURIComponent(query(url, "name"));
      return answer(await studio.sendParts(init.body, (offset, last) => `upload?id=${id}&name=${name}&offset=${offset}${last ? "&last=1" : ""}`, init.signal));
    },
    "/api/transcript": (url, init) => studio.reach(`transcript?src=${encodeURIComponent(query(url, "src"))}`, init && { ...init, headers: { "Content-Type": "application/json" } }),
    "/api/presets": saved("presets", "normalizePreset"),
    "/api/templates": saved("templates", "normalizeTemplate"),
    "/api/denoise": async (url, init) => answer(await studio.runJob("denoise", JSON.parse(init.body))),
    // asked for before a sequence is deleted
    "/api/versions": async () => answer({ version: { v: 1, name: "Backup", ...(await studio.post("backup", { id: key })) } }),
  };

  window.fetch = async (input, init) => {
    const url = typeof input === "string" ? input : input.url || String(input);
    if (!url.startsWith("/api/") || url.startsWith(BASE)) return send(input, init);
    const path = url.split("?")[0];
    if (!requests[path]) return answer({ error: "This is not part of Video Studio" }, 501);
    try {
      return await requests[path](url, init);
    } catch (error) {
      if (error.name === "AbortError") throw error;
      if (path === "/api/project" && init?.method === "PUT") studio.onSaved(false);
      return answer({ error: error.message }, 507); // 507 is the one answer after which the editor drops a failed upload
    }
  };

  // The editor listens for changes made by other programs. There are none here.
  window.EventSource = class extends EventTarget { close() {} };

  // The tablet layout has no place for the Assistant panel
  if (window.innerWidth >= 700) localStorage.setItem("fablecut-layout", "desktop");
  else localStorage.removeItem("fablecut-layout");
  return studio;
})();
