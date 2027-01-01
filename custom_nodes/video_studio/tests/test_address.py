"""The web address of the notebook: nobody gets in without the key, and it is only shown when it works and is locked."""
import asyncio
import hashlib
import http.client
import io
import random
import re
import signal
import string
import urllib.error
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from video_studio import notebook_client as client
from video_studio.guard import COOKIE, guard

KEY = "right-key_123"
OUTSIDE = {"Cf-Ray": "8a1b2c3d4e5f-FRA"}


def visit(*requests):
    """Send (method, path, headers) one after the other. Returns (status, headers, text) of each."""
    async def go():
        async def answer(request):
            return web.Response(text="inside")
        app = web.Application(middlewares=[guard(KEY)])
        app.router.add_route("*", "/{path:.*}", answer)
        async with TestClient(TestServer(app)) as browser:
            found = []
            for method, path, headers in requests:
                async with browser.request(method, path, headers=headers, allow_redirects=False) as response:
                    found.append((response.status, response.headers.copy(), await response.text()))
            return found
    return asyncio.run(go())


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE", "OPTIONS"])
@pytest.mark.parametrize("path", ["/", "/ws", "/api/prompt", "/api/view?filename=a.png", "//", "/?key", "/?key=", "/?KEY=right-key_123", "/?key=right-key_12", "/?key=right-key_1234", "/?key=%F0%9F%98%80", "/right-key_123"])
def test_nobody_gets_in_from_outside_without_the_key(method, path):
    [(status, headers, text)] = visit((method, path, OUTSIDE))
    assert status == 403 and "Set-Cookie" not in headers and "inside" not in text and KEY not in text


@pytest.mark.parametrize("headers", [{"cf-ray": "x"}, {"Host": "a-b-c.trycloudflare.com"}, {"Cf-Ray": "", "Host": "localhost"}, OUTSIDE | {"Host": "127.0.0.1:8188"}, OUTSIDE | {"Cookie": f"other={KEY}"}, OUTSIDE | {"Cookie": f"{COOKIE}="}])
def test_a_visitor_cannot_pretend_to_be_inside(headers):
    assert visit(("GET", "/", headers))[0][0] == 403


def test_guessed_keys_do_not_open():
    dice = random.Random(1)
    guesses = {"".join(dice.choices(string.ascii_letters + string.digits + "-_", k=dice.randint(1, 40))) for _ in range(150)} - {KEY}
    answers = visit(*(("GET", f"/?key={guess}", OUTSIDE) for guess in guesses), *(("GET", "/", OUTSIDE | {"Cookie": f"{COOKIE}={guess}"}) for guess in guesses))
    assert {status for status, _, _ in answers} == {403}


def test_the_link_lets_in_and_hides_the_key():
    [(status, headers, _)] = visit(("GET", f"/?key={KEY}", OUTSIDE))
    cookie = headers["Set-Cookie"]
    assert (status, headers["Location"]) == (302, "/")
    assert all(word in cookie for word in ("HttpOnly", "Secure", "SameSite=Lax"))
    for path in ("/", "/ws", "/api/prompt"):
        _, headers, text = visit(("POST", path, OUTSIDE | {"Cookie": cookie.split(";")[0]}))[0]
        assert text == "inside" and headers["Cloudflare-CDN-Cache-Control"] == "no-store", "a copy at Cloudflare would be open to everybody"


def test_on_the_computer_itself_nothing_changes():
    assert [text for _, _, text in visit(("GET", "/", {}), ("POST", "/api/prompt", {}), ("GET", "/?key=wrong", {}))] == ["inside"] * 3


HOST = "some-four-random-words.trycloudflare.com"
GOOD = f"INF Requesting new quick Tunnel\nINF |  https://{HOST}  |\nINF Registered tunnel connection connIndex=0\n"


