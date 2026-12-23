"""Read plaintext or SOPS-encrypted authentication token files."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from ._logging import clog

_DOTENV_SOPS_VERSION_RE = re.compile(r"^sops_version=\S+", re.MULTILINE)
_DOTENV_SOPS_META_RE = re.compile(
    r"^(?:sops_mac=ENC\[|sops_lastmodified=)", re.MULTILINE
)
_YAML_SOPS_HEADER_RE = re.compile(r"^sops:\s*$", re.MULTILINE)
_YAML_SOPS_META_RE = re.compile(
    r"^\s+(?:mac:\s*ENC\[|version:\s*\S+)", re.MULTILINE
)
_INI_SOPS_HEADER_RE = re.compile(r"^\[sops\]\s*$", re.MULTILINE)
_INI_SOPS_META_RE = re.compile(
    r"^(?:mac\s*=\s*ENC\[|version\s*=\s*\S+)", re.MULTILINE
)


def is_sops_encrypted_content(content: str) -> bool:
    """Return True if the file content carries a SOPS metadata block.

    Supports JSON/binary envelopes, dotenv, YAML, and INI SOPS formats while
    avoiding false positives on ordinary plaintext tokens.
    """
    stripped = content.lstrip()
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            sops_meta = parsed.get("sops")
            if isinstance(sops_meta, dict) and (
                "version" in sops_meta or "mac" in sops_meta
            ):
                return True

    if _DOTENV_SOPS_VERSION_RE.search(content) and _DOTENV_SOPS_META_RE.search(
        content
    ):
        return True

    if _YAML_SOPS_HEADER_RE.search(content) and _YAML_SOPS_META_RE.search(
        content
    ):
        return True

    if _INI_SOPS_HEADER_RE.search(content) and _INI_SOPS_META_RE.search(
        content
    ):
        return True

    return False


def resolve_sops_binary() -> str:
    """Resolve the sops executable name or path from environment overrides."""
    for env_name in ("SOPS_BIN", "LOCKODILE_SOPS_BIN"):
        override = os.environ.get(env_name, "").strip()
        if override:
            return override
    return "sops"


def decrypt_sops_file(token_path: Path) -> str:
    """Decrypt a SOPS-encrypted token file via ``sops --decrypt`` without a shell.

    Returns the stripped plaintext token on success, or ``""`` on failure so
    ciphertext is never forwarded as an authentication credential.
    """
    sops_bin = resolve_sops_binary()
    try:
        proc = subprocess.run(
            [sops_bin, "--decrypt", str(token_path)],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        clog(
            "WARN",
            f"Failed to invoke sops binary '{sops_bin}' to decrypt token file: {token_path}",
        )
        return ""

    if proc.returncode != 0:
        clog(
            "WARN",
            f"sops decryption failed (exit {proc.returncode}) for token file: {token_path}",
        )
        return ""

    return proc.stdout.strip()


def read_auth_token(token_path: Path) -> str:
    """Read an authentication token from a plaintext or SOPS-encrypted file.

    Returns:
        The stripped token string, or ``""`` if the file does not exist,
        cannot be read, or fails SOPS decryption.
    """
    if token_path == Path(""):
        return ""

    try:
        raw = token_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""

    if is_sops_encrypted_content(raw):
        return decrypt_sops_file(token_path)

    return raw.strip()
