"""Backward-compatible imports for the shared MiniMail framing helpers."""
from mailserver.protocol import MAX_PAYLOAD, recv_exact, recv_message, send_message

__all__ = ["MAX_PAYLOAD", "recv_exact", "recv_message", "send_message"]
