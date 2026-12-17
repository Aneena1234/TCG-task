"""One-command local demo: generates a sample 9:16 captioned video.

No API keys. No .env. No lip-sync. No publishing.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import textwrap
import wave
from pathlib import Path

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
    ps1.write_text(
        "\n".join(
            [
                "Add-Type -AssemblyName System.Speech",
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
                f"$s.SetOutputToWaveFile('{str(wav_path).replace("'", "''")}', $null)",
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
    if r.returncode != 0 or not wav_path.exists() or wav_path.stat().st_size == 0:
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
    # Max 2 lines per cue, ~4 words per line for readability.
    chunks = []
    i = 0
    while i < len(words):
        line1 = " ".join(words[i : i + 4])
        i += 4
        line2 = ""
        if i < len(words):
            line2 = " ".join(words[i : i + 4])
            i += 4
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


def wrap_title(title: str, width: int = 28) -> str:
    return "\n".join(textwrap.wrap(title, width=width)) or title


def build_video(ffmpeg: str, image: Path, audio: Path, srt: Path, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    srt_f = ff_filter_path(srt)

    title_wrapped = wrap_title(SAMPLE_STORY["title"], width=28)
    title_lines = title_wrapped.splitlines() or [SAMPLE_STORY["title"]]
    title_file = TMP_DIR / "title.txt"
    title_file.write_text(title_wrapped, encoding="utf-8")
    title_f = ff_filter_path(title_file)

    source = SAMPLE_STORY["source"].replace(":", "\\:").replace("'", "\\'")
    title_fontsize = 56
    title_line_spacing = 12
    title_y = 90
    # Place source on its own line below the wrapped title block (no overlap).
    source_y = title_y + (len(title_lines) * title_fontsize) + ((len(title_lines) - 1) * title_line_spacing) + 28

    # Presenter image is already 1080x1920; keep it as-is (no crop/zoom/stretch).
    vf = (
        "drawbox=x=0:y=0:w=1080:h=420:color=black@0.35:t=fill,"
        f"drawtext=textfile='{title_f}':fontcolor=white:fontsize={title_fontsize}:"
        f"line_spacing={title_line_spacing}:x=(w-text_w)/2:y={title_y},"
        f"drawtext=text='Source\\: {source}':fontcolor=white:fontsize=34:"
        f"x=(w-text_w)/2:y={source_y},"
        f"subtitles='{srt_f}':force_style='FontName=Arial,FontSize=60,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=0,"
        "MarginV=180,Alignment=2'"
    )
    cmd = [
        ffmpeg,
        "-y",
        "-loop",
        "1",
        "-i",
        str(image),
        "-i",
        str(audio),
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-tune",
        "stillimage",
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
        # Retry without title/source drawtext (font/path issues) but keep captions and layout.
        vf_simple = (
            f"subtitles='{srt_f}':force_style='FontName=Arial,FontSize=60,"
            "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=3,Shadow=0,"
            "MarginV=180,Alignment=2'"
        )
        cmd[cmd.index("-vf") + 1] = vf_simple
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

    text = SAMPLE_STORY["script"]
    make_voice(text, audio)
    duration = wav_duration(audio)
    make_srt(text, duration, srt)
    build_video(ffmpeg, ASSETS_IMAGE, audio, srt, OUTPUT)

    # Clean temp files.
    shutil.rmtree(TMP_DIR, ignore_errors=True)

    print("Demo video created.")
    print(f"Output: {OUTPUT}")
    print(f"Story: {SAMPLE_STORY['title']}")
    print(f"Source: {SAMPLE_STORY['source']} ({SAMPLE_STORY['url']})")
    print("Note: This is a local demo only. No lip-sync and no publishing were performed.")


if __name__ == "__main__":
    main()
