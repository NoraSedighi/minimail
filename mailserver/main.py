"""Application entry point for the first-section mail server."""
import logging
import os
from pathlib import Path

from mailserver.auth import AuthService
from mailserver.client_handler import ClientHandler
from mailserver.mailbox import MailboxService
from mailserver.server import run_server
from mailserver.storage import Storage


def main():
    base_dir = Path(__file__).resolve().parent.parent
    data_dir = Path(os.getenv("MAIL_DATA_DIR", base_dir / "data"))
    log_dir = Path(os.getenv("MAIL_LOG_DIR", base_dir / "logs"))
    data_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        filename=log_dir / "mailserver.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    logging.getLogger().addHandler(logging.StreamHandler())

    host = os.getenv("MAIL_HOST", "127.0.0.1")
    port = int(os.getenv("MAIL_PORT", "2525"))
    domain = os.getenv("MAIL_DOMAIN", "a.test").lower()
    database_path = data_dir / "minimail.sqlite3"

    storage = Storage(database_path)
    auth_service = AuthService(storage)
    mailbox_service = MailboxService(storage, domain)
    app = ClientHandler(auth_service, mailbox_service, domain)

    run_server(host, port, app)


if __name__ == "__main__":
    main()
