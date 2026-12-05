"""4-byte big-endian length prefix + UTF-8 JSON (from the project handout).
If your team's part 1 already has this, delete this file and import theirs instead."""
import json
import struct

MAX_PAYLOAD = 1_048_576


def recv_exact(sock, count):
    data = bytearray()
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ConnectionError("Connection closed")
        data.extend(chunk)
    return bytes(data)


def recv_message(sock):
    length = struct.unpack("!I", recv_exact(sock, 4))[0]
    if not 0 < length <= MAX_PAYLOAD:
        raise ValueError("Invalid frame length")
    message = json.loads(recv_exact(sock, length).decode("utf-8"))
    if not isinstance(message, dict):
        raise ValueError("Expected a JSON object")
    return message


def send_message(sock, message):
    payload = json.dumps(message, ensure_ascii=False, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    if not 0 < len(payload) <= MAX_PAYLOAD:
        raise ValueError("Invalid frame length")
    sock.sendall(struct.pack("!I", len(payload)) + payload)
