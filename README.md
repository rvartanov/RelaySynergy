# VibeRelay

A single-owner voice studio and MCP bridge for Linux. Choose an AI agent, a speech recognizer and a speaking voice separately. Use the web app from your phone or desktop. This is an experimental release.

| Mode | Speech input | AI | Speech output |
| --- | --- | --- | --- |
| Chained | Local faster-whisper, OpenAI or compatible transcription endpoint | Muse main chat, Claude, Hermes Agent, GPT, a compatible local model or a remote MCP tool | Piper, local device voice, OpenAI, ElevenLabs or compatible PCM service |
| OpenAI Realtime | OpenAI Realtime | Selected agent via a function call | Realtime voice |
| Muse Live | Paired Muse Gadget SDK | Muse primary thread | Muse audio |

Chained mode sends a turn after about 720 ms of silence, with a 44-second cap. It waits for the full text response. **Skip audio** stops playback. Chained mode pauses listening during processing and playback. Realtime uses server speech detection and supports playback interruption, but a relay model may rephrase or omit words. Wait for the agent to respond before starting another request. Ending a call cannot recall an already submitted action.

## First run

Use Python 3.11 or 3.12 on Linux with venv and pip. Install FFmpeg for Piper. From the project directory run

```sh
sh setup.sh --local
.venv/bin/python server.py
```

Omit `--local` for the lightweight server without faster-whisper and Piper. Setup creates a private `.env` only if missing. Open http://127.0.0.1:8787 and enter the generated BRIDGE_PASSWORD from that file. Keep the key private. Demo echoes your text and allows local audio testing. Set DEMO=0 in .env and restart to enable external agents. Restart after any settings change.

For iPhone or Mac access, run one instance behind a private HTTPS reverse proxy with WebSocket support. Set ORIGIN to the exact external origin without a path. Preserve the Host header, proxy to 127.0.0.1:8787, and disable logging of OAuth callback query strings. Keep the page in the foreground and allow microphone access. Calls end after 30 minutes at most. Use headphones for full duplex. Background audio and iOS device compatibility have not been verified.

## Local speech without a cloud speech key

1. Set WHISPER_MODEL to a multilingual model like base or a local model directory. First use of a model name downloads weights. Device speech uses voices the browser marks local for the selected language. Without a matching voice, output is text only.
2. To use Piper on the server, download a voice and review its model license. For example, run the following in a private directory outside the repository with the virtual environment activated.

```sh
python -m piper_tts.download_voices en_US-lessac-low
```

3. Set the following in .env using your actual path. Keep the adjacent .onnx.json file. Choose English and the matching Piper voice. Add more named paths to the JSON object for other languages.

```dotenv
PIPER_VOICES='{"Lessac English":"/absolute/path/en_US-lessac-low.onnx"}'
```

Use a local agent such as Ollama for a fully local chain after the model downloads. Muse still requires a paired account and its network service. Chosen languages guide transcription and device voice filtering. The agent determines the reply language. Native Muse controls its own voice.

## Agent setup

- **Muse** — Follow the [official Linux SDK guide](https://github.com/facebookincubator/muse-gadget-sdk/tree/main/linux). Review the device permissions first. Pair with the Muse app using its SDK token and Bluetooth flow on an isolated, least-privileged account. The installed gadget service may allow Muse to execute commands on that account. Do not run VibeRelay as root. The bridge needs the musegadget CLI on PATH and permission to use its service socket. Test with `musegadget doctor`. Chained, text and MCP requests use `send-user-msg --wait 90 -` via stdin with no side-chat ID. A simultaneous message from another client can be mistaken for the answer. Use only one sender and check the main chat after any timeout.
- **Muse Live** — Install the official Linux Python package in the bridge venv with `.venv/bin/python -m pip install /path/to/muse-gadget-sdk/linux`. Set MUSE_VM_ID to the exact leased VM ID. This experimental adapter needs SDK access to the existing paired identity and server voice admission. It may replace a current call. Leave it disabled if the SDK state is inaccessible to the service user. Do not copy pairing credentials into the web directory.
- **Claude** — Set ANTHROPIC_API_KEY and optionally CLAUDE_MODEL. This starts an API conversation distinct from Claude.ai history.
- **Hermes Agent** — Enable its OpenAI-compatible API server. Set HERMES_URL to the full endpoint, for example http://127.0.0.1:8642/v1/chat/completions, plus HERMES_KEY if required and HERMES_MODEL as accepted by the server.
- **OpenAI** — OPENAI_API_KEY enables GPT chat, transcription, speech synthesis and the Realtime relay. Set OPENAI_CHAT_MODEL if needed. These are separately billed API calls. Live relay sends audio and the selected agent's replies to OpenAI. This app does not take over a ChatGPT app call.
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

**Web login** can use a generated bridge key, or [Sign in with ChatGPT](https://developers.openai.com/siwc/request-client-id) with a registered client. Set OPENAI_CLIENT_ID, OWNER_EMAIL and the client secret if issued. Register ORIGIN followed by /callback. Only the configured verified email is accepted. Blank BRIDGE_PASSWORD disables key login. Identity sign-in does not provide audio API credentials. Muse uses SDK pairing.

**Outgoing OAuth** uses authorization code with PKCE. The OAuth example shows the provider endpoints and environment variable names for client credentials. For public clients omit client_secret. Register the callback at ORIGIN followed by /return/routeN where N is the zero-based entry position in providers.json. The Connect link uses the corresponding /connect/routeN path. Keep the order stable. Use the provider's required scopes and auth_method. Reconnect after expiry, sign-out or restart. Tokens stay in server memory. Only the owner should access this installation.

**Incoming MCP** provides list_agents, ask_agent and ask_muse. For a trusted local stdio client, use the absolute path to .venv/bin/python with arguments containing the absolute server.py path and --stdio. For HTTP set a separate random MCP_TOKEN of at least 32 characters and use /mcp/ with Authorization Bearer authentication. HTTP is disabled without the token. Clients requiring an OAuth-protected MCP server need an external OAuth gateway. The web login is separate. Prefer HTTP when the web app is active because stdio runs in its own process with its own locks.

## Privacy and validation

Anyone with bridge access can instruct enabled agents, including tools with side effects. Keep approval controls enabled in those agents. Use typed messages for consequential actions. Never expose the server directly to the internet. Configure only destinations you trust. Audio goes to selected speech services and messages to the chosen agent. API chat history is held in memory for up to 20 messages per agent per channel, shared by that owner's tabs. Clear local chat clears the visible transcript and web context for that agent. Remote histories and agent actions remain. Sign-out clears provider tokens. Restart clears memory.

Run `.venv/bin/python -m unittest -v`. The optional local audio test runs when PIPER_TEST_MODEL is set to an English .onnx path and the local dependencies are available. Cloud routing tests use mocks. No paired Muse hardware, paid provider account or OAuth registration is included. This project is independent of the providers.
