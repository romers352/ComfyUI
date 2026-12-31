"""Draw a checked timeline into an MP4 file."""
import math
import mimetypes
import os

import av
import numpy as np
import torch
from PIL import Image, ImageDraw, ImageFont, ImageOps

from comfy_api.latest._input_impl.video_types import BT709_NCL, VIDEO_TRANSFER_COLOR_SPACES
from comfy_extras.nodes_images import ImageColorSpace
from comfy_extras.nodes_text_overlay import TextOverlay

from . import timeline as tl
from .encode import SAMPLE_RATE, Writer

# The built-in font only has Latin letters. These are tried for every other script.
FONTS = [
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/Nirmala.ttc",
    "C:/Windows/Fonts/NirmalaB.ttf",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
]


def is_image(path):
    return (mimetypes.guess_type(path)[0] or "").startswith("image/")


def media_info(path):
    """Length in seconds (None for a still image) and which streams the file has."""
    if is_image(path):
        return {"duration": None, "video": True, "audio": False}
    with av.open(path) as container:
        streams = [*container.streams.video[:1], *container.streams.audio[:1]]
        if not streams:
            raise ValueError(f"No video or audio in {os.path.basename(path)}")
        stream, whole = streams[0], (container.duration or 0) / av.time_base
        if whole and container.format.name.startswith("mov"):
            whole += max(0, container.start_time or 0) / av.time_base  # it leaves out the time before the first picture or sound
        if not (stream.duration or whole):  # a browser can record without writing the length
            whole = max((float((packet.pts + (packet.duration or 0)) * packet.time_base) for packet in container.demux(streams) if packet.pts is not None), default=0) - start_of(container)
        duration = float(stream.duration * stream.time_base) if stream.duration else whole
        if whole > duration + 0.1:
            duration = whole  # the sound goes on while the last picture stays, as in a recording of a still screen
        if not duration:
            raise ValueError(f"Cannot read the length of {os.path.basename(path)}")
        return {"duration": duration, "video": bool(container.streams.video), "audio": bool(container.streams.audio)}


UNSPECIFIED = 2  # colours that a file does not describe


def start_of(container):
    """Where a player begins to count the seconds of a file: at its earliest picture or sound. MP4, MOV, MKV and WebM count from 0, if nothing is before that."""
    start = (container.start_time or 0) / av.time_base
    return min(0, start) if container.format.name.startswith(("mov", "matroska")) else start


def pictures_from(container, stream, begin):
    """The first picture at or before a time of the file, or else its first one, and the pictures behind it.

    A reader can land on a key frame that is shown after some of the pictures that follow it in the file ("open GOP"). Then it looks further back.
    """
    start = start_of(container)
    for back in (0, 1, 4, 16, math.inf):
        target = max(begin - back, start - 1)  # asked for the start itself, a reader of MPEG lands behind the first key frame
        try:
            container.seek(int(target / stream.time_base), stream=stream)
        except av.FFmpegError:  # other readers know nothing before the start
            container.seek(int(start / stream.time_base), stream=stream)
        frames = container.decode(stream)
        first = next(frames, None)
        if target == start - 1 or (first is not None and first.time <= begin + 2e-3):
            return first, frames


def screen_size(stream, frame):
    """The size of a picture in square pixels. Camcorders and DVDs use others."""
    return round(frame.width * (stream.sample_aspect_ratio or 1)), frame.height


def rgb_bytes(frame, **size):
    """A picture as RGB bytes. HDR, which phones record, gets the look that it has in a browser."""
    space = VIDEO_TRANSFER_COLOR_SPACES.get(frame.color_trc, "sRGB")
    if space == "sRGB":
        if frame.colorspace == UNSPECIFIED and frame.height >= 720:  # from this size on, browsers expect the colours of HD
            size["src_colorspace"] = BT709_NCL
        return frame.to_ndarray(format="rgb24", **size)
    pixels = torch.from_numpy(frame.to_ndarray(format="rgb48le", **size).astype(np.float32) / 65535)
    light = ImageColorSpace.execute(pixels[None], space, "linear").args[0][0].float()  # 1 is 203 nits, the white of a normal video
    peak = light.amax(-1, keepdim=True).clamp_min(1e-6)
    # browsers show that white at half its light, and use the other half for what is brighter, up to 1000 nits
    shown = torch.where(peak < 1, peak, 1 + peak.log() / math.log(1000 / 203)).clamp_max(2) / 2
    light = (light * shown / peak).clamp(0, 1)
    return (torch.where(light <= 0.0031308, light * 12.92, 1.055 * light.pow(1 / 2.4) - 0.055) * 255).round().to(torch.uint8).numpy()


