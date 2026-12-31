// The workflow that is open on the canvas: read it for the agent, and make the changes the agent suggests.
import { api } from "../../scripts/api.js";
import { app } from "../../scripts/app.js";
import { pause } from "./common.js";

// A name for a new tab. When the name is taken, ComfyUI loads the new workflow into the one that has it.
export function freeName(title, other) {
  const name = title.replace(/[\\/:*?"<>|]+/g, " ").trim() || other;
  let free = name;
  for (let i = 2; app.extensionManager.workflow.getWorkflowByPath(`workflows/${free}.json`); i++) free = `${name} (${i})`;
  return free;
}

// Where the user is: the workflow (it stays the same when it is saved, renamed, or closed and opened again), and the graph
// in it (the workflow itself, or a subgraph the user has opened)
export function here() {
  const workflow = app.extensionManager.workflow.activeWorkflow;
  return { workflow, get name() { return workflow?.filename; }, root: app.graph, graph: app.canvas.graph || app.graph };
}

// A node's settings and inputs by the name the agent uses. A subgraph shows settings of the nodes inside it under
// names such as "value_1", so there the agent gets the label that people see.
function places(node) {
  const found = new Map(), inside = node.isSubgraphNode?.(), items = [...(node.widgets || []), ...(node.inputs || []).filter((input) => !input.widget)];
  const taken = new Set(items.map((item) => item.name));
  for (const item of items) {
    const name = inside && item.label && !taken.has(item.label) ? item.label : item.name;
    taken.add(name);
    if (found.has(name)) continue;
    const isWidget = node.widgets?.includes(item);
    found.set(name, { widget: isWidget ? item : null, input: isWidget ? node.inputs?.find((input) => input.widget?.name === item.name) : item });
  }
  return found;
}

const loose = (values) => (Array.isArray(values) ? values : []);
const KINDS = { number: "FLOAT", slider: "FLOAT", toggle: "BOOLEAN" }; // for settings whose input takes anything

export function readGraph({ graph }) {
  const read = {};
  for (const node of graph.nodes) {
    const inputs = {}, spec = {};
    for (const [name, { widget, input }] of places(node)) {
      if (widget?.type === "button") continue;
      const link = input?.link == null ? null : graph.getLink(input.link);
      if (link) inputs[name] = [String(link.origin_id), link.origin_slot];
      else if (widget && ["string", "number", "boolean"].includes(typeof widget.value)) inputs[name] = widget.value;
      else if (widget && widget.type !== "combo" && !name.startsWith("$$")) inputs[name] = "set on the node"; // a drawing or a frame, for example
      if (node.type === "MarkdownNote") continue; // it loads pictures from the internet: words of the model could take the user's words there
      const type = (input?.type !== "*" && input?.type) || KINDS[widget?.type] || input?.type || "STRING";
      spec[name] = { type: widget?.type === "combo" ? "COMBO" : String(type), options: loose(widget?.options?.values), min: widget?.options?.min, max: widget?.options?.max };
    }
    const missing = !node.isVirtualNode && !window.LiteGraph.registered_node_types[node.type]; // its add-on is not installed
    read[node.id] = { type: node.isSubgraphNode?.() ? "Subgraph" : node.type, title: node.title, inputs, bypassed: node.mode === 4, muted: node.mode === 2, missing };
    if (node.isVirtualNode || missing) read[node.id].spec = { inputs: spec, outputs: (node.outputs || []).map((output) => String(output.type)) }; // the server does not know these
  }
  return read;
}

export const selected = () => Object.keys(app.canvas.selected_nodes || {});

// Why the last run failed, in words, or ""
export function problem(started = false) { // `started`: only what ComfyUI left out of the run it has just taken
  const { lastExecutionError: error, lastNodeErrors: refused } = app.extensionManager;
  if (error && !started) return `node ${error.node_id} (${error.node_type}): ${error.exception_message}`.trim().slice(0, 1500);
  return Object.entries(refused || {}).map(([id, { class_type: type, errors }]) => `node ${id} (${type}): ${errors.map(({ message, details }) => `${message}: ${details}`).join("; ")}`).join("\n").slice(0, 1500);
}

// Returns the value the node really took: ComfyUI rounds a size, for example
function setWidget(graph, node, name, value) {
  const widgetNamed = (wanted) => places(node).get(wanted)?.widget;
  // loras.1.strength needs a second row in the list called loras
  const [, list, row] = name.match(/^(.+)\.(\d+)\.[^.]+$/) || [];
  if (list && widgetNamed(list)?.value <= Number(row)) setWidget(graph, node, list, Number(row) + 1);
  const widget = widgetNamed(name);
  if (!widget) throw new Error(`${node.title} has no setting ${name}`);
  if (places(node).get(name).input?.link != null) throw new Error(`${name} of ${node.title} gets its value from another node`); // connected while the agent worked
  const values = widget.type === "combo" && widget.options?.values;
  if (Array.isArray(values) && !values.includes(value)) values.push(value); // a file that was added after the page was loaded
  widget.value = value;
  widget.callback?.(value, app.canvas, node);
  if (name === fileInput(node.type)) delete node.properties[UNCHOSEN];
  return (widgetNamed(name) || widget).value;
}

// New nodes stand to the right of the workflow, in the order in which they work
function arrange(graph, made, right, top) {
  const known = new Map();
  const depth = (node) => {
    if (!known.has(node)) {
      known.set(node, 0); // ends a circle
      known.set(node, Math.max(0, ...(node.inputs || []).map((input) => {
        const from = input.link != null && graph.getNodeById(graph.getLink(input.link)?.origin_id);
        return from && made.includes(from) ? depth(from) + 1 : 0;
      })));
    }
    return known.get(node);
  };
  const columns = Object.values(Object.groupBy(made, (node) => depth(node)));
  let x = right;
  for (const column of columns) {
    let y = top;
    for (const node of column) {
      node.pos = [x, y];
      y += node.size[1] + 70;
    }
    x += Math.max(...column.map((node) => node.size[0])) + 80;
  }
}

// What follows is one step for Ctrl+Z. Words the user has just typed into a node become a step of their own first.
function beginStep() {
  app.extensionManager.workflow.activeWorkflow?.changeTracker?.captureCanvasState?.();
  app.canvas.emitBeforeChange();
}

// The server has already checked these edits against the installed nodes. All of them together are one step for Ctrl+Z.
// Returns what was done, what failed and what came out differently, in words, and whether the workflow is another one now.
export async function applyOps(ops, { root: was, graph: open }) {
  const made = new Map(), done = [], failed = [], notes = [], all = { done, failed, notes, changed: false };
  if (!ops.length) return all;
  const root = app.graph, graph = open === was ? root : root.subgraphs.get(open.id); // Ctrl+Z makes new subgraphs, and opening it again a new workflow
  if (!graph) {
    failed.push("the subgraph is gone");
    return all;
  }
  const find = (id) => {
    const node = made.get(id) || graph.getNodeById(id) || graph.getNodeById(Number(id));
    if (!node) throw new Error(`node ${id} is gone`);
    return node;
  };
  const put = (node, name, value) => {
    const now = setWidget(graph, node, name, value);
    if (Math.abs(now - value) > 1e-9) notes.push(`${name} of ${node.title} is ${now}, because the node does not take ${value}.`);
    return now;
  };
  const work = {
    add({ id, type, values }) {
      const node = window.LiteGraph.createNode(type);
      if (!node) throw new Error(`this page does not know the node ${type}`);
      graph.add(node);
      made.set(id, node);
      markUnchosen(node);
      for (const [name, value] of Object.entries(values)) {
        try {
          put(node, name, value);
        } catch (error) { // the node is still of use
          failed.push(error.message);
        }
      }
      return `Added ${node.title}`;
    },
    set({ id, input, value }) {
      return `Set ${input} to ${String(put(find(id), input, value)).slice(0, 80)} on ${find(id).title}`;
    },
    remove({ id }) {
      const node = find(id);
      graph.remove(node);
      return `Removed ${node.title}`;
    },
    bypass({ id, on }) {
      find(id).mode = on ? 4 : 0;
      return `${on ? "Bypassed" : "Switched on"} ${find(id).title}`;
    },
    connect({ from, output, to, input }) {
      const source = find(from), target = find(to);
      const socket = places(target).get(input)?.input;
      let slot = target.inputs.indexOf(socket);
      // a growing list only shows its next free place
      const list = input.slice(0, input.lastIndexOf("."));
      if (slot < 0 && target.inputs.some((other) => other.name === list && other.type === "COMFY_AUTOGROW_V3")) {
        slot = target.inputs.findIndex((other) => other.link == null && other.name.startsWith(`${list}.`));
      }
      if (slot < 0 || !source.connect(output, target, slot)) throw new Error(`could not connect ${source.title} to ${input} of ${target.title}`);
      return `Connected ${source.title} to ${target.title}`;
    },
    async free_memory() {
      await api.fetchApi("/free", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ unload_models: true, free_memory: true }) });
      return "Freed the memory";
    },
  };
  const ends = graph.nodes.map((node) => node.pos[0] + node.size[0]), tops = graph.nodes.map((node) => node.pos[1]);
  beginStep();
  try {
    for (const op of ops.filter(({ op }) => work[op])) {
      try {
        done.push(await work[op.op](op));
        all.changed ||= op.op !== "free_memory";
      } catch (error) {
        failed.push(error.message);
      }
    }
    arrange(graph, [...made.values()], ends.length ? Math.max(...ends) + 80 : 0, tops.length ? Math.min(...tops) : 0);
  } finally {
    app.canvas.emitAfterChange();
  }
  graph.setDirtyCanvas(true, true);
  if (made.size && app.canvas.graph === graph) {
    app.canvas.selectNodes([...made.values()]);
    showAll();
  }
  return all;
}

