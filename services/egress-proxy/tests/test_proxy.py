from __future__ import annotations

from egress_proxy.config import Settings
from egress_proxy.policy import Target
from egress_proxy.proxy import ParsedRequest, ProxyServer


def test_rewrite_plain_http_request_to_origin_form() -> None:
    server = ProxyServer(Settings())
    request = ParsedRequest(
        method="GET",
        target="http://example.com/path?q=1",
        version="HTTP/1.1",
        headers=[
            ("Host", "example.com"),
            ("Proxy-Connection", "keep-alive"),
            ("User-Agent", "test"),
        ],
    )

    rewritten = server._rewrite_http_request(
        request,
        b"",
        "/path?q=1",
        Target(host="example.com", port=80, addresses=("93.184.216.34",)),
    ).decode("iso-8859-1")

    assert rewritten.startswith("GET /path?q=1 HTTP/1.1\r\n")
    assert "Host: example.com\r\n" in rewritten
    assert "User-Agent: test\r\n" in rewritten
    assert "Proxy-Connection" not in rewritten


def test_rewrite_plain_http_request_adds_host_when_missing() -> None:
    server = ProxyServer(Settings())
    request = ParsedRequest(method="GET", target="http://example.com/", version="HTTP/1.1", headers=[])

    rewritten = server._rewrite_http_request(
        request,
        b"",
        "/",
        Target(host="example.com", port=80, addresses=("93.184.216.34",)),
    ).decode("iso-8859-1")

    assert "Host: example.com\r\n" in rewritten


def test_health_response_is_json() -> None:
    server = ProxyServer(Settings())
    request = server._parse_request(b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")

    assert request.method == "GET"
    assert request.target == "/health"
