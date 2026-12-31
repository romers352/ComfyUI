"""Turn a request into a checked plan, and apply the assistant's timeline edits.

A small local model writes the words. Everything it returns is treated as untrusted text.
"""
import copy
import json
import math

from . import timeline as tl

MAX_TOTAL = 120
MAX_SHOTS = 40
CUT = 0.5  # seconds two shots share in a transition

# What a user can decide like a film director, in words that the video models know from their training: a wish, not a promise.
# One camera move for a shot, because the models mix up two.
DIRECTOR = {
    "camera": ("Camera", {
        "still": "Static shot, the camera does not move",
        "push in": "The camera slowly pushes in towards the subject",
        "pull out": "The camera slowly pulls back and shows more of the place",
        "pan left": "The camera pans slowly to the left",
        "pan right": "The camera pans slowly to the right",
        "tilt up": "The camera tilts slowly up",
        "tilt down": "The camera tilts slowly down",
        "tracking": "Tracking shot, the camera moves beside the subject at the same speed",
        "orbit": "The camera slowly circles around the subject",
        "crane up": "Crane shot, the camera rises high above the scene",
        "drone": "Aerial drone shot, flying forward over the place",
        "handheld": "Handheld camera with small natural movements",
        "first person": "First-person view, the camera moves forward like a walking person",
    }),
    "lens": ("Lens", {
        "wide": "Wide-angle 18mm lens, everything in focus",
        "natural": "35mm lens, natural perspective",
        "portrait": "85mm lens, shallow depth of field, softly blurred background",
        "telephoto": "Long 200mm telephoto lens, the background looks close",
        "macro": "Macro lens, extreme close-up with fine detail",
        "anamorphic": "Anamorphic widescreen lens, oval background lights, thin horizontal lens flares",
    }),
    "light": ("Light", {
        "golden hour": "Warm low sun at golden hour, long shadows",
        "blue hour": "Soft blue light after sunset",
        "soft daylight": "Soft daylight from an overcast sky",
        "hard sun": "Hard midday sun, sharp shadows",
        "dark and dramatic": "Low-key light, one strong light from the side, deep shadows",
        "backlight": "Strong light from behind, a bright rim around the subject",
        "neon night": "Night, colorful neon signs, reflections on wet ground",
        "candlelight": "Warm flickering candlelight in the dark",
        "misty": "Beams of light through mist",
    }),
    "film": ("Film look", {
        "modern digital": "Clean modern digital cinema picture",
        "35mm film": "Shot on 35mm film, fine grain, rich natural colors",
        "16mm film": "Shot on 16mm film, visible grain, soft colors",
        "8mm home movie": "Old 8mm home movie, heavy grain, faded colors, flickering",
        "90s camcorder": "1990s home video from a camcorder, soft picture, washed-out colors",
        "black and white": "Black and white film, strong contrast",
    }),
}

PLAN_SYSTEM = f"""You are a film director. You plan short videos for an AI video generator.
Answer with one JSON object and nothing else. Use this form:
{{"title": "short name", "look": "cinematic", "music": "slow warm piano, soft strings", "shots": [{{"prompt": "Wide shot of ...", "transition": "dissolve", "animation": "none", "caption": ""}}]}}
Rules:
- "prompt" is in English, 30 to 60 words: subject, action, place, light, camera move, style. Each shot is made alone, so repeat how the main character and place look in every prompt.
- "look" is one of: {", ".join(tl.LOOKS)}.
- "transition" is how the shot starts, one of: {", ".join(tl.TRANSITIONS)}.
- "animation" is one of: {", ".join(tl.ANIMATIONS)}. Use "none" when the camera already moves.
- "caption" is text on screen. Leave it empty unless the user asks for text or a title.
- "music" describes style, mood and instruments."""

