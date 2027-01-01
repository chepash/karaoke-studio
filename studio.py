import argparse
import base64
import csv
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from media import review_ranges, slideshow
from model_paths import MODELS
from timing import load, vocalises

ROOT = Path(__file__).resolve().parent
parser = argparse.ArgumentParser()
parser.add_argument(
    "action",
    choices=[
        "start",
        "init",
        "separate",
        "draft",
        "align",
        "markers",
        "choir",
        "mix",
        "preview",
        "check",
        "review",
        "cover",
        "render",
    ],
)
parser.add_argument("id")
parser.add_argument("video", nargs="?", type=Path)
parser.add_argument("--title", help="Track name for the numbered result folder at init")
parser.add_argument("--at", type=float, default=0)
parser.add_argument("--seconds", type=float)
parser.add_argument("--language", default="en")
parser.add_argument("--with-choir", action="store_true")
parser.add_argument("--version", type=int, default=1, help="Render number for cover")
parser.add_argument(
    "--images", nargs="+", type=Path, help="Ordered backgrounds for audio input"
)
parser.add_argument(
    "--fade", type=float, default=0.6, help="Seconds per fade to/from black"
)
args = parser.parse_args()
if args.seconds is None:
    args.seconds = 5 if args.action == "review" else 15
if args.images and args.action not in ("init", "start"):
    parser.error("--images is only valid for init/start")
images = [image.resolve() for image in args.images or []]
if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", args.id):
    parser.error("Use a short project slug")
video = args.video.resolve() if args.video else None
os.chdir(ROOT)
projects = ROOT / "Projects"
results = ROOT / "Result"
matches = []
for manifest in projects.glob("*/sources.json"):
    meta = json.loads(manifest.read_text(encoding="utf-8-sig"))
    if args.id.casefold() in {
        str(meta.get("id", "")).casefold(),
        manifest.parent.name.partition(" - ")[0],
    }:
        matches.append((manifest.parent, meta))
if len(matches) > 1:
    parser.error("Ambiguous project ID")
if matches:
    p, meta = matches[0]
    args.id = meta["id"]
    out = results / p.name
    if "studio" not in meta:
        parser.error(f"Use the original rendering script in {p}")
else:
    if args.action not in ("init", "start"):
        parser.error("Unknown project. Use init first.")
    if args.id.isdecimal():
        parser.error("Numeric IDs are reserved for numbered folders.")
    title = args.title or re.sub(r"[-_]+", " ", args.id)
    if not title.strip(" .") or re.search(r'[<>:"/\\|?*\x00-\x1f]', title):
        parser.error("Invalid track title")
    numbers = [
        int(m[1])
        for base in (projects, results)
        for item in base.glob("*")
        if item.is_dir() and (m := re.match(r"^(\d+) - ", item.name))
    ]
    out = results / f"{max(numbers, default=0) + 1:02d} - {title.strip(' .')}"
    p = projects / out.name
if (
    p.resolve().parent != projects.resolve()
    or out.resolve().parent != results.resolve()
):
    parser.error("Invalid project directory")
d = p / "Duet"
f = p / "Flowers/Full"
config = p / "sources.json"
mix = f / "mix.wav"
dry = p / "Instrumental.wav"
wet = p / "With choir.wav"
parts = d / "parts.csv"
models = MODELS
uvr = Path(
    os.getenv(
        "KARAOKE_UVR",
        str(
            Path(os.getenv("LOCALAPPDATA", ""))
            / "Programs/Ultimate Vocal Remover 6/UVR_CLI.exe"
        ),
    )
)


def run(*cmd, cwd=ROOT):
    subprocess.run(list(map(str, cmd)), cwd=cwd, check=True)


def ff(*cmd, cwd=ROOT):
    run("ffmpeg", "-nostdin", "-v", "error", "-y", *cmd, cwd=cwd)


def duration(file):
    return float(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "csv=p=0",
                file,
            ]
        )
    )


