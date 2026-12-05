"""Minimal RFC 1035 wire format: A and MX records, one question per message."""
import random
import socket
import struct

TYPE_A, TYPE_MX, CLASS_IN = 1, 15, 1
RCODE_OK, RCODE_FORMERR, RCODE_SERVFAIL, RCODE_NXDOMAIN, RCODE_NOTIMP = 0, 1, 2, 3, 4
TYPE_NAMES = {TYPE_A: "A", TYPE_MX: "MX"}


class DNSFormatError(ValueError):
    pass


def encode_name(name):
    out = bytearray()
    name = name.rstrip(".")
    if name:
        for label in name.split("."):
            raw = label.encode("ascii")
            if not 0 < len(raw) <= 63:
                raise DNSFormatError("bad label length")
            out.append(len(raw))
            out += raw
    out.append(0)
    return bytes(out)


def decode_name(data, offset):
    """Returns (lowercase name, offset after the name). Supports compression pointers."""
    labels, end, hops = [], None, 0
    while True:
        if offset >= len(data):
            raise DNSFormatError("name runs past end of message")
        length = data[offset]
        if length == 0:
            offset += 1
            break
        if length & 0xC0 == 0xC0:
            if offset + 1 >= len(data):
                raise DNSFormatError("truncated pointer")
            if end is None:
                end = offset + 2
            offset = ((length & 0x3F) << 8) | data[offset + 1]
            hops += 1
            if hops > 20:
                raise DNSFormatError("pointer loop")
            continue
        if length & 0xC0:
            raise DNSFormatError("bad label type")
        offset += 1
        label = data[offset:offset + length]
        if len(label) < length:
            raise DNSFormatError("truncated label")
        labels.append(label.decode("ascii"))
        offset += length
    return ".".join(labels).lower(), (end if end is not None else offset)


def build_query(name, qtype, qid=None):
    qid = random.randrange(0x10000) if qid is None else qid
    header = struct.pack("!HHHHHH", qid, 0x0100, 1, 0, 0, 0)  # RD set, 1 question
    return qid, header + encode_name(name) + struct.pack("!HH", qtype, CLASS_IN)


def parse_question(data):
    """Server side. Returns (qid, flags, name, qtype, qclass)."""
    if len(data) < 12:
        raise DNSFormatError("short header")
    qid, flags, qd, _, _, _ = struct.unpack("!HHHHHH", data[:12])
    if flags & 0x8000:
        raise DNSFormatError("not a query")
    if qd != 1:
        raise DNSFormatError("exactly one question required")
    name, off = decode_name(data, 12)
    if off + 4 > len(data):
        raise DNSFormatError("truncated question")
    qtype, qclass = struct.unpack("!HH", data[off:off + 4])
    return qid, flags, name, qtype, qclass


def build_response(qid, req_flags, name, qtype, qclass, rcode, answers):
    """answers: list of (rtype, ttl, rdata_bytes). No name compression."""
    flags = 0x8000 | 0x0400 | (req_flags & 0x0100) | rcode  # QR, AA, echo RD
    out = struct.pack("!HHHHHH", qid, flags, 1, len(answers), 0, 0)
    qname = encode_name(name)
    out += qname + struct.pack("!HH", qtype, qclass)
    for rtype, ttl, rdata in answers:
        out += qname + struct.pack("!HHIH", rtype, CLASS_IN, ttl, len(rdata)) + rdata
    return out


def a_rdata(ip):
    return socket.inet_aton(ip)


def mx_rdata(pref, host):
    return struct.pack("!H", pref) + encode_name(host)


def parse_response(data, expect_id):
    """Client side. Returns (rcode, [{'name','type','ttl','value'}])."""
    if len(data) < 12:
        raise DNSFormatError("short header")
    rid, flags, qd, an, _, _ = struct.unpack("!HHHHHH", data[:12])
    if rid != expect_id:
        raise DNSFormatError("id mismatch")
    if not flags & 0x8000:
        raise DNSFormatError("not a response")
    off = 12
    for _ in range(qd):
        _, off = decode_name(data, off)
        off += 4
    records = []
    for _ in range(an):
        name, off = decode_name(data, off)
        if off + 10 > len(data):
            raise DNSFormatError("truncated record")
        rtype, _, ttl, rdlen = struct.unpack("!HHIH", data[off:off + 10])
        off += 10
        rdata_off, off = off, off + rdlen
        if off > len(data):
            raise DNSFormatError("truncated rdata")
        if rtype == TYPE_A and rdlen == 4:
            value = socket.inet_ntoa(data[rdata_off:off])
        elif rtype == TYPE_MX and rdlen >= 3:
            pref = struct.unpack("!H", data[rdata_off:rdata_off + 2])[0]
            host, _ = decode_name(data, rdata_off + 2)
            value = (pref, host)
        else:
            continue
        records.append({"name": name, "type": rtype, "ttl": ttl, "value": value})
    return flags & 0x000F, records
