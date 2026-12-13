# Changelog

## Unreleased / Niet uitgebracht

- Settings has a Keys section: the owner enters API keys and the muse-mcp secret with a fresh authenticator code; stored encrypted, never shown again. / Instellingen heeft een onderdeel Sleutels: versleuteld opgeslagen, invoer met een nieuwe authenticator-code.
- Talk to Muse through a muse-mcp service (`MUSE_MCP_URL`, `MUSE_MCP_SECRET_FILE`, `MUSE_CHAT`) instead of the local musegadget socket; chained voice works with local Whisper/Piper or OpenAI speech. / Muse via een muse-mcp-dienst; gekoppelde spraak werkt met lokale of OpenAI-spraak.
- Rename the Linux service to `relaysynergy.service` (short name RLS); older installs migrate once.
- Use RelaySynergy as the product name while preserving the existing repository and service identity.
- Bound Realtime turns and deduplicate repeated function-call events before dispatching requests.
- Document provider acceptance, private deployment and conditions for release.
- Add owner sign-in with Argon2id passwords and TOTP or verified passkeys, with a separate hashed MCP credential.
- Add an owner-only bilingual settings page for configured speech, AI and MCP providers and OAuth.
- Stage locked Linux upgrades and check service readiness before accepting them; restore the previous service on failure.
- Pin dependencies by hash; update the MCP SDK to 1.30.0 and add CI tests, dependency auditing and secret scanning.
