"""Length-prefixed JSON protocol used by both client and server."""
import json
import struct

MAX_PAYLOAD = 1_048_576
HEADER_SIZE = 4


def recv_exact(sock, count):
    """Read exactly count bytes or raise ConnectionError if peer disconnects."""
    if count < 0:
        raise ValueError("count cannot be negative")

    data = bytearray()
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ConnectionError("Connection closed while receiving data")
        data.extend(chunk)
    return bytes(data)


def recv_message(sock):
    """Receive one 4-byte big-endian length-prefixed UTF-8 JSON object."""
    header = recv_exact(sock, HEADER_SIZE)
    length = struct.unpack("!I", header)[0]

    if not 0 < length <= MAX_PAYLOAD:
        raise ValueError("Invalid frame length")

    payload = recv_exact(sock, length)
    try:
        message = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid JSON payload") from exc

    if not isinstance(message, dict):
        raise ValueError("Expected a JSON object")
    return message


def send_message(sock, message):
    """Serialize a dictionary as JSON and send it with a 4-byte length prefix."""
    if not isinstance(message, dict):
        raise ValueError("Expected a JSON object")

    try:
        payload = json.dumps(
            message,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("Message is not valid JSON data") from exc

    if not 0 < len(payload) <= MAX_PAYLOAD:
        raise ValueError("Invalid frame length")

    sock.sendall(struct.pack("!I", len(payload)) + payload)
