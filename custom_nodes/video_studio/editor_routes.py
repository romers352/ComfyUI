"""The web API behind the timeline editor: its files, projects, media, uploads and export."""
import asyncio
import hashlib
import json
import os
import pathlib
import random
import re
import shutil
import threading
import time
import unicodedata
import uuid
from concurrent.futures import ThreadPoolExecutor

import av
from aiohttp import web

import folder_paths

from . import assistant, autoedit, cast as people, cleaning, director, models, project, recipes, timeline as tl
from .encode import Export
from .nodes import FOLDER, _next_file, _result, backwards, small_picture
from .plan import _text, directed, wishes
from .routes import PROBLEMS, _error, _one_of, _request, post, routes

EDITOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "editor")
IDLE = 900  # seconds after which an export without news is given up
PROFILES = {"best": 16, "small": 24}  # name: H.264 quality, lower is better
exports = {}  # id: Export
endings = {}  # id: an export in its last step, and the task that does it
uploaded = {}  # id: address of the finished file

routes.static("/video_studio/editor", EDITOR)
routes.static("/video_studio/library", os.path.join(EDITOR, "library"))


@routes.get("/video_studio/library_list/{folder}")
async def library(request):
    folder = request.match_info["folder"]
    if folder not in ("fonts", "sfx", "svg", "elements"):
        return _error("There is no such library folder")
    top = pathlib.Path(EDITOR, "library", folder)
    files = sorted((path.name, path.relative_to(top).as_posix(), path.stat().st_size) for path in top.rglob("*") if path.is_file() and path.suffix not in (".txt", ".md"))
    return web.json_response([{"name": name, "rel": rel, "size": size, "src": f"/video_studio/library/{folder}/{project.quote(rel)}"} for name, rel, size in files])


# ---------- media ----------

@routes.get("/video_studio/media")
async def media(request):
    """What ComfyUI made for videos, newest first."""
    folder, found = os.path.join(folder_paths.get_output_directory(), FOLDER), []
    if os.path.isdir(folder):
        with os.scandir(folder) as entries:
            found = [(entry.stat().st_mtime, entry.name) for entry in entries if entry.is_file() and entry.name.endswith((".mp4", ".flac", ".webm"))]
    return web.json_response([{"name": name, "src": project.media_url(f"{FOLDER}/{name} [output]")} for _, name in sorted(found, reverse=True)[:200]])


@routes.get("/video_studio/media/{path:.+}")
async def media_file(request):
    url = project.MEDIA_URL + project.quote(request.match_info["path"])
    try:
        path = project.media_path(url)
    except ValueError as error:
        return _error(error)
    if not os.path.isfile(path):
        return web.json_response({"error": "File not found"}, status=404)
    headers = {"Content-Type": project.content_type(path), "X-Content-Type-Options": "nosniff"}
    if headers["Content-Type"] == "image/svg+xml":  # no scripts from a picture; with --offline ComfyUI replaces the policy, so it also never opens as a page
        headers |= {"Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:", "Content-Disposition": "attachment"}
    return web.FileResponse(path, headers=headers)


@routes.get("/video_studio/files")
async def files(request):
    """What the media pool shows."""
    found, more = await asyncio.to_thread(project.files)
    return web.json_response({"files": found, "more": more})


_pictures = ThreadPoolExecutor(2)  # a pool that is scrolled fast must not keep saving and opening projects waiting


@routes.get("/video_studio/small/{path:.+}")
async def small(request):
    """A small picture of a video or an image. It is made once, and lost when ComfyUI empties its folder for temporary files."""
    source = project.MEDIA_URL + project.quote(request.match_info["path"])
    try:
        path, target = project.media_path(source), os.path.join(folder_paths.get_temp_directory(), FOLDER, "small", f"{_state(source)}.jpg")
        if not os.path.isfile(target):
            await asyncio.get_running_loop().run_in_executor(_pictures, small_picture, path, target)
    except Exception as error:  # damaged files fail in many ways; they are shown without a picture
        return web.json_response({"error": str(error)}, status=404)
    return web.FileResponse(target, headers={"Cache-Control": "max-age=31536000, immutable" if "v" in request.query else "no-cache"})


