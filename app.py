import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field


logger = logging.getLogger(__name__)
app = FastAPI(title="Hindi Shorts Studio")
STATIC_DIR = Path(__file__).parent / "static"


class Scene(BaseModel):
    visual: str = Field(min_length=1)
    dialogue: str = Field(min_length=1)


class DraftContent(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    premise: str = Field(min_length=1, max_length=500)
    hook: str = Field(min_length=1, max_length=300)
    script: str = Field(min_length=1, max_length=5000)
    scenes: list[Scene] = Field(min_length=1, max_length=8)
    caption: str = Field(min_length=1, max_length=1000)
    hashtags: list[str] = Field(default_factory=list, max_length=15)
    audio_notes: str = Field(default="", max_length=500)


class GenerateRequest(BaseModel):
    topic: Optional[str] = Field(default=None, max_length=300)
    locale: str = Field(default="colloquial Hindi", min_length=1, max_length=80)


class DraftRecord(DraftContent):
    id: str
    status: str
    created_at: str
    updated_at: str


def database_path() -> Path:
    return Path(os.environ.get("DATABASE_PATH", "data/shorts.db"))


@contextmanager
def connect_db() -> Iterator[sqlite3.Connection]:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS drafts (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                premise TEXT NOT NULL,
                hook TEXT NOT NULL,
                script TEXT NOT NULL,
                scenes TEXT NOT NULL,
                caption TEXT NOT NULL,
                hashtags TEXT NOT NULL,
                audio_notes TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('draft', 'approved', 'rejected')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        with connection:
            yield connection
    finally:
        connection.close()


def serialize_draft(row: sqlite3.Row) -> DraftRecord:
    return DraftRecord(
        id=row["id"],
        title=row["title"],
        premise=row["premise"],
        hook=row["hook"],
        script=row["script"],
        scenes=json.loads(row["scenes"]),
        caption=row["caption"],
        hashtags=json.loads(row["hashtags"]),
        audio_notes=row["audio_notes"],
        status=row["status"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def save_draft(content: DraftContent) -> DraftRecord:
    now = datetime.now(timezone.utc).isoformat()
    record_id = str(uuid4())
    with connect_db() as connection:
        connection.execute(
            """
            INSERT INTO drafts (
                id, title, premise, hook, script, scenes, caption, hashtags,
                audio_notes, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'draft', ?, ?)
            """,
            (
                record_id,
                content.title,
                content.premise,
                content.hook,
                content.script,
                json.dumps([scene.model_dump() for scene in content.scenes], ensure_ascii=False),
                content.caption,
                json.dumps(content.hashtags, ensure_ascii=False),
                content.audio_notes,
                now,
                now,
            ),
        )
        row = connection.execute("SELECT * FROM drafts WHERE id = ?", (record_id,)).fetchone()
    return serialize_draft(row)


def generate_content(request: GenerateRequest) -> DraftContent:
    api_key = os.environ.get("LLM_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="AI generation is not configured. Set LLM_API_KEY and LLM_MODEL first.",
        )

    endpoint = os.environ.get("LLM_BASE_URL", "https://api.openai.com/v1/chat/completions")
    model = os.environ.get("LLM_MODEL")
    if not model:
        raise HTTPException(status_code=503, detail="AI generation is not configured. Set LLM_MODEL.")

    topic_instruction = (
        f"Use this topic as a starting point: {request.topic}"
        if request.topic
        else "Choose a fresh, everyday comedy premise; do not claim it is a verified current trend."
    )
    system_prompt = (
        "Create original, short-form comedy content in natural spoken Hindi. "
        "Use familiar local expressions and idioms naturally, without targeting protected groups. "
        "Do not copy any existing creator's script, footage, or distinctive character. "
        "Plan visuals that can be made with original or properly licensed assets. "
        "Return only a JSON object with title, premise, hook, script, scenes "
        "(an array of objects with visual and dialogue), caption, hashtags (array), and audio_notes."
    )
    user_prompt = (
        f"Locale/style: {request.locale}. {topic_instruction} "
        "Make it suitable for a 20-45 second vertical video with 3-6 scenes. "
        "Keep dialogue concise and the ending funny."
    )
    payload = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.8,
        }
    ).encode("utf-8")
    http_request = Request(
        endpoint,
        data=payload,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(http_request, timeout=60) as response:
            response_body = json.loads(response.read().decode("utf-8"))
        message = response_body["choices"][0]["message"]["content"]
        if isinstance(message, list):
            message = "".join(part.get("text", "") for part in message if isinstance(part, dict))
        if not isinstance(message, str):
            raise ValueError("AI response content must be text.")
        cleaned = message.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        return DraftContent.model_validate_json(cleaned)
    except HTTPError as error:
        logger.error("AI provider returned HTTP %s", error.code)
        raise HTTPException(status_code=502, detail="AI provider request failed.") from error
    except URLError as error:
        logger.error("AI provider connection failed: %s", error.reason)
        raise HTTPException(status_code=502, detail="Could not connect to the AI provider.") from error
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as error:
        logger.exception("AI provider returned an invalid draft response")
        raise HTTPException(status_code=502, detail="AI provider returned an invalid draft.") from error


def get_draft_or_404(connection: sqlite3.Connection, draft_id: str) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Draft not found.")
    return row


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/drafts", response_model=list[DraftRecord])
def list_drafts() -> list[DraftRecord]:
    with connect_db() as connection:
        rows = connection.execute("SELECT * FROM drafts ORDER BY created_at DESC").fetchall()
    return [serialize_draft(row) for row in rows]


@app.post("/api/drafts", response_model=DraftRecord, status_code=201)
def create_draft(content: DraftContent) -> DraftRecord:
    return save_draft(content)


@app.post("/api/drafts/generate", response_model=DraftRecord, status_code=201)
def generate_draft(request: GenerateRequest) -> DraftRecord:
    return save_draft(generate_content(request))


@app.put("/api/drafts/{draft_id}", response_model=DraftRecord)
def update_draft(draft_id: str, content: DraftContent) -> DraftRecord:
    with connect_db() as connection:
        row = get_draft_or_404(connection, draft_id)
        if row["status"] != "draft":
            raise HTTPException(status_code=409, detail="Only drafts can be edited.")
        connection.execute(
            """
            UPDATE drafts SET title = ?, premise = ?, hook = ?, script = ?, scenes = ?,
                caption = ?, hashtags = ?, audio_notes = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                content.title,
                content.premise,
                content.hook,
                content.script,
                json.dumps([scene.model_dump() for scene in content.scenes], ensure_ascii=False),
                content.caption,
                json.dumps(content.hashtags, ensure_ascii=False),
                content.audio_notes,
                datetime.now(timezone.utc).isoformat(),
                draft_id,
            ),
        )
        updated = get_draft_or_404(connection, draft_id)
    return serialize_draft(updated)


def transition_draft(draft_id: str, new_status: str) -> DraftRecord:
    with connect_db() as connection:
        row = get_draft_or_404(connection, draft_id)
        if row["status"] != "draft":
            raise HTTPException(status_code=409, detail="Only drafts can be approved or rejected.")
        connection.execute(
            "UPDATE drafts SET status = ?, updated_at = ? WHERE id = ?",
            (new_status, datetime.now(timezone.utc).isoformat(), draft_id),
        )
        updated = get_draft_or_404(connection, draft_id)
    return serialize_draft(updated)


@app.post("/api/drafts/{draft_id}/approve", response_model=DraftRecord)
def approve_draft(draft_id: str) -> DraftRecord:
    return transition_draft(draft_id, "approved")


@app.post("/api/drafts/{draft_id}/reject", response_model=DraftRecord)
def reject_draft(draft_id: str) -> DraftRecord:
    return transition_draft(draft_id, "rejected")
