"""Student portal: discover, borrow, track, review, Reading DNA."""
from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import analytics
import services
from db import commit, execute, one, query, scalar, transaction
from dna import reading_dna, recommend
from search import BOOK_SELECT, fetch_books, search_books
from utils import (BusinessError, clean_int, clean_password, member_code, page_arg, paginate, safe_next, today_str)

bp = Blueprint("student", __name__, url_prefix="/student")

LOAN_SQL = ("SELECT i.*, b.title, b.author, b.shelf_location, b.category_id, c.name AS category, c.color AS category_color "
            "FROM issues i JOIN books b ON b.id=i.book_id JOIN categories c ON c.id=b.category_id ")


@bp.before_request
def guard():
    if not g.user:
        return redirect(url_for("auth.login", next=request.path))
    if g.user["role"] != "member":
        return redirect(url_for("admin.dashboard"))


def mid():
    return g.user["member_id"]


def wished_ids():
    return {r["book_id"] for r in query("SELECT book_id FROM wishlist WHERE member_id=?", (mid(),))}


def my_loans(statuses, order="i.due_date"):
    marks = ",".join("?" * len(statuses))
    rows = query(LOAN_SQL + f"WHERE i.member_id=? AND i.status IN ({marks}) ORDER BY {order}", [mid()] + list(statuses))
    return [services.decorate_loan(r) for r in rows]


def _back(default):
    return redirect(safe_next(request.form.get("next")) or default)


# ----------------------------------------------------------------------------- home
@bp.route("/")
def dashboard():
    member = one("SELECT * FROM members WHERE id=?", (mid(),))
    loans = my_loans(("issued", "overdue"))
    pickups = my_loans(("requested",), "i.hold_until")
    notes = query("SELECT * FROM announcements WHERE is_active=1 ORDER BY id DESC LIMIT 2")
    dna = reading_dna(mid())
    return render_template(
        "student/dashboard.html", member=member, loans=loans, pickups=pickups, announcements=notes, dna=dna,
        unpaid=services.unpaid_total(mid()), recs=recommend(mid(), 8), trending=analytics.trending(6),
        new_books=query(BOOK_SELECT + " ORDER BY b.id DESC LIMIT 6"), wished=wished_ids(),
        cats=analytics.category_stats(), due_soon=sum(1 for l in loans if l["days_left"] <= 2),
        slots=services.setting_int("max_loans"),
        used=len(loans) + len(pickups))


# ----------------------------------------------------------------------------- discover
@bp.route("/discover")
def discover():
    q = request.args.get("q", "")[:100]
    cat = request.args.get("category", type=int)
    avail = request.args.get("available") == "1"
    sort = request.args.get("sort", "title")
    res = search_books(q, cat, avail, sort, page_arg(), 12)
    return render_template("student/catalogue.html", q=q, cat=cat, avail=avail, sort=sort, res=res,
                           cats=analytics.category_stats(), wished=wished_ids())


@bp.route("/book/<int:book_id>")
def book(book_id):
    rows = fetch_books([book_id])
    if not rows:
        abort(404)
    b = rows[0]
    ok, why = services.eligibility(mid(), book_id)
    active = one("SELECT * FROM issues WHERE member_id=? AND book_id=? AND status IN ('requested','issued','overdue')", (mid(), book_id))
    dist = {r["rating"]: r["n"] for r in query("SELECT rating, COUNT(*) AS n FROM reviews WHERE book_id=? GROUP BY rating", (book_id,))}
    also = query("SELECT i2.book_id AS bid, COUNT(DISTINCT i2.member_id) AS n FROM issues i1 JOIN issues i2 "
                 "ON i2.member_id=i1.member_id AND i2.book_id<>i1.book_id WHERE i1.book_id=? "
                 "AND i1.status IN ('issued','overdue','returned') AND i2.status IN ('issued','overdue','returned') "
                 "GROUP BY i2.book_id ORDER BY n DESC LIMIT 6", (book_id,))
    return render_template(
        "student/book.html", b=b, eligible=ok, why=why, active=services.decorate_loan(active) if active else None,
        wait=services.waitlist_position(mid(), book_id), wished=wished_ids(),
        waiting_count=scalar("SELECT COUNT(*) FROM reservations WHERE book_id=? AND status IN ('waiting','notified')", (book_id,)),
        reviews=query("SELECT r.*, m.full_name FROM reviews r JOIN members m ON m.id=r.member_id WHERE r.book_id=? "
                      "ORDER BY r.created_at DESC LIMIT 20", (book_id,)),
        dist=dist, my_review=one("SELECT * FROM reviews WHERE book_id=? AND member_id=?", (book_id, mid())),
        has_borrowed=bool(scalar("SELECT COUNT(*) FROM issues WHERE member_id=? AND book_id=? AND status IN ('issued','overdue','returned')", (mid(), book_id))),
        similar=[x for x in query(BOOK_SELECT + " WHERE b.category_id=? AND b.id<>? ORDER BY loan_count DESC LIMIT 6", (b["category_id"], book_id))],
        also=fetch_books([r["bid"] for r in also]))


