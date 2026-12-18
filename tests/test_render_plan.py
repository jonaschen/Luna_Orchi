import unittest

from luna_studio.render import (AudioSegment, MusicSettings, RenderSettings,
                                audio_timeline, plan_render)


def seg(path, duration, codec="aac"):
    return AudioSegment(path=path, duration=duration, codec=codec)


def filter_of(cmd):
    return cmd[cmd.index("-filter_complex") + 1]


def t_of(cmd):
    return float(cmd[cmd.index("-t") + 1])


class SimpleRenderTest(unittest.TestCase):
    def test_aac_narration_only_copies_audio(self):
        plan = plan_render("bg.png", seg("ep.m4a", 600.0), "ep.mp4", RenderSettings(), MusicSettings())
        cmd = plan.cmd
        self.assertEqual(cmd[0], "ffmpeg")
        self.assertIn("copy", cmd[cmd.index("-c:a") + 1])
        self.assertEqual(cmd[-1], "ep.mp4")
        self.assertEqual(plan.total_duration, 600.0)
        self.assertEqual(t_of(cmd), 600.0)
        self.assertIn("+faststart", cmd)
        self.assertIn("stillimage", cmd)

    def test_non_aac_narration_is_encoded(self):
        plan = plan_render("bg.png", seg("ep.wav", 10.0, "pcm_s16le"), "ep.mp4", RenderSettings(), MusicSettings())
        self.assertEqual(plan.cmd[plan.cmd.index("-c:a") + 1], "aac")
        self.assertIn("256k", plan.cmd)

    def test_video_filter_scales_and_pads(self):
        r = RenderSettings(resolution="1280x720", pad_color="#112233")
        plan = plan_render("bg.png", seg("ep.m4a", 5.0), "ep.mp4", r, MusicSettings())
        f = filter_of(plan.cmd)
        self.assertIn("scale=1280:720:force_original_aspect_ratio=decrease", f)
        self.assertIn("pad=1280:720", f)
        self.assertIn("color=#112233", f)

    def test_inputs_order(self):
        plan = plan_render("bg.png", seg("ep.m4a", 5.0), "ep.mp4", RenderSettings(), MusicSettings())
        inputs = [plan.cmd[i + 1] for i, a in enumerate(plan.cmd) if a == "-i"]
        self.assertEqual(inputs, ["bg.png", "ep.m4a"])


class MusicRenderTest(unittest.TestCase):
    def test_outro_concat(self):
        m = MusicSettings(gap_seconds=1.0, volume_db=0)
        plan = plan_render("bg.png", seg("ep.m4a", 600.0), "ep.mp4", RenderSettings(), m,
                           outro=seg("theme.mp3", 120.0, "mp3"))
        inputs = [plan.cmd[i + 1] for i, a in enumerate(plan.cmd) if a == "-i"]
        self.assertEqual(inputs, ["bg.png", "ep.m4a", "theme.mp3"])
        f = filter_of(plan.cmd)
        self.assertIn("concat=n=2:v=0:a=1", f)
        self.assertIn("apad=pad_dur=1", f)
        self.assertEqual(plan.total_duration, 721.0)
        self.assertEqual(plan.cmd[plan.cmd.index("-c:a") + 1], "aac")

    def test_intro_clip_with_fade(self):
        m = MusicSettings(intro_mode="clip", intro_seconds=20, intro_fade=3, gap_seconds=0)
        plan = plan_render("bg.png", seg("ep.m4a", 600.0), "ep.mp4", RenderSettings(), m,
                           intro=seg("theme.mp3", 120.0, "mp3"))
        f = filter_of(plan.cmd)
        self.assertIn("atrim=0:20", f)
        self.assertIn("afade=t=out:st=17:d=3", f)
        self.assertEqual(plan.total_duration, 620.0)
        inputs = [plan.cmd[i + 1] for i, a in enumerate(plan.cmd) if a == "-i"]
        self.assertEqual(inputs, ["bg.png", "theme.mp3", "ep.m4a"])

    def test_intro_shorter_than_clip_uses_own_length(self):
        m = MusicSettings(intro_mode="clip", intro_seconds=20, intro_fade=3, gap_seconds=0)
        plan = plan_render("bg.png", seg("ep.m4a", 100.0), "ep.mp4", RenderSettings(), m,
                           intro=seg("jingle.mp3", 8.0, "mp3"))
        self.assertEqual(plan.total_duration, 108.0)
        self.assertIn("afade=t=out:st=5:d=3", filter_of(plan.cmd))

    def test_intro_full_mode_not_trimmed(self):
        m = MusicSettings(intro_mode="full", gap_seconds=0)
        plan = plan_render("bg.png", seg("ep.m4a", 100.0), "ep.mp4", RenderSettings(), m,
                           intro=seg("theme.mp3", 60.0, "mp3"))
        self.assertNotIn("atrim", filter_of(plan.cmd))
        self.assertEqual(plan.total_duration, 160.0)

    def test_intro_and_outro(self):
        m = MusicSettings(intro_mode="full", gap_seconds=0.5)
        plan = plan_render("bg.png", seg("ep.m4a", 100.0), "ep.mp4", RenderSettings(), m,
                           intro=seg("a.mp3", 10.0), outro=seg("b.mp3", 20.0))
        self.assertIn("concat=n=3:v=0:a=1", filter_of(plan.cmd))
        self.assertEqual(plan.total_duration, 131.0)

    def test_music_volume_applies_to_music_only(self):
        m = MusicSettings(volume_db=-4, gap_seconds=0)
        plan = plan_render("bg.png", seg("ep.m4a", 100.0), "ep.mp4", RenderSettings(), m,
                           outro=seg("b.mp3", 20.0))
        f = filter_of(plan.cmd)
        self.assertEqual(f.count("volume=-4dB"), 1)
        self.assertLess(f.index("[2:a]"), f.index("volume=-4dB"))

    def test_outro_fade_in(self):
        m = MusicSettings(outro_fade_in=2, gap_seconds=0)
        plan = plan_render("bg.png", seg("ep.m4a", 100.0), "ep.mp4", RenderSettings(), m,
                           outro=seg("b.mp3", 20.0))
        self.assertIn("afade=t=in:st=0:d=2", filter_of(plan.cmd))


