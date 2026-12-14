"""Application entry point for a complete MiniMail server."""
import logging
import os
from pathlib import Path

from mailserver.auth import AuthService
from mailserver.client_handler import ClientHandler
from mailserver.mailbox import MailboxService
from mailserver.resolver import Resolver
from mailserver.server import run_server
from mailserver.storage import Storage


def main():
    base_dir = Path(__file__).resolve().parent.parent
    data_dir = Path(os.getenv("MAIL_DATA_DIR", base_dir / "data"))
    log_dir = Path(os.getenv("MAIL_LOG_DIR", base_dir / "logs"))
    attachment_dir = Path(os.getenv("MAIL_ATTACHMENT_DIR", data_dir / "attachments"))
    temp_dir = Path(os.getenv("MAIL_TEMP_DIR", data_dir / "tmp"))
    data_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    attachment_dir.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        filename=log_dir / "mailserver.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    logging.getLogger().addHandler(logging.StreamHandler())

    host = os.getenv("MAIL_HOST", "127.0.0.1")
    port = int(os.getenv("MAIL_PORT", "2525"))
    domain = os.getenv("MAIL_DOMAIN", os.getenv("DOMAIN", "a.test")).lower()
    database_path = data_dir / "minimail.sqlite3"

    storage = Storage(database_path, attachment_dir)
    auth_service = AuthService(storage)
    accounts = os.getenv("ACCOUNTS", "")
    for entry in filter(None, (part.strip() for part in accounts.split(","))):
        if ":" not in entry:
            logging.warning("Ignoring malformed ACCOUNTS entry: %s", entry)
            continue
        username, password = entry.split(":", 1)
        auth_service.register(username, password)

    mailbox_service = MailboxService(storage, domain)
    resolver = None
    name_server = os.getenv("NAME_SERVER")
    if name_server:
        resolver = Resolver(
            name_server,
            int(os.getenv("DNS_PORT", "53")),
            timeout=float(os.getenv("DNS_TIMEOUT", "1")),
            retries=int(os.getenv("DNS_RETRIES", "3")),
        )
    app = ClientHandler(
        auth_service,
        mailbox_service,
        domain,
        resolver=resolver,
        relay_port=int(os.getenv("RELAY_PORT", "2525")),
        temp_dir=temp_dir,
    )

    run_server(host, port, app)


if __name__ == "__main__":
    main()
