import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from integrations import IntegrationError, publish_instagram, research_youtube


class FakeResponse:
    def __init__(self, value):
        self.value = json.dumps(value).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return self.value


class YouTubeResearchTests(unittest.TestCase):
    @patch.dict(os.environ, {"YOUTUBE_API_KEY": "test-key"})
    @patch("integrations.urlopen")
    def test_searches_and_ranks_recent_public_videos(self, urlopen):
        recently_published = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        older_published = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
        urlopen.side_effect = [
            FakeResponse(
                {
                    "items": [
                        {"id": {"videoId": "recent"}},
                        {"id": {"videoId": "older"}},
                    ]
                }
            ),
            FakeResponse(
                {
                    "items": [
                        {
                            "id": "recent",
                            "snippet": {
                                "title": "Recent topic",
                                "channelTitle": "Channel A",
                                "publishedAt": recently_published,
                            },
                            "statistics": {"viewCount": "1000"},
                        },
                        {
                            "id": "older",
                            "snippet": {
                                "title": "Older topic",
                                "channelTitle": "Channel B",
                                "publishedAt": older_published,
                            },
                            "statistics": {"viewCount": "5000"},
                        },
                    ]
                }
            ),
        ]

        results = research_youtube("chai")

        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(results[0]["video_id"], "recent")
        self.assertEqual(results[0]["url"], "https://www.youtube.com/watch?v=recent")
        self.assertGreater(results[0]["views_per_day"], results[1]["views_per_day"])


class InstagramPublishingTests(unittest.TestCase):
    @patch.dict(
        os.environ,
        {
            "META_ACCESS_TOKEN": "test-token",
            "META_IG_USER_ID": "ig-user",
            "META_GRAPH_API_VERSION": "v99.0",
        },
    )
    @patch("integrations.urlopen")
    @patch("integrations._request_json")
    def test_resumable_reel_upload_publishes_only_after_processing(
        self,
        request_json,
        urlopen,
    ):
        request_json.side_effect = [
            {"id": "container-id"},
            {"status_code": "FINISHED"},
            {"id": "published-id"},
        ]
        urlopen.return_value = FakeResponse({"success": True})

        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "preview.mp4"
            video_path.write_bytes(b"mock-mp4")
            published_id = publish_instagram(str(video_path), "caption")

        self.assertEqual(published_id, "published-id")
        self.assertEqual(request_json.call_count, 3)
        upload_request = urlopen.call_args.args[0]
        self.assertIn("rupload.facebook.com/ig-api-upload/v99.0/container-id", upload_request.full_url)
        self.assertEqual(upload_request.get_header("Authorization"), "OAuth test-token")

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_api_key_is_an_explicit_configuration_error(self):
        with self.assertRaises(IntegrationError) as raised:
            research_youtube(None)
        self.assertEqual(raised.exception.status_code, 503)
        self.assertIn("YOUTUBE_API_KEY", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
