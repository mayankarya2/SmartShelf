"""Demo data for SmartShelf: 10 categories, 40 books, staff, 13 students and 6 months of borrowing history.

    python seed.py --reset      wipe and reload the demo data
Demo logins:  admin / admin123   librarian / librarian123   student / student123
"""
import random
import sys
from datetime import timedelta

from werkzeug.security import generate_password_hash

import db
from utils import now, now_str, today

CATEGORIES = [("Computer Science", "CS", "#5B3DF5"), ("Software Engineering", "SE", "#2F8CFF"), ("Science", "SC", "#12B386"),
              ("Mathematics", "MA", "#F59E0B"), ("Self Help", "SH", "#F0455A"), ("Fiction", "FI", "#A855F7"),
              ("History", "HI", "#B45309"), ("Business", "BU", "#0EA5A4"), ("Biography", "BI", "#E11D74"), ("Reference", "RF", "#64748B")]

# title, author, category, year, pages, description
BOOKS = [
    ("Introduction to Algorithms", "Thomas H. Cormen", "Computer Science", 2022, 1312, "The standard university text on algorithms, from sorting to graphs and dynamic programming."),
    ("Artificial Intelligence: A Modern Approach", "Stuart Russell", "Computer Science", 2020, 1136, "A broad tour of AI: search, logic, learning and intelligent agents."),
    ("Computer Networks", "Andrew S. Tanenbaum", "Computer Science", 2010, 960, "How the internet works, layer by layer, with clear examples."),
    ("Database System Concepts", "Abraham Silberschatz", "Computer Science", 2019, 1376, "Relational design, SQL, transactions and storage explained for students."),
    ("Operating System Concepts", "Abraham Silberschatz", "Computer Science", 2018, 1278, "Processes, memory, files and scheduling, the way a modern OS handles them."),
    ("Python Crash Course", "Eric Matthes", "Computer Science", 2023, 552, "A hands-on introduction to Python with three real projects."),
    ("Deep Learning", "Ian Goodfellow", "Computer Science", 2016, 800, "The foundations of neural networks and modern machine learning."),
    ("Clean Code", "Robert C. Martin", "Software Engineering", 2008, 464, "Practical habits for writing readable, maintainable code."),
    ("The Pragmatic Programmer", "Andrew Hunt", "Software Engineering", 2019, 352, "Tips and mindset for becoming a more effective developer."),
    ("Design Patterns", "Erich Gamma", "Software Engineering", 1994, 395, "The classic catalogue of reusable object-oriented design solutions."),
    ("Refactoring", "Martin Fowler", "Software Engineering", 2018, 448, "How to improve the structure of existing code safely."),
    ("Code Complete", "Steve McConnell", "Software Engineering", 2004, 960, "A deep guide to software construction and craftsmanship."),
    ("A Brief History of Time", "Stephen Hawking", "Science", 1988, 256, "From the Big Bang to black holes, explained for everyone."),
    ("Cosmos", "Carl Sagan", "Science", 1980, 396, "A poetic journey through the universe and our place in it."),
    ("Concepts of Physics", "H. C. Verma", "Science", 1992, 450, "A favourite physics text that builds intuition before formulas."),
    ("The Selfish Gene", "Richard Dawkins", "Science", 1976, 360, "Evolution seen from the point of view of the gene."),
    ("Calculus", "James Stewart", "Mathematics", 2015, 1368, "Limits, derivatives and integrals with plenty of worked examples."),
    ("Linear Algebra Done Right", "Sheldon Axler", "Mathematics", 2015, 340, "A proof-based path through vector spaces and linear maps."),
    ("Discrete Mathematics and Its Applications", "Kenneth Rosen", "Mathematics", 2018, 1072, "Logic, sets, graphs and counting for computer science students."),
    ("Atomic Habits", "James Clear", "Self Help", 2018, 320, "Small changes, remarkable results: a practical system for better habits."),
    ("Deep Work", "Cal Newport", "Self Help", 2016, 304, "Rules for focused success in a distracted world."),
    ("The 7 Habits of Highly Effective People", "Stephen R. Covey", "Self Help", 1989, 381, "Principles for personal and professional effectiveness."),
    ("Ikigai", "Hector Garcia", "Self Help", 2016, 208, "The Japanese idea of finding a reason to get up in the morning."),
    ("The Alchemist", "Paulo Coelho", "Fiction", 1988, 208, "A shepherd's journey to follow his dream, and what he learns on the way."),
    ("Harry Potter and the Philosopher's Stone", "J. K. Rowling", "Fiction", 1997, 223, "A boy discovers he is a wizard and starts at Hogwarts."),
    ("To Kill a Mockingbird", "Harper Lee", "Fiction", 1960, 336, "Justice and childhood in a small Southern town."),
    ("The Kite Runner", "Khaled Hosseini", "Fiction", 2003, 371, "A story of friendship, guilt and redemption in Afghanistan."),
    ("1984", "George Orwell", "Fiction", 1949, 328, "A chilling vision of surveillance and control."),
    ("The Palace of Illusions", "Chitra Banerjee Divakaruni", "Fiction", 2008, 360, "The Mahabharata retold through the eyes of Draupadi."),
    ("Sapiens", "Yuval Noah Harari", "History", 2011, 443, "A brief history of humankind from the Stone Age to today."),
    ("India After Gandhi", "Ramachandra Guha", "History", 2007, 900, "The history of the world's largest democracy since 1947."),
    ("The Discovery of India", "Jawaharlal Nehru", "History", 1946, 600, "Nehru's reflections on India's past and culture."),
    ("Zero to One", "Peter Thiel", "Business", 2014, 224, "Notes on startups and how to build the future."),
    ("The Lean Startup", "Eric Ries", "Business", 2011, 336, "Build, measure, learn: a method for launching products."),
    ("Rich Dad Poor Dad", "Robert Kiyosaki", "Business", 1997, 336, "Lessons about money and building assets."),
    ("Thinking, Fast and Slow", "Daniel Kahneman", "Business", 2011, 499, "How two systems of thought shape our decisions."),
    ("Wings of Fire", "A. P. J. Abdul Kalam", "Biography", 1999, 180, "The autobiography of India's Missile Man."),
    ("Steve Jobs", "Walter Isaacson", "Biography", 2011, 656, "The life and work of Apple's co-founder."),
    ("The Story of My Experiments with Truth", "M. K. Gandhi", "Biography", 1927, 464, "Gandhi's own account of his life and principles."),
    ("Concise Oxford English Dictionary", "Oxford University Press", "Reference", 2011, 1728, "A trusted everyday English dictionary."),
]
DEPTS = ["Computer Science", "Electronics", "Mechanical", "Civil", "Management"]
STUDENTS = [("student", "Aarav Mehta"), ("riya_s", "Riya Sen"), ("rohan_g", "Rohan Gupta"), ("ishita_v", "Ishita Verma"),
            ("kabir_s", "Kabir Singh"), ("meera_i", "Meera Iyer"), ("vivaan_p", "Vivaan Patel"), ("ananya_d", "Ananya Das"),
            ("arjun_r", "Arjun Reddy"), ("sanya_k", "Sanya Kapoor"), ("dev_m", "Dev Malhotra"), ("tara_n", "Tara Nair"),
            ("yash_b", "Yash Bansal")]
