"""Read timing overrides without changing either source CSV."""

import csv
import math
import re

ROLES = {
    "1": "M",
    "2": "F",
    "12": "MF",
    "M": "M",
    "F": "F",
    "MF": "MF",
    "E": "E",
    "B": "B",
}


def records(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        fields = {
            "parts.csv": {"start", "end", "part", "text"},
            "timing.csv": {"row", "lyrics", "attacks", "release"},
            "vocalises.csv": {"part", "lyrics", "attacks", "release"},
        }[path.name]
        reader = csv.DictReader(stream, delimiter=";")
        if not fields.issubset(reader.fieldnames or []):
            raise ValueError(f"{path.name}: expected columns {sorted(fields)}")
        for row in reader:
            if None in row or any(row[k] is None for k in fields):
                raise ValueError(f"{path.name}:{reader.line_num}: invalid column count")
            yield row


def vocalises(d):
    path = d / "vocalises.csv"
    if not path.exists():
        return
    for n, item in enumerate(records(path), 2):
        lyrics = item["lyrics"]
        attacks = item["attacks"].split()
        if not attacks or any(not part.strip() for part in lyrics.split("|")):
            raise ValueError(f"vocalises.csv:{n}: empty syllable or attacks")
        yield {
            "start": attacks[0],
            "end": item["release"],
            "part": item["part"],
            "text": lyrics.replace("|", ""),
            "cue": item,
        }


def load(d, duration=None, offset=0):
    if not math.isfinite(offset):
        raise ValueError("Invalid offset")
    manual, auto = {}, {}
    if (d / "timing.csv").exists():
        for n, item in enumerate(records(d / "timing.csv"), 2):
            key = float(item["row"])
            if key in manual:
                raise ValueError(f"timing.csv:{n}: duplicate row {key}")
            manual[key] = item
    if (d / "alignment.csv").exists():
        with (d / "alignment.csv").open(encoding="utf-8-sig", newline="") as stream:
            for key, text, *ticks in csv.reader(stream, delimiter=";"):
                key = float(key)
                if key in manual:
                    continue
                if key in auto:
                    raise ValueError(f"alignment.csv: duplicate row {key}")
                auto[key] = {"lyrics": text, "attacks": " ".join(ticks), "release": ""}

    rows, timings, warnings = [], {}, []
    phrases = list(records(d / "parts.csv"))
    for n, r in enumerate(phrases + list(vocalises(d)), 2):
        a, b = float(r["start"]), float(r["end"])
        role, text = ROLES.get(r["part"]), r["text"]
        location = (
            f"vocalises.csv:{n - len(phrases)}" if "cue" in r else f"parts.csv:{n}"
        )
        label = f"{location} ({a:g}s)"
        if a in timings:
            raise ValueError(f"{label}: duplicate start")
        if not role or not text.strip() or re.search(r"[{}\\\r\n]", text):
            raise ValueError(f"{label}: invalid role or text")
        if not (0 <= a < b and math.isfinite(b) and a + offset >= 0):
            raise ValueError(f"{label}: invalid interval")
        if "cue" in r and a in manual:
            raise ValueError(f"{label}: conflicting manual timing")
        item = r.get("cue") or manual.get(a, auto.get(a))
        if not item:
            raise ValueError(f"{label}: missing timing")
        lyrics = item["lyrics"]
        if lyrics.replace("|", "") != text:
            source = "timing.csv" if a in manual else "alignment.csv"
            raise ValueError(f"{label}: stale text in {source}")
        ticks = list(map(float, item["attacks"].split()))
        if len(ticks) != len(re.findall(r"[^| ]+", lyrics)) or not ticks:
            raise ValueError(f"{label}: wrong number of word or syllable attacks")
        end = float(item["release"] or b - min(0.1, 0.15 * (b - ticks[-1])))
        if (
            not all(map(math.isfinite, ticks + [end]))
            or ticks[0] < 0
            or ticks[0] + offset < 0
            or ticks[-1] >= b
        ):
            raise ValueError(f"{label}: invalid attack")
        if duration is not None and max(b, end) + offset > duration + 0.03:
            raise ValueError(f"{label}: outside soundtrack")
        if ticks[0] < a or end > b:
            warnings.append((a, "manual timing extends beyond row"))
        for t, u in zip(ticks, ticks[1:] + [end]):
            if round(u * 100) <= round(t * 100):
                raise ValueError(f"{label}: non-increasing timing near {t:g}s")
            if u - t < 0.09:
                warnings.append((t, "very short unit"))
            if u - t >= 2:
                warnings.append((t, "sustained sound or late next attack"))
        if "|" in lyrics or "cue" in r:
            warnings.append((a, "syllable cue"))
        timings[a] = item
        rows.append((a, b, role, text))
    if not rows:
        raise ValueError("Empty parts.csv")
    for key in sorted(manual.keys() - timings.keys()):
        warnings.append((key, "unused timing.csv row"))
    rows.sort()
    lanes = {}
    for a, b, role, _ in rows:
        lane = role if role in ("E", "B") else "lead"
        start = float(timings[a]["attacks"].split()[0])
        if lane in lanes:
            prev, old_role = lanes[lane]
            if prev > start:
                warnings.append((start, "overlapping phrases"))
            elif start - prev > 5:
                warnings.append((start, "long gap before entrance"))
            if role != old_role:
                warnings.append((start, "role change"))
        lanes[lane] = (max(b, float(timings[a]["release"] or b)), role)
    return rows, timings, sorted(warnings)
