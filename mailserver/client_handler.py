"""Per-client request loop."""
import logging
import socket

from mailserver.protocol import recv_message, send_message


class ClientHandler:
    def __init__(self, auth_service, mailbox_service, domain):
        self.auth = auth_service
        self.mailbox = mailbox_service
        self.domain = domain

    @staticmethod
    def response(command, code, **extra):
        result = {"type": command, "code": code}
        result.update(extra)
        return result

    def handle(self, client_socket, address):
        authenticated_user = None
        client_socket.settimeout(30)

        logging.info("Client connected: %s:%s", *address)
        try:
            while True:
                try:
                    request = recv_message(client_socket)
                except (ConnectionError, OSError):
                    break
                except ValueError as exc:
                    send_message(client_socket, {
                        "type": "ERROR", "code": 400, "message": str(exc)
                    })
                    break

                command = request.get("type")
                if not isinstance(command, str) or command != command.upper():
                    send_message(client_socket, {
                        "type": "ERROR", "code": 400, "message": "Invalid command"
                    })
                    continue

                known_commands = {"REGISTER", "LOGIN", "QUIT", "SEND", "LIST", "FETCH", "DELETE", "HELLO", "RELAY"}
                if command not in known_commands:
                    send_message(client_socket, {
                        "type": "ERROR", "code": 400, "message": "Unknown command"
                    })
                    continue

                if command == "QUIT":
                    send_message(client_socket, self.response("QUIT", 200))
                    break

                if authenticated_user is None:
                    if command == "REGISTER":
                        code = self.auth.register(request.get("user"), request.get("password"))
                        send_message(client_socket, self.response("REGISTER", code))
                        logging.info("REGISTER user=%s code=%s", request.get("user"), code)
                    elif command == "LOGIN":
                        code = self.auth.login(request.get("user"), request.get("password"))
                        if code == 200:
                            authenticated_user = request["user"].lower()
                        send_message(client_socket, self.response("LOGIN", code))
                        logging.info("LOGIN user=%s code=%s", request.get("user"), code)
                    else:
                        send_message(client_socket, self.response(command, 403))
                    continue

                if command in ("REGISTER", "LOGIN", "HELLO", "RELAY"):
                    send_message(client_socket, self.response(command, 403))
                elif command == "SEND":
                    code, msg_id = self.mailbox.send(authenticated_user, request)
                    extra = {"msg_id": request.get("msg_id")} if "msg_id" in request else {}
                    send_message(client_socket, self.response("SEND", code, **extra))
                    logging.info("SEND user=%s msg_id=%s code=%s",
                                 authenticated_user, request.get("msg_id"), code)
                elif command == "LIST":
                    messages = self.mailbox.list_messages(authenticated_user)
                    send_message(client_socket, self.response("LIST", 200, messages=messages))
                    logging.info("LIST user=%s count=%s", authenticated_user, len(messages))
                elif command == "FETCH":
                    msg_id = request.get("msg_id")
                    if not self.mailbox.valid_message_id(msg_id):
                        send_message(client_socket, self.response("FETCH", 400))
                    else:
                        mail = self.mailbox.fetch(authenticated_user, msg_id)
                        if mail is None:
                            send_message(client_socket, self.response("FETCH", 404))
                        else:
                            send_message(client_socket, self.response("FETCH", 200, mail=mail))
                elif command == "DELETE":
                    msg_id = request.get("msg_id")
                    if not isinstance(msg_id, str):
                        code = 400
                    else:
                        code = self.mailbox.delete(authenticated_user, msg_id)
                    send_message(client_socket, self.response("DELETE", code))
                    logging.info("DELETE user=%s msg_id=%s code=%s",
                                 authenticated_user, msg_id, code)
                else:
                    send_message(client_socket, {
                        "type": "ERROR", "code": 400, "message": "Unknown command"
                    })

        except (ConnectionError, OSError, socket.timeout) as exc:
            logging.info("Client connection ended: %s", exc)
        except Exception:
            logging.exception("Unexpected client handler error")
        finally:
            try:
                client_socket.close()
            except OSError:
                pass
            logging.info("Client disconnected: %s:%s", *address)
