"""Application layer: every library rule lives here, so the web pages stay thin.

Concurrency: stock and status changes use ONE conditional UPDATE and check how many rows
changed ("UPDATE ... WHERE available_copies > 0"). Two people grabbing the last copy at the
same moment can therefore never both succeed.
"""
import secrets
from datetime import timedelta

from flask import g, current_app
from werkzeug.security import generate_password_hash

from db import commit, execute, one, query, scalar, transaction
from utils import (BusinessError, ValidationError, audit, clean_email, clean_int, clean_isbn,
                   clean_password, clean_phone, clean_text, clean_username, days_between, notify,
                   notify_member, now, now_str, to_dt, today, today_str)

ACTIVE = "('requested','issued','overdue')"
OUT = "('issued','overdue')"
COUNTED = "('issued','overdue','returned')"


# ----------------------------------------------------------------------------- settings
def settings():
    if "_settings" not in g:
        cfg = dict(current_app.config["DEFAULT_SETTINGS"])
        for r in query("SELECT skey, svalue FROM settings"):
            cfg[r["skey"]] = r["svalue"]
        g._settings = cfg
    return g._settings


def setting_int(key):
    try:
        return int(settings()[key])
    except (KeyError, ValueError):
        return int(current_app.config["DEFAULT_SETTINGS"][key])


def save_settings(values):
    with transaction():
        for k, v in values.items():
            if one("SELECT skey FROM settings WHERE skey=?", (k,)):
                execute("UPDATE settings SET svalue=? WHERE skey=?", (str(v), k))
            else:
                execute("INSERT INTO settings (skey, svalue) VALUES (?,?)", (k, str(v)))
        audit("settings", "Library rules updated")
    g.pop("_settings", None)


# ----------------------------------------------------------------------------- housekeeping
def refresh_overdue():
    rows = query("SELECT i.id, i.member_id, i.due_date, b.title FROM issues i JOIN books b ON b.id=i.book_id "
                 "WHERE i.status='issued' AND i.due_date < ?", (today_str(),))
    rate = setting_int("fine_per_day")
    for r in rows:
        rc, _ = execute("UPDATE issues SET status='overdue' WHERE id=? AND status='issued'", (r["id"],))
        if rc:
            notify_member(r["member_id"], "Overdue: " + r["title"],
                          f"This book was due on {r['due_date']}. A fine of Rs. {rate} per day is building up. Return it soon.",
                          "/student/my-books", "alert")
    commit()


def send_due_reminders():
    soon = (today() + timedelta(days=2)).isoformat()
    rows = query("SELECT i.id, i.member_id, i.due_date, b.title FROM issues i JOIN books b ON b.id=i.book_id "
                 "WHERE i.status='issued' AND i.reminded=0 AND i.due_date <= ?", (soon,))
    for r in rows:
        rc, _ = execute("UPDATE issues SET reminded=1 WHERE id=? AND reminded=0", (r["id"],))
        if rc:
            notify_member(r["member_id"], "Due soon: " + r["title"], f"Return or renew by {r['due_date']} to avoid a fine.",
                          "/student/my-books", "clock")
    commit()


def expire_holds():
    rows = query("SELECT i.id, i.book_id, i.member_id, b.title FROM issues i JOIN books b ON b.id=i.book_id "
                 "WHERE i.status='requested' AND i.hold_until < ?", (now_str(),))
    for r in rows:
        with transaction():
            rc, _ = execute("UPDATE issues SET status='expired' WHERE id=? AND status='requested'", (r["id"],))
            if rc:
                execute("UPDATE books SET available_copies = available_copies + 1 WHERE id=?", (r["book_id"],))
                notify_member(r["member_id"], "Pickup hold expired: " + r["title"],
                              "The copy was not collected in time and went back on the shelf. You can request it again.",
                              "/student/my-books", "alert")
        notify_waitlist(r["book_id"])


def housekeeping():
    refresh_overdue()
    send_due_reminders()
    expire_holds()


# ----------------------------------------------------------------------------- borrowing
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_pickup_code():
    for _ in range(25):
        code = "SS-" + "".join(secrets.choice(_ALPHABET) for _ in range(5))
        if not scalar("SELECT COUNT(*) FROM issues WHERE pickup_code=?", (code,)):
            return code
    raise BusinessError("Could not create a pickup code. Please try again.")


def unpaid_total(member_id):
    return int(scalar("SELECT COALESCE(SUM(amount),0) FROM fines WHERE member_id=? AND paid=0 AND waived=0", (member_id,)))


