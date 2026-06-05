from __future__ import annotations

import asyncio
import socket

import pytest

from egress_proxy.policy import EgressPolicyError, PublicWebPolicy

PUBLIC_IP = "93.184.216.34"


def validate_authority(authority: str, answers: list[str] | None = None) -> None:
    async def resolver(hostname: str, port: int) -> list[str]:
        return answers if answers is not None else [PUBLIC_IP]

    asyncio.run(PublicWebPolicy(resolver=resolver).validate_authority(authority))


def validate_url(url: str, answers: list[str] | None = None) -> None:
    async def resolver(hostname: str, port: int) -> list[str]:
        return answers if answers is not None else [PUBLIC_IP]

    asyncio.run(PublicWebPolicy(resolver=resolver).validate_url(url))


@pytest.mark.parametrize(
    "authority",
    [
        "",
        "localhost:443",
        "api.localhost:443",
        "127.0.0.1:443",
        "10.0.0.1:443",
        "169.254.169.254:80",
        "example.com:25",
        "user@example.com:443",
        "example.com",
        "example.com:bad",
    ],
)
def test_rejects_unsafe_connect_authorities(authority: str) -> None:
    with pytest.raises(EgressPolicyError):
        validate_authority(authority)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/",
        "http://localhost/",
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://example.com:25/",
        "file:///etc/passwd",
        "http://user:password@example.com/",
    ],
)
def test_rejects_unsafe_plain_http_urls(url: str) -> None:
    with pytest.raises(EgressPolicyError):
        validate_url(url)


def test_rejects_hostname_if_any_dns_answer_is_private() -> None:
    with pytest.raises(EgressPolicyError):
        validate_authority("public.example:443", answers=[PUBLIC_IP, "10.0.0.7"])


def test_rejects_compose_or_host_bridge_names_when_they_resolve_private() -> None:
    for hostname in ("org-control", "host.docker.internal"):
        with pytest.raises(EgressPolicyError):
            validate_authority(f"{hostname}:443", answers=["172.18.0.4"])


def test_rejects_unresolvable_hostname() -> None:
    async def resolver(hostname: str, port: int) -> list[str]:
        raise socket.gaierror("missing")

    with pytest.raises(EgressPolicyError):
        asyncio.run(PublicWebPolicy(resolver=resolver).validate_authority("missing.example:443"))


def test_allows_public_http_and_https_targets() -> None:
    validate_authority("example.com:443")
    validate_url("http://example.com/path?q=1")
