"""Staff console: dashboard, members, community, announcements, reports, staff, settings, audit."""
import csv
import io
import re

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

import analytics
import services
from db import commit, execute, one, query, scalar, transaction
from utils import (BusinessError, ValidationError, admin_required, audit, clean_int, clean_password, clean_text,
                   member_code, notify_member, now_str, page_arg, paginate)

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
def guard():
    if not g.user:
        return redirect(url_for("auth.login", portal="staff", next=request.path))
    if g.user["role"] not in ("admin", "librarian"):
        abort(403)


def csv_response(filename, header, rows):
    def safe(v):  # stop spreadsheet formula injection
        s = "" if v is None else str(v)
        return "'" + s if s[:1] in ("=", "+", "@") else s
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow([safe(c) for c in r])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


# ----------------------------------------------------------------------------- dashboard
@bp.route("/")
def dashboard():
    pending = [services.decorate_loan(r) for r in query(
        "SELECT i.*, b.title, m.full_name FROM issues i JOIN books b ON b.id=i.book_id JOIN members m ON m.id=i.member_id "
        "WHERE i.status='requested' ORDER BY i.hold_until LIMIT 5")]
    return render_template(
        "admin/dashboard.html", k=analytics.kpis(), monthly=analytics.monthly_loans(6), by_cat=analytics.loans_by_category(),
        top=analytics.top_books(5), overdue=analytics.overdue_list(6), low=analytics.low_stock(6),
        restock=analytics.restock_suggestions(5), activity=analytics.recent_activity(8), spark=analytics.daily_activity(14),
        pending=pending, suggestions=query("SELECT s.*, m.full_name FROM suggestions s JOIN members m ON m.id=s.member_id "
                                           "WHERE s.status='pending' ORDER BY s.id DESC LIMIT 4"))


# ----------------------------------------------------------------------------- members
MEMBER_SELECT = ("SELECT m.*, u.username, "
                 "(SELECT COUNT(*) FROM issues i WHERE i.member_id=m.id AND i.status IN ('requested','issued','overdue')) AS holding, "
                 "(SELECT COALESCE(SUM(f.amount),0) FROM fines f WHERE f.member_id=m.id AND f.paid=0 AND f.waived=0) AS unpaid "
                 "FROM members m JOIN users u ON u.id=m.user_id ")


@bp.route("/members")
def members():
    q = request.args.get("q", "").strip()[:60]
    status = request.args.get("status", "")
    where, params = [], []
    if q:
        like = f"%{q.lower()}%"
        where.append("(LOWER(m.full_name) LIKE ? OR LOWER(u.username) LIKE ? OR LOWER(m.email) LIKE ? OR LOWER(m.enrollment_no) LIKE ?)")
        params += [like] * 4
    if status in ("active", "suspended"):
        where.append("m.status=?")
        params.append(status)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = scalar("SELECT COUNT(*) FROM members m JOIN users u ON u.id=m.user_id" + clause, params)
    pager = paginate(total, page_arg(), 15)
    rows = query(MEMBER_SELECT + clause + " ORDER BY m.full_name LIMIT ? OFFSET ?", params + [15, pager["offset"]])
    return render_template("admin/members.html", rows=rows, pager=pager, q=q, status=status)


@bp.route("/members/new", methods=["GET", "POST"])
def member_new():
    cats = query("SELECT id, name FROM categories ORDER BY name")
    if request.method == "POST":
        data = request.form.to_dict()
        data["interests"] = request.form.getlist("interests")
        try:
            mid = services.create_member(data)
            audit("member_added", data.get("full_name", ""))
            commit()
            flash("Member account created.", "success")
            return redirect(url_for("admin.member_detail", member_id=mid))
        except BusinessError as e:
            flash(str(e), "error")
            return render_template("admin/member_form.html", cats=cats, form=data), 400
    return render_template("admin/member_form.html", cats=cats, form={"interests": []})


