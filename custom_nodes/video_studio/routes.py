import asyncio
import logging
import random
import re
import uuid

import av
from aiohttp import web

from server import PromptServer

from . import assistant, cast as people, models, plan, project, recipes, timeline as tl

routes = PromptServer.instance.routes
download = {"running": False, "message": "", "error": ""}
jobs = {}  # id: asyncio.Task
PROBLEMS = (ValueError, OSError, RecursionError, av.FFmpegError, assistant.AssistantError)  # shown to the user as a message


def _one_of(data, key, options, default):
    value = data.get(key, default)
    if not isinstance(value, str) or value not in options:
        raise ValueError(f"{key} must be one of: {', '.join(options)}")
    return value


def _request(data):
    text = data.get("request")
    if not isinstance(text, str) or not text.strip() or len(text) > 8000:
        raise ValueError("Write what you want, in at most 8000 characters")
    return text.strip()


def _error(error):
    return web.json_response({"error": str(error)} | getattr(error, "lack", {}), status=400)  # with missing models: what to download


def _answer(result):
    return result if isinstance(result, web.Response) else web.json_response(result)


def post(path, slow=False):
    """A JSON route. Mistakes in the request and assistant problems come back as readable messages.

    A slow route answers at once with a job id, because proxies such as Colab's may close long requests.
    """
    def wrap(handler):
        @routes.post(f"/video_studio/{path}")
        async def handle(request):
            try:
                data = await request.json()
                if not isinstance(data, dict):
                    raise ValueError("Send a JSON object")
                if not slow:
                    return _answer(await handler(data))
            except PROBLEMS as error:
                return _error(error)
            for old in [key for key, task in jobs.items() if task.done()][:-200]:  # a page in the background asks only once a minute
                del jobs[old]
            key = str(uuid.uuid4())
            jobs[key] = asyncio.create_task(handler(data))
            return web.json_response({"job": key})
        return handler
    return wrap


@routes.get("/video_studio/job/{key}")
async def job(request):
    task = jobs.get(request.match_info["key"])
    if task is None:
        return web.json_response({"error": "This job is gone. ComfyUI may have restarted."}, status=404)
    if not task.done():
        return web.json_response({"job": request.match_info["key"]})
    if task.cancelled():
        return _error("Stopped.")
    try:
        return _answer(task.result())
    except PROBLEMS as error:
        return _error(error)
    except Exception:  # a node pack whose nodes describe themselves in a way nobody expected, for example
        logging.exception("Video Studio could not finish a job")
        return _error("Something went wrong. See the ComfyUI log.")


@routes.get("/video_studio/config")
async def config(request):
    def absent(quality):
        return not all(models.installed(folder, path, repo) for folder, repo, path in models.QUALITY_FILES[quality[0]])
    return web.json_response({
        "looks": tl.LOOKS, "animations": tl.ANIMATIONS, "transitions": tl.TRANSITIONS, "color": tl.COLOR,
        "qualities": {key: {"label": recipe["label"], "about": recipe["about"], "longest": recipe["longest"], "picture": recipe.get("picture", False), "sizes": recipe["sizes"]}
                      for key, recipe in sorted(recipes.QUALITIES.items(), key=absent)},  # the installed ones first: the pages choose the first one
        "shapes": list(recipes.QUALITIES[recipes.DEFAULT]["sizes"]), "max_seconds": plan.MAX_TOTAL, "voices": list(models.PEOPLE),
        "director": {key: {"label": label, "names": list(names)} for key, (label, names) in plan.DIRECTOR.items()},
    })


def _wanted(data):
    """What to look at or download: one quality, some tools, or both."""
    tools = data.get("tools", [])
    if not isinstance(tools, list) or any(not isinstance(tool, str) or tool not in models.TOOL_FILES for tool in tools):
        raise ValueError(f"tools can be: {', '.join(models.TOOL_FILES)}")
    return [*([_one_of(data, "quality", recipes.QUALITIES, recipes.DEFAULT)] if "quality" in data or not tools else []), *tools]


@post("models")
async def model_status(data):
    found = {file["repo"] + file["name"]: file for what in _wanted(data) for file in models.status(what, data.get("music", True) is not False)}
    return {"files": list(found.values()), "download": download}


