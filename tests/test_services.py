import tempfile
import unittest
import uuid
from pathlib import Path

from mailserver.auth import AuthService
from mailserver.mailbox import MailboxService
from mailserver.storage import Storage


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.storage = Storage(Path(self.temp_dir.name) / "test.sqlite3")
        self.auth = AuthService(self.storage)
        self.mailbox = MailboxService(self.storage, "a.test")
        self.auth.register("alice", "alice-pass")
        self.auth.register("bob", "bob-pass")

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_register_and_login(self):
        self.assertEqual(self.auth.register("alice", "another-pass"), 409)
        self.assertEqual(self.auth.login("alice", "alice-pass"), 200)
        self.assertEqual(self.auth.login("alice", "wrong"), 401)

    def test_send_list_fetch_delete(self):
        msg_id = str(uuid.uuid4())
        request = {
            "msg_id": msg_id,
            "to": "bob@a.test",
            "subject": "Hello",
            "body": "Hi Bob",
            "attachments": [],
        }
        self.assertEqual(self.mailbox.send("alice", request), (200, msg_id))
        messages = self.mailbox.list_messages("bob")
        self.assertEqual(len(messages), 1)
        self.assertFalse(messages[0]["read"])

        mail = self.mailbox.fetch("bob", msg_id)
        self.assertEqual(mail["body"], "Hi Bob")
        self.assertTrue(mail["read"])
        self.assertTrue(self.mailbox.list_messages("bob")[0]["read"])

        self.assertEqual(self.mailbox.delete("bob", msg_id), 200)
        self.assertIsNone(self.mailbox.fetch("bob", msg_id))
        self.assertEqual(self.mailbox.delete("bob", msg_id), 404)

    def test_uppercase_recipient_is_delivered_to_lowercase_account(self):
        msg_id = str(uuid.uuid4())
        request = {
            "msg_id": msg_id,
            "to": "BOB@A.TEST",
            "subject": "Case-insensitive address",
            "body": "This must appear in Bob's inbox.",
            "attachments": [],
        }
        self.assertEqual(self.mailbox.send("ALICE", request), (200, msg_id))
        messages = self.mailbox.list_messages("bob")
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0]["to"], "bob@a.test")

    def test_cannot_read_other_users_mail(self):
        msg_id = str(uuid.uuid4())
        self.mailbox.send("alice", {
            "msg_id": msg_id, "to": "bob@a.test",
            "subject": "", "body": "", "attachments": []
        })
        self.assertIsNone(self.mailbox.fetch("alice", msg_id))
        self.assertEqual(self.mailbox.delete("alice", msg_id), 404)

    def test_duplicate_delivery_and_conflict_after_delete(self):
        msg_id = str(uuid.uuid4())
        request = {
            "msg_id": msg_id, "to": "bob@a.test",
            "subject": "Same", "body": "Body", "attachments": []
        }
        self.assertEqual(self.mailbox.send("alice", request)[0], 200)
        self.assertEqual(self.mailbox.send("alice", request)[0], 200)
        self.assertEqual(len(self.mailbox.list_messages("bob")), 1)
        self.mailbox.delete("bob", msg_id)

        changed = dict(request)
        changed["subject"] = "Different"
        self.assertEqual(self.mailbox.send("alice", changed)[0], 409)


if __name__ == "__main__":
    unittest.main()
