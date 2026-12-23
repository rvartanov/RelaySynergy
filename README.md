# RelaySynergy

<img src="brand/mark-dark.svg" width="128" height="128" alt="RelaySynergy: a voice wave that ends in a dot">

[Nederlands](README.nl.md) · [Checklist before use](docs/production-readiness.md) · [Operations](docs/operations.md) · [Security](SECURITY.md)

A single-owner voice studio and MCP bridge for Linux. Choose an AI agent, a speech recognizer and a speaking voice separately. Use the web app from your phone or desktop. No version has been released yet: treat it as a preview and work through the [checklist before use](docs/production-readiness.md) first. Short name: RLS. The Linux service is `relaysynergy.service`.

| Mode | Speech input | AI | Speech output |
| --- | --- | --- | --- |
| Chained | Local faster-whisper, OpenAI or compatible transcription endpoint | Muse main chat, Claude, Hermes Agent, GPT, a compatible local model or a remote MCP tool | Piper, local device voice, OpenAI, ElevenLabs or compatible PCM service |
| OpenAI Live | OpenAI Realtime | Selected agent via a function call | Realtime voice |
| Muse Live | Paired Muse Gadget SDK | Muse primary thread | Muse audio |

Chained mode sends a turn after about 720 ms of silence, with a 44-second cap. It waits for the full text response. **Skip audio** stops playback. Chained mode pauses listening during processing and playback. OpenAI Live uses server speech detection and supports playback interruption, but a relay model may rephrase or omit words. Wait for the agent to respond before starting another request. Ending a call cannot recall an already submitted action.

## Install and upgrade

Use Python 3.11 or 3.12 on Linux with venv and pip, as an unprivileged service user. Install FFmpeg for Piper. For a test checkout, run `sh setup.sh --local` to install the pinned local speech packages; omit `--local` for the lightweight server. Setup does not start a service or send any voice or text to providers.

Configure owner sign-in before enabling access. Set an exact ORIGIN, a private STATE_DIR, and the auth key via an operator-managed systemd credential or AUTH_KEY_FILE outside the state directory and checkout. With the service environment in place, run `.venv/bin/python auth.py init` interactively and enroll the first second factor. Run `.venv/bin/python auth.py check` to check the configuration without starting the app. Do not copy the auth key or credentials into the repository. For a new Linux service, follow `sh install-linux.sh` as the dedicated user, never as root. With `DEMO=1` the app only echoes and contacts no provider; set `DEMO=0` once the providers are configured.

For an existing installation, read the [upgrade and rollback guide](docs/upgrades.md), then run `sh upgrade-linux.sh <reviewed-full-commit-sha>` as the service user from its actual Git checkout. If the installed version predates the updater, obtain a separately reviewed copy of the script and run it while in that checkout. Do not execute an unreviewed download or select an unpinned branch. Rehearse on an isolated instance; preserve the service account, private configuration, state, and prior environment until a successful health check. The script does not make the deployment public or enable production providers.

Open [**Settings** in the app](docs/settings.md) to see each configured service, manage supported connections and identify any setup that still needs an operator. The [checklist before use](docs/production-readiness.md) lists what to verify on your own installation.

For iPhone or Mac access, run one instance behind a private HTTPS reverse proxy with WebSocket support. Set ORIGIN to the exact external origin without a path. Preserve the Host header, proxy to 127.0.0.1:8787, and disable logging of OAuth callback query strings. Keep the page in the foreground and allow microphone access. Calls end after 30 minutes at most. Use headphones for full duplex. Background audio and iOS device compatibility have not been verified.

## Local speech without a cloud speech key

1. Set WHISPER_MODEL to a multilingual model like base or a local model directory. In demo mode a model name can download weights on first use; production uses installed weights only, unless `WHISPER_LOCAL_ONLY=0`. Provision the model beforehand. Device speech uses voices the browser marks local for the selected language. Without a matching voice, output is text only.
2. To use Piper on the server, download a voice and review its model license. For example, run the following in a private directory outside the repository with the virtual environment activated.

```sh
python -m piper_tts.download_voices en_US-lessac-low
```

3. Set the following in .env using your actual path. Keep the adjacent .onnx.json file. Choose English and the matching Piper voice. Add more named paths to the JSON object for other languages.

```dotenv
PIPER_VOICES='{"Lessac English":"/absolute/path/en_US-lessac-low.onnx"}'
```

Use a local agent such as Ollama for a fully local chain after the model downloads. Muse still requires a paired account and its network service. Chosen languages guide transcription and device voice filtering; Auto (the default) lets the speech service detect the language and picks device voices in the device language. The agent determines the reply language. Native Muse controls its own voice.

## Agent setup

