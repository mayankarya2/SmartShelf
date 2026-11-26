"""Inventory analytics. All figures come from SQL aggregates (COUNT, SUM, GROUP BY)."""
import math
from datetime import timedelta

from db import query, scalar
from services import COUNTED, decorate_loan, setting_int
from utils import to_date, today, today_str


def kpis():
    titles = scalar("SELECT COUNT(*) FROM books")
    copies = scalar("SELECT COALESCE(SUM(total_copies),0) FROM books")
    shelf = scalar("SELECT COALESCE(SUM(available_copies),0) FROM books")
    return {
        "titles": titles, "copies": copies, "on_shelf": shelf,
        "loans_out": scalar("SELECT COUNT(*) FROM issues WHERE status IN ('issued','overdue')"),
        "overdue": scalar("SELECT COUNT(*) FROM issues WHERE status='overdue'"),
        "pending": scalar("SELECT COUNT(*) FROM issues WHERE status='requested'"),
        "unpaid": scalar("SELECT COALESCE(SUM(amount),0) FROM fines WHERE paid=0 AND waived=0"),
        "collected": scalar("SELECT COALESCE(SUM(amount),0) FROM fines WHERE paid=1"),
        "members": scalar("SELECT COUNT(*) FROM members WHERE status='active'"),
        "loans_total": scalar(f"SELECT COUNT(*) FROM issues WHERE status IN {COUNTED}"),
        "waitlist": scalar("SELECT COUNT(*) FROM reservations WHERE status IN ('waiting','notified')"),
        "utilisation": round((copies - shelf) / copies * 100, 1) if copies else 0,
    }


def month_keys(n):
    d, keys = today().replace(day=1), []
    for _ in range(n):
        keys.append(d.strftime("%Y-%m"))
        d = (d - timedelta(days=1)).replace(day=1)
    return list(reversed(keys))


def monthly_loans(n=6):
    keys = month_keys(n)
    rows = query(f"SELECT SUBSTR(issue_date,1,7) AS m, COUNT(*) AS n FROM issues WHERE issue_date >= ? "
                 f"AND status IN {COUNTED} GROUP BY m", (keys[0] + "-01",))
    got = {r["m"]: r["n"] for r in rows}
    return [{"label": to_date(k + "-01").strftime("%b"), "value": got.get(k, 0)} for k in keys]


def daily_activity(days=14):
    start = (today() - timedelta(days=days - 1)).isoformat()
    rows = query(f"SELECT issue_date AS d, COUNT(*) AS n FROM issues WHERE issue_date >= ? AND status IN {COUNTED} GROUP BY issue_date", (start,))
    got = {r["d"]: r["n"] for r in rows}
    return [got.get((today() - timedelta(days=days - 1 - i)).isoformat(), 0) for i in range(days)]


def category_stats():
    return query("SELECT c.id, c.name, c.color, COUNT(b.id) AS titles, COALESCE(SUM(b.total_copies),0) AS copies, "
                 "COALESCE(SUM(b.available_copies),0) AS on_shelf FROM categories c LEFT JOIN books b ON b.category_id=c.id "
                 "GROUP BY c.id, c.name, c.color ORDER BY c.name")


def loans_by_category():
    return query(f"SELECT c.name, c.color, COUNT(i.id) AS n FROM issues i JOIN books b ON b.id=i.book_id "
                 f"JOIN categories c ON c.id=b.category_id WHERE i.status IN {COUNTED} "
                 f"GROUP BY c.id, c.name, c.color ORDER BY n DESC")


def top_books(limit=10):
    return query(f"SELECT b.id, b.title, b.author, COUNT(i.id) AS n FROM books b JOIN issues i ON i.book_id=b.id "
                 f"WHERE i.status IN {COUNTED} GROUP BY b.id, b.title, b.author ORDER BY n DESC, b.title LIMIT ?", (limit,))


def top_readers(limit=5):
    return query(f"SELECT m.id, m.full_name, m.department, COUNT(i.id) AS n FROM members m JOIN issues i ON i.member_id=m.id "
                 f"WHERE i.status IN {COUNTED} GROUP BY m.id, m.full_name, m.department ORDER BY n DESC, m.full_name LIMIT ?", (limit,))


def department_usage():
    return query(f"SELECT m.department AS name, COUNT(i.id) AS n FROM members m JOIN issues i ON i.member_id=m.id "
                 f"WHERE i.status IN {COUNTED} AND m.department <> '' GROUP BY m.department ORDER BY n DESC")


def overdue_list(limit=10):
    rows = query("SELECT i.*, b.title, m.full_name, m.id AS mid FROM issues i JOIN books b ON b.id=i.book_id "
                 "JOIN members m ON m.id=i.member_id WHERE i.status='overdue' ORDER BY i.due_date LIMIT ?", (limit,))
    return [decorate_loan(r) for r in rows]


def low_stock(limit=8):
    t = setting_int("low_stock")
    return query("SELECT b.id, b.title, b.author, b.total_copies, b.available_copies, b.shelf_location FROM books b "
                 "WHERE b.total_copies > 0 AND b.available_copies <= ? ORDER BY b.available_copies, b.title LIMIT ?", (t, limit))


def restock_suggestions(limit=8):
    """Titles that are borrowed often AND have little left: suggest buying more copies."""
    since = (today() - timedelta(days=90)).isoformat()
    rows = query(f"SELECT b.id, b.title, b.author, b.total_copies, b.available_copies, COUNT(i.id) AS recent FROM books b "
                 f"JOIN issues i ON i.book_id=b.id AND i.issue_date >= ? AND i.status IN {COUNTED} "
                 f"GROUP BY b.id, b.title, b.author, b.total_copies, b.available_copies HAVING COUNT(i.id) >= 2 ORDER BY recent DESC", (since,))
    out = []
    for r in rows:
        per_copy = r["recent"] / max(1, r["total_copies"])
        waiting = scalar("SELECT COUNT(*) FROM reservations WHERE book_id=? AND status IN ('waiting','notified')", (r["id"],))
        if r["available_copies"] <= 1 or waiting or per_copy >= 2.5:
            r["suggest"] = max(1, min(5, math.ceil(per_copy / 2) + (1 if waiting else 0)))
            r["waiting"] = waiting
            r["reason"] = f"{r['recent']} loans in 90 days on {r['total_copies']} cop{'y' if r['total_copies'] == 1 else 'ies'}" + (f", {waiting} waiting" if waiting else "")
            out.append(r)
    return sorted(out, key=lambda r: (-r["waiting"], r["available_copies"], -r["recent"]))[:limit]


def recent_activity(limit=8):
    return query("SELECT a.action, a.detail, a.created_at, u.username FROM audit_log a LEFT JOIN users u ON u.id=a.user_id "
                 "ORDER BY a.id DESC LIMIT ?", (limit,))


def trending(limit=6, days=45):
    since = (today() - timedelta(days=days)).isoformat()
    from search import BOOK_SELECT, fetch_books
    rows = query(f"SELECT book_id, COUNT(*) AS n FROM issues WHERE issue_date >= ? AND status IN {COUNTED} "
                 f"GROUP BY book_id ORDER BY n DESC LIMIT ?", (since, limit))
    return fetch_books([r["book_id"] for r in rows])
