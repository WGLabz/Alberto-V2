"""Deterministic SSRF outbound URL guard (blocks loopback, RFC1918 LAN, metadata & bad schemes)."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_BLOCKED_HOSTNAMES = frozenset({"localhost", "localhost.localdomain", "metadata.google.internal"})


class SSRFBlockedError(PermissionError):
    """Raised when an outbound URL resolves to a blocked scheme, loopback, metadata, or RFC1918."""


def _check_ip(ip_str: str) -> None:
    ip = ipaddress.ip_address(ip_str)
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        raise SSRFBlockedError(f"Outbound request to non-public IP blocked: {ip_str}")


def validate_outbound_url(url: str, *, resolve_dns: bool = True) -> str:
    """Validate URL scheme and destination IP against SSRF blocklists."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in _ALLOWED_SCHEMES:
        raise SSRFBlockedError(f"Blocked URL scheme: '{parsed.scheme}'")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise SSRFBlockedError("Missing URL hostname")
    if host in _BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        raise SSRFBlockedError(f"Blocked internal hostname: '{host}'")

    # Direct IP literal check
    try:
        _check_ip(host)
        return url
    except ValueError:
        pass

    if resolve_dns:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        try:
            infos = socket.getaddrinfo(host, port)
        except socket.gaierror as exc:
            raise SSRFBlockedError(f"DNS resolution failed for '{host}'") from exc
        for info in infos:
            ip_addr = str(info[4][0])
            _check_ip(ip_addr)

    return url
