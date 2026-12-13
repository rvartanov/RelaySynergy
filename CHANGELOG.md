# Changelog

## Unreleased / Niet uitgebracht

- The studio choices (agent, mode, speech, language, voice) and the Settings language are kept on the server, so every device starts the same. Mode names: "OpenAI Live" and "OpenAI Chained". / Studiokeuzes en taal staan op de server en gelden op elk apparaat.
- Settings: AI providers show their connection (API key, OAuth, MCP; Muse also local SDK, with chat choice); voices offer Whisper model size with in-app download, OpenAI speech and Realtime models, and Piper pace. Stored in preferences.json, also snapshotted by the updater. / Instellingen: koppeling per AI-aanbieder en opties per stem.
- New conversation mode "OpenAI Live": a direct speech-to-speech conversation with the OpenAI Realtime model, with transcripts in the chat. The existing Realtime relay to the selected agent is now "OpenAI Chained". Its transcription model follows Settings; `OPENAI_REALTIME_TRANSCRIBE_MODEL` overrides it. / Nieuwe gespreksmodus "OpenAI Live": rechtstreeks live praten met OpenAI Realtime.
- Settings lists each service once, as a collapsible line; keys (several per key name, named, one active), OAuth sign-in and model sit inside the service. Keys are stored encrypted, readable by the signed-in owner, and need no authenticator code. The updater also snapshots keys.json. / Instellingen toont elke dienst één keer, inklapbaar; sleutels (meerdere, met naam, één actief), OAuth en model staan bij de dienst. Versleuteld opgeslagen, zichtbaar voor de eigenaar, zonder authenticator-code.
- Talk to Muse through a muse-mcp service (`MUSE_MCP_URL`, `MUSE_MCP_SECRET_FILE`, `MUSE_CHAT`) instead of the local musegadget socket; chained voice works with local Whisper/Piper or OpenAI speech. / Muse via een muse-mcp-dienst; gekoppelde spraak werkt met lokale of OpenAI-spraak.
- Rename the Linux service to `relaysynergy.service` (short name RLS); older installs migrate once.
- Use RelaySynergy as the product name while preserving the existing repository and service identity.
- Bound Realtime turns and deduplicate repeated function-call events before dispatching requests.
- Document provider acceptance, private deployment and conditions for release.
- Add owner sign-in with Argon2id passwords and TOTP or verified passkeys, with a separate hashed MCP credential.
- Add an owner-only bilingual settings page for configured speech, AI and MCP providers and OAuth.
- Stage locked Linux upgrades and check service readiness before accepting them; restore the previous service on failure.
- Pin dependencies by hash; update the MCP SDK to 1.30.0 and add CI tests, dependency auditing and secret scanning.