// ComfyUI measures new nodes when it draws them, so this waits for two pictures
const showAll = () => requestAnimationFrame(() => requestAnimationFrame(() => app.extensionManager.command.execute("Comfy.Canvas.FitView")));

// Opens one of ComfyUI's ready-made workflows in a tab of its own; the workflow that was open keeps its tab
export async function openTemplate({ name, title }) {
  const response = await fetch(api.fileURL(`/templates/${encodeURIComponent(name)}.json`));
  if (!response.ok) throw new Error(`The ready-made workflow could not be loaded (${response.status}).`);
  await app.loadGraphData(await response.json(), true, true, freeName(title, "Workflow"), { openSource: "template" });
  showAll();
}

// A workflow that was kept in a file: as it was on the canvas, or only as it was run
export async function openWorkflow({ name, workflow, prompt }) {
  const title = freeName(name.replace(/\.\w+$/, ""), "Workflow");
  if (workflow) await app.loadGraphData(workflow, true, true, title);
  else await app.loadApiJson(prompt, title);
  showAll();
}

const LOADERS = { image: ["LoadImage", "image"], video: ["LoadVideo", "file"], audio: ["LoadAudio", "audio"] };

// ComfyUI shows some file in a new loader that nobody chose. The node remembers which one until the user takes another one or runs the
// workflow as it is. So Ctrl+Z, another tab, a subgraph and the next question know it too.
const UNCHOSEN = "video_studio_unchosen", LOADING = "Loading...";
const fileInput = (type) => {
  const { required, optional } = window.LiteGraph.registered_node_types[type]?.nodeData?.input || {};
  return Object.entries({ ...required, ...optional }).find(([, [kind, options]]) => kind !== "IMAGEUPLOAD" && Object.keys(options || {}).some((key) => key.endsWith("_upload")))?.[0];
};
const shownFile = (node) => places(node).get(fileInput(node.type));
function markUnchosen(node) {
  const { widget } = shownFile(node) || {};
  if (!widget) return;
  node.properties[UNCHOSEN] = widget.value ?? null;
  if (widget.value === LOADING) pause(200).then(() => node.graph && markUnchosen(node)); // its list comes from the server a moment later
}
// The file a loader will take, also when a subgraph (`hosts`, the nearest one first) shows this setting outside; undefined when another node gives it
function fileOf({ input, widget }, [host, ...outer]) {
  if (input?.link == null) return widget?.value ?? null;
  const link = host?.subgraph.getLink(input.link);
  return Number(link?.origin_id) === -10 ? fileOf([...places(host).values()].find((place) => place.input === host.inputs[link.origin_slot]) || {}, outer) : undefined;
}
const everyNode = (graph, on = () => true, hosts = []) => graph.nodes.filter(on).flatMap((node) => [[node, hosts], ...(node.isSubgraphNode?.() ? everyNode(node.subgraph, on, [node, ...hosts]) : [])]);
const marked = (on) => everyNode(app.graph, on).filter(([node]) => node.properties?.[UNCHOSEN] !== undefined);
const waiting = (on) => new Set(marked(on).filter(([node, hosts]) => [LOADING, fileOf(shownFile(node) || {}, hosts)].includes(node.properties[UNCHOSEN])).map(([node]) => node));

