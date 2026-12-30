# Dhruv

A voice assistant you host yourself, in Hindi and English. Say "Hey Dhruv" or "Hey Jarvis", ask something, and it
answers out loud.
It runs on **Linux, macOS and Windows**, and you use it from a browser.

- **Two assistants**: Dhruv answers in Hindi and also understands English; Jarvis speaks English. Switch in
  Settings. Each keeps its own voice and answers to its own name.
- **Talks and listens**: Whisper turns speech into text and Kokoro turns replies into speech. Both run on
  your own machine. While it waits for its name, Whisper checks speech near the microphone and discards the rest.
  When it asks you something aloud, it listens for your answer without its name.
  Say "stop" or "बस करो" to end the conversation.
  It works best without a television or loud talk in the background.
- **Uses tools**: [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) lets the model search the web, calculate,
  read files you put in `data/documents/`, and set reminders. It cannot run commands, send or delete anything.
- **Tasks, habits and notes (optional)**: reads, adds and completes them in your own task tracker, if it offers the
  small REST API described in `dhruv/tracker.py`. It can't delete or change any. Enter the tracker's address under
  **Settings, Connections** (in Docker, use `http://host.docker.internal:8080`). Leave it empty to switch this off.
- **Morning briefing**: a summary of your Google Calendar and unread Gmail, read-only, and what is due in the tracker.
- **Due entries**: a task with a due date, or a note with a reminder date, becomes a reminder that is said aloud. A date without a time counts from 9 in the morning.
- **Has a face**: a smiley, robot, cat, owl, astronaut, a pair of eyes, an orb or a pulse ring. All but the last two show how Dhruv feels about what you
  said, and their mouths move with the voice. The smiley
  wears something for the season or festival, or what you pick.
- **Remembers**: chats are saved on your machine and searchable.

The text of your chats goes to the model provider you choose (Anthropic by default). Your voice never leaves the machine.

## Settings

**Menu**, at the bottom left, opens Settings, Help (what works and what doesn't yet) and Stats (an activity log, kept on
this machine for 90 days).

**Settings** holds everything: assistant and voice, face, AI model and keys, weather, Google sign-in,
and access from other devices. Changes apply at once and are kept in `settings.json` beside the database (`data/database/`
unless you moved it). They win over `.env`, which only gives starting values.

For more natural Hindi you can add a Gemini API key and pick a Google voice. It costs money, and the text of each reply then
goes to Google. Without it, speech is free and offline.

## Install

### With Docker (Linux, macOS, Windows)

The simplest way, and best for a machine that is always on, such as an Intel NUC. Install Docker Engine or
Docker Desktop, then:

```sh
cp .env.example .env        # add ANTHROPIC_API_KEY and a DHRUV_ACCESS_TOKEN
docker compose up -d --build
```

Open <http://localhost:8766> and sign in with the access token. It restarts by itself after a reboot.

### Without Docker

You need [uv](https://docs.astral.sh/uv/) and [Rust](https://rustup.rs). On Windows, Rust also needs Microsoft's
C++ Build Tools, which its installer offers to add.

```sh
cp .env.example .env        # add ANTHROPIC_API_KEY
uv run dhruv
```

This starts the server and opens your browser. `--kiosk` opens it full screen, `--no-browser` only runs the
server, and `--host 0.0.0.0` accepts other devices.

The first start downloads about 800 MB of speech models. You can type while that happens.

Needs macOS 14 or later on Apple silicon, 64-bit Windows, or 64-bit Linux. On an Intel Mac, use Docker.

## Chats in PostgreSQL

Chats, reminders and the activity log are in one SQLite file, which suits one person and needs no setup. To use a
PostgreSQL server instead, create an empty database and a user for it, set `DATABASE_URL` in `.env`, stop Dhruv and copy
what you have:

```sh
uv run python -m dhruv.storage.move
```

The file is left as it was. Settings stay in `settings.json`. In Docker, the server on the same computer is
`host.docker.internal`, not `localhost`.

## Use it from other devices

1. In **Settings, Access and data**, set an access token (16 characters or more).
2. Turn on access for other devices there and restart. With Docker, set `DHRUV_BIND=0.0.0.0` in `.env` instead.

Browsers only allow the **microphone** on `localhost` or over HTTPS, so other devices can type but not talk until you
add HTTPS. [Tailscale](https://tailscale.com) does that without opening your network to the internet:

```sh
tailscale serve --bg 8766
```

Then open the `https://...ts.net` address it prints. With this, leave step 2 out.

## A dedicated screen on Linux

Copy `deploy/dhruv-kiosk.desktop` to `~/.config/autostart/` to open Dhruv full screen at login. Turn on
"Listen for" once and allow the microphone; the browser remembers both.

## Morning briefing

Say "good morning", "सुप्रभात" or "brief me", or press the button. Connect Google once under **Settings,
Connections**, which lists the steps. Do this in a browser on the computer Dhruv runs on, at `http://localhost:8766`.

Event titles, times and places, and each email's sender, subject and a short preview go to your model provider. The
model that reads them has no tools, and briefings are not saved. You can disconnect in Settings.

## Privacy

- OpenJarvis's usage analytics are off in `config/openjarvis.toml`, and Dhruv refuses to start if they are turned on.
  It is pinned to a reviewed commit because the PyPI release has them on by default.
- ONNX Runtime, which runs the speech models, reports usage to Microsoft by default, and Hugging Face's downloader has
  telemetry too. Dhruv turns both off in `dhruv/__init__.py`. Kokoro has none of its own.
- Outside connections: your model provider, DuckDuckGo for web searches, Google if connected or if you pick a Google voice, open-meteo.com if you set
  a city, and GitHub and Hugging Face for the first model download.

## Development

```sh
uv run pytest               # includes a spoken round trip through the real speech models
uv run ruff check .
uv run python apps/cli.py   # chat from the terminal while the server runs
```

`apps/web` is the page (plain JavaScript, no build step), `apps/api` the server, `dhruv` the assistant itself.
Settings are defined in `dhruv/preferences.py`.

## Credits and license

- Built on [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) (Apache 2.0), pinned to a reviewed commit with its analytics off.
- Some ideas come from [OpenUltron](https://github.com/codeWithNitish01/OpenUltron) (Apache 2.0), which is also built on
  OpenJarvis: instant commands that skip the AI, Voice ID so it ignores voices it doesn't know, and a profile for each
  person. No OpenUltron code is included; these were written from scratch, and everything stays on your own machine.
- Speech: [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (MIT), [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx)
  (code MIT, Kokoro model Apache 2.0), Voice ID with [WeSpeaker](https://github.com/wenet-e2e/wespeaker) ResNet34-LM (CC BY 4.0).

Licensed under the Apache License 2.0; see `LICENSE`.
