"""Application-local proxy configuration. Only non-secret fields go into settings."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from ipaddress import IPv6Address
from urllib.parse import quote


def _password_store():
    # Select a native store explicitly. Third-party keyring plugins may use plaintext.
    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring

        return WinVaultKeyring()
    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
    else:
        from keyring.backends.SecretService import Keyring
    return Keyring()


@dataclass(frozen=True)
class Proxy:
    protocol: str = "system"
    host: str = ""
    port: int = 0
    username: str = ""
    has_password: bool = False

    def endpoint(self) -> str:
        if self.protocol not in ("http", "https", "socks5h"):
            raise ValueError("Choose a proxy type.")
        if not 1 <= self.port <= 65535:
            raise ValueError("Enter a port between 1 and 65535.")
        try:
            if ":" in self.host:
                if "%" in self.host:
                    raise ValueError
                address = self.host
                if address.startswith("[") and address.endswith("]"):
                    address = address[1:-1]
                host = f"[{IPv6Address(address)}]"
            else:
                host = self.host.encode("idna").decode("ascii").lower()
                if not re.fullmatch(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*\.?", host):
                    raise ValueError
        except ValueError:
            raise ValueError("Enter just the server name or IP address.") from None
        return f"{host}:{self.port}"

    @property
    def service(self) -> str:
        return f"ia-gui proxy {self.protocol}://{self.endpoint()}"

    def password(self) -> str:
        if not self.has_password:
            return ""
        try:
            password = _password_store().get_password(self.service, self.username)
        except Exception:
            raise ValueError("Could not unlock the system password store.") from None
        if not password:
            raise ValueError("The saved proxy password is missing. Enter it again.")
        return password

    def url(self, password: str) -> str | None:
        if self.protocol == "system":
            return None
        endpoint = self.endpoint()
        if password and not self.username:
            raise ValueError("Enter a username for the proxy password.")
        if self.has_password and not password:
            raise ValueError("Enter the proxy password.")
        auth = ""
        if self.username:
            if self.protocol == "socks5h":
                if not password or max(len(self.username.encode()), len(password.encode())) > 255:
                    raise ValueError("SOCKS5 requires both credentials, each at most 255 bytes.")
            elif ":" in self.username or not (self.username + password).isprintable():
                raise ValueError("Check the proxy credentials. Usernames cannot contain a colon.")
            elif not all(ord(char) <= 255 for char in self.username + password):
                raise ValueError("HTTP proxy credentials must use Latin-1 characters.")
            auth = f"{quote(self.username, safe='')}:{quote(password, safe='')}@"
        return f"{self.protocol}://{auth}{endpoint}"

    def save_password(self, password: str) -> None:
        try:
            store = _password_store()
            if password:
                store.set_password(self.service, self.username, password)
            elif store.get_password(self.service, self.username) is not None:
                store.delete_password(self.service, self.username)
        except Exception:
            raise ValueError("Could not update the system password store.") from None
