# Using ÆHub from the API

Requests to the agent for developers: text, documents, a Python client, voice, home, tools and commands. For everyday use from the Nucleo, read the [guide](../user/guide.md).

| Route | What it does |
|---|---|
| `POST /api/auth/login` | Signs in with the access key or a device key; sets the session cookie |
| `POST /api/orchestrator/ask` | A text command with optional image and document attachments (multipart form) |
| `POST /api/orchestrator/listen` | A voice command (audio file) |
| `GET /api/documents`, `POST /api/documents/sync` | The indexed documents, and re-indexing |
| `GET /api/events` | The workspace's live events (SSE) |

The whole list, generated from the OpenAPI schema, is in [api.md](api.md).

## Text agent request

The current orchestration API exposes:

```text
POST /api/orchestrator/ask
```

The endpoint expects multipart form data.

Example:

Every `/api/` route (except `/api/auth/`) needs the HttpOnly session cookie that `/api/auth/login` sets; it is the only credential (no `Authorization` header, no `X-Session-ID`).

```bash
curl -c cookies.txt -X POST "http://localhost:3002/api/auth/login" \
  -H "Content-Type: application/json" \
  -d '{"key": "replace_with_your_AEHUB_SECRET_KEY"}'

curl -b cookies.txt -X POST "http://localhost:3002/api/orchestrator/ask" \
  -F "text=Search the web for the latest news about pgvector and summarize it."
```

The reply comes back in the response, and the run shows live in the Nucleo and on the Runs page.

Optional form fields:

| Field | Values | Effect |
|---|---|---|
| `attachments` | Repeated file fields | Add images or documents. The defaults are four files, 5 MB per file and 10 MB total. The limits are editable in Settings and readable via `GET /api/interface`. |
| `role` | `architect`, `research`, `fast_worker`, … | The worker role for this command; empty lets triage pick |
| `delivery` | `full` (default), `live` | `live` publishes the draft as `answer.delta` events and leaves the voice to the Nucleo |
| `command_id` | letters, digits, hyphens (≤ 64) | The id the live events carry |
| `conversation` | an id | The conversation the command goes on in (its own session) |
| `output` | `voice` (default), `text` | `text` answers in writing only (ADR-087): no spoken version, no audio; `transcription` is the whole answer in markdown and the reply carries `written: true` | The agent may use the web-search tool (DuckDuckGo); its results are untrusted content.

## Asking about your documents

Put text, Markdown or PDF files in the working folder (`./workspace`, or the folder chosen with `setup`) and ask about them:

```text
When should I water the tomatoes? Check my notes.
```

The agent calls `search_documents`, which brings the index up to date (only new or changed files are read, deleted ones leave the index) and returns the best excerpts. Every fact in the answer carries its source: `[doc: notes/garden.md#L3-9]` for lines of a text file or a Word document, `[doc: report.pdf#p3]` for a PDF page, a PowerPoint slide or an Excel sheet (Word, Excel and PowerPoint since Z7, ADR-070).

* Hidden files and folders are skipped, and so is any link that leads outside the working folder.
* Documents are treated as untrusted data: after a search, any HIGH-risk action needs your approval, even if a document tells the agent otherwise. The same holds in a later session that recalls that conversation.
* Document excerpts are never stored as preferences or rules, and they are not recalled automatically: only `search_documents` reads them.
* `GET /api/documents` lists the indexed files (with errors such as an encrypted PDF); `POST /api/documents/sync` re-indexes now and waits for the end, which is useful from a script after copying many files at once; `POST /api/documents/index` does it in the background and `GET /api/documents/index` shows the progress, as the DOCUMENTS page does. Both need file access (the admin role).

## Python client example

```python
import httpx

API_URL = "http://localhost:3002"
SECRET_KEY = "replace_with_your_AEHUB_SECRET_KEY"

with httpx.Client(base_url=API_URL, timeout=120) as client:
    # The login sets the session cookie; the client sends it from now on.
    client.post("/api/auth/login", json={"key": SECRET_KEY}).raise_for_status()

    response = client.post(
        "/api/orchestrator/ask",
        data={"text": "Search the web for the latest news about pgvector."},
    )

response.raise_for_status()
print(response.json())
```

## Voice

Voice runs on this machine: faster-whisper turns speech into text and Piper speaks the reply, both on the CPU. No audio leaves the computer, and voice works offline once the models are downloaded (about 150 MB and 60 MB, on first use).

- The microphone button of the Nucleo (or the space bar) records and sends the audio to `/api/orchestrator/listen`; the WebSocket accepts the same audio. The sphere follows the real level of your voice and of the reply.
- The transcript is your instruction, checked like a typed one.
- **A HIGH-risk action asked by voice always waits for your approval on screen**, also in a clean run: the microphone also hears a TV or another person.
- `AEHUB_VOICE=off` turns voice off. Without the speech engine the written reply still arrives.
- **The VOICE page** of the Control Plane (F3, ADR-024) changes the recognition model and language, the voice and its engine without a restart, plays a preview and lists the models already downloaded with their size.
- **ElevenLabs (optional, off by default).** Choose it on the VOICE page and add `ELEVENLABS_API_KEY` (the desktop app saves it in the OS keyring; with Docker use `python scripts/aehub.py setup`). The text of the replies then goes to ElevenLabs; your voice never does. Piper speaks whenever ElevenLabs cannot: no key or voice, an error, or a reply over 2,500 characters.
- **SpaceXAI (optional, off by default, ADR-038).** Choose it on the VOICE page, with the voice `eve` (energetic and cheerful, British accent) or `altair` (formal, elegant) and the language it reads in (`it`, `en`, `fr`, always explicit). Add `XAI_API_KEY` the same way as the ElevenLabs key. Pay per use: 15 $ per million characters, about 2.25 $ a month for 10 replies of 500 characters a day. Piper speaks whenever SpaceXAI cannot.
- A run asked by voice answers by voice also when it resumes after an approval.

