import csv
import json
import re
import sys
from pathlib import Path

p = Path(sys.argv[1]).resolve()
d = p / "Duet"
src = json.loads((p / "sources.json").read_text())
shift = float((p / "offset.txt").read_text())
rows = []
for r in csv.DictReader(
    (d / "parts.csv").read_text(encoding="utf-8-sig").splitlines(), delimiter=";"
):
    a, b = map(float, [r["start"], r["end"]])
    assert a < b and r["part"] in ("M", "F", "MF", "E", "B")
    rows.append((a, b, r["part"], r["text"]))
rows.sort()
header = (p / "karaoke.ass").read_text(encoding="utf-8-sig").split("Dialogue:")[0]
events = [header]


def ts(t):
    n = round((t + shift) * 100)
    return f"{n // 360000}:{n // 6000 % 60:02}:{n // 100 % 60:02}.{n % 100:02}"


def put(a, b, tag, text, layer=1):
    if b - a > 0.009:
        events.append(
            f"Dialogue: {layer},{ts(a)},{ts(b)},Duet,,0,0,0,,{{" + tag + "}" + text
        )


def box(a, b, x, y, w, h, color, alpha="00"):
    put(
        a,
        b,
        rf"\an7\pos({x},{y})\bord0\shad0\1c&H{color}&\1a&H{alpha}&\fad(130,100)\p1",
        f"m 0 0 l {w} 0 {w} {h} 0 {h}",
        0,
    )


# Keep the early choir in the lead lane until the first female solo.
reveal = (
    src.get("reveal", 0)
    if "studio" in src
    else next((a for a, b, role, text in rows if role == "F"), 0)
)
rows = [
    (a, b, "M" if a < reveal and role == "MF" else role, text)
    for a, b, role, text in rows
]
# The optional fine timing file overrides the automatic CTC pass.

timing = d / "timing.csv"
timings = {}
if timing.exists():
    for item in csv.DictReader(
        timing.read_text(encoding="utf-8-sig").splitlines(), delimiter=";"
    ):
        timings[float(item["row"])] = item
elif (d / "alignment.csv").exists():
    for a, txt, *ticks in csv.reader(
        (d / "alignment.csv").read_text(encoding="utf-8-sig").splitlines(),
        delimiter=";",
    ):
        timings[float(a)] = {"lyrics": txt, "attacks": " ".join(ticks), "release": ""}
else:
    raise ValueError("Run voice_features.py and align_words.py first")


def sweep(text, times, end):
    groups = re.findall(r"[^| ]+ *", text)
    assert len(groups) == len(times), (text, times)
    result = ""
    for word, t, u in zip(groups, times, times[1:] + [end]):
        length = round(u * 100) - round(t * 100)
        assert length > 0, (word, t, u)
        result += r"{\kf" + str(length) + "}" + word
    return result


lead = []
echo = []
backing = []
for a, b, role, txt in rows:
    if role not in ("M", "F", "MF", "E", "B") or not txt.strip() or not 0 <= a < b:
        raise ValueError((a, b, role, txt))
    item = timings[a]
    assert item["lyrics"].replace("|", "") == txt, txt
    times = list(map(float, item["attacks"].split()))
    if not times or times[0] < 0 or times[-1] >= b:
        raise ValueError((txt, times, b))
    release = float(item["release"] or b - min(0.10, 0.15 * (b - times[-1])))
    b = max(b, release)
    row = (times[0], b, role, txt, sweep(item["lyrics"], times, release))
    (echo if role == "E" else backing if role == "B" else lead).append(row)
for lines in (lead, backing):
    for i, (a, b, role, txt, kf) in enumerate(lines[:-1]):
        after = lines[i + 1][0]
        if b > after:
            lines[i] = (a, after, role, txt, kf)


def cues(part):
    lane = []
    for a, b, role, text, kf in backing if part == "B" else lead:
        if part not in role:
            continue
        prev = lane[-1][1] if lane else 0
        assert prev <= a
        start = max(prev, a - (2.62 if part == "F" and not lane else 3))
        if a - prev < 1.65:
            if lane and role != "MF" and lane[-1][2] == role:
                lane[-1][1] = a
            start = a
        lane.append([a, b, role, text, kf, start])
    return lane


male = cues("M")
female = cues("F")
second = cues("B")
for start_b, end_b, *_, cue_b in second:
    if any(cue_b < end_f and cue_f < end_b for _, end_f, *_, cue_f in female):
        raise ValueError("B and F both require the upper lane")


# Each solo can move between the two fixed lanes while its sweep keeps running.
def geometry(part, a, b, start):
    if part == "B":
        return 468, None
    if part == "M":
        return 581, None
    for _, stop, _, _, _, cue in male:
        if start >= stop or cue >= b:
            continue
        if cue > a + 0.72:
            return 581, (cue - 0.7, cue, -113)
        if stop > a and stop + 0.7 < b:
            return 468, (stop, stop + 0.7, 113)
        return 468, None
    return 581, None


