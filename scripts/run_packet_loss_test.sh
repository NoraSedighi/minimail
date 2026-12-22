#!/bin/sh
set -eu

docker compose exec -T mail-a ethtool -K eth0 tso off gso off gro off >/dev/null 2>&1 || true
docker compose exec -T mail-a tc qdisc replace dev eth0 root netem delay 10ms loss 1%
trap 'docker compose exec -T mail-a tc qdisc del dev eth0 root 2>/dev/null || true' EXIT
python3 scripts/run_transfer_test.py --label packet-loss
docker compose exec -T mail-a tc -s qdisc show dev eth0
