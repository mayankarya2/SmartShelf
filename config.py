"""SmartShelf configuration. Every value can be overridden with an environment variable,
so the same code runs on your laptop, PythonAnywhere or Render without edits."""
import os
from datetime import timedelta

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


def _flag(name, default="0"):
    return os.environ.get(name, default) == "1"


class Config:
    APP_NAME = "SmartShelf"
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-change-me")

    # ---- Database: one-line switch between SQLite (default) and MySQL ----------
    DB_BACKEND = os.environ.get("DB_BACKEND", "sqlite")          # "sqlite" or "mysql"
    SQLITE_PATH = os.environ.get("SQLITE_PATH", os.path.join(BASE_DIR, "smartshelf.db"))
    MYSQL = {
        "host": os.environ.get("MYSQL_HOST", "localhost"),
        "port": int(os.environ.get("MYSQL_PORT", "3306")),
        "user": os.environ.get("MYSQL_USER", "root"),
        "password": os.environ.get("MYSQL_PASSWORD", ""),
        "database": os.environ.get("MYSQL_DATABASE", "smartshelf"),
    }

    # ---- Sessions and security --------------------------------------------------
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _flag("SESSION_COOKIE_SECURE")      # set to 1 when served over HTTPS
    PERMANENT_SESSION_LIFETIME = timedelta(hours=8)
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024                         # 2 MB request limit
    TZ_OFFSET_MIN = int(os.environ.get("TZ_OFFSET_MIN", "330"))  # India Standard Time

    # ---- Demo / deployment helpers -----------------------------------------------
    AUTO_SEED = _flag("AUTO_SEED", "1")             # fill an empty database with demo data
    SHOW_DEMO_LOGINS = _flag("SHOW_DEMO_LOGINS", "1")  # show demo accounts on the login page
    BEHIND_PROXY = _flag("BEHIND_PROXY")            # set 1 on hosts that sit behind a reverse proxy
    HOUSEKEEPING_SECONDS = 60                       # how often overdue/expiry jobs run

    # ---- Library rules (editable later from Admin > Settings) -------------------
    DEFAULT_SETTINGS = {
        "library_name": "SmartShelf Central Library",
        "loan_days": "14",
        "max_loans": "3",
        "fine_per_day": "2",
        "max_renewals": "2",
        "renew_days": "7",
        "hold_hours": "48",
        "default_goal": "2",
        "low_stock": "1",
    }
