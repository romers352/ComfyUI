"""The agent: asks a local open model through ComfyUI's own queue, and checks what it suggests for the open workflow."""
import asyncio
import functools
import json
import logging
import os
import random
import re
import time
import uuid

import execution
import folder_paths
import nodes
import numpy as np
from PIL import Image, ImageOps
from app.frontend_management import FrontendManager
from comfy import model_management
from server import PromptServer

from . import models, timeline as tl
from .plan import MAX_TOTAL, _text, json_objects, read_reply

TIMEOUT = 1800  # the question waits behind any running job
MAX_NODES = 14
MAX_TEMPLATES = 8
MAX_PICTURES = 4
BRAINS = {"auto": (models.BRAIN_LARGE, models.BRAIN_SMALL), "small": (models.BRAIN_SMALL,), "large": (models.BRAIN_LARGE,)}  # the first one that is installed
MAX_WHOLE = 2 ** 53 - 1  # a browser rounds larger whole numbers
stopped = set()  # questions the user stopped, until they are out of ComfyUI's history

CHAT_SYSTEM = """You are the agent inside ComfyUI, where connected nodes make pictures, videos, sound and 3D. You help the user with the open workflow. Answer with one JSON object and nothing else:
{"reply": "what you did, or the answer", "ops": [ ... ]}
Allowed ops:
{"op": "add", "id": "new1", "type": "KSampler", "values": {"steps": 20}}
{"op": "set", "id": "3", "input": "steps", "value": 30}
{"op": "connect", "from": "4", "output": 0, "to": "3", "input": "model"}
{"op": "remove", "id": "7"}
{"op": "bypass", "id": "7", "on": true}
{"op": "open_template", "name": "a name from the list of ready-made workflows"}
{"op": "make_video", "request": "A lost robot finds a garden on Mars, hopeful, soft light", "seconds": 10}
{"op": "run"}
{"op": "free_memory"}
Rules:
- The user wants a new workflow: use open_template, alone. Choose the one that does what the user asks and fits this computer.
- The user wants a finished film from an idea, with several shots and music: use make_video, alone. "request" describes the whole film.
- The user wants a change: use add, set, connect, remove and bypass. Change as little as possible. Only use node types, inputs and outputs from the lists below. Outputs are numbered from 0. An output can only go to an input of the same type.
- The user asks a question: answer it in "reply" and leave "ops" empty.
- "run" asks for the workflow to be started; the page then does it or shows the user a button. You cannot stop a run: the user does that with ComfyUI's own button. You see the pictures the user attached, but no videos and never the results, so never say that something was made, run, stopped or downloaded. A missing model file: the user can download it with ComfyUI's own message at the top right.
- "reply" is short and plain, in the language of the user. It may use **bold** and lines that start with "- "."""


class AssistantError(Exception):
    pass


class NoBrain(AssistantError, models.Needed):
    pass


def _flat(picture):
    """A picture as normal RGB, with all that a person sees in it."""
    if picture.mode.startswith("I"):  # 16 bits for each point, as in scans and depth maps: Pillow would make nearly all of it white
        picture = picture.convert("I").point(lambda value: value * (1 / 256)).convert("L")
    if picture.has_transparency_data:
        picture = picture.convert("RGBA")
        light, solid = np.moveaxis(np.asarray(picture.convert("LA"), dtype=np.float32), -1, 0)
        ground = min((255, 128, 0), key=lambda shade: solid[abs(light - shade) < 48].sum())  # the first one that hides the least of what is drawn on nothing
        picture = Image.alpha_composite(Image.new("RGBA", picture.size, (ground,) * 3), picture)
    return picture.convert("RGB")