@bp.route("/members/<int:member_id>")
def member_detail(member_id):
    m = one(MEMBER_SELECT + " WHERE m.id=?", (member_id,))
    if not m:
        abort(404)
    loans = [services.decorate_loan(r) for r in query(
        "SELECT i.*, b.title, b.isbn FROM issues i JOIN books b ON b.id=i.book_id WHERE i.member_id=? ORDER BY i.id DESC LIMIT 30", (member_id,))]
    from dna import reading_dna
    return render_template("admin/member_detail.html", m=m, loans=loans, code=member_code(member_id), dna=reading_dna(member_id),
                           fines=query("SELECT f.*, b.title FROM fines f JOIN issues i ON i.id=f.issue_id JOIN books b ON b.id=i.book_id "
                                       "WHERE f.member_id=? ORDER BY f.id DESC", (member_id,)))


@bp.post("/members/<int:member_id>/status")
def member_status(member_id):
    m = one("SELECT * FROM members WHERE id=?", (member_id,))
    if not m:
        abort(404)
    new = "suspended" if m["status"] == "active" else "active"
    with transaction():
        execute("UPDATE members SET status=? WHERE id=?", (new, member_id))
        notify_member(member_id, "Membership " + ("suspended" if new == "suspended" else "reactivated"),
                      "Please contact the library desk." if new == "suspended" else "You can borrow books again.", "", "alert")
        audit("member_" + new, m["full_name"])
    flash(f"{m['full_name']} is now {new}.", "success")
    return redirect(url_for("admin.member_detail", member_id=member_id))


@bp.post("/members/<int:member_id>/password")
def member_password(member_id):
    m = one("SELECT user_id, full_name FROM members WHERE id=?", (member_id,))
    if not m:
        abort(404)
    try:
        pw = clean_password(request.form.get("password"))
        with transaction():
            execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(pw), m["user_id"]))
            audit("password_reset", m["full_name"])
        flash("Password reset. Ask the student to change it after logging in.", "success")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.member_detail", member_id=member_id))


# ----------------------------------------------------------------------------- community
@bp.route("/community")
def community():
    tab = request.args.get("tab", "suggestions")
    return render_template(
        "admin/community.html", tab=tab,
        suggestions=query("SELECT s.*, m.full_name FROM suggestions s JOIN members m ON m.id=s.member_id ORDER BY (s.status='pending') DESC, s.id DESC LIMIT 60"),
        reviews=query("SELECT r.*, m.full_name, b.title FROM reviews r JOIN members m ON m.id=r.member_id JOIN books b ON b.id=r.book_id ORDER BY r.id DESC LIMIT 60"),
        waits=query("SELECT r.*, m.full_name, b.title, b.available_copies FROM reservations r JOIN members m ON m.id=r.member_id "
                    "JOIN books b ON b.id=r.book_id WHERE r.status IN ('waiting','notified') ORDER BY b.title, r.id"))


@bp.post("/suggestions/<int:sid>")
def suggestion_update(sid):
    status = request.form.get("status")
    s = one("SELECT * FROM suggestions WHERE id=?", (sid,))
    if not s or status not in ("approved", "rejected", "ordered"):
        abort(400)
    with transaction():
        execute("UPDATE suggestions SET status=? WHERE id=?", (status, sid))
        msgs = {"approved": "Great pick! The library will consider buying it.", "ordered": "The library has ordered it. We will tell you when it arrives.",
                "rejected": "The library could not add this one right now."}
        notify_member(s["member_id"], f"Your suggestion '{s['title']}' was {status}", msgs[status], "/student/suggest", "sparkles")
        audit("suggestion_" + status, s["title"])
    flash("Suggestion updated and the student was notified.", "success")
    return redirect(url_for("admin.community", tab="suggestions"))


@bp.post("/reviews/<int:rid>/delete")
def review_delete(rid):
    with transaction():
        execute("DELETE FROM reviews WHERE id=?", (rid,))
        audit("review_deleted", f"review #{rid}")
    flash("Review removed.", "info")
    return redirect(url_for("admin.community", tab="reviews"))


