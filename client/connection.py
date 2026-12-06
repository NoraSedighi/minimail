"""Small synchronous client for the length-prefixed JSON protocol."""
import socket

from mailserver.protocol import recv_message, send_message


class MailConnection:
    def __init__(self, host="127.0.0.1", port=2525):
        self.host = host
        self.port = port
        self.sock = None

    def connect(self):
        self.sock = socket.create_connection((self.host, self.port), timeout=10)
        self.sock.settimeout(30)

    def request(self, message):
        if self.sock is None:
            raise ConnectionError("Not connected")
        send_message(self.sock, message)
        return recv_message(self.sock)

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            finally:
                self.sock = None
