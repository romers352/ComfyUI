"""The timeline editor: FableCut's files with our changes, and our own scripts beside them."""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PACK = Path(__file__).resolve().parents[1]
EDITOR = PACK / "editor"
NODE = shutil.which("node")


def test_every_file_of_the_page_is_there():
    page = (EDITOR / "index.html").read_text(encoding="utf-8")
    files = [name for name in re.findall(r'<(?:script|link|img)\b[^>]*?\b(?:src|href)="([^"]+)"', page) if not name.startswith("data:")]
    assert len(files) > 30 and [name for name in files if not (EDITOR / name).is_file()] == []


@pytest.mark.parametrize("file, text", [
    ("index.html", 'http-equiv="Content-Security-Policy"'), ("index.html", 'id="studioClose"'), ("index.html", 'data-side="studio"'),
    ("app.js", r"/^\/(api\/video_studio\/media|video_studio\/library)\//"), ("templates.js", r"/^\/(api\/video_studio\/media|video_studio\/library)\//"),
    ("templates.js", "/video_studio/library/elements/logo-placeholder.svg"), ("app.js", "inside your ComfyUI"), ("app.js", "Choose a file to play it here"),
    ("compact.js", 'none: ["studio",'), ("compact.js", 'studio: { title: "Assistant"'), ("mask.js", "function straighten"), ("motion.js", "keys before the new start stay"),
    ("app.js", "+ 0.0006;"), ("app.js", "[...project.clips].sort((a, b) => a.start - b.start)"), ("app.js", '$("btnTitle").addEventListener("click", () => addTitle())'),
    ("app.js", '$("btnAdjust").addEventListener("click", () => addAdjust())'), ("app.js", '"No look"'), ("app.js", "only the key of this moment is meant"), ("app.js", "the Large model above"),
    ("app.js", "a selection somewhere else is not meant"), ("app.js", "asked before the playhead moves"), ("app.js", "step < 1 ? 8 : 5"), ("ruler-worker.js", "step < 1 ? 8 : 5"),
    ("app.js", r'replace(/[^\p{L}\p{M}\p{N}_\- ]+/gu, "").trim() || "export"'), ("app.js", r'replace(/[^\p{L}\p{M}\p{N}_\- ()\[\].]+/gu, "_")'), ("app.js", "a page is not a dialog"), ("app.js", "a slider was let go"),
    ("edit-ops.js", "Those outside the clip stay: the movement goes on as it was"), ("edit-ops.js", "function sourceIn(c, d)"), ("edit-ops.js", "keys: shiftKF(e.keys, offset)"), ("edit-ops.js", "mask: MaskLib.shiftKeys([l.mask], offset)[0]"),
    ("beats.js", "Keyframes stay, also past the new end."), ("audio-fx.js", "every key needs a numeric t and v"), ("app.js", "function settleStill(c, k)"), ("app.js", "the fade of a transition follows the level"), ("app.js", "nothing changed since the last step"),
    ("app.js", "FableCutEdit.sourceIn({ ...c, ...orig }, d)"), ("app.js", "the export draws what is open"), ("app.js", "There is a cut here already"), ("app.js", '!!document.querySelector(".bin-pop:has(input, select)") ||'), ("app.js", "lane.some((c) => near(c.start)) && lane.some((c) => near(clipEnd(c)))"),
    ("captions.js", "function outside(c, cues, width, height)"), ("app.js", "C.outside(c, list, project.width, project.height)"), ("app.js", "replaces = FableCutCaptions.isCaption"),
    ("app.js", "under the name of their folder, before its subfolders"), ("app.js", "exportFrame: comp.exportFrame || null"), ("app.js", "not on Cancel: Space would throw the export away"), ("select-menu.js", "let no mousedown through"),
    ("app.js", "only keeps the movement going"), ("app.js", "so has every other dialog that covers the page"), ("app.js", "what moves in it stays where it is in the picture"),
    ("app.js", "x.keyframes = shiftKF(o.keyframes, d, c.duration);"), ("app.js", "if (k.t < -1e-3 || k.t > c.duration + 1e-3) continue;"), ("app.js", "const lo = Math.max(0, i > 0"), ("app.js", "then its neighbour on the lane"),
    ("app.js", "function undoSnapshot(more)"), ("app.js", "both together: the clip goes between others"), ("app.js", "if (m.reversed) mo.reversed = m.reversed;"), ("app.js", "delete m.reversed;"),
    ("edit-ops.js", "function withGroup(clips)"), ("edit-ops.js", "a group that is cut becomes two"), ("compact.js", '$("btnAddV").click()'), ("compact.js", r"/drag it with Ctrl\+Shift/"),
    ("app.js", "toggleLinkSelected(mates || [c]);"), ("app.js", "f.base = JSON.stringify(data);"), ("app.js", "seqClips: otherSequenceClips() }) };"), ("app.js", "a recording made in a browser says no length"), ("app.js", "other edits can have replaced them"),
    ("app.js", "What a visit to a composition can change"), ("app.js", "a = Math.max(c.start + S[0][0], c.start, b.start)"), ("mask.js", "keys before the new start stay"), ("motion.js", "t: r4(kf.t)"), ("tracker.js", "Those outside the clip stay"), ("app.js", "no step of Undo for nothing"), ("app.js", "what was done inside is one step out here"), ("compact.js", "an open list shows what is true now"),
    ("mask.js", "t: r4(kf.t)"), ("color.js", "t: +kf.t.toFixed(4)"), ("tracker.js", "samples.push([r4(t)"),
    ("templates.js", r"/[^\p{L}\p{M}\p{N}]+/gu"), ("index.html", "or click <b>+ Import</b></p>"),
    ("app.js", "|| runtime.looked?.get(id);"), ("index.html", 'data-tab="generated"'), ("index.html", 'data-tab="assets"'), ("index.html", 'id="studioEdits"'),
    ("app.js", "the last step is a shorter one"), ("app.js", "FableCutEdit.timeFor({ ...c, ...orig }, orig.in, true)"), ("app.js", "FableCutEdit.timeFor({ ...c, ...orig }, srcLen - orig.in)"), ("app.js", "also along a speed curve"), ("app.js", "32 bits are seconds off after half an hour"), ("app.js", "StudioOps.reframed(c);"), ("edit-ops.js", "a clip can last hours"), ("app.js", "and Overwrite would change that one"),
    ("edit-ops.js", "function timeFor(c, film, back = false)"), ("edit-ops.js", "timeFor(c, len - c.in)"), ("edit-ops.js", "timeFor(x, m.duration - x.in)"), ("edit-ops.js", "while a camera move is in its place"), ("compact.js", "the field beside it holds the project's name"),
    ("LICENSE", "MIT License"), ("CHANGES.md", "ronak-create"), ("library/fonts/OFL.txt", "SIL OPEN FONT LICENSE"),
])
def test_our_changes_survive_an_update_of_fablecut(file, text):
    assert text in (EDITOR / file).read_text(encoding="utf-8")


