import os
import subprocess
import tempfile
import unittest

from luna_studio.media import MediaProbe
from luna_studio.render import AudioSegment, MusicSettings, RenderSettings, plan_render
from tests.media_fixtures import HAS_FFMPEG, make_image, make_tone, touch


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
class MediaProbeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_probe_audio(self):
        path = make_tone(os.path.join(self.dir, "a.m4a"), 2)
        info = MediaProbe().probe(path)
        self.assertAlmostEqual(info.duration, 2.0, delta=0.1)
        self.assertEqual(info.codec, "aac")

    def test_probe_is_cached_until_file_changes(self):
        calls = []
        probe = MediaProbe(runner=lambda cmd: calls.append(cmd) or
                           '{"format": {"duration": "1.5"}, "streams": [{"codec_type": "audio", "codec_name": "mp3"}]}')
        path = os.path.join(self.dir, "x.mp3")
        touch(path, b"1")
        probe.probe(path)
        probe.probe(path)
        self.assertEqual(len(calls), 1)
        touch(path, b"22")
        probe.probe(path)
        self.assertEqual(len(calls), 2)

    def test_probe_broken_file_returns_none_duration(self):
        path = os.path.join(self.dir, "broken.m4a")
        touch(path, b"not audio")
        self.assertIsNone(MediaProbe().probe(path).duration)


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
class RenderIntegrationTest(unittest.TestCase):
    """Runs the real ffmpeg command so the filter graph is proven valid."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        self.image = make_image(os.path.join(d, "bg.png"), size="641x359")  # odd size on purpose
        self.main = make_tone(os.path.join(d, "ep.m4a"), 3)
        self.theme = make_tone(os.path.join(d, "theme.mp3"), 4, 660, ("-c:a", "libmp3lame"))
        self.out = os.path.join(d, "out.mp4")
        self.probe = MediaProbe()

    def tearDown(self):
        self.tmp.cleanup()

    def segment(self, path):
        info = self.probe.probe(path)
        return AudioSegment(path, info.duration, info.codec)

    def run_plan(self, plan):
        result = subprocess.run(plan.cmd, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        return self.probe.probe(self.out)

    def test_narration_only(self):
        plan = plan_render(self.image, self.segment(self.main), self.out,
                           RenderSettings(resolution="320x180"), MusicSettings())
        info = self.run_plan(plan)
        self.assertAlmostEqual(info.duration, 3.0, delta=0.6)

    def test_intro_clip_and_outro(self):
        music = MusicSettings(intro_mode="clip", intro_seconds=2, intro_fade=1, gap_seconds=0.5, volume_db=-3,
                              outro_fade_in=1)
        plan = plan_render(self.image, self.segment(self.main), self.out,
                           RenderSettings(resolution="320x180"), music,
                           intro=self.segment(self.theme), outro=self.segment(self.theme))
        info = self.run_plan(plan)
        self.assertAlmostEqual(plan.total_duration, 10.0, delta=0.2)
        self.assertAlmostEqual(info.duration, plan.total_duration, delta=0.6)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(HAS_FFMPEG, "ffmpeg not installed")
class ThumbnailTest(unittest.TestCase):
    def test_thumbnail_is_1280x720_jpeg(self):
        from luna_studio.media import make_thumbnail
        with tempfile.TemporaryDirectory() as d:
            src = make_image(os.path.join(d, "big.png"), size="1000x1500")
            out = make_thumbnail(src, os.path.join(d, "t.jpg"))
            info = MediaProbe().probe(out)
            self.assertEqual((info.width, info.height), (1280, 720))
            self.assertLessEqual(os.path.getsize(out), 2 * 1024 * 1024)
