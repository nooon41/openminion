"""CLI and loopback-only HTTP interface for Equity Watch."""

import argparse
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import time
from urllib.parse import parse_qs, urlsplit

from filelock import FileLock, Timeout
import httpx

from .app import Application
from .config import STOCKS, Settings
from .market import PERIODS


def serve(app):
    token = secrets.token_urlsafe(24)
    port = app.settings.port
    origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
    static = Path(__file__).with_name("static")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, status, data, content_type="application/json"):
            encoded = (
                data
                if isinstance(data, bytes)
                else json.dumps(data, ensure_ascii=False, default=str).encode()
            )
            self.send_response(status)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
            )
            self.end_headers()
            self.wfile.write(encoded)

        def valid_host(self):
            return self.headers.get("Host") in {
                f"127.0.0.1:{port}",
                f"localhost:{port}",
            }

        def do_GET(self):
            if not self.valid_host():
                self.send(403, {"error": "Invalid host"})
                return
            url = urlsplit(self.path)
            if url.path == "/api/state":
                query = parse_qs(url.query)
                mode = query.get("mode", ["demo"])[0]
                symbol = query.get("symbol", [app.settings.symbol])[0]
                if mode not in {"demo", "live"}:
                    self.send(400, {"error": "Invalid mode"})
                    return
                if symbol not in STOCKS:
                    self.send(400, {"error": "Unsupported stock symbol"})
                    return
                self.send(200, {**app.state(mode, symbol), "csrf": token})
            elif url.path == "/api/prices":
                query = parse_qs(url.query)
                symbol = query.get("symbol", [app.settings.symbol])[0]
                period = query.get("period", ["3mo"])[0]
                if symbol not in STOCKS or period not in PERIODS:
                    self.send(400, {"error": "Unsupported stock or chart period"})
                    return
                try:
                    self.send(200, app.prices.get(symbol, period))
                except (
                    httpx.HTTPError,
                    ValueError,
                    KeyError,
                    IndexError,
                    TypeError,
                    OSError,
                ) as exc:
                    self.send(
                        502,
                        {
                            "error": f"Price history unavailable: {type(exc).__name__}. Try again later."
                        },
                    )
            elif url.path.startswith("/api/document/"):
                try:
                    self.send(200, app.store.document(url.path.rsplit("/", 1)[-1]))
                except ValueError:
                    self.send(404, {"error": "Document not found"})
            elif url.path in {"/", "/app.js", "/chart.js", "/daily.js", "/style.css"}:
                name = "index.html" if url.path == "/" else url.path[1:]
                mime = {
                    "index.html": "text/html",
                    "app.js": "text/javascript",
                    "chart.js": "text/javascript",
                    "daily.js": "text/javascript",
                    "style.css": "text/css",
                }[name]
                self.send(200, (static / name).read_bytes(), mime)
            else:
                self.send(404, {"error": "Not found"})

        def do_POST(self):
            if (
                not self.valid_host()
                or self.headers.get("Origin") not in origins
                or self.headers.get("X-CSRF-Token") != token
            ):
                self.send(403, {"error": "Invalid origin or CSRF token"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 2048 or self.path != "/api/run":
                    raise ValueError("Invalid request")
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError("Expected an object")
                run_id = app.start(
                    body.get("mode", "demo"),
                    body.get("action", "investigate"),
                    body.get("symbol"),
                    body.get("day"),
                )
                self.send(202, {"run_id": run_id})
            except (ValueError, TypeError) as exc:
                self.send(400, {"error": str(exc)})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Equity Watch → http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=["serve", "run", "collect", "daily", "status"],
        default="serve",
        nargs="?",
    )
    parser.add_argument("--mode", choices=["demo", "live"], default="demo")
    parser.add_argument("--symbol", choices=STOCKS, default="NVDA")
    parser.add_argument("--day", help="Publication date for a daily brief (YYYY-MM-DD)")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--connector-config", type=Path)
    parser.add_argument("--port", type=int, default=8327)
    args = parser.parse_args()
    settings = Settings(port=args.port, symbol=args.symbol)
    if args.root:
        settings = replace(settings, root=args.root.resolve())
    if args.connector_config:
        settings = replace(settings, connector_config=args.connector_config.resolve())
    if args.command == "status":
        app = Application(settings)
        print(json.dumps(app.state(args.mode), ensure_ascii=False, indent=2))
        return 0
    settings.root.mkdir(parents=True, exist_ok=True)
    try:
        with FileLock(settings.root / "service.lock", timeout=0):
            app = Application(settings)
            app.store.recover_runs()
            if args.command == "serve":
                serve(app)
                return 0
            run_id = app.start(
                args.mode,
                args.command if args.command in {"collect", "daily"} else "investigate",
                day=args.day,
            )
            while app.lock.locked():
                time.sleep(0.2)
            company = (
                STOCKS[settings.symbol]["company"]
                if args.mode == "live"
                else "Aster Compute (fictional)"
            )
            run = next(
                run for run in app.store.runs(company, args.mode) if run["id"] == run_id
            )
            print(json.dumps(run, ensure_ascii=False, indent=2, default=str))
            return 1 if run["state"] == "failed" else 0
    except Timeout:
        print(
            "The application is already running. Use its interface or a different --root."
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
