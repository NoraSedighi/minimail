import os, socket, tempfile, unittest
from shared import dns_wire as w
from nameserver.server import NameServer
from mailserver.resolver import Resolver, DNSTemporaryError, DNSPermanentError

ZONE = """b.test MX 30 10 mail.b.test
b.test MX 30 20 backup.b.test
mail.b.test A 30 10.0.0.3
backup.b.test A 30 10.0.0.9
noa.test MX 30 10 mail.noa.test
"""


class FakeClock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t


class ResolverTests(unittest.TestCase):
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

    def setUp(self):
        self.clock = FakeClock()
        self.r = Resolver("127.0.0.1", self.ns.port, timeout=1.0, clock=self.clock)
        self.ns.query_log.clear()

    def test_mx_then_a_prefers_lowest_preference(self):
        self.assertEqual(self.r.resolve_mail_host("b.test"), "10.0.0.3")
        self.assertEqual(list(self.ns.query_log), [("b.test", "MX"), ("mail.b.test", "A")])

    def test_cache_until_ttl_then_requery(self):
        self.r.resolve_mail_host("b.test")
        self.r.resolve_mail_host("b.test")
        self.assertEqual(len(self.ns.query_log), 2)      # second call fully cached
        self.clock.t += 29
        self.r.resolve_mail_host("b.test")
        self.assertEqual(len(self.ns.query_log), 2)      # still inside TTL (30s)
        self.clock.t += 2
        self.r.resolve_mail_host("b.test")
        self.assertEqual(len(self.ns.query_log), 4)      # TTL expired -> asked again

    def test_nxdomain_is_permanent(self):
        with self.assertRaises(DNSPermanentError):
            self.r.resolve_mail_host("missing.test")

    def test_missing_a_record_is_permanent(self):
        with self.assertRaises(DNSPermanentError):
            self.r.resolve_mail_host("noa.test")

    def test_no_answer_retries_three_times_then_temporary(self):
        silent = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        silent.bind(("127.0.0.1", 0))
        silent.settimeout(0.05)
        r = Resolver("127.0.0.1", silent.getsockname()[1], timeout=0.1)  # real clock
        with self.assertRaises(DNSTemporaryError):
            r.resolve_mail_host("b.test")
        received = 0
        try:
            while True:
                silent.recvfrom(512); received += 1
        except socket.timeout:
            pass
        silent.close()
        self.assertEqual(received, 4)  # 1 query + 3 retries


if __name__ == "__main__":
    unittest.main()
