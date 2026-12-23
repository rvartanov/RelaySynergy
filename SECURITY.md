# Security policy

RelaySynergy is designed for a single owner on loopback or behind a private HTTPS reverse proxy. Exposure tier: **internal** (private network only, never public). It is not built or reviewed for exposure to the internet. To report a problem, use GitHub's private vulnerability reporting (Security tab, "Report a vulnerability") or contact the maintainer privately. Do not include real credentials, audio, personal chats or configuration in public issues or pull requests.

Use a dedicated unprivileged service account. Keep provider credentials and server state out of the checkout and preserve app approvals on downstream agents. Do not send an action to an agent or rerun an uncertain delivery without explicit intent. Read the [checklist before use](docs/production-readiness.md) before an upgrade, release or change in exposure. [docs/standards.md](docs/standards.md) says which security baseline the app follows and where it differs.

NL: blootstellingsniveau intern (alleen privénetwerk, nooit publiek). Meld problemen privé via GitHub (tabblad Security) of bij de beheerder. Deel geen sleutels, opnames of persoonlijke chats. Gebruik geen publieke toegang zonder aparte beoordeling en toestemming.
