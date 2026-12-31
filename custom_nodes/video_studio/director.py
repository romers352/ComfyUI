"""The assistant inside the timeline editor: describes the project to the model and checks the edits it suggests.

The page applies the checked edits (editor/studio/ops.js). A small local model writes them, so nothing it says is trusted.
"""
from . import cast as people, timeline as tl
from .plan import CUT, _between, _name, _text, read_reply

LOOKS = ["none", "cinematic", "teal-orange", "warm", "cold", "clean", "vintage", "golden", "moody", "noir", "pop", "dreamy"]  # presets of the editor
TRANSITIONS = [*tl.TRANSITIONS, "zoom", "blur", "glitch"]
TITLES = ["fade", "word-pop", "typewriter", "rise-mask", "word-slide", "none"]  # "fade" is ours, the others are the editor's
TOOLS = {"upscale": "sharper and twice as large", "smooth": "twice the frames for smoother motion", "cutout": "remove the background"}
FADE = tl.ANIMATIONS["fade in and out"]
MOVES = ["push in", "pull out", "crash zoom", "pan left", "pan right", "tilt up", "tilt down", "drift", "roll", "handheld", "impact", "focus in"]  # as in editor/studio/ops.js
CURVES = ["none", "speed up", "slow down", "slow middle", "fast middle"]
ANIMATIONS = ["none", *MOVES, *(name for name in tl.ANIMATIONS if name not in ("none", *MOVES))]
MAX_SHOTS = 500
SHOWN = 200  # letters of a prompt that the model gets to read

EDIT_SYSTEM = f"""You edit a video in a timeline editor. Answer with one JSON object and nothing else:
{{"reply": "one short sentence", "ops": [ ... ]}}
Shots are numbered from 1. "clip" is a shot number, "all" or "selected". Allowed ops:
{{"op": "remove", "clip": 2}}
{{"op": "move", "clip": 3, "to": 1}}
{{"op": "trim", "clip": 1, "start": 0.5, "end": 3}}
{{"op": "split", "clip": 1, "at": 2}}
{{"op": "speed", "clip": 1, "value": 0.5}}
{{"op": "transition", "clip": 2, "name": "dissolve", "seconds": 0.5}}
{{"op": "look", "clip": "all", "name": "warm"}}
{{"op": "animate", "clip": 1, "name": "push in"}}
{{"op": "curve", "clip": 1, "name": "slow middle"}}
{{"op": "volume", "clip": "all", "value": 0.5}}
{{"op": "music_volume", "value": 0.5}}
{{"op": "title", "text": "Hello", "start": 0, "seconds": 3, "animation": "fade"}}
{{"op": "remove_titles"}}
{{"op": "cut_to_beat"}}
{{"op": "new_shot", "prompt": "Wide shot of ...", "after": 2}}
{{"op": "redo", "clip": 2, "prompt": "Wide shot of ..."}}
{{"op": "music", "prompt": "slow warm piano"}}
{{"op": "voice", "text": "Words to say", "start": 0}}
{{"op": "subtitles"}}
{{"op": "improve", "clip": 1, "tool": "upscale"}}
Transitions: {", ".join(TRANSITIONS)}. Looks: {", ".join(LOOKS)}. Animations: {", ".join(ANIMATIONS)}. Speed curves: {", ".join(CURVES)}. Title animations: {", ".join(TITLES)}.
Tools for improve: {"; ".join(f"{name} = {about}" for name, about in TOOLS.items())}.
"start", "end" and "at" of trim and split are seconds from the beginning of that shot. A prompt for a shot is in English, 30 to 60 words: subject, action, place, light, camera move, style.
Do only what the user asks. If the user only asks a question, answer it in "reply" and leave "ops" empty."""

AUTO_SYSTEM = f"""You are a film editor. You turn existing shots into a finished video. Answer with one JSON object and nothing else:
{{"title": "short name", "look": "cinematic", "music": "slow warm piano, soft strings", "shots": [{{"clip": 1, "transition": "dissolve", "animation": "none", "caption": ""}}]}}
Rules:
- "shots" is the new order. Use every shot number once, and begin with the strongest opening. Leave a shot out only if the user asks for that.
- "transition" is how the shot starts, one of: {", ".join(TRANSITIONS)}. Use mostly one kind.
- "animation" is one of: {", ".join(ANIMATIONS)}. Use calm camera moves, and "none" when the shot already moves.
- "look" is one of: {", ".join(LOOKS)}.
- "caption" is text on screen. Leave it empty unless the user asks for text or a title.
- "music" describes style, mood and instruments."""


def _animation(name):
    return {"op": "camera", "name": name} if name in MOVES else {"frames": tl.ANIMATIONS[name]}


