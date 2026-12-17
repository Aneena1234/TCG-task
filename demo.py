"""One-command local demo: generates a sample 9:16 captioned video.

No API keys. No .env. No lip-sync. No publishing.
Includes simple mouth animation driven by audio volume (not lip-sync).
"""
from __future__ import annotations

import math
import shutil
import struct
import subprocess
import sys
import textwrap
import wave
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output" / "demo_reel.mp4"
ASSETS_IMAGE = ROOT / "assets" / "presenter.jpg"
TMP_DIR = ROOT / "output" / ".demo_tmp"

# Bundled sample news story (for demonstration only; not live news).
SAMPLE_STORY = {
    "title": "AI Helps Geoscientists Screen Seismic Data for Energy Exploration",
    "source": "Demo Energy Brief (sample)",
    "url": "https://example.com/demo-ai-energy-exploration",
    "script": (
        "Artificial intelligence is helping energy teams scan seismic data faster. "
        "Machine learning models compare new subsurface images with historical drilling records. "
        "This helps geoscientists identify structures that may indicate oil, gas, or geothermal reservoirs. "
        "Engineers still review the results before making drilling decisions. "
        "The goal is safer, faster, and more consistent exploration."
    ),
}


def find_ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    # Fallback: look for bundled imageio-ffmpeg binary in local venv.
    candidates = list((ROOT / ".venv").glob("**/imageio_ffmpeg/binaries/ffmpeg*"))
    if candidates:
        return str(candidates[0])
    raise SystemExit(
        "FFmpeg not found. Install FFmpeg or install dependencies with: "
        "pip install -r requirements.txt"
    )


def make_voice(text: str, wav_path: Path) -> None:
    """Generate narration using Windows built-in SAPI voice (free, no key)."""
    wav_path.parent.mkdir(parents=True, exist_ok=True)
    ps1 = wav_path.with_suffix(".ps1")
    # Escape single quotes for PowerShell single-quoted string.
    safe = text.replace("'", "''")
    wav_ps = str(wav_path).replace("'", "''")
    ps1.write_text(
        "\n".join(
            [
                "Add-Type -AssemblyName System.Speech",
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
                f"$s.SetOutputToWaveFile('{wav_ps}')",
                f"$s.Speak('{safe}')",
                "$s.Dispose()",
            ]
        ),
        encoding="utf-8",
    )
    cmd = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(ps1),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    try:
        ps1.unlink(missing_ok=True)
    except Exception:
        pass
    if r.returncode != 0 or not wav_path.exists() or wav_path.stat().st_size < 1000:
        # Fallback: silent WAV so the demo still produces a video.
        make_silent_wav(wav_path, seconds=20)


def make_silent_wav(path: Path, seconds: int = 20, rate: int = 22050) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = rate * seconds
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * n)


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wf:
        return wf.getnframes() / float(wf.getframerate())


def make_srt(text: str, duration: float, srt_path: Path) -> None:
    words = text.split()
    # Max 2 lines per cue, short lines to stay inside frame.
    chunks = []
    i = 0
    while i < len(words):
        line1 = " ".join(words[i : i + 3])
        i += 3
        line2 = ""
        # Add a short second line only when it fits the same caption.
        if i < len(words) and len(words[i : i + 3]) <= 3:
            line2 = " ".join(words[i : i + 3])
            i += 3
        chunk = line1 if not line2 else f"{line1}\n{line2}"
        chunks.append(chunk)
    if not chunks:
        chunks = [text]
    # Leave a small tail margin.
    total = max(1.0, duration - 0.3)
    step = total / len(chunks)
    lines = []
    for idx, chunk in enumerate(chunks):
        start = idx * step
        end = min(duration, (idx + 1) * step - 0.05)
        lines.append(str(idx + 1))
        lines.append(f"{fmt_ts(start)} --> {fmt_ts(end)}")
        lines.append(chunk)
        lines.append("")
    srt_path.write_text("\n".join(lines), encoding="utf-8")


