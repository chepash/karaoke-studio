import hashlib
import subprocess as sp
import sys
from pathlib import Path

from model_paths import MODELS

import numpy as np
import onnxruntime as ort

root = Path(sys.argv[1])
voc = next((root / "Flowers/Full").glob("*_(Vocals).wav"))
model = MODELS / "wav2vec/model.onnx"
h = hashlib.sha256()
for f in (voc, model):
    with f.open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            h.update(block)
out = root / "Duet" / ("ctc-" + h.hexdigest()[:20] + ".npy")
if not out.exists():
    x = np.frombuffer(
        sp.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(voc),
                "-ar",
                "16000",
                "-ac",
                "1",
                "-f",
                "f32le",
                "-",
            ]
        ),
        np.float32,
    )
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 3
    net = ort.InferenceSession(str(model), opt, providers=["CPUExecutionProvider"])
    parts = []
    for i in range(0, len(x), 16 * 16000):
        left = max(0, i - 32000)
        chunk = x[left : i + 18 * 16000]
        inp = ((chunk - chunk.mean()) / max(chunk.std(), 1e-5))[None]
        start = (i - left) // 320
        parts.append(net.run(None, {"input_values": inp})[0][0, start : start + 800])
        print(i // 16000, flush=True)
    np.save(out, np.concatenate(parts))
(root / "Duet/ctc-file.txt").write_text(out.name)
