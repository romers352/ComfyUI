import itertools
import json
import math
import os
import re
import uuid

import av
import numpy as np
import torch
from PIL import Image, ImageOps

import comfy.model_management
import comfy.utils
import folder_paths
from comfy.cli_args import args
from comfy_api.latest import InputImpl, Types, io, ui

from . import autoedit, models, project, render, speech, timeline as tl
from .encode import Writer

FOLDER = "video_studio"
PIECE = 256 * 1024 ** 2  # bytes of pictures in memory at a time, for a clip that runs backwards


def _saved(subfolder, filename):
    return f"{subfolder}/{filename} [output]".replace("\\", "/")


def _next_file(name, extension):
    folder, filename, counter, subfolder, _ = folder_paths.get_save_image_path(f"{FOLDER}/{name}", folder_paths.get_output_directory())
    return folder, f"{filename}_{counter:05}_.{extension}", subfolder


def _result(name):
    """The saved file with what the editor needs to know about it."""
    item = project.media_item(name, 0)
    del item["id"]
    return {"video_studio_media": [json.dumps(item)]}


def _made_with(cls):
    """The workflow, to keep inside the file like ComfyUI's own nodes do."""
    if args.disable_metadata or not cls.hidden:
        return None
    return dict(cls.hidden.extra_pnginfo or {}) | ({"prompt": cls.hidden.prompt} if cls.hidden.prompt else {})


class VideoStudioSave(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="VideoStudioSave",
            display_name="Video Studio: Save Clip",
            category="video/studio",
            description="Saves a video, a sound or a picture for the Video Studio timeline and passes on its name, so the frames can leave memory.",
            inputs=[
                io.MultiType.Input("media", [io.Video, io.Audio, io.Image]),
                io.String.Input("name", default="clip"),
            ],
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
            outputs=[io.String.Output(display_name="clip")],
            has_intermediate_output=True,  # reports the file even when it comes from the cache; an output node would run beside a broken timeline
        )

    @classmethod
    def execute(cls, media, name) -> io.NodeOutput:
        name = name.strip() or "clip"
        if isinstance(media, dict) or torch.is_tensor(media):
            if isinstance(media, dict):
                saved = ui.AudioSaveHelper.save_audio(media, f"{FOLDER}/{name}", io.FolderType.output, cls=cls)
            else:  # some video models cannot make a single picture, so the first one is taken
                saved = ui.ImageSaveHelper.save_images(media[:1], f"{FOLDER}/{name}", io.FolderType.output, cls=cls)
            source = _saved(saved[0]["subfolder"], saved[0]["filename"])
            return io.NodeOutput(source, ui=_result(source))
        folder, file, subfolder = _next_file(name, "mp4")
        media.save_to(os.path.join(folder, file), format=Types.VideoContainer.MP4, codec=Types.VideoCodec.H264, metadata={"workflow": "", "prompt": ""} | (_made_with(cls) or {}))  # a loaded video would pass on its own ones
        source = _saved(subfolder, file)
        return io.NodeOutput(source, ui=ui.PreviewVideo([ui.SavedResult(file, subfolder, io.FolderType.output)]).as_dict() | _result(source))


class VideoStudioTimeline(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="VideoStudioTimeline",
            display_name="Video Studio: Timeline",
            category="video/studio",
            description="Joins clips, transitions, titles, animation, colour and sound into one video. Open the Video Studio sidebar to edit it.",
            inputs=[
                io.String.Input("timeline", multiline=True, tooltip="Made by the Video Studio editor. A clip named $0 uses the first connected clip."),
                io.String.Input("name", default="video"),
                io.Autogrow.Input("media", template=io.Autogrow.TemplatePrefix(io.String.Input("clip", force_input=True, optional=True), prefix="media", min=0, max=100)),
            ],
            outputs=[io.Video.Output()],
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
        )

    @classmethod
    def validate_inputs(cls, timeline):
        # Runs before anything is generated, so a broken timeline does not cost an hour of rendering.
        try:
            tl.normalize(json.loads(timeline))
        except ValueError as error:
            return f"Timeline: {error}"
        return True

    @classmethod
    def execute(cls, timeline, name, media=None) -> io.NodeOutput:
        data = tl.normalize(json.loads(timeline))
        media = media or {}
        for item in data["clips"] + data["audio"]:
            if item["src"].startswith("$"):
                source = media.get(f"media{item['src'][1:]}")
                if source is None:
                    raise ValueError(f"The timeline uses {item['src']}, but no clip is connected there")
                item["src"] = source

        device = comfy.model_management.get_torch_device()
        comfy.model_management.free_memory(1024 ** 3, device)
        progress = comfy.utils.ProgressBar(1)

        def on_frame(done, total):
            comfy.model_management.throw_exception_if_processing_interrupted()
            progress.update_absolute(done, total)

        folder, file, subfolder = _next_file(name, "mp4")
        path = os.path.join(folder, file)
        data = autoedit.finish(data, folder_paths.get_annotated_filepath)
        data = render.render(data, folder_paths.get_annotated_filepath, path, device, on_frame, _made_with(cls))
        preview = ui.PreviewVideo([ui.SavedResult(file, subfolder, io.FolderType.output)]).as_dict()
        return io.NodeOutput(InputImpl.VideoFromFile(path), ui=preview | {"video_studio": [json.dumps(data)]})


