import os, socket, tempfile, unittest
from shared import dns_wire as w
from nameserver.server import NameServer

ZONE = """a.test MX 30 10 mail.a.test
mail.a.test A 30 10.0.0.2
b.test MX 30 10 mail.b.test
mail.b.test A 30 127.0.0.1
bad line here
"""


def ask(port, name, qtype):
    qid, pkt = w.build_query(name, qtype)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(2)
    s.sendto(pkt, ("127.0.0.1", port))
    data, _ = s.recvfrom(4096)
    s.close()
    return qid, data


class WireTests(unittest.TestCase):
    def test_name_roundtrip(self):
        enc = w.encode_name("Mail.B.test")
        self.assertEqual(w.decode_name(enc, 0), ("mail.b.test", len(enc)))

    def test_compression_pointer(self):
        data = w.encode_name("b.test") + b"\x04mail\xc0\x00"
        self.assertEqual(w.decode_name(data, len(w.encode_name("b.test")))[0], "mail.b.test")


class NameServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fd, cls.path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w") as f:
            f.write(ZONE)
        cls.ns = NameServer(cls.path, "127.0.0.1", 0).start()

    @classmethod
    def tearDownClass(cls):
        cls.ns.stop()
        os.remove(cls.path)

    def test_mx(self):
        qid, data = ask(self.ns.port, "b.test", w.TYPE_MX)
        rcode, recs = w.parse_response(data, qid)
        self.assertEqual(rcode, 0)
        self.assertEqual(recs[0]["value"], (10, "mail.b.test"))
        self.assertEqual(recs[0]["ttl"], 30)

    def test_a(self):
        qid, data = ask(self.ns.port, "mail.b.test", w.TYPE_A)
        self.assertEqual(w.parse_response(data, qid)[1][0]["value"], "127.0.0.1")

    def test_case_insensitive(self):
        qid, data = ask(self.ns.port, "B.TEST", w.TYPE_MX)
        self.assertEqual(len(w.parse_response(data, qid)[1]), 1)

    def test_nxdomain(self):
        qid, data = ask(self.ns.port, "nope.test", w.TYPE_MX)
        self.assertEqual(w.parse_response(data, qid), (w.RCODE_NXDOMAIN, []))

    def test_name_exists_but_no_such_type(self):
        qid, data = ask(self.ns.port, "b.test", w.TYPE_A)
        self.assertEqual(w.parse_response(data, qid), (w.RCODE_OK, []))

    def test_garbage_does_not_kill_server(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.sendto(b"\x00\x01garbage", ("127.0.0.1", self.ns.port))
        s.close()
        qid, data = ask(self.ns.port, "a.test", w.TYPE_MX)
        self.assertEqual(w.parse_response(data, qid)[0], 0)


if __name__ == "__main__":
    unittest.main()
