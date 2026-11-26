"""Staff: circulation desk, loans, fines."""
import re

from flask import abort, flash, redirect, render_template, request, url_for

import services
from admin import bp
from db import one, query, scalar
from utils import (BusinessError, admin_required, member_code, notify_member, now_str, page_arg, paginate, safe_next, today_str)
from db import commit

LOAN_ROW = ("SELECT i.*, b.title, b.isbn, b.shelf_location, m.full_name, m.id AS mid, u.username "
            "FROM issues i JOIN books b ON b.id=i.book_id JOIN members m ON m.id=i.member_id JOIN users u ON u.id=m.user_id ")


def find_member(token):
    t = (token or "").strip()
    if not t:
        return None
    if re.fullmatch(r"(?i)ss0*\d+", t):
        return one("SELECT * FROM members WHERE id=?", (int(t[2:]),))
    return one("SELECT m.* FROM members m JOIN users u ON u.id=m.user_id WHERE u.username=? OR m.enrollment_no=? OR m.email=?", (t, t, t))


def find_book(token):
    t = re.sub(r"[\s-]", "", (token or "").strip())
    if not t:
        return None
    if re.fullmatch(r"\d{10}|\d{13}", t):
        return one("SELECT * FROM books WHERE isbn=?", (t,))
    if t.isdigit() and len(t) <= 7:
        return one("SELECT * FROM books WHERE id=?", (int(t),))
    return None


# ----------------------------------------------------------------------------- desk
@bp.route("/desk")
def desk():
    code = request.args.get("code", "").strip().upper()[:12]
    found, looked_up = None, bool(code)
    if code:
        row = one(LOAN_ROW + "WHERE i.pickup_code=?", (code,))
        found = services.decorate_loan(row) if row else None
    pending = [services.decorate_loan(r) for r in query(LOAN_ROW + "WHERE i.status='requested' ORDER BY i.hold_until LIMIT 30")]
    due = [services.decorate_loan(r) for r in query(LOAN_ROW + "WHERE i.status IN ('issued','overdue') AND i.due_date <= ? ORDER BY i.due_date LIMIT 20", (today_str(),))]
    return render_template("admin/desk.html", code=code, found=found, looked_up=looked_up, pending=pending, due=due)


@bp.post("/requests/<int:issue_id>/confirm")
def request_confirm(issue_id):
    try:
        iss = services.confirm_pickup(issue_id)
        flash(f"Book handed over. Due back on {iss['due_date']}.", "success")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.desk"))


@bp.post("/requests/<int:issue_id>/reject")
def request_reject(issue_id):
    try:
        services.cancel_request(issue_id, staff=True)
        flash("Request declined and the copy is back on the shelf.", "info")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.desk"))


@bp.post("/desk/issue")
def desk_issue():
    m, b = find_member(request.form.get("member")), find_book(request.form.get("book"))
    if not m:
        flash("Member not found. Use their SS code, username or enrollment number.", "error")
    elif not b:
        flash("Book not found. Use its ISBN or book ID.", "error")
    else:
        try:
            iss = services.issue_direct(m["id"], b["id"])
            flash(f"Issued '{b['title']}' to {m['full_name']}. Due {iss['due_date']}.", "success")
        except BusinessError as e:
            flash(str(e), "error")
    return redirect(url_for("admin.desk"))


@bp.post("/desk/return")
def desk_return():
    t = re.sub(r"[\s-]", "", request.form.get("token", ""))
    if re.fullmatch(r"\d{10}|\d{13}", t):
        rows = query(LOAN_ROW + "WHERE b.isbn=? AND i.status IN ('issued','overdue')", (t,))
        if not rows:
            flash("No open loan for that ISBN.", "error")
        elif len(rows) > 1:
            flash("Several copies of that book are out. Pick the right loan below.", "warning")
            return redirect(url_for("admin.loans", status="active", q=t))
        else:
            return _do_return(rows[0]["id"])
    elif t.isdigit():
        return _do_return(int(t))
    else:
        flash("Enter a loan ID or a book ISBN.", "error")
    return redirect(url_for("admin.desk"))


