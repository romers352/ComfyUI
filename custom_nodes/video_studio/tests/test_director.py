import copy
import json
import random
import re

import av
import numpy as np
import pytest

from video_studio import autoedit, director, speech, timeline as tl

HUGE = 10 ** 400  # valid JSON, but too large for a float
KINDS = ["remove", "move", "trim", "split", "speed", "transition", "look", "animate", "curve", "volume", "music_volume", "title", "remove_titles", "cut_to_beat",
         "new_shot", "redo", "music", "voice", "subtitles", "improve", "order", "nope", None, 5, ["remove"], {"op": "remove"}]
KEYS = ["clip", "to", "start", "end", "at", "name", "seconds", "value", "text", "animation", "prompt", "after", "tool", "ids"]
VALUES = [None, True, False, -1, 0, 1, 2, 3, 99, 0.5, 1.5, 1e308, -1e-9, 14401, float("nan"), float("inf"), "", " ", "1", "2", "NaN", "1e999", "all", "selected", "s1", "warm",
          "dissolve", "zoom in", "push in", "slow middle", "fade", "upscale", "<img src=x onerror=alert(1)>", "\ud800", "\0", "long " * 3000]
FIXED = ["", "null", "5", "[]", "[[", "{", '{"ops":[1,null,"a",[]]}', "[" * 100000, '{"a":' * 2000, '{"ops":[{"op":"speed","clip":1,"value":1' + "0" * 5000 + "}]}", "<html><script>alert(1)</script>"]


def project(count=3, **extra):
    return director.clean_project({"at": 1, "shots": [{"id": f"s{i}", "start": i * 2, "duration": 2, "name": "a", "prompt": "p", "selected": i == 1} for i in range(count)],
                                   "titles": [{"text": "Hi", "start": 0, "duration": 1}], "sounds": [{"name": "m", "start": 0, "duration": 6}]} | extra)


def test_camera_moves_and_speed_curves_become_edits():
    ops, notes = director.check_ops([{"op": "animate", "clip": "all", "name": "Push_In"}, {"op": "animate", "clip": 1, "name": "fade in"}, {"op": "curve", "clip": 2, "name": "slow middle"}, {"op": "curve", "clip": 1, "name": "warp"},
                                     {"op": "animate", "clip": 1, "name": "orbit"}], project())
    assert ops[0] == {"op": "camera", "ids": ["s0", "s1", "s2"], "name": "push in"} and ops[1]["op"] == "animate" and ops[1]["frames"]
    assert ops[2] == {"op": "curve", "ids": ["s1"], "name": "slow middle"} and len(ops) == 3 and len(notes) == 2
    made = director.auto('{"shots": [{"clip": 1, "animation": "drift"}, {"clip": 2, "animation": "none"}, {"clip": 3, "animation": "zoom in"}]}', project(), False, False)["ops"]
    assert [op["op"] for op in made if op["op"] in ("camera", "animate")] == ["camera", "animate"]


def junk(rng, depth=0):
    kind = rng.random()
    if depth > 3 or kind < 0.75:
        return rng.choice([*VALUES, HUGE])
    return [junk(rng, depth + 1) for _ in range(rng.randint(0, 3))] if kind < 0.88 else {rng.choice(KEYS): junk(rng, depth + 1) for _ in range(rng.randint(0, 3))}


def junk_op(rng):
    return {"op": rng.choice(KINDS)} | {key: junk(rng) for key in rng.sample(KEYS, 7)}


def junk_reply(rng):
    shots = [{"clip": rng.choice([1, 2, 2, 3, 9, "1", junk(rng)]), "seconds": junk(rng)} if rng.random() < 0.8 else junk(rng) for _ in range(rng.randint(0, 6))]
    body = json.dumps({key: junk(rng) for key in ("reply", "title", "look", "music")} | {"ops": rng.choice([[junk_op(rng) for _ in range(3)], junk(rng)]), "shots": rng.choice([shots, shots, junk(rng)])})
    return rng.choice([body, body, body[:rng.randint(0, len(body))], f"Sure!\n```json\n{body}\n```", f"<think>{{}}</think>{body}", f"<html>{body}</html>", body + body])


