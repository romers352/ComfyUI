import math
import os
import wave

import av
import numpy as np
import pytest
from PIL import Image

import folder_paths
from video_studio import render, timeline as tl

W, H, FPS = 128, 72, 12
RED, GREEN, BLUE = (220, 30, 30), (30, 200, 30), (30, 30, 220)


def write_video(path, color, seconds=2.0, tone=None, size=(W, H)):
    with av.open(str(path), "w") as out:
        video = out.add_stream("h264", rate=FPS, options={"crf": "10"})
        video.codec_context.width, video.codec_context.height, video.codec_context.pix_fmt = *size, "yuv420p"
        audio = out.add_stream("aac", rate=48000, layout="stereo") if tone else None
        for _ in range(round(seconds * FPS)):
            out.mux(video.encode(av.VideoFrame.from_ndarray(np.full((size[1], size[0], 3), color, np.uint8), format="rgb24")))
        out.mux(video.encode(None))
        if tone:
            t = np.arange(round(seconds * 48000)) / 48000
            sound = av.AudioFrame.from_ndarray(np.tile((0.5 * np.sin(2 * math.pi * tone * t)).astype(np.float32), (2, 1)), format="fltp", layout="stereo")
            sound.sample_rate = 48000
            out.mux(audio.encode(sound))
            out.mux(audio.encode(None))


