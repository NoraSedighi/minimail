"""Mailbox operations and validation for the first project section."""
import hashlib
import json
import uuid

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
        required = ("msg_id", "to", "subject", "body", "attachments")
        if any(key not in request for key in required):
            return 400, None

        msg_id = request["msg_id"]
        recipient = request["to"]
        subject = request["subject"]
        body = request["body"]
        attachments = request["attachments"]

        if (
            not self.valid_message_id(msg_id)
            or not isinstance(recipient, str)
            or recipient.count("@") != 1
            or not isinstance(subject, str)
            or not isinstance(body, str)
            or attachments != []
        ):
            return 400, None

        receiver, recipient_domain = recipient.rsplit("@", 1)
        receiver = receiver.lower()
        if recipient_domain.lower() != self.domain or not receiver:
            return 550, None
        if not self.storage.user_exists(receiver):
            return 550, None

        sender_address = f"{sender_username.lower()}@{self.domain}"
        normalized_email = {
            "msg_id": msg_id,
            "sender": sender_address,
            "receiver": receiver,
            "subject": subject,
            "body": body,
        }
        canonical = json.dumps(
            {
                "from": sender_address,
                "to": f"{receiver}@{self.domain}",
                "subject": subject,
                "body": body,
                "attachments": [],
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        content_hash = hashlib.sha256(canonical).hexdigest()

        result = self.storage.deliver_email(normalized_email, content_hash)
        if result == "conflict":
            return 409, None
        return 200, msg_id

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
            "attachments": [],
            "read": bool(row["is_read"]),
        }

    def delete(self, username, msg_id):
        if not self.valid_message_id(msg_id):
            return 400
        if not self.storage.delete_email(username, msg_id):
            return 404
        return 200
