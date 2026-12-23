"""Dashboard files and browser origin checks for the web server."""

from __future__ import annotations

from http import HTTPStatus
from ipaddress import ip_address
from pathlib import PureWindowsPath
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from websockets.datastructures import Headers, MultipleValuesError
from websockets.http11 import Response

if TYPE_CHECKING:
    from pathlib import Path

MIME_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".map": "application/json",
    ".txt": "text/plain; charset=utf-8",
    ".wasm": "application/wasm",
}


def websocket_origin_allowed(
    headers: Headers, bound_host: str, allowed_origins: tuple[str, ...] = ()
) -> bool:
    """Keep browser device writes on the dashboard's own origin.

    Native clients need not send Origin, and origins the user listed are
    trusted as they are. Other browser hosts must be IP literals, localhost,
    or the configured hostname to prevent DNS rebinding.
    """
    try:
        origin, host = headers.get("Origin"), headers.get("Host", "")
    except MultipleValuesError:
        return False
    if origin is None or origin in allowed_origins:
        return True
    try:
        parsed = urlsplit(origin)
        if (
            parsed.scheme not in {"http", "https"}
            or parsed.netloc.lower() != host.lower()
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            return False
        hostname = parsed.hostname
    except ValueError:
        return False
    if not hostname:
        return False
    try:
        bound_address = ip_address(bound_host)
    except ValueError:
        bound_address = None
    try:
        address = ip_address(hostname)
    except ValueError:
        address = None
    if bound_host == "localhost" or (bound_address and bound_address.is_loopback):
        return hostname == "localhost" or bool(address and address.is_loopback)
    return address is not None or hostname in {"localhost", bound_host.lower()}


def http_response(
    status: int,
    body: bytes,
    content_type: str = "text/plain; charset=utf-8",
) -> Response:
    """Build a complete HTTP response that any origin may read."""
    headers = Headers(
        {
            "Content-Type": content_type,
            "Content-Length": str(len(body)),
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "*",
            "Connection": "close",
        }
    )
    return Response(status, HTTPStatus(status).phrase, headers, body)


_NOT_BUILT_HTML = (
    b"<html><body style='background:#1a1a2e;color:#e0e0e0;font-family:monospace;padding:2em'>"
    b"<h1>blocksd</h1><p>Web UI not built yet.</p>"
    b"<pre>pnpm --dir web install &amp;&amp; pnpm --dir web build</pre></body></html>"
)


def serve_static(path: str, static_dir: Path) -> Response:
    """Serve a file from *static_dir* with SPA fallback to ``index.html``."""
    # Reject Windows drives, network paths, and streams before filesystem resolution.
    if "\\" in path or ":" in path or PureWindowsPath(path).drive:
        return http_response(404, b"Not Found")
    if not static_dir.is_dir():
        return http_response(200, _NOT_BUILT_HTML, "text/html; charset=utf-8")

    clean = path.lstrip("/") or "index.html"
    root = static_dir.resolve()
    target = (root / clean).resolve()

    # Path traversal guard
    if not target.is_relative_to(root):
        return http_response(404, b"Not Found")

    if target.is_file():
        mime = MIME_TYPES.get(target.suffix, "application/octet-stream")
        return http_response(200, target.read_bytes(), mime)

    # SPA fallback — serve index.html for client-side routes
    index = static_dir / "index.html"
    if index.is_file():
        return http_response(200, index.read_bytes(), MIME_TYPES[".html"])

    return http_response(404, b"Not Found")