# ----------------------------------------------------------------------------- borrow flow
@bp.post("/book/<int:book_id>/borrow")
def borrow(book_id):
    try:
        iss = services.request_borrow(mid(), book_id)
    except BusinessError as e:
        flash(str(e), "error")
        return _back(url_for("student.book", book_id=book_id))
    flash("Copy reserved! Show your pickup pass at the library desk before the hold ends.", "success")
    return redirect(url_for("student.pickup_pass", issue_id=iss["id"]))


@bp.route("/pass/<int:issue_id>")
def pickup_pass(issue_id):
    rows = query(LOAN_SQL + "WHERE i.id=? AND i.member_id=?", (issue_id, mid()))
    if not rows:
        abort(404)
    return render_template("student/pass.html", loan=services.decorate_loan(rows[0]),
                           member=one("SELECT * FROM members WHERE id=?", (mid(),)))


@bp.post("/requests/<int:issue_id>/cancel")
def cancel(issue_id):
    try:
        services.cancel_request(issue_id, member_id=mid())
        flash("Request cancelled. The copy went back on the shelf.", "info")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(url_for("student.my_books", tab="pickup"))


@bp.post("/loans/<int:issue_id>/renew")
def renew(issue_id):
    try:
        due = services.renew_loan(issue_id, member_id=mid())
        flash(f"Renewed. New due date: {due}.", "success")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(url_for("student.my_books"))


@bp.post("/book/<int:book_id>/waitlist")
def waitlist_join(book_id):
    try:
        services.join_waitlist(mid(), book_id)
        flash("You are on the waitlist. We will notify you the moment a copy is back.", "success")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(url_for("student.book", book_id=book_id))


@bp.post("/waitlist/<int:res_id>/leave")
def waitlist_leave(res_id):
    try:
        services.leave_waitlist(res_id, mid())
        flash("You left the waitlist.", "info")
    except BusinessError as e:
        flash(str(e), "error")
    return _back(url_for("student.my_books", tab="waitlist"))


@bp.post("/book/<int:book_id>/wishlist")
def wishlist_toggle(book_id):
    try:
        now_on = services.toggle_wishlist(mid(), book_id)
    except BusinessError as e:
        if request.headers.get("X-Requested-With") == "fetch":
            return jsonify(error=str(e)), 404
        flash(str(e), "error")
        return redirect(url_for("student.discover"))
    if request.headers.get("X-Requested-With") == "fetch":
        return jsonify(wished=now_on)
    flash("Added to your wishlist." if now_on else "Removed from your wishlist.", "info")
    return _back(url_for("student.book", book_id=book_id))


@bp.post("/book/<int:book_id>/review")
def review(book_id):
    try:
        services.add_review(mid(), book_id, request.form.get("rating"), request.form.get("body"))
        flash("Thanks! Your review is live.", "success")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(url_for("student.book", book_id=book_id) + "#reviews")