def fit_size(width, height, box_width, box_height, fit):
    pick = max if fit == "cover" else min
    ratio = pick(box_width / width, box_height / height)
    return max(1, round(width * ratio)), max(1, round(height * ratio))


class FrameSource:
    """Reads one clip from start to end; frame_at must be called with growing times."""

    def __init__(self, path, clip, width, height, device):
        self.size = (width, height)
        self.fit = clip["fit"]
        self.device = device
        self.matrix = torch.tensor(tl.color_matrix(clip["color"]), dtype=torch.float32, device=device)
        self.container = None
        self.shown = self.waiting = self.canvas = None
        if is_image(path):
            with Image.open(path) as image:
                self.canvas = self._place(np.array(ImageOps.exif_transpose(image).convert("RGB")))
            return
        self.container = av.open(path)
        stream = self.container.streams.video[0]
        stream.codec_context.thread_type = "AUTO"
        self.first = start_of(self.container)
        self.stream = stream
        self.waiting, self.frames = pictures_from(self.container, stream, clip["in"] + self.first)

    def frame_at(self, seconds):
        fresh = False
        # keep the newest frame that has started; the last one stays when the file ends. MKV and WebM round their times to 1 ms
        while self.waiting is not None and (self.shown is None or self.waiting.time - self.first <= seconds + 2e-3):
            self.shown, self.waiting, fresh = self.waiting, next(self.frames, None), True
        if fresh:
            frame = self.shown
            turns = int(frame.rotation // 90) % 4 if frame.rotation else 0
            width, height = screen_size(self.stream, frame)[::-1 if turns % 2 else 1]
            width, height = fit_size(width, height, *self.size, self.fit)
            if turns % 2:
                width, height = height, width
            pixels = rgb_bytes(frame, width=width, height=height)
            self.canvas = self._place(np.rot90(pixels, k=turns).copy() if turns else pixels)
        if self.canvas is None:
            raise ValueError("A clip has no readable video frames")
        return self.canvas

    def _place(self, pixels):
        """Colour the picture, then centre it on a black canvas."""
        width, height = self.size
        fitted = fit_size(pixels.shape[1], pixels.shape[0], width, height, self.fit)
        if fitted != (pixels.shape[1], pixels.shape[0]):
            pixels = np.array(Image.fromarray(pixels).resize(fitted, Image.Resampling.LANCZOS))
        image = torch.from_numpy(pixels).to(self.device, torch.float32) / 255
        image = (image @ self.matrix[:, :3].T + self.matrix[:, 3]).clamp(0, 1)
        canvas = torch.zeros((height, width, 3), device=self.device)
        top, left = (height - image.shape[0]) // 2, (width - image.shape[1]) // 2
        image = image[max(0, -top):max(0, -top) + height, max(0, -left):max(0, -left) + width]
        top, left = max(0, top), max(0, left)
        canvas[top:top + image.shape[0], left:left + image.shape[1]] = image
        return canvas

    def close(self):
        if self.container is not None:
            self.container.close()


def transform(image, values):
    """Zoom and move around the centre; outside the picture is empty."""
    if values["scale"] == 1 and values["x"] == 0 and values["y"] == 0:
        return image
    zoom = 1 / values["scale"]
    theta = torch.tensor([[[zoom, 0, -2 * values["x"] * zoom], [0, zoom, -2 * values["y"] * zoom]]], dtype=image.dtype, device=image.device)
    batch = image.permute(2, 0, 1)[None]
    grid = torch.nn.functional.affine_grid(theta, batch.shape, align_corners=False)
    return torch.nn.functional.grid_sample(batch, grid, mode="bilinear", padding_mode="zeros", align_corners=False)[0].permute(1, 2, 0)


def pick_font(text, size):
    if any(ord(letter) > 0x24F for letter in text):
        wanted = [letter for letter in dict.fromkeys(text) if ord(letter) > 0x24F]
        for path in filter(os.path.isfile, FONTS):
            font = ImageFont.truetype(path, size)
            empty = bytes(font.getmask("\U0010ffff"))
            if all(bytes(font.getmask(letter)) != empty for letter in wanted[:40]):
                return font
    return ImageFont.load_default(size=size)


def draw_title(title, width, height):
    """The title as an RGBA picture the size of the video."""
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    size = max(8, round(title["size"] / 100 * height))
    font = pick_font(title["text"], size)
    text = "\n".join(TextOverlay.wrap_text(title["text"], font, width * 0.94))
    draw.multiline_text((title["x"] * width, title["y"] * height), text, font=font, fill=title["color"], anchor="mm", align="center",
                        stroke_width=max(1, round(size * 0.04)), stroke_fill="#000000")
    return layer


def _title_layer(title, width, height, device):
    layer = torch.from_numpy(np.array(draw_title(title, width, height))).to(device, torch.float32) / 255
    layer[..., :3] *= layer[..., 3:]
    return layer


def compose(layers, kind, progress):
    """Join the outgoing and incoming pictures of a transition."""
    width = layers[0].shape[1]
    result = torch.zeros_like(layers[0])
    for image, how in zip(layers, tl.transition_layers(kind, progress)):
        shift = round(how["shift"] * width)
        left, right = round(how["left"] * width), round(how["right"] * width)
        left, right = max(left, shift, 0), min(right, width + shift, width)
        if right > left:
            result[:, left:right] += image[:, left - shift:right - shift] * how["gain"]
    return result


def read_audio(path, start, end, layout="stereo"):
    """Samples between two times, padded with silence. None if the file has no sound."""
    if is_image(path):
        return None
    result = np.zeros((av.AudioLayout(layout).nb_channels, round((end - start) * SAMPLE_RATE)), dtype=np.float32)
    with av.open(path) as container:
        if not container.streams.audio:
            return None
        stream = container.streams.audio[0]
        first = start_of(container)
        container.seek(int((start + first) / stream.time_base), stream=stream)
        resampler = av.AudioResampler(format="fltp", layout=layout, rate=SAMPLE_RATE)
        position = None
        for frame in container.decode(stream):
            if position is None:
                position = round((frame.time - first - start) * SAMPLE_RATE)
            for part in resampler.resample(frame):
                samples = part.to_ndarray()
                skip = max(0, -position)
                room = result.shape[1] - max(0, position)
                piece = samples[:, skip:skip + max(0, room)]
                if piece.shape[1]:
                    at = max(0, position)
                    result[:, at:at + piece.shape[1]] = piece
                position += samples.shape[1]
            if position >= result.shape[1]:
                break
    return result


def _fade(samples, fade_in, fade_out):
    length = samples.shape[1]
    for count, end in ((fade_in, False), (fade_out, True)):
        count = min(count, length)
        if count > 0:
            ramp = np.arange(count, dtype=np.float32) / count
            if end:
                samples[:, length - count:] *= ramp[::-1]
            else:
                samples[:, :count] *= ramp


def mix_audio(timeline, spans, total, resolve):
    fps = timeline["fps"]
    mix = np.zeros((2, round(total / fps * SAMPLE_RATE)), dtype=np.float32)

    def add(samples, at):
        room = mix.shape[1] - at
        if room > 0:
            mix[:, at:at + samples.shape[1]] += samples[:, :room]

    for i, (clip, span) in enumerate(zip(timeline["clips"], spans)):
        if clip["volume"] == 0:
            continue
        samples = read_audio(resolve(clip["src"]), clip["in"], clip["in"] + span["frames"] / fps)
        if samples is None:
            continue
        samples *= clip["volume"]
        next_overlap = spans[i + 1]["overlap"] if i + 1 < len(spans) else 0
        _fade(samples, round(span["overlap"] / fps * SAMPLE_RATE), round(next_overlap / fps * SAMPLE_RATE))
        add(samples, round(span["start"] / fps * SAMPLE_RATE))
    for item in timeline["audio"]:
        end = min(item["out"], item["in"] + total / fps - item["start"])
        if end <= item["in"] or item["volume"] == 0:
            continue
        samples = read_audio(resolve(item["src"]), item["in"], end)
        if samples is None:
            continue
        samples *= item["volume"]
        _fade(samples, round(item["fade_in"] * SAMPLE_RATE), round(item["fade_out"] * SAMPLE_RATE))
        add(samples, round(item["start"] * SAMPLE_RATE))
    peak = np.abs(mix).max(initial=0)
    if peak > 1:
        mix /= peak
    return mix


def trim_to_media(timeline, resolve):
    """Shorten clips that ask for more than their file holds. Changes and returns timeline."""
    for kind in ("clips", "audio"):
        for i, item in enumerate(timeline[kind], 1):
            name = f"{'Clip' if kind == 'clips' else 'Audio'} {i}"
            path = resolve(item["src"])
            if not os.path.isfile(path):
                raise ValueError(f"{name}: file not found: {item['src']}")
            info = media_info(path)
            if not info["video" if kind == "clips" else "audio"]:
                raise ValueError(f"{name}: {item['src']} has no {'picture' if kind == 'clips' else 'sound'}")
            if info["duration"] is not None:
                if item["in"] >= info["duration"]:
                    raise ValueError(f"{name} starts after its file ends")
                item["out"] = min(item["out"], info["duration"])
    return timeline


def render(timeline, resolve, path, device="cpu", on_frame=lambda done, total: None, metadata=None):
    """Write the video. `resolve` turns a media name into a safe path. The file only appears once it is complete."""
    trim_to_media(timeline, resolve)
    spans, total = tl.layout(timeline)
    width, height, fps = timeline["width"], timeline["height"], timeline["fps"]
    mix = mix_audio(timeline, spans, total, resolve)
    titles = [(title, _title_layer(title, width, height, device)) for title in timeline["titles"] if title["text"].strip()]
    sources = {}
    try:
        with Writer(path, width, height, fps, lambda start, stop: mix[:, start:stop], metadata=metadata) as output:
            first = 0
            for n in range(total):
                on_frame(n, total)
                while n >= spans[first]["start"] + spans[first]["frames"]:
                    sources.pop(first).close()
                    first += 1
                active = [i for i in range(first, min(first + 2, len(spans))) if spans[i]["start"] <= n]
                layers = []
                for i in active:
                    clip = timeline["clips"][i]
                    if i not in sources:
                        sources[i] = FrameSource(resolve(clip["src"]), clip, width, height, device)
                    t = (n - spans[i]["start"]) / fps
                    values = tl.value_at(clip["keyframes"], t)
                    layers.append(transform(sources[i].frame_at(clip["in"] + t), values) * values["opacity"])
                if len(layers) == 2:
                    span = spans[active[1]]
                    picture = compose(layers, timeline["clips"][active[1]]["transition"]["type"], (n - span["start"] + 1) / (span["overlap"] + 1))
                else:
                    picture = layers[0]
                for title, layer in titles:
                    t = n / fps - title["start"]
                    if 0 <= t < title["duration"]:
                        values = tl.value_at(title["keyframes"], t)
                        moved = transform(layer, values) * values["opacity"]
                        picture = moved[..., :3] + picture * (1 - moved[..., 3:])
                output.add_pixels((picture.clamp(0, 1) * 255).round().to(torch.uint8).cpu().numpy())
    finally:
        for source in sources.values():
            source.close()
    on_frame(total, total)
    return timeline