def _do_return(issue_id):
    try:
        r = services.return_book(issue_id)
        msg = f"Returned '{r['issue']['title']}'."
        flash(msg + (f" Fine of Rs. {r['fine']} recorded ({r['days_late']} days late)." if r["fine"] else " On time."), "warning" if r["fine"] else "success")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.desk"))


# ----------------------------------------------------------------------------- loans
@bp.route("/loans")
def loans():
    status = request.args.get("status", "active")
    q = request.args.get("q", "").strip().lower()[:60]
    where, params = [], []
    groups = {"active": "('issued','overdue')", "overdue": "('overdue')", "requested": "('requested')",
              "returned": "('returned')", "closed": "('cancelled','expired')"}
    if status in groups:
        where.append(f"i.status IN {groups[status]}")
    if q:
        like = f"%{q}%"
        where.append("(LOWER(b.title) LIKE ? OR b.isbn LIKE ? OR LOWER(m.full_name) LIKE ? OR LOWER(u.username) LIKE ?)")
        params += [like] * 4
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    base = "FROM issues i JOIN books b ON b.id=i.book_id JOIN members m ON m.id=i.member_id JOIN users u ON u.id=m.user_id"
    pager = paginate(scalar("SELECT COUNT(*) " + base + clause, params), page_arg(), 20)
    rows = [services.decorate_loan(r) for r in query(LOAN_ROW + clause + " ORDER BY i.id DESC LIMIT ? OFFSET ?", params + [20, pager["offset"]])]
    return render_template("admin/loans.html", rows=rows, pager=pager, status=status, q=q)


@bp.post("/loans/<int:issue_id>/return")
def loan_return(issue_id):
    return _do_return(issue_id)


@bp.post("/loans/<int:issue_id>/renew")
def loan_renew(issue_id):
    try:
        flash(f"Renewed. New due date {services.renew_loan(issue_id)}.", "success")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.loans"))


@bp.post("/loans/<int:issue_id>/remind")
def loan_remind(issue_id):
    row = one(LOAN_ROW + "WHERE i.id=?", (issue_id,))
    if not row or row["status"] not in ("issued", "overdue"):
        abort(404)
    notify_member(row["member_id"], "Reminder from the library: " + row["title"],
                  f"Please return this book (due {row['due_date']}) to avoid further fines.", "/student/my-books", "alert")
    commit()
    flash(f"Reminder sent to {row['full_name']}.", "success")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.loans"))


# ----------------------------------------------------------------------------- fines
@bp.route("/fines")
def fines():
    status = request.args.get("status", "unpaid")
    cond = {"unpaid": "f.paid=0 AND f.waived=0", "paid": "f.paid=1", "waived": "f.waived=1"}.get(status)
    clause = f" WHERE {cond}" if cond else ""
    rows = query("SELECT f.*, m.full_name, m.id AS mid, b.title, i.due_date, i.return_date FROM fines f JOIN members m ON m.id=f.member_id "
                 "JOIN issues i ON i.id=f.issue_id JOIN books b ON b.id=i.book_id" + clause + " ORDER BY f.id DESC LIMIT 100")
    totals = {"unpaid": scalar("SELECT COALESCE(SUM(amount),0) FROM fines WHERE paid=0 AND waived=0"),
              "paid": scalar("SELECT COALESCE(SUM(amount),0) FROM fines WHERE paid=1"),
              "waived": scalar("SELECT COALESCE(SUM(amount),0) FROM fines WHERE waived=1")}
    return render_template("admin/fines.html", rows=rows, status=status, totals=totals)


@bp.post("/fines/<int:fine_id>/pay")
def fine_pay(fine_id):
    try:
        services.pay_fine(fine_id)
        flash("Fine marked as paid.", "success")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.fines"))


@bp.post("/fines/<int:fine_id>/waive")
@admin_required
def fine_waive(fine_id):
    try:
        services.waive_fine(fine_id)
        flash("Fine waived.", "success")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(safe_next(request.form.get("next")) or url_for("admin.fines"))