def attempt(function, *args):  # None when refused with a readable message; anything but a ValueError breaks the test
    try:
        return function(*args)
    except ValueError as error:
        assert str(error)


def check(ops, notes, ids):  # AC-B1
    json.dumps(ops, allow_nan=False)
    for op in ops:
        assert set(op.get("ids", [])) <= ids and all(op.get(key) in ids | {None} for key in ("to", "after")), op
        for key in {"start", "end", "at", "seconds", "duration", "value"} & set(op):
            low, high = ((0.25, 4) if op["op"] == "speed" else (0, 2)) if key == "value" else (0, 14400)
            assert type(op[key]) in (int, float) and low <= op[key] <= high, op
        assert op["op"] != "transition" or op["name"] in {"none", "dissolve", "fade", "wipe", "slide", "zoom", "blur", "glitch"}
    assert all(isinstance(note, str) and 0 < len(note.strip()) <= 200 for note in notes), notes


# ---------- the answers of the model ----------

def test_good_edits_are_kept():
    ops = [{"op": "remove", "clip": 2}, {"op": "remove", "clip": "selected"}, {"op": "move", "clip": 3, "to": 1}, {"op": "trim", "clip": 1, "start": 0.5, "end": 1.5}, {"op": "speed", "clip": "all", "value": 4}]
    assert director.check_ops(ops, project()) == ([
        {"op": "remove", "ids": ["s1"]}, {"op": "remove", "ids": ["s1"]}, {"op": "move", "ids": ["s2"], "to": "s0"}, {"op": "trim", "ids": ["s0"], "start": 0.5, "end": 1.5},
        {"op": "speed", "ids": ["s0", "s1", "s2"], "value": 4}], [])


@pytest.mark.parametrize("op", [
    {}, {"op": "remove"}, {"op": "remove", "clip": None}, {"op": "remove", "clip": 0}, {"op": "remove", "clip": 4}, {"op": "remove", "clip": -1}, {"op": "remove", "clip": True}, {"op": "remove", "clip": 1.5},
    {"op": "speed", "clip": 1, "value": 0.2}, {"op": "speed", "clip": 1, "value": 4.1}, {"op": "speed", "clip": 1, "value": float("nan")}, {"op": "speed", "clip": 1, "value": HUGE},
    {"op": "volume", "clip": 1, "value": 2.1}, {"op": "music_volume", "value": -0.1}, {"op": "title", "text": "a", "start": 14401}, {"op": "title", "text": " ", "start": 0},
    {"op": "transition", "clip": 2, "name": "explode"}, {"op": "improve", "clip": 1, "tool": "rm"}, {"op": "new_shot"}, {"op": "x" * 5000},
])
def test_bad_edits_give_one_short_note(op):
    kept, notes = director.check_ops([op], project())
    assert kept == [] and len(notes) == 1
    check(kept, notes, set())


@pytest.mark.parametrize("notes", [lambda: director.edit('{"reply": "ok", "ops": [5]}', project())["notes"], lambda: director.check_ops([5], project())[1]])
def test_an_edit_that_is_no_object_gives_a_note(notes):
    assert len(notes()) == 1


def test_random_edits_are_kept_inside_limits_or_noted():
    rng = random.Random(1)
    for _ in range(1500):
        count, ops = rng.randint(1, 5), [junk_op(rng) for _ in range(rng.randint(1, 5))]
        kept, notes = director.check_ops(copy.deepcopy(ops), project(count))
        assert len(kept) + len(notes) == len(ops), ops
        check(kept, notes, {f"s{i}" for i in range(count)})


def test_no_reply_breaks_an_edit_or_loses_a_shot():  # AC-B1, AC-B2
    rng = random.Random(2)
    for text in FIXED + [junk_reply(rng) for _ in range(800)]:
        ids, music, beat = [f"s{i}" for i in range(rng.randint(1, 6))], rng.random() < 0.5, rng.random() < 0.5
        if result := attempt(director.edit, text, project(len(ids))):
            assert set(result) == {"reply", "ops", "notes"} and isinstance(result["reply"], str)
            check(result["ops"], result["notes"], set(ids))
        result = director.auto(text, project(len(ids)), music, beat)
        names = [op["op"] for op in result["ops"]]
        assert names[0] == "order" and sorted(result["ops"][0]["ids"]) == ids and "remove" not in names
        assert names.count("music") == music and names.count("cut_to_beat") == beat and (not beat or names[-1] == "cut_to_beat")
        assert all(isinstance(op["prompt"], str) and op["prompt"].strip() for op in result["ops"] if op["op"] == "music")
        check(result["ops"], result["notes"], set(ids))


