"""Make videos from a notebook cell. Talks only to the ComfyUI on this machine."""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LOG = os.path.join(ROOT, "video_studio.log")
PORT = 8188
# Colab shows the page from another address, which ComfyUI refuses unless that address is named
COLAB = "https://colab.research.google.com"

server = None
output_folder = os.path.join(ROOT, "output")


class VideoStudioError(Exception):
    pass


def say(text, end="\n"):
    sys.stdout.write(text + end)
    sys.stdout.flush()


def log_end(lines=25):
    if not os.path.isfile(LOG):
        return ""
    with open(LOG, encoding="utf-8", errors="replace") as log:
        return "".join(log.readlines()[-lines:])


def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"http://127.0.0.1:{PORT}/{path}", data, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        try:
            problem = json.loads(error.read())["error"]
        except (ValueError, KeyError, TypeError):
            problem = f"ComfyUI answered {error.code}"
        raise VideoStudioError(problem.get("message", problem) if isinstance(problem, dict) else problem) from None
    except OSError as error:
        if server and server.poll() is not None:
            raise VideoStudioError(f"ComfyUI stopped, most often because the memory was full. Run the set up cell again and choose a smaller model or no music.\n\n{log_end()}") from None
        raise VideoStudioError(f"ComfyUI does not answer: {error}") from None


def start(output=None, options=()):
    """Start ComfyUI and wait until it answers. A ComfyUI started here before is replaced."""
    global server, output_folder
    stop()
    output_folder = output or os.path.join(ROOT, "output")
    os.makedirs(output_folder, exist_ok=True)
    command = [sys.executable, "main.py", "--port", str(PORT), "--enable-cors-header", COLAB, "--output-directory", output_folder, *options]
    with open(LOG, "w", encoding="utf-8") as log:
        server = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
    for _ in range(300):
        if server.poll() is not None:
            break
        try:
            return call("api/video_studio/config")
        except VideoStudioError:
            time.sleep(1)
    stop()
    raise VideoStudioError(f"ComfyUI did not start. The end of its log:\n\n{log_end()}")


def stop():
    global server
    if server and server.poll() is None:
        server.terminate()
        server.wait(30)
    server = None


def _wait(text, ask):
    began = time.monotonic()
    while True:
        answer = ask()
        if answer is not None:
            say("")
            return answer
        say(f"\r{text} {int(time.monotonic() - began)} s", end="")
        time.sleep(1)


def job(path, body, text):
    key = call(f"api/video_studio/{path}", body)["job"]

    def ask():
        answer = call(f"api/video_studio/job/{key}")
        return None if "job" in answer else answer
    return _wait(text, ask)


def run(prompt, text="Making the video"):
    """Run a workflow. Returns (path of the finished video, its timeline)."""
    key = call("api/prompt", {"prompt": prompt})["prompt_id"]

    def ask():
        found = call(f"api/jobs/{key}")
        return None if found["status"] in ("pending", "in_progress") else found
    done = _wait(text, ask)
    if done["status"] != "completed":
        raise VideoStudioError((done.get("execution_error") or {}).get("exception_message") or f"The video was {done['status']}")
    output = next(output for output in done["outputs"].values() if "video_studio" in output)
    video = output["images"][0]
    return os.path.join(output_folder, video["subfolder"], video["filename"]), json.loads(output["video_studio"][0])


def make_video(request, quality="small", shape="landscape", seconds=10, music=True, voice=None, subtitles=True, beat=True):
    wanted = {"request": request, "quality": quality, "shape": shape, "seconds": seconds, "music": music, "voice": voice, "subtitles": subtitles, "beat": beat}
    made = job("create", wanted, "The assistant is planning")
    say("\n".join([made["plan"]["title"], *(f"  {i}. {shot['prompt']}" for i, shot in enumerate(made["plan"]["shots"], 1)), *made["notes"]]))
    return run(made["workflow"])


def change_video(request, timeline):
    made = job("edit_timeline", {"request": request, "timeline": timeline}, "The assistant is editing")
    say(" ".join([made["reply"], *made["notes"]]))
    return run({"1": {"class_type": "VideoStudioTimeline", "inputs": {"timeline": json.dumps(made["timeline"]), "name": "video"}}})
