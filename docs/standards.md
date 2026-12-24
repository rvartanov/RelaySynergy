# Shared standards: what RelaySynergy applies

RelaySynergy follows the standards that every project of the family shares. They live in two
private repositories of the maintainer: `one-ops` (way of working, security baseline,
notifications, the template for agent rules) and `design-system` (look and interface rules). This
page says which version the app was last compared with, how it meets it, and where it differs. A
stricter rule in [AGENTS.md](../AGENTS.md) wins.

## Standards applied

Last compared: 24-12-2026.

| File in `one-ops` | SHA-256 of the version applied |
|---|---|
| `docs/shared-standards.md` | `2704280a8dadce1b8b923ad4569207be27eab0c8cc8394843da98dbe7079cc0b` |
| `docs/security-baseline.md` | `85e57edb7f71eab81b66fdacd60a7d2b47db7d9d5529b3f616897ff789c053a6` |
| `docs/notifications.md` | `a05acbde685a29deaf4f1d74ab420752c81fbf7cd921c73812425b92fa1fbede` |
| `templates/AGENTS.md` | `25dca8d8c3aa234a1ea049c68a38b9149a14f1fc7d51bdd0cd264622fcfe4447` |
| `templates/CHANGELOG.md` | `187c936c2659ffaeb975534e256994c80a4605314bc3f72de81f4da9f505f99f` |

The design system is copied into `web/ds/`; its version stands in
`web/ds/DESIGN-SYSTEM-VERSION`.

**Keeping up.** A regular check in `one-ops` compares this table with its own files and reports
this repository when a file has changed. Then: read the change, close the gap here or open an
issue for it, and update the row (`sha256sum`) and the date in the same pull request.

## How the app meets them

| Standard | Here | Guarded by |
|---|---|---|
| One rules file for agents, one theme per pull request, green CI | `AGENTS.md`, `CLAUDE.md` | `test_standards.py` |
| Neutral names, and docs in the same pull request (2b) | `AGENTS.md`; the check reads added lines only | `tools/check_names.py`, `test_check_names.py` |
| Sign-in: a password only with a second step, passkey and authenticator code both on, a second step that survives a reload (3c, 3e) | [auth.md](auth.md) | `test_auth.py` |
| Failed sign-ins are throttled per client and readable for fail2ban | [operations.md](operations.md) | `test_auth.py`, `test_audit.py` |
| Session cookies, same-origin changes, security headers and content policy | `auth.py`, `server.py` | `test_auth.py`, `test_settings.py` |
| Secrets encrypted with a 256-bit key, the key apart from the data; tokens only as a hash | `relay_keys.py`, `auth.py` | `test_keys.py`, `test_auth.py` |
| Agents: an own token with an end date, only in a header | `MCP_TOKEN_SHA256` and `MCP_TOKEN_EXPIRES` in [auth.md](auth.md) | `test_relay.py` |
| Audit log without secret values, kept 13 months | `relay_audit.py` | `test_audit.py` |
| Post-quantum key exchange (3f) | The app narrows nothing; the proxy and the Python of the installation decide, see [operations.md](operations.md) | Checked by the operator |
| Service restrictions, upgrade with a way back | `install-linux.sh`, `upgrade-linux.sh`, [upgrades.md](upgrades.md) | `test_upgrade.py` |
| Backups and a restore test every quarter | [operations.md](operations.md) | Done by the operator |
| Supply chain: locks with hashes, pinned Actions, secret scan, dependency audit | `.github/`, `requirements.lock` | `.github/workflows/ci.yml` |
| One list of AI providers, model lists that refresh, one scale of thinking levels (1j) | `ai_list.py`, [settings.md](settings.md) | `test_keys.py` |
| House style through tokens only, texts in English and Dutch | `web/ds/`, `web/i18n.js` | `test_style.py`, `test_i18n.py` |
| WCAG 2.2 AA, checked by a machine before merge (rule 29) | axe on every screen, phone and desktop, light and dark | `tools/a11y/check.mjs` |
| One "Updated" control, one section open at a time (rules 3 and 5) | `web/settings.js` | Review before the merge |

## Where the app differs, and why

| Rule | What differs | Why |
|---|---|---|
| Shared 3e, interface 47 | No code by mail, no security mail when a passkey is added, and a passkey cannot be removed on its own. | One person uses the app on a private network, and it sends no mail. Recovery is a command on the server that replaces every factor. Public exposure needs these first. |
| Interface 48 | Settings has no switch between Compact and All open. | It is one short list with one section open; two open sections next to each other add nothing. |
| Shared 1j | No sign-in with an OpenAI account for GPT. | The provider offers it to selected partners only. |
| Notifications (1p) | Does not apply. | The app sends no messages to people or agents on its own. |
| Versions (6) | No version has been released. | The first preview tag is a step of the maintainer; until then an installation runs a reviewed commit. |

Gaps that are not a choice are issues in this repository.