def test_a_good_reply_is_used():
    assert director.edit('{"reply": "It has 3 shots.", "ops": []}', project()) == {"reply": "It has 3 shots.", "ops": [], "notes": []}
    assert director.auto('{"shots": [{"clip": 3}, {"clip": 1}, {"clip": 3}]}', project(), False, False)["ops"][0]["ids"] == ["s2", "s0", "s1"]


GOOD = project(2)


@pytest.mark.parametrize("bad", [None, [], "a", 5, {"shots": "a"}, GOOD | {"shots": GOOD["shots"] * 251}, GOOD | {"at": float("nan")}, GOOD | {"at": HUGE}, GOOD | {"shots": [GOOD["shots"][0] | {"duration": float("inf")}]},
                                 GOOD | {"shots": GOOD["shots"][:1] * 2}])  # the last one: two shots with one id, so an order could not hold every id once (AC-B2)
def test_bad_page_data_is_refused(bad):
    assert attempt(director.clean_project, bad) is None


def test_random_page_data_is_refused_or_usable():
    rng = random.Random(4)
    assert len(project(500)["shots"]) == 500
    for _ in range(1500):
        data = copy.deepcopy(GOOD)
        place = rng.choice([data, *data["shots"], *data["titles"], *data["sounds"]])
        place[rng.choice(sorted(place))] = rng.choice([*VALUES, [], {}, [1], [None], {"id": 1}])
        if data := attempt(director.clean_project, data):
            json.dumps(data, allow_nan=False)
            assert isinstance(director.describe(data), str)


# ---------- beats, lengths, subtitles, voices ----------

@pytest.mark.parametrize("bpm", [60, 77, 100, 120, 140, 160, 170, 180])
def test_every_click_is_found(bpm):
    clicks, sound = np.arange(0.3, 12, 60 / bpm), np.zeros(22050 * 13, np.float32)
    for at in clicks:
        sound[int(at * 22050):][:200] = 0.8 * np.sin(np.arange(200) * 0.4)
    beats = np.array(autoedit.find_beats(sound[:22050 * 12], 22050))
    assert max(abs(clicks - beat).min() for beat in beats) <= 0.05
    assert max(abs(beats - click).min() for click in clicks) <= 0.05


@pytest.mark.parametrize("hz", [0, 50, 440, 443.3, 3000])
@pytest.mark.parametrize("rate", [16000, 48000])
def test_silence_and_steady_tones_have_no_beat(hz, rate):
    assert list(autoedit.find_beats((0.5 * np.sin(2 * np.pi * hz * np.arange(rate * 4) / rate)).astype(np.float32), rate)) == []
    assert list(autoedit.find_beats(np.zeros(int(hz), np.float32), rate)) == []


def test_random_cuts_land_on_beats():
    rng = random.Random(5)
    for _ in range(2000):
        lengths = [rng.uniform(0.3, 6) for _ in range(rng.randint(1, 8))]
        overlaps = [0] + [rng.choice([0, rng.uniform(0, min(pair) / 2)]) for pair in zip(lengths, lengths[1:])]
        shortest = [max(rng.uniform(0.1, 3), a + b) for a, b in zip(overlaps, overlaps[1:] + [0])]
        beats = sorted(rng.uniform(0, sum(lengths)) for _ in range(rng.randint(0, 30)))
        new, start = autoedit.cut_lengths(list(lengths), list(overlaps), list(beats), list(shortest)), 0
        assert len(new) == len(lengths) and new[-1] == lengths[-1]
        for i, (old, length) in enumerate(zip(lengths[:-1], new)):
            least, half = min(shortest[i], old), overlaps[i + 1] / 2
            assert least - 1e-6 <= length <= old + 1e-6
            if not any(abs(start + length - half - beat) < 1e-3 for beat in beats):  # not on a beat: then none was in reach
                assert length == pytest.approx(old) and not any(start + least - half + 1e-3 < beat < start + old - half - 1e-3 for beat in beats)
            start += length - overlaps[i + 1]