def borrow_checks(member_id, book_id):
    """Raises BusinessError with a friendly message if this member cannot borrow this book."""
    member = one("SELECT * FROM members WHERE id=?", (member_id,))
    book = one("SELECT * FROM books WHERE id=?", (book_id,))
    if not member:
        raise BusinessError("Member not found.")
    if not book:
        raise BusinessError("Book not found.")
    if member["status"] != "active":
        raise BusinessError("Your membership is suspended. Please visit the library desk.")
    unpaid = unpaid_total(member_id)
    if unpaid > 0:
        raise BusinessError(f"Clear your unpaid fine of Rs. {unpaid} before borrowing again.")
    if scalar("SELECT COUNT(*) FROM issues WHERE member_id=? AND status='overdue'", (member_id,)):
        raise BusinessError("You have an overdue book. Return it before borrowing another.")
    limit = setting_int("max_loans")
    if scalar(f"SELECT COUNT(*) FROM issues WHERE member_id=? AND status IN {ACTIVE}", (member_id,)) >= limit:
        raise BusinessError(f"You already have {limit} books (borrowed or waiting for pickup). That is the limit.")
    if scalar(f"SELECT COUNT(*) FROM issues WHERE member_id=? AND book_id=? AND status IN {ACTIVE}", (member_id, book_id)):
        raise BusinessError("You already have this book.")
    return member, book


def eligibility(member_id, book_id):
    """(ok, message) without raising; used to explain why the Borrow button is disabled."""
    try:
        borrow_checks(member_id, book_id)
        return True, ""
    except BusinessError as e:
        return False, str(e)


def _take_copy(book_id):
    rc, _ = execute("UPDATE books SET available_copies = available_copies - 1 WHERE id=? AND available_copies > 0", (book_id,))
    if rc == 0:
        raise BusinessError("No copies are on the shelf right now. Join the waitlist and we will notify you.")


def request_borrow(member_id, book_id):
    """Student self-service: reserve a copy and get a pickup pass valid for the hold period."""
    with transaction():
        member, book = borrow_checks(member_id, book_id)
        _take_copy(book_id)
        code = new_pickup_code()
        hold = (now() + timedelta(hours=setting_int("hold_hours"))).strftime("%Y-%m-%d %H:%M:%S")
        _, iid = execute("INSERT INTO issues (book_id, member_id, status, requested_at, pickup_code, hold_until, created_at) "
                         "VALUES (?,?,?,?,?,?,?)", (book_id, member_id, "requested", now_str(), code, hold, now_str()))
        execute("UPDATE reservations SET status='fulfilled' WHERE book_id=? AND member_id=? AND status IN ('waiting','notified')",
                (book_id, member_id))
    return one("SELECT * FROM issues WHERE id=?", (iid,))


def cancel_request(issue_id, member_id=None, staff=False):
    with transaction():
        iss = one("SELECT i.*, b.title FROM issues i JOIN books b ON b.id=i.book_id WHERE i.id=?", (issue_id,))
        if not iss or iss["status"] != "requested" or (member_id and iss["member_id"] != member_id):
            raise BusinessError("This request cannot be cancelled.")
        rc, _ = execute("UPDATE issues SET status='cancelled' WHERE id=? AND status='requested'", (issue_id,))
        if not rc:
            raise BusinessError("This request was already handled.")
        execute("UPDATE books SET available_copies = available_copies + 1 WHERE id=?", (iss["book_id"],))
        if staff:
            notify_member(iss["member_id"], "Request declined: " + iss["title"],
                          "The library desk could not process this request. Please ask at the desk.", "/student/my-books", "alert")
            audit("request_rejected", f"request #{issue_id}")
    notify_waitlist(iss["book_id"])
    return iss


def confirm_pickup(issue_id):
    """Librarian hands the book over: request becomes a real loan with a due date."""
    with transaction():
        iss = one("SELECT i.*, b.title FROM issues i JOIN books b ON b.id=i.book_id WHERE i.id=?", (issue_id,))
        if not iss or iss["status"] != "requested":
            raise BusinessError("This request is not waiting for pickup.")
        if iss["hold_until"] < now_str():
            raise BusinessError("The hold on this request has expired.")
        due = (today() + timedelta(days=setting_int("loan_days"))).isoformat()
        rc, _ = execute("UPDATE issues SET status='issued', issue_date=?, due_date=?, issued_by=? "
                        "WHERE id=? AND status='requested'", (today_str(), due, _staff_id(), issue_id))
        if not rc:
            raise BusinessError("This request was already handled.")
        notify_member(iss["member_id"], "Enjoy your book: " + iss["title"], f"Due back on {due}.", "/student/my-books", "check")
        audit("pickup", f"loan #{issue_id} handed over")
    return one("SELECT * FROM issues WHERE id=?", (issue_id,))


