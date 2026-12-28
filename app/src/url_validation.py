"""Validate a redirect destination at the time a link is created."""

import asyncio
import ipaddress
import re
from urllib.parse import urlsplit

import dns.asyncresolver
import dns.exception
from pydantic import BaseModel, HttpUrl, StrictStr, TypeAdapter, ValidationError


MAX_URL_LENGTH = 2048
DNS_TIMEOUT = 2.0
HTTP_URL = TypeAdapter(HttpUrl)
BAD_ESCAPE = re.compile(r"%(?![0-9a-fA-F]{2})")
DNS_LABEL = re.compile(r"(?!-)[a-z0-9-]{1,63}(?<!-)", re.IGNORECASE | re.ASCII)
SPECIAL_IPV4 = ipaddress.ip_network("192.0.0.0/24")
TRANSITION_IPV6 = tuple(map(ipaddress.ip_network, (
    "64:ff9b::/96", "64:ff9b:1::/48", "2001::/32", "2002::/16",
)))


class ShortenRequest(BaseModel):
    """Require a JSON string so Pydantic never coerces numbers into destinations."""
    url: StrictStr


class InvalidDestination(ValueError):
    """A validation failure that the API reports as HTTP 400."""
    pass


def public_address(address):
    """Apply the public-address policy to both IPv4 and IPv6."""
    address = ipaddress.ip_address(address)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    if address.version == 4 and address in SPECIAL_IPV4:
        return False
    if address.version == 6 and any(address in network for network in TRANSITION_IPV6):
        return False
    return (
        address.is_global
        and not address.is_multicast
        and not address.is_reserved
        and not getattr(address, "is_site_local", False)
    )


async def resolve_addresses(host):
    """Resolve both address families under one shared DNS time budget."""
    resolver = dns.asyncresolver.Resolver()

    async def lookup(record_type):
        try:
            answer = await resolver.resolve(
                host, record_type, search=False, lifetime=DNS_TIMEOUT
            )
        except dns.resolver.NoAnswer:
            # A hostname can legitimately have records for just one family.
            return []
        return [record.address for record in answer]

    ipv4, ipv6 = await asyncio.wait_for(
        asyncio.gather(lookup("A"), lookup("AAAA"), return_exceptions=True),
        timeout=DNS_TIMEOUT,
    )
    if isinstance(ipv4, BaseException) or isinstance(ipv6, BaseException):
        raise InvalidDestination
    return ipv4 + ipv6


async def validate_destination(url):
    """Validate structure, HTTP scheme and destination addresses before storage."""
    if not url or len(url) > MAX_URL_LENGTH:
        raise InvalidDestination
    if (
        "\\" in url or BAD_ESCAPE.search(url)
        or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in url)
    ):
        raise InvalidDestination
    try:
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise InvalidDestination
        if parts.username is not None or "%" in parts.hostname or parts.netloc.endswith(":"):
            raise InvalidDestination
        port = parts.port
        if port == 0:
            raise InvalidDestination
        host = HTTP_URL.validate_python(url).host.strip("[]")
    except (ValidationError, ValueError) as exc:
        raise InvalidDestination from exc

    try:
        # A numeric address can be checked directly without creating DNS traffic.
        literal = ipaddress.ip_address(host)
    except ValueError:
        dns_name = host.removesuffix(".")
        if len(dns_name) > 253 or not all(DNS_LABEL.fullmatch(label) for label in dns_name.split(".")):
            raise InvalidDestination
        try:
            addresses = await resolve_addresses(host)
        except (dns.exception.DNSException, OSError, asyncio.TimeoutError) as exc:
            raise InvalidDestination from exc
    else:
        try:
            if ipaddress.ip_address(parts.hostname) != literal:
                raise InvalidDestination
        except ValueError as exc:
            raise InvalidDestination from exc
        addresses = [literal]

    if not addresses or not all(public_address(address) for address in addresses):
        raise InvalidDestination