def init():
    if p.exists() or not video or not video.is_file():
        parser.error("Supply a local video or audio with --images and a new id")
    source = video
    if images:
        source = p / "background.mkv"
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            generated = Path(tmp) / source.name
            slideshow(ff, video, images, generated, duration(video), args.fade)
            p.mkdir(parents=True)
            generated.replace(source)
    d.mkdir(parents=True, exist_ok=True)
    f.mkdir(parents=True, exist_ok=True)
    if not mix.exists():
        ff(
            "-i",
            source,
            "-map",
            "0:a:0",
            "-af",
            "aresample=async=1:first_pts=0",
            "-ar",
            "44100",
            "-ac",
            "2",
            p / "extract.wav",
        )
        (p / "extract.wav").replace(mix)
    if abs(duration(source) - duration(mix)) > 0.25:
        raise ValueError("Check audio length and video credits")
    shutil.copy("style.ass", p / "karaoke.ass")
    (p / "offset.txt").write_text("0")
    (p / "choir.csv").write_text("start;end;gain_db\n")
    out.mkdir(parents=True, exist_ok=False)
    config.write_text(
        json.dumps(
            {
                "studio": 1,
                "id": args.id,
                "result_folder": out.name,
                "video": str(source),
                **(
                    {
                        "original": str(video),
                        "images": list(map(str, images)),
                        "fade": args.fade,
                    }
                    if images
                    else {}
                ),
                "audio": str(mix),
                "reveal": 0,
            },
            indent=2,
        )
    )


def stems(folder, source, model):
    files = [
        folder / ("1_" + source.stem + "_(" + label + ").wav")
        for label in ("Instrumental", "Vocals")
    ]
    if not all(x.exists() for x in files):
        if any(x.exists() for x in files):
            raise ValueError("Incomplete stems, inspect " + str(folder))
        run(
            uvr,
            "separate",
            "--method",
            "mdx",
            "--model",
            model,
            "--cpu",
            "--output",
            folder,
            source,
        )
    for file in files:
        if abs(duration(file) - duration(source)) > 0.025:
            raise ValueError(file)
    return files


def separate():
    import numpy as np
    from scipy.io import wavfile

    inst, voc = stems(f, mix, "inst_gaboxFlowersV10.ckpt")
    if dry.exists():
        return
    a, b, v = [wavfile.read(x, mmap=True)[1] for x in [mix, inst, voc]]
    if not a.shape == b.shape == v.shape or any(x.dtype != np.int16 for x in (a, b, v)):
        raise ValueError("Expected matching PCM16 stems")
    x = b.astype(np.int32)
    for i in range(0, len(x), 441000):
        sl = slice(i, i + 441000)
        diff = a[sl].astype(np.int32) - v[sl]
        clip = (x[sl] == 32767) | (x[sl] == -32768)
        # Clipping in the vocal stem alone leaves the instrumental intact.
        voice_clip = (v[sl] == 32767) | (v[sl] == -32768)
        if np.any(voice_clip & clip):
            raise ValueError("Both stems clipped at the same sample")
        clean = ~(clip | voice_clip)
        if np.any(abs(diff[clean] - x[sl][clean]) > 2):
            raise ValueError("Stems don't sum to original")
        mask = clip & (abs(diff) >= 32765) & (np.sign(diff) == np.sign(x[sl]))
        x[sl][mask] = diff[mask]
    peak = abs(x).max()
    if not peak:
        raise ValueError("Empty instrumental")
    wavfile.write(p / "float.wav", 44100, x.astype("float32") * np.float32(0.93 / peak))
    ff("-i", p / "float.wav", "-c:a", "pcm_s24le", p / "new.wav")
    (p / "new.wav").replace(dry)
    (p / "float.wav").unlink()


