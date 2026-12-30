"""Offline regression test. No model weights or real media required."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def smoke():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in (
            "studio.py",
            "model_paths.py",
            "duet.py",
            "style.ass",
            "markers.in.html",
        ):
            shutil.copy(Path(__file__).parent / name, root)

        def studio(*args):
            subprocess.run([sys.executable, "studio.py", *args], cwd=root, check=True)

        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=gray:s=320x180:r=30:d=7",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=44100:cl=stereo",
                "-t",
                "7",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                "test.mp4",
            ],
            cwd=root,
            check=True,
        )
        studio("init", "sample", "test.mp4", "--title", "Sample Track")
        studio("init", "Next-Track", "test.mp4")
        assert (root / "Result/02 - Next Track").is_dir()
        assert (root / "Projects/02 - Next Track").is_dir()
        p = root / "Projects/01 - Sample Track"
        d = p / "Duet"
        shutil.copy(p / "Flowers/Full/mix.wav", p / "Instrumental.wav")
        (p / "Backing").mkdir()
        shutil.copy(p / "Instrumental.wav", p / "Backing/1_voices_(Instrumental).wav")
        (p / "choir.csv").write_text("start;end;gain_db\n1;3;-8\n")
        studio("mix", "sample")
        (d / "parts.csv").write_text("start;end;part;text\n1;3;M;One\n")
        (d / "alignment.csv").write_text("1;One;1\n")
        (d / "parts.csv").write_text("start;end;part;text\n1;3;M;One\n1.02;3;B;Two\n")
        (d / "alignment.csv").write_text("1;One;1\n1.02;Two;1.02\n")
        studio("preview", "sample", "--at", "0.5", "--seconds", "3")
        assert "B4F59A" in (d / "duet.ass").read_text(encoding="utf-8-sig")
        (d / "parts.csv").write_text(
            "start;end;part;text\n1;3;MF;One\n2;2.8;E;Test\n3;6;F;Two\n"
        )
        (d / "alignment.csv").write_text("1;One;1\n2;Test;2\n3;Two;3\n")
        studio("markers", "01")
        studio("render", "sample", "--with-choir")
        folder = root / "Result/01 - Sample Track"

        def video_hash(path):
            return subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    path,
                    "-map",
                    "0:v:0",
                    "-c",
                    "copy",
                    "-f",
                    "hash",
                    "-",
                ]
            )

        assert video_hash(folder / "Karaoke - Choir.mp4") == video_hash(
            folder / "Guide - Original Vocals.mp4"
        )
        studio("render", "sample")
        assert video_hash(folder / "Karaoke 2.mp4") == video_hash(
            folder / "Guide 2 - Original Vocals.mp4"
        )
        ass = (d / "duet.ass").read_text(encoding="utf-8-sig")
        assert ass.count(r"\kf") == 4 and r"\fad" in ass
        page = (root / "Result/01 - Sample Track/Markers.html").read_text(
            encoding="utf8"
        )
        assert "studio-sample" in page and "sample-markers.json" in page
        assert "<h1>sample</h1>" in page
        for token in (
            "__DURATION__",
            "__MP3__",
            "__ROWS__",
            "__TITLE__",
            "__STORAGE_KEY__",
            "__EXPORT_NAME__",
        ):
            assert token not in page
        (d / "parts.csv").write_text(
            "start;end;part;text\n0.5;5;F;Solo\n5.5;6.9;MF;Joint\n"
        )
        (d / "alignment.csv").write_text("0.5;Solo;0.5\n5.5;Joint;5.5\n")
        subprocess.run([sys.executable, "duet.py", str(p)], cwd=root, check=True)
        moving = (d / "duet.ass").read_text(encoding="utf-8-sig").splitlines()
        assert any(
            r"\move(640,661,640,548,300,1000)\fs32" in line and line.endswith("Joint")
            for line in moving
        )
        assert sum(r"\fscx0" in line for line in moving) == 1
        print("OK")


if __name__ == "__main__":
    smoke()