EDIT_SYSTEM = f"""You edit a video timeline. Answer with one JSON object and nothing else:
{{"reply": "one short sentence", "ops": [ ... ]}}
Clips are numbered from 1. "clip" may also be "all" for look, animate, transition and volume. Allowed ops:
{{"op": "remove", "clip": 2}}
{{"op": "move", "clip": 3, "to": 1}}
{{"op": "trim", "clip": 1, "start": 0.5, "end": 3}}
{{"op": "split", "clip": 1, "at": 2}}
{{"op": "transition", "clip": 2, "name": "dissolve", "seconds": 0.5}}
{{"op": "look", "clip": "all", "name": "warm"}}
{{"op": "animate", "clip": 1, "name": "zoom in"}}
{{"op": "volume", "clip": "all", "value": 0.5}}
{{"op": "music_volume", "value": 0.5}}
{{"op": "title", "text": "Hello", "start": 0, "seconds": 3, "animation": "fade in and out"}}
{{"op": "remove_titles"}}
Transitions: {", ".join(tl.TRANSITIONS)}. Looks: {", ".join(tl.LOOKS)}. Animations: {", ".join(tl.ANIMATIONS)}.
"start", "end" and "at" are seconds from the beginning of that clip."""


def json_objects(text):
    """Every complete JSON object in a reply, ignoring any words or code fences around them."""
    text = text[:200_000]
    decoder = json.JSONDecoder(strict=False)  # models write real line breaks inside their strings
    found, at = [], text.find("{")
    while at != -1 and len(found) < 200:
        try:
            value, end = decoder.raw_decode(text, at)
            found.append(value)
        except (ValueError, RecursionError):
            end = at + 1
        at = text.find("{", end)
    return found


def read_reply(text, list_key, item_key):
    """The object holding `list_key`. A reply that was cut off still gives its complete items. An item that is no object becomes an empty one."""
    found = json_objects(text)
    for value in found:
        items = value.get(list_key)
        if isinstance(items, dict) and item_key in items:
            items = [items]
        if isinstance(items, list):
            return value | {list_key: [item if isinstance(item, dict) else {} for item in items]}
    return next((value for value in found if "reply" in value), {}) | {list_key: [value for value in found if item_key in value]}


def _text(value, limit, default=""):
    return " ".join(value.split())[:limit] if isinstance(value, str) and value.strip() else default


def _name(value, options, default):
    value = value.strip().lower().replace("_", " ") if isinstance(value, str) else ""
    return value if value in options else default


def shot_count(total, longest):
    """Shots needed so that `total` seconds remain after the transitions overlap."""
    return min(MAX_SHOTS, max(1, math.ceil((total - CUT) / (longest - CUT) - 1e-9)))


def wishes(data):
    """The checked choices of the director, without the ones that are left to the model."""
    data = {} if data is None else data
    if not isinstance(data, dict):
        raise ValueError("direct must be an object")
    chosen = {key: name for key, name in data.items() if name not in (None, "")}
    if not DIRECTOR.keys() >= chosen.keys():
        raise ValueError(f"direct can only hold: {', '.join(DIRECTOR)}")
    for key, name in chosen.items():
        if not isinstance(name, str) or name not in DIRECTOR[key][1]:
            raise ValueError(f"{key} must be one of: {', '.join(DIRECTOR[key][1])}")
    return {key: chosen[key] for key in DIRECTOR if key in chosen}


def parted(prompt):
    """A prompt without the words for the director's choices at its end, and these choices."""
    ours, prompt, found = {words: (key, name) for key, (_, names) in DIRECTOR.items() for name, words in names.items()}, prompt.rstrip(" ."), []
    while old := next((words for words in ours if prompt.endswith(f". {words}")), None):
        prompt = prompt.removesuffix(f". {old}")
        found.insert(0, ours[old])
    return prompt, found


def directed(prompt, choices):
    """A prompt with the words for the director's choices behind it. They take the place of those that were put there before; the user's own words stay."""
    if not choices:
        return prompt
    prompt, found = parted(prompt)
    kept = [DIRECTOR[key][1][name] for key, name in found if key not in choices]
    return ". ".join([prompt, *kept, *(words for key, name in choices.items() if (words := DIRECTOR[key][1][name]) not in prompt)]) + "."


