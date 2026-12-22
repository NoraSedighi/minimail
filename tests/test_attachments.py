import hashlib
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from mailserver.attachments import (
    describe_files,
    receive_attachments,
    send_attachments,
    validate_attachments,
)
from mailserver.protocol import recv_message, send_message


class AttachmentHelperTests(unittest.TestCase):
    def test_metadata_validation(self):
        good = [{"name": "a.txt", "size": 0, "sha256": hashlib.sha256(b"").hexdigest()}]
        self.assertEqual(validate_attachments(good), good)
        for bad in (
            [{"name": "../a", "size": 0, "sha256": "0" * 64}],
            [{"name": "a", "size": -1, "sha256": "0" * 64}],
            [{"name": "a", "size": 1, "sha256": "ABC"}],
        ):
            with self.assertRaises(ValueError):
                validate_attachments(bad)

    def test_stream_round_trip(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "sample.bin"
            source.write_bytes(b"abc" * 100_000)
            described = describe_files([source])
            left, right = socket.socketpair()
            try:
                thread = threading.Thread(target=send_attachments, args=(left, described))
                thread.start()
                items, received_dir, hashes_ok = receive_attachments(
                    right, described, temp_dir
                )
                thread.join(timeout=3)
                self.assertTrue(hashes_ok)
                self.assertEqual(Path(items[0]["temp_path"]).read_bytes(), source.read_bytes())
                self.assertFalse(thread.is_alive())
                Path(items[0]["temp_path"]).unlink()
                Path(received_dir).rmdir()
            finally:
                left.close()
                right.close()

    def test_hash_mismatch_drains_stream_and_keeps_framing(self):
        metadata = [{"name": "bad.bin", "size": 3, "sha256": "0" * 64}]
        with tempfile.TemporaryDirectory() as temp_dir:
            left, right = socket.socketpair()
            try:
                left.sendall(b"abc")
                send_message(left, {"type": "LIST"})
                _, received_dir, hashes_ok = receive_attachments(
                    right, metadata, temp_dir
                )
                self.assertFalse(hashes_ok)
                self.assertEqual(recv_message(right), {"type": "LIST"})
                for path in Path(received_dir).iterdir():
                    path.unlink()
                Path(received_dir).rmdir()
            finally:
                left.close()
                right.close()


if __name__ == "__main__":
    unittest.main()
