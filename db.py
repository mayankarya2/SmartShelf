"""Data layer. One small wrapper that runs the same SQL on SQLite and MySQL.

Rules that keep the SQL portable:
  * placeholders are written as ?  (converted to %s for MySQL)
  * dates and times are stored as ISO text ("2026-11-23", "2026-11-23 14:05:00")
  * no engine-specific functions; date maths is done in Python
"""
import sqlite3
from contextlib import contextmanager
from flask import g, current_app


# ----------------------------------------------------------------------------- connection
def _connect():
    cfg = current_app.config
    if cfg["DB_BACKEND"] == "mysql":
        import pymysql
        import pymysql.cursors
        return pymysql.connect(cursorclass=pymysql.cursors.DictCursor, charset="utf8mb4",
                               autocommit=False, **cfg["MYSQL"])
    conn = sqlite3.connect(cfg["SQLITE_PATH"], timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    if "db" not in g:
        g.db = _connect()
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def _sql(sql):
    return sql.replace("?", "%s") if current_app.config["DB_BACKEND"] == "mysql" else sql


# ----------------------------------------------------------------------------- helpers
def query(sql, params=()):
    """Return all rows as a list of dicts."""
    cur = get_db().cursor()
    cur.execute(_sql(sql), params)
    rows = cur.fetchall()
    cur.close()
    return [dict(r) for r in rows]


def one(sql, params=()):
    rows = query(sql, params)
    return rows[0] if rows else None


def scalar(sql, params=(), default=0):
    row = one(sql, params)
    if not row:
        return default
    value = next(iter(row.values()))
    return default if value is None else value


def execute(sql, params=()):
    """Run a write statement. Returns (rows_changed, last_insert_id). Does not commit."""
    cur = get_db().cursor()
    cur.execute(_sql(sql), params)
    result = (cur.rowcount, cur.lastrowid)
    cur.close()
    return result


def commit():
    get_db().commit()


@contextmanager
def transaction():
    """Everything inside succeeds together or is rolled back together."""
    conn = get_db()
    try:
        yield
        conn.commit()
    except Exception:
        conn.rollback()
        raise


# ----------------------------------------------------------------------------- schema
SCHEMA = [
    """CREATE TABLE users (
        id {PK},
        username VARCHAR(40) NOT NULL UNIQUE,
        password_hash VARCHAR(255) NOT NULL,
        role VARCHAR(12) NOT NULL DEFAULT 'member',
        is_active INTEGER NOT NULL DEFAULT 1,
        created_at VARCHAR(19) NOT NULL
    ){ENGINE}""",
    """CREATE TABLE categories (
        id {PK},
        name VARCHAR(60) NOT NULL UNIQUE,
        prefix VARCHAR(4) NOT NULL,
        color VARCHAR(9) NOT NULL DEFAULT '#5B3DF5'
    ){ENGINE}""",
    """CREATE TABLE members (
        id {PK},
        user_id INTEGER NOT NULL UNIQUE,
        full_name VARCHAR(100) NOT NULL,
        email VARCHAR(120) UNIQUE,
        phone VARCHAR(20),
        enrollment_no VARCHAR(30) UNIQUE,
        department VARCHAR(80) DEFAULT '',
        year_of_study VARCHAR(20) DEFAULT '',
        interests VARCHAR(200) NOT NULL DEFAULT '',
        monthly_goal INTEGER NOT NULL DEFAULT 2,
        join_date VARCHAR(10) NOT NULL,
        status VARCHAR(12) NOT NULL DEFAULT 'active',
        FOREIGN KEY (user_id) REFERENCES users(id)
    ){ENGINE}""",
    """CREATE TABLE books (
        id {PK},
        isbn VARCHAR(13) NOT NULL UNIQUE,
        title VARCHAR(200) NOT NULL,
        author VARCHAR(150) NOT NULL,
        publisher VARCHAR(120) DEFAULT '',
        pub_year INTEGER,
        language VARCHAR(30) DEFAULT 'English',
        pages INTEGER,
        description TEXT,
        category_id INTEGER NOT NULL,
        total_copies INTEGER NOT NULL DEFAULT 1,
        available_copies INTEGER NOT NULL DEFAULT 1,
        shelf_location VARCHAR(20) DEFAULT '',
        cover_url VARCHAR(400) DEFAULT '',
        added_on VARCHAR(19) NOT NULL,
        CHECK (total_copies >= 0),
        CHECK (available_copies >= 0 AND available_copies <= total_copies),
        FOREIGN KEY (category_id) REFERENCES categories(id)
    ){ENGINE}""",
    """CREATE TABLE issues (
        id {PK},
        book_id INTEGER NOT NULL,
        member_id INTEGER NOT NULL,
        status VARCHAR(12) NOT NULL,
        requested_at VARCHAR(19),
        pickup_code VARCHAR(12),
        hold_until VARCHAR(19),
        issue_date VARCHAR(10),
        due_date VARCHAR(10),
        return_date VARCHAR(10),
        renew_count INTEGER NOT NULL DEFAULT 0,
        reminded INTEGER NOT NULL DEFAULT 0,
        issued_by INTEGER,
        created_at VARCHAR(19) NOT NULL,
        FOREIGN KEY (book_id) REFERENCES books(id),
        FOREIGN KEY (member_id) REFERENCES members(id)
    ){ENGINE}""",
    """CREATE TABLE fines (
        id {PK},
        issue_id INTEGER NOT NULL UNIQUE,
        member_id INTEGER NOT NULL,
        amount INTEGER NOT NULL,
        paid INTEGER NOT NULL DEFAULT 0,
        waived INTEGER NOT NULL DEFAULT 0,
        created_at VARCHAR(19) NOT NULL,
        paid_on VARCHAR(19),
        FOREIGN KEY (issue_id) REFERENCES issues(id),
        FOREIGN KEY (member_id) REFERENCES members(id)
    ){ENGINE}""",
    """CREATE TABLE reservations (
        id {PK},
        book_id INTEGER NOT NULL,
        member_id INTEGER NOT NULL,
        status VARCHAR(12) NOT NULL DEFAULT 'waiting',
        created_at VARCHAR(19) NOT NULL,
        FOREIGN KEY (book_id) REFERENCES books(id),
        FOREIGN KEY (member_id) REFERENCES members(id)
    ){ENGINE}""",
    """CREATE TABLE wishlist (
        member_id INTEGER NOT NULL,
        book_id INTEGER NOT NULL,
        created_at VARCHAR(19) NOT NULL,
        PRIMARY KEY (member_id, book_id),
        FOREIGN KEY (member_id) REFERENCES members(id),
        FOREIGN KEY (book_id) REFERENCES books(id)
    ){ENGINE}""",
    """CREATE TABLE reviews (
        id {PK},
        book_id INTEGER NOT NULL,
        member_id INTEGER NOT NULL,
        rating INTEGER NOT NULL,
        body VARCHAR(1000) DEFAULT '',
        created_at VARCHAR(19) NOT NULL,
        CHECK (rating >= 1 AND rating <= 5),
        UNIQUE (book_id, member_id),
        FOREIGN KEY (book_id) REFERENCES books(id),
        FOREIGN KEY (member_id) REFERENCES members(id)
    ){ENGINE}""",
    """CREATE TABLE notifications (
        id {PK},
        user_id INTEGER NOT NULL,
        kind VARCHAR(20) NOT NULL DEFAULT 'info',
        title VARCHAR(150) NOT NULL,
        body VARCHAR(400) DEFAULT '',
        link VARCHAR(200) DEFAULT '',
        is_read INTEGER NOT NULL DEFAULT 0,
        created_at VARCHAR(19) NOT NULL,
        FOREIGN KEY (user_id) REFERENCES users(id)
    ){ENGINE}""",
    """CREATE TABLE announcements (
        id {PK},
        title VARCHAR(150) NOT NULL,
        body VARCHAR(1000) NOT NULL,
        created_by INTEGER,
        created_at VARCHAR(19) NOT NULL,
        is_active INTEGER NOT NULL DEFAULT 1
    ){ENGINE}""",
    """CREATE TABLE suggestions (
        id {PK},
        member_id INTEGER NOT NULL,
        title VARCHAR(200) NOT NULL,
        author VARCHAR(150) DEFAULT '',
        reason VARCHAR(500) DEFAULT '',
        status VARCHAR(12) NOT NULL DEFAULT 'pending',
        created_at VARCHAR(19) NOT NULL,
        FOREIGN KEY (member_id) REFERENCES members(id)
    ){ENGINE}""",
    """CREATE TABLE login_attempts (
        id {PK},
        username VARCHAR(40) NOT NULL,
        ip VARCHAR(45) NOT NULL,
        attempted_at VARCHAR(19) NOT NULL
    ){ENGINE}""",
    """CREATE TABLE audit_log (
        id {PK},
        user_id INTEGER,
        action VARCHAR(40) NOT NULL,
        detail VARCHAR(300) DEFAULT '',
        created_at VARCHAR(19) NOT NULL
    ){ENGINE}""",
    """CREATE TABLE settings (
        skey VARCHAR(40) PRIMARY KEY,
        svalue VARCHAR(200) NOT NULL
    ){ENGINE}""",
    # ---- indexes (these are what keep search and dashboards fast as data grows) ----
    "CREATE INDEX idx_books_title ON books (title)",
    "CREATE INDEX idx_books_author ON books (author)",
    "CREATE INDEX idx_books_category ON books (category_id)",
    "CREATE INDEX idx_issues_member_status ON issues (member_id, status)",
    "CREATE INDEX idx_issues_book_status ON issues (book_id, status)",
    "CREATE INDEX idx_issues_status_due ON issues (status, due_date)",
    "CREATE INDEX idx_issues_issue_date ON issues (issue_date)",
    "CREATE UNIQUE INDEX uq_issues_pickup ON issues (pickup_code)",
    "CREATE INDEX idx_fines_member_paid ON fines (member_id, paid)",
    "CREATE INDEX idx_resv_book_status ON reservations (book_id, status)",
    "CREATE INDEX idx_resv_member_status ON reservations (member_id, status)",
    "CREATE INDEX idx_notif_user_read ON notifications (user_id, is_read)",
    "CREATE INDEX idx_reviews_book ON reviews (book_id)",
    "CREATE INDEX idx_attempts ON login_attempts (username, ip, attempted_at)",
    "CREATE INDEX idx_audit_created ON audit_log (created_at)",
]


def schema_statements(backend):
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT" if backend == "sqlite" else "INT PRIMARY KEY AUTO_INCREMENT"
    engine = "" if backend == "sqlite" else " ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
    return [s.replace("{PK}", pk).replace("{ENGINE}", engine) for s in SCHEMA]


def _table_exists(name):
    if current_app.config["DB_BACKEND"] == "mysql":
        return bool(query("SHOW TABLES LIKE 'users'"))
    return bool(query("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)))


def init_db(force=False):
    """Create all tables on first start. Safe to call every time the app boots."""
    if _table_exists("users") and not force:
        return False
    cur = get_db().cursor()
    for stmt in schema_statements(current_app.config["DB_BACKEND"]):
        cur.execute(stmt)
    cur.close()
    commit()
    return True
