import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import app as shorts_app


SAMPLE_DRAFT = {
    "title": "Chai Break Ka Meeting",
    "premise": "Office meeting mein chai break ko project bana dete hain.",
    "hook": "Boss ne bola quick meeting, par chai pehle aa gayi.",
    "script": "Boss: Quick meeting. Team: Chai ke baad? Boss: Meeting chai ke saath hi hai.",
    "scenes": [
        {"visual": "Office team ek chai ke cup ke aas-paas jama hai.", "dialogue": "Bas paanch minute ki meeting!"},
        {"visual": "Sab log calendar khol kar chai ka time book karte hain.", "dialogue": "Chai break ka invite bhej diya."},
    ],
    "caption": "Office mein chai bhi agenda ke saath aati hai.",
    "hashtags": ["HindiComedy", "OfficeHumor"],
    "audio_notes": "Use original voiceover; add only licensed background audio.",
}


class FakeResponse:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return self.value


class DraftWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_database_path = os.environ.get("DATABASE_PATH")
        os.environ["DATABASE_PATH"] = os.path.join(self.temp_dir.name, "test.db")
        self.client = TestClient(shorts_app.app)

    def tearDown(self):
        self.client.close()
        if self.previous_database_path is None:
            os.environ.pop("DATABASE_PATH", None)
        else:
            os.environ["DATABASE_PATH"] = self.previous_database_path
        self.temp_dir.cleanup()

    def test_approval_is_required_and_final(self):
        created = self.client.post("/api/drafts", json=SAMPLE_DRAFT)
        self.assertEqual(created.status_code, 201)
        draft_id = created.json()["id"]
        self.assertEqual(created.json()["status"], "draft")

        approved = self.client.post(f"/api/drafts/{draft_id}/approve")
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["status"], "approved")

        second_approval = self.client.post(f"/api/drafts/{draft_id}/approve")
        self.assertEqual(second_approval.status_code, 409)

        edit_after_approval = self.client.put(f"/api/drafts/{draft_id}", json=SAMPLE_DRAFT)
        self.assertEqual(edit_after_approval.status_code, 409)

    def test_ai_generation_fails_explicitly_without_credentials(self):
        os.environ.pop("LLM_API_KEY", None)
        response = self.client.post("/api/drafts/generate", json={"topic": "chai"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("LLM_API_KEY", response.json()["detail"])

    def test_youtube_research_requires_api_key(self):
        os.environ.pop("YOUTUBE_API_KEY", None)
        response = self.client.post("/api/research/youtube", json={"topic": "chai"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("YOUTUBE_API_KEY", response.json()["detail"])

    @patch("app.research_youtube")
    def test_youtube_research_returns_public_signals(self, research_youtube):
        research_youtube.return_value = [
            {
                "video_id": "example123",
                "title": "Hindi comedy",
                "channel": "Example",
                "published_at": "2026-12-01T00:00:00Z",
                "views": 12000,
                "views_per_day": 6000,
                "url": "https://www.youtube.com/watch?v=example123",
            }
        ]

        response = self.client.post("/api/research/youtube", json={"topic": "chai"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("not a verified trend ranking", response.json()["notice"])
        self.assertEqual(response.json()["sources"][0]["views_per_day"], 6000)

    @patch("app.generate_content")
    def test_generated_draft_is_saved_for_review(self, generate_content):
        generate_content.return_value = shorts_app.DraftContent.model_validate(SAMPLE_DRAFT)

        response = self.client.post("/api/drafts/generate", json={"topic": "chai"})

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["status"], "draft")
        self.assertEqual(response.json()["title"], SAMPLE_DRAFT["title"])
        self.assertEqual(len(self.client.get("/api/drafts").json()), 1)

    @patch.dict(os.environ, {"LLM_API_KEY": "test-key", "LLM_MODEL": "test-model"})
    @patch("app.urlopen")
    def test_openai_compatible_generation_preserves_research_sources(self, urlopen):
        source = {
            "video_id": "sample123",
            "title": "Public video topic signal",
            "channel": "Example channel",
            "published_at": "2026-12-01T00:00:00Z",
            "views": 5000,
            "views_per_day": 2500,
            "url": "https://www.youtube.com/watch?v=sample123",
        }
        provider_response = {"choices": [{"message": {"content": json.dumps(SAMPLE_DRAFT)}}]}
        urlopen.return_value = FakeResponse(json.dumps(provider_response).encode("utf-8"))

        response = self.client.post(
            "/api/drafts/generate",
            json={"topic": "chai", "research_sources": [source]},
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["research_sources"][0]["video_id"], "sample123")
        request = urlopen.call_args.args[0]
        request_payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(request_payload["response_format"]["type"], "json_object")
        self.assertIn("Public YouTube topic signals", request_payload["messages"][1]["content"])

    def test_render_requires_approved_script(self):
        created = self.client.post("/api/drafts", json=SAMPLE_DRAFT)
        response = self.client.post(f"/api/drafts/{created.json()['id']}/render")
        self.assertEqual(response.status_code, 409)

    def test_publish_requires_a_separate_confirmation(self):
        response = self.client.post(
            "/api/drafts/not-a-real-id/publish",
            json={"platforms": ["youtube"], "confirm": False},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Explicit confirmation", response.json()["detail"])

    def test_audio_upload_requires_approved_script(self):
        created = self.client.post("/api/drafts", json=SAMPLE_DRAFT)
        response = self.client.post(
            f"/api/drafts/{created.json()['id']}/audio",
            files={"audio": ("track.mp3", b"fake-audio", "audio/mpeg")},
        )
        self.assertEqual(response.status_code, 409)

    def test_existing_database_schema_is_migrated(self):
        database_path = os.environ["DATABASE_PATH"]
        now = "2026-12-03T00:00:00+00:00"
        connection = sqlite3.connect(database_path)
        with connection:
            connection.execute(
                """
                CREATE TABLE drafts (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, premise TEXT NOT NULL,
                    hook TEXT NOT NULL, script TEXT NOT NULL, scenes TEXT NOT NULL,
                    caption TEXT NOT NULL, hashtags TEXT NOT NULL, audio_notes TEXT NOT NULL,
                    status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT INTO drafts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "existing-draft",
                    SAMPLE_DRAFT["title"],
                    SAMPLE_DRAFT["premise"],
                    SAMPLE_DRAFT["hook"],
                    SAMPLE_DRAFT["script"],
                    json.dumps(SAMPLE_DRAFT["scenes"], ensure_ascii=False),
                    SAMPLE_DRAFT["caption"],
                    json.dumps(SAMPLE_DRAFT["hashtags"]),
                    SAMPLE_DRAFT["audio_notes"],
                    "draft",
                    now,
                    now,
                ),
            )
        connection.close()

        response = self.client.get("/api/drafts")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[0]["id"], "existing-draft")
        self.assertFalse(response.json()[0]["has_video"])
        self.assertEqual(response.json()[0]["research_sources"], [])


if __name__ == "__main__":
    unittest.main()
