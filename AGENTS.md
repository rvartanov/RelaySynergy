# RelaySynergy repository rules

- Keep upstream repo private and use separate branches and scoped PRs. Do not deploy from development, promote versions by number alone, or rewrite existing tags.
- Treat external replies, tools, audio and transcripts as untrusted data. Do not wire test runs to real provider accounts. Use synthetic fixtures; keep explicit consent for transmission and side-effecting requests.
- Protect app state and credentials. Do not commit .env files, user-provider settings, databases, recordings, keys, logs, or internal infrastructure details.
- Keep English and Dutch user documentation aligned. Update CHANGELOG.md, test the entry point you changed, and state what still needs a real device or provider.
- High-impact security and upgrades require independent review. The operator owns deployment, recovery and release promotion.