def test_subtitles_hold_all_words_in_order():
    rng = random.Random(6)
    for _ in range(500):
        words = ["".join(rng.choices("abcäж,.!?'", k=rng.choice([1, 4, 9, 30]))) for _ in range(rng.randint(1, 60))]
        start, length = rng.uniform(0, 100), rng.uniform(0.5, 30)
        lines, end = autoedit.subtitles(rng.choice([" ", "  ", "\n"]).join(words), start, length), start
        assert " ".join(line["text"] for line in lines).split() == words
        for line in lines:
            assert line["duration"] > 0 and line["start"] >= end - 0.002  # times may be rounded to milliseconds
            end = line["start"] + line["duration"]
        assert end <= start + length + 0.002


def test_odd_subtitles():
    text = "well-known " * 9 + "a" * 90  # these may be broken over two lines, but nothing may be lost
    assert "".join(line["text"] for line in autoedit.subtitles(text, 0, 3)).replace(" ", "") == text.replace(" ", "")
    assert autoedit.subtitles("", 0, 3) == []


def test_random_voices_that_fit_do_not_overlap():
    rng = random.Random(7)
    assert autoedit.place_voices([(1, 1), (4, 1)], 10) == [1, 4] and autoedit.place_voices([], 10) == []
    for _ in range(3000):
        lines = [(rng.uniform(0, 20), rng.uniform(0.1, 5)) for _ in range(rng.randint(1, 7))]
        total = sum(length for _, length in lines) + rng.choice([0.001, 0.1, rng.uniform(0, 20)])
        starts = autoedit.place_voices(lines, total)
        ends = [start + length for start, (_, length) in zip(starts, lines)]
        assert len(starts) == len(lines) and starts[0] >= -1e-6 and ends[-1] <= total + 1e-6
        assert all(end <= start + 1e-6 for end, start in zip(ends, starts[1:])), (lines, total, starts)


def test_voices_that_do_not_fit_do_not_overlap():  # only "inside the video" depends on whether they fit
    first, second = autoedit.place_voices([(0, 8), (0, 8)], 10)
    assert first + 8 <= second


# ---------- speech ----------

@pytest.mark.parametrize("text, words", [
    ("I have 3 cats", "I have three cats"), ("0", "zero"), ("21", "twenty one"), ("1,000,000", "one million"), ("3.14", "three point one four"), ("50%", "fifty percent"), ("$5", "five dollars"),
    ("3 + 4 = 7", "three plus four equals seven"), ("1,234 people", "one thousand two hundred thirty four people"), ("-5 degrees", "minus five degrees"), ("$1", "one dollar"), ("£5", "five pounds"),
    ("€20", "twenty euros"), ("$2.5 million", "two point five million dollars"), ("the 1st, 2nd and 3rd", "the first, second and third"), ("the 5th", "the fifth"),
])
def test_numbers_and_signs_become_words(text, words):
    assert re.sub(r"\b-\b", " ", speech.spoken(text)) == words  # twenty-one or twenty one


def test_spoken_leaves_words_and_no_digits():
    rng = random.Random(8)
    for text in ["", "Well-known words, don't change them!", "Ein schöner Tag. Жить хорошо?"]:
        assert speech.spoken(text) == text
    for _ in range(3000):
        assert not any(c.isdecimal() for c in speech.spoken("".join(rng.choices("0123456789٣３.,:-+/$£€%°#eEx ab", k=rng.randint(1, 30)))))


