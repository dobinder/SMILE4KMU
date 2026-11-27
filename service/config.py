from pathlib import Path
from typing import List, Optional
import os

PROJECT_ROOT = Path(__file__).parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "ml_data.db"
DEFAULT_TEST_DB_PATH = PROJECT_ROOT / "data" / "test.db"

def get_database_url():
    db_url = os.environ.get("DATABASE_URL")
    
    if db_url:
        return db_url
    
    db_path = DEFAULT_DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{db_path}"

def get_database_path():
    db_url = get_database_url()
    
    if db_url.startswith("sqlite:///"):
        path_str = db_url.replace("sqlite:///", "")
        if path_str.startswith("./"):
            return PROJECT_ROOT / path_str[2:]
        return Path(path_str)

    raise ValueError(f"Cannot extract path from non-sqlite URL: {db_url}")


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


def get_protector_enabled() -> bool:
    """SMILE_PROTECTOR_ENABLED: load a ModelProtection extension if one is
    present. Default on (today's behavior). Shared env var name with the
    client, so an automation-driven deploy sets it once and both sides agree."""
    return _get_bool_env("SMILE_PROTECTOR_ENABLED", True)

def get_protector_name() -> Optional[str]:
    """SMILE_PROTECTOR: which discovered protector to activate, by its .name
    (default: the class name). Unset means "the only one present"; with more
    than one present it must be set, on both client and server."""
    value = os.environ.get("SMILE_PROTECTOR")
    return value.strip() or None if value else None


def get_enabled_model_checks() -> Optional[List[str]]:
    """SMILE_ENABLED_MODEL_CHECKS: comma-separated check names to keep active
    among service.checks.model_checks. Unset means all stay active."""
    return _get_list_env("SMILE_ENABLED_MODEL_CHECKS")


def get_enabled_data_checks() -> Optional[List[str]]:
    """SMILE_ENABLED_DATA_CHECKS: comma-separated check names to keep active
    among service.checks.data_checks. Unset means all stay active."""
    return _get_list_env("SMILE_ENABLED_DATA_CHECKS")