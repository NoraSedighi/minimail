"""Helpers for validating and streaming MiniMail attachments."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import tempfile
from pathlib import Path

CHUNK_SIZE = 64 * 1024
ATTACHMENT_TIMEOUT = 10.0
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class AttachmentError(ValueError):
    """Invalid metadata or a failed attachment transfer."""


def validate_attachments(value):
    """Return normalized public metadata, or raise AttachmentError."""
    if not isinstance(value, list):
        raise AttachmentError("attachments must be a list")

    normalized = []
    for item in value:
        if not isinstance(item, dict):
            raise AttachmentError("attachment metadata must be an object")
        name = item.get("name")
        size = item.get("size")
        sha256 = item.get("sha256")
        if (
            not isinstance(name, str)
            or not name
            or name in {".", ".."}
            or "/" in name
            or "\\" in name
            or Path(name).name != name
        ):
            raise AttachmentError("invalid attachment name")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            raise AttachmentError("invalid attachment size")
        if not isinstance(sha256, str) or SHA256_RE.fullmatch(sha256) is None:
            raise AttachmentError("invalid attachment sha256")
        normalized.append({"name": name, "size": size, "sha256": sha256})
    return normalized


def public_metadata(items):
    return [
        {"name": item["name"], "size": item["size"], "sha256": item["sha256"]}
        for item in items
    ]


def mail_content_hash(mail):
    canonical = json.dumps(
        {
            "from": mail["from"],
            "to": mail["to"],
            "subject": mail["subject"],
            "body": mail["body"],
            "attachments": public_metadata(mail.get("attachments", [])),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def describe_files(paths):
    """Build protocol metadata and local paths for a sequence of files."""
    described = []
    for raw_path in paths:
        path = Path(raw_path).expanduser().resolve()
        if not path.is_file():
            raise AttachmentError(f"file not found: {raw_path}")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(CHUNK_SIZE), b""):
                digest.update(chunk)
        described.append(
            {
                "name": path.name,
                "size": path.stat().st_size,
                "sha256": digest.hexdigest(),
                "_path": str(path),
            }
        )
    return described


def send_attachments(sock, items):
    """Send raw file bytes in attachment-list order."""
    for item in items:
        path = item.get("_path") or item.get("temp_path") or item.get("stored_path")
        if not path:
            raise AttachmentError(f"no local path for {item.get('name', 'attachment')}")
        remaining = item["size"]
        with open(path, "rb") as stream:
            while remaining:
                chunk = stream.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    raise AttachmentError(f"attachment is shorter than declared: {item['name']}")
                sock.sendall(chunk)
                remaining -= len(chunk)
            if stream.read(1):
                raise AttachmentError(f"attachment is longer than declared: {item['name']}")


def receive_attachments(sock, metadata, temp_root, timeout=ATTACHMENT_TIMEOUT):
    """Receive every declared file and return (items, temp_dir, all_hashes_match).

    Hash mismatches do not stop the receive loop so the connection stays framed.
    A timeout or disconnect raises and the caller must close the connection.
    """
    metadata = validate_attachments(metadata)
    Path(temp_root).mkdir(parents=True, exist_ok=True)
    temp_dir = tempfile.mkdtemp(prefix="minimail-", dir=temp_root)
    received = []
    hashes_ok = True
    old_timeout = sock.gettimeout()
    sock.settimeout(timeout)
    try:
        for index, item in enumerate(metadata):
            path = Path(temp_dir) / f"{index:04d}.part"
            digest = hashlib.sha256()
            remaining = item["size"]
            with path.open("wb") as stream:
                while remaining:
                    chunk = sock.recv(min(CHUNK_SIZE, remaining))
                    if not chunk:
                        raise ConnectionError("connection closed during attachment transfer")
                    stream.write(chunk)
                    digest.update(chunk)
                    remaining -= len(chunk)
            if digest.hexdigest() != item["sha256"]:
                hashes_ok = False
            received.append({**item, "temp_path": str(path)})
        sock.settimeout(old_timeout)
        return received, temp_dir, hashes_ok
    except (OSError, socket.timeout, ConnectionError):
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise


def cleanup_temp(temp_dir):
    if temp_dir:
        shutil.rmtree(temp_dir, ignore_errors=True)


def move_received_files(items, destination):
    """Move verified temporary files to a download directory without overwriting."""
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    saved = []
    for item in items:
        target = destination / item["name"]
        stem, suffix = target.stem, target.suffix
        counter = 1
        while target.exists():
            target = destination / f"{stem}-{counter}{suffix}"
            counter += 1
        os.replace(item["temp_path"], target)
        saved.append(str(target))
    return saved