def plan_question(request, total, longest, voice=False, choices=None, note=""):
    count = shot_count(total, longest)
    extra = f' Add "voice" to every shot: what a narrator says during it, in English, at most {max(4, int(2.2 * total / count))} words.' if voice else ""
    if choices:
        extra += f" The user has already decided this for every shot, so write nothing against it: {directed('', choices)[2:]}"
    return f"Request: {request}\n\nPlan exactly {count} shots.{extra}{note}"


def _shots(raw):
    """The shots that say what happens in them, with a safe value everywhere."""
    return [{
        "prompt": prompt,
        "transition": _name(shot.get("transition"), tl.TRANSITIONS, "dissolve"),
        "animation": _name(shot.get("animation"), tl.ANIMATIONS, "none"),
        "caption": _text(shot.get("caption"), 200),
        "voice": _text(shot.get("voice"), 400),
    } for shot in raw["shots"] if (prompt := _text(shot.get("prompt"), 1500))]


def _whole(raw, shots, seconds, choices):
    for shot in shots:
        shot["seconds"] = seconds
        shot["prompt"] = directed(shot["prompt"], choices or {})
        if choices and "camera" in choices:
            shot["animation"] = "none"  # the camera moves inside the picture already
    return {
        "title": _text(raw.get("title"), 80, "My video"),
        "look": _name(raw.get("look"), tl.LOOKS, "none"),
        "music": _text(raw.get("music"), 400, "calm cinematic background music, instrumental"),
        "shots": shots,
    }


def checked_plan(data, longest, choices=None):
    """A plan that the user has looked at and changed on the page. `picture` of a shot is what the page sent: the caller has to check it."""
    if not isinstance(data, dict) or not isinstance(data.get("shots"), list) or not all(isinstance(shot, dict) for shot in data["shots"]):
        raise ValueError("plan must hold a list of shots")
    for part, texts, names in ((data, ("title", "music"), {"look": tl.LOOKS}), *((shot, ("prompt", "caption", "voice"), {"transition": tl.TRANSITIONS, "animation": tl.ANIMATIONS}) for shot in data["shots"])):
        for key in (*texts, *names):
            if part.get(key) is not None and not isinstance(part[key], str):
                raise ValueError(f"{key} must be text")
        for key, options in names.items():
            if part.get(key) and part[key] not in options:
                raise ValueError(f"{key} must be one of: {', '.join(options)}")
    wanted = [shot for shot in data["shots"] if _text(shot.get("prompt"), 1500)]
    if not 1 <= len(wanted) <= MAX_SHOTS:
        raise ValueError(f"A video needs 1 to {MAX_SHOTS} shots, and each one some words about what happens in it")
    seconds = [tl.number(shot.get("seconds"), 1, longest, "Length of a shot") for shot in wanted][0]  # all are equally long
    if seconds * len(wanted) - CUT * (len(wanted) - 1) > MAX_TOTAL + 1e-6:
        raise ValueError(f"These shots are longer than {MAX_TOTAL} seconds together. Remove some")
    shots = _shots({"shots": wanted})
    for shot, sent in zip(shots, wanted):
        shot["caption"] = "\n".join(line for part in (sent.get("caption") or "").splitlines() if (line := _text(part, 200)))[:200]  # the user's own lines
        if sent.get("picture"):
            shot["picture"] = sent["picture"]
    return _whole(data, shots, seconds, choices)


