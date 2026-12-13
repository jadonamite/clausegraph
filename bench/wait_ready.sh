#!/bin/sh
# Wait up to 60 seconds for the HydraDB node's readiness endpoint.
i=0
while [ "$i" -lt 30 ]; do
  if curl -fsS http://127.0.0.1:9090/readyz >/dev/null 2>&1; then
    echo READY
    exit 0
  fi
  i=$((i + 1))
  sleep 2
done
echo "HydraDB did not become ready" >&2
exit 1