@post("download")
async def start_download(data):
    wanted, music = _wanted(data), data.get("music", True) is not False
    if download["running"] and jobs["download"].get_name() == repr((wanted, music)):
        return {"started": True}  # a page asks again when the first answer got lost
    if download["running"]:
        raise ValueError("A download is already running")

    def on_file(name, i, count):
        download["message"] = f"Downloading {i} of {count}: {name}"

    async def work():
        try:
            for what in wanted:
                await asyncio.to_thread(models.download, what, music, on_file)
            download["message"] = "All models are ready"
        except Exception as error:
            logging.exception("Video Studio download failed")
            download["error"] = f"{download['message'] or 'Download'} failed: {type(error).__name__}. See the ComfyUI log."
        finally:
            download["running"] = False

    download.update(running=True, message="Starting", error="")
    jobs["download"] = asyncio.create_task(work(), name=repr((wanted, music)))
    return {"started": True}


def _video(data):
    """What the user has chosen for a video: (quality, shape, music, voice, choices of the director)."""
    quality = _one_of(data, "quality", recipes.QUALITIES, recipes.DEFAULT)
    shape = _one_of(data, "shape", recipes.QUALITIES[quality]["sizes"], "landscape")
    music = data.get("music", True) is not False
    voice, choices = _one_of(data, "voice", models.PEOPLE, None) if data.get("voice") else None, plan.wishes(data.get("direct"))
    return quality, shape, music, voice, choices


def _ready(quality, music, voice, cast, texts):
    """All that a video needs has to be there: the models, and the pictures of the members in `texts`, which are of shots without a picture of their own."""
    drawn = [member for text in texts for member in recipes.pictured(quality, text, cast)]
    for member in drawn:
        people.picture_of(member)
    video, tools = models.missing(quality, music), [tool for tool, used in (("voice", voice), ("cast", drawn)) if used and models.missing(tool)]
    if video or tools:
        raise models.Needed(video + [file for tool in tools for file in models.missing(tool)],
                            "A shot with a picture from the cast needs one more model, which draws how the shot begins. Download it, or remove the picture from the cast: then only the words count." if not video and tools == ["cast"] else "",
                            tools=tools, **({"quality": quality, "music": music} if video else {}))


async def _planned(data, quality, music, voice, choices, put_in):
    """The shots as the model plans them. `put_in`: the director's choices are part of every prompt."""
    request, longest = _request(data), recipes.QUALITIES[quality]["longest"]
    seconds = tl.number(data.get("seconds", 10), 1, plan.MAX_TOTAL, "Length")
    picture = data.get("picture") or None
    if picture:
        recipes.check_picture(quality)
        picture = project.start_picture(project.media_url(str(picture)))
    cast = await asyncio.to_thread(people.known, request)
    await asyncio.to_thread(_ready, quality, music, voice, cast, [request] if not picture or plan.shot_count(seconds, longest) > 1 else [])
    reply = await assistant.ask(plan.PLAN_SYSTEM, plan.plan_question(request, seconds, longest, voice is not None, choices, people.note(cast)), 6000)
    made, notes = plan.clean_plan(reply, request, seconds, longest, choices if put_in else None, cast)
    if picture:
        made["shots"][0]["picture"] = picture
    return made, notes


@post("plan", slow=True)
async def plan_shots(data):
    """Only the plan, for the user to look at and change. The director's choices come to it with "create"."""
    quality, shape, music, voice, choices = _video(data)
    made, notes = await _planned(data, quality, music, voice, choices, False)
    for shot in made["shots"]:
        if "picture" in shot:
            shot["picture"] = project.media_url(shot["picture"])  # the page shows it
    return {"plan": made, "notes": notes, "size": recipes.QUALITIES[quality]["sizes"][shape]}