TASTES = {"student": ["Computer Science", "Software Engineering", "Self Help"], "riya_s": ["Fiction", "Biography"],
          "rohan_g": ["Business", "Self Help"], "ishita_v": ["Science", "Mathematics"], "kabir_s": ["Computer Science", "Mathematics"],
          "meera_i": ["Fiction", "History"], "vivaan_p": ["Software Engineering", "Computer Science"], "ananya_d": ["Science", "Fiction"],
          "arjun_r": ["Business", "Biography"], "sanya_k": ["Self Help", "Fiction"], "dev_m": ["Computer Science", "Business"],
          "tara_n": ["History", "Biography"], "yash_b": ["Computer Science", "Software Engineering"]}


def _isbn13(n):
    body = f"978935{n:06d}"
    check = (10 - sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(body)) % 10) % 10
    return body + str(check)


def run(reset=False):
    rnd = random.Random(42)
    if reset:
        cur = db.get_db().cursor()
        for t in ("settings", "audit_log", "login_attempts", "suggestions", "announcements", "notifications", "reviews", "wishlist",
                  "reservations", "fines", "issues", "books", "members", "categories", "users"):
            cur.execute(f"DROP TABLE IF EXISTS {t}")
        db.commit()
        db.init_db(force=True)
    X = db.execute
    ts, today_d = now_str(), today()
    day = lambda n: (today_d - timedelta(days=n)).isoformat()

    cat_id = {}
    for name, prefix, color in CATEGORIES:
        cat_id[name] = X("INSERT INTO categories (name, prefix, color) VALUES (?,?,?)", (name, prefix, color))[1]
    prefix_of = {n: p for n, p, _ in CATEGORIES}

    shelf_count = {}
    for i, (title, author, cat, year, pages, desc) in enumerate(BOOKS):
        copies = rnd.choice([1, 2, 2, 3, 3, 4, 5, 6])
        shelf_count[cat] = shelf_count.get(cat, 0) + 1
        X("INSERT INTO books (isbn, title, author, publisher, pub_year, language, pages, description, category_id, total_copies, "
          "available_copies, shelf_location, added_on) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
          (_isbn13(i + 1), title, author, "", year, "English", pages, desc, cat_id[cat], copies, copies,
           f"{prefix_of[cat]}-{(shelf_count[cat] - 1) % 12 + 1:02d}", (now() - timedelta(days=200 - i * 4)).strftime("%Y-%m-%d %H:%M:%S")))
    books = db.query("SELECT id, title, author, category_id, total_copies FROM books ORDER BY id")
    by_cat = {}
    for b in books:
        by_cat.setdefault(b["category_id"], []).append(b)
    name_of = {v: k for k, v in cat_id.items()}

    # ---- staff
    for uname, pw, role in (("admin", "admin123", "admin"), ("librarian", "librarian123", "librarian")):
        X("INSERT INTO users (username, password_hash, role, created_at) VALUES (?,?,?,?)", (uname, generate_password_hash(pw), role, ts))

    # ---- students
    member = {}
    for i, (uname, full) in enumerate(STUDENTS):
        uid = X("INSERT INTO users (username, password_hash, role, created_at) VALUES (?,?,?,?)",
                (uname, generate_password_hash("student123"), "member", ts))[1]
        interests = ",".join(str(cat_id[c]) for c in TASTES[uname][:2])
        mid = X("INSERT INTO members (user_id, full_name, email, phone, enrollment_no, department, year_of_study, interests, monthly_goal, join_date) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (uid, full, f"{uname}@college.edu", f"98{rnd.randint(10000000, 99999999)}", f"BT26{1000 + i}",
                 DEPTS[i % len(DEPTS)], f"{1 + i % 4}{'st nd rd th'.split()[i % 4]} year", interests, rnd.choice([2, 3, 4]), day(190 - i * 5)))[1]
        member[uname] = (mid, uid)

    # ---- six months of history
    def pick_book(uname):
        favs = TASTES[uname]
        cat = rnd.choice(favs) if rnd.random() < 0.75 else rnd.choice(list(cat_id))
        return rnd.choice(by_cat[cat_id[cat]])

    def add_loan(mid, bid, issue_ago, status, hold=None, code=None, renew=0, late_by=0):
        issue = day(issue_ago)
        due = (today_d - timedelta(days=issue_ago) + timedelta(days=14)).isoformat()
        ret = None
        if status == "returned":
            span = (14 + late_by) if late_by else min(rnd.randint(3, 13), issue_ago)
            ret = (today_d - timedelta(days=issue_ago) + timedelta(days=span)).isoformat()
        iid = X("INSERT INTO issues (book_id, member_id, status, requested_at, pickup_code, hold_until, issue_date, due_date, return_date, "
                "renew_count, reminded, issued_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (bid, mid, status, ts if status == "requested" else None, code, hold, None if status == "requested" else issue,
                 None if status == "requested" else due, ret, renew, 0, 2, ts))[1]
        return iid, ret

    wished = set()
    for uname, (mid, uid) in member.items():
        n = rnd.randint(5, 11) if uname != "student" else 7
        used = set()
        for k in range(n):
            b = pick_book(uname)
            if b["id"] in used:
                continue
            used.add(b["id"])
            ago = int(170 - (170 / n) * k) + rnd.randint(0, 6)
            ago = max(ago, 20)
            late = rnd.choice([0, 0, 0, 0, 0, 0, 3, 6]) if uname != "student" else 0
            iid, _ = add_loan(mid, b["id"], ago, "returned", late_by=late)
            if late:
                X("INSERT INTO fines (issue_id, member_id, amount, paid, waived, created_at, paid_on) VALUES (?,?,?,?,?,?,?)",
                  (iid, mid, late * 2, 1, 0, ts, ts))
            if rnd.random() < 0.6:
                X("INSERT INTO reviews (book_id, member_id, rating, body, created_at) VALUES (?,?,?,?,?)",
                  (b["id"], mid, rnd.choice([3, 4, 4, 5, 5]), rnd.choice([
                      "Clear and well explained. Worth the loan.", "Exactly what I needed for my course.", "Could not put it down.",
                      "A bit heavy in places but rewarding.", "Recommended to my whole class.", "Great examples and exercises."]), ts))
            if rnd.random() < 0.7:
                wid = rnd.choice(by_cat[cat_id[rnd.choice(TASTES[uname])]])["id"]
                if (mid, wid) not in wished:
                    wished.add((mid, wid))
                    X("INSERT INTO wishlist (member_id, book_id, created_at) VALUES (?,?,?)", (mid, wid, ts))

    byt = {b["title"]: b for b in books}
    s_mid, s_uid = member["student"]
    # the demo student: two books out (one due in 2 days), a weekly streak, one free borrow slot, a waitlist entry
    add_loan(s_mid, byt["Clean Code"]["id"], 12, "issued")
    add_loan(s_mid, byt["Atomic Habits"]["id"], 5, "issued")
    for ago, title in ((3, "Python Crash Course"), (10, "Refactoring"), (17, "The Pragmatic Programmer")):
        add_loan(s_mid, byt[title]["id"], ago + 0, "returned")
    # two students already waiting for pickup (the librarian desk demo)
    hold = (now() + timedelta(hours=31)).strftime("%Y-%m-%d %H:%M:%S")
    add_loan(member["rohan_g"][0], byt["Deep Learning"]["id"], 0, "requested", hold=hold, code="SS-7K4Q9")
    add_loan(member["kabir_s"][0], byt["Design Patterns"]["id"], 0, "requested", hold=(now() + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M:%S"), code="SS-M3X8P")
    # another student has an unpaid fine, a loan out and a request
    r_mid, _ = member["riya_s"]
    iid, _ = add_loan(r_mid, byt["Sapiens"]["id"], 40, "returned", late_by=5)
    X("INSERT INTO fines (issue_id, member_id, amount, paid, waived, created_at) VALUES (?,?,?,?,?,?)", (iid, r_mid, 10, 0, 0, ts))
    for uname, title, ago, st in (("rohan_g", "Zero to One", 6, "issued"), ("kabir_s", "Introduction to Algorithms", 9, "issued"),
                                  ("vivaan_p", "Introduction to Algorithms", 15, "overdue"), ("dev_m", "Introduction to Algorithms", 4, "issued"),
                                  ("tara_n", "The Palace of Illusions", 2, "issued"), ("ananya_d", "Cosmos", 8, "issued"),
                                  ("yash_b", "Introduction to Algorithms", 1, "issued")):
        add_loan(member[uname][0], byt[title]["id"], ago, st)
    # a book with every copy out + waitlist, to show the waitlist feature
    db.execute("UPDATE books SET total_copies=1, available_copies=1 WHERE title='Sapiens'")
    add_loan(member["meera_i"][0], byt["Sapiens"]["id"], 5, "issued")
    X("INSERT INTO reservations (book_id, member_id, status, created_at) VALUES (?,?,?,?)", (byt["Sapiens"]["id"], s_mid, "waiting", ts))
    X("INSERT INTO reservations (book_id, member_id, status, created_at) VALUES (?,?,?,?)", (byt["Sapiens"]["id"], member["sanya_k"][0], "waiting", ts))

    # make sure total copies cover every active loan, then recompute availability
    ACT = "(SELECT COUNT(*) FROM issues i WHERE i.book_id=books.id AND i.status IN ('requested','issued','overdue'))"
    db.execute(f"UPDATE books SET total_copies = {ACT} + 1 WHERE {ACT} >= total_copies")
    db.execute("UPDATE books SET available_copies = total_copies - (SELECT COUNT(*) FROM issues i WHERE i.book_id=books.id AND i.status IN ('requested','issued','overdue'))")
    db.execute("UPDATE books SET total_copies=1, available_copies=1 WHERE title IN ('Ikigai','Design Patterns') AND (SELECT COUNT(*) FROM issues i WHERE i.book_id=books.id AND i.status IN ('requested','issued','overdue'))=0")
    db.execute("UPDATE books SET total_copies=1, available_copies=0 WHERE title='Sapiens'")

    # ---- community
    X("INSERT INTO announcements (title, body, created_at) VALUES (?,?,?)",
      ("Extended hours during exams", "The library stays open until 10 pm from Monday to Saturday through the exam fortnight.", ts))
    X("INSERT INTO announcements (title, body, created_at) VALUES (?,?,?)",
      ("New: pickup passes", "Request a book online, show your pickup pass at the desk and skip the queue.", ts))
    X("INSERT INTO suggestions (member_id, title, author, reason, status, created_at) VALUES (?,?,?,?,?,?)",
      (s_mid, "Designing Data-Intensive Applications", "Martin Kleppmann", "Great for the databases course.", "pending", ts))
    X("INSERT INTO suggestions (member_id, title, author, reason, status, created_at) VALUES (?,?,?,?,?,?)",
      (member["ishita_v"][0], "The Order of Time", "Carlo Rovelli", "Short and beautiful physics reading.", "pending", ts))
    X("INSERT INTO notifications (user_id, kind, title, body, link, created_at) VALUES (?,?,?,?,?,?)",
      (s_uid, "clock", "Due soon: Clean Code", "Return or renew by " + day(-2) + " to avoid a fine.", "/student/my-books", ts))
    X("INSERT INTO notifications (user_id, kind, title, body, link, created_at) VALUES (?,?,?,?,?,?)",
      (s_uid, "sparkles", "Your Reading DNA is ready", "See your reading personality and Smart Match picks.", "/student/dna", ts))
    db.commit()


if __name__ == "__main__":
    from app import create_app
    app = create_app({"AUTO_SEED": False})
    with app.app_context():
        run(reset="--reset" in sys.argv)
        print("Demo data loaded. Log in with admin/admin123, librarian/librarian123 or student/student123")
