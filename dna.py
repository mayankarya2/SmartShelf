"""SmartShelf Reading DNA: the signature feature.

From a student's borrowing history, wishlist, reviews and chosen interests it builds
  * a genre-affinity profile (drawn as a radar chart),
  * a reading personality, XP level, weekly streak and badges (gamification),
  * "Smart Match" book recommendations, each with a match % and a plain-language reason.
Recommendations combine content signals (genre, author, rating) with collaborative signals
("students who borrowed what you borrowed also borrowed ..."). No external AI service needed.
"""
import math
from collections import Counter
from datetime import timedelta

from db import one, query, scalar
from search import BOOK_SELECT
from utils import to_date, today, today_str

LEVELS = [(0, "Page Starter"), (100, "Bookmark Keeper"), (250, "Shelf Explorer"),
          (500, "Chapter Chaser"), (900, "Knowledge Seeker"), (1400, "Library Legend")]

ARCHETYPES = {
    "Computer Science": ("The Code Whisperer", "💻", "You think in algorithms and systems. Machines make sense to you."),
    "Software Engineering": ("The Craftsperson", "🛠️", "You care how software is built, not just that it runs."),
    "Science": ("The Cosmic Thinker", "🔭", "You chase big questions about nature, space and life."),
    "Mathematics": ("The Pattern Hunter", "🧩", "You enjoy proofs, structure and the beauty of numbers."),
    "Self Help": ("The Growth Seeker", "🌱", "You read to improve: habits, focus and a better you."),
    "Fiction": ("The Story Wanderer", "🧭", "You travel through other lives and worlds, one chapter at a time."),
    "History": ("The Time Traveller", "🏛️", "You look to the past to understand the present."),
    "Business": ("The Venture Mind", "🚀", "You read like a founder: ideas, markets and decisions."),
    "Biography": ("The Life Collector", "🎭", "You learn best from the lives of remarkable people."),
    "Reference": ("The Fact Hunter", "🔎", "You like knowing where to find the right answer."),
}
DEFAULT_ARCHETYPE = ("The Curious Reader", "📖", "Your story is just starting. Borrow a few books and your Reading DNA will take shape.")

BADGES = [
    ("first", "First chapter", "📖", "Borrow your first book", "loans", 1),
    ("worm", "Bookworm", "🐛", "Borrow 5 books", "loans", 5),
    ("scholar", "Scholar", "🎓", "Borrow 15 books", "loans", 15),
    ("clock", "Clockwork", "⏱️", "Return 3 books on time, never late", "on_time_clean", 3),
    ("hopper", "Genre hopper", "🧭", "Read from 4 different categories", "categories", 4),
    ("critic", "Critic", "✍️", "Write 3 reviews", "reviews", 3),
    ("keeper", "Wishlist keeper", "💝", "Save 5 books to your wishlist", "wishlist", 5),
    ("roll", "On a roll", "🔥", "Borrow in 3 weeks in a row", "streak", 3),
]


def level_info(xp):
    idx = max(i for i, (t, _) in enumerate(LEVELS) if xp >= t)
    cur = LEVELS[idx]
    nxt = LEVELS[idx + 1] if idx + 1 < len(LEVELS) else None
    pct = 100 if not nxt else int((xp - cur[0]) / (nxt[0] - cur[0]) * 100)
    return {"level": idx + 1, "name": cur[1], "xp": xp, "next_name": nxt[1] if nxt else None,
            "next_at": nxt[0] if nxt else None, "pct": pct}


def week_streak(dates):
    wk = lambda d: tuple(d.isocalendar())[:2]
    weeks = {wk(to_date(d)) for d in dates}
    d = today()
    if wk(d) not in weeks:
        d -= timedelta(days=7)
    n = 0
    while wk(d) in weeks:
        n += 1
        d -= timedelta(days=7)
    return n


