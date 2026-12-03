import os
import tempfile
import unittest

import imageio_ffmpeg

from video import render_video


class VideoRenderTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_output_dir = os.environ.get("VIDEO_OUTPUT_DIR")
        os.environ["VIDEO_OUTPUT_DIR"] = self.temp_dir.name

    def tearDown(self):
        if self.previous_output_dir is None:
            os.environ.pop("VIDEO_OUTPUT_DIR", None)
        else:
            os.environ["VIDEO_OUTPUT_DIR"] = self.previous_output_dir
        self.temp_dir.cleanup()

    def test_renders_vertical_hindi_mp4_with_expected_duration(self):
        output = render_video(
            "video-test",
            "चाय ब्रेक की मीटिंग",
            [{"visual": "ऑफिस में सब चाय का इंतज़ार कर रहे हैं", "dialogue": "चाय के बाद मिलते हैं!"}],
        )

        reader = imageio_ffmpeg.read_frames(str(output), pix_fmt="rgb24")
        metadata = next(reader)
        frame_count = sum(1 for _ in reader)

        self.assertEqual(metadata["size"], (720, 1280))
        self.assertEqual(metadata["fps"], 30.0)
        self.assertEqual(frame_count, 120)
        self.assertGreater(output.stat().st_size, 1000)


if __name__ == "__main__":
    unittest.main()
