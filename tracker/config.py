"""Settings from the environment (.env on this computer).

Off this computer the app refuses to start without a secret key, https and a way to sign in.
"""
import os
import secrets
from urllib.parse import urlparse


class ConfigError(RuntimeError):
    pass


def load_config(overrides: dict | None = None) -> dict:
    env = os.environ
    cfg = {
        "PUBLIC_URL": env.get("PUBLIC_URL", "http://localhost:8020"),
        "SECRET_KEY": env.get("SECRET_KEY", ""),
        "DATABASE_PATH": env.get("DATABASE_PATH", ""),
        "DEV_LOGIN": env.get("DEV_LOGIN", "").strip().lower() in ("1", "true", "yes", "on"),
        "LOGIN_USER": env.get("LOGIN_USER", "").strip().lower(),
        "LOGIN_PASSWORD_HASH": env.get("LOGIN_PASSWORD_HASH", "").strip(),
        "MCP_TOKEN": env.get("MCP_TOKEN", "").strip(),
        "UPDATES_PATH": env.get("UPDATES_PATH", ""),   # only where deploy/nas runs it
        "TESTING": False,
        **(overrides or {}),
    }
    cfg["PUBLIC_URL"] = cfg["PUBLIC_URL"].rstrip("/")
    cfg["HTTPS"] = cfg["PUBLIC_URL"].startswith("https://")
    local = urlparse(cfg["PUBLIC_URL"]).hostname in ("localhost", "127.0.0.1")

    if cfg["MCP_TOKEN"] and len(cfg["MCP_TOKEN"]) < 32:
        raise ConfigError("MCP_TOKEN must be at least 32 characters.")
    if local:
        cfg["SECRET_KEY"] = cfg["SECRET_KEY"] or secrets.token_hex(32)   # sessions end at restart
        return cfg
    if cfg["DEV_LOGIN"]:
        raise ConfigError("DEV_LOGIN only works when PUBLIC_URL is localhost. Turn it off.")
    if len(cfg["SECRET_KEY"]) < 32:
        raise ConfigError("Set SECRET_KEY (at least 32 characters) before running on a server.")
    if not cfg["HTTPS"]:
        raise ConfigError("PUBLIC_URL must start with https:// on a server.")
    if not (cfg["LOGIN_USER"] and cfg["LOGIN_PASSWORD_HASH"].startswith("scrypt:")):
        raise ConfigError("Set LOGIN_USER and LOGIN_PASSWORD_HASH (tracker/passwords.py makes the hash).")
    return cfg