# ----------------------------------------------------------------------------- my library
@bp.route("/my-books")
def my_books():
    tab = request.args.get("tab", "reading")
    reading = my_loans(("issued", "overdue"))
    pickups = my_loans(("requested",), "i.hold_until")
    waits = query("SELECT r.id, r.status, r.book_id, b.title, b.author, b.available_copies, c.color AS category_color FROM reservations r "
                  "JOIN books b ON b.id=r.book_id JOIN categories c ON c.id=b.category_id "
                  "WHERE r.member_id=? AND r.status IN ('waiting','notified') ORDER BY r.id", (mid(),))
    for w in waits:
        w["position"] = scalar("SELECT COUNT(*) FROM reservations WHERE book_id=? AND status IN ('waiting','notified') AND id<=?", (w["book_id"], w["id"]))
    history = query(LOAN_SQL.replace("FROM issues i", ", f.amount AS fine, f.paid AS fine_paid, f.waived AS fine_waived FROM issues i")
                    + "LEFT JOIN fines f ON f.issue_id=i.id WHERE i.member_id=? AND i.status IN ('returned','cancelled','expired') "
                      "ORDER BY i.id DESC LIMIT 50", (mid(),))
    return render_template("student/my_books.html", tab=tab, reading=reading, pickups=pickups, waits=waits, history=history,
                           unpaid=services.unpaid_total(mid()))


@bp.route("/wishlist")
def wishlist():
    rows = query(BOOK_SELECT + " JOIN wishlist w ON w.book_id=b.id WHERE w.member_id=? ORDER BY w.created_at DESC", (mid(),))
    return render_template("student/wishlist.html", books=rows, wished={r["id"] for r in rows})


@bp.route("/fines")
def fines():
    rows = query("SELECT f.*, b.title, i.due_date, i.return_date FROM fines f JOIN issues i ON i.id=f.issue_id "
                 "JOIN books b ON b.id=i.book_id WHERE f.member_id=? ORDER BY f.id DESC", (mid(),))
    running = sum(l["running_fine"] for l in my_loans(("issued", "overdue")) if l.get("is_overdue"))
    return render_template("student/fines.html", fines=rows, unpaid=services.unpaid_total(mid()), running=running)


@bp.route("/notifications")
def notifications():
    rows = query("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 60", (g.user["id"],))
    execute("UPDATE notifications SET is_read=1 WHERE user_id=? AND is_read=0", (g.user["id"],))
    commit()
    return render_template("student/notifications.html", items=rows)


@bp.route("/profile", methods=["GET", "POST"])
def profile():
    if request.method == "POST":
        try:
            if request.form.get("action") == "password":
                row = one("SELECT password_hash FROM users WHERE id=?", (g.user["id"],))
                if not check_password_hash(row["password_hash"], request.form.get("current") or ""):
                    raise BusinessError("Your current password is not correct.")
                if request.form.get("new") != request.form.get("new2"):
                    raise BusinessError("The new passwords do not match.")
                with transaction():
                    execute("UPDATE users SET password_hash=? WHERE id=?",
                            (generate_password_hash(clean_password(request.form.get("new"))), g.user["id"]))
                flash("Password changed.", "success")
            else:
                data = request.form.to_dict()
                data["interests"] = request.form.getlist("interests")
                services.update_member(mid(), data)
                flash("Profile saved. Your Reading DNA has been refreshed.", "success")
        except BusinessError as e:
            flash(str(e), "error")
        return redirect(url_for("student.profile"))
    member = one("SELECT * FROM members WHERE id=?", (mid(),))
    return render_template("student/profile.html", member=member, cats=query("SELECT id, name FROM categories ORDER BY name"),
                           mine={int(x) for x in (member["interests"] or "").split(",") if x})


@bp.route("/card")
def card():
    return render_template("student/card.html", member=one("SELECT * FROM members WHERE id=?", (mid(),)),
                           code=member_code(mid()))


@bp.route("/dna")
def dna_page():
    return render_template("student/dna.html", dna=reading_dna(mid()), recs=recommend(mid(), 8), wished=wished_ids())


@bp.post("/goal")
def set_goal():
    try:
        goal = clean_int(request.form.get("goal"), "Goal", 1, 30)
        with transaction():
            execute("UPDATE members SET monthly_goal=? WHERE id=?", (goal, mid()))
        flash("Monthly reading goal updated.", "success")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(url_for("student.dna_page"))


@bp.route("/suggest", methods=["GET", "POST"])
def suggest():
    if request.method == "POST":
        try:
            services.add_suggestion(mid(), request.form.get("title"), request.form.get("author"), request.form.get("reason"))
            flash("Thanks! The librarians will review your suggestion.", "success")
        except BusinessError as e:
            flash(str(e), "error")
        return redirect(url_for("student.suggest"))
    rows = query("SELECT * FROM suggestions WHERE member_id=? ORDER BY id DESC", (mid(),))
    return render_template("student/suggest.html", items=rows)
