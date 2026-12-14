"""Interactive MiniMail command-line client."""
import os
import uuid
from pathlib import Path

from mailserver.attachments import describe_files, public_metadata


def show_response(response):
    code = response.get("code")
    messages = {
        200: "Operation completed successfully.",
        202: "Ready to receive attachments.",
        400: "Invalid request.",
        401: "Invalid username or password.",
        403: "This command is not allowed in the current connection state.",
        404: "Email not found in your mailbox.",
        409: "Duplicate username or conflicting message ID.",
        451: "Temporary delivery or attachment error.",
        550: "Recipient or domain not found on this server.",
    }
    print(response.get("message") or messages.get(code, f"Server response: {response}"))


def run_cli(connection, domain):
    while True:
        print("\n========== MiniMail ==========")
        print("1. Register")
        print("2. Login")
        print("3. Exit")
        choice = input("Choose: ").strip()

        if choice == "1":
            user = input("Username: ").strip()
            password = input("Password: ")
            response = connection.request({
                "type": "REGISTER", "user": user, "password": password
            })
            show_response(response)

        elif choice == "2":
            user = input("Username: ").strip()
            password = input("Password: ")
            response = connection.request({
                "type": "LOGIN", "user": user, "password": password
            })
            show_response(response)
            if response.get("code") == 200:
                mailbox_menu(connection, user, domain)
                return

        elif choice == "3":
            try:
                response = connection.request({"type": "QUIT"})
                show_response(response)
            finally:
                connection.close()
            return
        else:
            print("Invalid choice.")


def mailbox_menu(connection, username, domain):
    while True:
        print(f"\n========== {username}@{domain} ==========")
        print("1. Send email")
        print("2. List inbox")
        print("3. Read email")
        print("4. Delete email")
        print("5. Quit")
        choice = input("Choose: ").strip()

        if choice == "1":
            recipient = input("Recipient (user@domain): ").strip()
            subject = input("Subject: ")
            body = input("Message: ")
            raw_paths = input("Attachment paths (comma-separated, blank for none): ").strip()
            paths = [part.strip() for part in raw_paths.split(",") if part.strip()]
            try:
                files = describe_files(paths)
            except ValueError as exc:
                print("Attachment error:", exc)
                continue
            request = {
                "type": "SEND",
                "msg_id": str(uuid.uuid4()),
                "to": recipient,
                "subject": subject,
                "body": body,
                "attachments": public_metadata(files),
            }
            response = connection.send_email(request, files)
            show_response(response)
            if response.get("code") == 200:
                print("Message ID:", response.get("msg_id"))

        elif choice == "2":
            response = connection.request({"type": "LIST"})
            if response.get("code") == 200:
                messages = response.get("messages", [])
                if not messages:
                    print("Inbox is empty.")
                for mail in messages:
                    state = "Read" if mail["read"] else "Unread"
                    print(
                        f'{mail["msg_id"]} | From: {mail["from"]} | '
                        f'Subject: {mail["subject"]} | {state}'
                    )
            else:
                show_response(response)

        elif choice == "3":
            msg_id = input("Message ID: ").strip()
            download_dir = Path(os.getenv("MAIL_DOWNLOAD_DIR", "downloads"))
            response, saved = connection.fetch_email(msg_id, download_dir)
            if response.get("code") == 200:
                mail = response["mail"]
                print("\nFrom:", mail["from"])
                print("To:", mail["to"])
                print("Subject:", mail["subject"])
                print("Body:", mail["body"])
                print("Read:", mail["read"])
                if saved:
                    print("Saved attachments:")
                    for path in saved:
                        print(" -", path)
            else:
                show_response(response)

        elif choice == "4":
            msg_id = input("Message ID: ").strip()
            response = connection.request({"type": "DELETE", "msg_id": msg_id})
            show_response(response)

        elif choice == "5":
            try:
                response = connection.request({"type": "QUIT"})
                show_response(response)
            finally:
                connection.close()
            return
        else:
            print("Invalid choice.")


def main():
    import os
    from client.connection import MailConnection

    host = os.getenv("MAIL_HOST", "127.0.0.1")
    port = int(os.getenv("MAIL_PORT", "2525"))
    domain = os.getenv("MAIL_DOMAIN", os.getenv("DOMAIN", "a.test"))

    connection = MailConnection(host, port)
    connection.connect()
    try:
        run_cli(connection, domain)
    except (OSError, ConnectionError, ValueError) as exc:
        print("Connection error:", exc)
        connection.close()


if __name__ == "__main__":
    main()
