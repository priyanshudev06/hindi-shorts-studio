# Hindi Shorts Studio

A local prototype for Hindi comedy Shorts/Reels:

1. Research recent public YouTube videos matching a topic.
2. Generate an original Hindi script from the topic and research signals.
3. Review and edit the script; approval is required before rendering.
4. Render a vertical, text-led MP4 with optional user-supplied audio.
5. Preview the final file and separately confirm before publishing.

The prototype uses official YouTube and Meta APIs. It does not download/reference other creators' media, provide a music library, or generate photorealistic video. The renderer creates original motion-card-style graphics from your script/storyboard. Use only audio you own or are licensed to use.
Requires Python 3.10 or later.

## Run locally (Windows)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python -m uvicorn app:app --reload
```

Open <http://127.0.0.1:8000>. The app reads `.env`; keep it local and never commit API keys, OAuth client files, or tokens. Restart the server after changing `.env`. The repository ignores `.env`, `secrets/`, and `data/`.

The video renderer uses FFmpeg's text-shaping support and a Devanagari font. Windows Nirmala UI is the default in `.env.example`; change `HINDI_FONT_PATH` if it is installed elsewhere. `imageio-ffmpeg` supplies the FFmpeg binary.

## Configure providers

Edit `.env` locally:

### OpenAI-compatible script generation

Set `LLM_API_KEY`, `LLM_MODEL`, and optionally `LLM_BASE_URL`. The default endpoint is OpenAI Chat Completions. Other providers must implement a compatible chat-completions request/response. Generated ideas are not live research unless you first use the YouTube research action.

### YouTube research

Set `YOUTUBE_API_KEY` from a Google Cloud project with YouTube Data API v3 enabled. Research searches recent public videos from India in Hindi and ranks the returned candidates by views/day. This is a lightweight signal, not a guarantee of what is trending or a full cross-platform trend feed. API quotas apply.

### YouTube publishing

1. Enable YouTube Data API v3 in Google Cloud.
2. Create an OAuth 2.0 **Desktop app** client and download its JSON into `secrets/youtube-client-secret.json` (or set `YOUTUBE_CLIENT_SECRETS_FILE`).
3. The first upload opens Google's OAuth consent page; the limited `youtube.upload` scope is cached under `data/`.
4. Start with `YOUTUBE_PRIVACY_STATUS=unlisted`; change to `public` only when ready.

An upload happens only when you preview a rendered video and confirm **Publish now**. The app does not schedule or auto-publish.

### Instagram Reels publishing

Requires a professional Instagram account and a Meta app configured for Facebook Login for Business / Instagram content publishing. Set:

- `META_ACCESS_TOKEN`
- `META_IG_USER_ID`
- `META_GRAPH_API_VERSION` (a currently supported version from your Meta app)

The app uses Meta's resumable Reels upload flow, then checks the media container before publishing. Meta app review, account/Page roles, permissions, two-factor requirements, and account eligibility can affect publishing.

## Video and audio

Rendering creates a 720x1280 vertical MP4 from the editable storyboard. Each scene becomes a designed card with its visual direction and dialogue. You can optionally upload one audio track: a licensed background music file (looped quietly) or your own voiceover. No music is fetched automatically, and the prototype does not synthesize voiceover.

The UI requires script approval before rendering and a separate confirmation before publishing. YouTube and Instagram results are recorded per platform so a successful publish is not silently repeated if the other platform fails.

## MCP

No MCP server is needed for this prototype: the app calls the chosen provider APIs directly. An MCP server can be added later if you want these actions exposed to an external MCP-compatible agent/client.

## Tests

```powershell
python -m unittest discover -s tests -v
```

## Official API references

- [YouTube Data API](https://developers.google.com/youtube/v3)
- [YouTube upload guide](https://developers.google.com/youtube/data/guides/uploading_a_video)
- [Meta Instagram content publishing](https://developers.facebook.com/documentation/instagram-platform/content-publishing)
- [Meta resumable uploads](https://developers.facebook.com/documentation/instagram-platform/content-publishing/resumable-uploads)