@post("media_info")
async def media_info(data):
    sources = data.get("srcs")
    if not isinstance(sources, list) or len(sources) > 2000:
        raise ValueError("srcs must be a list")

    def look(source):
        try:
            path = project.media_path(source)
            if not data.get("stat"):
                return project.media_info(path)
            found = os.stat(path)
            return {"size": found.st_size, "mtimeMs": round(found.st_mtime * 1000)}
        except (ValueError, OSError):
            return None

    # the editor's own library is always there
    sources = [source for source in sources if isinstance(source, str) and source.startswith(project.MEDIA_URL)]
    return {"info": await asyncio.to_thread(lambda: {source: look(source) for source in sources})}


def _state(source):
    """A name for one state of a file: what is known about it does not count any more once it is changed."""
    found = os.stat(project.media_path(source))
    return hashlib.sha256(f"{source}|{found.st_size}|{found.st_mtime_ns}".encode()).hexdigest()[:32]


def _transcript_file(source):
    return os.path.join(folder_paths.get_output_directory(), FOLDER, "transcripts", f"{_state(source)}.json")


@routes.get("/video_studio/transcript")
async def transcript(request):
    try:
        with open(_transcript_file(request.query.get("src")), encoding="utf-8") as file:
            return web.json_response({"transcript": json.load(file)})
    except PROBLEMS:
        return web.json_response({"transcript": None})


@routes.post("/video_studio/transcript")
async def save_transcript(request):
    try:
        data = await request.json()
        if not isinstance(data, dict) or not isinstance(data.get("words"), list):
            raise ValueError("This is not a transcript")
        project.write_json(_transcript_file(request.query.get("src")), data)
    except PROBLEMS as error:
        return _error(error)
    return web.json_response({"words": len(data["words"])})


@post("workflow")
async def workflow(data):
    """The workflow that is kept in a file, to open it on the canvas."""
    return await asyncio.to_thread(project.workflow_in, data.get("src"))


@post("media_item")
async def media_item(data):
    """What a node said about a file it saved. ComfyUI forgets that when memory is short, but still knows the name."""
    name = data.get("name") if isinstance(data.get("name"), str) else ""
    path = project.media_path(project.media_url(name))
    if not os.path.isfile(path):
        raise ValueError("The file is gone. Change the text a little and try again")
    return await asyncio.to_thread(_result, name)


# ---------- the user's own animation presets and templates, for all projects ----------

def _saved_folder(request):
    kind = request.match_info["kind"]
    if kind not in ("presets", "templates"):
        raise ValueError("There is no such list")
    return pathlib.Path(folder_paths.get_output_directory(), FOLDER, kind)


@routes.get("/video_studio/saved/{kind}")
async def saved(request):
    found = []
    try:
        for path in sorted(_saved_folder(request).glob("*.json")):
            try:
                found.append(json.loads(path.read_text(encoding="utf-8")))
            except PROBLEMS:
                pass  # the others can still be used
    except PROBLEMS as error:
        return _error(error)
    return web.json_response(found)


@routes.post("/video_studio/saved/{kind}")
async def save_own(request):
    try:
        folder, data = _saved_folder(request), await request.json()
        item = data.get("item") if isinstance(data, dict) else None
        if not isinstance(item, dict) or not all(isinstance(item.get(key), str) and 0 < len(item[key]) <= 100 for key in ("id", "name")):
            raise ValueError("This needs a name")
        name = item["id"] if re.fullmatch(r"[a-z0-9-]{1,80}", item["id"]) else hashlib.sha256(item["id"].encode("utf-8", "replace")).hexdigest()[:32]
        file = f"{folder.name[:-1]}-{name}.json"  # with a word in front, because Windows has no files called con or nul
        project.write_json(str(folder / file), item)
    except PROBLEMS as error:
        return _error(error)
    return web.json_response({"name": item["name"], "file": f"output/{FOLDER}/{folder.name}/{file}"})


def receive(path):
    """A route that takes raw bytes. Large files arrive in several parts, because proxies refuse long requests."""
    def wrap(handler):
        @routes.post(f"/video_studio/{path}")
        async def handle(request):
            try:
                return web.json_response(await asyncio.to_thread(handler, request, await request.read()))
            except PROBLEMS as error:
                return _error(error)
        return handler
    return wrap


def _whole(request, name):
    value = request.query.get(name, "")
    if not re.fullmatch(r"\d{1,15}", value):
        raise ValueError(f"{name} must be a whole number")
    return int(value)


