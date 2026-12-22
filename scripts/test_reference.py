"""Verify text and attachment interoperability in both reference-server directions."""
import os
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from client.connection import MailConnection
from mailserver.attachments import describe_files, public_metadata


def login(port, user, password):
    connection = MailConnection("127.0.0.1", port)
    connection.connect()
    reply = connection.request({"type": "LOGIN", "user": user, "password": password})
    if reply.get("code") != 200:
        raise RuntimeError(f"LOGIN failed for {user}: {reply}")
    return connection


def send_and_verify(sender, receiver, recipient, source, download_dir):
    files = describe_files([source])
    msg_id = str(uuid.uuid4())
    reply = sender.send_email(
        {
            "type": "SEND",
            "msg_id": msg_id,
            "to": recipient,
            "subject": "reference interoperability",
            "body": "MiniMail reference test",
            "attachments": public_metadata(files),
        },
        files,
    )
    if reply.get("code") != 200:
        raise RuntimeError(f"SEND failed: {reply}")
    fetched, saved = receiver.fetch_email(msg_id, download_dir)
    if fetched.get("code") != 200 or len(saved) != 1:
        raise RuntimeError(f"FETCH failed: {fetched}")
    if Path(saved[0]).read_bytes() != Path(source).read_bytes():
        raise RuntimeError("reference attachment content mismatch")


def main():
    with tempfile.TemporaryDirectory(prefix="minimail-reference-") as temp_dir:
        root = Path(temp_dir)
        source = root / "interop.bin"
        source.write_bytes(os.urandom(128 * 1024))
        alice = login(12525, "alice", "alice-pass")
        bob = login(12526, "bob", "bob-pass")
        carol = login(12527, "carol", "carol-pass")
        try:
            send_and_verify(alice, carol, "carol@c.test", source, root / "from-a")
            send_and_verify(carol, bob, "bob@b.test", source, root / "from-c")
        finally:
            alice.close(); bob.close(); carol.close()
    print("reference interoperability: success in both directions")


if __name__ == "__main__":
    main()