def issue_direct(member_id, book_id):
    """Walk-in issue at the desk (no request needed)."""
    with transaction():
        borrow_checks(member_id, book_id)
        _take_copy(book_id)
        due = (today() + timedelta(days=setting_int("loan_days"))).isoformat()
        _, iid = execute("INSERT INTO issues (book_id, member_id, status, issue_date, due_date, issued_by, created_at) "
                         "VALUES (?,?,?,?,?,?,?)", (book_id, member_id, "issued", today_str(), due, _staff_id(), now_str()))
        execute("UPDATE reservations SET status='fulfilled' WHERE book_id=? AND member_id=? AND status IN ('waiting','notified')",
                (book_id, member_id))
        title = scalar("SELECT title FROM books WHERE id=?", (book_id,), "")
        notify_member(member_id, "Book issued: " + title, f"Due back on {due}.", "/student/my-books", "check")
        audit("issue", f"loan #{iid}")
    return one("SELECT * FROM issues WHERE id=?", (iid,))


def _staff_id():
    from flask import g as _g
    return _g.user["id"] if getattr(_g, "user", None) else None


def return_book(issue_id):
    with transaction():
        iss = one("SELECT i.*, b.title FROM issues i JOIN books b ON b.id=i.book_id WHERE i.id=?", (issue_id,))
        if not iss or iss["status"] not in ("issued", "overdue"):
            raise BusinessError("This loan is not open (already returned?).")
        rc, _ = execute("UPDATE issues SET status='returned', return_date=? WHERE id=? AND status IN ('issued','overdue')",
                        (today_str(), issue_id))
        if not rc:
            raise BusinessError("This loan was already returned.")
        execute("UPDATE books SET available_copies = available_copies + 1 WHERE id=?", (iss["book_id"],))
        late = max(0, days_between(today_str(), iss["due_date"]))
        fine = late * setting_int("fine_per_day")
        if fine > 0:
            execute("INSERT INTO fines (issue_id, member_id, amount, created_at) VALUES (?,?,?,?)",
                    (issue_id, iss["member_id"], fine, now_str()))
            notify_member(iss["member_id"], f"Fine of Rs. {fine} added",
                          f"'{iss['title']}' came back {late} day(s) late. Pay at the desk to keep borrowing.", "/student/fines", "wallet")
        else:
            notify_member(iss["member_id"], "Returned: " + iss["title"], "Thanks for returning on time. Keep the streak going!",
                          "/student/dna", "check")
        audit("return", f"loan #{issue_id}, fine Rs. {fine}")
    notify_waitlist(iss["book_id"])
    return {"issue": iss, "days_late": late, "fine": fine}


def renew_loan(issue_id, member_id=None):
    with transaction():
        iss = one("SELECT i.*, b.available_copies, b.title FROM issues i JOIN books b ON b.id=i.book_id WHERE i.id=?", (issue_id,))
        if not iss or (member_id and iss["member_id"] != member_id):
            raise BusinessError("Loan not found.")
        if iss["status"] != "issued":
            raise BusinessError("Only on-time loans can be renewed. Overdue books must be returned.")
        if iss["renew_count"] >= setting_int("max_renewals"):
            raise BusinessError("You have used all renewals for this book.")
        waiting = scalar("SELECT COUNT(*) FROM reservations WHERE book_id=? AND member_id<>? AND status IN ('waiting','notified')",
                         (iss["book_id"], iss["member_id"]))
        if waiting and iss["available_copies"] == 0:
            raise BusinessError("Another student is waiting for this book, so it cannot be renewed.")
        new_due = (to_dt(iss["due_date"] + " 00:00:00") + timedelta(days=setting_int("renew_days"))).date().isoformat()
        rc, _ = execute("UPDATE issues SET due_date=?, renew_count=renew_count+1, reminded=0 "
                        "WHERE id=? AND status='issued' AND renew_count=?", (new_due, issue_id, iss["renew_count"]))
        if not rc:
            raise BusinessError("Could not renew. Please try again.")
        audit("renew", f"loan #{issue_id} -> {new_due}")
    return new_due