@receive("upload")
def upload(request, data):
    key, name, offset = request.query.get("id", ""), request.query.get("name", ""), _whole(request, "offset")
    name = re.sub(r"[^\w\-. ()]+", "_", name).strip(". ")
    if not re.fullmatch(r"[0-9a-f-]{36}", key):
        raise ValueError("id must be a UUID")
    if project.kind_of(name) is None:
        raise ValueError("This file type cannot be used")
    if key in uploaded and os.path.isfile(project.media_path(uploaded[key])):  # the answer to the last part got lost on the way
        return {"src": uploaded[key]}
    folder = os.path.join(folder_paths.get_input_directory(), FOLDER)
    os.makedirs(folder, exist_ok=True)
    waiting = os.path.join(folder, f".{key}.part")
    size = os.path.getsize(waiting) if os.path.exists(waiting) else 0
    if offset > size:
        raise ValueError("A part of the file is missing")
    with open(waiting, "r+b" if size else "wb") as file:  # a part that arrives twice is written to the same place
        file.seek(offset)
        file.write(data)
    if "last" not in request.query:
        return {}
    stem, extension = os.path.splitext(name)
    stem = stem.encode()[:200].decode(errors="ignore")  # Linux allows 255 bytes, and a letter can take four
    for number in range(100_000):
        file = f"{stem}{f'_{number}' if number else ''}{extension.lower()}"
        try:
            open(os.path.join(folder, file), "x").close()  # takes the name, so no other upload can
            break
        except FileExistsError:
            continue
    os.replace(waiting, os.path.join(folder, file))
    for old in list(uploaded)[:-100]:
        uploaded.pop(old, None)
    uploaded[key] = project.media_url(f"{FOLDER}/{file} [input]")
    return {"src": uploaded[key]}


# ---------- projects ----------

@routes.get("/video_studio/projects")
async def projects(request):
    return web.json_response(await asyncio.to_thread(project.listing))


