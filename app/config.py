"""Paths, settings and profile loading."""
import copy
import json
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
CV_DIR = DATA_DIR / "cvs"
LOG_DIR = DATA_DIR / "logs"
WEB_DIR = ROOT / "web"
DB_PATH = DATA_DIR / "jobs.db"
PROFILE_PATH = DATA_DIR / "profile.json"
MAIL_SECRET_PATH = DATA_DIR / "mail_secret.json"
DEFAULT_SETTINGS_PATH = CONFIG_DIR / "settings.default.json"
SETTINGS_PATH = CONFIG_DIR / "settings.json"

for d in (DATA_DIR, CV_DIR, LOG_DIR):
    d.mkdir(parents=True, exist_ok=True)

_lock = threading.Lock()


def _merge(base, override):
    """Deep-merge override into a copy of base (dicts only; lists are replaced)."""
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_settings() -> dict:
    with _lock:
        defaults = json.loads(DEFAULT_SETTINGS_PATH.read_text(encoding="utf-8"))
        if SETTINGS_PATH.exists():
            user = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            return _merge(defaults, user)
        return defaults


def save_settings(settings: dict) -> None:
    with _lock:
        tmp = SETTINGS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(SETTINGS_PATH)


def reset_settings() -> None:
    with _lock:
        if SETTINGS_PATH.exists():
            SETTINGS_PATH.unlink()


def load_profile() -> dict:
    if not PROFILE_PATH.exists():
        raise FileNotFoundError(f"{PROFILE_PATH} not found: copy data/profile.example.json to data/profile.json and fill it with facts from your CV.")
    return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- Gmail app password (git-ignored, never sent to the browser)
def load_mail_secret() -> dict | None:
    if not MAIL_SECRET_PATH.exists():
        return None
    return json.loads(MAIL_SECRET_PATH.read_text(encoding="utf-8"))


def save_mail_secret(email: str, app_password: str) -> None:
    tmp = MAIL_SECRET_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps({"email": email, "app_password": app_password}), encoding="utf-8")
    tmp.replace(MAIL_SECRET_PATH)


def delete_mail_secret() -> None:
    MAIL_SECRET_PATH.unlink(missing_ok=True)
