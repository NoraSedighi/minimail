# MiniMail

MiniMail is the course project implementation of a small TCP email system. It includes a command-line client, two persistent mail servers, a UDP name server, cross-domain delivery, attachments, Docker deployment, and automated tests.

## Features

- 4-byte big-endian length-prefixed UTF-8 JSON protocol
- `REGISTER`, `LOGIN`, `QUIT`, `SEND`, `LIST`, `FETCH`, and `DELETE`
- PBKDF2 password hashing and SQLite persistence
- Concurrent client connections
- UDP A/MX name server, TTL cache, timeout, and retry handling
- `HELLO`/`RELAY` delivery between domains with duplicate protection
- Raw TCP attachment upload, relay, download, SHA-256 verification, and cleanup
- Docker Compose topology for `a.test`, `b.test`, `c.test`, and the name server

No third-party Python packages are required. Python 3.10+ and Docker Compose are recommended.

## Run the automated tests

```bash
python3 -m unittest discover -s tests -v
```

## Start the complete system

Load the reference image supplied with the assignment once:

```bash
docker load -i minimail-reference-1.0.tar.gz
```

Then start all services:

```bash
docker compose up --build
```

Host ports are:

- `a.test`: `127.0.0.1:12525` (`alice` / `alice-pass`)
- `b.test`: `127.0.0.1:12526` (`bob` / `bob-pass`)
- `c.test` reference server: `127.0.0.1:12527` (`carol` / `carol-pass`)

## Use the client

For `a.test`:

```bash
MAIL_HOST=127.0.0.1 MAIL_PORT=12525 MAIL_DOMAIN=a.test python3 -m client.main
```

For `b.test`:

```bash
MAIL_HOST=127.0.0.1 MAIL_PORT=12526 MAIL_DOMAIN=b.test python3 -m client.main
```

The client accepts comma-separated attachment paths while sending. Received files are written to `downloads/` by default; set `MAIL_DOWNLOAD_DIR` to change it.

## Required 1 MiB test

With the containers running:

```bash
python3 scripts/run_transfer_test.py --label normal
sh scripts/run_packet_loss_test.sh
```

Both runs append measured data to `results/results.csv`. Capture traffic with Wireshark or `tcpdump`, save the `.pcap` under `results/`, and replace the packet-number placeholders in `results/report.md`.

Example capture from the Docker network:

```bash
docker compose exec -T mail-a tcpdump -i eth0 -w /data/minimail.pcap
```

## Configuration

The mail server reads these environment variables:

- `DOMAIN` or `MAIL_DOMAIN`
- `MAIL_HOST`, `MAIL_PORT`
- `NAME_SERVER`, `DNS_PORT`, `DNS_TIMEOUT`, `DNS_RETRIES`
- `RELAY_PORT`
- `MAIL_DATA_DIR`, `MAIL_LOG_DIR`, `MAIL_ATTACHMENT_DIR`, `MAIL_TEMP_DIR`
- `ACCOUNTS` as comma-separated `user:password` pairs for optional initial accounts

The name server reads `ZONES_FILE`, `BIND_HOST`, and `DNS_PORT`. Domain records are in `zones.txt`.

## Runtime files

Databases, logs, temporary uploads, downloaded files, and Docker runtime volumes are ignored by Git. Delivery IDs and content hashes remain in SQLite after a message is deleted so duplicate `msg_id` handling stays correct.
