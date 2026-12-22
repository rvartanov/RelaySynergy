# RelaySynergy production checklist / Productiechecklist

This is a release-candidate checklist, not a statement that the demo has been replaced. The product, repository and Linux service are all named RelaySynergy (RLS); an installation from before the rename needs the one-time migration in docs/upgrades.md. Do not change the live installation as part of a cloud build.

## Integration matrix / Integratiematrix

| Path | Credential or configuration | Acceptance gate |
| --- | --- | --- |
| Local chain: faster-whisper → local agent → Piper | Installed models; no cloud speech key | Run a real Dutch and English audio turn through the browser with the network disabled after model download. |
| Chained Muse text | Official Gadget SDK pairing on a dedicated unprivileged account | Confirm one turn reaches only the designated main chat and its reply is read out. Check timeout without automatic replay. |
| Native Muse live | Paired SDK, exact leased VM ID and audio admission | Test mic/playback, interruption, disconnect, unavailable lease and existing-call behavior with an opted-in account. |
| GPT, Claude, Hermes and compatible chat endpoints | Configured chat adapters, API keys only when required | Test one non-sensitive turn against each selected deployment. Claude API is not the existing Claude chat. |
| OpenAI or compatible STT/TTS; ElevenLabs; device voice | Provider-specific credentials or local voice | Test language, voice selection, text-only fallback and provider errors. |
| OpenAI Realtime relay | Billed OpenAI API, configured model and voice | Test microphone admission, one relay per spoken turn (also when interrupted), interruption, no repeat submission, and what the app transmits. Readback is not guaranteed verbatim. |
| Incoming MCP | Local stdio or scoped HTTP bearer credential | Check discovery and auth. Confirm mutating relay calls require explicit user intent. Test ChatGPT Live integration separately; an HTTP bearer endpoint alone is not a ChatGPT OAuth gateway. |
| Outgoing remote MCP and provider OAuth | Preconfigured server and tool, documented PKCE OAuth where supported | Discover and test a non-mutating tool with a test identity. Check expiry, disconnect and no token reuse for a different provider. |
| ChatGPT Live without a separately billed audio API | Supported ChatGPT/MCP host, approved connection | Confirm that the actual account and voice client support MCP invocation. Do not assume it continuously relays turns or speaks replies verbatim. |
| Human sign-in | Password and a configured second factor | Test enrollment, sign-in, fallback, logout, session revocation, recovery, origin isolation and phone UI over HTTPS. |
| Upgrade / rollback | Independently reviewed revision and operator access | Rehearse on an isolated copy with real systemd, verify health and check a forced failure returns to the previous working revision. |

## Before a live change / Vóór ingebruikname

- Work in a private branch and PR. Do not merge or deploy before owner review. Verify source and artifact provenance, secrets and privacy, dependencies, and test evidence.
- Keep production behind private HTTPS. Enroll credentials explicitly; do not copy pairing state, API keys, OAuth grants or recordings out of an existing installation. No direct internet listener.
- Current source supports several adapter types; that does not verify each provider/account. Do not use a paid key or a personal chat for automated tests or silently fall back to another provider.
- Keep per-service encrypted backup and documented recovery, private exposure and alerts. Independently review authentication, migrations and rollback.
- NL: gebruik een aparte testinstallatie; test telefoon en desktop, beide talen en het terugvalpad. Behoud de werkende installatie tot de eigenaar de release, toegang en ingebruikname heeft goedgekeurd.

## Primary references

- [Muse Gadget SDK](https://github.com/facebookincubator/muse-gadget-sdk)
- [OpenAI Realtime WebSocket guide](https://developers.openai.com/api/docs/guides/realtime-websocket)
- [MCP HTTP authorization](https://modelcontextprotocol.io/specification/latest/basic/authorization)