@pytest.fixture
def cloudflare(monkeypatch, tmp_path):
    """Everything around open_address: what cloudflared says, whether the name exists and how ComfyUI answers."""
    world = SimpleNamespace(said=GOOD, alive=True, named=[False, True], inside=True, outside=True, stopped=[], asked=[], now=0)

    def popen(command, stdout, **options):
        stdout.write(world.said)
        return SimpleNamespace(poll=lambda: None if world.alive else 1, kill=lambda: world.stopped.append(True), wait=lambda: 0)

    def refused(address, headers):
        world.asked.append(address)
        return world.inside if address.startswith("http://127.0.0.1") else world.outside

    def sleep(seconds):
        world.now += seconds
    for name, value in {"call": lambda path, body=None: {}, "_tunnel_program": lambda: "cloudflared", "_refused": refused, "TUNNEL_LOG": str(tmp_path / "log"), "tunnel": None,
                        "_has_name": lambda host: world.named.pop(0) if len(world.named) > 1 else world.named[0]}.items():
        monkeypatch.setattr(client, name, value)
    monkeypatch.setattr(client.subprocess, "Popen", popen)
    monkeypatch.setattr(client, "time", SimpleNamespace(sleep=sleep, monotonic=lambda: world.now))
    return world


def test_the_link_is_shown_when_it_works(cloudflare):
    assert client.open_address() == f"https://{HOST}/?key={client.KEY}"
    assert cloudflare.asked == [f"http://127.0.0.1:{client.PORT}/", f"https://{HOST}/"] and not cloudflare.stopped


@pytest.mark.parametrize("inside", [False, None])
def test_no_address_for_a_comfyui_that_is_open_to_everybody(cloudflare, inside):
    cloudflare.inside = inside
    with pytest.raises(client.VideoStudioError, match="open to everybody"):
        client.open_address()
    assert client.tunnel is None and len(cloudflare.asked) == 1


def test_an_address_without_a_lock_is_closed_again(cloudflare):
    cloudflare.outside = False
    with pytest.raises(client.VideoStudioError, match="closed again"):
        client.open_address()
    assert cloudflare.stopped and client.tunnel is None


@pytest.mark.parametrize("said", ["", "ERR failed to request quick Tunnel: https://api.trycloudflare.com/tunnel 429 Too Many Requests\n", f"INF |  https://{HOST}  |\n"])
@pytest.mark.parametrize("alive", [True, False])
def test_without_an_address_the_reason_is_shown(cloudflare, said, alive):
    cloudflare.said, cloudflare.alive = said, alive
    with pytest.raises(client.VideoStudioError, match="(?s)gave no address.*" + re.escape(said.strip())):
        client.open_address()
    assert client.tunnel is None and cloudflare.now < 120


def test_a_slow_address_is_shown_with_a_warning(cloudflare, capsys):
    cloudflare.named, cloudflare.outside = [False], None
    assert client.open_address().startswith(f"https://{HOST}/")
    assert "wait a minute" in capsys.readouterr().out and cloudflare.now < 240


def test_stopping_the_cell_closes_the_address(cloudflare, monkeypatch, tmp_path):
    def interrupted(host):
        raise KeyboardInterrupt
    monkeypatch.setattr(client, "_has_name", interrupted)
    with pytest.raises(KeyboardInterrupt):
        client.open_address()
    assert cloudflare.stopped and client.tunnel is None


def test_the_log_is_shown_until_the_cell_is_stopped(cloudflare, monkeypatch, tmp_path, capsys):
    log = tmp_path / "comfy.log"
    log.write_text("before\n", encoding="utf-8")
    monkeypatch.setattr(client, "LOG", str(log))
    client.open_address()
    lines = iter(["step 1\n", "step 2\n"])

    def sleep(seconds):
        line = next(lines, None)
        if line is None:
            raise KeyboardInterrupt
        with open(log, "a", encoding="utf-8", newline="\n") as file:  # as in Colab
            file.write(line)
    monkeypatch.setattr(client.time, "sleep", sleep)
    client.keep_open()
    said = capsys.readouterr().out
    assert "step 1\nstep 2\n" in said and "before" not in said and "address is closed" in said
    assert cloudflare.stopped and client.tunnel is None


def test_a_progress_bar_stays_one_line(cloudflare, monkeypatch, tmp_path, capsys):
    log = tmp_path / "comfy.log"
    log.write_bytes(b"")
    monkeypatch.setattr(client, "LOG", str(log))
    client.open_address()
    parts = iter([b"\r33%", b"\r66%"])

    def sleep(seconds):
        part = next(parts, None)
        if part is None:
            raise KeyboardInterrupt
        with open(log, "ab") as file:
            file.write(part)
    monkeypatch.setattr(client.time, "sleep", sleep)
    client.keep_open()
    assert "\r33%\r66%" in capsys.readouterr().out


