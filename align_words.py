"""Align supplied English lyrics to vocals using constrained CTC paths."""

import csv
import json
import re
import sys
from pathlib import Path

from model_paths import MODELS

import numpy as np
from scipy.special import log_softmax

d = Path(sys.argv[1]) / "Duet"
v = json.loads((MODELS / "wav2vec/vocab.json").read_text())
z = np.load(d / (d / "ctc-file.txt").read_text())


def align(a, b, text):
    lo = round(a * 50)
    p = log_softmax(z[lo : round(b * 50)], axis=1).clip(-13, 0)
    words = [re.sub("[^A-Z']", "", w.upper()) for w in text.split()]
    chars = "|".join(words)
    ids = np.zeros(len(chars) * 2 + 1, int)
    ids[1::2] = [v[c] for c in chars]
    prev = np.full(len(ids), -1e8)
    prev[0] = 0
    back = []
    for t, frame in enumerate(p):
        scores = np.stack([prev, np.r_[-1e8, prev[:-1]], np.r_[-1e8, -1e8, prev[:-2]]])
        scores[2, (ids == 0) | (ids == np.roll(ids, 2))] = -1e8
        back.append(scores.argmax(0))
        prev = scores.max(0) + frame[ids]
    j = len(ids) - 2 + int(prev[-1] > prev[-2])
    starts = np.zeros(len(chars), int)
    for t in range(len(p) - 1, -1, -1):
        if j % 2:
            starts[j // 2] = t
        j -= back[t][j]
    assert j == 0
    idx = np.cumsum([0] + [len(w) + 1 for w in words[:-1]])
    return [(lo + int(starts[i])) / 50 for i in idx]


with (d / "alignment.tmp").open("w", encoding="utf-8-sig", newline="") as f:
    writer = csv.writer(f, delimiter=";")
    for row in csv.DictReader(
        (d / "parts.csv").read_text(encoding="utf-8-sig").splitlines(), delimiter=";"
    ):
        a, b = map(float, (row["start"], row["end"]))
        times = align(a, b, row["text"])
        times[0] = a
        writer.writerow([a, row["text"], *times])

(d / "alignment.tmp").replace(d / "alignment.csv")