class ValidationTest(unittest.TestCase):
    def test_bad_resolution(self):
        with self.assertRaises(ValueError):
            RenderSettings(resolution="1920x").validate()

    def test_bad_pad_color(self):
        with self.assertRaises(ValueError):
            RenderSettings(pad_color="black;[x]").validate()

    def test_bad_preset(self):
        with self.assertRaises(ValueError):
            RenderSettings(preset="ludicrous").validate()

    def test_crf_range(self):
        with self.assertRaises(ValueError):
            RenderSettings(crf=60).validate()

    def test_bad_intro_mode(self):
        with self.assertRaises(ValueError):
            MusicSettings(intro_mode="loop").validate()

    def test_missing_duration(self):
        with self.assertRaises(ValueError):
            plan_render("bg.png", seg("ep.m4a", None), "ep.mp4", RenderSettings(), MusicSettings())

    def test_from_dict_ignores_unknown_keys(self):
        r = RenderSettings.from_dict({"fps": "4", "crf": "20", "bogus": 1})
        self.assertEqual((r.fps, r.crf), (4, 20))



LOUDNORM = "loudnorm=I=-16:TP=-1.5:LRA=11"


class LoudnormTest(unittest.TestCase):
    def test_off_by_default_keeps_copy_fast_path(self):
        self.assertFalse(RenderSettings().loudnorm)
        plan = plan_render("bg.png", seg("ep.m4a", 5.0), "ep.mp4", RenderSettings(), MusicSettings())
        self.assertNotIn(LOUDNORM, " ".join(plan.cmd))

    def test_narration_only_normalised_and_encoded(self):
        plan = plan_render("bg.png", seg("ep.m4a", 5.0), "ep.mp4", RenderSettings(loudnorm=True), MusicSettings())
        cmd = plan.cmd
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "aac")
        f = filter_of(cmd)
        self.assertIn(f"[1:a]{LOUDNORM},aresample=48000[a]", f)
        self.assertEqual(cmd[cmd.index("-map", cmd.index("-map") + 1) + 1], "[a]")
        self.assertEqual(plan.total_duration, 5.0)

    def test_whole_programme_normalised_once(self):
        plan = plan_render("bg.png", seg("ep.m4a", 5.0), "ep.mp4", RenderSettings(loudnorm=True), MusicSettings(),
                           intro=seg("in.mp3", 30.0, "mp3"), outro=seg("out.mp3", 10.0, "mp3"))
        f = filter_of(plan.cmd)
        self.assertEqual(f.count("loudnorm"), 1)
        self.assertIn(f"concat=n=3:v=0:a=1[cat];[cat]{LOUDNORM},aresample=48000[a]", f)

    def test_from_dict_bool(self):
        self.assertTrue(RenderSettings.from_dict({"loudnorm": True}).loudnorm)
        self.assertFalse(RenderSettings.from_dict({"loudnorm": "false"}).loudnorm)
        self.assertFalse(RenderSettings.from_dict({"loudnorm": 0}).loudnorm)



class TimelineTest(unittest.TestCase):
    def test_intro_clip_gap_and_outro(self):
        m = MusicSettings(intro_seconds=20, gap_seconds=0.5)
        tl = audio_timeline(600.0, m, intro=45.0, outro=90.0)
        self.assertEqual(tl, [("intro", 0.0, 20.0), ("main", 20.5, 600.0), ("outro", 621.0, 90.0)])

    def test_matches_plan_total(self):
        m = MusicSettings(intro_seconds=20, gap_seconds=0.5)
        plan = plan_render("bg.png", seg("ep.m4a", 600.0), "ep.mp4", RenderSettings(), m,
                           intro=seg("in.mp3", 45.0, "mp3"), outro=seg("out.mp3", 90.0, "mp3"))
        role, start, length = audio_timeline(600.0, m, intro=45.0, outro=90.0)[-1]
        self.assertAlmostEqual(start + length, plan.total_duration)

    def test_full_intro_and_narration_only(self):
        self.assertEqual(audio_timeline(10.0, MusicSettings(intro_mode="full", gap_seconds=0), intro=30.0),
                         [("intro", 0.0, 30.0), ("main", 30.0, 10.0)])
        self.assertEqual(audio_timeline(10.0, MusicSettings()), [("main", 0.0, 10.0)])


if __name__ == "__main__":
    unittest.main()
