"""Make videos from a notebook cell. Talks only to the ComfyUI on this machine."""
import hashlib
import http.client
import json
import os
import re
import secrets
import signal
import socket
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
# Cloudflare's program for a free web address. Only this version is used, because its checksum is known
TUNNEL = "https://github.com/cloudflare/cloudflared/releases/download/2026.12.2/cloudflared-linux-amd64"
TUNNEL_SHA256 = "758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2"
NAME_SERVER = "kevin.ns.cloudflare.com"  # one of the two of trycloudflare.com
TUNNEL_FILE, TUNNEL_LOG = os.path.join(ROOT, "cloudflared"), os.path.join(ROOT, "cloudflared.log")
KEY = secrets.token_urlsafe(24)  # part of the link: ComfyUI has no login, and anybody can open a Cloudflare address

server = None
tunnel = None
output_folder = os.path.join(ROOT, "output")


class VideoStudioError(Exception):
    pass


def say(text, end="\n"):
    sys.stdout.write(text + end)
    sys.stdout.flush()


def log_end(lines=25, path=LOG):
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as log:
        return "".join(log.readlines()[-lines:])


def _check_server():
    if server and server.poll() is not None:
        raise VideoStudioError(f"ComfyUI stopped, most often because the memory was full. Run the set up cell again and choose a smaller model or no music.\n\n{log_end()}") from None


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
        _check_server()
        raise VideoStudioError(f"ComfyUI does not answer: {error}") from None


def start(output=None, options=()):
    """Start ComfyUI and wait until it answers. A ComfyUI started here before is replaced."""
    global server, output_folder
    stop()
    output_folder = output or os.path.join(ROOT, "output")
    os.makedirs(output_folder, exist_ok=True)
    command = [sys.executable, "main.py", "--port", str(PORT), "--enable-cors-header", COLAB, "--output-directory", output_folder, *options]
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)  # ComfyUI inherits this: the stop button of a cell reaches every program of the notebook
    try:
        with open(LOG, "w", encoding="utf-8") as log:
            server = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, env={**os.environ, "VIDEO_STUDIO_KEY": KEY})
    finally:
        signal.signal(signal.SIGINT, before)
    for _ in range(300):
        if server.poll() is not None:
            break
        try:
            return call("api/video_studio/config")
        except VideoStudioError:
            time.sleep(1)
    stop()
    raise VideoStudioError(f"ComfyUI did not start. The end of its log:\n\n{log_end()}")


def _tunnel_program():
    if not os.path.isfile(TUNNEL_FILE):
        try:
            with urllib.request.urlopen(TUNNEL, timeout=60) as response:
                data = response.read()
        except (OSError, http.client.HTTPException) as error:  # the second one: the download was cut off
            raise VideoStudioError(f"Cloudflare's program could not be downloaded: {error}") from None
        if hashlib.sha256(data).hexdigest() != TUNNEL_SHA256:
            raise VideoStudioError("Cloudflare's program is not the expected file, so it was not started.")
        with open(TUNNEL_FILE + ".part", "wb") as file:
            file.write(data)
        os.chmod(TUNNEL_FILE + ".part", 0o755)
        os.replace(TUNNEL_FILE + ".part", TUNNEL_FILE)
    return TUNNEL_FILE


def _refused(address, headers):
    """Whether a visitor without the key is sent away. None when ComfyUI cannot be reached there."""
    try:
        urllib.request.urlopen(urllib.request.Request(address, headers=headers), timeout=20).close()
    except urllib.error.HTTPError as error:
        return True if b"It ends with a key" in error.read() else None  # Cloudflare has error pages of its own
    except OSError:
        return None
    return False