@pytest.fixture
def media(tmp_path):
    write_video(tmp_path / "red.mp4", RED, tone=440)
    write_video(tmp_path / "green.mp4", GREEN)
    write_video(tmp_path / "tall.mp4", GREEN, size=(72, 128))
    Image.new("RGB", (200, 200), BLUE).save(tmp_path / "blue.png")
    with wave.open(str(tmp_path / "loud.wav"), "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(22050)
        sound.writeframes((np.sin(np.arange(22050 * 3) * 0.1) * 32000).astype(np.int16).tobytes())
    return tmp_path


def run(folder, clips, **extra):
    data = tl.normalize({"width": W, "height": H, "fps": FPS, "clips": clips} | extra)
    out = str(folder / "out.mp4")
    result = render.render(data, lambda name: str(folder / name), out)
    with av.open(out) as container:
        video = container.streams.video[0]
        assert (video.codec_context.width, video.codec_context.height, video.codec_context.name, float(video.average_rate)) == (W, H, "h264", FPS)
        assert container.streams.audio[0].codec_context.name == "aac"
        frames = [frame.to_ndarray(format="rgb24") for frame in container.decode(video)]
    assert len(frames) == tl.layout(result)[1]
    assert not os.path.exists(out + ".part")
    return frames


def sound(folder):
    return render.read_audio(str(folder / "out.mp4"), 0, render.media_info(str(folder / "out.mp4"))["duration"])


def near(pixel, color, slack=14):
    return all(abs(int(a) - int(b)) <= slack for a, b in zip(pixel, color))


def test_cut_places_each_clip(media):
    frames = run(media, [{"src": "red.mp4", "out": 1}, {"src": "green.mp4", "in": 0.5, "out": 1.5}])
    assert len(frames) == 24
    assert near(frames[11][36, 64], RED) and near(frames[12][36, 64], GREEN)


@pytest.mark.parametrize("kind, left, right", [
    ("dissolve", (125, 115, 30), (125, 115, 30)), ("fade", (0, 0, 0), (0, 0, 0)), ("wipe", GREEN, RED), ("slide", RED, GREEN),
])
def test_middle_of_each_transition(media, kind, left, right):
    # 11 frames overlap, so the sixth is exactly half way
    frames = run(media, [{"src": "red.mp4", "out": 2}, {"src": "green.mp4", "out": 2, "transition": {"type": kind, "duration": 11 / FPS}}])
    assert len(frames) == 48 - 11
    middle = frames[24 - 11 + 5]
    assert near(middle[36, 20], left) and near(middle[36, 108], right)


def test_one_frame_clips_and_longest_transitions(media):
    tight = {"type": "dissolve", "duration": 9}
    assert len(run(media, [{"src": "red.mp4", "out": 0.01}, {"src": "green.mp4", "out": 0.01, "transition": tight}])) == 2
    assert len(run(media, [{"src": name, "out": 1, "transition": tight} for name in ("red.mp4", "green.mp4", "blue.png")])) == 24


def test_clip_is_shortened_to_its_file(media):
    assert len(run(media, [{"src": "red.mp4", "in": 1, "out": 60}])) == 12


def test_fit_and_still_picture(media):
    bars = run(media, [{"src": "tall.mp4", "out": 0.5}])[0]
    assert near(bars[36, 5], (0, 0, 0)) and near(bars[36, 64], GREEN)
    assert near(run(media, [{"src": "tall.mp4", "out": 0.5, "fit": "cover"}])[0][36, 5], GREEN)
    picture = run(media, [{"src": "blue.png", "out": 3}])
    assert len(picture) == 36 and near(picture[20][36, 64], BLUE) and near(picture[20][36, 5], (0, 0, 0))


def test_animation_and_color(media):
    frames = run(media, [{"src": "red.mp4", "out": 1, "keyframes": [{"t": 0, "scale": 0.5, "x": -0.25}, {"t": 11 / FPS, "scale": 0.5, "x": 0.25, "opacity": 0.5}]}])
    assert near(frames[0][36, 20], RED) and near(frames[0][36, 100], (0, 0, 0))
    assert near(frames[11][36, 100], (110, 15, 15)) and near(frames[11][36, 20], (0, 0, 0))
    grey = run(media, [{"src": "red.mp4", "out": 0.5, "color": {"saturation": 0}}])[2][36, 64]
    assert max(grey) - min(grey) < 8
    # the bars beside a tall clip stay black when the picture gets brighter
    assert near(run(media, [{"src": "tall.mp4", "out": 0.5, "color": {"contrast": 0.2}}])[2][36, 5], (0, 0, 0))


def test_title_shows_only_in_its_time(media):
    frames = run(media, [{"src": "red.mp4", "out": 2}], titles=[{"text": "HELLO <b>world</b>", "start": 0.5, "duration": 0.5, "size": 30, "y": 0.5, "color": "#00ff00"}])

    def greens(frame):
        return int(((frame[..., 1] > 150) & (frame[..., 0] < 120)).sum())
    assert greens(frames[5]) == 0 and greens(frames[6]) > 50 and greens(frames[11]) > 50 and greens(frames[12]) == 0


def test_sound_is_placed_faded_and_never_clips(media):
    run(media, [{"src": "green.mp4", "out": 1}, {"src": "red.mp4", "out": 1}])
    mix = sound(media)
    assert np.abs(mix[:, :44000]).max() < 0.02 and 0.4 < np.abs(mix[:, 50000:90000]).max() < 0.6
    run(media, [{"src": "red.mp4", "out": 2}], audio=[{"src": "loud.wav", "out": 2, "volume": 4, "fade_in": 1}, {"src": "loud.wav", "out": 60, "start": 1, "volume": 4}])
    mix = sound(media)
    assert np.abs(mix).max() <= 1.05 and np.abs(mix[:, :2000]).max() < 0.2


@pytest.mark.parametrize("clips, extra, words", [
    ([{"src": "gone.mp4", "out": 1}], {}, "file not found"),
    ([{"src": "loud.wav", "out": 1}], {}, "has no picture"),
    ([{"src": "red.mp4", "in": 50, "out": 60}], {}, "starts after its file ends"),
    ([{"src": "red.mp4", "out": 1}], {"audio": [{"src": "green.mp4", "out": 1}]}, "has no sound"),
])
def test_media_problems_are_named(media, clips, extra, words):
    with pytest.raises(ValueError, match=words):
        run(media, clips, **extra)
    assert not (media / "out.mp4").exists()


def test_stopping_leaves_no_file(media):
    def stop(done, total):
        if done == 5:
            raise KeyboardInterrupt
    data = tl.normalize({"width": W, "height": H, "fps": FPS, "clips": [{"src": "red.mp4", "out": 1}]})
    with pytest.raises(KeyboardInterrupt):
        render.render(data, lambda name: str(media / name), str(media / "out.mp4"), on_frame=stop)
    assert not list(media.glob("out.mp4*"))


@pytest.mark.parametrize("name", ["../secret.mp4", "/etc/passwd", "C:/Windows/win.ini", "a/../../b.mp4 [output]", "..\\..\\b.mp4 [input]"])
def test_media_outside_comfyui_folders_is_refused(name):
    data = tl.normalize({"clips": [{"src": name, "out": 1}]})
    if name.startswith("C:") and os.name != "nt":
        pytest.skip("only absolute on Windows")
    with pytest.raises(ValueError):
        render.trim_to_media(data, folder_paths.get_annotated_filepath)


def test_export_says_which_colors_it_uses(media):
    run(media, [{"src": "red.mp4", "out": 1}])
    with av.open(str(media / "out.mp4")) as video:
        frame = next(video.decode(video=0))
    assert (frame.colorspace, frame.color_primaries, frame.color_trc, frame.color_range) == (1, 1, 13, 1)
