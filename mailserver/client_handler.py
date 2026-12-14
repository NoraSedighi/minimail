"""Per-connection state machine for clients and peer mail servers."""
import logging
import socket
import tempfile

from mailserver.attachments import (
    cleanup_temp,
    public_metadata,
    receive_attachments,
    send_attachments,
)
from mailserver.protocol import recv_message, send_message
from mailserver.relay import (
    InterServerState,
    complete_relay,
    handle_hello,
    prepare_relay,
)
from mailserver.storage import StorageError


class ClientHandler:
    def __init__(
        self,
        auth_service,
        mailbox_service,
        domain,
        resolver=None,
        relay_port=2525,
        temp_dir=None,
    ):
        self.auth = auth_service
        self.mailbox = mailbox_service
        self.domain = domain.lower()
        self.resolver = resolver
        self.relay_port = relay_port
        self.temp_dir = temp_dir or tempfile.gettempdir()

    @staticmethod
    def response(command, code, **extra):
        result = {"type": command, "code": code}
        result.update(extra)
        return result

    def _send_final(self, sock, command, code, msg_id=None, message=None):
        extra = {}
        if msg_id is not None:
            extra["msg_id"] = msg_id
        if message and code not in (200, 202, 250):
            extra["message"] = message
        send_message(sock, self.response(command, code, **extra))

    def _handle_send(self, sock, username, request):
        code, mail = self.mailbox.prepare_send(username, request)
        msg_id = request.get("msg_id")
        if code != 200:
            self._send_final(sock, "SEND", code, msg_id)
            return

        received, temp_dir = [], None
        try:
            if mail["attachments"]:
                self._send_final(sock, "SEND", 202, msg_id)
                received, temp_dir, hashes_ok = receive_attachments(
                    sock, mail["attachments"], self.temp_dir
                )
                if not hashes_ok:
                    logging.warning("SEND msg=%s attachment hash mismatch", msg_id)
                    self._send_final(
                        sock, "SEND", 451, msg_id, "Attachment hash mismatch"
                    )
                    return

            code, message = self.mailbox.deliver_prepared(
                mail,
                received,
                resolver=self.resolver,
                relay_port=self.relay_port,
            )
            self._send_final(sock, "SEND", code, msg_id, message)
            logging.info("SEND user=%s msg_id=%s code=%s", username, msg_id, code)
        except StorageError as exc:
            logging.exception("SEND msg=%s storage failure", msg_id)
            self._send_final(sock, "SEND", 451, msg_id, str(exc))
        finally:
            cleanup_temp(temp_dir)

    def _handle_relay(self, sock, state, request):
        response, mail = prepare_relay(
            state, request, self.mailbox.storage, self.domain
        )
        if mail is None:
            send_message(sock, response)
            return

        msg_id = mail["msg_id"]
        received, temp_dir = [], None
        try:
            if response["code"] == 202:
                send_message(sock, response)
                received, temp_dir, hashes_ok = receive_attachments(
                    sock, mail["attachments"], self.temp_dir
                )
                if not hashes_ok:
                    logging.warning("RELAY msg=%s attachment hash mismatch", msg_id)
                    self._send_final(
                        sock, "RELAY", 451, msg_id, "Attachment hash mismatch"
                    )
                    return
            final = complete_relay(self.mailbox.storage, mail, received)
            send_message(sock, final)
        finally:
            cleanup_temp(temp_dir)

    def handle(self, client_socket, address):
        authenticated_user = None
        peer_state = InterServerState()
        client_socket.settimeout(30)

        logging.info("Connection opened: %s:%s", *address)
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
                    peer_state.fresh = False
                    continue

                known = {
                    "REGISTER", "LOGIN", "QUIT", "SEND", "LIST", "FETCH",
                    "DELETE", "HELLO", "RELAY",
                }
                if command not in known:
                    send_message(client_socket, {
                        "type": "ERROR", "code": 400, "message": "Unknown command"
                    })
                    peer_state.fresh = False
                    continue

                if command == "QUIT":
                    send_message(client_socket, self.response("QUIT", 200))
                    break

                if command == "HELLO":
                    if authenticated_user is not None:
                        reply = self.response("HELLO", 403)
                    else:
                        reply = handle_hello(peer_state, request)
                    send_message(client_socket, reply)
                    peer_state.fresh = False
                    continue

                if peer_state.hello_domain is not None:
                    peer_state.fresh = False
                    if command != "RELAY":
                        send_message(client_socket, self.response(command, 403))
                    else:
                        self._handle_relay(client_socket, peer_state, request)
                    continue

                peer_state.fresh = False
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

                if command in ("REGISTER", "LOGIN", "RELAY"):
                    send_message(client_socket, self.response(command, 403))
                elif command == "SEND":
                    self._handle_send(client_socket, authenticated_user, request)
                elif command == "LIST":
                    messages = self.mailbox.list_messages(authenticated_user)
                    send_message(client_socket, self.response("LIST", 200, messages=messages))
                    logging.info("LIST user=%s count=%s", authenticated_user, len(messages))
                elif command == "FETCH":
                    msg_id = request.get("msg_id")
                    if not self.mailbox.valid_message_id(msg_id):
                        send_message(client_socket, self.response("FETCH", 400))
                        continue
                    mail = self.mailbox.fetch(authenticated_user, msg_id)
                    if mail is None:
                        send_message(client_socket, self.response("FETCH", 404))
                        continue
                    wire_mail = {
                        **mail,
                        "attachments": public_metadata(mail["attachments"]),
                    }
                    send_message(
                        client_socket, self.response("FETCH", 200, mail=wire_mail)
                    )
                    send_attachments(client_socket, mail["attachments"])
                elif command == "DELETE":
                    msg_id = request.get("msg_id")
                    code = 400 if not isinstance(msg_id, str) else self.mailbox.delete(
                        authenticated_user, msg_id
                    )
                    send_message(client_socket, self.response("DELETE", code))
                    logging.info(
                        "DELETE user=%s msg_id=%s code=%s",
                        authenticated_user, msg_id, code,
                    )

        except (ConnectionError, OSError, socket.timeout) as exc:
            logging.info("Connection ended: %s", exc)
        except Exception:
            logging.exception("Unexpected connection handler error")
        finally:
            try:
                client_socket.close()
            except OSError:
                pass
            logging.info("Connection closed: %s:%s", *address)