class VideoStudioSpeak(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="VideoStudioSpeak",
            display_name="Video Studio: Voice",
            category="video/studio",
            description="Reads an English text aloud with the small open model Phonon.",
            inputs=[
                io.String.Input("text", multiline=True),
                io.Combo.Input("voice", options=list(models.PEOPLE)),
            ],
            outputs=[io.Audio.Output()],
        )

    @classmethod
    def execute(cls, text, voice) -> io.NodeOutput:
        wave, rate = speech.speak(text, voice)
        return io.NodeOutput({"waveform": wave[None, None], "sample_rate": rate})


class VideoStudioTranscribe(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="VideoStudioTranscribe",
            display_name="Video Studio: Words",
            category="video/studio",
            description="Writes down what is said in a clip, with the time of every word, using Whisper.",
            inputs=[
                io.String.Input("clip"),
                io.Float.Input("start", default=0, min=0, max=1e6, step=0.01),
                io.Float.Input("seconds", default=0, min=0, max=1e6, step=0.01, tooltip="0 means to the end"),
                io.Combo.Input("model", options=list(models.WHISPER)),
                io.String.Input("language", default="", tooltip="Such as en, de or hi. Empty: find out."),
            ],
            outputs=[io.String.Output(display_name="words")],
            is_output_node=True,
        )

    @classmethod
    def execute(cls, clip, start, seconds, model, language) -> io.NodeOutput:
        path = folder_paths.get_annotated_filepath(clip)
        length = render.media_info(path)["duration"] or 0
        found = json.dumps(speech.transcribe(path, start, min(seconds or length, length - start), model, language or None), ensure_ascii=False)
        return io.NodeOutput(found, ui={"video_studio_words": [found]})


def _rate(container, stream, begin=-math.inf, stop=math.inf):
    """Pictures a second, enough for the quickest moment between two times of a file."""
    fps, base = float(stream.average_rate or 0), float(stream.base_rate or 0)
    times = np.array(sorted({float(packet.pts * packet.time_base) for packet in container.demux(stream) if packet.pts is not None}))
    times = times[(times >= begin) & (times < stop)]
    run = min(10, len(times) - 1)  # ten pictures in a row, because the time of a single one is never exact
    quick = run / float((times[run:] - times[:-run]).min()) if run > 0 else 0
    # a recording made in a browser does not say its rate, or not truly
    if 0 < fps <= 240 and (base <= 60 or fps > 0.9 * base) and quick <= 1.25 * max(fps, base):
        return max(fps, base) if base <= 60 else fps
    return min(60, quick) or 24


