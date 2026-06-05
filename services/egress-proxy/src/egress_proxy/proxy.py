from __future__ import annotations

import asyncio
import contextlib
import json
import signal
from dataclasses import dataclass
from typing import NoReturn

from egress_proxy.config import Settings
from egress_proxy.policy import EgressPolicyError, PublicWebPolicy, Target

_HTTP_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
_HOP_BY_HOP_HEADERS = {"proxy-connection", "proxy-authorization"}


@dataclass(frozen=True)
class ParsedRequest:
    method: str
    target: str
    version: str
    headers: list[tuple[str, str]]


class ProxyServer:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.policy = PublicWebPolicy(allowed_ports=settings.allowed_ports, max_url_chars=settings.max_url_chars)

    async def serve(self) -> None:
        server = await asyncio.start_server(
            self.handle_client,
            self.settings.host,
            self.settings.port,
            limit=self.settings.max_header_bytes,
        )
        async with server:
            await server.serve_forever()

    async def handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            raw_headers = await asyncio.wait_for(
                reader.readuntil(b"\r\n\r\n"),
                timeout=self.settings.idle_timeout_seconds,
            )
            if len(raw_headers) > self.settings.max_header_bytes:
                await self._respond(writer, 431, "request headers too large")
                return
            request = self._parse_request(raw_headers)
            if request.method == "GET" and request.target == "/health":
                await self._health(writer)
                return
            if request.method == "CONNECT":
                await self._handle_connect(request, reader, writer)
                return
            if request.method in _HTTP_METHODS:
                await self._handle_http(request, raw_headers, reader, writer)
                return
            await self._respond(writer, 405, "method not allowed")
        except asyncio.IncompleteReadError:
            await self._close(writer)
        except (asyncio.TimeoutError, EgressPolicyError, ValueError):
            await self._respond(writer, 403, "proxy target blocked")
        except Exception:
            await self._respond(writer, 502, "proxy failed")

    def _parse_request(self, raw_headers: bytes) -> ParsedRequest:
        try:
            header_text = raw_headers.decode("iso-8859-1")
        except UnicodeDecodeError as exc:
            raise ValueError("invalid header encoding") from exc
        lines = header_text.split("\r\n")
        request_line = lines[0]
        parts = request_line.split(" ")
        if len(parts) != 3:
            raise ValueError("invalid request line")
        method, target, version = parts
        if not method or not target or version not in {"HTTP/1.0", "HTTP/1.1"}:
            raise ValueError("invalid request line")
        headers: list[tuple[str, str]] = []
        for line in lines[1:]:
            if not line:
                continue
            if ":" not in line:
                raise ValueError("invalid header line")
            name, value = line.split(":", 1)
            headers.append((name.strip(), value.strip()))
        return ParsedRequest(method=method.upper(), target=target, version=version, headers=headers)

    async def _handle_connect(
        self,
        request: ParsedRequest,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        target = await self.policy.validate_authority(request.target)
        upstream_reader, upstream_writer = await self._open_upstream(target)
        client_writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await client_writer.drain()
        await self._relay(client_reader, client_writer, upstream_reader, upstream_writer)

    async def _handle_http(
        self,
        request: ParsedRequest,
        raw_headers: bytes,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        target, origin_path = await self.policy.validate_url(request.target)
        upstream_reader, upstream_writer = await self._open_upstream(target)
        upstream_writer.write(self._rewrite_http_request(request, raw_headers, origin_path, target))
        await upstream_writer.drain()
        await self._relay(client_reader, client_writer, upstream_reader, upstream_writer)

    async def _open_upstream(self, target: Target) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        last_error: Exception | None = None
        for address in target.addresses:
            try:
                return await asyncio.wait_for(
                    asyncio.open_connection(address, target.port),
                    timeout=self.settings.connect_timeout_seconds,
                )
            except (OSError, asyncio.TimeoutError) as error:
                last_error = error
                continue
        raise ConnectionError("proxy upstream connection failed") from last_error

    def _rewrite_http_request(self, request: ParsedRequest, raw_headers: bytes, origin_path: str, target: Target) -> bytes:
        del raw_headers
        lines = [f"{request.method} {origin_path} {request.version}"]
        has_host = False
        for name, value in request.headers:
            normalized = name.lower()
            if normalized in _HOP_BY_HOP_HEADERS:
                continue
            if normalized == "host":
                has_host = True
            lines.append(f"{name}: {value}")
        if not has_host:
            host = target.host if target.port == 80 else f"{target.host}:{target.port}"
            lines.append(f"Host: {host}")
        lines.append("")
        lines.append("")
        return "\r\n".join(lines).encode("iso-8859-1")

    async def _relay(
        self,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
        upstream_reader: asyncio.StreamReader,
        upstream_writer: asyncio.StreamWriter,
    ) -> None:
        async def pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            try:
                while not reader.at_eof():
                    chunk = await asyncio.wait_for(reader.read(16_384), timeout=self.settings.idle_timeout_seconds)
                    if not chunk:
                        break
                    writer.write(chunk)
                    await writer.drain()
            except (ConnectionError, asyncio.TimeoutError, OSError):
                pass
            finally:
                await self._close(writer)

        await asyncio.gather(
            pump(client_reader, upstream_writer),
            pump(upstream_reader, client_writer),
            return_exceptions=True,
        )

    @staticmethod
    async def _respond(writer: asyncio.StreamWriter, status: int, message: str) -> None:
        body = json.dumps({"status": status, "error": message}).encode("utf-8")
        writer.write(
            (
                f"HTTP/1.1 {status} {message}\r\n"
                "Content-Type: application/json\r\n"
                f"Content-Length: {len(body)}\r\n"
                "Connection: close\r\n"
                "\r\n"
            ).encode("ascii")
            + body
        )
        await writer.drain()
        await ProxyServer._close(writer)

    @staticmethod
    async def _health(writer: asyncio.StreamWriter) -> None:
        body = b'{"status":"ok","service":"egress-proxy"}'
        writer.write(
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: application/json\r\n"
            + f"Content-Length: {len(body)}\r\n".encode("ascii")
            + b"Connection: close\r\n\r\n"
            + body
        )
        await writer.drain()
        await ProxyServer._close(writer)

    @staticmethod
    async def _close(writer: asyncio.StreamWriter) -> None:
        writer.close()
        with contextlib.suppress(ConnectionError, OSError):
            await writer.wait_closed()


async def _run() -> NoReturn:
    settings = Settings.from_env()
    server = ProxyServer(settings)
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()
    with contextlib.suppress(NotImplementedError):
        loop.add_signal_handler(signal.SIGTERM, stop_event.set)
        loop.add_signal_handler(signal.SIGINT, stop_event.set)
    serve_task = asyncio.create_task(server.serve())
    stop_task = asyncio.create_task(stop_event.wait())
    done, pending = await asyncio.wait({serve_task, stop_task}, return_when=asyncio.FIRST_COMPLETED)
    for task in pending:
        task.cancel()
    for task in done:
        task.result()
    raise SystemExit(0)


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
