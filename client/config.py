import os
from pathlib import Path
from typing import List, Optional


def _get_bool_env(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("true", "1", "yes")


def _get_list_env(name: str) -> Optional[List[str]]:
    value = os.environ.get(name)
    if value is None:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


def get_model_cache_enabled() -> bool:
    """SMILE_MODEL_CACHE: cache ModelAPI.get() results in memory. Default off."""
    return _get_bool_env("SMILE_MODEL_CACHE", False)


def get_protector_enabled() -> bool:
    """SMILE_PROTECTOR_ENABLED: load a ModelProtection extension if one is
    present. Default on (today's behavior)."""
    return _get_bool_env("SMILE_PROTECTOR_ENABLED", True)

def get_protector_name() -> Optional[str]:
    """SMILE_PROTECTOR: which discovered protector to activate, by its .name
    (default: the class name). Unset means "the only one present"; with more
    than one present it must be set, on both client and server."""
    value = os.environ.get("SMILE_PROTECTOR")
    return value.strip() or None if value else None


def get_enabled_client_checks() -> Optional[List[str]]:
    """SMILE_ENABLED_CLIENT_CHECKS: comma-separated check names to keep
    active. Unset means every discovered check stays active (today's
    behavior)."""
    return _get_list_env("SMILE_ENABLED_CLIENT_CHECKS")


def get_decrypt_once_enabled() -> bool:
    """SMILE_DECRYPT_ONCE: ask the protector to keep a decrypted model in
    memory after first use instead of re-decrypting/wiping on every call.
    Default off (today's behavior)."""
    return _get_bool_env("SMILE_DECRYPT_ONCE", False)


def get_model_disk_cache_enabled() -> bool:
    """SMILE_MODEL_DISK_CACHE: persist fetched models to disk and prefer the
    persisted copy over the network when present, enabling offline use.
    Default off."""
    return _get_bool_env("SMILE_MODEL_DISK_CACHE", False)


def get_model_disk_cache_dir() -> Path:
    """SMILE_MODEL_DISK_CACHE_DIR: directory to persist models in.
    Default ~/.smile/model_cache."""
    value = os.environ.get("SMILE_MODEL_DISK_CACHE_DIR")
    return Path(value) if value else Path.home() / ".smile" / "model_cache"
