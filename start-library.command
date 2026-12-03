#!/bin/bash

cd "$(dirname "$0")" || exit 1

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is required. Install it, then run this file again."
  read -r -p "Press Return to close."
  exit 1
fi

if [ -z "${LIBRARY_ADMIN_PASSWORD:-}" ]; then
  printf "Create a librarian password (at least 12 characters): "
  read -s LIBRARY_ADMIN_PASSWORD
  printf "\n"
fi

if [ "${#LIBRARY_ADMIN_PASSWORD}" -lt 12 ]; then
  echo "The password must contain at least 12 characters. Run this file again to retry."
  read -r -p "Press Return to close."
  exit 1
fi

export LIBRARY_ADMIN_PASSWORD
export LIBRARY_ADMIN_USERNAME="${LIBRARY_ADMIN_USERNAME:-librarian}"

echo
echo "Starting Little Library..."
echo "Keep this Terminal window open while the library is in use."
echo "Open http://localhost:8000/admin to manage books."
echo "Sign in with username: librarian and the password you just entered."
echo

exec python3 server.py