def look(names):
    """Small upright copies of pictures, for the model. Returns ({name: copy}, notes about the ones nobody can read)."""
    seen, notes = {}, []
    for name in names:
        try:
            with Image.open(folder_paths.get_annotated_filepath(name)) as picture:
                copy = _flat(ImageOps.exif_transpose(picture))  # a moving picture shows its first moment
            copy.thumbnail((1024, 1024))
            target = f"video_studio_{uuid.uuid4().hex}.png"
            copy.save(os.path.join(folder_paths.get_temp_directory(), target), compress_level=1)
            seen[name] = f"{target} [temp]"
        except Exception as error:  # a damaged file can fail in any way
            logging.info("Video Studio could not open the picture %r: %s", name, error)
            notes.append(f"I could not look into {_text(name, 80, 'a picture')}.")
    return seen, notes


async def ask(system, question, max_length=2048, pictures=(), brain="auto"):
    """One question to the local model. It runs in the normal queue, so ComfyUI manages the memory."""
    names = [os.path.basename(path) for folder, _, path in BRAINS[brain] if models.installed(folder, path)]
    if not names:
        text = "The assistant model is not installed yet. Press Download first." if brain == "auto" else f"The {brain} model is not installed yet. Press Download, or choose another model."
        raise NoBrain(BRAINS[brain][-1:], text, tools=["assistant" if brain == "auto" else f"assistant_{brain}"])
    prompt = {
        "1": {"class_type": "CLIPLoader", "inputs": {"clip_name": names[0], "type": "ltxv", "device": "default"}},
        "2": {"class_type": "TextGenerateV2", "inputs": {
            "clip": ["1", 0], "prompt": question, "system_prompt": system, "max_length": max_length, "thinking": False,
            "sampling_mode": "on", "sampling_mode.temperature": 0.5, "sampling_mode.top_k": 64, "sampling_mode.top_p": 0.95, "sampling_mode.min_p": 0.05,
            "sampling_mode.repetition_penalty": 1.0, "sampling_mode.presence_penalty": 0.0, "sampling_mode.seed": random.getrandbits(48),
        }},
        "3": {"class_type": "PreviewAny", "inputs": {"source": ["2", 0]}},
    }
    for i, name in enumerate(pictures, 1):
        prompt[f"picture{i}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        prompt["2"]["inputs"][f"images.image{i}"] = [f"picture{i}", 0]
    server, prompt_id = PromptServer.instance, str(uuid.uuid4())
    valid, error, outputs, node_errors = await execution.validate_prompt(prompt_id, prompt, None)
    if not valid:
        logging.error("Video Studio assistant workflow is not valid: %s %s", error, node_errors)
        raise AssistantError("The assistant could not start. See the ComfyUI log.")
    for old in [key for key in stopped if server.prompt_queue.get_history(prompt_id=key)]:
        server.prompt_queue.delete_history_item(old)
        stopped.remove(old)
    number = -server.number
    server.number += 1
    server.prompt_queue.put((number, prompt_id, prompt, {"create_time": int(time.time() * 1000)}, outputs, {}))
    deadline, done = time.monotonic() + TIMEOUT, None
    try:
        while True:
            there = any(item[1] == prompt_id for items in server.prompt_queue.get_current_queue_volatile() for item in items)  # looked at first: a question goes from the queue to the history
            if done := server.prompt_queue.get_history(prompt_id=prompt_id).get(prompt_id):
                break
            if not there:
                raise AssistantError("The question was taken out of ComfyUI's queue. Ask it again.")
            if time.monotonic() > deadline:
                raise AssistantError("The assistant took too long. Try again when the queue is empty.")
            await asyncio.sleep(0.3)
    finally:
        if not done and not server.prompt_queue.delete_queue_item(lambda item: item[1] == prompt_id):  # too late, or stopped by the user
            server.prompt_queue.interrupt_if_running(prompt_id)
            stopped.add(prompt_id)
    server.prompt_queue.delete_history_item(prompt_id)
    if "3" not in done["outputs"]:
        raise AssistantError("The assistant stopped before it finished. See the ComfyUI log.")
    return done["outputs"]["3"]["text"][0]


def _open(specs, values, prefix=""):
    """Flatten input specs to {name: (type, options)}. `values` says which options are chosen; None opens every option."""
    found = {}
    for group in ("required", "optional"):
        for name, spec in (specs.get(group) or {}).items():
            path, io_type, options = prefix + name, spec[0], spec[1] if len(spec) > 1 else {}
            if isinstance(io_type, (list, tuple)):
                found[path] = ("COMBO", options | {"options": list(io_type)})
            elif io_type == "COMFY_MATCHTYPE_V3":
                found[path] = (options["template"]["allowed_types"], options)
            elif io_type == "COMFY_DYNAMICCOMBO_V3":
                choices = {getattr(choice["key"], "value", choice["key"]): choice["inputs"] for choice in options["options"]}  # some keys are enums
                found[path] = ("COMBO", {"options": list(choices)})
                picked = None if values is None else values.get(path)
                chosen = choices if values is None else [picked if isinstance(picked, (str, int, float)) else next(iter(choices), None)]
                for key in chosen:
                    for child, (child_type, child_options) in _open(choices.get(key, {}), values, f"{path}.").items():
                        used_by = found[child][1]["used_by"] if child in found else []
                        found[child] = (child_type, child_options | {"used_by": [*used_by, key]})
            elif io_type == "COMFY_AUTOGROW_V3":
                template = options["template"]
                names = template.get("names") or [f"{template['prefix']}{i}" for i in range(template["max"])]
                item = next(spec for group in template["input"].values() for spec in group.values())
                found |= _open({"optional": dict.fromkeys(names, item)}, values, f"{path}.")
            elif io_type == "COMFY_DYNAMICGROUP_V3":
                for row in range(options["max"]):
                    found |= _open(options["template"], values, f"{path}.{row}.")
            else:
                found[path] = (io_type, options)
                if options.get("control_after_generate", not prefix and name in ("seed", "noise_seed")):  # the page adds this setting below a seed
                    found[f"{prefix}control_after_generate"] = ("COMBO", {"options": ["fixed", "increment", "decrement", "randomize"]})
    return found


def inputs_of(kind, values):
    return _open(nodes.NODE_CLASS_MAPPINGS[kind].INPUT_TYPES(), values)


def outputs_of(kind):
    # a node with a match type gives back the kind of data it was given
    matched = next((options["template"]["allowed_types"] for _, options in inputs_of(kind, None).values() if "allowed_types" in (options.get("template") or {})), "*")
    return [matched if output == "COMFY_MATCHTYPE_V3" else str(output) for output in nodes.NODE_CLASS_MAPPINGS[kind].RETURN_TYPES or ()]


def _inputs(node):
    return node["spec"]["inputs"] if "spec" in node else inputs_of(node["type"], node["inputs"])


def _outputs(node):
    return node["spec"]["outputs"] if "spec" in node else outputs_of(node["type"])


def _describe(kind, inputs, outputs):
    parts, seen = [], set()
    for name, (io_type, options) in inputs.items():
        family = re.sub(r"\d+", "#", name)
        if family in seen and "." in name:
            continue  # images.image0 stands for the whole growing list
        seen.add(family)
        choices = options.get("options") or []
        text = f"{name}: one of {', '.join(map(str, choices[:12]))}" if io_type == "COMBO" else f"{name}: {io_type}"
        parts.append(text + (f" (only for {', '.join(map(str, options['used_by'][:4]))})" if "used_by" in options else ""))
    return f"{kind} ({'; '.join(parts)[:1500]}) -> {', '.join(f'{i} {name}' for i, name in enumerate(outputs)) or 'nothing'}"


def describe_type(kind):
    return _describe(kind, inputs_of(kind, None), outputs_of(kind))


def _words(request):
    return set(re.findall(r"[a-z0-9]{3,}|\d[a-z]", request.lower())) - {"add", "node", "nodes", "the", "and", "with", "connect", "set", "make", "change", "remove", "for", "into", "from", "this", "that", "what", "why", "how", "does", "want", "use", "please", "can", "you", "workflow", "build", "create", "generate"}


def _paid(kind):
    """Nodes of online services, and the helpers that only prepare data for them."""
    cls = nodes.NODE_CLASS_MAPPINGS[kind]
    return getattr(cls, "API_NODE", False) or str(getattr(cls, "CATEGORY", "")).startswith("partner/")


def find_types(request, limit=MAX_NODES):
    """Node types whose names match words in the request, best first."""
    words = _words(request)
    words |= {SAME[word] for word in words if word in SAME}
    scores = {}
    for kind, cls in nodes.NODE_CLASS_MAPPINGS.items():
        if _paid(kind):
            continue
        title = f"{kind} {nodes.NODE_DISPLAY_NAME_MAPPINGS.get(kind, '')}".lower()
        about = f"{getattr(cls, 'CATEGORY', '')} {' '.join(getattr(cls, 'SEARCH_ALIASES', None) or [])}".lower()
        score = sum(3 * (word in title) + (word in about) for word in words)
        if score:
            scores[kind] = score - len(kind) / 100
    return sorted(scores, key=scores.get, reverse=True)[:limit]


def memory_gb():
    """(graphics memory, all memory) of this computer. Without a graphics card of its own the first is 0."""
    own = model_management.get_torch_device().type not in ("cpu", "mps")
    graphics, ram = model_management.total_vram / 1024 if own else 0, model_management.total_ram / 1024
    return graphics, graphics + ram


@functools.cache
def templates():
    """ComfyUI's ready-made workflows that need open models only: {name: entry}."""
    paths = FrontendManager.template_asset_map() or {}
    if "index.json" not in paths:
        return {}
    with open(paths["index.json"], encoding="utf-8") as file:
        entries = [entry | {"group": group.get("title")} for group in json.load(file) for entry in group["templates"]]
    return {entry["name"]: entry for entry in entries if entry.get("openSource") and f"{entry['name']}.json" in paths}


SAME = {"photo": "image", "picture": "image", "photos": "image", "pictures": "image", "images": "image", "animate": "video", "film": "video", "clip": "video", "movie": "video", "videos": "video", "song": "music", "sound": "audio", "voice": "speech", "avatar": "avatars", "character": "characters", "sharper": "sharpen", "bigger": "upscale", "larger": "upscale", "join": "concatenate"}


def find_templates(request, limit=MAX_TEMPLATES):
    """Ready-made workflows that match words in the request, best first. Without a match, the ones people use most."""
    words = {SAME.get(word, word) for word in _words(request)}
    room = memory_gb()[1]

    def rank(entry):
        title, about = (words & set(re.findall(r"[a-z0-9]+", text.lower())) for text in (f"{entry['name']} {entry.get('title')}", f"{entry.get('description')} {entry['group']} {' '.join(entry.get('tags') or [])}"))
        return 3 * len(title) + len(about - title), _size(entry) <= room, entry.get("usage") or 0
    return sorted(templates().values(), key=rank, reverse=True)[:limit]


def _size(entry):
    return (entry.get("size") or 0) / 1e9


def _is_upload(options):
    return any(options.get(f"{kind}_upload") for kind in ("image", "video", "audio"))


def find_problems(graph):
    """What ComfyUI would refuse in this workflow: files that are not there and connections that are missing."""
    found = []
    for key, node in graph.items():
        if node.get("bypassed") or node.get("muted"):
            continue
        for name, (io_type, options) in _inputs(node).items():
            value = node["inputs"].get(name)
            upload = _is_upload(options)  # such a list leaves out subfolders, where pasted pictures and masks are
            if io_type == "COMBO" and isinstance(value, str) and value not in (options.get("options") or []) and not (upload and folder_paths.exists_annotated_filepath(value)):
                found.append(f"node {key}: {value[:200]} is not available for {name}")
        if node.get("missing"):
            found.append(f"node {key}: {node['type']} is not installed, so this workflow cannot run")
        elif "spec" not in node:
            for name, spec in (nodes.NODE_CLASS_MAPPINGS[node["type"]].INPUT_TYPES().get("required") or {}).items():
                if isinstance(spec[0], str) and spec[0] not in ("INT", "FLOAT", "STRING", "BOOLEAN", "COMBO") and not spec[0].startswith("COMFY_") and name not in node["inputs"]:
                    found.append(f"node {key}: nothing is connected to {name}")
    return found[:20]


def chat_question(request, graph, history=(), selected=(), problem="", files=(), opened=None, pictures=()):
    def line(key, node):
        title = f' "{node["title"]}"' if node.get("title") else ""
        return f"{key}{title}{' (selected)' if key in selected else ''}{' (bypassed)' if node.get('bypassed') else ' (muted)' if node.get('muted') else ''}: {node['type']} {node['inputs']}"[:600]

    earlier = " ".join(item["text"] for item in history[-3:])
    known = [node["type"] for node in graph.values() if "spec" not in node]
    chosen = [graph[key]["type"] for key in selected if key in graph and "spec" not in graph[key]]
    kinds = dict.fromkeys([*chosen, *known][:20] + find_types(f"{request} {'load image' if files else ''}") + find_types(earlier, 4))
    parts = [
        "Workflow now (id \"title\": type inputs, a link is [id, output]):", *([line(key, node) for key, node in graph.items()] or ["empty"]), "",
        "Node types you can use:", *map(describe_type, kinds), "",
    ]
    own = [_describe(f"Node {key}", _inputs(node), _outputs(node)) for key, node in graph.items() if "spec" in node and _outputs(node)]
    if own:
        parts += ["Nodes of this workflow that hold other nodes. Their settings can be changed, new ones cannot be added:", *own, ""]
    about = [f"{kind}: {_text(getattr(nodes.NODE_CLASS_MAPPINGS[kind], 'DESCRIPTION', ''), 500)}" for kind in dict.fromkeys(chosen) if getattr(nodes.NODE_CLASS_MAPPINGS[kind], "DESCRIPTION", "")]
    if about:
        parts += ["About the selected nodes:", *about, ""]
    if opened is None:
        graphics, room = memory_gb()
        parts += [f"This computer: {graphics:.0f} GB graphics memory, {room:.0f} GB memory in all.", "Ready-made workflows for open_template:"]
        parts += [f"{entry['name']}: {entry.get('title')}. {_text(entry.get('description'), 160)} Model files: {_size(entry):.0f} GB." for entry in find_templates(f"{request} {earlier if len(_words(request)) < 2 else ''}")] or ["none"]
        parts.append("")
    problems = [*([f"The last run failed: {problem}"] if problem else []), *find_problems(graph)]
    if problems:
        parts += ["Problems in this workflow:", *problems, ""]
    if files:
        parts += [f"Files the user attached, already in the input folder: {', '.join(files)}. The loader nodes, such as LoadImage, take these names.", ""]
    if pictures:
        parts += [f"You see {len(pictures)} picture{'s' if len(pictures) > 1 else ''} of the user, in this order: {', '.join(pictures)}.", ""]
    if history:
        parts += ["Earlier in this chat:", *(f"{'User' if item['role'] == 'user' else 'You'}: {item['text']}" for item in history), ""]
    parts.append(f"Request: {request}")
    if opened is not None:
        parts.append(f"You have just opened the ready-made workflow \"{templates()[opened].get('title')}\" for this request. Now use set to put in what the request says, for example the words of the prompt, the size or the length, and leave the rest as it is. "
                     "In \"reply\", tell the user in a few short lines what this workflow does and what they still have to do.")
    return "\n".join(parts)


def _spec(spec):
    """The inputs and outputs of a node that only the page knows, such as a subgraph, as the page described them."""
    if not isinstance(spec, dict) or not isinstance(spec.get("inputs"), dict) or not isinstance(spec.get("outputs"), list):
        raise ValueError("A node of the workflow has no description")
    inputs = {}
    for name, about in list(spec["inputs"].items())[:100]:
        if isinstance(about, dict) and isinstance(about.get("type"), str):
            limits = {key: about[key] for key in ("min", "max") if isinstance(about.get(key), (int, float)) and not isinstance(about[key], bool)}
            choices = about.get("options")
            inputs[name[:100]] = (about["type"][:100], limits | {"options": [item for item in choices[:2000] if isinstance(item, (str, int, float))] if isinstance(choices, list) else []})
    return {"inputs": inputs, "outputs": [str(output)[:100] for output in spec["outputs"][:50]]}


def clean_graph(graph):
    """Keep the nodes the browser sent that this ComfyUI knows, or that come with their own description."""
    if not isinstance(graph, dict):
        raise ValueError("graph must be an object")
    kept = {}
    for key, node in graph.items():
        if not isinstance(node, dict) or not isinstance(node.get("type"), str) or not isinstance(node.get("inputs"), dict):
            continue
        extra = {name: value for name, value in (("title", _text(node.get("title"), 80)), *((state, node.get(state) is True) for state in ("bypassed", "muted", "missing"))) if value}
        if "spec" in node:
            kept[str(key)] = {"type": _text(node["type"], 80), "inputs": dict(node["inputs"]), "spec": _spec(node["spec"])} | extra
        elif node["type"] in nodes.NODE_CLASS_MAPPINGS:
            kept[str(key)] = {"type": node["type"], "inputs": dict(node["inputs"])} | extra
    return kept


def _check_value(kind, wanted, name, value):
    io_type, options = wanted.get(name) or (None, None)
    if io_type is None:
        raise ValueError(f"{kind} has no input {name}")
    if options.get("forceInput"):
        raise ValueError(f"{name} needs a connection")
    if io_type == "COMBO":
        choices = options.get("options") or []
        if value not in choices:
            raise ValueError(f"{value} is not a choice for {name}")
        return value
    if io_type == "BOOLEAN" and isinstance(value, bool):
        return value
    if io_type == "STRING" and isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return str(value)
    if io_type == "COLOR":
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)):
            raise ValueError(f"{name} needs a color such as #ff0000")
        return value
    if set(str(io_type).split(",")) <= {"INT", "FLOAT"} and not isinstance(value, bool):  # some nodes take both
        try:
            value = float(value)
            whole = value if "FLOAT" in io_type else int(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError(f"{name} needs a number") from None
        if whole != value and value == value:
            raise ValueError(f"{name} takes whole numbers only")
        if io_type == "INT" and abs(whole) > MAX_WHOLE:
            raise ValueError(f"{name} can be {MAX_WHOLE} at most")
        value = whole
        low, high = options.get("min", float("-inf")), options.get("max", float("inf"))
        if not low <= value <= high:
            raise ValueError(f"{name} must be between {low} and {high}")
        return value
    raise ValueError(f"{name} needs {io_type}")


def _check_op(op, graph, notes):
    kind = op.get("op")
    if kind in ("run", "free_memory"):
        return {"op": kind}
    if kind == "open_template":
        entry = templates().get(op["name"]) if isinstance(op.get("name"), str) else None
        if entry is None:
            raise ValueError(f"there is no ready-made workflow {str(op.get('name'))[:80]}")
        return {"op": kind, "name": entry["name"], "title": _text(entry.get("title"), 120, entry["name"]), "size": round(_size(entry), 1), "memory": round(memory_gb()[1])}
    if kind == "make_video":
        request = _text(op.get("request"), 4000)
        if not request:
            raise ValueError("the request is empty")
        return {"op": kind, "request": request, "seconds": round(tl.number(op.get("seconds", 10), 1, MAX_TOTAL, "seconds"))}

    def node(key):
        found = str(op.get(key))
        if found not in graph:
            raise ValueError(f"there is no node {found}")
        return found

    if kind == "add":
        key, node_type = str(op.get("id")), op.get("type")
        taken = graph.pop(key, None)  # if this is refused, the edits that follow mean the new node, not the user's own with this id
        if node_type not in nodes.NODE_CLASS_MAPPINGS:
            raise ValueError(f"there is no node type {node_type}")
        if _paid(node_type):
            raise ValueError(f"{node_type} needs a paid online service")
        if taken or not re.fullmatch(r"\w{1,40}", key):
            raise ValueError(f"the new id {key} cannot be used")
        asked = op.get("values") if isinstance(op.get("values"), dict) else {}
        values = {}
        for name in sorted(asked, key=lambda name: name.count(".")):  # an option first, then its own settings
            try:
                values[name] = _check_value(node_type, inputs_of(node_type, values), name, asked[name])
            except ValueError as error:  # the node is still of use, and other edits connect it
                notes.append(f"Skipped {_text(name, 40)} of the new {node_type}: {error}.")
        graph[key] = {"type": node_type, "inputs": dict(values)}
        return {"op": kind, "id": key, "type": node_type, "values": values}
    if kind == "remove":
        key = node("id")
        del graph[key]
        for other in graph.values():
            other["inputs"] = {name: value for name, value in other["inputs"].items() if not (isinstance(value, list) and value and str(value[0]) == key)}
        return {"op": kind, "id": key}
    if kind == "set":
        key, name = node("id"), op.get("input")
        now = graph[key]["inputs"].get(name)
        if isinstance(now, list) and now:
            source = graph.get(str(now[0]), {})
            where = "outside this subgraph" if str(now[0]) == "-10" else f"node {now[0]} ({source.get('title') or source.get('type', 'missing')})"
            raise ValueError(f"{name} gets its value from {where}")
        value = _check_value(graph[key]["type"], _inputs(graph[key]), name, op.get("value"))
        _, options = _inputs(graph[key])[name]
        if now == value and isinstance(now, bool) == isinstance(value, bool) and not _is_upload(options):  # a loader shows some file from the start: now it is chosen
            raise ValueError(f"{name} is already {str(value)[:80]}")
        graph[key]["inputs"][name] = value
        return {"op": kind, "id": key, "input": name, "value": value}
    if kind == "bypass":
        if not isinstance(op.get("on", True), bool):
            raise ValueError("on must be true or false")
        key, on = node("id"), op.get("on", True)
        if graph[key].get("bypassed", False) == on and (on or not graph[key].get("muted")):
            raise ValueError(f"node {key} is already {'bypassed' if on else 'switched on'}")
        graph[key] |= {"bypassed": on, "muted": False}
        return {"op": kind, "id": key, "on": on}
    if kind == "connect":
        source, target, name, slot = node("from"), node("to"), op.get("input"), op.get("output", 0)
        outputs, wanted = _outputs(graph[source]), _inputs(graph[target])
        if isinstance(slot, bool) or not isinstance(slot, int) or not 0 <= slot < len(outputs):
            raise ValueError(f"{graph[source]['type']} has no output {slot}")
        if name not in wanted:  # the name of a growing list means its next free place
            name = next((place for place in wanted if place.startswith(f"{name}.") and place not in graph[target]["inputs"]), name)
        if name not in wanted:
            raise ValueError(f"{graph[target]['type']} has no input {name}")
        accepts = str(wanted[name][0]).split(",")
        if "*" not in accepts and outputs[slot] != "*" and not set(outputs[slot].split(",")) & set(accepts):
            raise ValueError(f"{outputs[slot]} does not fit {name}, which needs {wanted[name][0]}")
        if graph[target]["inputs"].get(name) == [source, slot]:
            raise ValueError(f"node {source} is already connected to {name} of node {target}")
        graph[target]["inputs"][name] = [source, slot]
        return {"op": kind, "from": source, "output": slot, "to": target, "input": name}
    raise ValueError("this edit does not exist")


def check_ops(ops, graph):
    """Keep only edits that ComfyUI can really make. Returns (edits, notes about the rest)."""
    graph = {key: node | {"inputs": dict(node["inputs"])} for key, node in graph.items()}
    kept, notes = [], []
    for op in ops[:200]:
        try:
            kept.append(_check_op(op, graph, notes))
        except (ValueError, TypeError) as error:
            notes.append(f"Skipped {_text(op.get('op'), 40, 'an edit')}: {error}.")
    return kept, notes


def _said(raw, text):
    """The model's words, also when its answer is no JSON or was cut off."""
    if "reply" in raw:
        return raw["reply"]
    found = re.search(r'"reply"\s*:\s*"(.*?)(?:"\s*,\s*"ops"|"[\s,}`]*$|$)', text, re.DOTALL)
    if found:  # half an escape at the end goes; quotation marks and backslashes that the model forgot to escape stay
        words = re.sub(r'(\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))|\\u?[0-9a-fA-F]{0,3}$|(["\\])', lambda part: part[1] or (f"\\{part[2]}" if part[2] else ""), found[1])
        return json.loads(f'"{words}"', strict=False)
    return "" if raw["ops"] or re.match(r"\s*(```\w*\s*)?\{", text) else text


def _lost(text):
    """Whether edits of the model were lost: its answer is JSON that was cut off after the words or that nobody can read."""
    for value in json_objects(text):
        ops = value.get("ops")
        if ("ops" in value or "reply" in value) and (not ops or isinstance(ops, list) or isinstance(ops, dict) and "op" in ops):
            return False
    if '"ops"' in text:
        return not re.search(r'"ops"\s*:\s*\[[^{\]]*\]', text)  # a list without an edit
    return bool(re.search(r'"reply"\s*:\s*"(?:[^"\\]|\\.)*"\s*(?:,[^}]*)?$', text, re.DOTALL))


def _lines(text):
    return "\n".join(" ".join(line.split()) for line in text.strip().splitlines())[:4000] if isinstance(text, str) else ""


async def chat(request, graph, history=(), selected=(), problem="", files=(), opened=None, pictures=(), brain="auto"):
    """One message of the user as {reply, ops, notes, unread}. `unread` names the pictures that nobody can read; there is a note about each of them. `opened` is the template this same request has just opened."""
    graph = clean_graph(graph)
    seen, unread = await asyncio.to_thread(look, pictures)
    text = await ask(CHAT_SYSTEM, chat_question(request, graph, history, selected, problem, files, opened, seen), pictures=list(seen.values()), brain=brain)
    raw = read_reply(text, "ops", "op")
    asked = [op for op in raw["ops"] if opened is None or op.get("op") not in ("open_template", "make_video")]
    ops, notes = check_ops(asked, graph)
    alone = next((op for op in ops if op["op"] in ("open_template", "make_video")), None)
    if alone:  # the other edits were meant for a workflow that is not open yet
        notes = check_ops([op for op in asked if op.get("op") == alone["op"]], graph)[1]
    notes[:0] = unread
    reply = _lines(_said(raw, text))
    lost = _lost(text)
    if lost:
        notes.append("The answer of the model was cut off or damaged, so changes can be missing.")
    if (asked or lost) and not ops:
        reply = "I could not make this change."  # whatever the model says it did
    return {"ops": [alone] if alone else ops, "reply": reply or ("Done." if ops else "I could not turn that into a change. Try naming the node."), "notes": notes, "unread": [name for name in pictures if name not in seen]}