def test_every_step_of_undo_keeps_the_lanes():
    """The add-on puts them into `undoSnapshot`; a step written in another way would lose them."""
    app = (EDITOR / "app.js").read_text(encoding="utf-8")
    assert app.count("JSON.stringify({ clips: project.clips,") == 1 and not re.search(r"(?:snapshot|snap) = JSON\.stringify\(project\.clips\)", app)
    assert "addTimelineTrack(" not in (EDITOR / "compact.js").read_text(encoding="utf-8")


def test_solo_never_switches_a_new_lane_off():
    app = (EDITOR / "app.js").read_text(encoding="utf-8")
    for name in ("addTimelineTrack", "ensureAudioTrackCount"):
        assert "disabledTracks.add" not in re.search(rf"^function {name}\b.*?^\}}", app, re.M | re.S)[0]


def test_scripts_load_in_the_right_order():
    names = re.findall(r'<script src="([^"]+)"', (EDITOR / "index.html").read_text(encoding="utf-8"))
    assert names.index("studio/shim.js") < names.index("layout.js") < names.index("app.js") < names.index("studio/ops.js") < names.index("studio/panel.js") < names.index("studio/timeline.js") < names.index("studio/repairs.js") < names.index("studio/pool.js") < names.index("studio/camera.js") < names.index("studio/pages.js")
    assert names[-1] == "studio/pages.js"


