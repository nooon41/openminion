"""Atomic private account storage and cross-process refresh serialization."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any
from uuid import uuid4

from filelock import FileLock

from openminion.modules.llm.errors import LLMCtlError


def write_private_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise LLMCtlError(
            "AUTH_ERROR", "Refusing to replace a symlink credential file."
        )
    fd, temporary = tempfile.mkstemp(prefix=".chatgpt-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class AccountStorage:
    def __init__(self, path: Path) -> None:
        self.path = path.expanduser().absolute()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = FileLock(str(self.path) + ".lock", timeout=35, mode=0o600)

    def read(self) -> dict[str, Any]:
        if self.path.is_symlink():
            raise LLMCtlError("AUTH_ERROR", "Credential file must not be a symlink.")
        if not self.path.exists():
            return {
                "version": 1,
                "host_id": "urn:uuid:" + str(uuid4()),
                "active": "",
                "accounts": {},
            }
        if os.name == "posix" and self.path.stat().st_mode & 0o077:
            raise LLMCtlError(
                "AUTH_ERROR",
                "Credential file must have owner-only permissions (chmod 600).",
            )
        try:
            result = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise LLMCtlError(
                "AUTH_ERROR",
                "Cannot read ChatGPT accounts; restore the file or reconnect.",
            ) from exc
        if (
            not isinstance(result, dict)
            or result.get("version") != 1
            or not isinstance(result.get("accounts"), dict)
        ):
            raise LLMCtlError("AUTH_ERROR", "Unsupported ChatGPT account file.")
        return result

    def write(self, value: dict[str, Any]) -> None:
        write_private_json(self.path, value)
