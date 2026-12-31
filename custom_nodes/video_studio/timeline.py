"""Timeline data: checks, timing, animation and colour."""
import math
import re

# ponytail: one main video track plus titles and audio, add overlay video tracks when needed
MAX_ITEMS = 500
MAX_SECONDS = 4 * 3600
TRANSITIONS = ["none", "dissolve", "fade", "wipe", "slide"]
FITS = ["contain", "cover"]

# name: (lowest, highest, default)
COLOR = {"brightness": (0, 2, 1), "contrast": (0, 2, 1), "saturation": (0, 2, 1), "temperature": (-1, 1, 0)}
KEYFRAME = {"scale": (0.05, 10, 1), "x": (-3, 3, 0), "y": (-3, 3, 0), "opacity": (0, 1, 1)}

LOOKS = {
    "none": {},
    "cinematic": {"contrast": 1.12, "saturation": 0.88, "temperature": 0.12},
    "warm": {"temperature": 0.4, "saturation": 1.05},
    "cool": {"temperature": -0.4, "saturation": 0.95},
    "vivid": {"contrast": 1.1, "saturation": 1.35},
    "vintage": {"brightness": 1.05, "contrast": 0.88, "saturation": 0.65, "temperature": 0.35},
    "black and white": {"saturation": 0, "contrast": 1.1},
}

# "at" is a fraction of the clip or title length
ANIMATIONS = {
    "none": [],
    "zoom in": [{"at": 0, "scale": 1}, {"at": 1, "scale": 1.2}],
    "zoom out": [{"at": 0, "scale": 1.2}, {"at": 1, "scale": 1}],
    "pan left": [{"at": 0, "scale": 1.15, "x": -0.07}, {"at": 1, "scale": 1.15, "x": 0.07}],  # the camera turns to the left, so the picture goes to the right
    "pan right": [{"at": 0, "scale": 1.15, "x": 0.07}, {"at": 1, "scale": 1.15, "x": -0.07}],
    "fade in": [{"at": 0, "opacity": 0}, {"at": 0.25, "opacity": 1}],
    "fade out": [{"at": 0.75, "opacity": 1}, {"at": 1, "opacity": 0}],
    "fade in and out": [{"at": 0, "opacity": 0}, {"at": 0.15, "opacity": 1}, {"at": 0.85, "opacity": 1}, {"at": 1, "opacity": 0}],
    "slide up": [{"at": 0, "opacity": 0, "y": 0.12}, {"at": 0.2, "opacity": 1, "y": 0}],
}


def number(value, low, high, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (isinstance(value, float) and not math.isfinite(value)):
        raise ValueError(f"{name} must be a number")
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}, got {str(value)[:20]}")
    return value


def _choice(value, options, name):
    if value not in options:
        raise ValueError(f"{name} must be one of: {', '.join(options)}")
    return value


def _items(data, key):
    items = data.get(key, [])
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise ValueError(f"{key} must be a list of objects")
    if len(items) > MAX_ITEMS:
        raise ValueError(f"{key} can hold at most {MAX_ITEMS} items")
    return items


def _source(item, name):
    src = item.get("src")
    if not isinstance(src, str) or not src.strip() or len(src) > 1024:
        raise ValueError(f"{name} has no media file")
    start = number(item.get("in", 0), 0, MAX_SECONDS, f"{name} start point")
    end = number(item.get("out"), 0, MAX_SECONDS, f"{name} end point")
    if end <= start:
        raise ValueError(f"{name} must end after it starts")
    return {"src": src, "in": start, "out": end, "volume": number(item.get("volume", 1), 0, 4, f"{name} volume")}


def _note(item, key):
    """Optional text about how a clip was made. It never changes the picture."""
    value = item.get(key, "")
    if not isinstance(value, str) or len(value) > 2000:
        raise ValueError(f"{key} must be text of at most 2000 characters")
    return value


def _shot(item):
    """A title or voice that belongs to a shot gets its time when the shots have their final length (autoedit.finish)."""
    return None if item.get("shot") is None else int(number(item["shot"], 0, 1000, "shot"))


def _keyframes(item, name):
    frames = []
    for frame in _items(item, "keyframes"):
        clean = {"t": number(frame.get("t"), 0, MAX_SECONDS, f"{name} keyframe time")}
        for key, (low, high, default) in KEYFRAME.items():
            clean[key] = number(frame.get(key, default), low, high, f"{name} keyframe {key}")
        frames.append(clean)
    return sorted(frames, key=lambda frame: frame["t"])


