"""Synchronous client for JSON commands and raw attachment streams."""
import socket
import tempfile
from pathlib import Path

from mailserver.attachments import (
    cleanup_temp,
    move_received_files,
    receive_attachments,
    send_attachments,
)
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

    def send_email(self, message, described_files):
        if self.sock is None:
            raise ConnectionError("Not connected")
        send_message(self.sock, message)
        response = recv_message(self.sock)
        if response.get("code") == 202:
            send_attachments(self.sock, described_files)
            response = recv_message(self.sock)
        return response

    def fetch_email(self, msg_id, download_dir):
        if self.sock is None:
            raise ConnectionError("Not connected")
        send_message(self.sock, {"type": "FETCH", "msg_id": msg_id})
        response = recv_message(self.sock)
        attachments = response.get("mail", {}).get("attachments", [])
        if response.get("code") != 200 or not attachments:
            return response, []

        temp_root = Path(tempfile.gettempdir()) / "minimail-client"
        received, temp_dir, hashes_ok = receive_attachments(
            self.sock, attachments, temp_root
        )
        if not hashes_ok:
            cleanup_temp(temp_dir)
            raise ConnectionError("Downloaded attachment hash mismatch")
        try:
            saved = move_received_files(received, download_dir)
        finally:
            cleanup_temp(temp_dir)
        return response, saved

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            finally:
                self.sock = None
