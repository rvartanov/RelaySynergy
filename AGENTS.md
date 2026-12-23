# RelaySynergy repository rules

These rules apply to any coding agent (and person) changing this repository.

The standards that all projects of the family share apply here too: way of working, security
baseline, notifications and interface rules. [docs/standards.md](docs/standards.md) says which
version this app applies, how, and where it differs. A stricter rule on this page wins. Exposure
tier: internal ([SECURITY.md](SECURITY.md)).

## The repository is public

Nothing personal or sensitive goes into code, tests, fixtures, docs, commit messages, issues
or pull request text: no hostnames, IP addresses, ports of a real install, e-mail addresses,
account or chat ids, names of people, tokens or other secrets, recordings, and no data from a
live system. Use made-up examples (`https://example.test`). The secret scan and the privacy
check in CI must stay green; do not try to get around them.

## How to change it

- One theme per branch and pull request, small, from a fresh `origin/main`. Merge only with
  every CI check green and after a review. Deploying, recovery and release promotion are
  separate maintainer steps. Do not promote versions by number alone or rewrite existing tags.
- Every behaviour change adds a line under `## Unreleased / Niet uitgebracht` in
  `CHANGELOG.md`.
- Names in code, tests, examples and docs are neutral: no people, agents or own machines.
  CI checks the added lines (`tools/check_names.py`) and warns when the source changes without the
  docs; when there is nothing to update, use the label `no-docs`.
- Update the documentation in the same pull request as the code. Keep English and Dutch user
  documentation aligned. Interface text is English in the code and goes through `t(...)`
  (`web/i18n.js`); its Dutch lives in the catalogue `web/i18n/nl.json` (`test_i18n.py` checks it). Dates `dd-mm-yyyy`, 24-hour times.
- The interface follows the shared MegaVibe interface rules and the design system vendored in
  `web/ds/` (version in `DESIGN-SYSTEM-VERSION`; never edit those files, a new need goes into
  the design system first). Own styles use tokens only (`test_style.py`). Plain scripts, no
  build step, no `eval`. WCAG 2.2 AA, phone first.
- `brand/` holds the approved mark and icons ([brand/README.md](brand/README.md)). Use these; never
  draw a new logo. CI runs `tools/check_brand.py` (vendored from the design system, do not edit).
- Treat external replies, tools, audio and transcripts as untrusted data. Do not wire test runs
  to real provider accounts. Keep explicit consent for transmission and side-effecting
  requests.
- Protect app state and credentials. Do not commit `.env` files, provider settings, databases,
  recordings, keys, logs or infrastructure details of a real install.
- Security-sensitive changes (sign-in, keys, secrets, upgrades) need an independent review.

## Updating Python packages

Installs use the hashed locks. Take releases that are at least a week old, change a range in
`requirements*.txt` only when it is too narrow, and regenerate all three locks:

```bash
week=$(date -d '7 days ago' +%F)
for f in requirements requirements-local; do
  uv pip compile $f.txt -o $f.lock --upgrade --universal --generate-hashes --no-header \
    --python-version 3.11 --exclude-newer "$week"
done
uv pip compile requirements-ci.txt -o requirements-ci.lock --upgrade --generate-hashes \
  --python-version 3.12 --exclude-newer "$week"
```

## Checks to run

```bash
.venv/bin/python -m unittest discover -v
ruff check .
mypy --python-executable .venv/bin/python
for f in web/*.js; do node --check "$f"; done
for f in ./*.sh; do sh -n "$f"; done
(cd tools/a11y && npm ci --ignore-scripts && PYTHON=../../.venv/bin/python npm run check)  # needs Chrome
```

Give every long command a time limit and keep temporary files outside the repository. State
in the pull request what still needs a real device or provider.