# ----------------------------------------------------------------------------- announcements
@bp.route("/announcements", methods=["GET", "POST"])
def announcements():
    if request.method == "POST":
        try:
            title = clean_text(request.form.get("title"), "Title", 150)
            body = clean_text(request.form.get("body"), "Message", 1000)
            with transaction():
                execute("INSERT INTO announcements (title, body, created_by, created_at) VALUES (?,?,?,?)",
                        (title, body, g.user["id"], now_str()))
                if request.form.get("notify") == "1":
                    for r in query("SELECT user_id FROM members WHERE status='active' LIMIT 5000"):
                        execute("INSERT INTO notifications (user_id, kind, title, body, link, created_at) VALUES (?,?,?,?,?,?)",
                                (r["user_id"], "megaphone", title, body[:400], "/student/", now_str()))
                audit("announcement", title)
            flash("Announcement published.", "success")
        except BusinessError as e:
            flash(str(e), "error")
        return redirect(url_for("admin.announcements"))
    return render_template("admin/announcements.html", items=query("SELECT * FROM announcements ORDER BY id DESC LIMIT 40"))


@bp.post("/announcements/<int:aid>/toggle")
def announcement_toggle(aid):
    with transaction():
        execute("UPDATE announcements SET is_active = 1 - is_active WHERE id=?", (aid,))
    return redirect(url_for("admin.announcements"))


@bp.post("/announcements/<int:aid>/delete")
def announcement_delete(aid):
    with transaction():
        execute("DELETE FROM announcements WHERE id=?", (aid,))
    flash("Announcement deleted.", "info")
    return redirect(url_for("admin.announcements"))


# ----------------------------------------------------------------------------- reports
@bp.route("/reports")
def reports():
    return render_template("admin/reports.html", k=analytics.kpis(), monthly=analytics.monthly_loans(12),
                           by_cat=analytics.loans_by_category(), stock=analytics.category_stats(), top=analytics.top_books(10),
                           readers=analytics.top_readers(8), depts=analytics.department_usage(),
                           restock=analytics.restock_suggestions(10), low=analytics.low_stock(10))


@bp.route("/export/<kind>.csv")
def export(kind):
    if kind == "books":
        rows = query("SELECT b.isbn, b.title, b.author, c.name AS category, b.publisher, b.pub_year, b.total_copies, "
                     "b.available_copies, b.shelf_location FROM books b JOIN categories c ON c.id=b.category_id ORDER BY b.title")
        return csv_response("smartshelf-books.csv", ["isbn", "title", "author", "category", "publisher", "pub_year", "total_copies", "available_copies", "shelf_location"],
                            [list(r.values()) for r in rows])
    if kind == "loans":
        rows = query("SELECT i.id, b.title, m.full_name, i.status, i.issue_date, i.due_date, i.return_date, i.renew_count FROM issues i "
                     "JOIN books b ON b.id=i.book_id JOIN members m ON m.id=i.member_id ORDER BY i.id DESC")
        return csv_response("smartshelf-loans.csv", ["loan_id", "book", "member", "status", "issue_date", "due_date", "return_date", "renewals"],
                            [list(r.values()) for r in rows])
    if kind == "members":
        rows = query("SELECT m.id, m.full_name, u.username, m.email, m.phone, m.enrollment_no, m.department, m.year_of_study, m.status, m.join_date "
                     "FROM members m JOIN users u ON u.id=m.user_id ORDER BY m.full_name")
        return csv_response("smartshelf-members.csv", ["id", "name", "username", "email", "phone", "enrollment_no", "department", "year", "status", "joined"],
                            [list(r.values()) for r in rows])
    if kind == "fines":
        rows = query("SELECT f.id, m.full_name, b.title, f.amount, f.paid, f.waived, f.created_at, f.paid_on FROM fines f "
                     "JOIN members m ON m.id=f.member_id JOIN issues i ON i.id=f.issue_id JOIN books b ON b.id=i.book_id ORDER BY f.id DESC")
        return csv_response("smartshelf-fines.csv", ["fine_id", "member", "book", "amount", "paid", "waived", "created", "paid_on"],
                            [list(r.values()) for r in rows])
    abort(404)