- **Muse** — Preferred: run a [muse-mcp](https://github.com/niclydon/muse-mcp) service next to the paired [Muse Gadget SDK](https://github.com/facebookincubator/muse-gadget-sdk/tree/main/linux) and set `MUSE_MCP_URL`, `MUSE_MCP_SECRET_FILE` (a file with its origin secret, mode 600, outside the checkout) and optionally `MUSE_CHAT` (an allowlisted chat name, default `Main chat`). RelaySynergy then needs no access to the gadget socket or pairing store. Chained, text and MCP requests use `muse_chat_ask`, which correlates the reply to the sent message. Without `MUSE_MCP_URL` the bridge falls back to the musegadget CLI (`send-user-msg --wait 90 -`), which needs the service socket; a simultaneous message from another client can then be mistaken for the answer. Pair on an isolated, least-privileged account; the gadget service may let Muse execute commands on that account. Do not run RelaySynergy as root.
- **Muse Live** — Install the official Linux Python package in the bridge venv with `.venv/bin/python -m pip install /path/to/muse-gadget-sdk/linux`. Set MUSE_VM_ID to the exact leased VM ID. This experimental adapter needs SDK access to the existing paired identity and server voice admission. It may replace a current call. Leave it disabled if the SDK state is inaccessible to the service user. Do not copy pairing credentials into the web directory.
- **Anthropic (Claude), OpenAI (GPT), Google (Gemini), xAI (Grok), OpenRouter** — Add an API key in Settings, or set ANTHROPIC_API_KEY, OPENAI_CHAT_KEY, GEMINI_API_KEY, XAI_API_KEY or OPENROUTER_API_KEY on the server. Pick the model and thinking level per key in Settings; CLAUDE_MODEL, OPENAI_CHAT_MODEL, GEMINI_MODEL, XAI_MODEL and OPENROUTER_MODEL set the model a key starts with. Messages go to that provider, use is billed to the key, and the conversation is separate from the provider's own chat app.
- **Local server** — Set LOCAL_AI_URL to the full OpenAI-compatible endpoint of your own server, for example http://127.0.0.1:11434/v1/chat/completions, and LOCAL_AI_MODEL to a model it has. LOCAL_AI_KEY is optional.
- **Hermes Agent** — Enable its OpenAI-compatible API server. Set HERMES_URL to the full endpoint, for example http://127.0.0.1:8642/v1/chat/completions, plus HERMES_KEY if required and HERMES_MODEL as accepted by the server.
- **OpenAI voice** — OPENAI_API_KEY is the voice key: transcription, speech synthesis and OpenAI Live. GPT as an agent needs its own OPENAI_CHAT_KEY; the voice key is never used for agent tasks. `OPENAI_REALTIME_MODEL` sets the starting model for OpenAI Live. These are separately billed API calls. Live relay sends audio and the selected agent's replies to OpenAI. This app does not take over a ChatGPT app call.
- **Other providers** — Copy only the entries you need from [providers.example.json](providers.example.json) into a private providers.json object. Replace sample addresses, models and voice IDs. The keys are the labels shown in the UI. Restart the server. Use HTTPS or loopback HTTP. Keep secrets in environment variables named by the key field. Use trusted providers only.

| Provider kind | Contract |
| --- | --- |
| chat | OpenAI-compatible Chat Completions with messages and a text response |
| anthropic | Anthropic Messages with an x-api-key |
| mcp | Streamable HTTP MCP. One configured tool, a text field and optional fixed arguments. Use an agent tool that returns text. |
| stt | Multipart WAV file, language and model. Returns JSON with text. |
| tts | OpenAI-compatible speech endpoint returning raw 24 kHz mono signed PCM16 little endian |
| eleven | ElevenLabs speech URL without voice ID. Set ELEVENLABS_KEY and use voice IDs available on your plan with PCM support. |

## OAuth and MCP

**Web login** uses the owner account and a separate second-factor check. Never enter an MCP token in the browser login form. See the [operator authentication guide](docs/auth.md) for enrollment and recovery. Signing into an identity provider does not grant audio API credentials; Muse still uses the Gadget SDK pairing flow.

**Outgoing OAuth** uses authorization code with PKCE. The OAuth example shows the provider endpoints and environment variable names for client credentials. For public clients omit client_secret. Register the callback at ORIGIN followed by /return/routeN where N is the zero-based entry position in providers.json. The Connect button starts the sign-in with a POST to the corresponding /connect/routeN path. Keep the order stable. Use the provider's required scopes and auth_method. Reconnect after expiry, sign-out or restart. Tokens stay in server memory. Only the owner should access this installation.

**Incoming MCP** provides list_agents, ask_agent and ask_muse. For a trusted local stdio client, use the absolute path to .venv/bin/python with arguments containing the absolute server.py path and --stdio. For HTTP provision a separate random bearer credential of at least 256 bits, store only its SHA-256 digest in the relay as MCP_TOKEN_SHA256, and use /mcp/ with Authorization Bearer authentication. Set MCP_TOKEN_EXPIRES (YYYY-MM-DD) to the last day (UTC) the credential may be used, for example half a year ahead; without it the credential does not expire. HTTP is disabled without a configured digest. Clients requiring an OAuth-protected MCP server need an external OAuth gateway. The web login is separate. Prefer HTTP when the web app is active because stdio runs in its own process with its own locks.

## Privacy and validation

Anyone with bridge access can instruct enabled agents, including tools with side effects. Keep approval controls enabled in those agents. Use typed messages for consequential actions. Never expose the server directly to the internet. Configure only destinations you trust. Audio goes to selected speech services and messages to the chosen agent. API chat history is held in memory for up to 20 messages per agent per channel, shared by that owner's tabs. Clear local chat clears the visible transcript and web context for that agent. Remote histories and agent actions remain. Sign-out clears provider tokens. Restart clears memory.

Run `.venv/bin/python -m unittest discover -v`. The optional local audio test runs when PIPER_TEST_MODEL is set to an English .onnx path and the local dependencies are available. Cloud routing tests use mocks. No paired Muse hardware, paid provider account or OAuth registration is included. This project is independent of the providers.

## License

MIT, see [LICENSE](LICENSE).

The Python packages in `requirements*.lock` are installed, not included, and keep their own licences. Piper (`piper-tts`) is GPL-3.0-or-later and runs as a separate program. Speech models and voices, the Muse Gadget SDK and muse-mcp are separate downloads with their own terms; review them before use. The files in `web/ds/` come from the MegaVibe design system.
