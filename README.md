# Hindi Shorts Studio

A small Python MVP for drafting original Hindi comedy concepts and enforcing a human review step. Drafts are stored locally in SQLite. An approved draft is marked ready for the next production step; **this MVP does not render or publish videos**.

## Run on Windows

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app:app --reload
```

Open <http://127.0.0.1:8000>.

## Configure AI draft generation

The app uses an OpenAI-compatible chat-completions endpoint. Configure the provider in the same PowerShell session before starting the server:

```powershell
$env:LLM_API_KEY = "your-provider-key"
$env:LLM_MODEL = "your-model-name"
# Optional; defaults to https://api.openai.com/v1/chat/completions
$env:LLM_BASE_URL = "https://your-provider.example/v1/chat/completions"
python -m uvicorn app:app --reload
```

Do not commit credentials. Without `LLM_API_KEY` and `LLM_MODEL`, AI generation returns a clear configuration error; manual draft creation and the review workflow remain available.

The generator creates concepts from its prompt and an optional topic. It does **not** perform live trend research. The app does not fetch or reproduce the Instagram reference, and it asks for original scripts and rights-cleared asset directions.

## Approval workflow

- New drafts start in `draft` status.
- You can edit draft text, then approve or reject it.
- Only `draft` records can be edited or transitioned.
- Approval is persisted, but there is no video renderer, music licensing integration, or social publishing connector in this MVP. No post is sent to Instagram or YouTube.

The SQLite database defaults to `data/shorts.db`. Set `DATABASE_PATH` to use another location.

## Tests

```powershell
python -m unittest discover -s tests -v
```