def _frames(path, start, seconds, fps):
    """The pictures seen between two times at a steady rate, upright, as RGB bytes. Phones and screen recorders do not keep a steady rate."""
    with av.open(path) as container:
        stream = container.streams.video[0]
        stream.codec_context.thread_type = "AUTO"
        begin = start + render.start_of(container)
        first, frames = render.pictures_from(container, stream, begin)
        count, done, shown, pixels = max(1, round(seconds * fps)), 0, None, None
        for frame in itertools.chain([first] if first else [], frames, [None]):
            # the nearest picture, because the times of a recording are never exact
            while shown is not None and done < count and (frame is None or done / fps < frame.time - begin - 0.5 / fps):
                if pixels is None:
                    width, height = render.screen_size(stream, shown)
                    pixels = np.rot90(render.rgb_bytes(shown, width=width, height=height), k=int(shown.rotation // 90) % 4)
                yield pixels
                done += 1
            if done == count:
                return
            shown, pixels = frame, None


def small_picture(path, target, size=360):
    """Save a small picture of a video, a little after its start because many begin with black, or of an image."""
    kind = project.kind_of(path)
    if kind == "video":
        length = render.media_info(path)["duration"] or 0
        pixels = next(_frames(path, min(1, length / 3), 1, 1), None)
        if pixels is None:
            raise ValueError("This clip has no readable video frames")
        picture = Image.fromarray(pixels)
    elif kind == "image":
        with Image.open(path) as file:
            file.draft("RGB", (size * 2, size * 2))
            picture = ImageOps.exif_transpose(file).convert("RGB")
    else:
        raise ValueError("This file has no picture")
    picture.thumbnail((size, size))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    waiting = f"{target}.{uuid.uuid4().hex}.part"  # two pages can ask for it at the same time
    picture.save(waiting, "JPEG", quality=82)
    try:
        os.rename(waiting, target)
    except FileExistsError:  # on Windows: the other one was quicker, and its picture can be on its way to a page right now
        os.remove(waiting)


def _solid(container, stream):
    # browsers mark every recording like this, so look whether transparency really follows
    if stream.metadata.get("alpha_mode") == "1" and next(container.demux(stream)).has_sidedata("matroska_block_additional"):
        raise ValueError("This clip is see-through, and that would get lost. Do this before you remove the background.")


AAC_LAYOUTS = {"mono", "stereo", "2.1", "3.0", "3.0(back)", "3.1", "4.0", "quad", "quad(side)", "4.1", "5.0", "5.0(side)", "5.1", "5.1(side)", "6.0", "6.1", "6.1(back)", "7.0", "7.1", "7.1(wide)", "octagonal"}


def _layout(path):
    """Which channels the sound of a video written here has: the ones of this file, where AAC knows them."""
    with av.open(path) as container:
        for stream in container.streams.audio[:1]:
            layout = stream.codec_context.layout
            return layout.name if layout.name in AAC_LAYOUTS else {1: "mono", 4: "quad", 5: "5.0", 6: "5.1", 8: "7.1"}.get(layout.nb_channels, "stereo")
    return "stereo"


def backwards(path, heard, start, seconds, target, check=lambda: None):
    """Write a part of a video from its end to its start, with the sound of `heard`. It is read in pieces from the end, so a long clip fits into memory.

    `check` may raise to stop the work.
    """
    info = render.media_info(path)
    if not info["video"] or info["duration"] is None:
        raise ValueError("Only a video can run backwards")
    if start + seconds > info["duration"] + 0.15:  # a browser also counts sound that is a little longer than the pictures, and the last one stays for it; more than that is not in the file
        seconds = info["duration"] - start
    if seconds <= 0:
        raise ValueError("This part is behind the end of the clip")
    with av.open(path) as container:
        stream = container.streams.video[0]
        _solid(container, stream)
        begin = start + render.start_of(container)
        fps = _rate(container, stream, begin, begin + seconds)
        width, height = render.screen_size(stream, stream)
    # ponytail: a piece is read from the key frame before it, so a long video with hardly any key frames takes very long; write a forward copy with many of them first if that comes up
    count, size = max(1, math.ceil(seconds * fps - 0.01)), max(1, PIECE // (width * height * 3))
    # each channel stays where it is, because the editor has one clip for each of them
    layout = _layout(heard)
    sound, writer = render.read_audio(heard, start, start + count / fps, layout), None
    try:
        for first in range((count - 1) // size * size, -1, -size):
            for pixels in reversed(list(_frames(path, start + first / fps, min(size, count - first) / fps, fps))):
                check()
                writer = writer or Writer(target, pixels.shape[1], pixels.shape[0], fps, sound is not None and (lambda a, b: _pad(sound[:, ::-1][:, a:b], b - a)), 16, layout=layout)
                writer.add_pixels(pixels)
        if writer is None:
            raise ValueError("This clip has no readable video frames")
        writer.finish(check)
    finally:
        if writer:
            writer.discard()


class VideoStudioClipTool(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="VideoStudioClipTool",
            display_name="Video Studio: Improve Clip",
            category="video/studio",
            description="Makes a clip sharper and twice as large, gives it twice the frames, or removes its background. Works in small parts, so long clips fit in memory.",
            inputs=[
                io.String.Input("clip"),
                io.Combo.Input("tool", options=["upscale", "smooth", "cutout"]),
                io.Float.Input("start", default=0, min=0, max=1e6, step=0.01),
                io.Float.Input("seconds", default=0, min=0, max=1e6, step=0.01, tooltip="0 means to the end"),
            ],
            outputs=[io.String.Output(display_name="clip")],
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
            is_output_node=True,
        )

    @classmethod
    def execute(cls, clip, tool, start, seconds) -> io.NodeOutput:
        path = folder_paths.get_annotated_filepath(clip)
        info = render.media_info(path)
        if not info["video"] or info["duration"] is None:
            raise ValueError("This works with video clips only")
        seconds = min(seconds or info["duration"], info["duration"] - start)
        if seconds <= 0:
            raise ValueError("This part is behind the end of the clip")
        with av.open(path) as container:
            stream = container.streams.video[0]
            _solid(container, stream)
            begin = start + render.start_of(container)
            fps = _rate(container, stream, begin, begin + seconds)
        name = f"{re.sub(r'_[0-9]{5}_$', '', os.path.splitext(os.path.basename(path))[0])[:80]}_{tool}"
        folder, file, subfolder = _next_file(name, "webm" if tool == "cutout" else "mp4")
        sound = render.read_audio(path, start, start + seconds + 1)
        work, times = getattr(cls, f"_{tool}")(), 2 if tool == "smooth" else 1
        progress, done, writer = comfy.utils.ProgressBar(max(1, math.ceil(seconds * fps))), 0, None
        frames = _frames(path, start, seconds, fps)
        try:
            for part in iter(lambda: list(itertools.islice(frames, 1 if tool == "upscale" else 8)), []):
                comfy.model_management.throw_exception_if_processing_interrupted()
                for picture in work(torch.from_numpy(np.stack(part)).float() / 255):
                    pixels = (picture.clamp(0, 1) * 255).round().to(torch.uint8).cpu().numpy()
                    if writer is None:
                        writer = Writer(os.path.join(folder, file), pixels.shape[1], pixels.shape[0], fps * times, sound is not None and (lambda first, last: _pad(sound[:, first:last], last - first)), 16, tool == "cutout", metadata=_made_with(cls))
                    writer.add_pixels(pixels)
                done += len(part)
                progress.update_absolute(min(done, progress.total))
            if writer is None:
                raise ValueError("This clip has no readable video frames")
            writer.finish()
        finally:
            frames.close()
            if writer:
                writer.discard()
        source = _saved(subfolder, file)
        return io.NodeOutput(source, ui=_result(source))

    @classmethod
    def _upscale(cls):
        from comfy_extras.nodes_upscale_model import ImageUpscaleWithModel, UpscaleModelLoader
        model = UpscaleModelLoader.execute(cls._model("upscale")).args[0]

        def work(images):
            large = ImageUpscaleWithModel.execute(model, images).args[0]  # always 4 times as large
            return torch.nn.functional.interpolate(large.movedim(-1, 1).float(), (images.shape[1] * 2, images.shape[2] * 2), mode="area").movedim(1, -1)
        return work

    @classmethod
    def _smooth(cls):
        from comfy_extras.nodes_frame_interpolation import FrameInterpolate, FrameInterpolationModelLoader
        model = FrameInterpolationModelLoader.execute(cls._model("smooth")).args[0]
        last = None

        def work(images):
            nonlocal last
            if last is None:
                last = images[:1]  # the first picture is shown twice, so the clip keeps its length
            made = FrameInterpolate.execute(model, torch.cat([last, images]), 2).args[0][1:]
            last = images[-1:]
            return made
        return work

    @classmethod
    def _cutout(cls):
        from comfy_extras.nodes_bg_removal import LoadBackgroundRemovalModel, RemoveBackground
        model = LoadBackgroundRemovalModel.execute(cls._model("cutout")).args[0]
        return lambda images: torch.cat([images, RemoveBackground.execute(model, images, 1024).args[0].to(images)[..., None]], -1)

    @staticmethod
    def _model(tool):
        if models.missing(tool):
            raise ValueError("The model for this tool is not downloaded yet. Download it on the AI page of the editor.")
        return os.path.basename(models.TOOL_FILES[tool][0][2])


def _pad(samples, length):
    return np.pad(samples, ((0, 0), (0, length - samples.shape[1]))) if samples.shape[1] < length else samples
