#!/bin/bash
# Aggregator auto-start guard: start only if not already running
if pgrep -f '/data/home/aggregator/server.py' >/dev/null 2>&1; then
  echo "aggregator already running"
  exit 0
fi
cd /data/home/aggregator
nohup python3 /data/home/aggregator/server.py > /data/home/aggregator/server.log 2>&1 &
