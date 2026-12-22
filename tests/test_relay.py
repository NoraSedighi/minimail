import os, socket, tempfile, threading, unittest, uuid
from nameserver.server import NameServer
from mailserver.resolver import Resolver
from mailserver.framing import recv_message, send_message
from mailserver.relay import (InterServerState, StorageError, deliver_remote, handle_hello,
                              handle_relay, relay_mail)


class MemStore:
    def __init__(self, users):
        self.users, self.seen, self.inbox, self.fail = set(users), {}, [], False

    def user_exists(self, u): return u in self.users

    def deliver(self, mail):
        if self.fail:
            raise StorageError("disk full")
        sig = tuple(mail[k] for k in ("from", "to", "subject", "body")) + (tuple(map(str, mail["attachments"])),)
        if mail["msg_id"] in self.seen:
            return "duplicate" if self.seen[mail["msg_id"]] == sig else "conflict"
        self.seen[mail["msg_id"]] = sig
        self.inbox.append(mail)
        return "stored"


class FakeMailServer:
    """Minimal accept loop that dispatches HELLO/RELAY like part 1's server would."""
    def __init__(self, domain, users):
        self.domain, self.store = domain, MemStore(users)
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0)); self.listener.listen(5)
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        conn.settimeout(5); state = InterServerState()
        try:
            while True:
                msg = recv_message(conn)
                if msg.get("type") == "HELLO": reply = handle_hello(state, msg)
                elif msg.get("type") == "RELAY": reply = handle_relay(state, msg, self.store, self.domain)
                else: reply = {"type": "ERROR", "code": 400}
                state.fresh = False
                send_message(conn, reply)
        except (OSError, ValueError):
            pass
        finally:
            conn.close()

    def close(self):
        try:
            self.listener.shutdown(socket.SHUT_RDWR)  # wakes accept() so the port really stops listening
        except OSError:
            pass
        self.listener.close()


def mail(to="bob@b.test", **kw):
    m = {"msg_id": str(uuid.uuid4()), "from": "alice@a.test", "to": to,
         "subject": "Hello", "body": "Hi Bob", "attachments": []}
    m.update(kw); return m


class RelayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fd, cls.zone = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w") as f:
            f.write("b.test MX 30 10 mail.b.test\nmail.b.test A 30 127.0.0.1\n")
        cls.ns = NameServer(cls.zone, "127.0.0.1", 0).start()

    @classmethod
    def tearDownClass(cls):
        cls.ns.stop(); os.remove(cls.zone)

    def setUp(self):
        self.srv = FakeMailServer("b.test", ["bob"])
        self.res = Resolver("127.0.0.1", self.ns.port, timeout=0.2)

    def tearDown(self): self.srv.close()

    def send(self, m, **kw):
        return relay_mail(self.res, "a.test", m, port=self.srv.port, timeout=kw.pop("timeout", 2), **kw)

    def test_delivery_and_idempotent_retry(self):
        m = mail()
        self.assertEqual(self.send(m)[0], 200)
        self.assertEqual(self.send(m)[0], 200)
        self.assertEqual(len(self.srv.store.inbox), 1)

    def test_same_id_different_content_is_409(self):
        m = mail(); self.send(m)
        self.assertEqual(self.send({**m, "subject": "Other"})[0], 409)
        self.assertEqual(len(self.srv.store.inbox), 1)

    def test_unknown_recipient_550(self):
        self.assertEqual(self.send(mail(to="ghost@b.test"))[0], 550)

    def test_unknown_domain_550(self):
        self.assertEqual(self.send(mail(to="x@nowhere.test"))[0], 550)

    def test_destination_down_451_then_works_when_back(self):
        self.srv.close()
        self.assertEqual(self.send(mail())[0], 451)

    def test_dns_down_451(self):
        dead = Resolver("127.0.0.1", 9, timeout=0.05)
        code, _ = relay_mail(dead, "a.test", mail(), port=self.srv.port, timeout=1)
        self.assertEqual(code, 451)

    def test_destination_silent_times_out_451(self):
        silent = socket.socket(); silent.bind(("127.0.0.1", 0)); silent.listen(1)
        code, msg = relay_mail(self.res, "a.test", mail(), port=silent.getsockname()[1], timeout=0.3)
        silent.close()
        self.assertEqual(code, 451); self.assertIn("did not answer", msg)

    def test_storage_failure_is_451(self):
        self.srv.store.fail = True
        self.assertEqual(self.send(mail())[0], 451)

    def test_missing_local_attachment_file_is_451(self):
        att = [{"name": "a.txt", "size": 1, "sha256": "0" * 64}]
        self.assertEqual(self.send(mail(attachments=att))[0], 451)

    def test_deliver_remote_builds_send_reply(self):
        msg = {"msg_id": str(uuid.uuid4()), "to": "bob@b.test", "subject": "s", "body": "b", "attachments": []}
        r = deliver_remote(self.res, "a.test", "alice", msg, port=self.srv.port)
        self.assertEqual(r, {"type": "SEND", "code": 200, "msg_id": msg["msg_id"]})
        self.assertEqual(self.srv.store.inbox[0]["from"], "alice@a.test")
        r = deliver_remote(self.res, "a.test", "alice", {**msg, "to": "ghost@b.test"}, port=self.srv.port)
        self.assertEqual(r["code"], 550); self.assertIn("message", r)


class InboundRuleTests(unittest.TestCase):
    def setUp(self): self.store, self.st = MemStore(["bob"]), InterServerState()

    def relay(self, **kw):
        m = mail(); m.pop("msg_id", None); m = {"type": "RELAY", "msg_id": str(uuid.uuid4()), **m, **kw}
        return handle_relay(self.st, m, self.store, "b.test")

    def test_relay_before_hello_403(self):
        self.assertEqual(self.relay()["code"], 403)

    def test_domain_mismatch_403(self):
        handle_hello(self.st, {"domain": "evil.test"})
        self.assertEqual(self.relay()["code"], 403)
        self.assertEqual(self.store.inbox, [])

    def test_hello_not_first_403(self):
        self.st.fresh = False
        self.assertEqual(handle_hello(self.st, {"domain": "a.test"})["code"], 403)

    def test_bad_fields_400(self):
        handle_hello(self.st, {"domain": "a.test"})
        self.assertEqual(self.relay(msg_id="not-a-uuid")["code"], 400)
        self.assertEqual(self.relay(subject=5)["code"], 400)
        self.assertEqual(self.relay(**{"from": "nobody"})["code"], 400)
        self.assertEqual(handle_hello(InterServerState(), {})["code"], 400)

    def test_recipient_on_other_domain_550(self):
        handle_hello(self.st, {"domain": "a.test"})
        self.assertEqual(self.relay(to="bob@c.test")["code"], 550)


if __name__ == "__main__":
    unittest.main()
