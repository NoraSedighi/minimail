"""DNS client used by the mail server: MX then A lookup, TTL cache, timeout + retries."""
import logging
import socket
import threading
import time

from shared import dns_wire as w

log = logging.getLogger("resolver")


class DNSTemporaryError(Exception):
    """Name server did not answer (-> SEND code 451)."""


class DNSPermanentError(Exception):
    """NXDOMAIN or missing MX/A record (-> SEND code 550)."""


class Resolver:
    def __init__(self, server_ip, port=53, timeout=1.0, retries=3, clock=time.monotonic):
        self.server = (server_ip, port)
        self.timeout, self.retries, self.clock = timeout, retries, clock
        self._cache = {}  # (name, qtype) -> (expires_at, records)
        self._lock = threading.Lock()

    def query(self, name, qtype):
        name = name.rstrip(".").lower()
        key = (name, qtype)
        kind = w.TYPE_NAMES[qtype]
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit[0] > self.clock():
                log.info("cache hit %s %s", name, kind)
                return hit[1]
            self._cache.pop(key, None)
        rcode, records = self._ask(name, qtype)
        records = [r for r in records if r["type"] == qtype]
        if rcode == w.RCODE_NXDOMAIN:
            raise DNSPermanentError(f"domain {name} does not exist")
        if rcode == w.RCODE_SERVFAIL:
            raise DNSTemporaryError(f"name server failure for {name}")
        if rcode != w.RCODE_OK:
            raise DNSPermanentError(f"name server returned rcode {rcode} for {name}")
        if not records:
            raise DNSPermanentError(f"no {kind} record for {name}")
        ttl = min(r["ttl"] for r in records)
        if ttl > 0:
            with self._lock:
                self._cache[key] = (self.clock() + ttl, records)
        return records

    def _ask(self, name, qtype):
        kind = w.TYPE_NAMES[qtype]
        attempts = 1 + self.retries
        for attempt in range(1, attempts + 1):
            qid, packet = w.build_query(name, qtype)
            log.info("query %s %s (attempt %d/%d)", name, kind, attempt, attempts)
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.sendto(packet, self.server)
                deadline = self.clock() + self.timeout
                while True:
                    remaining = deadline - self.clock()
                    if remaining <= 0:
                        raise socket.timeout
                    sock.settimeout(remaining)
                    data, addr = sock.recvfrom(4096)
                    if addr[0] != self.server[0]:
                        continue
                    try:
                        return w.parse_response(data, qid)
                    except w.DNSFormatError:
                        continue  # wrong id / garbage: keep waiting until timeout
            except (socket.timeout, OSError) as exc:
                log.warning("no answer for %s %s (attempt %d): %s", name, kind, attempt, exc)
            finally:
                sock.close()
        raise DNSTemporaryError(f"no answer from name server after {attempts} attempts")

    def resolve_mail_host(self, domain):
        """MX lookup (lowest preference wins), then A lookup. Returns an IP string."""
        mx = min(self.query(domain, w.TYPE_MX), key=lambda r: r["value"][0])
        host = mx["value"][1]
        ip = self.query(host, w.TYPE_A)[0]["value"]
        log.info("resolved %s -> %s -> %s", domain, host, ip)
        return ip