def clean_project(data):
    """The description the page sent, with every value checked."""
    if not isinstance(data, dict) or not isinstance(data.get("shots"), list) or len(data["shots"]) > MAX_SHOTS:
        raise ValueError(f"The project needs a list of at most {MAX_SHOTS} shots")

    def number(item, key):
        return tl.number(item.get(key, 0), 0, 1e6, key)

    def rows(key):
        found = data.get(key) or []
        if not isinstance(found, list) or not all(isinstance(item, dict) for item in found):
            raise ValueError(f"{key} must be a list of objects")
        return found

    shots = []
    for shot in rows("shots"):
        if not isinstance(shot.get("id"), str) or not 0 < len(shot["id"]) <= 100:
            raise ValueError("Every shot needs an id")
        shots.append({
            "id": shot["id"], "start": number(shot, "start"), "duration": number(shot, "duration"), "name": _text(shot.get("name"), 80), "prompt": _text(shot.get("prompt"), 1500),
            "selected": shot.get("selected") is True,
        })
    if len({shot["id"] for shot in shots}) < len(shots):
        raise ValueError("Two shots have the same id")
    return {
        "at": number(data, "at"), "shots": shots,
        "titles": [{"text": _text(item.get("text"), 80), "start": number(item, "start"), "duration": number(item, "duration")} for item in rows("titles")[:50]],
        "sounds": [{"name": _text(item.get("name"), 80), "start": number(item, "start"), "duration": number(item, "duration")} for item in rows("sounds")[:50]],
    }


def describe(project):
    """The project in a few short lines, for the model to read."""
    total = max((shot["start"] + shot["duration"] for shot in project["shots"]), default=0)
    lines = [f"Video: {total:.1f} seconds. The playhead is at {project['at']:.1f}."]
    for i, shot in enumerate(project["shots"], 1):
        lines.append(f"Shot {i}{' (selected)' if shot['selected'] else ''}: starts {shot['start']:.1f}, lasts {shot['duration']:.1f} seconds, {shot['prompt'][:SHOWN] or 'file ' + shot['name']}")
    lines += [f"Title: \"{item['text']}\" at {item['start']:.1f} for {item['duration']:.1f} seconds" for item in project["titles"]]
    lines += [f"Sound: {item['name']} at {item['start']:.1f} for {item['duration']:.1f} seconds" for item in project["sounds"]]
    return "\n".join(lines)


def _check(op, project):
    kind, shots = op.get("op"), project["shots"]

    def shot(key="clip"):
        value = op.get(key)
        value = int(value) if isinstance(value, str) and value.strip().isdecimal() else value
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= len(shots):
            raise ValueError(f"there is no shot {str(value)[:40]}")
        return shots[value - 1]

    def chosen():
        if "clip" not in op and kind in ("remove", "speed", "improve"):  # a forgotten number must not mean every shot
            raise ValueError("say which shot")
        which = op.get("clip", "all")
        found = shots if which == "all" else [item for item in shots if item["selected"]] if which == "selected" else [shot()]
        if not found:
            raise ValueError("no shot is selected" if which == "selected" else "there are no shots yet")
        return [item["id"] for item in found]

    def one():
        ids = chosen()
        if len(ids) > 1:
            raise ValueError("choose one shot")
        return ids

    def name(options, key="name"):
        value = _name(op.get(key), options, None)
        if value is None:
            raise ValueError(f"choose one of {', '.join(list(options)[:8])}{' and others' if len(options) > 8 else ''}")
        return value

    def words(key, limit):
        value = _text(op.get(key), limit)
        if not value:
            raise ValueError(f"the {key} is empty")
        return value

    if kind == "remove":
        return {"ids": chosen()}
    if kind == "move":
        return {"ids": one(), "to": shot("to")["id"]}
    if kind == "trim":
        ids = one()
        length = next(item["duration"] for item in shots if item["id"] == ids[0])
        start, end = _between(op.get("start", 0), 0, length + 0.05, "start"), min(_between(op.get("end", length), 0, 1e6, "end"), length)
        if end - start < 0.1:
            raise ValueError("nothing would be left of the shot")
        return {"ids": ids, "start": start, "end": end}
    if kind == "split":
        return {"ids": one(), "at": _between(op.get("at"), 0, tl.MAX_SECONDS, "at")}
    if kind == "speed":
        return {"ids": chosen(), "value": _between(op.get("value"), 0.25, 4, "speed")}
    if kind == "transition":
        ids = [key for key in chosen() if key != shots[0]["id"]]
        if not ids:
            raise ValueError("the first shot has nothing before it")
        return {"ids": ids, "name": name(TRANSITIONS), "seconds": _between(op.get("seconds", CUT), 0.05, 5, "seconds")}
    if kind == "look":
        return {"ids": chosen(), "name": name(LOOKS)}
    if kind == "animate":
        return {"ids": chosen()} | _animation(name(ANIMATIONS))
    if kind == "curve":
        return {"ids": chosen(), "name": name(CURVES)}
    if kind == "volume":
        return {"ids": chosen(), "value": _between(op.get("value"), 0, 2, "volume")}
    if kind == "music_volume":
        return {"value": _between(op.get("value"), 0, 2, "volume")}
    if kind == "title":
        style = _name(op.get("animation"), TITLES, "fade")
        made = {"text": words("text", 2000), "start": _between(op.get("start", 0), 0, tl.MAX_SECONDS, "start"), "duration": _between(op.get("seconds", 3), 0.2, 600, "seconds")}
        return made | ({"frames": FADE} if style == "fade" else {} if style == "none" else {"animation": style})
    if kind == "new_shot":
        return {"prompt": words("prompt", 1500), "after": shot("after")["id"] if op.get("after") not in (None, "", 0) else None}
    if kind == "redo":
        ids = one()
        return {"ids": ids, "prompt": _text(op.get("prompt"), 1500, next(item["prompt"] for item in shots if item["id"] == ids[0])) or words("prompt", 1500)}
    if kind == "music":
        return {"prompt": words("prompt", 400)}
    if kind == "voice":
        return {"text": words("text", 2000), "start": _between(op.get("start", project["at"]), 0, tl.MAX_SECONDS, "start")}
    if kind == "improve":
        return {"ids": chosen(), "tool": name(TOOLS, "tool")}
    if kind in ("remove_titles", "cut_to_beat", "subtitles"):
        return {}
    raise ValueError("this edit does not exist")


