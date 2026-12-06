"""SQLite persistence layer. Each operation uses its own connection."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class Storage:
    def __init__(self, database_path):
        self.database_path = str(database_path)
        Path(self.database_path).parent.mkdir(parents=True, exist_ok=True)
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

    def deliver_email(self, email, content_hash):
        """Return 'created', 'duplicate', or 'conflict' atomically."""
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
            return "created"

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
            return dict(row) if row else None

    def delete_email(self, username, msg_id):
        with self.connection() as db:
            cursor = db.execute(
                "DELETE FROM emails WHERE msg_id = ? AND receiver = ? COLLATE NOCASE",
                (msg_id, username),
            )
            return cursor.rowcount == 1
