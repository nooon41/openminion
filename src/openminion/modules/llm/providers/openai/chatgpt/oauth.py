"""PKCE authorization and state-checked loopback callbacks."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
import webbrowser
from base64 import urlsafe_b64encode
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlparse

from .constants import API_URL, AUTHORIZE_URL, DYNAMIC_CLIENT, SCOPES


def authorize(
    previous: dict[str, Any],
    host_id: str,
    timeout: int,
    announce: Callable[[str], None],
    open_browser: bool,
) -> tuple[dict[str, str], str, str, str]:
    verifier, nonce, oauth_state = (
        secrets.token_urlsafe(48),
        secrets.token_urlsafe(32),
        secrets.token_urlsafe(32),
    )
    challenge = (
        urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    result: dict[str, str] = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            values = parse_qs(parsed.query)
            if parsed.path != "/auth/callback" or not hmac.compare_digest(
                values.get("state", [""])[0], oauth_state
            ):
                self.send_error(400, "Invalid callback")
                return
            if any(len(v) != 1 for v in values.values()):
                self.send_error(400, "Ambiguous callback")
                return
            result.update({k: v[0] for k, v in values.items()})
            body = b"<!doctype html><meta charset=utf-8><title>OpenMinion</title><h1>Return to OpenMinion</h1><p>Sign-in is being verified. You can close this tab.</p>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:
            return

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        redirect = f"http://127.0.0.1:{server.server_port}/auth/callback"
        params = {
            "client_id": previous.get("client_id", DYNAMIC_CLIENT),
            "ext_agent_host_id": host_id,
            "response_type": "code",
            "redirect_uri": redirect,
            "scope": SCOPES,
            "resource": API_URL,
            "state": oauth_state,
            "nonce": nonce,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
        }
        if not previous:
            params["agent_name_hint"] = "OpenMinion Local"
        url = AUTHORIZE_URL + "?" + urlencode(params)
        announce(url)
        if open_browser:
            webbrowser.open(url)
        deadline = time.monotonic() + timeout
        while not result and time.monotonic() < deadline:
            server.timeout = min(1, max(0.01, deadline - time.monotonic()))
            server.handle_request()
    return result, verifier, nonce, redirect