def _inputs(member_id):
    loans = query("SELECT i.*, b.title, b.author, b.category_id, c.name AS category FROM issues i "
                  "JOIN books b ON b.id=i.book_id JOIN categories c ON c.id=b.category_id "
                  "WHERE i.member_id=? AND i.status IN ('issued','overdue','returned')", (member_id,))
    wish = query("SELECT b.id, b.author, b.category_id FROM wishlist w JOIN books b ON b.id=w.book_id WHERE w.member_id=?", (member_id,))
    reviews = query("SELECT r.rating, r.book_id, b.author, b.category_id FROM reviews r JOIN books b ON b.id=r.book_id WHERE r.member_id=?", (member_id,))
    member = one("SELECT * FROM members WHERE id=?", (member_id,))
    interests = [int(x) for x in (member["interests"] or "").split(",") if x]
    return member, loans, wish, reviews, interests


def reading_dna(member_id):
    member, loans, wish, reviews, interests = _inputs(member_id)
    cats = {r["id"]: r for r in query("SELECT id, name, color FROM categories ORDER BY name")}

    weight = Counter()
    for l in loans:
        weight[l["category_id"]] += 3
    for w in wish:
        weight[w["category_id"]] += 1
    for r in reviews:
        if r["rating"] >= 4:
            weight[r["category_id"]] += 2
    for cid in interests:
        weight[cid] += 2

    top = [cid for cid, _ in weight.most_common(6) if cid in cats]
    for cid in sorted(cats, key=lambda c: -scalar("SELECT COUNT(*) FROM books WHERE category_id=?", (c,))):
        if len(top) >= 5:
            break
        if cid not in top:
            top.append(cid)
    peak = max(weight.values()) if weight else 1
    radar = [{"label": cats[c]["name"], "value": int(round(weight.get(c, 0) / peak * 100)), "color": cats[c]["color"]} for c in top]

    returned = [l for l in loans if l["status"] == "returned"]
    on_time = sum(1 for l in returned if l["return_date"] <= l["due_date"])
    late = len(returned) - on_time
    distinct = len({l["category_id"] for l in loans})
    stats = {"loans": len(loans), "returned": len(returned), "on_time": on_time, "late": late,
             "reviews": len(reviews), "wishlist": len(wish), "categories": distinct,
             "streak": week_streak([l["issue_date"] for l in loans if l["issue_date"]])}
    stats["on_time_clean"] = on_time if late == 0 else 0
    month = today_str()[:7]
    stats["this_month"] = sum(1 for l in loans if (l["issue_date"] or "")[:7] == month)

    xp = len(loans) * 50 + on_time * 25 + len(reviews) * 15 + len(wish) * 5
    lvl = level_info(xp)

    lead = cats[top[0]]["name"] if weight and top else None
    name, emoji, blurb = ARCHETYPES.get(lead, DEFAULT_ARCHETYPE) if lead else DEFAULT_ARCHETYPE
    traits = []
    if len(loans) >= 4 and distinct >= 4:
        traits.append("Explorer: you read widely")
    elif len(loans) >= 3 and Counter(l["category_id"] for l in loans).most_common(1)[0][1] / len(loans) >= 0.6:
        traits.append("Deep diver: you stay with a subject")
    if len(returned) >= 2 and late == 0:
        traits.append("Always on time")
    if stats["streak"] >= 2:
        traits.append(f"{stats['streak']}-week streak")
    if stats["reviews"] >= 2:
        traits.append("Thoughtful reviewer")

    badges = []
    for key, bname, icon, desc, stat, target in BADGES:
        have = min(stats[stat], target)
        badges.append({"key": key, "name": bname, "icon": icon, "desc": desc, "have": have,
                       "target": target, "earned": stats[stat] >= target})

    months, counts = [], Counter((l["issue_date"] or "")[:7] for l in loans)
    d = today().replace(day=1)
    keys = []
    for _ in range(6):
        keys.append(d.strftime("%Y-%m"))
        d = (d - timedelta(days=1)).replace(day=1)
    keys.reverse()
    monthly = [{"label": to_date(k + "-01").strftime("%b"), "value": counts.get(k, 0)} for k in keys]

    goal = member["monthly_goal"] or 2
    return {"archetype": name, "emoji": emoji, "blurb": blurb, "traits": traits, "radar": radar,
            "stats": stats, "xp": xp, "level": lvl, "badges": badges, "monthly": monthly,
            "goal": goal, "goal_pct": min(100, int(stats["this_month"] / max(1, goal) * 100)),
            "has_history": bool(loans or interests or wish)}