def test_clean_words_are_in_order_and_inside_the_clip():
    assert speech.clean_words([{"text": " Hi", "timestamp": (0, 0.5)}, {"text": " you", "timestamp": (0.5, 1)}], 2, 5) == [["Hi", 2, 2.5], ["you", 2.5, 3]]
    rng = random.Random(9)
    for _ in range(1000):
        start, seconds = rng.uniform(0, 50), rng.uniform(0.5, 10)
        chunks = [{"text": rng.choice([" a", "b", " ", ""]), "timestamp": (rng.uniform(-1, 12), rng.choice([None, rng.uniform(-1, 12)]))} for _ in range(rng.randint(0, 8))]
        words = speech.clean_words(chunks, start, seconds)
        assert all(text.strip() and start - 1e-3 <= begin <= end <= start + seconds + 1e-3 for text, begin, end in words)
        assert [word[1] for word in words] == sorted(word[1] for word in words)


# ---------- finishing a planned edit ----------

@pytest.fixture(scope="module")
def files(tmp_path_factory):
    def write(name, frames, *kind, **options):
        with av.open(str(folder / name), "w") as out:
            stream = out.add_stream(*kind, **options)
            for frame in frames:
                if isinstance(frame, av.AudioFrame):
                    frame.sample_rate = 16000
                out.mux(stream.encode(frame))
            out.mux(stream.encode())

    folder = tmp_path_factory.mktemp("media")
    for name, count in (("a.mp4", 24), ("b.mp4", 36), ("c.mp4", 48)):
        write(name, [av.VideoFrame.from_ndarray(np.full((48, 64, 3), i * 5, np.uint8), format="rgb24") for i in range(count)], "mpeg4", rate=24, width=64, height=48)
    for name, seconds in (("music.wav", 6), ("voice.wav", 1)):
        sound = np.zeros((1, 16000 * seconds), np.int16)
        for at in np.arange(0.3, seconds, 0.5):  # 120 beats a minute
            sound[0, int(at * 16000):][:160] = 20000
        write(name, [av.AudioFrame.from_ndarray(sound, format="s16", layout="mono")], "pcm_s16le", rate=16000, layout="mono")
    return folder


def test_random_plans_are_finished(files):  # AC-B3
    rng, seconds = random.Random(10), {"a.mp4": 1, "b.mp4": 1.5, "c.mp4": 2}
    for _ in range(60):
        clips = [{"src": rng.choice(list(seconds)), "in": begin, "out": begin + rng.uniform(0.2, 5), "transition": {"type": rng.choice(["none", "dissolve", "fade"]), "duration": 0.3}}
                 for begin in rng.choices([0, 0.1, 0.77], k=rng.randint(1, 5))]
        audio = [{"src": "music.wav", "out": 6}, {"src": "voice.wav", "out": 1, "shot": rng.randrange(len(clips)), "voice": "Hello there my friend"}]
        plan = tl.normalize({"width": 64, "height": 48, "fps": rng.choice([24, 30, 23.976]), "clips": clips, "audio": audio[:rng.randint(0, 2)], "beat": rng.random() < 0.7, "subtitles": rng.random() < 0.7})
        before = copy.deepcopy(plan)
        done = autoedit.finish(plan, lambda src: str(files / src))
        assert plan == before and tl.normalize(done) == done and done["beat"] is False and done["subtitles"] is False
        assert [(clip["src"], clip["in"]) for clip in done["clips"]] == [(clip["src"], clip["in"]) for clip in plan["clips"]]
        assert all(clip["in"] < clip["out"] <= seconds[clip["src"]] + 0.01 for clip in done["clips"])
        assert tl.layout(done)[1] <= tl.layout(plan)[1]
        assert " ".join(title["text"] for title in done["titles"]).split() == ("Hello there my friend".split() if plan["subtitles"] and len(plan["audio"]) == 2 else [])


@pytest.mark.parametrize("sound", [{}, {"start": 0.45, "in": 0.2}])
def test_shots_change_on_the_beat_of_the_music(files, sound):
    plan = tl.normalize({"width": 64, "height": 48, "clips": [{"src": "c.mp4", "out": 2}] * 3, "audio": [{"src": "music.wav", "out": 6} | sound], "beat": True})
    spans, _ = tl.layout(autoedit.finish(plan, lambda src: str(files / src)))
    beats = [0.3 + 0.5 * i + sound.get("start", 0) - sound.get("in", 0) for i in range(12)]
    assert all(min(abs(span["start"] / 24 - beat) for beat in beats) <= 0.05 + 1 / 24 for span in spans[1:])
