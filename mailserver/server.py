"""Concurrent TCP mail server."""
import logging
import socketserver

from mailserver.client_handler import ClientHandler


class MailRequestHandler(socketserver.BaseRequestHandler):
    def handle(self):
        app = self.server.app
        app.handle(self.request, self.client_address)


class MailTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 50

    def __init__(self, server_address, app):
        self.app = app
        super().__init__(server_address, MailRequestHandler)


def run_server(host, port, app):
    with MailTCPServer((host, port), app) as server:
        logging.info("Mail server listening on %s:%s", host, port)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            logging.info("Server shutdown requested")