def test_the_stop_button_does_not_reach_comfyui(monkeypatch, tmp_path):
    """Colab sends it to every program that the notebook has started."""
    seen = []

    def popen(command, **options):
        seen.append(signal.getsignal(signal.SIGINT))
        return SimpleNamespace(poll=lambda: None, terminate=lambda: None, wait=lambda seconds: 0)
    for name, value in {"call": lambda path, body=None: {}, "server": None, "LOG": str(tmp_path / "log")}.items():
        monkeypatch.setattr(client, name, value)
    monkeypatch.setattr(client.subprocess, "Popen", popen)
    before = signal.getsignal(signal.SIGINT)
    client.start(str(tmp_path))
    assert seen == [signal.SIG_IGN] and signal.getsignal(signal.SIGINT) is before, "but the cells themselves can still be stopped"
    monkeypatch.setattr(client.subprocess, "Popen", lambda *args, **options: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        client.start(str(tmp_path))
    assert signal.getsignal(signal.SIGINT) is before


def test_a_lost_address_or_comfyui_ends_the_cell_with_the_reason(cloudflare, monkeypatch, tmp_path):
    log = tmp_path / "comfy.log"
    log.write_text("", encoding="utf-8")
    monkeypatch.setattr(client, "LOG", str(log))
    client.open_address()
    cloudflare.alive = False
    with pytest.raises(client.VideoStudioError, match="address is gone"):
        client.keep_open()
    cloudflare.alive = True
    client.open_address()
    monkeypatch.setattr(client, "server", SimpleNamespace(poll=lambda: -9))
    with pytest.raises(client.VideoStudioError, match="ComfyUI stopped"):
        client.keep_open()
    assert client.tunnel is None


def test_only_the_known_program_is_started(monkeypatch, tmp_path):
    monkeypatch.setattr(client, "TUNNEL_FILE", str(tmp_path / "cloudflared"))

    class CutOff(io.BytesIO):
        def read(self):
            raise http.client.IncompleteRead(b"abc", 40)
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda address, timeout: CutOff())
    with pytest.raises(client.VideoStudioError, match="could not be downloaded"):
        client._tunnel_program()
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda address, timeout: io.BytesIO(b"something else"))
    with pytest.raises(client.VideoStudioError, match="not the expected file"):
        client._tunnel_program()
    assert not list(tmp_path.iterdir())
    monkeypatch.setattr(client, "TUNNEL_SHA256", hashlib.sha256(b"something else").hexdigest())
    assert client._tunnel_program() == str(tmp_path / "cloudflared") and [file.name for file in tmp_path.iterdir()] == ["cloudflared"]


@pytest.mark.parametrize("page, wanted", [(b"Open the whole link that the notebook shows. It ends with a key.", True), (b"error code: 1034", None)])
def test_an_error_page_of_cloudflare_is_not_taken_for_the_lock(monkeypatch, page, wanted):
    def refuse(request, timeout):
        raise urllib.error.HTTPError("https://x", 403, "Forbidden", {}, io.BytesIO(page))
    monkeypatch.setattr(client.urllib.request, "urlopen", refuse)
    assert client._refused("https://x/", {}) is wanted


@pytest.mark.parametrize("answers, wanted", [(0, False), (1, True), (2, True)])
def test_the_name_server_is_asked_for_the_address(monkeypatch, answers, wanted):
    sent = []

    class Line:
        def __init__(self, *kind): pass
        def __enter__(self): return self
        def __exit__(self, *problem): pass
        def settimeout(self, seconds): pass
        def sendto(self, question, where): sent.append((question, where))
        def recv(self, size): return b"\0\1\x84\0\0\1\0" + bytes([answers]) + b"\0" * 20
    monkeypatch.setattr(client.socket, "socket", Line)
    assert client._has_name("ab.trycloudflare.com") is wanted
    question, where = sent[0]
    assert question[12:] == b"\x02ab\x0dtrycloudflare\x03com\0\0\1\0\1" and where == (client.NAME_SERVER, 53)
