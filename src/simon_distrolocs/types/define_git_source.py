"""Define GitSource dataclass."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from ..read_auth_token import read_auth_token

if TYPE_CHECKING:
    from .define_auth_type import AuthType


@dataclass
class GitSource:
    """Configuration for a git source (GitHub, Forgejo, GitLab).

    Attributes:
        name: Human-readable name for this source.
        list_repos_url: API URL to list repositories.
        auth_type: How to authenticate with this source.
        auth_token: Path to a file containing the authentication token.
        cloning_destination: Directory where cloned repos will be placed.
        enabled: Whether this source is active.
        ssl_verify: Whether to verify SSL certificates.
        exclude_repos: List of repo names to skip.
        excluded_on_hosts: Tuple of hostnames where this source should NOT be used.
        limit_to_recent_repos: If > 0, only clone this many most recently updated repos.
    """

    name: str
    list_repos_url: str
    auth_type: "AuthType"
    auth_token_path: Path
    cloning_destination: Path
    enabled: bool = True
    ssl_verify: bool = True
    exclude_repos: tuple[str, ...] = field(default_factory=tuple)
    excluded_on_hosts: tuple[str, ...] = field(default_factory=tuple)
    limit_to_recent_repos: int = 0

    def get_auth_token(self) -> str:
        """Read the authentication token from the token file.

        Transparently decrypts SOPS-encrypted token files via ``sops --decrypt``.

        Returns:
            The token string, or empty string if the file doesn't exist,
            cannot be read, or fails SOPS decryption.
        """
        return read_auth_token(self.auth_token_path)
