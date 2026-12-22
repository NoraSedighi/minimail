"""Server-to-server delivery (part 2).

Outbound (we are the sender):  relay_mail() / deliver_remote()
Inbound  (we are the receiver): handle_hello() / handle_relay()

Integration with part 1 is through two things only:
  * the SEND handler calls deliver_remote() when the recipient's domain != our domain
  * the connection loop keeps an InterServerState per connection and dispatches
    HELLO / RELAY to handle_hello / handle_relay (see tests/test_relay.py for a loop)

The mail store passed to handle_relay must provide:
    user_exists(username) -> bool
    deliver(mail: dict)   -> "stored" | "duplicate" | "conflict"   (raise StorageError on failure)
`deliver` must compare from/to/subject/body/attachments for the dedup check and must
remember delivered msg_ids even after the mail is deleted.
"""
import logging
import re
import socket
import uuid

from mailserver.attachments import (
    mail_content_hash,
    public_metadata,
    send_attachments,
    validate_attachments,
)
from mailserver.protocol import recv_message, send_message
from mailserver.resolver import DNSPermanentError, DNSTemporaryError
from mailserver.storage import StorageError

log = logging.getLogger("relay")
RELAY_TIMEOUT = 10.0
DOMAIN_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")


def split_address(addr):
    if not isinstance(addr, str) or addr.count("@") != 1:
        return None
    user, domain = addr.split("@")
    return (user, domain.lower()) if user and domain else None


# ----------------------------------------------------------------- outbound
def relay_mail(resolver, local_domain, mail, *, port=2525, timeout=RELAY_TIMEOUT,
               attachment_sender=send_attachments):
    """Deliver one mail to the destination server. Returns (code, message) where code is
    what the SEND reply to our client should carry: 200, 409, 451 or 550. Never retries."""
    msg_id = mail["msg_id"]
    domain = split_address(mail["to"])[1]
    try:
        ip = resolver.resolve_mail_host(domain)
    except DNSTemporaryError as exc:
        log.error("msg=%s name server unreachable: %s", msg_id, exc)
        return 451, f"Name server did not answer: {exc}"
    except DNSPermanentError as exc:
        log.error("msg=%s domain not found: %s", msg_id, exc)
        return 550, f"Domain not found: {exc}"

    sock = None
    try:
        sock = socket.create_connection((ip, port), timeout=timeout)
        sock.settimeout(timeout)
        send_message(sock, {"type": "HELLO", "domain": local_domain})
        hello = recv_message(sock)
        if hello.get("code") != 200:
            return 451, f"Destination server rejected HELLO: {hello.get('message', hello.get('code'))}"
        send_message(sock, {
            "type": "RELAY", "msg_id": msg_id, "from": mail["from"], "to": mail["to"],
            "subject": mail["subject"], "body": mail["body"],
            "attachments": mail.get("attachments", []),
        })
        resp = recv_message(sock)
        if resp.get("code") == 202 and mail.get("attachments"):
            attachment_sender(sock, mail["attachments"])
            resp = recv_message(sock)
    except (socket.timeout, TimeoutError):
        log.error("msg=%s timed out talking to %s:%d", msg_id, ip, port)
        return 451, f"Destination server {domain} did not answer in {timeout:g}s"
    except (OSError, ValueError) as exc:  # ConnectionError, refused, bad JSON/frame ...
        log.error("msg=%s connection to %s:%d failed: %s", msg_id, ip, port, exc)
        return 451, f"Could not reach destination server: {exc}"
    finally:
        if sock:
            sock.close()

    code, reason = resp.get("code"), resp.get("message", "")
    log.info("msg=%s relay reply code=%s %s", msg_id, code, reason)
    if code == 250:
        return 200, "Delivered"
    if code in (409, 451, 550):
        return code, reason or "Delivery failed"
    return 451, f"Destination server answered {code}: {reason}"


