#!/bin/sh
# Prepare an isolated checkout without starting a service or configuring accounts.
set -eu
cd "$(dirname "$0")"
umask 077
case ${1-} in
  '') lock=requirements.lock ;;
  --local) lock=requirements-local.lock ;;
  *) echo 'Usage: sh setup.sh [--local]' >&2; exit 2 ;;
esac
[ "$#" -le 1 ] || { echo 'Usage: sh setup.sh [--local]' >&2; exit 2; }
[ "$(id -u)" != 0 ] || { echo 'Use an unprivileged user.' >&2; exit 1; }
[ ! -L .venv ] || { echo 'Managed environment: use upgrade-linux.sh.' >&2; exit 1; }
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r "$lock"
if [ ! -e .env ] && [ ! -L .env ]; then
  (set -C; cat .env.example > .env)
fi
printf '%s\n' 'Dependencies installed. No service started, credentials generated, or providers contacted.' 'See README.md and SECURITY.md before setting up owner sign-in.'