def clean_plan(reply, request, total, longest, choices=None, cast=()):
    """Build a usable plan from whatever the model said. `cast`: the members that the request names. Returns (plan, notes)."""
    from . import cast as people  # it needs this file itself
    raw = read_reply(reply, "shots", "prompt")
    count = shot_count(total, longest)
    shots, notes = _shots(raw)[:count], []
    for shot in shots:
        shot |= {"prompt": people.tagged(shot["prompt"], cast, [request]), "caption": people.bare(shot["caption"], cast), "voice": people.bare(shot["voice"], cast)}
    if not shots:
        shots = [{"prompt": _text(request, 1500), "transition": "none", "animation": "none", "caption": "", "voice": ""}]
        notes.append("I could not plan separate shots, so this uses your own words for one shot.")
    seconds = min(longest, (total + CUT * (len(shots) - 1)) / len(shots))
    if len(shots) < count:
        length = seconds * len(shots) - CUT * (len(shots) - 1)
        notes.append(f"The plan has {len(shots)} of the {count} shots needed, so the video is about {length:.0f} seconds.")
    made = _whole(raw, shots, seconds, choices)
    return made | {key: people.bare(made[key], cast) for key in ("title", "music")}, notes


def plan_timeline(plan, size, fps, lengths, music_source=None, clip_volume=1, quality="", voices=(), beat=False, subtitles=False):
    """Timeline for a plan. Sources are "$0", "$1"... until the files exist. `voices` are (shot, source) pairs."""
    clips, titles = [], []
    for i, (shot, length) in enumerate(zip(plan["shots"], lengths)):
        clips.append({
            "src": f"${i}", "in": 0, "out": length, "volume": clip_volume, "fit": "cover",
            "transition": {"type": shot["transition"] if i else "none", "duration": CUT},
            "color": tl.LOOKS[plan["look"]],
            "keyframes": tl.animate(shot["animation"], length),
            "prompt": shot["prompt"], "quality": quality,
        })
    data = tl.normalize({"width": size[0], "height": size[1], "fps": fps, "clips": clips})
    spans, total = tl.layout(data)
    for i, (shot, span) in enumerate(zip(plan["shots"], spans)):
        if shot["caption"]:
            length = span["frames"] / fps
            titles.append({"text": shot["caption"], "shot": i, "start": span["start"] / fps, "duration": length, "keyframes": tl.animate("fade in and out", length)})
    audio = []
    if music_source:
        audio.append({"src": music_source, "start": 0, "in": 0, "out": total / fps, "volume": 0.25 if voices else 0.8, "fade_in": 0.5, "fade_out": min(2, total / fps / 2)})
    # nobody knows yet how long a sentence takes, so its end is far away and is shortened to the file later
    audio += [{"src": source, "start": spans[i]["start"] / fps, "in": 0, "out": 600, "voice": plan["shots"][i]["voice"], "shot": i} for i, source in voices]
    return tl.normalize(data | {"titles": titles, "audio": audio, "beat": beat and bool(music_source), "subtitles": subtitles})


def describe_timeline(timeline):
    """The timeline in a few short lines, for the model to read."""
    spans, total = tl.layout(timeline)
    fps = timeline["fps"]
    lines = [f"Video: {total / fps:.1f} seconds"]
    for i, (clip, span) in enumerate(zip(timeline["clips"], spans), 1):
        lines.append(f"Clip {i}: starts {span['start'] / fps:.1f}, lasts {span['frames'] / fps:.1f} seconds, transition {clip['transition']['type']}, volume {clip['volume']}, file {clip['src'][:80]}")
    lines += [f"Title {i}: \"{title['text'][:80]}\" at {title['start']:.1f} for {title['duration']:.1f} seconds" for i, title in enumerate(timeline["titles"], 1)]
    lines += [f"Audio {i}: volume {audio['volume']}, file {audio['src'][:80]}" for i, audio in enumerate(timeline["audio"], 1)]
    return "\n".join(lines)


def _between(value, low, high, name):
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            pass
    return tl.number(value, low, high, name)