def decorate_loan(l):
    """Add display fields (days left, running fine, progress bar) to a loan row."""
    rate = setting_int("fine_per_day")
    if l["status"] in ("issued", "overdue") and l.get("due_date"):
        left = days_between(l["due_date"], today_str())
        total = max(1, days_between(l["due_date"], l["issue_date"]))
        elapsed = days_between(today_str(), l["issue_date"])
        l.update(days_left=left, is_overdue=left < 0, running_fine=max(0, -left) * rate,
                 progress=max(0, min(100, int(elapsed / total * 100))),
                 renewals_left=max(0, setting_int("max_renewals") - l["renew_count"]))
    if l["status"] == "requested" and l.get("hold_until"):
        secs = (to_dt(l["hold_until"]) - now()).total_seconds()
        l["hold_hours_left"] = max(0, int(secs // 3600))
    return l


# ----------------------------------------------------------------------------- fines
def pay_fine(fine_id):
    with transaction():
        rc, _ = execute("UPDATE fines SET paid=1, paid_on=? WHERE id=? AND paid=0 AND waived=0", (now_str(), fine_id))
        if not rc:
            raise BusinessError("This fine is already settled.")
        f = one("SELECT * FROM fines WHERE id=?", (fine_id,))
        notify_member(f["member_id"], "Fine paid", f"Rs. {f['amount']} received. You can borrow again.", "/student/fines", "check")
        audit("fine_paid", f"fine #{fine_id} Rs. {f['amount']}")


def waive_fine(fine_id):
    with transaction():
        rc, _ = execute("UPDATE fines SET waived=1 WHERE id=? AND paid=0 AND waived=0", (fine_id,))
        if not rc:
            raise BusinessError("This fine is already settled.")
        f = one("SELECT * FROM fines WHERE id=?", (fine_id,))
        notify_member(f["member_id"], "Fine waived", f"Rs. {f['amount']} was waived by the library.", "/student/fines", "check")
        audit("fine_waived", f"fine #{fine_id}")


# ----------------------------------------------------------------------------- waitlist
def join_waitlist(member_id, book_id):
    with transaction():
        book = one("SELECT * FROM books WHERE id=?", (book_id,))
        if not book:
            raise BusinessError("Book not found.")
        if book["available_copies"] > 0:
            raise BusinessError("Copies are available right now. You can borrow it directly.")
        if scalar("SELECT COUNT(*) FROM reservations WHERE book_id=? AND member_id=? AND status IN ('waiting','notified')",
                  (book_id, member_id)):
            raise BusinessError("You are already on the waitlist for this book.")
        if scalar(f"SELECT COUNT(*) FROM issues WHERE book_id=? AND member_id=? AND status IN {ACTIVE}", (book_id, member_id)):
            raise BusinessError("You already have this book.")
        execute("INSERT INTO reservations (book_id, member_id, status, created_at) VALUES (?,?,?,?)",
                (book_id, member_id, "waiting", now_str()))


def leave_waitlist(res_id, member_id):
    with transaction():
        rc, _ = execute("UPDATE reservations SET status='cancelled' WHERE id=? AND member_id=? AND status IN ('waiting','notified')",
                        (res_id, member_id))
        if not rc:
            raise BusinessError("Waitlist entry not found.")


def waitlist_position(member_id, book_id):
    mine = one("SELECT id, created_at FROM reservations WHERE book_id=? AND member_id=? AND status IN ('waiting','notified')",
               (book_id, member_id))
    if not mine:
        return None
    ahead = scalar("SELECT COUNT(*) FROM reservations WHERE book_id=? AND status IN ('waiting','notified') AND id < ?",
                   (book_id, mine["id"]))
    return {"id": mine["id"], "position": ahead + 1}


def notify_waitlist(book_id):
    """A copy came back: tell the first person in the queue (first come, first served)."""
    book = one("SELECT title, available_copies FROM books WHERE id=?", (book_id,))
    if not book or book["available_copies"] < 1:
        return
    nxt = one("SELECT id, member_id FROM reservations WHERE book_id=? AND status='waiting' ORDER BY id LIMIT 1", (book_id,))
    if nxt:
        rc, _ = execute("UPDATE reservations SET status='notified' WHERE id=? AND status='waiting'", (nxt["id"],))
        if rc:
            notify_member(nxt["member_id"], "Good news: " + book["title"] + " is available",
                          "A copy is back on the shelf. Request it now before someone else does.",
                          f"/student/book/{book_id}", "sparkles")
    commit()


# ----------------------------------------------------------------------------- reviews, wishlist, suggestions
def add_review(member_id, book_id, rating, body):
    rating = clean_int(rating, "Rating", 1, 5)
    body = clean_text(body, "Review", 1000, required=False)
    if not scalar(f"SELECT COUNT(*) FROM issues WHERE member_id=? AND book_id=? AND status IN {COUNTED}", (member_id, book_id)):
        raise BusinessError("Borrow this book first, then you can review it.")
    with transaction():
        if one("SELECT id FROM reviews WHERE book_id=? AND member_id=?", (book_id, member_id)):
            execute("UPDATE reviews SET rating=?, body=?, created_at=? WHERE book_id=? AND member_id=?",
                    (rating, body, now_str(), book_id, member_id))
        else:
            execute("INSERT INTO reviews (book_id, member_id, rating, body, created_at) VALUES (?,?,?,?,?)",
                    (book_id, member_id, rating, body, now_str()))


def toggle_wishlist(member_id, book_id):
    """Returns True if the book is now on the wishlist."""
    if not one("SELECT id FROM books WHERE id=?", (book_id,)):
        raise BusinessError("Book not found.")
    with transaction():
        if one("SELECT book_id FROM wishlist WHERE member_id=? AND book_id=?", (member_id, book_id)):
            execute("DELETE FROM wishlist WHERE member_id=? AND book_id=?", (member_id, book_id))
            return False
        execute("INSERT INTO wishlist (member_id, book_id, created_at) VALUES (?,?,?)", (member_id, book_id, now_str()))
        return True


def add_suggestion(member_id, title, author, reason):
    title = clean_text(title, "Book title", 200)
    author = clean_text(author, "Author", 150, required=False)
    reason = clean_text(reason, "Reason", 500, required=False)
    with transaction():
        execute("INSERT INTO suggestions (member_id, title, author, reason, created_at) VALUES (?,?,?,?,?)",
                (member_id, title, author, reason, now_str()))


# ----------------------------------------------------------------------------- users and members
def create_user(username, password, role="member"):
    username = clean_username(username)
    clean_password(password)
    if scalar("SELECT COUNT(*) FROM users WHERE username=?", (username,)):
        raise BusinessError("That username is already taken.")
    _, uid = execute("INSERT INTO users (username, password_hash, role, created_at) VALUES (?,?,?,?)",
                     (username, generate_password_hash(password), role, now_str()))
    return uid


def _clean_member_fields(data, member_id=0):
    full_name = clean_text(data.get("full_name"), "Full name", 100, minlen=2)
    email = clean_email(data.get("email"))
    phone = clean_phone(data.get("phone"))
    enrollment = clean_text(data.get("enrollment_no"), "Enrollment number", 30, required=False) or None
    dept = clean_text(data.get("department"), "Department", 80, required=False)
    year = clean_text(data.get("year_of_study"), "Year", 20, required=False)
    raw = data.get("interests") or []
    if isinstance(raw, str):
        raw = [x for x in raw.split(",") if x]
    ids = sorted({clean_int(x, "Interest", 1, 10**6) for x in raw})
    valid = {r["id"] for r in query("SELECT id FROM categories")}
    interests = ",".join(str(i) for i in ids if i in valid)
    if email and scalar("SELECT COUNT(*) FROM members WHERE email=? AND id<>?", (email, member_id)):
        raise BusinessError("That email is already registered.")
    if enrollment and scalar("SELECT COUNT(*) FROM members WHERE enrollment_no=? AND id<>?", (enrollment, member_id)):
        raise BusinessError("That enrollment number is already registered.")
    return dict(full_name=full_name, email=email, phone=phone, enrollment_no=enrollment,
                department=dept, year_of_study=year, interests=interests)


def create_member(data):
    f = _clean_member_fields(data)
    with transaction():
        uid = create_user(data.get("username"), data.get("password"), "member")
        _, mid = execute("INSERT INTO members (user_id, full_name, email, phone, enrollment_no, department, year_of_study, "
                         "interests, monthly_goal, join_date) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (uid, f["full_name"], f["email"], f["phone"], f["enrollment_no"], f["department"],
                          f["year_of_study"], f["interests"], setting_int("default_goal"), today_str()))
        notify(uid, "Welcome to SmartShelf!", "Browse the catalogue, request a book and collect it with your pickup pass.",
               "/student/discover", "sparkles")
    return mid


def update_member(member_id, data):
    f = _clean_member_fields(data, member_id)
    with transaction():
        execute("UPDATE members SET full_name=?, email=?, phone=?, enrollment_no=?, department=?, year_of_study=?, interests=? WHERE id=?",
                (f["full_name"], f["email"], f["phone"], f["enrollment_no"], f["department"], f["year_of_study"],
                 f["interests"], member_id))


# ----------------------------------------------------------------------------- books
def clean_book(data, book_id=0):
    title = clean_text(data.get("title"), "Title", 200)
    author = clean_text(data.get("author"), "Author", 150)
    isbn = clean_isbn(data.get("isbn"))
    category_id = clean_int(data.get("category_id"), "Category", 1, 10**6)
    if not scalar("SELECT COUNT(*) FROM categories WHERE id=?", (category_id,)):
        raise ValidationError("Choose a valid category.")
    cover = clean_text(data.get("cover_url"), "Cover image link", 400, required=False)
    if cover and not cover.startswith(("http://", "https://")):
        raise ValidationError("Cover image link must start with http:// or https://")
    if scalar("SELECT COUNT(*) FROM books WHERE isbn=? AND id<>?", (isbn, book_id)):
        raise BusinessError("A book with this ISBN already exists.")
    return dict(
        title=title, author=author, isbn=isbn, category_id=category_id, cover_url=cover,
        publisher=clean_text(data.get("publisher"), "Publisher", 120, required=False),
        pub_year=clean_int(data.get("pub_year"), "Year", 1000, 2100, required=False),
        language=clean_text(data.get("language") or "English", "Language", 30),
        pages=clean_int(data.get("pages"), "Pages", 1, 20000, required=False),
        description=clean_text(data.get("description"), "Description", 2000, required=False),
        total_copies=clean_int(data.get("total_copies"), "Total copies", 0, 1000),
        shelf_location=clean_text(data.get("shelf_location"), "Shelf", 20, required=False),
    )


def _auto_shelf(category_id):
    cat = one("SELECT prefix FROM categories WHERE id=?", (category_id,))
    n = scalar("SELECT COUNT(*) FROM books WHERE category_id=?", (category_id,))
    return f"{cat['prefix']}-{(n % 12) + 1:02d}"


def create_book(data):
    b = clean_book(data)
    with transaction():
        _, bid = execute(
            "INSERT INTO books (isbn, title, author, publisher, pub_year, language, pages, description, category_id, "
            "total_copies, available_copies, shelf_location, cover_url, added_on) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (b["isbn"], b["title"], b["author"], b["publisher"], b["pub_year"], b["language"], b["pages"],
             b["description"], b["category_id"], b["total_copies"], b["total_copies"],
             b["shelf_location"] or _auto_shelf(b["category_id"]), b["cover_url"], now_str()))
        audit("book_added", f"{b['title']} (#{bid})")
    return bid


