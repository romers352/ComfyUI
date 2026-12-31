"""Write video files: from the renderer, from the AI clip tools, and from frames the editor draws in the browser."""
import json
import math
import os
import re
import threading
import time
import wave
from fractions import Fraction

import av
import numpy as np

from comfy_api.latest._input_impl.video_types import BT709_NCL, set_video_color_properties

SAMPLE_RATE = 48000
MARKER = re.compile(rb"\xff+[^\x00\xd0-\xd7\xff]")  # inside the picture data of a JPEG, other bytes follow an FF


def jpeg_end(data, at):
    """Where the JPEG that begins at `at` ends, or None if the rest has not arrived yet."""
    broken = ValueError("A picture of the export is broken")
    if not b"\xff\xd8".startswith(data[at:at + 2]):
        raise broken
    place, in_picture = at + 2, False
    while found := MARKER.search(data, place) if in_picture else MARKER.match(data, place):  # the blocks of the header follow each other directly
        kind, place = found[0][-1], found.end()
        if kind == 0xD9:
            return place
        if kind == 0xD8:  # the next picture begins inside this one
            raise broken
        place += int.from_bytes(data[place:place + 2], "big")
        in_picture = kind == 0xDA
    if not in_picture and len(data) > place + 2:
        raise broken


class Writer:
    """One video file, MP4 or see-through WebM. It only appears under its name once it is complete.

    `sound(start, stop)` returns float32 samples at 48 kHz, one row for each channel of `layout`. It is read as the video grows, so long sound never fills the memory.
    """

    def __init__(self, path, width, height, fps, sound=None, crf=18, alpha=False, layout="stereo", metadata=None):
        self.path, self.partial = path, path + ".part"
        self.rate, self.sound = Fraction(fps).limit_denominator(1001), sound
        self.count = self.sent = 0
        self.layout = layout
        self.format = "yuva420p" if alpha else "yuv420p"
        self.output = av.open(self.partial, "w", format="webm" if alpha else "mp4", options={} if alpha else {"movflags": "+faststart" + ("+use_metadata_tags" if metadata else "")})
        self.output.metadata.update({key: json.dumps(value) for key, value in (metadata or {}).items()})
        # a key frame every second keeps moving around in the editor quick
        options = {"crf": str(crf), "g": str(math.ceil(self.rate))} | ({"b": "0", "auto-alt-ref": "0", "deadline": "good", "cpu-used": "4", "row-mt": "1"} if alpha else {"preset": "veryfast"})
        self.video = self.output.add_stream("libvpx-vp9" if alpha else "h264", rate=self.rate, options=options)
        self.video.codec_context.width, self.video.codec_context.height, self.video.codec_context.pix_fmt = width // 2 * 2, height // 2 * 2, self.format
        set_video_color_properties(self.video.codec_context, "sRGB")
        self.audio = self.output.add_stream("libopus" if alpha else "aac", rate=SAMPLE_RATE, layout=layout) if sound else None

    def add_pixels(self, pixels):
        """Height x width x 3 (or 4 with transparency) bytes."""
        self.add(av.VideoFrame.from_ndarray(pixels, format="rgba" if pixels.shape[2] == 4 else "rgb24"))

    def add(self, frame, **source):
        context = self.video.codec_context
        frame = frame.reformat(width=context.width, height=context.height, format=self.format, dst_colorspace=BT709_NCL, dst_color_range="MPEG", **source)
        set_video_color_properties(frame, "sRGB")
        frame.pts, frame.time_base = self.count, 1 / self.rate
        self.output.mux(self.video.encode(frame))
        self.count += 1
        self._add_sound(math.floor(self.count / self.rate * SAMPLE_RATE))

    def _add_sound(self, until):
        if self.audio is None or until <= self.sent:
            return
        frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(self.sound(self.sent, until)), format="fltp", layout=self.layout)
        frame.sample_rate, frame.pts, frame.time_base = SAMPLE_RATE, self.sent, Fraction(1, SAMPLE_RATE)
        self.output.mux(self.audio.encode(frame))
        self.sent = until

    def finish(self, check=lambda: None):
        """`check` may raise in the last moment, when the video is written but does not have its name yet."""
        self._add_sound(round(self.count / self.rate * SAMPLE_RATE))
        self.output.mux(self.video.encode(None))
        if self.audio is not None:
            self.output.mux(self.audio.encode(None))
        self.output.close()
        check()
        os.replace(self.partial, self.path)

    def discard(self):
        try:
            self.output.close()
        except (av.FFmpegError, OSError):
            pass  # the disk is full, and this file is removed anyway
        if os.path.exists(self.partial):
            os.remove(self.partial)

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        try:
            if kind is None:
                self.finish()
        finally:
            self.discard()


