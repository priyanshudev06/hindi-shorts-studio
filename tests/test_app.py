import os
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

    @patch("app.generate_content")
    def test_generated_draft_is_saved_for_review(self, generate_content):
        generate_content.return_value = shorts_app.DraftContent.model_validate(SAMPLE_DRAFT)

        response = self.client.post("/api/drafts/generate", json={"topic": "chai"})

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["status"], "draft")
        self.assertEqual(response.json()["title"], SAMPLE_DRAFT["title"])
        self.assertEqual(len(self.client.get("/api/drafts").json()), 1)


if __name__ == "__main__":
    unittest.main()