@post("projects")
async def new_project(data):
    """A project from a finished video, or an empty one."""
    name = " ".join(str(data.get("name") or "Untitled Project").split())[:120]
    if data.get("timeline"):
        made = await asyncio.to_thread(project.from_timeline, data["timeline"], name)
        if data.get("keep") is False:
            return {"project": made}  # the open project takes it in
    else:
        size = {key: int(tl.number(data.get(key, default), 16, 4096, key)) // 2 * 2 for key, default in (("width", 1280), ("height", 720))}
        made = project.empty(name, **size, fps=tl.number(data.get("fps", 24), 1, 120, "fps"))
    return {"id": await asyncio.to_thread(project.create, made)}


@routes.get("/video_studio/projects/{key}")
async def open_project(request):
    key = request.match_info["key"]
    try:
        return web.json_response(await asyncio.to_thread(project.load, key), headers={"X-FableCut-Project": key, "Cache-Control": "no-store"})
    except ValueError as error:
        return web.json_response({"error": str(error)}, status=404)
    except PROBLEMS as error:
        return _error(error)


@routes.put("/video_studio/projects/{key}")
async def save_project(request):
    try:
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError("Send a JSON object")
        await asyncio.to_thread(project.save, request.match_info["key"], data)
    except project.Conflict:
        return web.json_response({"error": "A newer version is already saved"}, status=409)
    except PROBLEMS as error:
        return _error(error)
    return web.json_response({"ok": True})


@post("backup")
async def backup(data):
    """The editor asks for a copy before it deletes a sequence, which cannot be undone."""
    await asyncio.to_thread(project.backup, data.get("id"))
    return {}


# ---------- the assistant and the AI jobs ----------

def _known(request, current):
    return asyncio.to_thread(people.known, request, *(shot["prompt"] for shot in current["shots"]))


@post("edit_project", slow=True)
async def edit_project(data):
    request, current = _request(data), director.clean_project(data.get("project"))
    cast = await _known(request, current)
    return director.edit(await assistant.ask(director.EDIT_SYSTEM, f"{director.describe(current)}\n\nRequest: {request}{people.note(cast)}"), current, cast, request)


@post("auto_edit", slow=True)
async def auto_edit(data):
    request, current = _text(data.get("request"), 8000, "Make the best video from these shots."), director.clean_project(data.get("project"))
    if not current["shots"]:
        raise ValueError("Put some shots on the timeline first")
    cast = await _known(request, current)
    reply = await assistant.ask(director.AUTO_SYSTEM, f"{director.describe(current)}\n\nRequest: {request}", 6000)
    return director.auto(reply, current, data.get("music") is True, data.get("beat") is True, cast)


@post("cut_to_beat", slow=True)
async def cut_to_beat(data):
    """New lengths for a row of shots, so that they change on the beat of a sound file."""
    path = project.media_path(data.get("src"))
    lists = []
    for key, low in (("lengths", 0), ("overlaps", -1e6)):
        values = data.get(key)
        if not isinstance(values, list) or not 1 < len(values) <= director.MAX_SHOTS:
            raise ValueError("Cutting on the beat needs two shots or more")
        lists.append([tl.number(value, low, 1e6, key) for value in values])
    lengths, overlaps = lists
    if len(lengths) != len(overlaps):
        raise ValueError("lengths and overlaps must belong together")
    start, begin, length, fps = (tl.number(data.get(key), low, 1e6, key) for key, low in (("start", -1e6), ("in", 0), ("duration", 0), ("fps", 1)))
    beats = await asyncio.to_thread(autoedit.music_beats, path, start, begin, length)
    if not beats:
        raise ValueError("I could not hear a beat in this music")
    return {"lengths": autoedit.cut_lengths(lengths, overlaps, beats, [1] * len(lengths), fps), "beats": len(beats)}


# One at a time: two would fight over the same file, and over the memory. The others wait without a thread of the pool that saving and opening projects need
_copies = ThreadPoolExecutor(1)


@post("denoise", slow=True)
async def denoise(data):
    """A copy of a sound with less background noise. It is made once and then used again."""
    source, amount = data.get("src"), _one_of(data, "amount", cleaning.LEVELS, "medium")
    path, name = project.media_path(source), f"{FOLDER}/denoised/{_state(source)}_{amount}.flac"
    target = os.path.join(folder_paths.get_output_directory(), name)

    def work():
        if not os.path.isfile(target):  # made while this one waited
            cleaning.clean(path, amount, target)
    if not os.path.isfile(target):
        await asyncio.get_running_loop().run_in_executor(_copies, work)
    info = await asyncio.to_thread(project.media_info, target)
    return {"src": project.media_url(f"{name} [output]"), "name": f"{pathlib.Path(path).stem} ({amount} noise reduction).flac", "duration": info["duration"], "channels": info["audioChannels"]}


@post("reverse", slow=True)
async def reverse(data):
    """A copy of a part of a video that runs backwards, with the sound of `sound`. It is made once and then used again."""
    source, sound = data.get("src"), data.get("sound") or data.get("src")
    start, seconds = tl.number(data.get("in", 0), 0, 1e6, "in"), tl.number(data.get("seconds"), 0.05, 1e6, "Length")
    path, heard = project.media_path(source), project.media_path(sound)
    name, stopped = f"{FOLDER}/reversed/{_state(source)}_{_state(sound)[:8]}_{start:.4f}_{seconds:.4f}.mp4", threading.Event()
    target = os.path.join(folder_paths.get_output_directory(), name)

    def check():
        if stopped.is_set():
            raise ValueError("Stopped.")

    def work():
        check()
        if not os.path.isfile(target):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            backwards(path, heard, start, seconds, target, check)
    try:
        if not os.path.isfile(target):
            await asyncio.get_running_loop().run_in_executor(_copies, work)
        return await asyncio.to_thread(project.media_item, f"{name} [output]", 0) | {"name": f"{pathlib.Path(path).stem} (backwards).mp4"}
    finally:
        stopped.set()  # the thread goes on when only this task is stopped


@post("task")
async def task(data):
    """The workflow for one AI job."""
    kind = _one_of(data, "kind", ("shot", "picture", "music", "voice", "subtitles", *director.TOOLS), None)
    quality = _one_of(data, "quality", recipes.QUALITIES, recipes.DEFAULT)
    size = _one_of(data, "size", models.WHISPER, "small")
    picture = project.start_picture(data["picture"]) if kind == "shot" and data.get("picture") else None
    choices = wishes(data.get("direct")) if kind in ("shot", "picture") else {}
    if picture:
        recipes.check_picture(quality)  # before the user downloads a model that cannot do it
    cast = await asyncio.to_thread(people.known, _text(data.get("text"), 1500)) if kind in ("shot", "picture") else []
    drawn = [] if picture else recipes.pictured(quality, _text(data.get("text"), 1500), cast)
    for member in drawn:
        people.picture_of(member)
    tools = [*(["cast"] if drawn else []), *(["subtitles_large" if (kind, size) == ("subtitles", "large") else kind] if kind not in ("shot", "picture") else [])]
    video = kind in ("shot", "picture") and not (kind == "picture" and drawn) and any(not models.installed(folder, path, repo) for folder, repo, path in models.QUALITY_FILES[quality])
    missing = [*(models.missing(quality) if video else []), *(file for tool in tools for file in models.missing(tool))]
    if missing:
        raise models.Needed(missing, tools=tools, **({"quality": quality, "music": False} if video else {}))

    def words(limit):
        text = _text(data.get("text"), limit)
        if not text:
            raise ValueError("Write what you want first")
        return text

    seed = random.getrandbits(48)
    if kind in ("shot", "picture"):
        prompt, size = directed(words(1500), choices), (tl.number(data.get("width"), 16, 4096, "width"), tl.number(data.get("height"), 16, 4096, "height"))
        if kind == "picture":
            return {"workflow": recipes.picture_workflow(prompt, quality, *size, seed, cast)}
        seconds = tl.number(data.get("seconds", 5), 1, recipes.QUALITIES[quality]["longest"], "Length")
        return {"workflow": recipes.shot_workflow(prompt, quality, *size, seconds, seed, picture, cast)}
    if kind == "music":
        return {"workflow": recipes.music_workflow(words(400), tl.number(data.get("seconds", 30), 1, 240, "Length"), seed)}
    if kind == "voice":
        return {"workflow": recipes.voice_workflow(words(2000), _one_of(data, "voice", models.PEOPLE, next(iter(models.PEOPLE))))}
    project.media_path(data.get("src"))  # only files the editor can show
    clip = {"clip": project.media_name(data["src"]), "start": tl.number(data.get("in", 0), 0, 1e6, "in"), "seconds": tl.number(data.get("seconds"), 0.05, 1e6, "Length")}
    if kind == "subtitles":
        language = str(data.get("language") or "")
        if language and not re.fullmatch(r"[a-z]{2,3}", language):
            raise ValueError("Write the language as two letters, such as en")
        return {"workflow": recipes.node_workflow("VideoStudioTranscribe", **clip, model=size, language=language)}
    return {"workflow": recipes.node_workflow("VideoStudioClipTool", **clip, tool=kind)}


# ---------- export: the editor draws the pictures, this side makes the file ----------

def _export(key):
    if key not in exports:
        raise ValueError("This export has ended. Start it again.")
    return exports[key]


@post("export/begin")
async def begin_export(data):
    for key, old in list(exports.items()):
        if time.monotonic() - old.touched > IDLE:
            await asyncio.to_thread(exports.pop(key).close)
    fps = tl.number(data.get("fps"), 1, 120, "Frame rate")
    crf = PROFILES[_one_of(data, "profile", PROFILES, "best")]
    name = "".join(c for c in str(data.get("name") or "") if c.isalnum() or c in "_- ()[]." or unicodedata.category(c)[0] == "M").strip(" .")[:120] or "export"
    folder, file, _ = _next_file(name, "mp4")
    if shutil.disk_usage(folder).free < 200 * 1024 ** 2:
        raise ValueError("The disk is almost full. Free some space and try again.")
    key = str(uuid.uuid4())
    exports[key] = Export(os.path.join(folder, file), fps, crf, data.get("hasAudio") is True)
    return {"id": key}


@receive("export/sound")
def export_sound(request, data):
    _export(request.query.get("id")).add_sound(_whole(request, "offset"), data)
    return {}


@receive("export/pictures")
def export_pictures(request, data):
    key = request.query.get("id")
    session = _export(key)
    try:
        session.add_pictures(_whole(request, "number"), data)
    except Exception:
        exports.pop(key, None)  # half a batch may be in the file, so it cannot go on
        session.close()
        raise
    return {}


@post("export/end", slow=True)
async def end_export(data):
    key = str(data.get("id"))
    if key not in endings:  # asked twice, when the first answer got lost, it is still one video
        session = _export(key)
        del exports[key]
        for old in [other for other, (_, task) in endings.items() if task.done()][:-20]:
            del endings[old]
        endings[key] = session, asyncio.create_task(_finish(session))
    return await endings[key][1]


async def _finish(session):
    try:
        await asyncio.to_thread(session.finish)
    except (av.FFmpegError, OSError) as error:
        raise ValueError(f"The video could not be written: {error}") from error
    finally:
        await asyncio.to_thread(session.close)
    file = os.path.basename(session.path)
    return {"file": file, "src": project.media_url(f"{FOLDER}/{file} [output]")}


@post("export/cancel")
async def cancel_export(data):
    key = str(data.get("id"))
    if key in exports:
        await asyncio.to_thread(exports.pop(key).close)
    elif key in endings:
        endings[key][0].cancel()
    return {}
