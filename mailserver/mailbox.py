"""Mailbox validation and local/remote delivery operations."""
import uuid

from mailserver.attachments import mail_content_hash, public_metadata, validate_attachments
from mailserver.relay import DOMAIN_RE, deliver_remote
from mailserver.storage import Storage


class MailboxService:
    def __init__(self, storage: Storage, domain: str):
        self.storage = storage
        self.domain = domain.lower()

    def valid_message_id(self, value):
        if not isinstance(value, str):
            return False
        try:
            return str(uuid.UUID(value)) == value.lower()
        except (ValueError, AttributeError):
            return False

    def send(self, sender_username, request):
        """Compatibility helper for text-only local delivery."""
        code, mail = self.prepare_send(sender_username, request)
        if code != 200 or mail["attachments"]:
            return code, None
        if mail["recipient_domain"] != self.domain:
            return 550, None
        result = self.deliver_local(mail, [])
        return (409, None) if result == "conflict" else (200, mail["msg_id"])

    def prepare_send(self, sender_username, request):
        required = ("msg_id", "to", "subject", "body", "attachments")
        if any(key not in request for key in required):
            return 400, None

        msg_id = request["msg_id"]
        recipient = request["to"]
        subject = request["subject"]
        body = request["body"]
        try:
            attachments = validate_attachments(request["attachments"])
        except ValueError:
            return 400, None

        if (
            not self.valid_message_id(msg_id)
            or not isinstance(recipient, str)
            or recipient.count("@") != 1
            or not isinstance(subject, str)
            or not isinstance(body, str)
        ):
            return 400, None

        receiver, recipient_domain = recipient.rsplit("@", 1)
        receiver = receiver.lower()
        recipient_domain = recipient_domain.lower()
        if not receiver or DOMAIN_RE.fullmatch(recipient_domain) is None:
            return 400, None
        if recipient_domain == self.domain and not self.storage.user_exists(receiver):
            return 550, None

        sender_address = f"{sender_username.lower()}@{self.domain}"
        mail = {
            "msg_id": msg_id,
            "from": sender_address,
            "to": f"{receiver}@{recipient_domain}",
            "sender": sender_address,
            "receiver": receiver,
            "recipient_domain": recipient_domain,
            "subject": subject,
            "body": body,
            "attachments": attachments,
        }
        return 200, mail

    def deliver_local(self, mail, received_attachments):
        normalized = {
            "msg_id": mail["msg_id"],
            "sender": mail["from"],
            "receiver": mail["receiver"],
            "subject": mail["subject"],
            "body": mail["body"],
        }
        return self.storage.deliver_email(
            normalized, mail_content_hash(mail), received_attachments
        )

    def deliver_prepared(self, mail, received_attachments, resolver=None, relay_port=2525):
        if mail["recipient_domain"] == self.domain:
            result = self.deliver_local(mail, received_attachments)
            if result == "conflict":
                return 409, "msg_id already used with different content"
            return 200, "Delivered"
        if resolver is None:
            return 550, "Domain not available"
        outbound = {
            "msg_id": mail["msg_id"],
            "from": mail["from"],
            "to": mail["to"],
            "subject": mail["subject"],
            "body": mail["body"],
            "attachments": [
                {**meta, "_path": item["temp_path"]}
                for meta, item in zip(public_metadata(mail["attachments"]), received_attachments)
            ],
        }
        reply = deliver_remote(
            resolver,
            self.domain,
            mail["from"].split("@", 1)[0],
            outbound,
            port=relay_port,
        )
        return reply["code"], reply.get("message", "Delivered")

    def list_messages(self, username):
        rows = self.storage.list_emails(username)
        messages = []
        for row in rows:
            messages.append({
                "msg_id": row["msg_id"],
                "from": f'{row["sender"]}',
                "to": f'{row["receiver"]}@{self.domain}',
                "subject": row["subject"],
                "read": bool(row["is_read"]),
            })
        return messages

    def fetch(self, username, msg_id):
        if not self.valid_message_id(msg_id):
            return None
        row = self.storage.fetch_email(username, msg_id)
        if row is None:
            return None
        return {
            "msg_id": row["msg_id"],
            "from": row["sender"],
            "to": f'{row["receiver"]}@{self.domain}',
            "subject": row["subject"],
            "body": row["body"],
            "attachments": row.get("attachments", []),
            "read": bool(row["is_read"]),
        }

    def delete(self, username, msg_id):
        if not self.valid_message_id(msg_id):
            return 400
        if not self.storage.delete_email(username, msg_id):
            return 404
        return 200
