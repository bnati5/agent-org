from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Sequence
from urllib.parse import SplitResult, urlsplit

Resolver = Callable[[str, int], Awaitable[Sequence[str]]]


class UrlPolicyError(ValueError):
    """Raised when a URL is not permitted for public-web reads."""


async def resolve_host(hostname: str, port: int) -> Sequence[str]:
    loop = asyncio.get_running_loop()
    records = await loop.getaddrinfo(
        hostname,
        port,
        family=socket.AF_UNSPEC,
        type=socket.SOCK_STREAM,
    )
    return tuple(dict.fromkeys(record[4][0] for record in records))


class UrlPolicy:
    def __init__(self, resolver: Resolver = resolve_host, max_url_chars: int = 4_096) -> None:
        self._resolver = resolver
        self._max_url_chars = max_url_chars

    async def validate(self, url: str) -> None:
        parsed = self._parse(url)
        hostname = self._normalize_hostname(parsed)
        port = self._port(parsed)

        literal = self._ip_address(hostname)
        if literal is not None:
            self._require_global(literal)

        try:
            resolved_addresses = await self._resolver(hostname, port)
        except (OSError, UnicodeError) as exc:
            raise UrlPolicyError("URL hostname could not be resolved") from exc

        if not resolved_addresses:
            raise UrlPolicyError("URL hostname did not resolve to an address")

        for value in resolved_addresses:
            address = self._ip_address(value)
            if address is None:
                raise UrlPolicyError("URL hostname resolved to an invalid address")
            self._require_global(address)

    def _parse(self, url: str) -> SplitResult:
        if not isinstance(url, str) or not url:
            raise UrlPolicyError("URL must be a non-empty string")
        if len(url) > self._max_url_chars:
            raise UrlPolicyError("URL is too long")
        if "\\" in url or any(character.isspace() or ord(character) < 32 for character in url):
            raise UrlPolicyError("URL contains disallowed characters")

        try:
            parsed = urlsplit(url)
        except ValueError as exc:
            raise UrlPolicyError("URL is malformed") from exc

        if parsed.scheme.lower() not in {"http", "https"}:
            raise UrlPolicyError("URL scheme must be http or https")
        if not parsed.netloc:
            raise UrlPolicyError("URL must include a hostname")
        if parsed.username is not None or parsed.password is not None:
            raise UrlPolicyError("URL credentials are not allowed")
        return parsed

    @staticmethod
    def _normalize_hostname(parsed: SplitResult) -> str:
        try:
            hostname = parsed.hostname
        except ValueError as exc:
            raise UrlPolicyError("URL hostname is malformed") from exc

        if not hostname:
            raise UrlPolicyError("URL must include a hostname")

        hostname = hostname.rstrip(".").lower()
        if not hostname:
            raise UrlPolicyError("URL must include a hostname")
        if hostname == "localhost" or hostname.endswith(".localhost"):
            raise UrlPolicyError("localhost targets are not allowed")
        if "%" in hostname:
            raise UrlPolicyError("scoped or encoded hostnames are not allowed")

        try:
            return hostname.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise UrlPolicyError("URL hostname is malformed") from exc

    @staticmethod
    def _port(parsed: SplitResult) -> int:
        try:
            port = parsed.port
        except ValueError as exc:
            raise UrlPolicyError("URL port is invalid") from exc

        if port is None:
            return 443 if parsed.scheme.lower() == "https" else 80
        if port <= 0:
            raise UrlPolicyError("URL port is invalid")
        return port

    @staticmethod
    def _ip_address(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
        try:
            return ipaddress.ip_address(value)
        except ValueError:
            return None

    @staticmethod
    def _require_global(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
        if not address.is_global:
            raise UrlPolicyError("URL target must resolve only to public IP addresses")
