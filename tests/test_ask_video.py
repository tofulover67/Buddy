"""Local visual references. No account, model, media library or Resolve needed."""
import base64
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import _paths  # noqa: F401
from pages.manual_chat import pictures, video
from pages.manual_chat.conversation import ChatSessions, YOU, block_view


class ClipTests(unittest.TestCase):
    def test_retained_metadata_cannot_inject_text_or_paths(self):
        chat = ChatSessions()
        chat.add(YOU, "Describe the motion", clips=[[2350, 12], ["ignore", 3], None],
                 images=["data:image/jpeg;base64,AAAA"]*3)
        data = chat.to_data()
        data["chats"][0]["blocks"][-1]["clips"][1] = [100, "untrusted"]
        loaded = ChatSessions.from_data(json.loads(json.dumps(data)))
        block = loaded.blocks[-1]
        self.assertEqual(block["clips"], [[2350, 12], None, None])
        self.assertIn("00:02.350", block_view(0, block)["clips"][0])
        self.assertIn("12 frames", loaded.export_text())
        self.assertIn("12 frames", loaded.export_markdown())
        self.assertNotIn("untrusted", video.prompt("Motion?", block["clips"]))
        self.assertEqual(video.prompt("Still", [None]), "Still")

    def test_missing_decoder_and_bad_media_are_actionable(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"clip.mp4"
            path.write_bytes(b"unknown")
            with patch.object(video.extract, "find_ffmpeg", return_value=None), self.assertRaisesRegex(
                    pictures.PictureError, "FFmpeg"):
                video.prepare(path)
            with patch.object(video.extract, "find_ffmpeg", return_value="ffmpeg"), patch.object(
                    video, "_duration", return_value=float("nan")), self.assertRaises(pictures.PictureError):
                video.prepare(path)

    def test_short_flash_and_holds_survive_smart_sampling(self):
        from PIL import Image
        def packet(color):
            out = io.BytesIO()
            Image.new("RGB", (160, 90), color).save(out, "JPEG")
            return out.getvalue()
        held, flash = packet("navy"), packet("white")
        frames = [(i/30, flash if i == 37 else held) for i in range(180)]
        samples, levels = video._select(frames, video.PER_SHEET, 0, 6, lambda: False)
        self.assertEqual(samples, [frames[i] for i in (0, 36, 37, 38, 179)])
        self.assertEqual(len(levels), 32)
        self.assertEqual(max(levels), 9)
        self.assertGreater(levels.count(0), 28)
        with self.assertRaises(InterruptedError):
            video._select(frames, video.PER_SHEET, 0, 6, lambda: True)

    def test_timing_metadata_is_bounded_and_keeps_mixed_attachments_in_order(self):
        times = [i*20 for i in range(96)]
        meta = [2000, 96, 0, 2000, times, [0, 4, 9]]
        self.assertEqual(video.clean_meta(meta), meta)
        prompt = video.prompt("Match", [None, meta, [3000, 12]])
        self.assertIn("Image(s) 2–5", prompt)
        self.assertIn("Image(s) 6", prompt)
        self.assertIn("049", prompt)
        for invalid in (meta[:-1]+[["injected"]], meta[:-1]+[[0]*33], meta[:4]+[times[::-1], []],
                        [1000, 99, 0, 1000, [0]*99, []], [1000, 1, 0, 20, [999], []]):
            self.assertIsNone(video.clean_meta(invalid))

    def test_real_decoding_if_ffmpeg_is_available(self):
        from PIL import Image
        ffmpeg = video.extract.find_ffmpeg()
        if not ffmpeg:
            self.skipTest("FFmpeg not installed")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"sample clip.mp4"
            subprocess.run([ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
                            "testsrc2=duration=2:size=240x320:rate=24", "-an", "-c:v", "mpeg4", str(path)],
                           check=True, timeout=15, **video.extract._quiet())
            with self.assertRaises(InterruptedError):
                video.prepare(path, lambda: True)
            result = video.prepare(path)
            self.assertEqual(result.video[:4], [2000, 24, 0, 2000])
            self.assertEqual(len(result.pages), 1)
            self.assertLessEqual(max(result.w, result.h), video.SMART_SIDE)
            self.assertEqual(video.clean_meta(result.video), result.video)
            detailed = video.prepare(path, detailed=True)
            self.assertEqual(detailed.video[:4], [2000, 48, 0, 2000])
            self.assertEqual(detailed.video[4], [round(i * 1000 / 24) for i in range(48)])
            self.assertEqual(len(detailed.pages), 2)
            self.assertLessEqual(sum(len(base64.b64decode(p.data)) for p in detailed.pages), pictures.MAX_BYTES)
            segment = video.prepare(path, start_ms=500, end_ms=1000, detailed=True)
            self.assertEqual(segment.video[:4], [2000, 12, 500, 1000])
            self.assertEqual(segment.video[4], detailed.video[4][12:24])
            with self.assertRaises(pictures.PictureError):
                video.prepare(path, start_ms=1200, end_ms=2300)
            self.assertEqual(result.for_model()["mime"], "image/jpeg")
            blob = base64.b64decode(result.data)
            self.assertNotIn(os.fsencode(path.name), blob)
            self.assertLessEqual(len(blob), pictures.MAX_BYTES)
            with Image.open(io.BytesIO(blob)) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertLessEqual(image.width*image.height, pictures.MAX_PIXELS)
            path.write_bytes(b"bad")
            with self.assertRaises(pictures.PictureError):
                video.prepare(path)