def deliver_remote(resolver, local_domain, sender_user, msg, **kwargs):
    """Called by the SEND handler for a recipient on another domain. Returns the SEND reply."""
    mail = {"msg_id": msg["msg_id"], "from": f"{sender_user}@{local_domain}", "to": msg["to"],
            "subject": msg["subject"], "body": msg["body"],
            "attachments": msg.get("attachments", [])}
    code, message = relay_mail(resolver, local_domain, mail, **kwargs)
    reply = {"type": "SEND", "code": code, "msg_id": msg["msg_id"]}
    if code != 200:
        reply["message"] = message
    return reply


# ------------------------------------------------------------------ inbound
class InterServerState:
    """One per TCP connection. The dispatcher sets fresh=False after every command."""
    def __init__(self):
        self.fresh = True
        self.hello_domain = None


def _reply(kind, code, message=None, **extra):
    r = {"type": kind, "code": code, **extra}
    if message:
        r["message"] = message
    return r


def handle_hello(state, msg):
    if not state.fresh:
        return _reply("HELLO", 403, "HELLO is only allowed as the first command")
    domain = msg.get("domain")
    if not isinstance(domain, str) or not DOMAIN_RE.match(domain.lower()):
        return _reply("HELLO", 400, "Invalid domain")
    state.hello_domain = domain.lower()
    log.info("HELLO from domain %s", state.hello_domain)
    return {"type": "HELLO", "code": 200}


def handle_relay(state, msg, store, local_domain):
    response, prepared = prepare_relay(state, msg, store, local_domain)
    if prepared is None or response["code"] == 202:
        return response
    return complete_relay(store, prepared, [])


def prepare_relay(state, msg, store, local_domain):
    if state.hello_domain is None:
        return _reply("RELAY", 403, "HELLO required before RELAY"), None
    msg_id = msg.get("msg_id")
    try:
        if str(uuid.UUID(msg_id)) != msg_id.lower():
            raise ValueError
    except (ValueError, AttributeError, TypeError):
        return _reply("RELAY", 400, "Invalid msg_id"), None
    sender, rcpt = split_address(msg.get("from")), split_address(msg.get("to"))
    try:
        attachments = validate_attachments(msg.get("attachments"))
    except ValueError:
        attachments = None
    if (not sender or not rcpt or not isinstance(msg.get("subject"), str)
            or not isinstance(msg.get("body"), str) or attachments is None):
        return _reply("RELAY", 400, "Invalid or missing field", msg_id=msg_id), None
    if sender[1] != state.hello_domain:
        log.warning("msg=%s sender domain %s != HELLO domain %s", msg_id, sender[1], state.hello_domain)
        return _reply("RELAY", 403, "Sender domain does not match HELLO", msg_id=msg_id), None
    if rcpt[1] != local_domain.lower() or not store.user_exists(rcpt[0]):
        return _reply("RELAY", 550, "Recipient not found", msg_id=msg_id), None
    mail = {"msg_id": msg_id, "from": msg["from"], "to": msg["to"], "subject": msg["subject"],
            "body": msg["body"], "attachments": attachments}
    if attachments:
        return _reply("RELAY", 202, msg_id=msg_id), mail
    return _reply("RELAY", 250, msg_id=msg_id), mail


def complete_relay(store, mail, received_attachments):
    msg_id = mail["msg_id"]
    try:
        if hasattr(store, "deliver_email"):
            receiver = split_address(mail["to"])[0].lower()
            normalized = {
                "msg_id": msg_id,
                "sender": mail["from"],
                "receiver": receiver,
                "subject": mail["subject"],
                "body": mail["body"],
            }
            outcome = store.deliver_email(
                normalized, mail_content_hash(mail), received_attachments
            )
        else:
            outcome = store.deliver(
                {**mail, "attachments": public_metadata(mail.get("attachments", []))}
            )
    except StorageError as exc:
        log.error("msg=%s storage failure: %s", msg_id, exc)
        return _reply("RELAY", 451, "Temporary storage error", msg_id=msg_id)
    log.info("msg=%s %s -> %s: %s", msg_id, mail["from"], mail["to"], outcome)
    if outcome == "conflict":
        return _reply("RELAY", 409, "msg_id already used with different content", msg_id=msg_id)
    return {"type": "RELAY", "code": 250, "msg_id": msg_id}   # "stored" and "duplicate" both ack