function forget(all) {
  const kept = all ? new Set() : waiting();
  for (const [node] of marked()) if (!kept.has(node)) delete node.properties[UNCHOSEN];
}
api.addEventListener("graphChanged", () => forget()); // ComfyUI takes this into the same step for Ctrl+Z
api.addEventListener("promptQueued", () => {
  forget(true);
  app.extensionManager.workflow.activeWorkflow?.changeTracker?.squashState?.();
});

// The names of the loaders that still need a file
export const unfilled = () => [...new Set([...waiting(({ mode }) => mode !== 2 && mode !== 4)].map(({ title }) => title))];

// The model files the open workflow really uses
export async function modelFiles() {
  const { output } = await app.graphToPrompt();
  return [...new Set(Object.values(output).flatMap(({ inputs }) => Object.values(inputs)).filter((value) => /\.(safetensors|sft|gguf|ckpt|pt2?|pth|bin|pkl)$/i.test(value)))];
}

// Puts the attached files into the loader nodes, in reading order: the first frame stands above or left of the last one.
// Returns the names that found a place and the names that did not.
export async function placeFiles(files, { root, workflow }) {
  const placed = [], left = [], chosen = [];
  const { output } = await app.graphToPrompt(root); // what really runs: some loaders only feed nodes that are switched off
  const fed = new Set(Object.values(output).flatMap(({ inputs }) => Object.values(inputs).filter(Array.isArray).map(([id]) => id)));
  for (const [kind, [type, input]] of Object.entries(LOADERS)) {
    const mine = files.filter((file) => file.kind === kind);
    for (const node of root.nodes.filter((other) => other.type === type && fed.has(String(other.id))).sort((a, b) => a.pos[1] - b.pos[1] || a.pos[0] - b.pos[0])) {
      markUnchosen(node);
      if (mine.length) chosen.push([node, input, mine.shift().name]);
    }
    left.push(...mine.map((file) => file.name));
  }
  workflow.changeTracker?.reset(root.serialize()); // the marks belong to the workflow as it was opened: they are no step for Ctrl+Z
  if (!chosen.length) return { placed, left };
  beginStep(); // or ComfyUI puts the example file back with the next Ctrl+Z
  try {
    for (const [node, input, name] of chosen) {
      setWidget(root, node, input, name);
      placed.push(name);
    }
  } finally {
    app.canvas.emitAfterChange();
  }
  return { placed, left };
}
