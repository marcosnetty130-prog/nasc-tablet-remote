"""Validate public HTTP(S) destinations before use. Nested FFmpeg requests still require egress isolation."""
import ipaddress,socket
from urllib.parse import urlsplit
def public_url(url,resolver=socket.getaddrinfo):
    p=urlsplit(url)
    if p.scheme not in ("http","https") or not p.hostname or p.username or p.password or p.fragment or p.port not in (None,80 if p.scheme=="http" else 443):
        raise ValueError("invalid destination")
    host=p.hostname.rstrip(".")
    if "%" in host or host.lower().endswith((".local",".localhost",".internal")) or host.lower()=="localhost":
        raise ValueError("local destination")
    addresses=resolver(host,p.port or (443 if p.scheme=="https" else 80),type=socket.SOCK_STREAM)
    if not addresses:raise ValueError("unresolved destination")
    for item in addresses:
        ip=ipaddress.ip_address(item[4][0])
        if getattr(ip,"ipv4_mapped",None):ip=ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast or ip.is_reserved:raise ValueError("non-public destination")
    return url
