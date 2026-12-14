"""Run the required 1 MiB cross-domain attachment test and append results.csv."""
import argparse
import csv
import hashlib
import os
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from client.connection import MailConnection
from mailserver.attachments import describe_files, public_metadata


def request(connection, payload):
    return connection.request(payload)


def login(port, user, password):
    connection = MailConnection("127.0.0.1", port)
    connection.connect()
    request(connection, {"type": "REGISTER", "user": user, "password": password})
    reply = request(connection, {"type": "LOGIN", "user": user, "password": password})
    if reply.get("code") != 200:
        raise RuntimeError(f"LOGIN failed for {user}: {reply}")
    return connection


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="normal")
    parser.add_argument("--sender-port", type=int, default=12525)
    parser.add_argument("--receiver-port", type=int, default=12526)
    args = parser.parse_args()

    root = ROOT
    work = root / "runtime" / "transfer-test" / args.label
    work.mkdir(parents=True, exist_ok=True)
    source = work / "one-mib.bin"
    source.write_bytes(os.urandom(1_048_576))
    files = describe_files([source])

    alice = login(args.sender_port, "alice", "alice-pass")
    bob = login(args.receiver_port, "bob", "bob-pass")
    msg_id = str(uuid.uuid4())
    payload = {
        "type": "SEND",
        "msg_id": msg_id,
        "to": "bob@b.test",
        "subject": f"1 MiB test - {args.label}",
        "body": "MiniMail transfer test",
        "attachments": public_metadata(files),
    }

    started = time.monotonic()
    sent = alice.send_email(payload, files)
    duration = time.monotonic() - started
    result = "success" if sent.get("code") == 200 else f"failed:{sent.get('code')}"

    downloaded = []
    if sent.get("code") == 200:
        fetched, downloaded = bob.fetch_email(msg_id, work / "downloads")
        if fetched.get("code") != 200 or len(downloaded) != 1:
            result = "failed:fetch"
        elif source.stat().st_size != Path(downloaded[0]).stat().st_size:
            result = "failed:size"
        elif sha256(source) != sha256(downloaded[0]):
            result = "failed:hash"

    results = root / "results" / "results.csv"
    results.parent.mkdir(parents=True, exist_ok=True)
    new_file = not results.exists()
    with results.open("a", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        if new_file:
            writer.writerow(["mode", "file_bytes", "duration_seconds", "result", "sha256"])
        writer.writerow([args.label, source.stat().st_size, f"{duration:.6f}", result, sha256(source)])

    alice.close()
    bob.close()
    print(f"{args.label}: {result}, {duration:.3f}s, sha256={sha256(source)}")
    if result != "success":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
