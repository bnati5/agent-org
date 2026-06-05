from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from urllib.parse import SplitResult, urlsplit

Resolver = Callable[[str, int], Awaitable[Sequence[str]]]


class EgressPolicyError(ValueError):
    """Raised when a proxy target is not permitted."""


@dataclass(frozen=True)
class Target:
    host: str
    port: int
    addresses: tuple[str, ...]


async def resolve_host(hostname: str, port: int) -> Sequence[str]:
    loop = asyncio.get_running_loop()
    records = await loop.getaddrinfo(hostname, port, family=socket.AF_UNSPEC, type=socket.SOCK_STREAM)
    return tuple(dict.fromkeys(record[4][0] for record in records))


class PublicWebPolicy:
    def __init__(
        self,
        *,
        resolver: Resolver = resolve_host,
        allowed_ports: Sequence[int] = (80, 443),
        max_url_chars: int = 4_096,
    ) -> None:
        self._resolver = resolver
        self._allowed_ports = frozenset(allowed_ports)
        self._max_url_chars = max_url_chars

    async def validate_authority(self, authority: str) -> Target:
        host, port = self._parse_authority(authority)
        return await self._validate_host_port(host, port)

    async def validate_url(self, url: str) -> tuple[Target, str]:
        parsed = self._parse_url(url)
        host = self._normalize_hostname(parsed)
        port = self._port(parsed)
        target = await self._validate_host_port(host, port)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        return target, path

    def _parse_authority(self, authority: str) -> tuple[str, int]:
        if not isinstance(authority, str) or not authority:
            raise EgressPolicyError("proxy target must be a non-empty authority")
        if len(authority) > self._max_url_chars:
            raise EgressPolicyError("proxy target is too long")
        if "\\" in authority or "/" in authority or any(character.isspace() or ord(character) < 32 for character in authority):
            raise EgressPolicyError("proxy target contains disallowed characters")
        if "@" in authority:
            raise EgressPolicyError("proxy target credentials are not allowed")

        if authority.startswith("["):
            end = authority.find("]")
            if end == -1 or len(authority) <= end + 2 or authority[end + 1] != ":":
                raise EgressPolicyError("proxy IPv6 target must include a port")
            host = authority[1:end]
            raw_port = authority[end + 2 :]
        else:
            if authority.count(":") != 1:
                raise EgressPolicyError("proxy target must include one host and port")
            host, raw_port = authority.rsplit(":", 1)

        if not raw_port.isdigit():
            raise EgressPolicyError("proxy target port is invalid")
        return self._normalize_hostname_value(host), int(raw_port)

    def _parse_url(self, url: str) -> SplitResult:
        if not isinstance(url, str) or not url:
            raise EgressPolicyError("proxy URL must be a non-empty string")
        if len(url) > self._max_url_chars:
            raise EgressPolicyError("proxy URL is too long")
        if "\\" in url or any(character.isspace() or ord(character) < 32 for character in url):
            raise EgressPolicyError("proxy URL contains disallowed characters")
        try:
            parsed = urlsplit(url)
        except ValueError as exc:
            raise EgressPolicyError("proxy URL is malformed") from exc
        if parsed.scheme.lower() != "http":
            raise EgressPolicyError("plain proxy requests must use http URLs")
        if not parsed.netloc:
            raise EgressPolicyError("proxy URL must include a hostname")
        if parsed.username is not None or parsed.password is not None:
            raise EgressPolicyError("proxy URL credentials are not allowed")
        return parsed

    def _normalize_hostname(self, parsed: SplitResult) -> str:
        try:
            hostname = parsed.hostname
        except ValueError as exc:
            raise EgressPolicyError("proxy URL hostname is malformed") from exc
        return self._normalize_hostname_value(hostname or "")

    @staticmethod
    def _normalize_hostname_value(hostname: str) -> str:
        if not hostname:
            raise EgressPolicyError("proxy target must include a hostname")
        hostname = hostname.rstrip(".").lower()
        if not hostname:
            raise EgressPolicyError("proxy target must include a hostname")
        if hostname == "localhost" or hostname.endswith(".localhost"):
            raise EgressPolicyError("localhost targets are not allowed")
        if "%" in hostname:
            raise EgressPolicyError("scoped or encoded hostnames are not allowed")
        try:
            return hostname.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise EgressPolicyError("proxy target hostname is malformed") from exc

    @staticmethod
    def _ip_address(value: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
        try:
            return ipaddress.ip_address(value)
        except ValueError:
            return None

    def _port(self, parsed: SplitResult) -> int:
        try:
            port = parsed.port
        except ValueError as exc:
            raise EgressPolicyError("proxy URL port is invalid") from exc
        return 80 if port is None else port

    async def _validate_host_port(self, host: str, port: int) -> Target:
        if port not in self._allowed_ports:
            raise EgressPolicyError("proxy target port is not allowed")

        literal = self._ip_address(host)
        if literal is not None:
            self._require_global(literal)

        try:
            resolved_addresses = await self._resolver(host, port)
        except (OSError, UnicodeError) as exc:
            raise EgressPolicyError("proxy target hostname could not be resolved") from exc

        if not resolved_addresses:
            raise EgressPolicyError("proxy target hostname did not resolve")

        addresses: list[str] = []
        for value in resolved_addresses:
            address = self._ip_address(value)
            if address is None:
                raise EgressPolicyError("proxy target resolved to an invalid address")
            self._require_global(address)
            addresses.append(str(address))
        return Target(host=host, port=port, addresses=tuple(dict.fromkeys(addresses)))

    @staticmethod
    def _require_global(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> None:
        if not address.is_global:
            raise EgressPolicyError("proxy target must resolve only to public IP addresses")
