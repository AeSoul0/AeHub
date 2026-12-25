# Using ÆHub: the guide

ÆHub is an assistant that works on your own computer: you ask it something by voice or in writing, and Aurora (its engine) does it with the tools you gave it. Before doing anything risky, it asks you.

This guide is for everyday use. To install it, read the [README](../../README.md) or [installation](installation.md). The pictures are the real pages, captured by `python scripts/screenshots.py`.

**To start it:** open **ÆHub** from the Start menu (Windows) or the apps menu (Fedora); closing the window stops it. With Docker on Windows, double-click `AEHub.cmd` or the **ÆHub** icon it puts on the desktop; `AEHub.cmd -Stop` stops it.

```mermaid
flowchart LR
    You -- "voice or text" --> N[Nucleo]
    N --> I{Simple command?}
    I -- yes --> Q[Instant: done in milliseconds]
    I -- no --> A[Aurora: plans, uses tools]
    A --> R{Risky action?}
    R -- yes --> Y[Asks you: yes or no]
    R -- no --> T[Does it]
    Y --> T
    T --> C{Needs a Critic check?}
    C -- no --> N
    C -- yes --> V{Review outcome}
    V -- accepted --> N
    V -- retry --> A
    V -- "low risk, unverified" --> U[Answer with a warning] --> N
    V -- "failed" --> X[Run stops]
```

---

## 1. The two screens

| Screen | What is there |
|---|---|
| **The Nucleo** (the home page) | Where you talk to Aurora. The sphere in the middle changes while it listens, thinks, uses a tool or answers. On the left, the **conversation**; on the right, the **events** and the **runs**: every command is a run, with its cost and its time |
| **The Control Plane** (top right, "Control Plane") | The settings and the control pages: APPROVALS, RUNS, TOOLS, VOICE, MEMORY, DOCUMENTS, SETTINGS and the others |

The desktop app signs you in by itself. With Docker you sign in with the **access key**: `python scripts/aehub.py login-key` prints it, or in a codespace `bash scripts/codespace.sh key`.

![The Nucleo: the sphere in the middle, the conversation on the left, events and runs on the right](../images/nucleo.jpg)

At the first start the Control Plane takes you to the **First run**: language, the key of a model provider, folders and voice, in three steps.

