"""OWUI_* settings of agents-openwebui-connector."""

import ipaddress
from urllib.parse import urlsplit

from agents_common.settings import BaseServiceSettings, CsvList, SettingsError
from agents_common.settings import load_settings as _load
from pydantic import Field, SecretStr, ValidationInfo, field_validator, model_validator
from pydantic_settings import SettingsConfigDict

__all__ = ["Settings", "SettingsError", "load_settings"]

URL_FIELDS = ("webui_url", "webui_public_url", "app_url", "artifacts_base_url")
SECRET_FIELDS = ("relay_token", "bot_token", "app_api_key", "signing_key")


class Settings(BaseServiceSettings):
    """One validated environment for every command (migrate, serve)."""

    model_config = SettingsConfigDict(env_prefix="OWUI_", extra="ignore")

    allowed_cidrs: CsvList = ["127.0.0.1/32"]
    service_port: int = Field(8002, ge=1, le=65535)
    app_port: int = Field(8004, ge=1, le=65535)
    artifacts_port: int = Field(8005, ge=1, le=65535)
    relay_token: SecretStr = Field(repr=False)

    # Open WebUI: internal base URL for REST, public base URL for the links users open.
    webui_url: str
    webui_public_url: str
    bot_token: SecretStr = Field(repr=False)  # sk- key of the bot service user (REST)
    admin_token: SecretStr = Field(SecretStr(""), repr=False)  # registration only; empty skips it
    # The App: where Open WebUI dials us, the shared secret it presents, our Ed25519 key (PEM).
    app_url: str
    app_api_key: SecretStr = Field(repr=False)
    signing_key: SecretStr = Field(repr=False)
    app_slug: str = Field("agents", pattern=r"^[a-z][a-z0-9-]{0,39}$")
    app_name: str = "Agents"

    artifacts_base_url: str
    max_bundle_bytes: int = Field(8 * 1024 * 1024, ge=1024)
    max_request_bytes: int = Field(25 * 1024 * 1024, ge=1024)  # artifact/attach request body cap
    # Hosts that must never equal the artifacts host (cookies of those origins must stay out of
    # reach of bundle scripts), on top of the Open WebUI hosts; e.g. the shared lab host.
    shared_hosts: CsvList = []
    poll_seconds: float = Field(15.0, gt=0)

    @field_validator(*URL_FIELDS)
    @classmethod
    def _url(cls, value: str, info: ValidationInfo) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError(f"OWUI_{str(info.field_name).upper()}::not an absolute http(s) URL")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _artifacts_origin_is_separate(self) -> "Settings":
        host = (urlsplit(self.artifacts_base_url).hostname or "").lower()
        clashes = [
            (name, other)
            for name, other in (
                ("OWUI_WEBUI_URL", urlsplit(self.webui_url).hostname),
                ("OWUI_WEBUI_PUBLIC_URL", urlsplit(self.webui_public_url).hostname),
                *(("OWUI_SHARED_HOSTS", h) for h in self.shared_hosts),
            )
            if (other or "").lower() == host
        ]
        if clashes:
            raise ValueError(
                f"OWUI_ARTIFACTS_BASE_URL::host {host!r} must differ from {clashes[0][0]}: "
                "bundle scripts must not share an origin with Open WebUI or the lab host"
            )
        return self

    @field_validator(*SECRET_FIELDS)
    @classmethod
    def _required(cls, value: SecretStr, info: ValidationInfo) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError(f"OWUI_{str(info.field_name).upper()}::required")
        return value

    @field_validator("allowed_cidrs")
    @classmethod
    def _cidrs(cls, value: list[str], info: ValidationInfo) -> list[str]:
        for item in value:
            try:
                ipaddress.ip_network(item, strict=False)
            except ValueError:
                raise ValueError(f"OWUI_ALLOWED_CIDRS::not a CIDR: {item!r}") from None
        return value

    def api_networks(self) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
        return [ipaddress.ip_network(c, strict=False) for c in self.allowed_cidrs]


def load_settings() -> Settings:
    """Load Settings from the environment or raise SettingsError naming every bad variable."""
    return _load(Settings)
