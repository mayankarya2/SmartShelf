"""Small JSON API (used by the live search box and handy for Postman demos).
Send the session cookie; POST requests also need the X-CSRF-Token header (GET /api/csrf)."""
from flask import Blueprint, g, jsonify, request

import analytics
import services
from db import one, query, scalar
from search import fetch_books, search_books, suggest
from utils import BusinessError, csrf_token, login_required, member_required, page_arg, staff_required

bp = Blueprint("api", __name__, url_prefix="/api")


def _book(b):
    keep = ("id", "isbn", "title", "author", "category", "publisher", "pub_year", "total_copies", "available_copies",
            "shelf_location", "avg_rating", "loan_count")
    return {k: b[k] for k in keep}


@bp.get("/csrf")
@login_required
def csrf():
    return jsonify(csrf_token=csrf_token())


@bp.get("/search/suggest")
@login_required
def api_suggest():
    return jsonify(results=suggest(request.args.get("q", "")))


@bp.get("/books")
@login_required
def api_books():
    res = search_books(request.args.get("q", ""), request.args.get("category", type=int), request.args.get("available") == "1",
                       request.args.get("sort", "title"), page_arg(), min(request.args.get("limit", 12, type=int), 50))
    return jsonify(books=[_book(b) for b in res["books"]], fuzzy=res["fuzzy"], page=res["pager"]["page"],
                   pages=res["pager"]["pages"], total=res["pager"]["total"])


@bp.get("/books/<int:book_id>")
@login_required
def api_book(book_id):
    rows = fetch_books([book_id])
    return (jsonify(_book(rows[0])) if rows else (jsonify(error="Book not found"), 404))


@bp.get("/my/issues")
@member_required
def api_my_issues():
    rows = query("SELECT i.id, i.status, i.issue_date, i.due_date, i.return_date, i.pickup_code, i.renew_count, i.hold_until, b.title FROM issues i "
                 "JOIN books b ON b.id=i.book_id WHERE i.member_id=? ORDER BY i.id DESC LIMIT 100", (g.user["member_id"],))
    return jsonify(issues=[services.decorate_loan(r) for r in rows], unpaid_fines=services.unpaid_total(g.user["member_id"]))


@bp.get("/analytics")
@staff_required
def api_analytics():
    return jsonify(kpis=analytics.kpis(), monthly=analytics.monthly_loans(6), top_books=analytics.top_books(10),
                   loans_by_category=analytics.loans_by_category(), restock=analytics.restock_suggestions(10))


@bp.post("/issues")
@staff_required
def api_issue():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="Send a JSON object with book_id and member_id."), 400
    try:
        iss = services.issue_direct(int(data.get("member_id", 0)), int(data.get("book_id", 0)))
        return jsonify(issue=iss), 201
    except (ValueError, TypeError):
        return jsonify(error="book_id and member_id must be whole numbers."), 400
    except BusinessError as e:
        return jsonify(error=str(e)), 409


@bp.post("/issues/<int:issue_id>/return")
@staff_required
def api_return(issue_id):
    try:
        r = services.return_book(issue_id)
        return jsonify(returned=True, days_late=r["days_late"], fine=r["fine"])
    except BusinessError as e:
        return jsonify(error=str(e)), 409


@bp.get("/notifications/count")
@login_required
def api_notif_count():
    return jsonify(unread=scalar("SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0", (g.user["id"],)))
