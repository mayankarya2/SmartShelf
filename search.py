"""Catalogue search: fast normal search first, typo-tolerant fuzzy fallback second."""
import re
from difflib import SequenceMatcher

from db import query
from utils import paginate

BOOK_SELECT = """
SELECT b.*, c.name AS category, c.color AS category_color, c.prefix AS category_prefix,
  (SELECT COALESCE(AVG(r.rating), 0) FROM reviews r WHERE r.book_id = b.id) AS avg_rating,
  (SELECT COUNT(*) FROM reviews r WHERE r.book_id = b.id) AS review_count,
  (SELECT COUNT(*) FROM issues i WHERE i.book_id = b.id
     AND i.status IN ('issued','overdue','returned')) AS loan_count
FROM books b JOIN categories c ON c.id = b.category_id
"""

SORTS = {
    "title": "b.title ASC",
    "newest": "b.id DESC",
    "popular": "loan_count DESC, b.title ASC",
    "rating": "avg_rating DESC, review_count DESC, b.title ASC",
    "available": "b.available_copies DESC, b.title ASC",
}

MAX_QUERY_LEN, MAX_WORDS = 100, 8
THRESHOLD_WORD, THRESHOLD_AVG = 0.70, 0.78


def tokens_of(q):
    q = re.sub(r"[%_\\]", "", (q or "")[:MAX_QUERY_LEN]).lower()
    return q.split()[:MAX_WORDS]


def fetch_books(ids):
    """Full book rows for the given ids, in the same order."""
    ids = list(ids)
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    rows = {r["id"]: r for r in query(BOOK_SELECT + f" WHERE b.id IN ({marks})", ids)}
    return [rows[i] for i in ids if i in rows]


def _filters(category_id, available_only):
    where, params = [], []
    if category_id:
        where.append("b.category_id = ?")
        params.append(category_id)
    if available_only:
        where.append("b.available_copies > 0")
    return where, params


def _normal(tokens, where, params):
    where, params = list(where), list(params)
    for t in tokens:
        like = f"%{t}%"
        where.append("(LOWER(b.title) LIKE ? OR LOWER(b.author) LIKE ? OR b.isbn LIKE ? "
                     "OR LOWER(c.name) LIKE ? OR LOWER(b.publisher) LIKE ?)")
        params += [like] * 5
    return where, params


# ----------------------------------------------------------------------------- fuzzy
def _word_score(sm, typed, word):
    if typed == word:
        return 1.0
    if len(typed) >= 3 and typed in word:
        return 0.9
    sm.set_seq1(word)
    if sm.real_quick_ratio() < THRESHOLD_WORD or sm.quick_ratio() < THRESHOLD_WORD:
        return 0.0
    return sm.ratio()


def fuzzy_rank(tokens, rows):
    """Score every book by similarity to what was typed. Returns [(book_id, score)] best first.

    A book is kept only if every typed word scores >= 0.70 and the average is >= 0.78.
    Each typed word is compared once with every *distinct* catalogue word, not once per book.
    """
    vocab = set()
    book_words = []
    for r in rows:
        words = set(re.findall(r"[a-z0-9]+", f"{r['title']} {r['author']} {r['category']}".lower()))
        book_words.append((r["id"], words))
        vocab |= words
    table = {}
    for t in tokens:
        sm = SequenceMatcher(None)
        sm.set_seq2(t)
        table[t] = {w: _word_score(sm, t, w) for w in vocab}
    ranked = []
    for bid, words in book_words:
        scores = []
        for t in tokens:
            best = max((table[t][w] for w in words), default=0.0)
            if best < THRESHOLD_WORD:
                break
            scores.append(best)
        else:
            avg = sum(scores) / len(scores)
            if avg >= THRESHOLD_AVG:
                ranked.append((bid, avg))
    return sorted(ranked, key=lambda x: (-x[1], x[0]))


def search_books(q="", category_id=None, available_only=False, sort="title", page=1, per_page=12, extra=None):
    """Returns dict(books, pager, fuzzy, did_you_mean, tokens)."""
    tokens = tokens_of(q)
    base_where, base_params = _filters(category_id, available_only)
    if extra:
        base_where, base_params = base_where + extra[0], base_params + extra[1]
    order = SORTS.get(sort, SORTS["title"])
    where, params = _normal(tokens, base_where, base_params)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = query("SELECT COUNT(*) AS n FROM books b JOIN categories c ON c.id=b.category_id" + clause, params)[0]["n"]
    fuzzy, did_you_mean = False, None

    if total == 0 and tokens:
        cw = (" WHERE " + " AND ".join(base_where)) if base_where else ""
        rows = query("SELECT b.id, b.title, b.author, c.name AS category FROM books b "
                     "JOIN categories c ON c.id=b.category_id" + cw, base_params)
        ranked = fuzzy_rank(tokens, rows)
        if ranked:
            fuzzy = True
            pager = paginate(len(ranked), page, per_page)
            ids = [bid for bid, _ in ranked[pager["offset"]: pager["offset"] + per_page]]
            books = fetch_books(ids)
            did_you_mean = books[0]["title"] if books else None
            return {"books": books, "pager": pager, "fuzzy": True, "did_you_mean": did_you_mean, "tokens": tokens}

    pager = paginate(total, page, per_page)
    books = query(BOOK_SELECT + clause + f" ORDER BY {order} LIMIT ? OFFSET ?", params + [per_page, pager["offset"]])
    return {"books": books, "pager": pager, "fuzzy": fuzzy, "did_you_mean": did_you_mean, "tokens": tokens}


def suggest(q, limit=6):
    """Live search-box suggestions: substring matches first, fuzzy matches if there are none."""
    tokens = tokens_of(q)
    if not tokens:
        return []
    where, params = _normal(tokens, [], [])
    rows = query("SELECT b.id, b.title, b.author, c.name AS category FROM books b JOIN categories c "
                 "ON c.id=b.category_id WHERE " + " AND ".join(where) + " ORDER BY b.title LIMIT ?",
                 params + [limit])
    if rows:
        return rows
    allrows = query("SELECT b.id, b.title, b.author, c.name AS category FROM books b JOIN categories c ON c.id=b.category_id")
    by_id = {r["id"]: r for r in allrows}
    return [by_id[i] for i, _ in fuzzy_rank(tokens, allrows)[:limit]]
