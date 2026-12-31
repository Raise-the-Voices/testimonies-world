#!/usr/bin/env bash
# gen-dev-key.sh — prints a new TESTIMONIALS_FERNET_KEY for backend/.env.
#
# On a server that already has a key, do not replace it: everything encrypted
# with the old key would become unreadable. Keep a copy of a live key off the
# server, because database backups do not contain it.
#
# Every developer makes their own.

set -euo pipefail

cd "$(dirname "$0")/../backend"
KEY=$(.venv/bin/python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
cat <<EOF
Add to backend/.env (or your local override file):

TESTIMONIALS_FERNET_KEY=$KEY

Key generated. Each developer generates their own.
EOF
