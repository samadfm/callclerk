#!/bin/sh
# Start callclerk and show where to go next. Needs Docker with the compose plugin.
set -e
cd "$(dirname "$0")"
mkdir -p data
docker compose up -d --build
echo
echo "callclerk is starting. Open: http://localhost:${CONSOLE_PORT:-8088}"
sleep 8
if [ -f data/setup-code.txt ]; then
  echo "First-time setup code: $(cat data/setup-code.txt)"
fi
