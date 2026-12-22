import os
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

from client.connection import MailConnection
from mailserver.attachments import describe_files, public_metadata
from mailserver.auth import AuthService
from mailserver.client_handler import ClientHandler
from mailserver.mailbox import MailboxService
from mailserver.resolver import Resolver
from mailserver.server import MailTCPServer
from mailserver.storage import Storage
from nameserver.server import NameServer


def start_server(root, domain, accounts, resolver=None, relay_port=2525):
    storage = Storage(Path(root) / domain / "mail.sqlite3")
    auth = AuthService(storage)
    for user, password in accounts:
        auth.register(user, password)
    mailbox = MailboxService(storage, domain)
    app = ClientHandler(
        auth, mailbox, domain, resolver=resolver, relay_port=relay_port,
        temp_dir=Path(root) / domain / "tmp",
    )
    server = MailTCPServer(("127.0.0.1", 0), app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def login(port, user, password):
    connection = MailConnection("127.0.0.1", port)
    connection.connect()
    reply = connection.request({"type": "LOGIN", "user": user, "password": password})
    if reply.get("code") != 200:
        raise AssertionError(reply)
    return connection


class FullAttachmentFlowTests(unittest.TestCase):
    def test_cross_domain_attachment_send_fetch_and_delete(self):
        with tempfile.TemporaryDirectory() as root:
            server_b, thread_b = start_server(root, "b.test", [("bob", "bob-pass")])

            zone_path = Path(root) / "zones.txt"
            zone_path.write_text(
                "b.test MX 30 10 mail.b.test\n"
                "mail.b.test A 30 127.0.0.1\n",
                encoding="utf-8",
            )
            name_server = NameServer(str(zone_path), "127.0.0.1", 0).start()
            resolver = Resolver("127.0.0.1", name_server.port, timeout=0.2)
            server_a, thread_a = start_server(
                root,
                "a.test",
                [("alice", "alice-pass")],
                resolver=resolver,
                relay_port=server_b.server_address[1],
            )

            alice = bob = None
            try:
                alice = login(server_a.server_address[1], "alice", "alice-pass")
                bob = login(server_b.server_address[1], "bob", "bob-pass")

                source = Path(root) / "payload.bin"
                source.write_bytes(os.urandom(256 * 1024))
                files = describe_files([source])
                msg_id = str(uuid.uuid4())
                sent = alice.send_email(
                    {
                        "type": "SEND",
                        "msg_id": msg_id,
                        "to": "bob@b.test",
                        "subject": "attachment",
                        "body": "cross-domain",
                        "attachments": public_metadata(files),
                    },
                    files,
                )
                self.assertEqual(sent["code"], 200, sent)

                inbox = bob.request({"type": "LIST"})
                self.assertEqual([item["msg_id"] for item in inbox["messages"]], [msg_id])
                fetched, saved = bob.fetch_email(msg_id, Path(root) / "downloads")
                self.assertEqual(fetched["code"], 200)
                self.assertEqual(len(saved), 1)
                self.assertEqual(Path(saved[0]).read_bytes(), source.read_bytes())

                deleted = bob.request({"type": "DELETE", "msg_id": msg_id})
                self.assertEqual(deleted["code"], 200)
                self.assertFalse(Path(root, "b.test", "attachments", msg_id).exists())
            finally:
                if alice:
                    alice.close()
                if bob:
                    bob.close()
                server_a.shutdown(); server_a.server_close(); thread_a.join(timeout=3)
                server_b.shutdown(); server_b.server_close(); thread_b.join(timeout=3)
                name_server.stop()


if __name__ == "__main__":
    unittest.main()
