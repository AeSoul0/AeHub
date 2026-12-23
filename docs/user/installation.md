# Installation

Pick one way. Every backend variable is in [configuration.md](configuration.md).

| Way | For |
|---|---|
| [Desktop app](#desktop-app-windows-fedora-ubuntu) | Everyday use. One installer; no Docker |
| [Docker Compose](#docker-compose) | Everyday use on a PC that already runs Docker |
| [GitHub Codespaces](#github-codespaces) | Trying ÆHub in the browser, with nothing installed |
| [From source](#from-source-development) | Development |

Each way needs a key for at least one model provider (OpenAI, OpenRouter, Groq, Anthropic or Gemini), or a local OpenAI-compatible server such as Ollama.

## Desktop app (Windows, Fedora, Ubuntu)

Download the installer from the [latest release](https://github.com/AeSoul0/AeHub/releases/latest).

- **Windows (x64):** run `AEHub_<version>_x64-setup.exe`. It installs for your user only and brings its own Python and PostgreSQL. SmartScreen may warn you when a build has no Authenticode signature.
- **Fedora 43 and later (x86-64):** run `sudo dnf install ./AEHub-*.rpm`. DNF also installs Python 3.12 and PostgreSQL 16 with pgvector. Then open **ÆHub** from the apps menu.
- **Ubuntu 24.04 LTS and its family, such as Linux Mint 22 (x86-64):** run `sudo apt install ./AEHub_*_amd64.deb`. apt also installs Python 3.12 and PostgreSQL 16 with pgvector. Then open **ÆHub** from the apps menu. Other Debian-based releases (Debian 13, Ubuntu 26.04) have other versions of Python and PostgreSQL, and the package does not install there yet (ADR-095).

To check a download by hand: `sha256sum --check --ignore-missing SHA256SUMS-linux.txt`. When the release also has `SHA256SUMS-linux.txt.asc`, `gpg --verify SHA256SUMS-linux.txt.asc` checks the list itself.

![The first run: the language and the model providers' keys](../images/first-run.jpg)

**First start.** The app opens already signed in, on the **first run**: language and a model key, folders, voice. Prices, budget and the models of each role start from their defaults; you can change them later in **Settings**.

**Where things are.**
- The keys are in the system keyring: Windows Credential Manager, or the Secret Service on Fedora and Ubuntu.
- The data is in `%LOCALAPPDATA%\AEHub` on Windows, and in `~/.local/share/aehub-desktop` on Fedora and Ubuntu.
- The app starts its own database and engine, and stops them when you close the window.

**Updates.** At start the app checks GitHub Releases. If there is a new version, it asks you first, checks the signature, then installs it and restarts. On Fedora and Ubuntu you confirm the upgrade (DNF or apt) in the system dialog. You can also install the new RPM by hand, the same way as the first one.

**Running code.** With Docker, the Python and shell tools run each piece of code in a throwaway container, cut off from the internet. Without Docker, Python still runs: in WebAssembly, with the standard library only, no network, no file of your PC and at most 512 MB (ADR-095); its runtime (about 14 MB) is downloaded the first time. The shell needs Docker. ÆHub never runs code on your PC outside one of these sandboxes. **Tools → Docker sandbox** says which case you are in (ADR-094):

- **not installed**: Python runs without Docker; the shell is off, and the assistant is not offered it. Install Docker (Docker Desktop on Windows, `dnf install docker` on Fedora, `apt install docker.io` on Ubuntu), start it, then open the Tools page again: no restart needed.
- **installed but not running**: Python runs without Docker until Docker starts; a shell command answers that Docker must be started.
- **available**: code runs in a throwaway container, without network.

**Memory.** The desktop app uses the same model as the Docker install (MiniLM, ADR-095), downloaded once (about 90 MB) into the data folder. Until it is there, for example on a first start without internet, memories are found by their words; afterwards also by their meaning. Memories saved by an older version are updated in the background.

## Docker Compose

You need Docker (Docker Desktop on Windows), Python 3 and Git. Docker builds ÆHub from its source code, so this way starts from a copy of the repository.

```bash
git clone https://github.com/AeSoul0/AeHub.git
cd AeHub
python scripts/aehub.py setup    # the keys, into the OS keyring; the working folder
python scripts/aehub.py up       # starts ÆHub
```

Open http://localhost:3000 and sign in with the key that `python scripts/aehub.py login-key` prints. The first run starts there.

**On Windows, with a double click:** open `AEHub.cmd`. It starts Docker Desktop, runs `setup` the first time and `up` afterwards, and opens the browser. It also puts an **ÆHub** icon on the desktop. `AEHub.cmd -Stop` stops it.

The launcher (`scripts/aehub.py`) keeps every key in the OS keyring, never in a file:

| Command | What it does |
| --- | --- |
| `setup` | Creates the login key and the database password; asks for the provider keys and the working folder |
| `up` / `down` | Starts / stops ÆHub |
| `login-key` | Prints the login key |
| `secrets` | Which keys are set (never their values) |
| `perf` | Memory, CPU and response times of the running install |

Outside Windows the launcher needs the `keyring` package (`pip install keyring`). The `make setup`, `make up` and `make down` targets do the same. `make demo` sets up and starts ÆHub, then runs one task that waits for your approval.

**Optional extras, in the root `.env`:**
- `AEHUB_BROWSER=1` adds Chromium for the browser tool. Rebuild with `docker compose build backend` after setting it. Web search works without it.
- `AEHUB_DOCKER_SOCKET` turns on the code sandbox. Point it at the socket of a separate Docker daemon, not the one that runs ÆHub, and start through the launcher.

## GitHub Codespaces

1. On the repository page: **Code → Codespaces → Create codespace on main** (2 cores and 8 GB are enough).
2. GitHub asks for the secrets: give at least one model key, for example `OPENAI_API_KEY`. You can change them later in GitHub → Settings → Codespaces → Secrets.
3. The first start takes a few minutes, then opens ÆHub in the browser. `bash scripts/codespace.sh key` prints the login key.

The models of each role are chosen from the keys you gave. With no key, Ollama runs small open models on the codespace's CPU: it is free, but slow. `bash scripts/codespace.sh stop`, `start`, `status` and `logs` control it.

ÆHub then runs on GitHub's machine: it cannot open your apps or folders, or reach your home devices. Stop the codespace when you are done, because free accounts have limited hours.

## Open ÆHub from another computer

[Tailcat](https://github.com/tailscale/tailcat/blob/main/INSTALL.md) makes an encrypted tunnel between the computer that runs ÆHub (the host) and the one you open it from (the client). Install it on both. Then, once, on the client:

```bash
tailcat genkey --client --key=client-default   # prints the client's public key, nodekey:…
```

The host serves only to that key; the client forwards the same ports to its own loopback. In the commands, `CLIENT_PUBLIC_KEY` is that key and `SERVER_ADDRESS` is the address the host command prints. Send that address to the client privately.

### Open your Docker installation from another computer with Tailcat

```bash
# host, with ÆHub started
tailcat serve --key=new --allow=CLIENT_PUBLIC_KEY 3000:127.0.0.1:3000 3002:127.0.0.1:3002
# client: ports 3000 and 3002 must be free
tailcat forward --bind=127.0.0.1 SERVER_ADDRESS 3000 3002
```

On the client open http://localhost:3000. Use `localhost`, not `127.0.0.1`, so the login cookie works. Sign in with the access key or a device key.

### Open your desktop installation from another computer with Tailcat

The desktop app normally picks a free port. To serve it, start it with a fixed one: on Fedora, `AEHUB_DESKTOP_PORT=3002 aehub-desktop`.

```bash
# host
tailcat serve --key=new --allow=CLIENT_PUBLIC_KEY 3002:127.0.0.1:3002
# client
tailcat forward --bind=127.0.0.1 SERVER_ADDRESS 3002
```

On the client open http://127.0.0.1:3002 and sign in with a device key. You make device keys on the host, on **System → Devices**.

Keep both commands running. Ctrl+C on the host closes the tunnel, and `--key=new` gives a new address each time.

## From source (development)

You need Git, Python 3.12, Node.js and PostgreSQL with pgvector. Clone the repository as for Docker. Redis is optional: `REDIS_URL=memory://` keeps events in the process.

```bash
# backend
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-browser.txt -r requirements-dev.txt
uvicorn main:app --host 127.0.0.1 --port 3002

# frontend, in another terminal
cd frontend
npm install
npm run dev                        # http://localhost:2003
```

`backend/.env` holds only the non-secret settings:

```env
POSTGRES_URL=postgresql://aehub_user:replace_password@localhost:5432/aehub_db
REDIS_URL=memory://
```

Put the keys in your shell environment, not in this file: `AEHUB_SECRET_KEY` (the login key, required) and a provider key such as `OPENAI_API_KEY`. The frontend reads the API address from `frontend/.env.local` (`NEXT_PUBLIC_API_URL=http://localhost:3002`).

Tests, checks and releases are in [development.md](../developers/development.md). The installers are built by CI: you never build them by hand.

## Configuration

- **Keys** live in the OS keyring, or in the encrypted vault with Docker. The launcher or the desktop app puts them there.
- **Settings** live in the database. You change them on the Control Plane without a restart, and every change is audited.
- **Start-up parameters** (database, ports, paths) live in the environment.

At start the backend checks the configuration. The Settings page shows what is wrong: for example a Critic equal to a Worker, a provider without its key, or a model without a price. While an error remains, runs are refused.

## Security notes

- **Login key.** The backend refuses to start without `AEHUB_SECRET_KEY`. The launcher and the desktop app create a random one.
- **Ports.** Every port listens on `127.0.0.1` only. The API answers only to loopback host names, and refuses changes from pages of other origins.
- **The one secret in a file.** The database password is in the root `.env`, which Git ignores, because the database container needs it too. The desktop app keeps its own in the keyring.
- **Pages without login.** `/docs`, `/redoc`, `/openapi.json`, `/metrics` and `/health` answer without login, on loopback only. They hold no data. If you ever publish the API under another name (`AEHUB_ALLOWED_HOSTS`), put a proxy with authentication in front of them.
- **Never in `NEXT_PUBLIC_*`.** Do not put secrets in `NEXT_PUBLIC_*` variables: they end up in the pages.
