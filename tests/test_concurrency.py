import socket
import tempfile
import threading
import unittest
from pathlib import Path

from mailserver.auth import AuthService
from mailserver.client_handler import ClientHandler
from mailserver.mailbox import MailboxService
from mailserver.protocol import recv_message, send_message
from mailserver.server import MailTCPServer
from mailserver.storage import Storage


class ConcurrencyTests(unittest.TestCase):
    def test_five_clients_can_work_at_the_same_time(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            storage = Storage(Path(temp_dir) / "concurrency.sqlite3")
            auth = AuthService(storage)
            mailbox = MailboxService(storage, "a.test")
            app = ClientHandler(auth, mailbox, "a.test")
            server = MailTCPServer(("127.0.0.1", 0), app)
            server_thread = threading.Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            host, port = server.server_address
            barrier = threading.Barrier(5)
            errors = []

            def client_task(index):
                try:
                    with socket.create_connection((host, port), timeout=5) as sock:
                        sock.settimeout(5)
                        send_message(sock, {
                            "type": "REGISTER", "user": f"user{index}",
                            "password": "password"
                        })
                        self.assertEqual(recv_message(sock)["code"], 200)
                        send_message(sock, {
                            "type": "LOGIN", "user": f"user{index}",
                            "password": "password"
                        })
                        self.assertEqual(recv_message(sock)["code"], 200)
                        barrier.wait(timeout=5)
                        send_message(sock, {"type": "LIST"})
                        self.assertEqual(recv_message(sock)["code"], 200)
                        send_message(sock, {"type": "QUIT"})
                        self.assertEqual(recv_message(sock)["code"], 200)
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=client_task, args=(i,)) for i in range(5)]
            try:
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=10)
                self.assertFalse(errors, errors)
                self.assertTrue(all(not thread.is_alive() for thread in threads))
            finally:
                server.shutdown()
                server.server_close()
                server_thread.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