def test_functions_we_replace_still_exist():
    app = "".join(path.read_text(encoding="utf-8") for path in EDITOR.glob("*.js"))
    ours = "".join((EDITOR / "studio" / name).read_text(encoding="utf-8") for name in ("panel.js", "timeline.js", "pages.js", "repairs.js", "pool.js", "camera.js"))
    replaced = set(re.findall(r"window\.(\w+) = ", ours)) | {name for names in re.findall(r"const \{ ([\w, ]+) \} = window;", ours) for name in names.split(", ")}
    replaced |= set(re.findall(r'"(\w+)"', re.search(r"for \(const name of \[(.*?)\]\) \{\n +const add = window\[name\]", ours)[1]))
    assert len(replaced) > 20 and [name for name in replaced if not re.search(rf"function {name}\b", app)] == []


@pytest.mark.parametrize("name", [
    "exportContext", "isGradable", "clipRenders", "exportFrameAspectIndex", "fitExportFrameAspect", "compCtxId", "getComp", "handsOn", "fieldInUse", "commitField", "seqRoot", "exitComp", "exportBusy", "undoSnapshot", "pushUndo", "applyProject", "projectText", "setSelection", "probeMissingMeta", "flushSave",
    "transcriptGroups", "transcriptOf", "loadTranscript", "setTranscript", "placeCaptions", "closeStylePicker", "activeId",
    "setWorkspace", "hideTrackCtxMenu", "setMonitorMode", "openExportSetup", "isTypingTarget", "loadSourceFromMedia", "getMedia", "getClip", "setTimelineHeight", "showPopover", "setTrackSize",
    "restoreDefaultLayout", "toast",
    "addTimelineTrack", "isTrackLocked", "isTrackEnabled", "isGroupLocked", "scheduleSave", "setTime", "revealTime", "trackAtEvent", "timeAtEvent", "snapTime", "importFiles", "selectClip", "pickClipAt", "canvasPt",
    "isSourceMode", "projectFps", "kfTimeEps", "kfAtPlayhead", "toggleKfAtPlayhead", "fetchSaved",
    "buildTrackDOM", "canRemoveTrack", "deleteSelected", "ensureTracksCoverClips", "getComp", "mediaTimeAt", "openSequence", "projectJSONHere", "removeTimelineTrack", "saveCompAsTemplate", "serializeTracks",
    "applyTracksFromProject", "toggleTrackEnabled", "toggleTrackLocked", "toggleTrackTargeted", "showTrimReadout", "hideTrimReadout", "routeClipGain", "uid",
    "syncAllTrackDisabledUI", "syncAudioGraphTracks", "syncCompCrumb", "syncLinkedTiming", "toastLocked", "withLinked", "selectedClips", "tlCentred", "undo", "addFolder", "sourceInsertWindow", "renderBin",
    "isClipLocked", "groupMaxDur", "releaseClipEl", "evalProps", "clipEnd",
    "tlX", "tlPad", "usageDoc", "usageCounts", "gapAt", "isEditTarget", "fmt", "busesChanged", "applyMixLevels", "setCanvasSize", "syncFpsSel", "getExportFrame", "fillExportRangeSelect", "syncExportRangeSelect",
    "loadMediaMetadata", "probeMissingMeta", "scheduleThumbRender", "mediaKindIcon", "kfChannel", "setSelection",
])
def test_functions_we_call_still_exist(name):
    assert any(re.search(rf"(function {name}\b|const {name} = \()", path.read_text(encoding="utf-8")) for path in EDITOR.glob("*.js"))


def test_the_assistant_and_the_editor_know_the_same_camera_moves():
    from video_studio import director
    ops = (EDITOR / "studio/ops.js").read_text(encoding="utf-8")
    names = {kind: [a or b for a, b in re.findall(r'^    (?:"([\w ]+)"|(\w+)): \[', re.search(rf"  const {kind} = \{{\n(.*?)\n  \}};", ops, re.S)[1], re.M)] for kind in ("MOVES", "CURVES")}
    assert names["MOVES"] == director.MOVES and ["none", *names["CURVES"]] == director.CURVES