def update_book(book_id, data):
    old = one("SELECT * FROM books WHERE id=?", (book_id,))
    if not old:
        raise BusinessError("Book not found.")
    b = clean_book(data, book_id)
    out = old["total_copies"] - old["available_copies"]
    if b["total_copies"] < out:
        raise BusinessError(f"{out} copies are currently out, so total copies cannot be below {out}.")
    with transaction():
        execute("UPDATE books SET isbn=?, title=?, author=?, publisher=?, pub_year=?, language=?, pages=?, description=?, "
                "category_id=?, total_copies=?, available_copies=?, shelf_location=?, cover_url=? WHERE id=?",
                (b["isbn"], b["title"], b["author"], b["publisher"], b["pub_year"], b["language"], b["pages"],
                 b["description"], b["category_id"], b["total_copies"], b["total_copies"] - out,
                 b["shelf_location"] or old["shelf_location"], b["cover_url"], book_id))
        audit("book_edited", f"{b['title']} (#{book_id})")


def delete_book(book_id):
    book = one("SELECT title FROM books WHERE id=?", (book_id,))
    if not book:
        raise BusinessError("Book not found.")
    if scalar("SELECT COUNT(*) FROM issues WHERE book_id=?", (book_id,)):
        raise BusinessError("This book has borrowing history, so it cannot be deleted. Set its copies to 0 to retire it.")
    with transaction():
        for t in ("wishlist", "reviews", "reservations"):
            execute(f"DELETE FROM {t} WHERE book_id=?", (book_id,))
        execute("DELETE FROM books WHERE id=?", (book_id,))
        audit("book_deleted", f"{book['title']} (#{book_id})")