# ----------------------------------------------------------------------------- staff (admin only)
@bp.route("/staff", methods=["GET", "POST"])
@admin_required
def staff():
    if request.method == "POST":
        try:
            role = request.form.get("role")
            if role not in ("admin", "librarian"):
                raise ValidationError("Choose a role.")
            with transaction():
                services.create_user(request.form.get("username"), request.form.get("password"), role)
                audit("staff_added", f"{request.form.get('username')} as {role}")
            flash("Staff account created.", "success")
        except BusinessError as e:
            flash(str(e), "error")
        return redirect(url_for("admin.staff"))
    return render_template("admin/staff.html", rows=query("SELECT id, username, role, is_active, created_at FROM users "
                                                          "WHERE role IN ('admin','librarian') ORDER BY role, username"))


@bp.post("/staff/<int:uid>/toggle")
@admin_required
def staff_toggle(uid):
    if uid == g.user["id"]:
        flash("You cannot deactivate your own account.", "error")
    else:
        with transaction():
            execute("UPDATE users SET is_active = 1 - is_active WHERE id=? AND role IN ('admin','librarian')", (uid,))
            audit("staff_toggled", f"user #{uid}")
        flash("Account updated.", "success")
    return redirect(url_for("admin.staff"))


@bp.post("/staff/<int:uid>/role")
@admin_required
def staff_role(uid):
    role = request.form.get("role")
    if uid == g.user["id"] or role not in ("admin", "librarian"):
        flash("You cannot change your own role.", "error")
    else:
        with transaction():
            execute("UPDATE users SET role=? WHERE id=? AND role IN ('admin','librarian')", (role, uid))
            audit("staff_role", f"user #{uid} -> {role}")
        flash("Role updated.", "success")
    return redirect(url_for("admin.staff"))


# ----------------------------------------------------------------------------- settings + audit (admin only)
@bp.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    if request.method == "POST":
        try:
            f = request.form
            services.save_settings({
                "library_name": clean_text(f.get("library_name"), "Library name", 80),
                "loan_days": clean_int(f.get("loan_days"), "Loan period", 1, 90),
                "max_loans": clean_int(f.get("max_loans"), "Books per student", 1, 20),
                "fine_per_day": clean_int(f.get("fine_per_day"), "Fine per day", 0, 500),
                "max_renewals": clean_int(f.get("max_renewals"), "Renewals", 0, 10),
                "renew_days": clean_int(f.get("renew_days"), "Renewal days", 1, 60),
                "hold_hours": clean_int(f.get("hold_hours"), "Pickup hold", 1, 240),
                "default_goal": clean_int(f.get("default_goal"), "Default goal", 1, 30),
                "low_stock": clean_int(f.get("low_stock"), "Low-stock level", 0, 20),
            })
            flash("Library rules saved. They apply to new loans straight away.", "success")
        except BusinessError as e:
            flash(str(e), "error")
        return redirect(url_for("admin.settings"))
    return render_template("admin/settings.html")


@bp.route("/audit")
@admin_required
def audit_log():
    total = scalar("SELECT COUNT(*) FROM audit_log")
    pager = paginate(total, page_arg(), 25)
    rows = query("SELECT a.*, u.username FROM audit_log a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT ? OFFSET ?", (25, pager["offset"]))
    return render_template("admin/audit.html", rows=rows, pager=pager)


import admin_catalog  # noqa: E402,F401  (registers book + category routes on this blueprint)
import admin_ops      # noqa: E402,F401  (registers desk, loans, fines routes)
