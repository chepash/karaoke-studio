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
            "timing.py",
            "media.py",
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
        # Inspect emitted cues for both directions of a solo/duet handoff.
        for solo in ("M", "F"):
            phrases = [
                (4, 6, solo, "First"),
                (7, 9, "MF", "Together"),
                (11, 13, "MF", "Again"),
                (14, 16, solo, "Solo"),
                (23, 25, "MF", "Restart"),
            ]
            (d / "parts.csv").write_text(
                "start;end;part;text\n"
                + "".join(f"{a};{b};{role};{word}\n" for a, b, role, word in phrases)
            )
            (d / "alignment.csv").write_text(
                "".join(f"{a};{word};{a}\n" for a, _, _, word in phrases)
            )
            subprocess.run([sys.executable, "duet.py", str(p)], cwd=root, check=True)
            lines = (d / "duet.ass").read_text(encoding="utf-8-sig").splitlines()

            def count(tag, word, start, end, lines=lines):
                return sum(
                    tag in line
                    and line.endswith(word)
                    and f",0:00:{start:02}.00,0:00:{end:02}.00," in line
                    for line in lines
                )

            assert count(r"\fs32", "Together", 4, 6) == 1
            assert count(r"\fs54", "Together", 6, 7) == 1
            assert count(r"\fs54", "Together", 7, 9) == 2
            assert count(r"\fs32", "Again", 7, 9) == 2
            assert count(r"\fs54", "Again", 9, 11) == 2
            assert count(r"\fs54", "Solo", 13, 14) == 1
            assert not any(r"\fs32" in x and x.endswith("Restart") for x in lines)
            assert count(r"\fs54", "Restart", 20, 23) == 2
            assert sum(r"\fscx0" in x for x in lines) == 3
        # Synthetic audio and two different aspect ratios, no models or user files.
        for color, size in [("red", "320x180"), ("blue", "180x320")]:
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"color={color}:s={size}",
                    "-frames:v",
                    "1",
                    f"{color}.png",
                ],
                cwd=root,
                check=True,
            )
        studio(
            "init",
            "slides",
            str(p / "Instrumental.wav"),
            "--images",
            "red.png",
            "blue.png",
        )
        slides = root / "Projects/03 - slides"

        def sample_rgb(t):
            return subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-ss",
                    str(t),
                    "-i",
                    slides / "background.mkv",
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=1:1",
                    "-pix_fmt",
                    "rgb24",
                    "-f",
                    "rawvideo",
                    "-",
                ]
            )

        assert sample_rgb(1)[0] > 200
        assert max(sample_rgb(3.5)) < 50
        assert sample_rgb(6)[2] > 200
        sd = slides / "Duet"
        (sd / "parts.csv").write_text("start;end;part;text\n0.5;1;1;Test\n4;6;2;Next\n")
        (sd / "alignment.csv").write_text("0.5;Test;0.5\n4;Old;4\n")
        manual = "row;lyrics;attacks;release\n4;Ne|xt;4 5;5.8\n"
        (sd / "timing.csv").write_text(manual)
        (sd / "vocalises.csv").write_text(
            "part;lyrics;attacks;release\n12;La-|la;1.2 2;3\n"
        )
        studio("check", "slides")
        studio("review", "slides", "--seconds", "2")
        result = root / "Result/03 - slides"
        assert list(result.glob("Review-*/*.mp4"))
        assert (sd / "timing.csv").read_text() == manual
        assert (sd / "duet.ass").read_text(encoding="utf-8-sig").count(
            r"\kf80}La-"
        ) == 2
        shutil.copy(slides / "Flowers/Full/mix.wav", slides / "Instrumental.wav")
        studio("render", "slides")
        studio("cover", "slides", "--at", "0.2")
        assert (result / "Cover.jpg").stat().st_size > 0
        for invalid, message in [
            ("4;Ne|xt;4;5", "wrong number"),
            ("4;Wrong;4;5", "stale text"),
            ("4;Ne|xt;4 3;5", "non-increasing"),
            ("4;Next;4;5\n4;Next;4;6", "duplicate"),
        ]:
            (sd / "timing.csv").write_text("row;lyrics;attacks;release\n" + invalid)
            err = subprocess.run(
                [sys.executable, "studio.py", "check", "slides"],
                cwd=root,
                check=False,
                capture_output=True,
                text=True,
            )
            assert err.returncode and message in err.stderr, err.stderr
        print("OK")


if __name__ == "__main__":
    smoke()
