"""Authoritative name server: reads zones.txt, answers A/MX queries over UDP."""
import collections
import ipaddress
import logging
import os
import socket
import threading

from shared import dns_wire as w

log = logging.getLogger("nameserver")


class Zone:
    def __init__(self, path):
        self.path, self._mtime = path, None
        self.records, self.names = {}, set()
        self.reload_if_changed()

    def reload_if_changed(self):
        mtime = os.path.getmtime(self.path)
        if mtime == self._mtime:
            return
        records = {}
        with open(self.path, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                line = line.split("#", 1)[0].strip()
                if not line:
                    continue
                try:
                    name, kind, ttl, *value = line.split()
                    name, kind, ttl = name.rstrip(".").lower(), kind.upper(), int(ttl)
                    if kind == "A" and len(value) == 1:
                        ipaddress.IPv4Address(value[0])
                        rdata = w.a_rdata(value[0])
                    elif kind == "MX" and len(value) == 2:
                        rdata = w.mx_rdata(int(value[0]), value[1].rstrip(".").lower())
                    else:
                        raise ValueError("unsupported or malformed record")
                    records.setdefault((name, kind), []).append((ttl, rdata))
                except Exception as exc:
                    log.warning("zones: skipping line %d (%s)", n, exc)
        self.records, self.names, self._mtime = records, {k[0] for k in records}, mtime
        log.info("zones: loaded %d record sets from %s", len(records), self.path)

    def lookup(self, name, qtype):
        self.reload_if_changed()
        kind = w.TYPE_NAMES[qtype]
        found = self.records.get((name, kind), [])
        if not found and name not in self.names:
            return w.RCODE_NXDOMAIN, []
        return w.RCODE_OK, [(qtype, ttl, rdata) for ttl, rdata in found]


class NameServer:
    def __init__(self, zone_path, host="0.0.0.0", port=53):
        self.zone = Zone(zone_path)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, port))
        self.sock.settimeout(0.5)
        self.port = self.sock.getsockname()[1]
        self.query_log = collections.deque(maxlen=1000)
        self._stop = threading.Event()
        self._thread = None

    def handle(self, data):
        try:
            qid, flags, name, qtype, qclass = w.parse_question(data)
        except w.DNSFormatError as exc:
            log.warning("malformed query: %s", exc)
            if len(data) >= 2:
                return data[:2] + (0x8000 | w.RCODE_FORMERR).to_bytes(2, "big") + bytes(8)
            return None
        kind = w.TYPE_NAMES.get(qtype, str(qtype))
        self.query_log.append((name, kind))
        if qtype not in w.TYPE_NAMES or qclass != w.CLASS_IN:
            rcode, answers = w.RCODE_NOTIMP, []
        else:
            rcode, answers = self.zone.lookup(name, qtype)
        log.info("query %s %s -> rcode=%d answers=%d", name, kind, rcode, len(answers))
        return w.build_response(qid, flags, name, qtype, qclass, rcode, answers)

    def serve_forever(self):
        log.info("name server listening on UDP %d", self.port)
        while not self._stop.is_set():
            try:
                data, addr = self.sock.recvfrom(4096)
            except socket.timeout:
                continue
            except ConnectionResetError:
                continue  # Windows: ICMP "port unreachable" from a client that already left
            except OSError:
                break
            try:
                reply = self.handle(data)
                if reply:
                    self.sock.sendto(reply, addr)
            except Exception:
                log.exception("error while handling packet from %s", addr)

    def start(self):
        self._thread = threading.Thread(target=self.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join()
        self.sock.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    NameServer(os.environ.get("ZONES_FILE", "zones.txt"),
               os.environ.get("BIND_HOST", "0.0.0.0"),
               int(os.environ.get("DNS_PORT", "53"))).serve_forever()