def _has_name(host):
    """Whether the name exists already. Asks Cloudflare's own name server, because others remember a "no" for a minute."""
    question = b"\0\1\0\0\0\1\0\0\0\0\0\0" + b"".join(bytes([len(part)]) + part.encode() for part in host.split(".")) + b"\0\0\1\0\1"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line:
        line.settimeout(3)
        try:
            line.sendto(question, (NAME_SERVER, 53))
            return line.recv(512)[7] > 0  # the number of answers
        except OSError:
            return False


def _until(ready, seconds):
    """Ask until there is an answer, the time is over or the tunnel has ended."""
    end = time.monotonic() + seconds
    while not (answer := ready()) and tunnel.poll() is None and time.monotonic() < end:
        time.sleep(2)
    return answer


def _registered():
    said = log_end(200, TUNNEL_LOG)
    address = re.search(r"https://((?!api\.)[\w-]+\.trycloudflare\.com)", said)
    return address and "Registered tunnel connection" in said and address[1]


def open_address():
    """Give ComfyUI a web address of its own. Returns the link, which only works with the key in it."""
    global tunnel
    call("api/video_studio/config")
    if not _refused(f"http://127.0.0.1:{PORT}/", {"Cf-Ray": "test"}):
        raise VideoStudioError("ComfyUI would be open to everybody. Run the set up cell again.")
    close_address()
    say("Asking Cloudflare for a web address. This takes about a minute.")
    program = _tunnel_program()
    try:
        with open(TUNNEL_LOG, "w", encoding="utf-8") as log:
            tunnel = subprocess.Popen([program, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{PORT}"], stdout=log, stderr=subprocess.STDOUT)
        host = _until(_registered, 60)
        if not host:
            raise VideoStudioError(f"Cloudflare gave no address. Try again in a few minutes, or choose another way to open it.\n\n{log_end(5, TUNNEL_LOG)}")
        _until(lambda: _has_name(host), 90)
        # From outside, like everybody else: ComfyUI has to answer there, and to refuse a visitor without the key
        refused = _refused(f"https://{host}/", {"User-Agent": "Video Studio"})
        if refused is False:
            raise VideoStudioError("ComfyUI was open to everybody, so the address was closed again.")
        if refused is None:
            say("The address does not answer yet. If the page does not open, wait a minute and try again.")
        return f"https://{host}/?key={KEY}"
    except BaseException:  # also when the cell is stopped
        close_address()
        raise


def keep_open():
    """Show what ComfyUI is doing until the cell is stopped or the address is gone."""
    try:
        with open(LOG, encoding="utf-8", errors="replace", newline="") as log:  # as it is, so that a progress bar stays one line
            log.seek(0, os.SEEK_END)
            while tunnel.poll() is None:
                _check_server()
                say(log.read(), end="")
                time.sleep(2)
        raise VideoStudioError("The address is gone. Run this cell again for a new one.")
    except KeyboardInterrupt:
        say("\nThe address is closed. ComfyUI still runs for the cells below.")
    finally:
        close_address()


def close_address():
    global tunnel
    if tunnel and tunnel.poll() is None:
        tunnel.kill()  # when asked politely, it waits half a minute for its visitors
        tunnel.wait()
    tunnel = None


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


def make_video(request, quality="fast", shape="landscape", seconds=10, music=True, voice=None, subtitles=True, beat=True):
    wanted = {"request": request, "quality": quality, "shape": shape, "seconds": seconds, "music": music, "voice": voice, "subtitles": subtitles, "beat": beat}
    made = job("create", wanted, "The assistant is planning")
    say("\n".join([made["plan"]["title"], *(f"  {i}. {shot['prompt']}" for i, shot in enumerate(made["plan"]["shots"], 1)), *made["notes"]]))
    return run(made["workflow"])


def change_video(request, timeline):
    made = job("edit_timeline", {"request": request, "timeline": timeline}, "The assistant is editing")
    say(" ".join([made["reply"], *made["notes"]]))
    return run({"1": {"class_type": "VideoStudioTimeline", "inputs": {"timeline": json.dumps(made["timeline"]), "name": "video"}}})
