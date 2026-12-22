"""SQLite persistence for accounts, messages and attachment metadata."""
import os
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class StorageError(Exception):
    pass


class Storage:
    def __init__(self, database_path, attachment_dir=None):
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
        self.attachment_dir = Path(
            attachment_dir or (Path(self.database_path).parent / "attachments")
        )
        self.attachment_dir.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self):
        connection = sqlite3.connect(self.database_path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def connection(self):
        db = self.connect()
        try:
            with db:
                yield db
        finally:
            db.close()

    def initialize(self):
        with self.connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY COLLATE NOCASE,
                    salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS deliveries (
                    msg_id TEXT PRIMARY KEY,
                    content_hash TEXT NOT NULL,
                    sender TEXT NOT NULL,
                    receiver TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    body TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS emails (
                    msg_id TEXT PRIMARY KEY,
                    sender TEXT NOT NULL,
                    receiver TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    body TEXT NOT NULL,
                    is_read INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(receiver) REFERENCES users(username)
                );

                CREATE INDEX IF NOT EXISTS idx_emails_receiver
                ON emails(receiver, created_at);

                CREATE TABLE IF NOT EXISTS attachments (
                    msg_id TEXT NOT NULL,
                    position INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    stored_name TEXT NOT NULL,
                    PRIMARY KEY(msg_id, position),
                    FOREIGN KEY(msg_id) REFERENCES emails(msg_id) ON DELETE CASCADE
                );
            """)

    def create_user(self, username, salt, password_hash):
        try:
            with self.connection() as db:
                db.execute(
                    "INSERT INTO users(username, salt, password_hash) VALUES (?, ?, ?)",
                    (username, salt, password_hash),
                )
            return True
        except sqlite3.IntegrityError:
            return False

    def get_user(self, username):
        with self.connection() as db:
            row = db.execute(
                "SELECT username, salt, password_hash FROM users WHERE username = ?",
                (username,),
            ).fetchone()
            return dict(row) if row else None

    def user_exists(self, username):
        with self.connection() as db:
            row = db.execute(
                "SELECT 1 FROM users WHERE username = ?", (username,)
            ).fetchone()
            return row is not None

    def deliver_email(self, email, content_hash, attachments=None):
        """Return 'created', 'duplicate', or 'conflict' atomically."""
        attachments = attachments or []
        final_dir = self.attachment_dir / email["msg_id"]
        moved = []
        try:
            with self.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                previous = db.execute(
                    "SELECT content_hash FROM deliveries WHERE msg_id = ?",
                    (email["msg_id"],),
                ).fetchone()

                if previous:
                    if previous["content_hash"] == content_hash:
                        return "duplicate"
                    return "conflict"

                if attachments:
                    final_dir.mkdir(parents=True, exist_ok=False)
                    for position, item in enumerate(attachments):
                        stored_name = f"{email['msg_id']}/{position:04d}.bin"
                        target = self.attachment_dir / stored_name
                        os.replace(item["temp_path"], target)
                        moved.append(target)

                db.execute(
                    """INSERT INTO deliveries
                       (msg_id, content_hash, sender, receiver, subject, body)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (
                        email["msg_id"], content_hash, email["sender"],
                        email["receiver"], email["subject"], email["body"],
                    ),
                )
                db.execute(
                    """INSERT INTO emails
                       (msg_id, sender, receiver, subject, body, is_read)
                       VALUES (?, ?, ?, ?, ?, 0)""",
                    (
                        email["msg_id"], email["sender"], email["receiver"],
                        email["subject"], email["body"],
                    ),
                )
                for position, item in enumerate(attachments):
                    db.execute(
                        """INSERT INTO attachments
                           (msg_id, position, name, size, sha256, stored_name)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (
                            email["msg_id"], position, item["name"], item["size"],
                            item["sha256"], f"{email['msg_id']}/{position:04d}.bin",
                        ),
                    )
                return "created"
        except (OSError, sqlite3.Error) as exc:
            for path in moved:
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
            if final_dir.exists():
                shutil.rmtree(final_dir, ignore_errors=True)
            raise StorageError(str(exc)) from exc

    def list_emails(self, username):
        with self.connection() as db:
            rows = db.execute(
                """SELECT msg_id, sender, receiver, subject, is_read
                   FROM emails WHERE receiver = ? COLLATE NOCASE
                   ORDER BY created_at DESC""",
                (username,),
            ).fetchall()
            return [dict(row) for row in rows]

    def fetch_email(self, username, msg_id):
        with self.connection() as db:
            db.execute(
                "UPDATE emails SET is_read = 1 WHERE msg_id = ? AND receiver = ? COLLATE NOCASE",
                (msg_id, username),
            )
            row = db.execute(
                """SELECT msg_id, sender, receiver, subject, body, is_read
                   FROM emails WHERE msg_id = ? AND receiver = ? COLLATE NOCASE""",
                (msg_id, username),
            ).fetchone()
            if not row:
                return None
            result = dict(row)
            attachment_rows = db.execute(
                """SELECT position, name, size, sha256, stored_name
                   FROM attachments WHERE msg_id = ? ORDER BY position""",
                (msg_id,),
            ).fetchall()
            result["attachments"] = [
                {
                    "name": item["name"],
                    "size": item["size"],
                    "sha256": item["sha256"],
                    "stored_path": str(self.attachment_dir / item["stored_name"]),
                }
                for item in attachment_rows
            ]
            return result

    def delete_email(self, username, msg_id):
        with self.connection() as db:
            paths = [
                self.attachment_dir / row["stored_name"]
                for row in db.execute(
                    """SELECT stored_name FROM attachments
                       WHERE msg_id = ? AND EXISTS (
                           SELECT 1 FROM emails
                           WHERE msg_id = ? AND receiver = ? COLLATE NOCASE
                       )""",
                    (msg_id, msg_id, username),
                ).fetchall()
            ]
            cursor = db.execute(
                "DELETE FROM emails WHERE msg_id = ? AND receiver = ? COLLATE NOCASE",
                (msg_id, username),
            )
        if cursor.rowcount == 1:
            for path in paths:
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
            message_dir = self.attachment_dir / msg_id
            try:
                message_dir.rmdir()
            except OSError:
                pass
            return True
        return False