def normalize(data):
    """Return a checked copy with every default filled in, or raise ValueError."""
    if not isinstance(data, dict):
        raise ValueError("The timeline must be a JSON object")
    width = number(data.get("width", 1280), 16, 4096, "Width")
    height = number(data.get("height", 720), 16, 4096, "Height")
    result = {
        "version": 1,
        "width": int(width) // 2 * 2,  # H.264 needs even sizes
        "height": int(height) // 2 * 2,
        "fps": number(data.get("fps", 24), 1, 120, "Frame rate"),
        "beat": data.get("beat") is True,  # still to do: cut on the beat of the first music
        "subtitles": data.get("subtitles") is True,  # still to do: show what the voice says
        "clips": [],
        "titles": [],
        "audio": [],
    }
    for i, clip in enumerate(_items(data, "clips"), 1):
        name = f"Clip {i}"
        color = clip.get("color") or {}
        transition = clip.get("transition") or {}
        if not isinstance(color, dict) or not isinstance(transition, dict):
            raise ValueError(f"{name} has a broken color or transition setting")
        result["clips"].append(_source(clip, name) | {
            "fit": _choice(clip.get("fit", "contain"), FITS, f"{name} fit"),
            "transition": {
                "type": _choice(transition.get("type", "none"), TRANSITIONS, f"{name} transition"),
                "duration": number(transition.get("duration", 0.5), 0, 60, f"{name} transition length"),
            },
            "color": {key: number(color.get(key, default), low, high, f"{name} {key}") for key, (low, high, default) in COLOR.items()},
            "keyframes": _keyframes(clip, name),
            "prompt": _note(clip, "prompt"),
            "quality": _note(clip, "quality"),
        })
    if not result["clips"]:
        raise ValueError("Add at least one clip to the timeline")
    for i, title in enumerate(_items(data, "titles"), 1):
        name = f"Title {i}"
        text = title.get("text")
        if not isinstance(text, str) or len(text) > 2000:
            raise ValueError(f"{name} needs text of at most 2000 characters")
        color = title.get("color", "#ffffff")
        if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValueError(f"{name} color must look like #ffffff")
        result["titles"].append({
            "text": text,
            "start": number(title.get("start", 0), 0, MAX_SECONDS, f"{name} start"),
            "duration": number(title.get("duration", 3), 0.05, MAX_SECONDS, f"{name} length"),
            "size": number(title.get("size", 8), 1, 50, f"{name} size"),
            "color": color,
            "x": number(title.get("x", 0.5), 0, 1, f"{name} x"),
            "y": number(title.get("y", 0.85), 0, 1, f"{name} y"),
            "shot": _shot(title),
            "keyframes": _keyframes(title, name),
        })
    for i, audio in enumerate(_items(data, "audio"), 1):
        name = f"Audio {i}"
        result["audio"].append(_source(audio, name) | {
            "start": number(audio.get("start", 0), 0, MAX_SECONDS, f"{name} start"),
            "fade_in": number(audio.get("fade_in", 0), 0, 600, f"{name} fade in"),
            "fade_out": number(audio.get("fade_out", 0), 0, 600, f"{name} fade out"),
            "voice": _note(audio, "voice"),
            "shot": _shot(audio),
        })
    if layout(result)[1] > MAX_SECONDS * result["fps"]:
        raise ValueError("The timeline is longer than 4 hours")
    return result


def to_frames(seconds, fps):
    return math.floor(seconds * fps + 0.5)


def layout(timeline):
    """Place clips one after another. Returns ([{start, frames, overlap}], total frames)."""
    fps = timeline["fps"]
    spans, end = [], 0
    for clip in timeline["clips"]:
        frames = max(1, to_frames(clip["out"] - clip["in"], fps))
        overlap = 0
        if spans and clip["transition"]["type"] != "none":
            # half of each clip at most, so the transitions at both ends of a clip never meet
            overlap = min(to_frames(clip["transition"]["duration"], fps), spans[-1]["frames"] // 2, frames // 2)
        start = end - overlap
        end = start + frames
        spans.append({"start": start, "frames": frames, "overlap": overlap})
    return spans, end


def value_at(keyframes, t):
    """Animated values at t seconds, in a straight line between keyframes."""
    if not keyframes:
        return {key: default for key, (_, _, default) in KEYFRAME.items()}
    before = after = keyframes[0]
    for frame in keyframes:
        after = frame
        if frame["t"] > t:
            break
        before = frame
    gap = after["t"] - before["t"]
    mix = min(1, max(0, (t - before["t"]) / gap)) if gap > 0 else 0
    return {key: before[key] + (after[key] - before[key]) * mix for key in KEYFRAME}


def transition_layers(kind, progress):
    """How to draw the outgoing and incoming clip: gain, horizontal shift and visible part (0 to 1)."""
    out, new = {"gain": 1, "shift": 0, "left": 0, "right": 1}, {"gain": 1, "shift": 0, "left": 0, "right": 1}
    if kind == "dissolve":
        out["gain"], new["gain"] = 1 - progress, progress
    elif kind == "fade":
        out["gain"], new["gain"] = max(0, 1 - 2 * progress), max(0, 2 * progress - 1)
    elif kind == "wipe":
        out["left"] = new["right"] = progress
    elif kind == "slide":
        out["shift"], new["shift"] = -progress, 1 - progress
    return out, new


def _multiply(a, b):
    """Combine two 3x4 colour matrices; b is applied first."""
    return [[sum(a[row][k] * b[k][col] for k in range(3)) + (a[row][3] if col == 3 else 0) for col in range(4)] for row in range(3)]


def color_matrix(color):
    """Brightness, contrast, saturation, then temperature, as one 3x4 matrix on 0-1 RGB."""
    b, c, s, t = (color[key] for key in ("brightness", "contrast", "saturation", "temperature"))
    offset = 0.5 - 0.5 * c
    light = [[b * c, 0, 0, offset], [0, b * c, 0, offset], [0, 0, b * c, offset]]
    luma = (0.213, 0.715, 0.072)
    saturate = [[luma[col] * (1 - s) + (s if row == col else 0) for col in range(3)] + [0] for row in range(3)]
    warmth = [[1 + 0.25 * t, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1 - 0.25 * t, 0]]
    return _multiply(warmth, _multiply(saturate, light))


def animate(name, duration):
    """Turn a named animation into keyframes for something `duration` seconds long."""
    return [{"t": frame["at"] * duration} | {key: frame.get(key, default) for key, (_, _, default) in KEYFRAME.items()} for frame in ANIMATIONS[name]]
