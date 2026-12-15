#!/bin/sh
# Start HydraDB, wait until it is ready, then serve the API. If either exits, the container exits.
set -e
cd "$(dirname "$0")"
/usr/local/bin/graph-node &
db=$!
i=0
until python - <<'PY' 2>/dev/null
import socket; socket.create_connection(("127.0.0.1", 7687), 1)
PY
do
  i=$((i + 1)); [ $i -gt 120 ] && { echo "HydraDB did not start"; exit 1; }
  kill -0 $db 2>/dev/null || { echo "HydraDB exited"; exit 1; }
  sleep 1
done
echo "HydraDB ready after ${i}s"
exec uvicorn clausegraph.api:app --host 0.0.0.0 --port 7860 --workers 1
