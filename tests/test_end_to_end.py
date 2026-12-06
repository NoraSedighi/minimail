import socket
import tempfile
import threading
import unittest
import uuid
from pathlib import Path

from mailserver.auth import AuthService
from mailserver.client_handler import ClientHandler
from mailserver.mailbox import MailboxService
from mailserver.protocol import recv_message, send_message
from mailserver.server import MailTCPServer
from mailserver.storage import Storage


class MailFlowIntegrationTests(unittest.TestCase):
    def test_register_login_send_and_receive(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            storage = Storage(Path(temp_dir) / "mail.sqlite3")
            auth = AuthService(storage)
            mailbox = MailboxService(storage, "a.test")
            app = ClientHandler(auth, mailbox, "a.test")
            server = MailTCPServer(("127.0.0.1", 0), app)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def request(sock, payload):
                send_message(sock, payload)
                return recv_message(sock)

            try:
                host, port = server.server_address
                with socket.create_connection((host, port), timeout=5) as alice:
                    alice.settimeout(5)
                    self.assertEqual(request(alice, {
                        "type": "REGISTER", "user": "Alice", "password": "pass"
                    })["code"], 200)
                    self.assertEqual(request(alice, {
                        "type": "LOGIN", "user": "ALICE", "password": "pass"
                    })["code"], 200)
                    msg_id = str(uuid.uuid4())
                    sent = request(alice, {
                        "type": "SEND", "msg_id": msg_id, "to": "BOB@A.TEST",
                        "subject": "Integration", "body": "Hello Bob", "attachments": []
                    })
                    self.assertEqual(sent["code"], 550)  # Bob is not registered yet.
                    request(alice, {"type": "QUIT"})

                with socket.create_connection((host, port), timeout=5) as bob:
                    bob.settimeout(5)
                    self.assertEqual(request(bob, {
                        "type": "REGISTER", "user": "Bob", "password": "pass"
                    })["code"], 200)
                    self.assertEqual(request(bob, {
                        "type": "LOGIN", "user": "BOB", "password": "pass"
                    })["code"], 200)
                    request(bob, {"type": "QUIT"})

                with socket.create_connection((host, port), timeout=5) as alice:
                    alice.settimeout(5)
                    self.assertEqual(request(alice, {
                        "type": "LOGIN", "user": "alice", "password": "pass"
                    })["code"], 200)
                    sent = request(alice, {
                        "type": "SEND", "msg_id": msg_id, "to": "BOB@A.TEST",
                        "subject": "Integration", "body": "Hello Bob", "attachments": []
                    })
                    self.assertEqual(sent["code"], 200)
                    request(alice, {"type": "QUIT"})

                with socket.create_connection((host, port), timeout=5) as bob:
                    bob.settimeout(5)
                    self.assertEqual(request(bob, {
                        "type": "LOGIN", "user": "bob", "password": "pass"
                    })["code"], 200)
                    inbox = request(bob, {"type": "LIST"})
                    self.assertEqual(inbox["code"], 200)
                    self.assertEqual(len(inbox["messages"]), 1)
                    self.assertEqual(inbox["messages"][0]["msg_id"], msg_id)
                    fetched = request(bob, {"type": "FETCH", "msg_id": msg_id})
                    self.assertEqual(fetched["code"], 200)
                    self.assertEqual(fetched["mail"]["body"], "Hello Bob")
                    request(bob, {"type": "QUIT"})
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