class Export:
    """One export of the editor: its sound first, then JPEG pictures in order."""

    def __init__(self, path, fps, crf, has_sound):
        self.path, self.fps, self.crf, self.has_sound = path, fps, crf, has_sound
        self.wav = path + ".wav.part"
        self.lock = threading.Lock()
        self.touched = time.monotonic()
        self.pictures = av.CodecContext.create("mjpeg", "r")
        self.next, self.rest = 0, b""
        self.writer = self.file = None
        self.closed = False
        open(path + ".part", "wb").close()  # keeps the number in the name for this export

    def add_sound(self, offset, data):
        """Parts may arrive twice, when an answer got lost on the way."""
        with self.lock:
            self._check()
            size = os.path.getsize(self.wav) if os.path.exists(self.wav) else 0
            if not 0 <= offset <= size:
                raise ValueError("A part of the sound is missing")
            with open(self.wav, "r+b" if size else "wb") as file:
                file.seek(offset)
                file.write(data)

    def add_pictures(self, number, data):
        with self.lock:
            self._check()
            if number < self.next:
                return
            if number > self.next:
                raise ValueError("A part of the video is missing")
            data, at = self.rest + data, 0
            while end := jpeg_end(data, at):
                self._encode(data[at:end])
                at = end
            self.rest = data[at:]
            self.next += 1

    def finish(self):
        with self.lock:
            self._check()
            if self.rest:
                raise ValueError("The last picture of the export is not complete")
            if self.writer is None:
                raise ValueError("The export has no pictures")
            self.writer.finish(self._check)
        self.close()

    def cancel(self):
        """Stop finish(), which works in another thread. Once the video has its name it is too late, and it stays."""
        self.closed = True

    def close(self):
        """Stop and remove everything unfinished. Safe to call more than once."""
        with self.lock:
            self.closed = True
            if self.file:
                self.file.close()
            if self.writer:
                self.writer.discard()
            for path in (self.path + ".part", self.wav):
                if os.path.exists(path):
                    os.remove(path)

    def _check(self):
        if self.closed:
            raise ValueError("This export has ended. Start it again.")
        self.touched = time.monotonic()

    def _sound(self, start, stop):
        samples = np.zeros((stop - start, 2), dtype=np.int16)
        self.file.setpos(min(start, self.file.getnframes()))
        found = np.frombuffer(self.file.readframes(stop - start), dtype="<i2").reshape(-1, 2)
        samples[:len(found)] = found
        return samples.T.astype(np.float32) / 32768

    def _open_sound(self):
        if not os.path.exists(self.wav):
            raise ValueError("The sound of the export is missing")
        try:
            self.file = wave.open(self.wav, "rb")
        except (wave.Error, EOFError):
            raise ValueError("The sound of the export cannot be read") from None
        if (self.file.getnchannels(), self.file.getsampwidth(), self.file.getframerate()) != (2, 2, SAMPLE_RATE):
            raise ValueError("The sound of the export has the wrong format")
        if os.path.getsize(self.wav) < 44 + 4 * self.file.getnframes():  # the header is 44 bytes
            raise ValueError("A part of the sound is missing")

    def _encode(self, jpeg):
        frames = self.pictures.decode(av.Packet(jpeg))
        if len(frames) != 1:
            raise ValueError("A picture of the export is broken")
        frame = frames[0]
        if self.writer is None:
            self.size = (frame.width, frame.height)
            if min(self.size) < 2:
                raise ValueError("The export is too small")
            if self.has_sound:
                self._open_sound()
            self.writer = Writer(self.path, *self.size, self.fps, self._sound if self.has_sound else None, self.crf)
        if (frame.width, frame.height) != self.size:
            raise ValueError("The pictures of the export have different sizes")
        # a JPEG always holds full-range BT.601 colours
        self.writer.add(frame, src_colorspace="ITU601", src_color_range="JPEG")
