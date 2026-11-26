"""SmartShelf application factory.  Run locally with:  python app.py"""
import os
import time

import click
from flask import Flask, g, jsonify, render_template, request, session, url_for

import db
import utils
from config import Config


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    app.teardown_appcontext(db.close_db)
    if app.config.get("BEHIND_PROXY"):
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)  # real client IP for login throttling

    with app.app_context():
        created = db.init_db()
        if created and app.config["AUTO_SEED"]:
            import seed
            seed.run()

    # ---- blueprints
    from auth import bp as auth_bp, load_user
    from student import bp as student_bp
    from admin import bp as admin_bp
    from api import bp as api_bp
    for b in (auth_bp, student_bp, admin_bp, api_bp):
        app.register_blueprint(b)

    # ---- template helpers
    app.jinja_env.globals.update(cover_style=utils.cover_style, barcode_svg=utils.barcode_svg, ICONS=utils.ICONS,
                                 member_code=utils.member_code, csrf_token=utils.csrf_token)
    def qs(**changes):
        """Current URL with some query parameters changed (used by filters and pagination)."""
        args = request.args.to_dict()
        args.pop("page", None)
        for k, v in changes.items():
            if v in (None, "", False):
                args.pop(k, None)
            else:
                args[k] = v
        return url_for(request.endpoint, **{**(request.view_args or {}), **args})

    def page_url(n):
        args = request.args.to_dict()
        args["page"] = n
        return url_for(request.endpoint, **{**(request.view_args or {}), **args})

    app.jinja_env.globals.update(qs=qs, page_url=page_url)
    app.jinja_env.filters["d"] = lambda v: utils.to_date(v).strftime("%d %b %Y") if v else "-"
    app.jinja_env.filters["dt"] = lambda v: utils.to_dt(v).strftime("%d %b, %I:%M %p") if v else "-"
    app.jinja_env.filters["ago"] = _ago
    app.jinja_env.filters["inr"] = lambda v: f"Rs. {int(v or 0):,}"

    @app.context_processor
    def inject():
        import services
        unread = 0
        if g.get("user"):
            unread = db.scalar("SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0", (g.user["id"],))
        counts = {}
        if g.get("user") and g.user["role"] in ("admin", "librarian"):
            counts = {"pending": db.scalar("SELECT COUNT(*) FROM issues WHERE status='requested'"),
                      "overdue": db.scalar("SELECT COUNT(*) FROM issues WHERE status='overdue'")}
        return {"me": g.get("user"), "unread": unread, "counts": counts, "S": services.settings(), "APP_NAME": app.config["APP_NAME"],
                "demo_logins": app.config["SHOW_DEMO_LOGINS"]}

    @app.before_request
    def before():
        if request.endpoint == "static":
            return
        load_user()
        utils.check_csrf()
        # lightweight "scheduler": overdue marking, due reminders and hold expiry run at most once a minute
        last = app.extensions.get("housekeeping_at", 0)
        if time.monotonic() - last >= app.config["HOUSEKEEPING_SECONDS"]:
            app.extensions["housekeeping_at"] = time.monotonic()
            import services
            services.housekeeping()

    @app.after_request
    def secure(resp):
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: https:; "
            "frame-ancestors 'none'; form-action 'self'; base-uri 'self'")
        if request.path.startswith("/api/") or g.get("user"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    # ---- errors
    MESSAGES = {400: ("Something went wrong with that request", "Reload the page and try again."),
                403: ("You do not have access to this page", "This area is for a different type of account."),
                404: ("We could not find that page", "The book or page may have moved. Try searching the catalogue."),
                413: ("That upload is too large", "Please keep files under 2 MB."),
                429: ("Too many attempts", "Please wait a few minutes and try again."),
                500: ("Something broke on our side", "It has been logged. Please try again in a moment.")}

    def handle(err):
        code = getattr(err, "code", 500) or 500
        title, text = MESSAGES.get(code, MESSAGES[500])
        if request.path.startswith("/api/"):
            return jsonify(error=getattr(err, "description", title)), code
        detail = err.description if code == 400 and getattr(err, "description", "") else text
        return render_template("public/error.html", code=code, title=title, text=detail), code

    for c in MESSAGES:
        app.register_error_handler(c, handle)

    # ---- CLI: flask --app app init-db | seed
    @app.cli.command("init-db")
    def init_cmd():
        click.echo("Tables created." if db.init_db() else "Tables already exist.")

    @app.cli.command("seed")
    @click.option("--reset", is_flag=True, help="Wipe the database first.")
    def seed_cmd(reset):
        import seed
        seed.run(reset=reset)
        click.echo("Demo data loaded.")

    @app.cli.command("create-admin")
    @click.argument("username")
    @click.password_option()
    def create_admin_cmd(username, password):
        """Create an admin account (use this on a fresh, empty production database)."""
        import services
        services.create_user(username, password, "admin")
        db.commit()
        click.echo(f"Admin '{username}' created.")

    return app


def _ago(value):
    if not value:
        return ""
    secs = (utils.now() - utils.to_dt(value)).total_seconds()
    for limit, unit, div in ((60, "just now", 0), (3600, "min", 60), (86400, "h", 3600), (86400 * 30, "d", 86400)):
        if secs < limit:
            return unit if div == 0 else f"{int(secs // div)} {unit} ago"
    return utils.to_dt(value).strftime("%d %b %Y")


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=os.environ.get("FLASK_DEBUG") == "1")
