#!/bin/sh
# Installs, upgrades or rolls back the clip factory. See DEPLOYMENT.md, or: ./deploy/install.sh --help
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
for py in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    exec "$py" -I "$here/install.py" "$@"
  fi
done
echo "Python 3.10 or newer is needed to run the installer. On Debian or Ubuntu: sudo apt install python3" >&2
exit 1
