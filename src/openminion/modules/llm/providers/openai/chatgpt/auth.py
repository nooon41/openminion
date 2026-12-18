"""OAuth registration, verified identities, model discovery, renewal and logout."""

from __future__ import annotations

import hmac
from urllib.parse import urlparse
import time
from pathlib import Path
from typing import Any, Callable

import httpx
import jwt

from openminion.modules.llm.errors import ErrorCode, LLMCtlError
from .constants import (
    API_URL,
    DISCOVERY_URL,
    DYNAMIC_CLIENT,
    ISSUER,
    REFRESH_LEEWAY_SECONDS,
    REQUIRED_SCOPES,
    TOKEN_URL,
)
from .storage import AccountStorage


def request_json(method: str, url: str, **kwargs: Any) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=30, follow_redirects=False) as client:
            response = client.request(method, url, **kwargs)
        if not 200 <= response.status_code < 300:
            code: ErrorCode = (
                "RATE_LIMITED"
                if response.status_code == 429
                else ("PROVIDER_ERROR" if response.status_code >= 500 else "AUTH_ERROR")
            )
            raise LLMCtlError(
                code,
                f"ChatGPT request failed (HTTP {response.status_code}). Reconnect if access was revoked.",
            )
        result = response.json() if response.content else {}
    except httpx.TimeoutException as exc:
        raise LLMCtlError("TIMEOUT", "ChatGPT connection timed out.") from exc
    except (httpx.RequestError, ValueError) as exc:
        raise LLMCtlError(
            "AUTH_ERROR", "ChatGPT connection failed; no credentials were changed."
        ) from exc
    if not isinstance(result, dict):
        raise LLMCtlError("AUTH_ERROR", "Unexpected ChatGPT response.")
    return result


def validate_identity(token: str, client_id: str, nonce: str | None) -> dict[str, Any]:
    discovery = request_json("GET", DISCOVERY_URL)
    jwks_uri = str(discovery.get("jwks_uri", ""))
    if (
        discovery.get("issuer") != ISSUER
        or urlparse(jwks_uri).scheme != "https"
        or urlparse(jwks_uri).netloc != "auth.openai.com"
    ):
        raise LLMCtlError(
            "AUTH_ERROR", "Unexpected OpenAI identity issuer or key endpoint."
        )
    try:
        header = jwt.get_unverified_header(token)
        keys = jwt.PyJWKSet.from_dict(request_json("GET", jwks_uri))
        key = keys[header.get("kid", "")]
        claims = jwt.decode(
            token,
            key.key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=ISSUER,
            options={"require": ["exp", "sub", "iss", "aud"]},
            leeway=15,
        )
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise LLMCtlError(
            "AUTH_ERROR", "ChatGPT identity verification failed."
        ) from exc
    if nonce is not None and not hmac.compare_digest(
        str(claims.get("nonce", "")), nonce
    ):
        raise LLMCtlError("AUTH_ERROR", "ChatGPT sign-in nonce does not match.")
    return dict(claims)


def token_record(tokens: dict[str, Any], previous: dict[str, Any]) -> dict[str, Any]:
    scopes = str(tokens.get("scope", " ".join(previous.get("scopes", [])))).split()
    if not REQUIRED_SCOPES.issubset(scopes):
        raise LLMCtlError(
            "AUTH_ERROR",
            "ChatGPT plan usage was not authorized. Reconnect and enable plan usage.",
        )
    if (
        not tokens.get("access_token")
        or str(tokens.get("token_type", "")).lower() != "bearer"
    ):
        raise LLMCtlError("AUTH_ERROR", "ChatGPT did not return a bearer access token.")
    try:
        lifetime = int(tokens["expires_in"])
    except (KeyError, TypeError, ValueError) as exc:
        raise LLMCtlError(
            "AUTH_ERROR", "ChatGPT token expiry is missing or invalid."
        ) from exc
    if lifetime <= 0:
        raise LLMCtlError("AUTH_ERROR", "ChatGPT returned an expired token.")
    return {
        **previous,
        "access_token": tokens["access_token"],
        "scopes": scopes,
        "refresh_token": tokens.get("refresh_token", previous.get("refresh_token", "")),
        "id_token": tokens.get("id_token", previous.get("id_token", "")),
        "expires_at": time.time() + lifetime,
    }


