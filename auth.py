"""Landing page, login (two portals), registration, logout."""
from datetime import timedelta

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

import services
from db import commit, execute, one, query, scalar
from utils import (BusinessError, audit, home_for, now, now_str, safe_next, today_str)

bp = Blueprint("auth", __name__)
MAX_FAILS, WINDOW_MIN = 5, 10


def load_user():
    g.user = None
    uid = session.get("uid")
    if uid:
        u = one("SELECT u.id, u.username, u.role, u.is_active, m.id AS member_id, m.full_name, m.status AS member_status "
                "FROM users u LEFT JOIN members m ON m.user_id=u.id WHERE u.id=?", (uid,))
        if u and u["is_active"]:
            g.user = u
        else:
            session.clear()


@bp.route("/")
def landing():
    if g.user:
        return redirect(home_for(g.user))
    stats = {"books": scalar("SELECT COUNT(*) FROM books"), "members": scalar("SELECT COUNT(*) FROM members"),
             "loans": scalar("SELECT COUNT(*) FROM issues WHERE status IN ('issued','overdue','returned')"),
             "categories": scalar("SELECT COUNT(*) FROM categories")}
    spines = query("SELECT b.title, c.color AS category_color FROM books b JOIN categories c ON c.id=b.category_id ORDER BY b.id LIMIT 17")
    return render_template("public/landing.html", stats=stats, spines=spines)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(home_for(g.user))
    portal = request.values.get("portal", "student")
    portal = portal if portal in ("student", "staff") else "student"
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()[:40]
        password = request.form.get("password") or ""
        ip = (request.remote_addr or "?")[:45]
        cutoff = (now() - timedelta(minutes=WINDOW_MIN)).strftime("%Y-%m-%d %H:%M:%S")
        fails = scalar("SELECT COUNT(*) FROM login_attempts WHERE username=? AND ip=? AND attempted_at>=?", (username, ip, cutoff))
        if fails >= MAX_FAILS:
            resp = current_app.make_response(render_template(
                "public/login.html", portal=portal, error="Too many failed attempts. Please wait a few minutes and try again."))
            resp.status_code = 429
            resp.headers["Retry-After"] = str(WINDOW_MIN * 60)
            return resp
        user = one("SELECT * FROM users WHERE username=?", (username,))
        good = bool(user and user["is_active"] and check_password_hash(user["password_hash"], password))
        if not good:
            execute("INSERT INTO login_attempts (username, ip, attempted_at) VALUES (?,?,?)", (username, ip, now_str()))
            execute("DELETE FROM login_attempts WHERE attempted_at < ?", ((now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),))
            commit()
            return render_template("public/login.html", portal=portal, error="Wrong username or password.", username=username), 401
        is_staff = user["role"] in ("admin", "librarian")
        if (portal == "staff") != is_staff:
            return render_template("public/login.html", portal=portal, username=username, error=(
                "This is a student account. Use the Student tab." if portal == "staff"
                else "This is a staff account. Use the Staff tab.")), 403
        execute("DELETE FROM login_attempts WHERE username=? AND ip=?", (username, ip))
        commit()
        session.clear()
        session["uid"] = user["id"]
        session.permanent = True
        g.user = {"id": user["id"], "role": user["role"]}
        audit("login", username)
        commit()
        return redirect(safe_next(request.args.get("next")) or home_for(user))
    return render_template("public/login.html", portal=portal)


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(home_for(g.user))
    cats = query("SELECT id, name FROM categories ORDER BY name")
    if request.method == "POST":
        data = request.form.to_dict()
        data["interests"] = request.form.getlist("interests")
        if request.form.get("password") != request.form.get("password2"):
            return render_template("public/register.html", cats=cats, form=data, error="The two passwords do not match."), 400
        try:
            services.create_member(data)
        except BusinessError as e:
            return render_template("public/register.html", cats=cats, form=data, error=str(e)), 400
        flash("Account created. Log in to start borrowing.", "success")
        return redirect(url_for("auth.login"))
    return render_template("public/register.html", cats=cats, form={"interests": []})


@bp.post("/logout")
def logout():
    if g.user:
        audit("logout", g.user["username"])
        commit()
    session.clear()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))
