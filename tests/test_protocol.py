import socket
import threading
import unittest

from mailserver.protocol import recv_message, send_message


class ProtocolTests(unittest.TestCase):
    def test_round_trip(self):
        left, right = socket.socketpair()
        try:
            send_message(left, {"type": "HELLO", "text": "سلام"})
            self.assertEqual(recv_message(right), {"type": "HELLO", "text": "سلام"})
        finally:
            left.close()
            right.close()

    def test_fragmented_frame(self):
        left, right = socket.socketpair()
        try:
            payload = b'{"type":"LIST"}'
            frame = len(payload).to_bytes(4, "big") + payload

            def writer():
                for byte in frame:
                    left.sendall(bytes([byte]))

            thread = threading.Thread(target=writer)
            thread.start()
            self.assertEqual(recv_message(right), {"type": "LIST"})
            thread.join()
        finally:
            left.close()
            right.close()

    def test_back_to_back_frames(self):
        left, right = socket.socketpair()
        try:
            send_message(left, {"type": "LIST"})
            send_message(left, {"type": "QUIT"})
            self.assertEqual(recv_message(right)["type"], "LIST")
            self.assertEqual(recv_message(right)["type"], "QUIT")
        finally:
            left.close()
            right.close()


if __name__ == "__main__":
    unittest.main()