@post("create", slow=True)
async def create(data):
    """The workflow of a whole video, from the plan that the user has looked at or from one that is made now."""
    quality, shape, music, voice, choices = _video(data)
    if data.get("plan") is None:
        made, notes = await _planned(data, quality, music, voice, choices, True)
    else:
        made, notes = plan.checked_plan(data["plan"], recipes.QUALITIES[quality]["longest"], choices), []
        for shot in made["shots"]:
            if "picture" in shot:
                recipes.check_picture(quality)
                shot["picture"] = project.start_picture(shot["picture"])
    cast = await asyncio.to_thread(people.known, *(shot["prompt"] for shot in made["shots"]))
    await asyncio.to_thread(_ready, quality, music, voice, cast, [shot["prompt"] for shot in made["shots"] if "picture" not in shot])
    return {"plan": made, "notes": notes, "workflow": recipes.build_workflow(
        made, quality, shape, music, random.getrandbits(48), voice, data.get("beat") is True, voice is not None and data.get("subtitles") is True, cast=cast)}


# ---------- the cast ----------

@routes.get("/video_studio/cast")
async def cast_list(request):
    try:
        return web.json_response({"cast": await asyncio.to_thread(people.members)})
    except PROBLEMS as error:
        return _error(error)


@post("cast")
async def save_member(data):
    return {"cast": await asyncio.to_thread(people.save, data.get("name"), data.get("words"), data.get("picture"), data.get("change") is True)}


@post("cast/remove")
async def remove_member(data):
    return {"cast": await asyncio.to_thread(people.remove, data.get("name"))}


@post("cast/describe", slow=True)
async def describe_member(data):
    """Words for a member, from its picture."""
    picture = await asyncio.to_thread(people.picture_of, {"name": plan._text(data.get("name"), 40, "this member"), "picture": data.get("picture")})
    seen, _ = await asyncio.to_thread(assistant.look, [picture])  # a GIF has many pictures, and this is its first one
    if not seen:
        raise ValueError("This picture cannot be read. Choose another one")
    words = plan._text(await assistant.ask(people.DESCRIBE_SYSTEM, "Describe the main person, animal, thing or place in this picture.", 300, [seen[picture]]), 300)
    if not words:
        raise ValueError("I could not describe this picture. Write the words yourself")
    return {"words": words}


def _list(data, key, limit, kind=str):
    found = data.get(key, [])
    if not isinstance(found, list) or len(found) > limit or not all(isinstance(item, kind) for item in found):
        raise ValueError(f"{key} must be a list of at most {limit}")
    return found


@post("chat", slow=True)
async def chat(data):
    history = [{"role": _one_of(item, "role", ("user", "agent"), None), "text": plan._text(item.get("text"), 800)} for item in _list(data, "history", 100, dict)[-8:]]
    files = [re.sub(r"[\r\n]", " ", name)[:255] for name in _list(data, "files", 20)]  # the names as they are, or the loader nodes do not find them
    brain, pictures = _one_of(data, "brain", assistant.BRAINS, "auto"), _list(data, "pictures", assistant.MAX_PICTURES)
    known, opened = await asyncio.to_thread(assistant.templates), data.get("opened")  # the first look takes seconds
    if opened is not None and (not isinstance(opened, str) or opened not in known):
        raise ValueError("opened must be the name of a ready-made workflow")
    found = await assistant.chat(_request(data), data.get("graph"), history, _list(data, "selected", 1000), plan._text(data.get("problem"), 1500), files, opened, pictures, brain)
    for op in found["ops"]:
        if op["op"] == "make_video":
            own = [_request(data), *(item["text"] for item in history if item["role"] == "user")]
            op["request"] = people.tagged(op["request"], await asyncio.to_thread(people.known, *own, *(item["text"] for item in history)), own)
    return found


@post("stop")
async def stop(data):
    """End a slow job that the user no longer wants."""
    if not isinstance(data.get("job"), str) or data["job"] == "download":
        raise ValueError("job must be the id of a job")
    task = jobs.get(data["job"])
    return {"stopped": task is not None and task.cancel()}


@post("edit_timeline", slow=True)
async def edit_timeline(data):
    request, current = _request(data), tl.normalize(data.get("timeline"))
    reply = plan.read_reply(await assistant.ask(plan.EDIT_SYSTEM, f"{plan.describe_timeline(current)}\n\nRequest: {request}"), "ops", "op")
    changed, notes = plan.edit_timeline(current, reply["ops"])
    text = plan._text(reply.get("reply"), 1000, "Done." if changed != current else "I could not turn that into an edit. Try naming the clip number.")
    return {"timeline": changed, "reply": text, "notes": notes}