class ChatGPTAccounts:
    def __init__(self, path: Path) -> None:
        self.storage = AccountStorage(path)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> ChatGPTAccounts:
        path = str(config.get("chatgpt_auth_file", ""))
        if not path:
            raise LLMCtlError(
                "AUTH_ERROR", "Run openminion-chatgpt setup before using ChatGPT."
            )
        return cls(Path(path))

    def selected(self, account: str = "") -> dict[str, Any]:
        with self.storage.lock:
            state = self.storage.read()
            selected = state["accounts"].get(account or state["active"])
            if not selected:
                raise LLMCtlError(
                    "AUTH_ERROR",
                    "No ChatGPT account selected. Run openminion-chatgpt setup.",
                )
            return dict(selected)

    def access_token(self, account: str = "") -> str:
        with self.storage.lock:
            state = self.storage.read()
            key = account or state["active"]
            saved = state["accounts"].get(key)
            if not saved or not saved.get("access_token"):
                raise LLMCtlError(
                    "AUTH_ERROR", "ChatGPT is signed out. Run openminion-chatgpt login."
                )
            if not REQUIRED_SCOPES.issubset(saved.get("scopes", [])):
                raise LLMCtlError(
                    "AUTH_ERROR", "This account has not authorized ChatGPT plan usage."
                )
            if saved["expires_at"] > time.time() + REFRESH_LEEWAY_SECONDS:
                return str(saved["access_token"])
            if not saved.get("refresh_token"):
                raise LLMCtlError(
                    "AUTH_ERROR", "ChatGPT session expired. Sign in again."
                )
            tokens = request_json(
                "POST",
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "client_id": saved["client_id"],
                    "refresh_token": saved["refresh_token"],
                    "resource": API_URL,
                },
            )
            if tokens.get("id_token"):
                claims = validate_identity(tokens["id_token"], saved["client_id"], None)
                if claims["sub"] != saved["subject"]:
                    raise LLMCtlError(
                        "AUTH_ERROR",
                        "Renewed ChatGPT identity does not match the saved account.",
                    )
            updated = token_record(tokens, saved)
            state["accounts"][key] = updated
            self.storage.write(state)
            return str(updated["access_token"])

    def models(self, account: str = "") -> list[dict[str, str]]:
        result = request_json(
            "GET",
            f"{API_URL}/models",
            headers={"Authorization": "Bearer " + self.access_token(account)},
        )
        models = result.get("models")
        if not isinstance(models, list):
            raise LLMCtlError(
                "PROVIDER_ERROR", "ChatGPT model catalog has an unexpected format."
            )
        return [
            {
                "slug": str(item["slug"]),
                "display_name": str(item.get("display_name") or item["slug"]),
            }
            for item in models
            if isinstance(item, dict)
            and item.get("visibility") == "list"
            and item.get("slug")
        ]

    def select(self, account: str) -> None:
        with self.storage.lock:
            state = self.storage.read()
            if account not in state["accounts"]:
                raise LLMCtlError("INVALID_ARGUMENT", "Unknown ChatGPT account ID.")
            state["active"] = account
            self.storage.write(state)

    def login(
        self,
        *,
        account: str = "",
        new: bool = False,
        timeout: int = 300,
        announce: Callable[[str], None] = print,
        open_browser: bool = True,
    ) -> str:
        with self.storage.lock:
            state = self.storage.read()
            self.storage.write(state)
            previous = (
                {}
                if new
                else dict(state["accounts"].get(account or state["active"], {}))
            )
        from .oauth import authorize

        result, verifier, nonce, redirect = authorize(
            previous, state["host_id"], timeout, announce, open_browser
        )
        if not result:
            raise LLMCtlError("TIMEOUT", "ChatGPT sign-in timed out; run login again.")
        if result.get("error"):
            raise LLMCtlError(
                "AUTH_ERROR", "ChatGPT sign-in was declined or cancelled."
            )
        client_id = result.get("client_id", previous.get("client_id", ""))
        if (
            not client_id
            or client_id == DYNAMIC_CLIENT
            or (previous and client_id != previous["client_id"])
        ):
            raise LLMCtlError(
                "AUTH_ERROR", "ChatGPT registration returned an unexpected client ID."
            )
        if not result.get("code"):
            raise LLMCtlError(
                "AUTH_ERROR", "ChatGPT sign-in did not return an authorization code."
            )
        tokens = request_json(
            "POST",
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "code": result["code"],
                "code_verifier": verifier,
                "redirect_uri": redirect,
                "resource": API_URL,
            },
        )
        claims = validate_identity(str(tokens.get("id_token", "")), client_id, nonce)
        if previous and claims["sub"] != previous["subject"]:
            raise LLMCtlError(
                "AUTH_ERROR",
                "Signed-in identity differs from the selected ChatGPT account.",
            )
        saved = token_record(
            tokens,
            {
                "client_id": client_id,
                "subject": claims["sub"],
                "email": claims.get("email", ""),
                "issuer": ISSUER,
            },
        )
        with self.storage.lock:
            state = self.storage.read()
            state["accounts"][client_id] = saved
            state["active"] = client_id
            self.storage.write(state)
        return str(client_id)

    def logout(self, account: str = "") -> bool:
        with self.storage.lock:
            state = self.storage.read()
            key = account or state["active"]
            saved = state["accounts"].get(key)
            if not saved:
                raise LLMCtlError("AUTH_ERROR", "No ChatGPT account selected.")
            revoked = not bool(saved.get("refresh_token"))
            if saved.get("refresh_token"):
                try:
                    discovery = request_json("GET", DISCOVERY_URL)
                    url = str(discovery.get("revocation_endpoint", ""))
                    if (
                        urlparse(url).scheme != "https"
                        or urlparse(url).netloc != "auth.openai.com"
                    ):
                        raise LLMCtlError(
                            "AUTH_ERROR", "Unexpected revocation endpoint."
                        )
                    request_json(
                        "POST",
                        url,
                        data={
                            "token": saved["refresh_token"],
                            "token_type_hint": "refresh_token",
                            "client_id": saved["client_id"],
                        },
                    )
                    revoked = True
                except LLMCtlError:
                    revoked = False
            state["accounts"][key] = {
                k: v
                for k, v in saved.items()
                if k
                not in {
                    "access_token",
                    "refresh_token",
                    "id_token",
                    "expires_at",
                    "scopes",
                }
            }
            self.storage.write(state)
            return revoked
