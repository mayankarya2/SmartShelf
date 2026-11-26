"""Staff: book catalogue (CRUD, CSV import/export) and categories."""
import csv
import io
import re

from flask import abort, flash, redirect, render_template, request, url_for

import services
from admin import bp, csv_response
from db import execute, one, query, scalar, transaction
from search import BOOK_SELECT, fetch_books, search_books
from utils import BusinessError, audit, clean_int, clean_text, page_arg


@bp.route("/books")
def books():
    q = request.args.get("q", "")[:100]
    cat = request.args.get("category", type=int)
    stock = request.args.get("stock", "")
    extra = None
    if stock == "out":
        extra = (["b.available_copies = 0 AND b.total_copies > 0"], [])
    elif stock == "low":
        extra = (["b.available_copies <= ? AND b.total_copies > 0"], [services.setting_int("low_stock")])
    res = search_books(q, cat, False, request.args.get("sort", "title"), page_arg(), 15, extra)
    return render_template("admin/books.html", q=q, cat=cat, stock=stock, sort=request.args.get("sort", "title"), res=res,
                           cats=query("SELECT id, name FROM categories ORDER BY name"))


def _form(book=None, status=200):
    return render_template("admin/book_form.html", book=book or {}, cats=query("SELECT id, name FROM categories ORDER BY name")), status


@bp.route("/books/new", methods=["GET", "POST"])
def book_new():
    if request.method == "POST":
        try:
            bid = services.create_book(request.form)
            flash("Book added to the catalogue.", "success")
            return redirect(url_for("admin.books", q=request.form.get("title")))
        except BusinessError as e:
            flash(str(e), "error")
            return _form(request.form.to_dict(), 400)
    return _form({"total_copies": 1, "language": "English"})


@bp.route("/books/<int:book_id>/edit", methods=["GET", "POST"])
def book_edit(book_id):
    book = one("SELECT * FROM books WHERE id=?", (book_id,))
    if not book:
        abort(404)
    if request.method == "POST":
        try:
            services.update_book(book_id, request.form)
            flash("Changes saved.", "success")
            return redirect(url_for("admin.books", q=request.form.get("title")))
        except BusinessError as e:
            flash(str(e), "error")
            data = request.form.to_dict()
            data["id"], data["available_copies"] = book_id, book["available_copies"]
            return _form(data, 400)
    return _form(book)


@bp.post("/books/<int:book_id>/delete")
def book_delete(book_id):
    try:
        services.delete_book(book_id)
        flash("Book deleted.", "info")
    except BusinessError as e:
        flash(str(e), "error")
    return redirect(url_for("admin.books"))


@bp.post("/books/import")
def book_import():
    f = request.files.get("file")
    if not f or not f.filename.lower().endswith(".csv"):
        flash("Choose a .csv file.", "error")
        return redirect(url_for("admin.books"))
    try:
        text = f.stream.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        flash("The file must be UTF-8 text.", "error")
        return redirect(url_for("admin.books"))
    reader = csv.DictReader(io.StringIO(text))
    cats = {r["name"].lower(): r["id"] for r in query("SELECT id, name FROM categories")}
    added, errors = 0, []
    for n, row in enumerate(reader, start=2):
        if n > 2001:
            errors.append("Stopped at 2000 rows.")
            break
        row = {k.strip().lower(): (v or "") for k, v in row.items() if k}
        try:
            name = clean_text(row.get("category"), "Category", 60)
            if name.lower() not in cats:
                with transaction():
                    _, cid = execute("INSERT INTO categories (name, prefix, color) VALUES (?,?,?)",
                                     (name, re.sub(r"[^A-Z]", "", name.upper())[:2] or "XX", "#5B3DF5"))
                cats[name.lower()] = cid
            row["category_id"] = cats[name.lower()]
            row.setdefault("total_copies", "1")
            services.create_book(row)
            added += 1
        except BusinessError as e:
            errors.append(f"Row {n}: {e}")
    flash(f"Imported {added} book(s)." + (f" {len(errors)} row(s) skipped." if errors else ""), "success" if added else "error")
    for e in errors[:5]:
        flash(e, "warning")
    return redirect(url_for("admin.books"))


# ----------------------------------------------------------------------------- categories
@bp.route("/categories", methods=["GET", "POST"])
def categories():
    if request.method == "POST":
        try:
            name = clean_text(request.form.get("name"), "Name", 60)
            prefix = re.sub(r"[^A-Z]", "", clean_text(request.form.get("prefix"), "Shelf prefix", 4).upper())
            color = request.form.get("color", "#5B3DF5")
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", color) or len(prefix) < 2:
                raise BusinessError("Use a 2 to 4 letter shelf prefix and a valid colour.")
            cid = request.form.get("id", type=int)
            with transaction():
                if cid:
                    execute("UPDATE categories SET name=?, prefix=?, color=? WHERE id=?", (name, prefix, color, cid))
                else:
                    if scalar("SELECT COUNT(*) FROM categories WHERE name=?", (name,)):
                        raise BusinessError("That category already exists.")
                    execute("INSERT INTO categories (name, prefix, color) VALUES (?,?,?)", (name, prefix, color))
                audit("category_saved", name)
            flash("Category saved.", "success")
        except BusinessError as e:
            flash(str(e), "error")
        return redirect(url_for("admin.categories"))
    rows = query("SELECT c.*, (SELECT COUNT(*) FROM books b WHERE b.category_id=c.id) AS titles FROM categories c ORDER BY c.name")
    return render_template("admin/categories.html", rows=rows)


@bp.post("/categories/<int:cid>/delete")
def category_delete(cid):
    if scalar("SELECT COUNT(*) FROM books WHERE category_id=?", (cid,)):
        flash("Move or delete the books in this category first.", "error")
    else:
        with transaction():
            execute("DELETE FROM categories WHERE id=?", (cid,))
            audit("category_deleted", f"#{cid}")
        flash("Category deleted.", "info")
    return redirect(url_for("admin.categories"))