def check_ops(ops, project):
    """Keep only edits the editor can make. Returns (edits, notes about the rest)."""
    kept, notes = [], []
    for op in ops[:200]:
        op = op if isinstance(op, dict) else {}
        try:
            kept.append({"op": op.get("op")} | _check(op, project))
        except (ValueError, TypeError, OverflowError) as error:
            notes.append(f"Skipped {_text(op.get('op'), 40, 'an edit').replace('_', ' ')}: {error}.")
    return kept, notes


def edit(reply, project, cast=(), request=""):
    """The model's answer to a request as {reply, ops, notes}. `cast`: the members that the request or the shots name."""
    raw = read_reply(reply, "ops", "op")
    ops, notes = check_ops(raw["ops"], project)
    prompts = {shot["id"]: shot["prompt"] for shot in project["shots"]}
    for op in ops:
        if op["op"] in ("new_shot", "redo"):
            shown = [prompts[one] for one in op.get("ids", prompts)]  # the model may hand back the beginning that it has read
            whole = next((prompt for prompt in shown if prompt[:SHOWN].strip() == op["prompt"]), op["prompt"])
            op["prompt"] = people.tagged(whole, cast, [request, *prompts.values()])
        else:
            op |= {key: people.bare(op[key], cast) for key in ("prompt", "text") if key in op}
    return {"ops": ops, "reply": people.bare(_text(raw.get("reply"), 1000, "Done." if ops else "I could not turn that into an edit. Try naming the shot number."), cast), "notes": notes}


def auto(reply, project, music, beat, cast=()):
    """The model's plan for a whole edit of the shots that are there, as the same checked edits."""
    raw, shots = read_reply(reply, "shots", "clip"), project["shots"]
    if not shots:
        raise ValueError("Put some shots on the timeline first")
    plan, notes = {}, []
    for item in raw["shots"][:MAX_SHOTS]:
        value = item.get("clip")
        value = int(value) if isinstance(value, str) and value.strip().isdecimal() else value
        if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= len(shots) and value - 1 not in plan:
            plan[value - 1] = item
    if not plan:
        notes.append("I could not plan the order, so the shots stay as they are.")
    order = [*plan, *(i for i in range(len(shots)) if i not in plan)]  # a forgotten shot goes to the end, it is never thrown away
    ops = [{"op": "order", "ids": [shots[i]["id"] for i in order]}, {"op": "look", "ids": [item["id"] for item in shots], "name": _name(raw.get("look"), LOOKS, "cinematic")}]
    for position, i in enumerate(order):
        item, ids = plan.get(i, {}), [shots[i]["id"]]
        if position:
            ops.append({"op": "transition", "ids": ids, "name": _name(item.get("transition"), TRANSITIONS, "dissolve"), "seconds": CUT})
        animation = _name(item.get("animation"), ANIMATIONS, "none")
        if animation != "none":
            ops.append({"op": "animate", "ids": ids} | _animation(animation))
    at = 0
    for position, i in enumerate(order):
        if position and _name(plan.get(i, {}).get("transition"), TRANSITIONS, "dissolve") not in ("none", "fade"):  # the others overlap, as in editor/studio/ops.js
            at -= min(CUT, shots[i]["duration"] / 2, shots[order[position - 1]]["duration"] / 2)
        caption = people.bare(_text(plan.get(i, {}).get("caption"), 200), cast)
        if caption:
            ops.append({"op": "title", "text": caption, "over": shots[i]["id"], "start": round(at, 3), "duration": max(0.5, shots[i]["duration"] - CUT), "frames": FADE})
        at += shots[i]["duration"]
    if music:
        ops.append({"op": "music", "prompt": people.bare(_text(raw.get("music"), 400, "calm cinematic background music, instrumental"), cast)})
    if beat:
        ops.append({"op": "cut_to_beat"})
    return {"ops": ops, "reply": f"{people.bare(_text(raw.get('title'), 80, 'Your edit'), cast)} is ready.", "notes": notes}