def test_an_edit_with_any_name_stays_in_the_menu_of_edits():  # repairs.js takes menu entries out by their words, such as "Proxy"
    assert 'if (!menu.matches(".studio-edits")) prune(menu);' in (EDITOR / "studio/repairs.js").read_text(encoding="utf-8")


def test_the_pages_find_every_part_of_the_editor_they_use():
    html, pages = ((EDITOR / name).read_text(encoding="utf-8") for name in ("index.html", "studio/pages.js"))
    wanted = set(re.findall(r'getElementById\("(\w+)"\)', pages)) | set(re.findall(r'"(\w+)"', re.search(r"const MORE = \[(.*?)\]", pages)[1])) | {"aspectSel", "fpsSel", "exportFrameSel"}
    assert len(wanted) > 12 and [name for name in wanted if f'id="{name}"' not in html] == []


def test_every_panel_on_the_right_has_one_page():
    html, pages = ((EDITOR / name).read_text(encoding="utf-8") for name in ("index.html", "studio/pages.js"))
    home = dict(re.findall(r"(\w+): \"(\w+)\"", re.search(r"const HOME = \{(.*?)\}", pages)[1]))
    shown = {name: re.findall(r'"(\w+)"', tabs) for name, tabs in re.findall(r"^    (\w+): \{ label: .*?tabs: \[(.*?)\]", pages, re.M)}
    assert set(home) == set(re.findall(r'data-side="(\w+)"', html))
    assert list(shown) == ["media", "edit", "ai", "color", "audio", "export"] and [tab for tab, page in home.items() if tab not in shown[page]] == []


def test_every_tool_under_more_has_a_name():
    html, pages = ((EDITOR / name).read_text(encoding="utf-8") for name in ("index.html", "studio/pages.js"))
    for name in re.findall(r'"(\w+)"', re.search(r"const MORE = \[(.*?)\]", pages)[1]):
        tag = next(tag for tag in re.findall(r"<button\b[^>]*>", html) if f'id="{name}"' in tag)
        assert re.search(r'\btitle="[A-Z]\w+', tag), tag


def test_every_style_uses_a_font_that_is_here():
    app, captions, templates, repairs = ((EDITOR / name).read_text(encoding="utf-8") for name in ("app.js", "captions.js", "templates.js", "studio/repairs.js"))
    asked = set(re.findall(r'\bfont: "([^"]+)"', app + captions + templates))
    here = {path.stem for path in (EDITOR / "library/fonts").glob("*.woff2")} | set(re.findall(r'"([^"]+)"', re.search(r"const SYSTEM_FONTS = \[(.*?)\]", app, re.S)[1]))
    instead = {quoted or bare: font for quoted, bare, font in re.findall(r'(?:"([^"]+)"|(\w+)): "([^"]+)"', re.search(r"const STAND_INS = \{(.*?)\};", repairs, re.S)[1])}
    assert len(asked) > 30 and sorted(font for font in asked if instead.get(font, font) not in here) == []


def test_the_page_promises_nothing_that_needs_the_internet_or_the_old_server():
    page = (EDITOR / "index.html").read_text(encoding="utf-8")
    assert [word for word in ("Openverse", "Freesound", "Create proxy", "Projects dashboard", "Save a version") if word in page] == [] and "sequence menu" in page


def test_a_crafted_svg_cannot_freeze_the_page():
    assert "<svg[^>]" not in (EDITOR / "app.js").read_text(encoding="utf-8")


def test_nothing_is_loaded_from_the_internet():
    page = (EDITOR / "index.html").read_text(encoding="utf-8")
    policy = re.search(r'Content-Security-Policy" content="([^"]+)"', page)[1]
    assert "http:" not in policy and "https:" not in policy and "*" not in policy and "unsafe-eval" not in policy
    assert "default-src 'self'" in policy or "default-src 'none'" in policy


@pytest.mark.skipif(NODE is None, reason="Node.js is not installed")
@pytest.mark.parametrize("name", ["ops.test.js", "studio.test.js"])
def test_scripts_of_the_page(name):
    done = subprocess.run([NODE, "--test", str(PACK / "tests" / name)], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert done.returncode == 0 and re.search(r"pass [1-9]", done.stdout), done.stdout[-6000:]
