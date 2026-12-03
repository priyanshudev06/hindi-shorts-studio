import os
import subprocess
import tempfile
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw


WIDTH = 720
HEIGHT = 1280
SCENE_SECONDS = 4
BACKGROUND_TOP = (40, 22, 92)
BACKGROUND_BOTTOM = (14, 33, 64)


def _font_path() -> Path:
    configured = os.environ.get("HINDI_FONT_PATH")
    candidates = [Path(configured)] if configured else []
    candidates.extend(
        [
            Path(r"C:\Windows\Fonts\Nirmala.ttc"),
            Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansDevanagariUI-Regular.ttf"),
        ]
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise RuntimeError(
        "Install a Devanagari font or set HINDI_FONT_PATH (for example, Windows Nirmala UI)."
    )


def _make_background(output: Path) -> None:
    image = Image.new("RGB", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(image)
    for y in range(HEIGHT):
        ratio = y / (HEIGHT - 1)
        color = tuple(
            int(BACKGROUND_TOP[channel] * (1 - ratio) + BACKGROUND_BOTTOM[channel] * ratio)
            for channel in range(3)
        )
        draw.line((0, y, WIDTH, y), fill=color)
    draw.ellipse((545, -90, 810, 175), fill=(84, 55, 152))
    draw.ellipse((-130, 945, 120, 1195), fill=(36, 76, 118))
    draw.rounded_rectangle((40, 42, WIDTH - 40, 94), radius=24, fill=(255, 197, 72))
    draw.rounded_rectangle((48, 290, WIDTH - 48, 520), radius=28, fill=(54, 43, 107))
    draw.rounded_rectangle((36, 560, WIDTH - 36, 1070), radius=36, fill=(255, 255, 255))
    image.save(output, format="PNG")


def _write_text(path: Path, text: str, width: int) -> None:
    lines = []
    for paragraph in text.splitlines() or [""]:
        lines.extend(textwrap.wrap(paragraph, width=width, break_long_words=True) or [""])
    path.write_text("\n".join(lines), encoding="utf-8")


def _filter_path(path: Path) -> str:
    value = path.resolve().as_posix().replace(":", r"\:")
    return "'" + value.replace("'", r"\'") + "'"


def _draw_text_filter(
    font: Path,
    text_file: Path,
    size: int,
    color: str,
    y: int,
    start: int,
    end: int,
    line_spacing: int = 8,
) -> str:
    return (
        f"drawtext=fontfile={_filter_path(font)}:textfile={_filter_path(text_file)}:"
        f"fontcolor={color}:fontsize={size}:x=(w-text_w)/2:y={y}:"
        f"line_spacing={line_spacing}:text_shaping=1:expansion=none:"
        f"enable='between(t,{start},{end})'"
    )


def render_video(
    draft_id: str,
    title: str,
    scenes: list[dict[str, str]],
    audio_path: str | None = None,
    audio_mode: str = "music",
) -> Path:
    if not scenes:
        raise ValueError("At least one scene is required to render a video.")
    if audio_mode not in ("music", "voiceover"):
        raise ValueError("audio_mode must be music or voiceover.")

    import imageio_ffmpeg

    font_path = _font_path()
    output_dir = Path(os.environ.get("VIDEO_OUTPUT_DIR", "data/videos"))
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{draft_id}.mp4"
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    duration = SCENE_SECONDS * len(scenes)

    with tempfile.TemporaryDirectory(prefix=f"render-{draft_id}-", dir=output_dir) as work_dir:
        work = Path(work_dir)
        image_paths = []
        scene_filters = []
        for index, scene in enumerate(scenes):
            image_path = work / f"scene-{index:02}.png"
            _make_background(image_path)
            image_paths.append(image_path)

            title_file = work / f"title-{index:02}.txt"
            visual_file = work / f"visual-{index:02}.txt"
            dialogue_file = work / f"dialogue-{index:02}.txt"
            footer_file = work / f"footer-{index:02}.txt"
            _write_text(title_file, title, 30)
            _write_text(visual_file, scene["visual"], 34)
            _write_text(dialogue_file, scene["dialogue"], 24)
            footer_file.write_text(
                f"SCENE {index + 1} / {len(scenes)}  •  HINDI COMEDY",
                encoding="utf-8",
            )
            scene_filters.append(
                ",".join(
                [
                    _draw_text_filter(font_path, title_file, 34, "white", 135, 0, SCENE_SECONDS),
                    _draw_text_filter(font_path, visual_file, 30, "0xE2DAFF", 330, 0, SCENE_SECONDS),
                    _draw_text_filter(font_path, dialogue_file, 43, "0x231D44", 620, 0, SCENE_SECONDS, 10),
                    _draw_text_filter(font_path, footer_file, 20, "0xD2CCEB", 1140, 0, SCENE_SECONDS),
                ]
                )
            )

        command = [ffmpeg_exe, "-y"]
        for image_path in image_paths:
            command.extend(["-loop", "1", "-framerate", "30", "-i", str(image_path)])
        if audio_path:
            if audio_mode == "music":
                command.extend(["-stream_loop", "-1"])
            command.extend(["-i", audio_path])
        filter_parts = []
        for index, scene_filter in enumerate(scene_filters):
            filter_parts.append(
                f"[{index}:v]{scene_filter},trim=duration={SCENE_SECONDS},"
                f"setpts=PTS-STARTPTS,format=yuv420p[v{index}]"
            )
        concat_inputs = "".join(f"[v{index}]" for index in range(len(scenes)))
        filter_parts.append(f"{concat_inputs}concat=n={len(scenes)}:v=1:a=0[outv]")
        command.extend(
            [
                "-filter_complex",
                ";".join(filter_parts),
                "-map",
                "[outv]",
                "-r",
                "30",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "24",
                "-movflags",
                "+faststart",
                "-t",
                str(duration),
            ]
        )
        if audio_path:
            command.extend(["-map", f"{len(scenes)}:a:0"])
            if audio_mode == "music":
                command.extend(["-af", "volume=0.18"])
            else:
                command.extend(["-af", f"apad,atrim=duration={duration}"])
            command.extend(["-c:a", "aac", "-b:a", "128k"])
        else:
            command.append("-an")
        command.append(str(output_path))

        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=180, check=False)
        except subprocess.TimeoutExpired as error:
            raise RuntimeError("FFmpeg video rendering timed out.") from error
        if result.returncode != 0:
            raise RuntimeError(f"FFmpeg render failed: {result.stderr[-2000:]}")
        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise RuntimeError("FFmpeg did not create a video file.")
    return output_path