![The first run: the language and the providers' keys](../images/first-run.jpg)

---

## 2. Talking to Aurora

| How | What to do |
|---|---|
| **In writing** | Type in the field at the bottom and press SEND |
| **With an attachment** | Click **+** beside the command field. Choose up to four images or documents, then send them with your question. |
| **By voice** | Press the microphone, or the space bar, speak, and press again to send |
| **Hands-free** | Choose a wake word on the VOICE page ("Hey Jarvis", "Alexa", "Hey Mycroft"). The Nucleo listens only for that word; after it, it records the command and stops by itself when you stop speaking. Before the word nothing is recorded or sent |

ÆHub voice works one recording at a time. The wake word is detected in the browser. When the recording ends, the browser uploads the complete clip, faster-whisper transcribes it locally, and Aurora handles the transcript as a text command. The Nucleo receives progress over server-sent events and plays the synthesized reply. GPT Live Voice uses a continuous two-way audio session. In ÆHub, interrupting playback by speaking starts a new recording. Use the run's Stop control to cancel work that is still in progress.

You can write while Aurora is still answering. What happens to that message is set in **Settings → Messages written while Aurora works**:

| Choice | What the message does |
|---|---|
| **queue** (default) | It waits in the **queue** above the command field and goes when the answer ends, one message after the other. In the queue you can edit a message, move it up or down, remove it, send them all at once as one message, or send one now as a note. Attachments stay with their message. |
| **steer** | It reaches the answer being written: Aurora reads it at her next step and takes it into account ("Sent to the answer being written"). A message with files, or one that arrives just as the answer ends, waits in the queue instead. |
| **parallel** | It starts its own answer at once: each command has its own "moon" around the sphere, and the answers arrive as they come. |

**Alt+Enter** sends with the other of queue and steer. The queue **pauses** (nothing goes until you press Resume) when you stop an answer, when one fails, when ÆHub restarts or when the page reloads: what is in it is kept in the browser and never lost.

Attachments support PNG, JPEG, WebP, PDF, Office documents and common text files. The defaults are four files, 5 MB per file and 10 MB per message. Change any of the three in **Settings → Message attachments**, or ask Aurora to change a specific limit and approve the change. Images need a model that reads them. When the model that would answer your message cannot read images, the Nucleo says so above the field before you send, naming the model; the model then gets only the image's name. ÆHub knows this only where the provider says it (OpenRouter, Mistral) or for the plans that cannot pass images on (Vibe, Gemini plan); for other models it says nothing. The models for the run receive the attachment content, and ÆHub keeps it with that run so you can retry it.

### Voice on or off

The speaker button beside the microphone switches the voice:

| | Voice on | Voice off |
|---|---|---|
| Answers | Also read aloud; the conversation shows the short spoken version | Written only: the **whole answer**, formatted (headings, lists, tables, code), growing word by word as Aurora writes it, with a cursor |
| Microphone and wake word | Active | Resting |
| Cost | — | Lower: no spoken version is written and no audio is made |

The switch is remembered in your browser. Aurora works the same way in both modes.

### Things it does at once, without thinking

Simple commands: they start in a moment, and the answer says "instant".

| Say or type | What happens |
|---|---|
| "Open Spotify", "open the Downloads folder" | Opens any app installed on your computer, or the folder, at once. Aurora opens on her own only the apps you list in SETTINGS → Apps: **Find my apps** adds them in a click |
| "Volume up", "pause", "next song" | The computer's media keys |
| "Lock the screen", "take a screenshot" | Locks the PC, saves a screenshot in the working folder |
| "5-minute timer", "remind me at 6 pm to call Marco" | When it is due, the Nucleo rings and, if you are in another window, a notification arrives |
| "Start a Pomodoro", "Avvia un pomodoro" | Start 25 minutes of focus followed by a 5-minute break. ÆHub alerts you at the end of each phase. Include both durations in your request if you want to customize them. |
| "Turn on the kitchen light" | The home devices set up in HOME |
| "I spent 6.50 on lunch", "how much is left this month?" | Your expenses in the ÆPlan app, once it is [connected](#your-expenses-in-the-æplan-app) |

In the Codespace the computer's commands (apps, volume, screen) are not there, because ÆHub is not on your PC.

**Slash commands.** Type **/** in the command field: a menu lists the commands, and the arrows, Enter and Tab choose one. `/timer 10`, `/apri Spotify`, `/volume su`, `/ricordami alle 18 di uscire`, `/ferma`, `/nuova` and the others work at once, **even with no model connected**; the English names (`/open`, `/remind`, `/stop`, `/new`...) work too. Only `/cerca` and `/riassumi` use the model, and the menu marks them, with a line saying why the model may not answer when it is not ready. `/aiuto` lists them all.

### Things it reasons about

The engine usually asks a second model, the Critic, to check the answer. By default, simple answers can skip this step if the context is trusted and the tools only read data. Set `AEHUB_CRITIC_SIMPLE=check` to request a review for those answers too. A read-only diagnosis of a failed run skips review so it can explain a problem with the Critic itself.

- **Questions and searches:** "What's the weather in Lisbon this weekend?", "find the latest news about…".
- **Your documents:** "What does the contract say about the rent?". It answers with its sources cited; click a citation to read the passage.
- **Your files:** "Find October's invoices", "summarise the meeting PDF", "move the old photos to Archive".
- **Writing files:** Ask Aurora to create a named text file in the working folder or another allowed folder. Ask to edit an existing file, then approve the proposed replacement. The permission applies to the request that names the action.
- **Calendar and mail**, if you connected Google (section 7): "What do I have tomorrow?", "add dentist on Thursday at 3 pm", "is there an email from Anna?".
- **Long tasks:** "Find the invoices, summarise them and write a report". Aurora first writes a **plan** in steps. In the RUNS pane you see each step: to do, in progress, done. If the plan's estimate is over the limits you chose, it asks before starting.

While the model writes, the answer appears as a **draft**. The Critic can accept it, ask for a revision or stop the run.

**Unverified answers.** If the Critic cannot check the answer after a second try, or still requests changes on the last attempt, Aurora can deliver the answer with a warning. This requires trusted context and only read-only tools. With voice on, you hear the warning and see it in the conversation. The full answer in **RUNS** includes it too. Check the facts before relying on the answer. Aurora keeps it out of long-term memory.

An explicit failure stops the run. Aurora also withholds an unverified answer if the run read untrusted content such as an attachment or used a tool that could make changes.

**The full answer and the spoken answer.** With the voice on, for a calculation, code, a table or a long job, the conversation keeps (and the voice reads) only the outcome in a few sentences; the full answer, with every step, is in the run's history: the link "Full answer, step by step, in the run's history" opens it. For a simple question ("who are you?") the two are the same. For a long task Aurora says "Working on it." at once, then each step of the plan ("Step 2 of 4: …"), never stopping halfway through a sentence.

---

## 3. Approvals

Risky actions (deleting or overwriting a file, sending an email, opening a lock, running a command) **stop until you decide**.

- Aurora asks a short question, for example "May I delete old.txt? Yes or no.".
- Answer **"yes"** or **"no"**, by voice or in writing, or use the buttons in the Nucleo or on the APPROVALS page.
- To **delete or overwrite** a file you need **"yes, delete"** (or "yes, overwrite"): a plain "yes" is not enough.
- If ÆHub is not in front, a system notification and the tab's title tell you a request is waiting.

What the agents delete does not disappear: it goes to the **trash**, in TOOLS → Trash, and can be restored for 30 days.

Every decision, every tool call and every change made from the Control Plane is written to the audit log first. SECURITY shows it and checks that no record was removed or changed.

![SECURITY: the audit chain, intact, and what counts as external content](../images/security.jpg)

---

## 4. Stopping

| What | How |
|---|---|
| **One run** | In the RUNS pane, "Stop the run" |
| **Everything** | At the top, "STOP ALL" (click it twice). Running runs stop, those waiting for an approval close without doing anything, and new ones do not start until you press "RESUME" |

A stopped run says so in the conversation ("Command stopped.").

---

## 5. Conversations

- In the left pane, the **HISTORY** tab lists past conversations. You can search the commands and the answers.
- Click one to **go on with it**: Aurora remembers that conversation, not the others.
- **"New conversation"** starts from scratch.
- When a task fills a large part of the model's memory, ÆHub tidies the conversation up as soon as the task ends: the last three exchanges stay whole, the older ones become a summary. You do not have to do anything.

If you go to another page and come back, the conversation is still there, with the answers that arrived meanwhile.

### Changing model in the middle of a conversation

The menu beside **CONVERSATION** and **HISTORY** chooses the model for the next messages of this conversation:

- **Automatic (by role)**, the default: each request goes to its role's chain, as set in SETTINGS → Models per role.
- **One of the models of those chains**: it answers first; if it fails, the role's chain goes on as usual. The Critic's models are not offered, because the Critic must stay independent of the model that answers.

When you change it, the conversation says so. The new model gets the recent turns and the summary of the older ones, as much as its context window holds: a model that reads less gets a shorter history, never a cut message. Files attached to earlier messages do not go over: attach them again if they are needed. The choice is kept per conversation, also after a reload, and a past conversation shows where the model changed.

### Files Aurora makes

When Aurora makes a file for you (a report, a list, a picture made with Python), it does not put it on your computer straight away. It keeps it as a **draft** of that conversation, in the **FILES** tab of the left pane:

- each draft shows its size and when it was made; click it to see a preview (text and Markdown as text, pictures as pictures; other files are not opened);
- **Save to computer** copies it to your Downloads folder, or to one of your allowed folders chosen in "Save in". A file already there is never replaced: the copy is called "name (1)";
- **Delete** removes the draft, after you confirm.

If you clearly ask Aurora to save a file ("save it in my Downloads"), it can do it itself. Drafts are kept per conversation: up to 100 files, 10 MB each.

---

## 6. Folders

| Folder | What it is |
|---|---|
| **The working folder** | Where Aurora mainly reads and writes. Screenshots and uploads land here |
| **Other folders** | In TOOLS → Boundaries, add the folders the agents may use, for example your Documents |
| **Always out** | ÆHub's own files, hidden files (such as `.ssh` or `.env`) and AppData |
| **Document search** | Covers the working folder and the folders you added. DOCUMENTS shows what is indexed, and lets you refresh it |

![DOCUMENTS: the working folder, uploads and search](../images/documents.jpg)

TOOLS lists every tool with its risk, and switches any of them off. A tool that is off is never shown to the agent.

SKILLS imports skills in the `SKILL.md` format. Turn on as many as you like: Aurora searches them by what they do and reads one only when a task needs it. What a skill says counts as outside text, so after reading one every risky action waits for your yes.

SKILLS → **Browse skills and plugins** shows Anthropic's marketplaces and any GitHub repository you add. Open a plugin to see its skills, their warnings and what ÆHub leaves out (commands, hooks, MCP servers, scripts: ÆHub never runs them), then **Install**: a small window shows the progress, and you can cancel or retry. The skills arrive off in the list: read each before turning it on. **Uninstall** removes them.

![TOOLS: the skill index and the catalogue, each tool with its risk](../images/tools.jpg)

---

## 7. Voice, memory and Google

- **VOICE:**
  - turn the voice on or off and choose which voice reads the answers (Piper, on the computer, or an online voice with its key);
  - choose the recognition language and the wake word;
  - "Preview" plays the voice;
  - **Piper voices** lists every voice of the Piper catalogue: search by name, language or country, filter by language (the chosen voice's comes first), quality or "only installed". **Download** shows the percent and the MB, can be cancelled and tried again; each voice is checked against the catalogue before it is kept, so a cut or wrong download leaves nothing behind. **Use** puts the voice in the field, and **Save** makes it read the answers. **Delete** frees the disk, but not for the voice in use. Offline, the list is the last copy read, and says so.

  ![VOICE: on/off, wake word, interruption and recognition](../images/voice.jpg)

- **MEMORY:**
  - Aurora remembers facts, preferences and rules from one conversation to the next;
  - here you see them, correct them, add some and make it forget;
  - when a new fact contradicts an old one, the new one replaces it, and when in doubt Aurora asks you;
  - for Italian there is a multilingual model, more precise.
- **Google**, in TOOLS → Google:
  - connect your Calendar and Gmail by following the steps the page shows;
  - reading is safe and creating an event is medium risk;
  - **sending an email always waits for your yes**.
- **Connections**, in TOOLS → Connections: link Aurora to your other services (Notion, Linear, Jira and Confluence, Sentry, Canva, Miro, Vercel, Supabase, Stripe, Hugging Face, and Gmail, Drive, Calendar, Docs, Sheets and Tasks):
  - press **Connect**, sign in on the service's own site, and come back: Aurora can now use it;
  - in the desktop app the site opens in your browser; if no browser opens, the page shows the link to open again or copy, and **Cancel**;
  - the page says what is connected, whether the access renews by itself, and **Reconnect** when the service no longer accepts it (expired or revoked); **Disconnect** forgets it;
  - for Google, the first time, the page asks for your own Google client: follow its steps (Google's guided setup creates it), paste its ID and secret, and every Google service then connects with one click;
  - a service's actions that change something **always wait for your yes**, as with every new tool;
  - another MCP server: write its address under "Another MCP server".
  - if a service's sign-in server presents itself as another server, ÆHub stops and says so; a sign-in that fails before the service's page leaves the one you had;
  - your tokens stay in this computer's key store: they never appear on a page, in the log, or in what Aurora reads.

---

## 8. Costs and limits

- At the top of the Nucleo, **Limits** shows what is left with each provider you use; its last line, **All providers and usage**, opens **USAGE**.
- Every run has limits: cost, time, errors, modified files. The bars of the RUNS pane show what is left.
- When a limit or the budget runs out, the run stops by itself and tells you.
- The budget changes in SETTINGS → **Spending**; the technical limits of a run (time, tool errors, changed files, helpers) are in SETTINGS → **Advanced**.
- **Prices.** You do not have to type most of them: once a day ÆHub reads the prices the providers publish, from LiteLLM's public table, and uses them for every model without a price of yours. SETTINGS → Model prices shows, for each model, the price **in use** and where it comes from (yours, LiteLLM, the plan) or **price unknown**; a price you type always wins. **Update now** reads the table again; if it cannot (offline, or the table looks wrong), the last prices stay in use and the line says so. *Prices from LiteLLM: off* stops the downloads.
- RUNS → EFFICIENCY shows what the savings did: the share of input read back from the providers' cache and the money it saved, and how full the models' memory got, and how often the Critic accepted the first answer on short and on long tasks.
- With local models (Ollama) nothing is spent, but they are slower.
- **Your ChatGPT plan.** SETTINGS → ChatGPT plan → **Continue with ChatGPT**: sign in on OpenAI's page and allow ÆHub to use your plan. Then choose the plan's models for the roles you want (Which model does what, "ChatGPT plan"). Those runs cost nothing per token; they count toward your plan's limits (five hours and weekly). When a limit is reached, the run goes on with the next model of the chain, and SETTINGS tells you, with **Manage usage**. The card shows how much of each window is used, read every few minutes from the usage page the Codex app uses. OpenAI does not document that page, so the windows may be missing for a while. In the desktop app OpenAI's page opens in your browser: once you have signed in, go back to the ÆHub window. It works with ÆHub open on your computer, not from a codespace.
- **Your Claude plan.** Install [Claude Code](https://code.claude.com/docs/en/setup). Under SETTINGS → AI subscriptions choose **Continue with Claude**. Claude Code opens its own browser sign-in. Choose the account with your subscription. The card shows the plan's five-hour and weekly windows. ÆHub asks Claude Code for them every few minutes, and Claude Code also reports them during runs.
- **Mistral.** Put your key from Mistral's AI Studio under Keys (Mistral); then Mistral's chat models that can use tools appear in the role editor. With a Pro plan, the API calls use the plan's API allowance, as Mistral explains in its own docs.
- **Your Mistral plan (Vibe).** Install [Vibe](https://docs.mistral.ai/vibe/code/cli) and choose **Continue with Mistral**. Its companion program opens the browser. On older versions select **Launch browser** in the setup wizard. If no quota is reported, open the Mistral dashboard from USAGE.
- **Your Gemini plan.** Install [Antigravity CLI](https://antigravity.google/docs/cli) and choose **Continue with Google**. Antigravity runs `agy login` and reports the quota for each model group with `agy usage --json`.
- **Disconnect** (two clicks) stops ÆHub from using a plan, and the roles skip it. For Claude, Mistral and Gemini the program stays signed in on your computer for your other apps; **Continue** uses the plan again, without a new sign-in while the program is still signed in.
- **Limits per provider.** Choose **Manage usage** on a connected subscription or **Limits** next to Engine in the Nucleo. USAGE shows reported balances, remaining quota, reset times and links to the providers. Each provider keeps its own credentials. If a browser cannot open, run the command shown in SETTINGS on the computer running the provider and choose **Check again**.
- **What ÆHub used.** USAGE → **Used through ÆHub** lists, for the last day, 7, 30 or 90 days, each model ÆHub asked: its provider, the calls, the tokens (input and total) as the providers reported them, the cost at your prices and when it was last used. A model of a plan says "in the plan"; a model without a price in SETTINGS says "price unknown" instead of a guessed cost; a model no role uses any more says its provider is "not available". **Read again** reads it again, and the time of the reading is beside it. The month's spending against the budget is below the table.

![RUNS: the running runs, the month's budget and the history](../images/runs.jpg)

Ask Aurora what happened on the last run to get its saved status. Say **Retry the last run**
or **Riprova l'ultima esecuzione** to investigate why the latest run was unsuccessful and try
again with its original task. **Analyze the error** gives a read-only diagnosis of the latest
failure. **Analyze the error and fix it** also attempts a correction with the usual tool approvals.
Each of these requests is recorded in Audit and links to the original run in Runs.

Ask Aurora to inspect ÆHub settings or voice settings when you need them. Each request has its
own access. When you ask Aurora to change a setting, the approval names the proposed change.

SETTINGS also has **What needs fixing**: what blocks the runs and how to fix it, for example a missing key. Its sections are in everyday words, each with a line on what it is for; the technical settings wait under **Advanced**, closed, and their automatic values work for most people.

![SETTINGS: language, checks and keys](../images/settings.jpg)

---

## 9. Other devices and remote access

| You want to | Do this |
|---|---|
| Use ÆHub from your phone or another computer | Open it through Tailcat ([installation](installation.md#open-your-docker-installation-from-another-computer-with-tailcat)), then sign in there with a **device key** |
| Get a device key | SYSTEM → **Add device** → name it and confirm. The key is shown **once**: copy it to that device and sign in with it like the access key |
| Lose a device | SYSTEM → **Revoke access** on that device: its key stops working and its sessions close at once; remove it from Tailcat too |
| See who signed in | SECURITY: adding, revoking and every sign-in of a device are in the audit log |

![SYSTEM: two devices, one used an hour ago, each with its own Revoke access](../images/system.jpg)

A device can do what you do, except add devices, rotate the access key and export or restore backups. Reminders and approvals reach every device; one that was offline finds them in its inbox until they expire.

### Your expenses in the ÆPlan app

[ÆPlan](https://github.com/AeSoul0/AePlan) is an Android app for the month's budget and expenses. It works alone. Connect it, and Aurora can read and change the same data: "I spent 6.50 on lunch", "mark the phone bill as paid", "how much is left this month?".

ÆHub answers only on your computer, so the phone needs a private way to it. [Tailscale](https://tailscale.com/download) gives one:

1. Install Tailscale on the computer and on the phone, with the same account. In its console turn on [MagicDNS and HTTPS certificates](https://tailscale.com/kb/1153/enabling-https).
2. On the computer, run `tailscale serve --bg 3002`. It prints an address such as `https://my-pc.tail1234.ts.net`. Only your own devices can open it. Do not use `tailscale funnel`, which makes it public.
3. Start ÆHub with that name allowed: `AEHUB_ALLOWED_HOSTS=my-pc.tail1234.ts.net`. The desktop app also needs its port fixed, `AEHUB_DESKTOP_PORT=3002`. On Windows set both under *Edit environment variables for your account*, then restart ÆHub.
4. In SYSTEM → **Add device**, add the phone and copy its key.
5. In ÆPlan open **Settings → ÆHub**, enter the address and the key, and press **Connect**.

The phone sends and gets the changes when the app opens and when you change something. With the computer off, it keeps them for the next time. If the same expense was changed on both sides, the later change stays.

### Aurora in your editor (ACP)

Editors that speak the Agent Client Protocol, such as Zed, JetBrains IDEs and Neovim with an ACP plugin, can use Aurora as their agent ([ADR-098](../adr/ADR-098-Agent-Client-Protocol.md)). ÆHub must be running.

1. In the editor, add a custom agent. Its command is the Python that comes with ÆHub, and its argument is `acp.py`. Both are in the `resources` folder of the installed app. In Zed, for example:

   ```json
   "agent_servers": {
     "Aurora": {
       "command": "<ÆHub>\\resources\\python\\python.exe",
       "args": ["<ÆHub>\\resources\\backend\\acp.py"]
     }
   }
   ```

   On Linux the command is `/usr/bin/python3.12`, and the arguments are `<resources>/backend/acp.py --python-packages <resources>/python-packages`. With Docker, run `backend/acp.py` from the repository with a Python that has `httpx`.
2. The first time, the editor asks you to sign in and opens a terminal. You can also run the same command with `--login` yourself. On the computer where ÆHub runs, answer **s** to connect the editors: ÆHub adds a device called **Editor (ACP)**. On another computer, paste a device key from SYSTEM → **Add device**.
3. Ask Aurora from the editor's agent panel. The conversation also shows up among the Nucleo's conversations.

| In the editor | In ÆHub |
|---|---|
| A permission request with **Allow once** / **Reject** | The same approval as the button in the Nucleo. The request shows the exact tool and all of its arguments. Nothing is ever remembered: the next action asks again |
| A request that only says to decide in ÆHub | ÆHub could not show the exact call in the editor: approve or reject it in the Nucleo |
| Stop | The run stops. A pending approval is rejected |
| MCP servers set in the editor | They are not started. Connect services from TOOLS → Connections |

To disconnect the editors, revoke **Editor (ACP)** in SYSTEM, or run `acp.py --logout` to forget the key on that computer. Without a system keyring, put the device key in the editor's settings as the `AEHUB_ACP_KEY` variable. If ÆHub runs somewhere else, set `AEHUB_URL` too.

## 10. When something goes wrong

| What happens | What to do |
|---|---|
| "A provider's key is missing" | Add a model's key (or use Ollama); SETTINGS shows what is missing |
| In the Codespace a command takes minutes | Normal with local models on 2 processors: a 4-processor machine is about twice as fast |
| "The connection dropped, but ÆHub is still working" | Wait: the answer still arrives in the conversation |
| The Critic often rejects the answers | In SETTINGS choose a more capable model for the Critic |
| The microphone does not work | The browser needs the microphone permission; in the Codespace the address is HTTPS, so it works. Check that the voice switch is on |
| You want an English Piper voice | In **Voice → Piper voices**, choose English, **Download** a voice (for example `en_US-lessac-medium`), then **Use** and **Save**; or ask Aurora to select it, and ÆHub downloads it on first use. The interface and microphone language have their own settings. |
| "The context window of … is not known" | Set the model's real window in SETTINGS → Advanced → The model's working memory → Memory size of each model (for Ollama, its `OLLAMA_CONTEXT_LENGTH`) |
| You do not know what it is doing | RUNS pane → Timeline, or "Details →" for the whole run |

The SYSTEM page shows the services' state, the logs and the updates. The desktop app checks for a new version at start and installs it after your yes.

This guide, and the rest of ÆHub's documentation, is also in the app: Control Plane → **GUIDE**, with a search and the contents of each page. It opens only on the computer ÆHub runs on (127.0.0.1). Aurora can read it too: ask "which endpoint lists the runs?" and it searches the API reference (`search_docs`, `read_docs`).
