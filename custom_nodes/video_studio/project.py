"""Editor projects: the files the timeline editor opens and saves, and how a finished video becomes one."""
import json
import logging
import math
import os
import re
import shutil
import struct
import threading
import uuid
from urllib.parse import quote, unquote

import av
from PIL import Image, PngImagePlugin

import folder_paths

from . import render, timeline as tl
from .plan import parted

FOLDER = "video_studio"
MEDIA_URL = "/api/video_studio/media/"  # ComfyUI adds /api to every route
MAX_BYTES = 50 * 1024 ** 2
# What a browser can show and what may be uploaded. Nothing here can run as a page (SVG is served locked down).
KINDS = {
    "video": {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo", ".mpg": "video/mpeg", ".mpeg": "video/mpeg"},
    "audio": {".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac", ".wma": "audio/x-ms-wma"},
    "image": {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp", ".avif": "image/avif"},
    "svg": {".svg": "image/svg+xml"},
}
FONT = "Inter"
saving = threading.RLock()


class Conflict(Exception):
    """A newer version of the project is already saved."""


def kind_of(name):
    extension = os.path.splitext(name)[1].lower()
    return next((kind for kind, types in KINDS.items() if extension in types), None)


def content_type(name):
    return KINDS[kind_of(name)][os.path.splitext(name)[1].lower()]


# ---------- media names: "folder/file.mp4 [output]" in ComfyUI, "/api/video_studio/media/output/folder/file.mp4" in the editor ----------

def media_url(name):
    path, _, kind = name.rpartition(" [") if name.endswith("]") else (name, "", "input]")
    return f"{MEDIA_URL}{kind[:-1]}/{quote(path)}"


def media_name(url):
    kind, _, path = url.removeprefix(MEDIA_URL).partition("/") if isinstance(url, str) and url.startswith(MEDIA_URL) else ("", "", "")
    if kind not in ("output", "input", "temp") or not path:
        raise ValueError(f"This file is not in ComfyUI's folders: {str(url)[:200]}")
    return f"{unquote(path)} [{kind}]"


def media_path(url):
    """The file behind an editor address. Raises ValueError for anything outside ComfyUI's media folders."""
    name = media_name(url)
    path = name.rpartition(" [")[0]
    # an address of another computer is refused here, because even looking it up would connect to that computer
    if "\0" in path or path[:1] in ("/", "\\") or os.path.splitdrive(path)[0] or kind_of(path) is None:
        raise ValueError(f"This is not a media file: {name[:200]}")
    return folder_paths.get_annotated_filepath(name)


def start_picture(url):
    """The ComfyUI name of a picture that a shot can start from."""
    path = media_path(url)
    try:
        if kind_of(path) != "image":
            raise ValueError
        Image.open(path).close()  # a file with the name of a picture would only fail when the job runs
    except Exception as error:  # damaged files fail in many ways
        raise ValueError("The start picture is gone, or it is not a picture") from error
    return media_name(url)


def _json(text):
    """JSON as a page can read it: without NaN and numbers that are too large."""
    return json.loads(text, parse_constant=lambda _: None, parse_float=lambda digits: value if math.isfinite(value := float(digits)) else None)


def _animated_png_texts(path):
    """What ComfyUI writes into a moving PNG, in chunks of its own that Pillow leaves out."""
    with open(path, "rb") as file:
        file.seek(8)
        while len(head := file.read(8)) == 8:
            size, name = struct.unpack(">I4s", head)
            if name == b"comf":
                key, _, text = file.read(size).partition(b"\0")
                yield key.decode("latin-1"), text.decode("latin-1")
                size = 0
            file.seek(size + 4, os.SEEK_CUR)


def _texts_in(path):
    """What programs have written into a file beside the picture and the sound: {name: text}."""
    if kind_of(path) == "svg":
        with open(path, encoding="utf-8") as file:
            return _json(file.read().partition("<metadata>")[2].partition("<![CDATA[")[2].partition("]]>")[0])
    if kind_of(path) == "image":
        with open(path, "rb") as file:
            png = file.read(8) == b"\x89PNG\r\n\x1a\n"
        with (PngImagePlugin.PngImageFile if png else Image.open)(path) as picture:  # Image.open refuses very large pictures, but only the texts are read here
            return dict(picture.info) | dict(text.split(":", 1) for text in picture.getexif().values() if isinstance(text, str) and ":" in text) | dict(_animated_png_texts(path) if png else ())  # WebP and JPEG have it as "workflow:{...}"
    with av.open(path) as container:
        return {key: value for holder in (*container.streams, container) for key, value in holder.metadata.items()}


def workflow_in(url):
    """The workflow that ComfyUI has put into a file: {"workflow": as on the canvas} or {"prompt": as it was run}."""
    path, found = media_path(url), {}
    if not os.path.isfile(path):
        raise ValueError(f"This file is gone: {os.path.basename(path)}")
    try:
        found = {str(key).lower(): value for key, value in _texts_in(path).items()}  # Matroska writes the names in capitals
    except Exception:  # damaged files fail in many ways
        logging.debug("Video Studio could not look for a workflow in %s", path, exc_info=True)
    for key, fits in (("workflow", lambda data: isinstance(data.get("nodes"), list)), ("prompt", lambda data: data and all(isinstance(node, dict) and "class_type" in node for node in data.values()))):
        try:
            data = found.get(key)
            data = data if isinstance(data, dict) else _json(data or "")
        except (ValueError, TypeError, RecursionError):
            continue
        if isinstance(data, dict) and fits(data):
            return {key: data}
    raise ValueError("There is no workflow in this file. Only files that were made with ComfyUI's nodes can hold one.")


def media_info(path):
    """What the editor wants to know about a file. Length and size of a damaged file stay unknown."""
    info = {"size": os.path.getsize(path)}
    if kind_of(path) in ("svg", "image"):
        return info
    try:
        with av.open(path) as container:
            for stream in container.streams.video[:1]:
                turned = stream.width and stream.height and _turned(path)
                width, height = render.screen_size(stream, stream)[::-1 if turned else 1]
                info |= {"width": width, "height": height, "codec": stream.codec_context.name}
                if stream.average_rate:
                    info["fps"] = round(float(stream.average_rate), 3)
            info["audioChannels"] = 0
            for stream in container.streams.audio[:1]:
                info |= {"audioChannels": stream.channels, "audioCodec": stream.codec_context.name, "sampleRate": stream.rate}
        info["duration"] = round(render.media_info(path)["duration"], 4)
    except (av.FFmpegError, ValueError, AttributeError):  # a stream in a format that FFmpeg does not know has no codec
        pass
    return info


HELPERS = {f"output/{FOLDER}/{name}" for name in ("denoised", "reversed", "transcripts", "projects", "presets", "templates")} | {"input/clipspace"}


def _media_in(top, root):
    """Every media file in one of ComfyUI's folders, newest first."""
    found, seen = [], set()

    def look(folder, address):
        real = os.path.realpath(folder)
        if address in HELPERS or real in seen or not folder_paths.is_within_directory(top, folder):  # a link can lead back to a folder above, or to files that must not be shown
            return
        seen.add(real)
        try:
            entries = list(os.scandir(folder))
        except OSError:  # gone in the meantime, or not ours to read
            return
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                if entry.is_dir():
                    look(entry.path, f"{address}/{entry.name}")
                elif (kind := kind_of(entry.name)) and (not entry.is_symlink() or folder_paths.is_within_directory(top, entry.path)):
                    stat = entry.stat()
                    found.append({"name": entry.name, "folder": address, "kind": kind, "size": stat.st_size, "changed": round(stat.st_mtime * 1000), "src": f"{MEDIA_URL}{quote(f'{address}/{entry.name}')}"})
            except (OSError, UnicodeEncodeError):  # a dead link, or a name that no address can hold: the others are still shown
                continue

    look(top, root)
    return sorted(found, key=lambda file: file["changed"], reverse=True)


def files(limit=5000):
    """The media files in ComfyUI's output and input folders, the newest of each first. Returns (files, how many older ones each folder has)."""
    found = {"output": _media_in(folder_paths.get_output_directory(), "output"), "input": _media_in(folder_paths.get_input_directory(), "input")}
    return [file for own in found.values() for file in own[:limit]], {root: max(0, len(own) - limit) for root, own in found.items()}


def _turned(path):
    """Phone videos can be stored on their side."""
    with av.open(path) as container:
        frame = next(container.decode(video=0), None)
        return bool(frame and frame.rotation % 180)


# ---------- project files ----------

def _file(key):
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", key):
        raise ValueError("This is not a project name")
    return os.path.join(folder_paths.get_output_directory(), FOLDER, "projects", f"{key}.json")


def load(key):
    try:
        with saving, open(_file(key), encoding="utf-8") as file:  # Windows cannot replace a file while it is open
            text = file.read()
        return json.loads(text)
    except FileNotFoundError:
        raise ValueError("This project does not exist any more") from None
    except RecursionError:
        raise ValueError("This project is damaged") from None


def write_json(path, data):
    """The file is only replaced once everything is written."""
    try:
        text = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
    except RecursionError:
        raise ValueError("This is nested too deeply to save") from None
    if len(text) > MAX_BYTES:
        raise ValueError("This is too large to save")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    waiting = f"{path}.{uuid.uuid4().hex}.part"
    try:
        with open(waiting, "wb") as file:
            file.write(text)
            file.flush()
            os.fsync(file.fileno())  # or a power cut right after this leaves a file full of zeros under the right name
        os.replace(waiting, path)
    finally:
        if os.path.exists(waiting):
            os.remove(waiting)


def save(key, project):
    """Save an edit. The editor counts revisions, so an old tab can never replace newer work."""
    revision = project.get("revision")
    if not isinstance(project.get("clips"), list) or not isinstance(project.get("media"), list) or isinstance(revision, bool) or not isinstance(revision, int):
        raise ValueError("This is not an editor project")
    with saving:
        if revision <= load(key).get("revision", 0):
            raise Conflict
        write_json(_file(key), project)


def create(project):
    key = uuid.uuid4().hex[:12]
    write_json(_file(key), project)
    return key


def backup(key):
    """Keep the project as it is now, beside it as <key>.json.bak."""
    with saving:
        load(key)
        shutil.copyfile(_file(key), f"{_file(key)}.bak")


def listing():
    folder = os.path.dirname(_file("x"))
    found = []
    if os.path.isdir(folder):
        with os.scandir(folder) as entries:
            newest = sorted(((entry.stat().st_mtime, entry.name) for entry in entries if entry.name.endswith(".json")), reverse=True)[:50]
        for changed, name in newest:
            try:
                data = load(name[:-5])
                found.append({"id": name[:-5], "name": str(data.get("name"))[:120], "changed": changed, "clips": len(data["clips"])})
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue
    return found


# ---------- a finished video as an editor project ----------

def empty(name="Untitled Project", width=1280, height=720, fps=24):
    return {"name": name, "width": width, "height": height, "fps": fps, "background": "#000000", "revision": 1, "panSchema": 1, "media": [], "clips": [], "markers": []}


def media_item(name, number):
    """A media entry with everything the editor would otherwise have to find out."""
    path = folder_paths.get_annotated_filepath(name)
    if not os.path.isfile(path):
        raise ValueError(f"File not found: {name}")
    file = os.path.basename(path)
    return {"id": f"m_{number}", "name": file, "kind": kind_of(file) or "video", "src": media_url(name), "folderId": None} | media_info(path)


def _keyframes(frames, width, height):
    """Our keyframes hold every value at once; the editor has one list per value, and x and y in pixels."""
    size = {"x": width, "y": height}
    found = {}
    for key in tl.KEYFRAME:
        values = [frame[key] * size.get(key, 1) for frame in frames]
        if any(value != tl.KEYFRAME[key][2] for value in values):
            found[key] = [{"t": round(frame["t"], 4), "v": round(value, 4), "ease": "linear"} for frame, value in zip(frames, values)]
    return found


def _volume(value):
    # the editor's volume ends at 2; anything louder becomes clip gain in decibels
    return {"volume": value} if value <= 2 else {"volume": 1, "gain": round(20 * math.log10(value), 2)}


def _lane(lanes, start, end):
    """Index of the first lane that is free from start to end, adding one when all are busy."""
    for i, busy in enumerate(lanes):
        if busy <= start + 1e-6:
            lanes[i] = end
            return i
    lanes.append(end)
    return len(lanes) - 1


def from_timeline(timeline, name="My video"):
    """The same video as an editor project: clips on V1, titles above, sound below."""
    timeline = render.trim_to_media(tl.normalize(timeline), folder_paths.get_annotated_filepath)
    width, height, fps = timeline["width"], timeline["height"], timeline["fps"]
    project = empty(name, width, height, fps)
    media = {}

    def item(source):
        if source not in media:
            media[source] = media_item(source, len(media) + 1)
        return media[source]

    spans, _ = tl.layout(timeline)
    for i, (clip, span) in enumerate(zip(timeline["clips"], spans)):
        source = item(clip["src"])
        made = {
            "id": f"c_{i + 1}", "mediaId": source["id"], "kind": source["kind"], "track": "V1",
            "start": span["start"] / fps, "in": clip["in"], "duration": span["frames"] / fps, "name": f"Shot {i + 1}",
            "props": {"fit": clip["fit"]} | _volume(clip["volume"])
                     | {key: round(clip["color"][key] * 100, 2) for key in ("brightness", "contrast", "saturation")}
                     # the editor adds 0.6 per point to red (of 255), ours multiplies by up to 1.25: the same on a middle grey
                     | {"temperature": round(clip["color"]["temperature"] * 32 / 0.6, 2)},
            "keyframes": _keyframes(clip["keyframes"], width, height),
        }
        if source.get("duration"):  # whole pictures can be a little longer than what is left of the file
            made["in"] = max(0, min(made["in"], source["duration"] - made["duration"]))
        if clip["prompt"]:
            prompt, found = parted(clip["prompt"])  # the form shows the choices, so that others can take their place
            made["props"]["studio"] = {"quality": clip["quality"]} | ({"prompt": f"{prompt}.", "direct": dict(found)} if found else {"prompt": clip["prompt"]})
        overlap = span["overlap"] / fps
        if overlap:
            before, kind = project["clips"][-1], clip["transition"]["type"]
            if kind == "fade":
                # through black: the clips meet in the middle, one fades out and then the other fades in
                before["duration"] -= overlap / 2
                before["transitionOut"] = {"type": "fade", "duration": overlap / 2, "studio": True}
                made["transitionIn"] = dict(before["transitionOut"])
                made |= {"start": made["start"] + overlap / 2, "in": made["in"] + overlap / 2, "duration": made["duration"] - overlap / 2}
                made["keyframes"] = {key: [frame | {"t": frame["t"] - overlap / 2} for frame in frames] for key, frames in made["keyframes"].items()}
            else:
                made["transitionIn"] = {"type": {"dissolve": "fade", "slide": "slide-left"}.get(kind, kind), "duration": overlap, "studio": True}  # marks it as ours for editor/studio/ops.js
                if item(timeline["clips"][i - 1]["src"]).get("audioChannels"):
                    level, end = before["props"]["volume"], before["duration"]
                    before["keyframes"]["volume"] = [{"t": end - overlap, "v": level, "ease": "linear", "studio": True}, {"t": end, "v": 0, "ease": "linear"}]
        project["clips"].append(made)

    lanes = []
    for i, title in enumerate(timeline["titles"], 1):
        lane = _lane(lanes, title["start"], title["start"] + title["duration"])
        project["clips"].append({
            "id": f"t_{i}", "mediaId": None, "kind": "text", "track": f"V{lane + 2}", "start": title["start"], "in": 0, "duration": title["duration"], "name": "Title",
            "props": {"text": title["text"], "font": FONT, "fontSize": round(title["size"] / 100 * height, 1), "color": title["color"], "strokeWidth": round(title["size"] / 2500 * height, 1),
                      "x": round((title["x"] - 0.5) * width, 1), "y": round((title["y"] - 0.5) * height, 1), "boxW": round(width * 0.94), "boxH": round(height * 0.4)},
            "keyframes": _keyframes(title["keyframes"], width, height),
        })
    lanes = []
    for i, audio in enumerate(timeline["audio"], 1):
        source, length = item(audio["src"]), audio["out"] - audio["in"]
        lane = _lane(lanes, audio["start"], audio["start"] + length)
        project["clips"].append({
            "id": f"a_{i}", "mediaId": source["id"], "kind": "audio", "track": f"A{lane + 1}", "start": audio["start"], "in": audio["in"], "duration": length,
            "name": "Voice" if audio["voice"] else "Music" if i == 1 else "Sound",
            "props": _volume(audio["volume"]) | ({"studio": {"voice": audio["voice"]}} if audio["voice"] else {}),
            **{key: {"type": "fade", "duration": min(seconds, length / 2)} for key, seconds in (("transitionIn", audio["fade_in"]), ("transitionOut", audio["fade_out"])) if seconds},
        })
    project["media"] = list(media.values())
    return project

