# Checklist before use / Checklist voor gebruik

The automated tests use made-up accounts and mocked services. They do not prove that a provider, account, phone or microphone works. Check the paths you use on your own installation. An installation that still runs under the old service name first needs the one-time migration in [upgrades](upgrades.md).

NL: de automatische tests gebruiken verzonnen accounts en nagemaakte diensten. Ze bewijzen niet dat een dienst, account, telefoon of microfoon werkt. Controleer de routes die je gebruikt op je eigen installatie. Een installatie met de oude dienstnaam heeft eerst de eenmalige overstap in [upgrades](upgrades.md) nodig.

## Verify each path you use / Controleer elke route die je gebruikt

| Path | Credential or configuration | What to check |
| --- | --- | --- |
| Local chain: faster-whisper → local agent → Piper | Installed models; no cloud speech key | Run a real audio turn in each language you use, with the network disabled after the model download. |
| Chained Muse text | Official Gadget SDK pairing on a dedicated unprivileged account | Confirm one turn reaches only the designated main chat and its reply is read out. Check timeout without automatic replay. |
| Native Muse live | Paired SDK, exact leased VM ID and audio admission | Test mic/playback, interruption, disconnect, unavailable lease and existing-call behavior with an opted-in account. |
| Claude, GPT, Gemini, Grok, OpenRouter, a local server, Hermes and compatible chat endpoints | Configured chat adapters, API keys only when required | Test one non-sensitive turn against each selected deployment. Claude API is not the existing Claude chat. |
| OpenAI or compatible STT/TTS; ElevenLabs; device voice | Provider-specific credentials or local voice | Test language, voice selection, text-only fallback and provider errors. |
| OpenAI Realtime relay | Billed OpenAI API, configured model and voice | Test microphone admission, one relay per spoken turn (also when interrupted), interruption, no repeat submission, and what the app transmits. Readback is not guaranteed verbatim. |
| Incoming MCP | Local stdio or scoped HTTP bearer credential | Check discovery and auth. Confirm mutating relay calls require explicit user intent. Test ChatGPT Live integration separately; an HTTP bearer endpoint alone is not a ChatGPT OAuth gateway. |
| Outgoing remote MCP and provider OAuth | Preconfigured server and tool, documented PKCE OAuth where supported | Discover and test a non-mutating tool with a test identity. Check expiry, disconnect and no token reuse for a different provider. |
| ChatGPT Live without a separately billed audio API | Supported ChatGPT/MCP host, approved connection | Confirm that the actual account and voice client support MCP invocation. Do not assume it continuously relays turns or speaks replies verbatim. |
| Human sign-in | Password and a configured second factor | Test enrollment, sign-in, fallback, logout, session revocation, recovery, origin isolation and phone UI over HTTPS. |
| Upgrade / rollback | Independently reviewed revision and operator access | Rehearse on an isolated copy with real systemd, verify health and check a forced failure returns to the previous working revision. |

## Before a change to a running installation / Vóór een wijziging op een draaiende installatie

- Try it first on a separate installation: phone and desktop, both interface languages, and the rollback.
- Check where the source and packages come from, and that no secrets or personal data are in them.
- Keep the app behind private HTTPS, without a direct internet listener. Enter credentials explicitly; do not copy pairing state, API keys, OAuth grants or recordings from another installation.
- Do not use a paid key or a personal chat for automated tests, and do not fall back to another provider silently.
- Have an encrypted backup with a tested restore, and alerts ([operations](operations.md)).
- Have changes to sign-in, keys, migrations and rollback reviewed independently.

NL:

- Probeer het eerst op een aparte installatie: telefoon en computer, beide talen van de app, en de weg terug.
- Controleer waar de broncode en pakketten vandaan komen en dat er geen sleutels of persoonlijke gegevens in staan.
- Houd de app achter privé-HTTPS, zonder rechtstreekse toegang vanaf internet. Voer inloggegevens zelf in; kopieer geen koppelgegevens, API-sleutels, OAuth-toestemmingen of opnamen van een andere installatie.
- Gebruik geen betaalde sleutel of persoonlijke chat voor automatische tests en wijk niet stil uit naar een andere dienst.
- Zorg voor een versleutelde back-up met een geteste terugzetting, en voor meldingen ([beheer](operations.md)).
- Laat wijzigingen aan inloggen, sleutels, migraties en terugval onafhankelijk nakijken.

## Primary references

- [Muse Gadget SDK](https://github.com/facebookincubator/muse-gadget-sdk)
- [OpenAI Realtime WebSocket guide](https://developers.openai.com/api/docs/guides/realtime-websocket)
- [MCP HTTP authorization](https://modelcontextprotocol.io/specification/latest/basic/authorization)
