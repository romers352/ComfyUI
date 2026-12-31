import copy
import random

import pytest

from video_studio import plan, timeline as tl


def clip(length=2.0, transition="none", duration=0.5, **extra):
    return {"src": "a.mp4", "in": 0, "out": length, "transition": {"type": transition, "duration": duration}} | extra


def make(*clips, fps=24, **extra):
    return tl.normalize({"width": 64, "height": 36, "fps": fps, "clips": list(clips)} | extra)


@pytest.mark.parametrize("bad", [
    None, [], "text", {}, {"clips": []}, {"clips": {}}, {"clips": ["a"]},
    {"clips": [clip()], "fps": 0}, {"clips": [clip()], "fps": float("nan")}, {"clips": [clip()], "fps": "24"}, {"clips": [clip()], "fps": True},
    {"clips": [clip()], "width": 0}, {"clips": [clip()], "width": float("inf")}, {"clips": [clip()], "height": 99999},
    {"clips": [clip(0)]}, {"clips": [clip(-1)]}, {"clips": [clip(length=None)]}, {"clips": [clip(volume=-1)]}, {"clips": [clip(fit="stretch")]},
    {"clips": [clip("dissolve", "dissolve")]}, {"clips": [clip(transition="explode")]}, {"clips": [clip(color=[1])]}, {"clips": [clip(color={"contrast": 9})]},
    {"clips": [clip(keyframes=[{}])]}, {"clips": [clip(keyframes=[{"t": 0, "scale": 0}])]}, {"clips": [{"src": "", "out": 1}]}, {"clips": [{"src": 5, "out": 1}]},
    {"clips": [clip()], "titles": [{"text": None}]}, {"clips": [clip()], "titles": [{"text": "a", "color": "red; x"}]},
    {"clips": [clip()], "audio": [{"src": "a.wav"}]}, {"clips": [clip()] * 501}, {"clips": [clip(14400), clip(14400)]},
])
def test_bad_timelines_are_refused(bad):
    with pytest.raises(ValueError) as error:
        tl.normalize(bad)
    assert str(error.value)


def test_defaults_and_even_size():
    data = tl.normalize({"width": 101, "height": 55, "clips": [{"src": "a.mp4", "out": 1}]})
    assert (data["width"], data["height"], data["fps"]) == (100, 54, 24)
    assert data["clips"][0]["color"] == {"brightness": 1, "contrast": 1, "saturation": 1, "temperature": 0}
    assert data["clips"][0]["volume"] == 1 and data["clips"][0]["transition"]["type"] == "none"
    assert tl.normalize(data) == data


def test_transition_never_uses_more_than_half_of_a_clip():
    spans, total = tl.layout(make(clip(1), clip(1, "dissolve", 9), clip(1, "wipe", 9)))
    assert [span["overlap"] for span in spans] == [0, 12, 12]
    assert total == 24 * 3 - 24


def test_first_clip_has_no_transition_and_one_frame_clips_work():
    spans, total = tl.layout(make(clip(1, "dissolve"), clip(0.001, "dissolve")))
    assert spans[0]["overlap"] == 0 and spans[1] == {"start": 24, "frames": 1, "overlap": 0} and total == 25


def test_random_layouts_follow_the_length_rule():
    rng = random.Random(1)
    for _ in range(300):
        data = make(*[clip(rng.uniform(0.01, 5), rng.choice(tl.TRANSITIONS), rng.uniform(0, 4)) for _ in range(rng.randint(1, 8))], fps=rng.choice([1, 16, 23.976, 24, 60]))
        spans, total = tl.layout(data)
        assert total == sum(span["frames"] - span["overlap"] for span in spans)
        for before, after in zip(spans, spans[1:]):
            assert before["start"] + before["frames"] - after["overlap"] == after["start"]
            assert before["overlap"] + after["overlap"] <= before["frames"]


def test_keyframes_are_sorted_held_and_mixed():
    frames = make(clip(keyframes=[{"t": 2, "scale": 3}, {"t": 1, "scale": 1}, {"t": 1, "scale": 2}]))["clips"][0]["keyframes"]
    assert [frame["t"] for frame in frames] == [1, 1, 2]
    assert tl.value_at(frames, 0)["scale"] == 1
    assert tl.value_at(frames, 1.5)["scale"] == pytest.approx(2.5)
    assert tl.value_at(frames, 9)["scale"] == 3
    assert tl.value_at([], 5) == {"scale": 1, "x": 0, "y": 0, "opacity": 1}


