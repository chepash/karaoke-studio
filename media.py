"""FFmpeg helpers for audio projects and practice clips."""

import math


def slideshow(ff, audio, images, target, seconds, fade):
    if not math.isfinite(fade) or fade < 0:
        raise ValueError("--fade must be nonnegative")
    if not all(path.is_file() for path in images):
        raise ValueError("Missing background image")
    fps = 25
    count = len(images)
    frames = math.ceil(seconds * fps)
    if frames < count:
        raise ValueError("Too many images for this audio")
    inputs, graph = [], []
    for i, image in enumerate(images):
        n = (i + 1) * frames // count - i * frames // count
        inputs.extend(["-framerate", str(fps), "-i", image])
        chain = (
            f"[{i}:v]trim=end_frame=1,scale=1280:720:force_original_aspect_ratio=increase,"
            f"crop=1280:720,setsar=1,format=yuv420p,loop=loop={n - 1}:size=1:start=0,"
            f"setpts=N/({fps}*TB)"
        )
        span = min(round(fade * fps), (n - 1) // 2)
        if span and i:
            chain += f",fade=in:s=0:n={span}"
        if span and i + 1 < count:
            chain += f",fade=out:s={n - 1 - span}:n={span}"
        graph.append(chain + f"[v{i}]")
    labels = "".join(f"[v{i}]" for i in range(count))
    graph.append(f"{labels}concat=n={count}:v=1:a=0[bg]")
    ff(
        *inputs,
        "-i",
        audio,
        "-filter_complex",
        ";".join(graph),
        "-map",
        "[bg]",
        "-map",
        f"{count}:a:0",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-r",
        fps,
        "-c:a",
        "pcm_s16le",
        "-ar",
        "44100",
        "-ac",
        "2",
        target,
    )


def review_ranges(warnings, length, seconds, offset):
    """Merge nearby cues before encoding, with context on both sides."""
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Invalid clip length")
    ranges = []
    for t, _ in warnings:
        center = t + offset
        if not 0 <= center < length:
            continue
        start, stop = max(0, center - seconds / 2), min(length, center + seconds / 2)
        if ranges and start <= ranges[-1][1]:
            ranges[-1][1] = max(stop, ranges[-1][1])
        else:
            ranges.append([start, stop])
    return ranges