def fmt_ts(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def ff_filter_path(path: Path) -> str:
    # Escape for ffmpeg filter arguments on Windows.
    p = str(path.resolve()).replace("\\", "/")
    if len(p) >= 2 and p[1] == ":":
        p = p[0] + "\\:" + p[2:]
    return p.replace("'", "\\'")


def wrap_title(title: str, width: int = 26, max_lines: int = 2) -> str:
    lines = textwrap.wrap(title, width=width) or [title]
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        # Trim last line to leave room for ellipsis if we had to cut.
        last = lines[-1].rstrip()
        if len(last) > 3:
            last = last[: max(0, width - 1)].rstrip() + "…"
        lines[-1] = last
    return "\n".join(lines)


def read_audio_levels(wav_path: Path, fps: int = 25) -> list[float]:
    """Return per-frame normalized RMS levels (0..1) for simple mouth animation."""
    with wave.open(str(wav_path), "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        rate = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if sampwidth == 2:
        fmt = "<" + "h" * (len(raw) // 2)
        samples = struct.unpack(fmt, raw)
        max_amp = 32768.0
    elif sampwidth == 1:
        samples = [b - 128 for b in raw]
        max_amp = 128.0
    else:
        # Unsupported width: return silence.
        total = max(1, int(math.ceil((n_frames / rate) * fps)))
        return [0.0] * total

    if n_channels > 1:
        samples = samples[::n_channels]

    frame_count = max(1, int(math.ceil((len(samples) / rate) * fps)))
    samples_per_frame = max(1, int(rate / fps))
    levels: list[float] = []
    for i in range(frame_count):
        start = i * samples_per_frame
        end = min(len(samples), start + samples_per_frame)
        if start >= end:
            levels.append(0.0)
            continue
        chunk = samples[start:end]
        # RMS
        ssum = 0.0
        for v in chunk:
            fv = v / max_amp
            ssum += fv * fv
        rms = math.sqrt(ssum / len(chunk))
        levels.append(rms)

    # Normalize and smooth
    peak = max(levels) if levels else 1.0
    if peak <= 1e-6:
        return [0.0] * len(levels)
    norm = [min(1.0, v / peak) for v in levels]
    # simple smoothing
    smooth: list[float] = []
    prev = 0.0
    for v in norm:
        prev = (prev * 0.6) + (v * 0.4)
        smooth.append(prev)
    return smooth


def make_mouth_overlay_video(ffmpeg: str, wav_path: Path, out_path: Path, fps: int = 25) -> None:
    """Create a transparent RGBA overlay video with simple mouth movement.

    This is simple mouth animation (volume-driven), not phoneme lip-sync.
    """
    levels = read_audio_levels(wav_path, fps=fps)
    duration = wav_duration(wav_path)
    frame_count = max(1, int(math.ceil(duration * fps)))

    # Pad/trim levels to frame_count
    if len(levels) < frame_count:
        levels = levels + [0.0] * (frame_count - len(levels))
    else:
        levels = levels[:frame_count]

    # Mouth position tuned for a centered portrait (1080x1920).
    # Kept subtle and placed in lower face area; transparent elsewhere so it never covers full face.
    mouth_cx = 540
    mouth_cy = 1045
    min_w, max_w = 54, 74
    min_h, max_h = 3, 16

    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgba",
        "-s",
        "1080x1920",
        "-r",
        str(fps),
        "-i",
        "-",
        "-an",
        "-c:v",
        "png",
        str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for level in levels:
            # Silence threshold -> mouth closed.
            if level < 0.08:
                open_amt = 0.0
            else:
                # Shape the response for subtle/natural motion.
                open_amt = min(1.0, (level - 0.08) / 0.55)
                open_amt = open_amt ** 0.7
            w = min_w + (max_w - min_w) * open_amt
            h = min_h + (max_h - min_h) * open_amt

            img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            # Dark inner mouth
            x0 = mouth_cx - w / 2
            y0 = mouth_cy - h / 2
            x1 = mouth_cx + w / 2
            y1 = mouth_cy + h / 2
            draw.ellipse([x0, y0, x1, y1], fill=(60, 20, 20, int(170 * open_amt) if open_amt > 0 else 0))
            # Soft upper/lower lip line for subtle definition
            line_alpha = 90 if open_amt < 0.2 else 130
            draw.line([(mouth_cx - w/2 - 2, mouth_cy), (mouth_cx + w/2 + 2, mouth_cy)], fill=(70, 30, 30, line_alpha), width=2)
            proc.stdin.write(img.tobytes())
        proc.stdin.close()
        _, err = proc.communicate(timeout=120)
        if proc.returncode != 0:
            raise RuntimeError(err.decode("utf-8", errors="replace")[-1000:])
    finally:
        if proc.poll() is None:
            proc.kill()


def build_video(ffmpeg: str, image: Path, audio: Path, srt: Path, mouth: Path, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    srt_f = ff_filter_path(srt)

    # Headline: max 2 lines, wrapped with side margins.
    title_wrapped = wrap_title(SAMPLE_STORY["title"], width=26, max_lines=2)
    title_lines = title_wrapped.splitlines() or [SAMPLE_STORY["title"]]
    title_file = TMP_DIR / "title.txt"
    title_file.write_text(title_wrapped, encoding="utf-8")
    title_f = ff_filter_path(title_file)

    source = SAMPLE_STORY["source"].replace(":", "\\:").replace("'", "\\'")
    title_font = 55
    title_line_spacing = 10
    title_y = 72
    source_font = 28
    # Source sits just below the headline block.
    source_y = title_y + (len(title_lines) * title_font) + ((max(0, len(title_lines) - 1)) * title_line_spacing) + 18
    banner_h = source_y + source_font + 36

    # Presenter image is already 1080x1920; use as-is (no crop/zoom/stretch).
    # Mouth overlay is pre-rendered (simple volume-driven animation, not lip-sync).
    vf = (
        "[0:v]setsar=1[base];"
        "[1:v]format=rgba,colorchannelmixer=aa=0.85[mouth];"
        "[base][mouth]overlay=0:0:format=auto,"
        f"drawbox=x=0:y=0:w=1080:h={int(banner_h)}:color=black@0.45:t=fill,"
        f"drawtext=textfile='{title_f}':fontcolor=white:fontsize={title_font}:line_spacing={title_line_spacing}:"
        f"x=(w-text_w)/2:y={title_y},"
        f"drawtext=text='Source\\: {source}':fontcolor=white@0.95:fontsize={source_font}:"
        f"x=(w-text_w)/2:y={source_y},"
        # Captions: small, max 2 short lines, bottom strip, never cover face.
        f"subtitles='{srt_f}':force_style='FontName=Arial,FontSize=45,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=3,"
        "BackColour=&H80000000,Outline=1,Shadow=0,"
        "MarginL=100,MarginR=100,MarginV=140,Alignment=2,WrapStyle=2'[v]"
    )

    cmd = [
        ffmpeg,
        "-y",
        "-loop",
        "1",
        "-i",
        str(image),
        "-i",
        str(mouth),
        "-i",
        str(audio),
        "-filter_complex",
        vf,
        "-map",
        "[v]",
        "-map",
        "2:a",
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-pix_fmt",
        "yuv420p",
        "-shortest",
        "-movflags",
        "+faststart",
        str(out),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        # Fallback: no mouth overlay, keep layout/captions.
        vf_simple = (
            "[0:v]setsar=1,"
            f"drawbox=x=0:y=0:w=1080:h={int(banner_h)}:color=black@0.45:t=fill,"
            f"drawtext=textfile='{title_f}':fontcolor=white:fontsize={title_font}:line_spacing={title_line_spacing}:"
            f"x=(w-text_w)/2:y={title_y},"
            f"drawtext=text='Source\\: {source}':fontcolor=white@0.95:fontsize={source_font}:"
            f"x=(w-text_w)/2:y={source_y},"
            f"subtitles='{srt_f}':force_style='FontName=Arial,FontSize=45,"
            "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=3,"
            "BackColour=&H80000000,Outline=1,Shadow=0,"
            "MarginL=100,MarginR=100,MarginV=140,Alignment=2,WrapStyle=2'[v]"
        )
        cmd = [
            ffmpeg, "-y", "-loop", "1", "-i", str(image), "-i", str(audio),
            "-filter_complex", vf_simple, "-map", "[v]", "-map", "1:a",
            "-c:v", "libx264", "-c:a", "aac", "-b:a", "192k",
            "-pix_fmt", "yuv420p", "-shortest", "-movflags", "+faststart", str(out),
        ]
        r2 = subprocess.run(cmd, capture_output=True, text=True)
        if r2.returncode != 0:
            sys.stderr.write((r2.stderr or r.stderr)[-2000:] + "\n")
            raise SystemExit("FFmpeg failed to create the demo video.")


def main() -> None:
    if not ASSETS_IMAGE.exists():
        raise SystemExit(f"Missing bundled image: {ASSETS_IMAGE}")

    ffmpeg = find_ffmpeg()
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    audio = TMP_DIR / "demo_voice.wav"
    srt = TMP_DIR / "demo_captions.srt"
    mouth = TMP_DIR / "mouth_overlay.mov"

    text = SAMPLE_STORY["script"]
    make_voice(text, audio)
    duration = wav_duration(audio)
    make_srt(text, duration, srt)
    make_mouth_overlay_video(ffmpeg, audio, mouth, fps=25)
    build_video(ffmpeg, ASSETS_IMAGE, audio, srt, mouth, OUTPUT)

    # Clean temp files.
    shutil.rmtree(TMP_DIR, ignore_errors=True)

    print("Demo video created.")
    print(f"Output: {OUTPUT}")
    print(f"Story: {SAMPLE_STORY['title']}")
    print(f"Source: {SAMPLE_STORY['source']} ({SAMPLE_STORY['url']})")
    print("Note: This is a local demo only. Simple mouth animation (volume-driven) was used, not lip-sync. No publishing was performed.")


if __name__ == "__main__":
    main()
