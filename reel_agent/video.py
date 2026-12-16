"""Turn scene frames + narration into one vertical MP4 using ffmpeg."""
import os
import subprocess
from pathlib import Path

FPS = 30
# Size the frame is enlarged to before the slow zoom. Smaller = less memory (used on small servers).
UPSCALE = os.getenv("UPSCALE", "2160:3840")


def run(cmd: list):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("ffmpeg failed:\n" + " ".join(cmd) + "\n" + p.stderr[-1500:])


def scene_clip(frame: Path, audio: Path | None, dur: float, out: Path, zoom_in: bool):
    n = max(1, round(dur * FPS))
    z = f"1+0.06*on/{n}" if zoom_in else f"1.06-0.06*on/{n}"
    vf = (
        f"scale={UPSCALE}:flags=lanczos,"
        f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:s=1080x1920:fps={FPS},"
        "format=yuv420p"
    )
    cmd = ["ffmpeg", "-y", "-i", str(frame)]
    if audio:
        cmd += ["-i", str(audio), "-af", "aresample=44100,apad"]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    cmd += [
        "-vf", vf, "-map", "0:v", "-map", "1:a", "-t", f"{dur:.3f}", "-r", str(FPS),
        "-threads", "2", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
        str(out),
    ]
    run(cmd)


def build(clips: list, out_mp4: Path, workdir: Path, music: Path | None = None):
    """clips = [(frame, audio_or_None, duration)]. Writes out_mp4."""
    workdir.mkdir(parents=True, exist_ok=True)
    parts = []
    for i, (frame, audio, dur) in enumerate(clips):
        part = workdir / f"part_{i:02d}.mp4"
        scene_clip(frame, audio, dur, part, zoom_in=(i % 2 == 0))
        parts.append(part)

    listfile = workdir / "parts.txt"
    listfile.write_text("".join(f"file '{p.resolve()}'\n" for p in parts))
    joined = workdir / "joined.mp4" if music else out_mp4
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listfile), "-c", "copy",
         "-movflags", "+faststart", str(joined)])

    if music:
        # music at low volume under the voice; amix halves levels so volume=2 restores the voice
        run([
            "ffmpeg", "-y", "-i", str(joined), "-stream_loop", "-1", "-i", str(music),
            "-filter_complex",
            "[1:a]volume=0.12[m];[0:a][m]amix=inputs=2:duration=first:dropout_transition=0,volume=2[a]",
            "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", str(out_mp4),
        ])
    return out_mp4