def test_color_matrix_known_values():
    plain = {"brightness": 1, "contrast": 1, "saturation": 1, "temperature": 0}

    def apply(change, rgb):
        return [sum(row[i] * rgb[i] for i in range(3)) + row[3] for row in tl.color_matrix(plain | change)]
    assert apply({}, [0.2, 0.4, 0.6]) == pytest.approx([0.2, 0.4, 0.6])
    assert apply({"brightness": 0}, [0.2, 0.4, 0.6]) == pytest.approx([0, 0, 0])
    assert apply({"contrast": 0}, [0.2, 0.4, 0.6]) == pytest.approx([0.5, 0.5, 0.5])
    assert len({round(value, 6) for value in apply({"saturation": 0}, [0.2, 0.4, 0.6])}) == 1
    warm = apply({"temperature": 1}, [0.5, 0.5, 0.5])
    assert warm[0] > warm[1] > warm[2]


# ---------- assistant edits ----------

def edit(data, *ops):
    before = copy.deepcopy(data)
    result = plan.edit_timeline(data, list(ops))
    assert data == before
    return result


def test_edits_do_what_they_say():
    data = make(clip(1, src="a"), clip(2, src="b"), clip(3, src="c"))
    changed, notes = edit(data, {"op": "move", "clip": 3, "to": 1}, {"op": "remove", "clip": 2}, {"op": "trim", "clip": 1, "start": 1, "end": 2.5}, {"op": "look", "clip": "all", "name": "Warm"},
                          {"op": "transition", "clip": "2", "name": "wipe", "seconds": "0.25"}, {"op": "title", "text": "Hi", "start": 0, "seconds": 1})
    assert notes == []
    assert [(item["src"], item["in"], item["out"]) for item in changed["clips"]] == [("c", 1, 2.5), ("b", 0, 2)]
    assert all(item["color"]["temperature"] == 0.4 for item in changed["clips"])
    assert changed["clips"][1]["transition"] == {"type": "wipe", "duration": 0.25}
    assert changed["titles"][0]["text"] == "Hi"


@pytest.mark.parametrize("op", [
    {}, {"op": "remove"}, {"op": "remove", "clip": 0}, {"op": "remove", "clip": -1}, {"op": "remove", "clip": 3}, {"op": "remove", "clip": True}, {"op": "remove", "clip": "all"},
    {"op": "move", "clip": 1, "to": 9}, {"op": "trim", "clip": 1, "start": 2, "end": 1}, {"op": "trim", "clip": 1, "start": "x"}, {"op": "split", "clip": 1, "at": 0}, {"op": "split", "clip": 1, "at": 99},
    {"op": "look", "clip": 1, "name": "sparkle"}, {"op": "volume", "clip": 1, "value": None}, {"op": "volume", "clip": 1, "value": float("nan")}, {"op": "title", "text": ""}, {"op": "delete_everything"}, {"op": ["remove"]},
])
def test_impossible_edits_change_nothing_and_say_why(op):
    data = make(clip(2), clip(2))
    changed, notes = edit(data, op)
    assert changed == data and len(notes) == 1


def test_removing_every_clip_is_refused():
    data = make(clip(2))
    changed, notes = edit(data, {"op": "remove", "clip": 1})
    assert changed == data and "at least one clip" in notes[0]


def test_split_and_trim_keep_the_animation_in_place():
    data = make(clip(4, keyframes=tl.animate("zoom in", 4)))
    whole = data["clips"][0]["keyframes"]
    first, second = plan.edit_timeline(data, [{"op": "split", "clip": 1, "at": 1.5}])[0]["clips"]
    assert (first["in"], first["out"], second["in"], second["out"]) == (0, 1.5, 1.5, 4)
    for t in (0, 0.5, 1.4):
        assert tl.value_at(first["keyframes"], t)["scale"] == pytest.approx(tl.value_at(whole, t)["scale"])
    for t in (0, 1, 2.4):
        assert tl.value_at(second["keyframes"], t)["scale"] == pytest.approx(tl.value_at(whole, t + 1.5)["scale"])


def test_random_edits_always_leave_a_valid_timeline():
    rng = random.Random(2)
    values = [None, 0, 1, 2, -1, 99, 0.5, "1", "all", "x", True, float("nan"), float("inf"), [], {}, "warm", "wipe", "zoom in"]
    kinds = ["remove", "move", "trim", "split", "transition", "look", "animate", "volume", "music_volume", "title", "remove_titles", "nope", None]
    keys = ["clip", "to", "start", "end", "at", "name", "seconds", "value", "text", "animation"]
    for _ in range(400):
        ops = [{"op": rng.choice(kinds)} | {key: rng.choice(values) for key in rng.sample(keys, 5)} for _ in range(6)]
        changed, _ = edit(make(clip(3), clip(2, "fade"), audio=[{"src": "m.wav", "out": 2}]), *ops)
        assert tl.normalize(changed) == changed