def edit_timeline(timeline, ops):
    """Apply edits to a copy. Returns (new timeline, notes about edits that could not be made)."""
    timeline = tl.normalize(timeline)
    notes = []
    for op in ops[:200]:
        draft = copy.deepcopy(timeline)
        try:
            _edit(draft, op)
            timeline = tl.normalize(draft)
        except (ValueError, KeyError, TypeError) as error:
            notes.append(f"Skipped {_text(op.get('op'), 40, 'an edit')}: {error}.")
    return timeline, notes


def _edit(timeline, op):
    kind, clips = op.get("op"), timeline["clips"]

    def index(key="clip"):
        value = op.get(key)
        value = int(value) if isinstance(value, str) and value.strip().isdecimal() else value
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= len(clips):
            raise ValueError(f"there is no clip {value}")
        return value - 1

    def chosen():
        return clips if op.get("clip", "all") == "all" else [clips[index()]]

    def name(options):
        value = _name(op.get("name"), options, None)
        if value is None:
            raise ValueError(f"choose one of {', '.join(options)}")
        return value

    if kind == "remove":
        clips.pop(index())
    elif kind == "move":
        source, target = index(), index("to")
        clips.insert(target, clips.pop(source))
    elif kind == "trim":
        clip = clips[index()]
        length = clip["out"] - clip["in"]
        start, end = _between(op.get("start", 0), 0, length, "start"), _between(op.get("end", length), 0, length, "end")
        clip["in"], clip["out"] = clip["in"] + start, clip["in"] + end
        clip["keyframes"] = shift_keyframes(clip["keyframes"], start)
    elif kind == "split":
        i = index()
        clips[i:i + 1] = split_clip(clips[i], _between(op.get("at"), 0, tl.MAX_SECONDS, "at"))
    elif kind == "transition":
        for clip in chosen():
            clip["transition"] = {"type": name(tl.TRANSITIONS), "duration": _between(op.get("seconds", CUT), 0, 60, "seconds")}
    elif kind == "look":
        for clip in chosen():
            clip["color"] = dict(tl.LOOKS[name(tl.LOOKS)])
    elif kind == "animate":
        for clip in chosen():
            clip["keyframes"] = tl.animate(name(tl.ANIMATIONS), clip["out"] - clip["in"])
    elif kind == "volume":
        for clip in chosen():
            clip["volume"] = _between(op.get("value"), 0, 4, "volume")
    elif kind == "music_volume":
        for audio in timeline["audio"]:
            audio["volume"] = _between(op.get("value"), 0, 4, "volume")
    elif kind == "title":
        length = _between(op.get("seconds", 3), 0.05, tl.MAX_SECONDS, "seconds")
        text = _text(op.get("text"), 2000)
        if not text:
            raise ValueError("the title has no text")
        timeline["titles"].append({
            "text": text, "start": _between(op.get("start", 0), 0, tl.MAX_SECONDS, "start"), "duration": length,
            "keyframes": tl.animate(_name(op.get("animation"), tl.ANIMATIONS, "fade in and out"), length),
        })
    elif kind == "remove_titles":
        timeline["titles"] = []
    else:
        raise ValueError("this edit does not exist")


def shift_keyframes(keyframes, start):
    """Keyframes for a clip that now begins `start` seconds later, keeping the motion in place."""
    if not keyframes or start == 0:
        return keyframes
    return [{"t": 0} | tl.value_at(keyframes, start)] + [frame | {"t": frame["t"] - start} for frame in keyframes if frame["t"] > start]


def split_clip(clip, at):
    if not 0 < at < clip["out"] - clip["in"]:
        raise ValueError("the split point is outside the clip")
    first, second = copy.deepcopy(clip), copy.deepcopy(clip)
    first["out"] = second["in"] = clip["in"] + at
    second["transition"] = {"type": "none", "duration": CUT}
    if clip["keyframes"]:
        first["keyframes"] = [frame for frame in clip["keyframes"] if frame["t"] < at] + [{"t": at} | tl.value_at(clip["keyframes"], at)]
        second["keyframes"] = shift_keyframes(clip["keyframes"], at)
    return [first, second]