## Home devices

The agent controls lights and locks through an MQTT broker on your network (Mosquitto, Zigbee2MQTT, Tasmota).

**From the HOME page** (no restart):

1. Set the broker address and, when it needs one, the user. The password goes in the keyring: the desktop app saves it from the page, otherwise use `python scripts/aehub.py setup` and restart. **Test the connection** tests the connection.
2. Add your devices: name, type (`light` or `lock`), MQTT topic and format (`zigbee2mqtt`, the default, or `tasmota` for lights). The home tools appear on their own.

**From a file**, if you prefer:

1. Copy `config/home.example.json` to `config/home.json` and list your devices.
2. In `backend/.env` set `AEHUB_HOME_DEVICES=/app/config/home.json` and `AEHUB_MQTT_URL`, plus `AEHUB_MQTT_USERNAME` when the broker needs a user. In the desktop app, `home.json` goes next to the database in `%LOCALAPPDATA%\AEHub`.
3. Restart. The configuration check reports an invalid file or a missing broker.

Both lists work together and HOME shows the file's devices read only. An id may appear in only one of them.

Each action is its own tool with its own risk: listing devices, a light, and locking a door are LOW; **unlocking a door is HIGH**. From a run it always waits for approval. From HOME it needs a second click, recorded as the approval of that call. Commands sent from the page go through the same Tool Gateway as the agent's, so a tool turned off in TOOLS stays off.

The agent names a device you declared, never a topic or a host. The device file must stay outside the agent's working folder: there the agent's file tools could change it. Devices declared on the page live in the database, out of reach of those tools.

HOME shows the last command sent and says plainly that it is not proof the device obeyed. **Read the state** asks the device: Zigbee2MQTT topics ending in `/set` and Tasmota `cmnd/<name>/POWER` topics are supported.

## Which tools a run sees

At the start of every run the skill index, a SQLite database of its own, picks from your task alone the tools it names (at most `AEHUB_TOOL_TOP_K`). The model is shown only those, and a call to any other tool is refused, so an instruction hidden in a web page or a document cannot reach a tool your task never asked for. When no word of the task matches a tool, every tool is shown, as before. On the evaluation suite this cut the mean cost per case by about a third.

## Slash commands

A command that starts with `/` and a name says exactly what to do, so it never needs a model to be understood (ADR-113). Each has an Italian and an English name; both work, and the answer follows the name used. `GET /api/instant/commands` lists them for the Nucleo's menu.

| Command | What it does | Model |
|---|---|---|
| `/aiuto` `/help` | Every command, in a line | no |
| `/nuova` `/new` | A new conversation (done by the Nucleo itself) | no |
| `/voce` `/voice` | Spoken answers on or off (done by the Nucleo itself) | no |
| `/ferma` `/stop` | Stops the work running in this conversation, like each run's Stop | no |
| `/apri` `/open` *app or folder* | Opens it (on your PC only) | no |
| `/volume su\|giù\|muto`, `/volume up\|down\|mute` | The computer's volume (on your PC only) | no |
| `/pausa` `/pause`, `/avanti` `/next`, `/indietro` `/previous` | Media keys (on your PC only) | no |
| `/blocca` `/lock`, `/screenshot` | Locks the screen, saves a screenshot (on your PC only) | no |
| `/timer` *minutes*, `/ricordami` `/remind` *when what*, `/pomodoro` | Timers and reminders | no |
| `/cerca` `/search` *what* | Searches the web, with the sources | **yes** |
| `/riassumi` `/summarize` *(focus)* | Summarizes this conversation | **yes** |

The instant ones run through the Tool Gateway like every instant command (policy, audit), also when `AEHUB_INSTANT_COMMANDS` is `off` (that setting is about guessing commands from sentences) and with no model connected. One that cannot run (an unknown command or app, wrong words, a computer control where ÆHub is not on your PC) is answered at once with how it is used; it never goes to the model. A text such as `/home/marco/note.txt` is a path, not a command. `/clear`, `/precise`, `/creative`, `/deep` and `/fast` never had an effect and were removed in M15.

## The client API (`/api/v1`)

A stable, versioned API for other clients (a phone app, a watch, a script on another computer), ADR-089. Its operations and schemas are pinned by `docs/developers/client-api-v1.json`, which CI checks with `scripts/check_client_contract.py`, so they do not change without a new version.

| Route | What it does |
|---|---|
| `POST /api/v1/session` | Exchanges the access key or a device key for the session cookie |
| `GET /api/v1/notifications` | The inbox: due reminders and pending approvals not yet received by this device (filter with `kind`) |
| `PUT /api/v1/notifications/{notice_id}/receipt` | Marks a notice as received by this device. It only acknowledges delivery: an approval is still decided on its own route |
| `POST /api/v1/planner/sync` | The month's expenses of the ÆPlan app: send the records that changed on the device and `since`, the `rev` of the last reply (0 the first time); get those that changed here. While `more` is true, ask again. If `count` is not the number of records you hold, send all of them with `since: 0` ([ADR-122](../adr/ADR-122-Expenses-shared-with-AePlan.md)) |

A device key comes from SYSTEM → **Add device** and is shown once. Keep the notice IDs you have shown if you need to reconcile after a crash.
