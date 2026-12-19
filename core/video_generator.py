"""Render polished campaign films from campaign stills with FFmpeg."""

from __future__ import annotations

import base64
import binascii
import html
import math
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path
from typing import Callable


MAX_IMAGE_BYTES = 20 * 1024 * 1024
VIDEO_FPS = 30
FORMATS = {
    "short": {"duration": 20, "width": 1080, "height": 1920, "shots": 3},
    "square": {"duration": 20, "width": 1080, "height": 1080, "shots": 1},
    "long": {"duration": 60, "width": 1920, "height": 1080, "shots": 5},
}


def _decode_image_data_url(image_data_url: str) -> tuple[bytes, str]:
    match = re.fullmatch(
        r"data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=\r\n]+)",
        image_data_url or "",
        flags=re.IGNORECASE,
    )
    if not match:
        raise ValueError("Generate a campaign image first; video rendering needs an embedded PNG, JPEG, or WebP image.")
    try:
        image_bytes = base64.b64decode(match.group(2), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("The campaign image data is invalid. Regenerate the image and try again.") from exc
    if not image_bytes or len(image_bytes) > MAX_IMAGE_BYTES:
        raise ValueError("The campaign image is empty or exceeds the 20 MB video-rendering limit.")
    ext = "jpg" if match.group(1).lower() in {"jpeg", "jpg"} else match.group(1).lower()
    return image_bytes, ext


def _filter_path(path: Path) -> str:
    return path.resolve().as_posix().replace(":", r"\:").replace("'", r"\'")


def _find_font() -> str | None:
    configured = os.environ.get("FFMPEG_FONT_FILE")
    candidates = [
        Path(configured) if configured else None,
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("C:/Windows/Fonts/arialbd.ttf"),
        Path("C:/Windows/Fonts/seguisb.ttf"),
    ]
    for candidate in candidates:
        if candidate and candidate.is_file():
            return _filter_path(candidate)
    return None


def _caption_beats(caption: str, count: int) -> list[str]:
    prose = re.sub(r"\s+", " ", html.unescape(caption or "")).strip()
    prose = re.sub(r"(?:\s*#[\w]+)+\s*$", "", prose).strip()
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", prose) if part.strip()]
    words = prose.split()
    if not sentences:
        sentences = ["A thoughtful formula. Everyday confidence. A better routine."]
    # Keep complete thoughts together and distribute them evenly across the edit.
    groups: list[list[str]] = [[] for _ in range(min(count, len(sentences)))]
    for index, sentence in enumerate(sentences):
        groups[min(index * len(groups) // len(sentences), len(groups) - 1)].append(sentence)
    beats = [" ".join(group) for group in groups if group]
    if len(beats) < count:
        chunks = textwrap.wrap(" ".join(words), width=max(28, len(prose) // count), break_long_words=False)
        beats = chunks[:count] or beats
    return beats[:count]


def _drawtext(
    font_option: str,
    text_path: Path,
    *,
    fontsize: int,
    y: str,
    start: float,
    end: float,
    box: bool = True,
) -> str:
    box_options = ":box=1:boxcolor=0x08111F@0.70:boxborderw=28" if box else ""
    fade = (
        f"if(lt(t,{start}),0,if(lt(t,{start + 0.45}),(t-{start})/0.45,"
        f"if(lt(t,{end - 0.45}),1,({end}-t)/0.45)))"
    )
    return (
        "drawtext="
        f"{font_option}textfile='{_filter_path(text_path)}':"
        f"fontcolor=white:fontsize={fontsize}:"
        "x=(w-text_w)/2:"
        f"y={y}:"
        "shadowcolor=black@0.7:shadowx=2:shadowy=3"
        f"{box_options}:alpha='{fade}':enable='between(t,{start},{end})'"
    )


def generate_campaign_promo_video(
    image_data_url: str,
    product_name: str,
    caption: str,
    output_path: Path,
    video_format: str = "short",
    campaign_images: list[str] | None = None,
    call_to_action: str | None = None,
    variation_seed: int = 0,
    progress_callback: Callable[[int], None] | None = None,
    headline_override: str | None = None,
    brand_label: str | None = None,
    closing_text: str | None = None,
    repeat_single_image_shots: bool = False,
) -> Path:
    """Render a short vertical social cut or a 60-second landscape brand film."""
    if video_format not in FORMATS:
        raise ValueError("Choose vertical, square, or landscape video format.")
    ffmpeg = shutil.which(os.environ.get("FFMPEG_BINARY", "ffmpeg"))
    if not ffmpeg:
        raise RuntimeError("FFmpeg is not installed on the backend. Add it to the deployed image and restart the service.")

    spec = FORMATS[video_format]
    duration = spec["duration"]
    width, height = spec["width"], spec["height"]
    shot_count = spec["shots"]
    image_urls = [image_data_url]
    for candidate in campaign_images or []:
        if candidate and candidate not in image_urls and len(image_urls) < shot_count:
            image_urls.append(candidate)
    # A finished cut can start as soon as its own still exists. Use other ready
    # campaign images when available, without waiting for every image job to finish.
    if not repeat_single_image_shots:
        shot_count = min(shot_count, len(image_urls))
    images: list[tuple[bytes, str]] = [_decode_image_data_url(url) for url in image_urls]
    while len(images) < shot_count:
        images.append(images[len(images) % len(image_urls)])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="isolate-video-") as temp_name:
        temp_dir = Path(temp_name)
        image_paths: list[Path] = []
        for index, (image_bytes, ext) in enumerate(images):
            image_path = temp_dir / f"campaign-image-{index}.{ext}"
            image_path.write_bytes(image_bytes)
            image_paths.append(image_path)

        headline = re.sub(r"\s+", " ", html.unescape(headline_override or product_name or "Introducing our product")).strip()[:72]
        brand_path = temp_dir / "brand.txt"
        brand_path.write_text(re.sub(r"\s+", " ", html.unescape(brand_label or product_name or headline)).strip().upper()[:32], encoding="utf-8")
        title_path = temp_dir / "title.txt"
        compact_layout = video_format != "long"
        title_path.write_text(textwrap.fill(headline, width=18 if video_format == "short" else 24 if video_format == "square" else 34, break_long_words=False), encoding="utf-8")
        cta_path = temp_dir / "cta.txt"
        cta_text = re.sub(r"\s+", " ", html.unescape(closing_text or call_to_action or f"Explore {headline}")).strip()[:48]
        cta_path.write_text(cta_text.upper(), encoding="utf-8")

        beat_count = 4 if video_format != "long" else 7
        beats = _caption_beats(caption, beat_count)
        beat_paths: list[Path] = []
        for index, beat in enumerate(beats):
            wrapped = textwrap.fill(beat, width=22 if video_format == "short" else 30 if video_format == "square" else 48, break_long_words=False)
            beat_path = temp_dir / f"caption-{index}.txt"
            beat_path.write_text(wrapped[:360], encoding="utf-8")
            beat_paths.append(beat_path)

        font_path = _find_font()
        font_option = f"fontfile='{font_path}':" if font_path else "font='DejaVu Sans':"
        segment_duration = duration / shot_count
        filter_parts: list[str] = []
        input_args: list[str] = []
        for index in range(shot_count):
            input_args += ["-loop", "1", "-framerate", str(VIDEO_FPS), "-t", f"{segment_duration:.3f}", "-i", str(image_paths[index])]
            # Each still gets an independent camera path, for an edited montage rather than one static pan.
            zoom_rate = 0.00045 if compact_layout else 0.00020
            phase = ((variation_seed % 997) / 997) * math.tau + index * 1.7
            drift = 0.025 if (index + variation_seed) % 2 == 0 else -0.025
            chain = (
                f"[{index}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},"
                f"zoompan=z='min(zoom+{zoom_rate},1.12)':"
                f"x='iw/2-(iw/zoom/2)+sin(on/260+{phase:.4f})*iw*{drift}':"
                f"y='ih/2-(ih/zoom/2)+cos(on/340+{phase:.4f})*ih*0.018':"
                f"d=1:s={width}x{height}:fps={VIDEO_FPS},"
                f"trim=duration={segment_duration:.3f},setpts=PTS-STARTPTS,setsar=1"
                f"[shot{index}]"
            )
            filter_parts.append(chain)

        concat_inputs = "".join(f"[shot{i}]" for i in range(shot_count))
        filter_parts.append(f"{concat_inputs}concat=n={shot_count}:v=1:a=0,format=yuv420p[base]")
        overlays = [
            # Brand slug, restrained accent rule and opening title.
            "drawbox=x=iw*0.07:y=ih*0.075:w=iw*0.86:h=ih*0.0018:color=0x6EE7D2@0.95:t=fill",
            f"drawtext={font_option}textfile='{_filter_path(brand_path)}':fontcolor=white@0.88:fontsize={30 if video_format == 'short' else 26 if video_format == 'square' else 24}:x=w*0.08:y=h*0.095:shadowcolor=black@0.65:shadowx=1:shadowy=2",
            _drawtext(font_option, title_path, fontsize=78 if video_format == "short" else 68 if video_format == "square" else 64, y="h*0.19" if compact_layout else "h*0.20", start=0.8, end=5.8),
        ]
        caption_start = 4.5
        caption_end = duration - 4.0
        beat_duration = (caption_end - caption_start) / max(1, len(beat_paths))
        caption_y = "h*0.69" if compact_layout else "h*0.70"
        caption_size = 48 if video_format == "short" else 42 if video_format == "square" else 38
        for index, beat_path in enumerate(beat_paths):
            start = caption_start + index * beat_duration
            end = start + beat_duration + 0.12
            overlays.append(_drawtext(font_option, beat_path, fontsize=caption_size, y=caption_y, start=round(start, 3), end=round(end, 3)))
        overlays.append(_drawtext(font_option, cta_path, fontsize=34 if video_format == "short" else 30 if video_format == "square" else 28, y="h*0.86", start=duration - 4.0, end=duration - 0.3, box=False))
        filter_parts.append("[base]" + ",".join(overlays) + "[vout]")

        # A quiet, original ambient bed plus soft synthesized transition sweeps
        # gives the campaign cut a finished sound without licensed audio assets.
        music_input = shot_count
        sweep_input = shot_count + 1
        filter_parts.append(
            f"[{music_input}:a]afade=t=in:st=0:d=1.2,afade=t=out:st={max(0, duration - 2):.3f}:d=2,volume=0.65[music]"
        )
        filter_parts.append(
            f"[{sweep_input}:a]highpass=f=500,lowpass=f=6500,"
            f"volume='0.28*exp(-pow((mod(t,{segment_duration:.4f})-0.24)/0.20,2))':eval=frame[sweeps]"
        )
        filter_parts.append(f"[music][sweeps]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.90[aout]")

        command = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-y",
            *input_args,
            "-f", "lavfi", "-i", f"aevalsrc=0.035*sin(2*PI*110*t)+0.022*sin(2*PI*164.81*t)+0.014*sin(2*PI*220*t):s=48000:d={duration}",
            "-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=0.08:sample_rate=48000:duration={duration}",
            "-filter_complex", ";".join(filter_parts),
            "-map", "[vout]", "-map", "[aout]", "-t", str(duration),
            "-r", str(VIDEO_FPS), "-c:v", "libx264", "-preset", "fast", "-c:a", "aac", "-b:a", "128k",
            "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(output_path),
        ]
        stderr_file = tempfile.TemporaryFile(mode="w+t", encoding="utf-8")
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=stderr_file, text=True, bufsize=1)
        try:
            if process.stdout:
                for line in process.stdout:
                    key, _, value = line.strip().partition("=")
                    if key == "out_time_ms" and progress_callback:
                        # FFmpeg reports out_time_ms in microseconds.
                        # It can emit N/A while initializing a still-image input.
                        # That is not a render failure; wait for its next numeric update.
                        try:
                            elapsed_us = int(value)
                        except (TypeError, ValueError):
                            continue
                        percent = max(0, min(99, round((elapsed_us / 1_000_000 / duration) * 100)))
                        progress_callback(percent)
                    elif key == "progress" and value == "end" and progress_callback:
                        progress_callback(99)
            return_code = process.wait(timeout=600)
        except Exception:
            process.kill()
            process.wait()
            raise
        stderr_file.seek(0)
        error_text = stderr_file.read()
        stderr_file.close()
        if return_code != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
            output_path.unlink(missing_ok=True)
            message = (error_text or "FFmpeg did not create an MP4.").strip()[-1600:]
            raise RuntimeError(f"Video rendering failed: {message}")
        if progress_callback:
            progress_callback(100)

    return output_path