def draft():
    from faster_whisper import WhisperModel

    if parts.exists():
        raise ValueError("Keep edited parts.csv. Use align after edits.")
    model = WhisperModel(
        str(models / ("small.en" if args.language == "en" else "large-v3-int8")),
        device="cpu",
        compute_type="int8",
        local_files_only=True,
    )
    import numpy as np

    audio = np.frombuffer(
        subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                f / "1_mix_(Vocals).wav",
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "f32le",
                "-",
            ]
        ),
        dtype=np.float32,
    ).copy()
    segments, _ = model.transcribe(
        audio,
        language=args.language,
        word_timestamps=True,
        condition_on_previous_text=False,
    )
    rows = []
    for seg in segments:
        group = []
        for w in seg.words or []:
            if w.end <= w.start or not w.word.strip():
                continue
            if group and (
                w.start - group[-1].end > 0.65
                or len("".join(x.word for x in group) + w.word) > 39
            ):
                rows.append(group)
                group = []
            group.append(w)
        if group:
            rows.append(group)
    if not rows:
        raise ValueError("No lyrics detected. Inspect vocals and supply parts.csv.")
    with parts.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["start", "end", "part", "text"])
        for group in rows:
            writer.writerow(
                [
                    group[0].start,
                    group[-1].end,
                    "M",
                    "".join(w.word for w in group).strip(),
                ]
            )
    with (d / "alignment.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        for group in rows:
            writer.writerow(
                [
                    group[0].start,
                    "".join(w.word for w in group).strip(),
                    *[w.start for w in group],
                ]
            )
    print("Draft only. Check words, timing and roles in", parts)


def markers():
    rows = []
    for row in sorted(
        read(parts) + list(vocalises(d)), key=lambda r: float(r["start"])
    ):
        a = float(row["start"])
        if rows and row["part"] == "B" and abs(a - rows[-1][0]) < 0.1:
            rows[-1][1] += "  /  " + row["text"]
        else:
            rows.append([a, row["text"]])

    ff("-i", mix, "-b:a", "160k", p / "markers.mp3")
    page = (
        Path("markers.in.html")
        .read_text(encoding="utf-8-sig")
        .replace("__DURATION__", str(duration(mix)))
        .replace("__TITLE__", html.escape(args.id))
        .replace("__STORAGE_KEY__", "studio-" + args.id)
        .replace("__EXPORT_NAME__", args.id + "-markers")
    )
    page = page.replace(
        "__MP3__", base64.b64encode((p / "markers.mp3").read_bytes()).decode()
    ).replace("__ROWS__", json.dumps(rows).replace("<", r"\u003c"))
    out.mkdir(parents=True, exist_ok=True)
    (out / "Markers.html").write_text(page, encoding="utf8")


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream, delimiter=";"))


def choir():
    folder = p / "Backing"
    folder.mkdir(exist_ok=True)
    source = folder / "voices.wav"
    if not source.exists():
        shutil.copy(f / "1_mix_(Vocals).wav", source)
    backing, _ = stems(folder, source, "small_karaoke_gaboxaufr.ckpt")
    print("Audition before use:", backing)


def blend():
    import numpy as np
    from scipy.io import wavfile

    rate, x = wavfile.read(p / "Backing/1_voices_(Instrumental).wav")
    if rate != 44100 or x.dtype != np.int16:
        raise ValueError("Check backing format")
    signal = np.zeros_like(x, dtype=np.float32)
    last = 0
    for row in read(p / "choir.csv"):
        a, b = [round(rate * float(row[k])) for k in ("start", "end")]
        db = float(row["gain_db"])
        if not last <= a < b <= len(x) or not -60 <= db <= 0:
            raise ValueError(row)
        n = min(round(rate * 0.15), (b - a) // 2)
        if n < 2:
            raise ValueError(row)
        signal[a:b] = x[a:b] * (10 ** (db / 20) / 32768)
        ramp = np.linspace(0, 1, n)[:, None]
        signal[a : a + n] *= ramp
        signal[b - n : b] *= ramp[::-1]
        last = b
    if not last:
        raise ValueError("Specify ranges in choir.csv")
    wavfile.write(p / "selected.wav", rate, signal)
    ff(
        "-i",
        dry,
        "-i",
        p / "selected.wav",
        "-filter_complex",
        "amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.97:level=0:latency=1",
        "-c:a",
        "pcm_s24le",
        p / "new.wav",
    )
    (p / "new.wav").replace(wet)


def render(clip=None):
    cfg = json.loads(config.read_text())
    source = Path(cfg["video"])
    track = mix if clip else (wet if args.with_choir else dry)
    length = duration(track)
    if abs(length - duration(source)) > 0.25:
        raise ValueError("Check soundtrack duration")
    if not clip:
        run(sys.executable, ROOT / "duet.py", p, length)
    preview = clip is not None or args.action == "preview"
    out.mkdir(parents=True, exist_ok=True)
    name = ("Preview" if preview else "Karaoke") + (
        " - Choir" if args.with_choir else ""
    )
    dest = out / (name + ".mp4")
    if not preview:
        if abs(duration(mix) - length) > 0.025:
            raise ValueError("Original mix and backing have different durations")
        i = 1
        while True:
            suffix = "" if i == 1 else f" {i}"
            dest = out / f"{name}{suffix}.mp4"
            guide = out / f"Guide{suffix} - Original Vocals.mp4"
            if not dest.exists() and not guide.exists():
                break
            i += 1
    t = args.at if preview else 0
    seconds = args.seconds
    if clip:
        t, stop, dest = clip
        seconds = stop - t
    if not 0 <= t < duration(track) or seconds <= 0:
        raise ValueError("Invalid preview range")
    seek = ["-ss", str(t)] if t else []
    limit = ["-t", str(seconds)] if preview else []
    vf = f"scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,setpts=PTS+{t}/TB,ass=duet.ass,setpts=PTS-{t}/TB"
    extra = []
    filters = ["-map", "0:v:0", "-vf", vf]
    if "artwork" in cfg:
        from fractions import Fraction

        fps = Fraction(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=avg_frame_rate",
                    "-of",
                    "csv=p=0",
                    source,
                ],
                text=True,
            ).strip()
        )
        end = int(cfg["intro_frames"])
        if t < end / fps:
            extra = ["-loop", "1", "-framerate", str(fps), "-i", cfg["artwork"]]
            scale, subtitle = vf.split(",setpts=", 1)
            title = ",ass=title.ass" if (d / "title.ass").exists() else ""
            left = max(0, end - round(t * fps))
            graph = (
                f"[0:v]{scale},format=yuv420p[clip];"
                f"[2:v]scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,setsar=1,format=yuv420p{title},"
                f"fade=out:s={max(0, end - round(0.55 * fps))}:n={max(1, round(0.55 * fps) - 1)},trim=start_frame={end - left}:end_frame={end},setpts=PTS-STARTPTS[title];"
                f"[clip][title]overlay=eof_action=repeat:enable='lt(n,{left})',fade=in:s={left}:n=8:enable='between(n,{left},{left + 8})',setpts={subtitle}[out]"
            )
            filters = ["-filter_complex", graph, "-map", "[out]"]
    ff(
        *seek,
        "-i",
        source,
        *seek,
        "-i",
        track,
        *extra,
        *limit,
        *filters,
        "-map",
        "1:a:0",
        "-c:v",
        "libx264",
        "-fps_mode",
        "passthrough",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "17",
        "-preset",
        "veryfast",
        "-c:a",
        "aac",
        "-b:a",
        "256k",
        "-movflags",
        "+faststart",
        p / "pending.mp4",
        cwd=d,
    )
    if (
        abs(
            duration(p / "pending.mp4")
            - (min(seconds, duration(source) - t) if preview else duration(source))
        )
        > 0.3
    ):
        raise ValueError("Check output duration")
    if not preview:
        practice = p / "pending-guide.mp4"
        ff(
            "-i",
            p / "pending.mp4",
            "-i",
            mix,
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "256k",
            "-movflags",
            "+faststart",
            practice,
        )
        if abs(duration(practice) - duration(p / "pending.mp4")) > 0.025:
            raise ValueError("Practice video duration mismatch")
    (p / "pending.mp4").replace(dest)
    print(dest)
    if not preview:
        practice.replace(guide)
        print(guide)


