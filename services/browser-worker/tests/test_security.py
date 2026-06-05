from __future__ import annotations

import asyncio
import socket

import pytest

from browser_worker.security import UrlPolicy, UrlPolicyError

PUBLIC_IP = "93.184.216.34"


def validate(url: str, answers: list[str] | None = None) -> None:
    async def resolver(hostname: str, port: int) -> list[str]:
        return answers if answers is not None else [PUBLIC_IP]

    asyncio.run(UrlPolicy(resolver=resolver).validate(url))


@pytest.mark.parametrize(
    "url",
    [
        "",
        "file:///etc/passwd",
        "ftp://public.example/file",
        "https://user:password@public.example/",
        "https://localhost/",
        "https://api.localhost/",
        "https://public.example\\@127.0.0.1/",
        "https://public.example/\nprivate",
        "https://public.example:0/",
    ],
)
def test_rejects_malformed_or_non_public_web_urls(url: str) -> None:
    with pytest.raises(UrlPolicyError):
        validate(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://172.16.0.1/",
        "http://172.31.255.255/",
        "http://192.168.1.1/",
        "http://100.64.0.1/",
        "http://0.0.0.0/",
        "http://169.254.169.254/latest/meta-data/",
        "http://169.254.170.2/",
        "http://192.0.2.10/",
        "http://[::1]/",
        "http://[::]/",
        "http://[fe80::1]/",
        "http://[fc00::1]/",
        "http://[fd00::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[fd00:ec2::254]/",
    ],
)
def test_rejects_non_global_ip_literals(url: str) -> None:
    with pytest.raises(UrlPolicyError):
        validate(url)


@pytest.mark.parametrize(
    ("hostname", "address"),
    [
        ("host.docker.internal", "172.17.0.1"),
        ("org-control", "172.18.0.2"),
        ("browser-worker", "172.18.0.3"),
        ("searxng", "172.18.0.4"),
        ("litellm", "172.18.0.5"),
    ],
)
def test_rejects_compose_and_host_bridge_names_when_they_resolve_private(hostname: str, address: str) -> None:
    with pytest.raises(UrlPolicyError):
        validate(f"http://{hostname}/", answers=[address])


def test_rejects_hostname_if_any_dns_answer_is_non_global() -> None:
    with pytest.raises(UrlPolicyError):
        validate("https://public.example", answers=[PUBLIC_IP, "10.0.0.5"])


def test_rejects_browser_style_integer_ip_when_dns_maps_it_to_loopback() -> None:
    with pytest.raises(UrlPolicyError):
        validate("http://2130706433", answers=["127.0.0.1"])


def test_rejects_unresolvable_hostname() -> None:
    async def resolver(hostname: str, port: int) -> list[str]:
        raise socket.gaierror("not found")

    with pytest.raises(UrlPolicyError):
        asyncio.run(UrlPolicy(resolver=resolver).validate("https://missing.example"))


def test_allows_public_http_and_https_targets() -> None:
    validate("http://public.example")
    validate("https://public.example/path?q=1#fragment")


def test_uses_explicit_port_for_dns_resolution() -> None:
    resolved: list[tuple[str, int]] = []

    async def resolver(hostname: str, port: int) -> list[str]:
        resolved.append((hostname, port))
        return [PUBLIC_IP]

    asyncio.run(UrlPolicy(resolver=resolver).validate("https://PUBLIC.EXAMPLE.:8443/path"))

    assert resolved == [("public.example", 8443)]