def recommend(member_id, limit=8):
    """Smart Match: ranked books with a match percentage and the reasons behind it."""
    member, loans, wish, reviews, interests = _inputs(member_id)
    weight = Counter()
    for l in loans:
        weight[l["category_id"]] += 3
    for w in wish:
        weight[w["category_id"]] += 1
    for r in reviews:
        if r["rating"] >= 4:
            weight[r["category_id"]] += 2
    for cid in interests:
        weight[cid] += 2
    peak = max(weight.values()) if weight else 0

    seen = {l["book_id"] for l in loans}
    seen |= {r["book_id"] for r in query("SELECT book_id FROM issues WHERE member_id=? AND status='requested'", (member_id,))}
    liked_authors = {}
    for l in loans:
        liked_authors.setdefault(l["author"], l["title"])
    cat_names = {r["id"]: r["name"] for r in query("SELECT id, name FROM categories")}

    co = Counter()
    if seen:
        marks = ",".join("?" * len(seen))
        rows = query(f"SELECT i2.book_id AS bid, COUNT(DISTINCT i2.member_id) AS n FROM issues i1 "
                     f"JOIN issues i2 ON i2.member_id = i1.member_id AND i2.book_id <> i1.book_id "
                     f"WHERE i1.member_id <> ? AND i1.book_id IN ({marks}) "
                     f"AND i1.status IN ('issued','overdue','returned') AND i2.status IN ('issued','overdue','returned') "
                     f"GROUP BY i2.book_id", [member_id] + list(seen))
        co = Counter({r["bid"]: r["n"] for r in rows})

    books = query(BOOK_SELECT + " WHERE b.total_copies > 0")
    max_loans = max([b["loan_count"] for b in books] + [1])
    out = []
    for b in books:
        if b["id"] in seen:
            continue
        s_cat = (weight.get(b["category_id"], 0) / peak) if peak else 0
        s_author = 1 if b["author"] in liked_authors else 0
        s_co = min(1, co.get(b["id"], 0) / 3)
        s_rate = (b["avg_rating"] / 5) if b["review_count"] else 0.6
        s_pop = math.log(1 + b["loan_count"]) / math.log(1 + max_loans)
        s_av = 1 if b["available_copies"] > 0 else 0
        score = 0.40 * s_cat + 0.20 * s_author + 0.20 * s_co + 0.10 * s_rate + 0.05 * s_pop + 0.05 * s_av
        why = []
        if s_cat >= 0.5:
            why.append(f"You enjoy {cat_names.get(b['category_id'], 'this subject')}")
        if s_author:
            why.append(f"Same author as {liked_authors[b['author']]}")
        if co.get(b["id"]):
            why.append(f"{co[b['id']]} reader{'s' if co[b['id']] > 1 else ''} of your books also borrowed this")
        if b["review_count"] and b["avg_rating"] >= 4.3:
            why.append(f"Rated {b['avg_rating']:.1f} out of 5")
        if not why:
            why.append("Popular on campus" if b["loan_count"] else "New on the shelf")
        b["match"] = max(35, min(99, int(round(35 + score * 70))))
        b["why"] = why[:2]
        b["score"] = score
        out.append(b)
    out.sort(key=lambda b: (-b["score"], b["title"]))
    return out[:limit]
