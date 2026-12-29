"""Audio and video attachments: timestamped transcripts and key frames.

  Speech   faster-whisper (MIT) turns speech into text segments with start times.
  Frames   for videos, one frame per second is compared with the last key frame;
           when the picture changes noticeably (a new slide, a new scene) it
           becomes a key frame. Each key frame is read with OCR, described by the
           vision model, and stored as an image with its timestamp.

Everything is produced once, at import time, as searchable text with [mm:ss]
timestamps, so an answer can point to the moment in the recording.
"""

import io
import tempfile
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import config

AUDIO_TYPES = (".mp3", ".wav", ".m4a", ".ogg", ".oga", ".flac", ".aac", ".opus")
VIDEO_TYPES = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi")


@dataclass
class KeyFrame:
    filename: str  # e.g. "update.mp4 - frame at 00:12.png"
    seconds: float
    png: bytes
    text: str      # OCR text and vision description, labeled
    method: str    # how its text was obtained


def media_kind(filename, content_type=""):
    """'video', 'audio' or None."""
    name = (filename or "").lower()
    if name.endswith(VIDEO_TYPES) or content_type.startswith("video/"):
        return "video"
    if name.endswith(AUDIO_TYPES) or content_type.startswith("audio/"):
        return "audio"
    return None


def timestamp(seconds):
    """65.2 -> '01:05'; 3725 -> '1:02:05'"""
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


@lru_cache(maxsize=2)
def _whisper(device):
    from faster_whisper import WhisperModel
    return WhisperModel(config.WHISPER_MODEL, device=device,
                        compute_type="float16" if device == "cuda" else "int8")


def decode_audio(path, rate=16000):
    """Decode any audio or video file to 16 kHz mono samples, the format Whisper expects.

    Done here rather than by faster-whisper, whose own decoder passes PyAV an
    option (metadata_errors) that newer PyAV versions no longer accept.
    """
    import av
    import numpy as np

    resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
    pieces = []
    with av.open(path) as container:
        if not container.streams.audio:
            raise ValueError("the file has no audio track")
        for frame in container.decode(container.streams.audio[0]):
            pieces += [out.to_ndarray().reshape(-1) for out in resampler.resample(frame)]
        pieces += [out.to_ndarray().reshape(-1) for out in resampler.resample(None)]  # flush
    if not pieces:
        raise ValueError("no audio could be decoded")
    return np.concatenate(pieces).astype(np.float32) / 32768.0  # 16-bit samples -> -1.0 to 1.0


def transcribe(path):
    """Returns (segments as (start, end, text), device used). Tries the GPU first in
    auto mode; if Whisper's GPU libraries are missing, it falls back to the CPU."""
    audio = decode_audio(path)
    devices = ["cuda", "cpu"] if config.WHISPER_DEVICE == "auto" else [config.WHISPER_DEVICE]
    problem = None
    for device in devices:
        try:
            segments, _ = _whisper(device).transcribe(audio, vad_filter=True, beam_size=5)
            return [(s.start, s.end, s.text.strip()) for s in segments if s.text.strip()], device
        except Exception as error:  # e.g. CUDA libraries for Whisper not installed
            problem = error
    raise problem


def duration_seconds(path):
    import av
    with av.open(path) as container:
        return (container.duration or 0) / 1_000_000  # PyAV reports microseconds


def key_frames(path):
    """(seconds, image) for the first frame and every noticeable change of picture."""
    import av
    import numpy as np

    kept, previous, next_sample = [], None, 0.0
    with av.open(path) as container:
        if not container.streams.video:
            return kept
        for frame in container.decode(container.streams.video[0]):
            if frame.time is None or frame.time < next_sample:
                continue
            next_sample = frame.time + config.FRAME_SAMPLE_SECONDS
            image = frame.to_image()
            small = np.asarray(image.convert("L").resize((160, 90)), dtype=np.int16)
            # Share of pixels that changed clearly: new text or a new scene counts,
            # video compression noise (small differences) does not
            changed = 100 * (np.abs(small - previous) > 40).mean() if previous is not None else 100
            if changed > config.SCENE_CHANGE_THRESHOLD:
                kept.append((frame.time, image))
                previous = small
                if len(kept) >= config.MAX_KEY_FRAMES:
                    break
    return kept


def describe_frame(image):
    """OCR text and a vision description for one key frame. Returns (text, method)."""
    from .extract_text import OCR_LABEL, VISION_LABEL, ocr_available, ocr_image
    from .vision import describe_image

    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    parts, methods = [], []
    description, _ = describe_image(buffer.getvalue())
    if description:
        parts.append(f"{VISION_LABEL}\n{description}")
        methods.append("vision")
    if ocr_available():
        text = ocr_image(image.convert("RGB")).strip()
        if len(text) >= 3:
            parts.append(f"{OCR_LABEL}\n{text}")
            methods.append("ocr")
    return "\n\n".join(parts), "+".join(methods), buffer.getvalue()


def process_media(filename, content_type, data):
    """Returns (transcript text or None, method, reason if skipped, key frames)."""
    kind = media_kind(filename, content_type)
    if len(data) > config.MAX_MEDIA_BYTES:
        return None, None, "larger than 25 MB", []
    suffix = Path(filename or "").suffix or (".mp4" if kind == "video" else ".mp3")
    with tempfile.NamedTemporaryFile(suffix=suffix) as file:
        file.write(data)
        file.flush()
        try:
            seconds = duration_seconds(file.name)
        except Exception as error:
            return None, None, f"could not be read ({type(error).__name__})", []
        if seconds > config.MAX_MEDIA_MINUTES * 60:
            return None, None, f"longer than {config.MAX_MEDIA_MINUTES} minutes", []

        methods, text, problem = [], None, None
        try:
            segments, device = transcribe(file.name)
        except Exception as error:  # no audio track, or Whisper unavailable: frames may still help
            segments, device = [], None
            problem = f"{type(error).__name__}: {error}".replace("\n", " ")[:160]
        if segments:
            lines = [f"[{timestamp(start)}] {words}" for start, _, words in segments]
            text = (f"[Transcript of the {kind} {filename} ({timestamp(seconds)} long), "
                    f"with timestamps as minutes:seconds]\n" + "\n".join(lines))
            methods.append(f"transcript ({device})")
        elif problem:
            methods.append(f"no transcript ({problem})")  # recorded, so the cause is visible later

        frames = []
        if kind == "video":
            for at, image in key_frames(file.name):
                frame_text, frame_method, png = describe_frame(image)
                name = f"{filename} - frame at {timestamp(at)}.png"
                content = f"[Key frame at {timestamp(at)} in the video {filename}]\n{frame_text}".strip()
                frames.append(KeyFrame(name, at, png, content, f"video key frame at {timestamp(at)}"
                                       + (f": {frame_method}" if frame_method else "")))
            if frames:
                methods.append(f"{len(frames)} key frames")
    if text is None and not frames:
        return None, None, f"no transcript: {problem}" if problem else "no speech found", []
    return text, " + ".join(methods), None, frames