def check(review=False):
    length = duration(mix)
    shift = float((p / "offset.txt").read_text())
    rows, _, warnings = load(d, length, shift)
    run(sys.executable, ROOT / "duet.py", p)
    for t, reason in warnings:
        print(f"{t:.2f}s: {reason}")
    print(f"{len(rows)} rows, {len(warnings)} review points")
    if review:
        out.mkdir(parents=True, exist_ok=True)
        ranges = review_ranges(warnings, length, args.seconds, shift)
        if ranges:
            target = Path(tempfile.mkdtemp(prefix="Review-", dir=out))
            for start, stop in ranges:
                render((start, stop, target / f"{start:09.2f}-{stop:09.2f}.mp4"))


def cover():
    # Extract from the finished render so the frame includes any title artwork.
    name = "Karaoke - Choir" if args.with_choir else "Karaoke"
    suffix = "" if args.version == 1 else f" {args.version}"
    source = out / f"{name}{suffix}.mp4"
    if not source.is_file() or not 0 <= args.at < duration(source):
        raise ValueError("Render first and choose a frame within the video")
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        frame = Path(tmp) / "Cover.jpg"
        ff("-ss", args.at, "-i", source, "-frames:v", 1, "-q:v", 1, frame)
        frame.replace(out / frame.name)
    print(out / "Cover.jpg")


if args.action in ("start", "init"):
    init()
elif not config.exists() or video:
    parser.error("Use init first. Only init and start accept a source file.")
if args.action in ("start", "separate"):
    separate()
if args.action in ("start", "draft"):
    draft()
if args.action in ("start", "markers"):
    markers()
if args.action == "align":
    for tool in ("voice_features.py", "align_words.py"):
        run(sys.executable, ROOT / tool, p)
if args.action == "choir":
    choir()
if args.action == "mix":
    blend()
if args.action in ("preview", "render"):
    render()

if args.action in ("check", "review"):
    check(args.action == "review")
if args.action == "cover":
    cover()