def place(x, y, base, motion):
    if motion:
        t, u, dy = motion
        return rf"\move({x},{y},{x},{y + dy},{round(1000 * (t - base))},{round(1000 * (u - base))})"
    return rf"\pos({x},{y})"


for part, lane, color in [
    ("F", female, "D69CFF"),
    ("B", second, "B4F59A"),
    ("M", male, "FFDA73"),
]:
    for i, (a, b, role, text, kf, start) in enumerate(lane):
        nxt = lane[i + 1] if i + 1 < len(lane) else None
        y, motion = geometry(part, a, b, start)
        if motion:
            print("Motion:", part, a, motion)
        # One countdown for a joint entrance, timed to the entering singer.
        bar = a - start > 0.55 and (
            role != "MF"
            or part == "M"
            or not any(x[0] == a and a - x[-1] > 0.55 for x in male)
        )
        if role == "MF" and part == "M" and a - start <= 0.55:
            bar = False
        if role == "MF" and part == "F" and start == a and i and lane[i - 1][1] < a:
            start = lane[i - 1][1]
        preview = nxt and nxt[0] - b < 1.65
        # Keep the panel stable across consecutive lyrics in the same lane.
        fadein = 0 if i and abs(lane[i - 1][1] - start) < 0.01 else 130
        fadeout = 0 if nxt and abs(nxt[-1] - b) < 0.01 else 150
        if nxt and part == "F" and nxt[2] == "MF" and nxt[-1] == nxt[0]:
            fadeout = 0
        text_in = 0 if start < a - 0.009 else 100
        fx = rf"\fad({fadein},{fadeout})"
        for width, ink, alpha in [(1200, "1C140E", "25"), (6, color, "00")]:
            put(
                start,
                b,
                rf"\an7{place(40, y, start, motion)}{fx}\bord0\shad0\1c&H{ink}&\1a&H{alpha}&\p1",
                f"m 0 0 l {width} 0 {width} 103 0 103",
                0,
            )
        if bar:
            ms = round((a - start) * 1000)
            box(start, a, 412, y + 78, 456, 5, "675E59")
            put(
                start,
                a,
                rf"\an7\fad(130,100)\pos(412,{y + 78})\bord0\shad0\1c&H{color}&\fscx0\t(0,{ms},\fscx100)\p1",
                "m 0 0 l 456 0 456 5 0 5",
                2,
            )
            put(
                start,
                a,
                rf"\an5\fad(130,100)\move(412,{y + 85},868,{y + 85},0,{ms})\bord0\shad0\1c&H{color}&\p1",
                "m -7 0 b -7 -9 7 -9 7 0 b 7 9 -7 9 -7 0",
                3,
            )
        size = min(54, int(1980 / len(text)))
        cy = y + 37
        style = rf"\an5\q2\fs{size}\bord1\shad0"
        put(
            start,
            a,
            style
            + place(640, cy, start, None)
            + rf"\fad({min(130, round((a - start) * 1000))},0)\1c&HFFFFFF&",
            text,
        )
        put(
            a,
            b,
            style
            + place(640, cy, a, motion)
            + rf"\1c&H{color}&\2c&HFFFFFF&\fad({text_in},110)",
            kf,
        )
        if preview:
            cue = max(a, nxt[0] - 4)
            pos_y = y + 80
            travel = motion
            if motion:
                # The smaller line can enter after the panel has started moving.
                t, u, dy = motion
                delta = round(dy * min(1, max(0, (cue - t) / (u - t))))
                pos_y += delta
                travel = (max(cue, t), u, dy - delta) if cue < u else None
            put(
                cue,
                b,
                rf"\an5{place(640, pos_y, cue, travel)}\fs32\fad(120,110)\bord1\shad0\1c&HE6DBCF&",
                nxt[3],
            )

last = 0
for a, b, role, text, kf in echo:
    assert last <= a
    start = max(last, a - 1.35)
    tag = rf"\an6\pos(1210,618)\q2\fs{min(36, int(515 / (len(text) + 2)))}\bord1\shad0"
    put(start, a, tag + r"\fad(120,0)\1c&HD8D3CC&", "(" + text + ")", 2)
    put(
        a,
        b,
        tag + rf"\fad({0 if a - start > 0.009 else 100},110)\1c&HFFDA73&\2c&HFFFFFF&",
        "(" + kf + ")",
        2,
    )
    last = b
print(
    "Lines:",
    len(lead),
    "Echo:",
    len(echo),
    "Backing:",
    len(backing),
    "Timed units:",
    sum(x[4].count(r"\kf") for x in lead + echo + backing),
)
(d / "duet.ass").write_text("\n".join(events) + "\n", encoding="utf-8-sig")
