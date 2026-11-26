"""SmartShelf test suite.  Run:  python -m unittest discover -s tests -v
Every test starts from a fresh copy of the seeded demo database, so tests cannot affect each other."""
import io
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db  # noqa: E402
import services  # noqa: E402
from app import create_app  # noqa: E402
from utils import BusinessError, to_date, today  # noqa: E402

TEMPLATE_DIR = tempfile.mkdtemp()
TEMPLATE_DB = os.path.join(TEMPLATE_DIR, "template.db")


def setUpModule():
    create_app({"SQLITE_PATH": TEMPLATE_DB, "AUTO_SEED": True})


def tearDownModule():
    shutil.rmtree(TEMPLATE_DIR, ignore_errors=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        path = os.path.join(self.dir, "t.db")
        shutil.copy(TEMPLATE_DB, path)
        self.app = create_app({"SQLITE_PATH": path, "TESTING": True, "HOUSEKEEPING_SECONDS": 0})
        self.c = self.app.test_client()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    # ---- helpers
    def client(self):
        return self.app.test_client()

    def login(self, user="student", pw="student123", portal="student", c=None):
        c = c or self.c
        c.get("/login")
        with c.session_transaction() as s:
            s["_csrf"] = "tok"
        r = c.post("/login", data={"username": user, "password": pw, "portal": portal, "csrf_token": "tok"})
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True)[:200])
        return c

    def staff(self, user="librarian", pw="librarian123"):
        return self.login(user, pw, "staff", self.client())

    def post(self, url, c=None, **data):
        c = c or self.c
        with c.session_transaction() as s:
            s["_csrf"] = "tok"
        data["csrf_token"] = "tok"
        return c.post(url, data=data, follow_redirects=False)

    def q(self, sql, params=()):
        with self.app.app_context():
            return db.query(sql, params)

    def run_sql(self, sql, params=()):
        with self.app.app_context():
            db.execute(sql, params)
            db.commit()

    def book(self, title):
        return self.q("SELECT * FROM books WHERE title=?", (title,))[0]

    def member(self, username):
        return self.q("SELECT m.* FROM members m JOIN users u ON u.id=m.user_id WHERE u.username=?", (username,))[0]

    def loan(self, issue_id):
        return self.q("SELECT * FROM issues WHERE id=?", (issue_id,))[0]

    def svc(self, fn, *a, **k):
        with self.app.app_context():
            return fn(*a, **k)


class AuthAndSecurity(Base):
    def test_student_login_goes_to_student_portal(self):
        r = self.c.get("/student/")
        self.assertEqual(r.status_code, 302)
        self.login()
        self.assertIn(b"Hello, Aarav", self.c.get("/student/").data)

    def test_staff_login_goes_to_console(self):
        c = self.staff()
        self.assertIn(b"Dashboard", c.get("/admin/").data)

    def test_wrong_password_rejected(self):
        self.c.get("/login")
        r = self.post("/login", username="student", password="nope", portal="student")
        self.assertEqual(r.status_code, 401)

    def test_student_cannot_use_staff_tab_and_vice_versa(self):
        self.c.get("/login")
        self.assertEqual(self.post("/login", username="student", password="student123", portal="staff").status_code, 403)
        self.assertEqual(self.post("/login", username="admin", password="admin123", portal="student").status_code, 403)

    def test_students_blocked_from_staff_console(self):
        self.login()
        for url in ("/admin/", "/admin/books", "/admin/desk", "/admin/fines", "/admin/settings", "/admin/export/loans.csv"):
            self.assertEqual(self.c.get(url).status_code, 403, url)

    def test_staff_redirected_away_from_student_portal(self):
        c = self.staff()
        self.assertEqual(c.get("/student/").status_code, 302)

    def test_librarian_cannot_open_admin_only_pages(self):
        c = self.staff()
        for url in ("/admin/settings", "/admin/staff", "/admin/audit"):
            self.assertEqual(c.get(url).status_code, 403, url)
        self.assertEqual(c.get("/admin/desk").status_code, 200)

    def test_csrf_token_required(self):
        self.login()
        r = self.c.post("/student/book/1/wishlist", data={})
        self.assertEqual(r.status_code, 400)

    def test_login_throttling_locks_after_five_failures(self):
        self.c.get("/login")
        for _ in range(5):
            self.assertEqual(self.post("/login", username="student", password="x", portal="student").status_code, 401)
        r = self.post("/login", username="student", password="student123", portal="student")
        self.assertEqual(r.status_code, 429)
        self.assertIn("Retry-After", r.headers)

    def test_security_headers_present(self):
        r = self.c.get("/login")
        for h in ("X-Frame-Options", "X-Content-Type-Options", "Content-Security-Policy", "Referrer-Policy"):
            self.assertIn(h, r.headers)
        self.assertIn("script-src 'self'", r.headers["Content-Security-Policy"])

    def test_registration_creates_student_who_can_log_in(self):
        self.c.get("/register")
        r = self.post("/register", full_name="Test Reader", username="tester1", password="secret1", password2="secret1",
                      email="t1@x.com", interests="1")
        self.assertEqual(r.status_code, 302)
        self.login("tester1", "secret1")
        self.assertEqual(self.c.get("/student/").status_code, 200)

    def test_registration_validates_input(self):
        self.c.get("/register")
        r = self.post("/register", full_name="X", username="a b", password="secret1", password2="secret1")
        self.assertEqual(r.status_code, 400)
        r = self.post("/register", full_name="Valid Name", username="student", password="secret1", password2="secret1")
        self.assertEqual(r.status_code, 400)  # username taken

    def test_sql_injection_text_is_harmless(self):
        self.login()
        before = self.q("SELECT COUNT(*) n FROM books")[0]["n"]
        r = self.c.get("/student/discover?q=x'%20OR%20'1'='1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.q("SELECT COUNT(*) n FROM books")[0]["n"], before)

    def test_html_in_titles_is_escaped(self):
        c = self.staff()
        r = self.post("/admin/books/new", c=c, title="<script>alert(1)</script>", author="A", isbn="9781234567897", category_id="1", total_copies="1")
        self.assertEqual(r.status_code, 302)
        self.login()
        page = self.c.get("/student/discover?q=alert").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)


class BorrowFlow(Base):
    def setUp(self):
        super().setUp()
        self.login()
        self.sid = self.member("student")["id"]

    def test_borrow_creates_request_holds_copy_and_shows_pass(self):
        b = self.book("Python Crash Course")
        r = self.post(f"/student/book/{b['id']}/borrow")
        self.assertEqual(r.status_code, 302)
        row = self.q("SELECT * FROM issues WHERE member_id=? AND book_id=? AND status='requested'", (self.sid, b["id"]))[0]
        self.assertTrue(row["pickup_code"].startswith("SS-"))
        self.assertEqual(self.book("Python Crash Course")["available_copies"], b["available_copies"] - 1)
        page = self.c.get(f"/student/pass/{row['id']}").get_data(as_text=True)
        self.assertIn(row["pickup_code"], page)
        self.assertIn("<svg class=\"barcode\"", page)

    def test_cannot_borrow_same_book_twice(self):
        b = self.book("Python Crash Course")
        self.post(f"/student/book/{b['id']}/borrow")
        self.post(f"/student/book/{b['id']}/borrow")
        self.assertEqual(len(self.q("SELECT * FROM issues WHERE member_id=? AND book_id=? AND status='requested'", (self.sid, b["id"]))), 1)

    def test_loan_limit_of_three_counts_requests(self):
        # the demo student already holds two books
        self.post(f"/student/book/{self.book('Python Crash Course')['id']}/borrow")
        with self.assertRaises(BusinessError):
            self.svc(services.request_borrow, self.sid, self.book("Cosmos")["id"])

    def test_staff_confirms_pickup_and_loan_starts(self):
        b = self.book("Python Crash Course")
        self.post(f"/student/book/{b['id']}/borrow")
        iss = self.q("SELECT * FROM issues WHERE member_id=? AND status='requested'", (self.sid,))[0]
        lib = self.staff()
        self.assertIn(iss["pickup_code"], lib.get(f"/admin/desk?code={iss['pickup_code']}").get_data(as_text=True))
        self.post(f"/admin/requests/{iss['id']}/confirm", c=lib)
        loan = self.loan(iss["id"])
        self.assertEqual(loan["status"], "issued")
        self.assertEqual((to_date(loan["due_date"]) - to_date(loan["issue_date"])).days, 14)

    def test_cancel_request_returns_copy_to_shelf(self):
        b = self.book("Python Crash Course")
        self.post(f"/student/book/{b['id']}/borrow")
        iss = self.q("SELECT * FROM issues WHERE member_id=? AND status='requested'", (self.sid,))[0]
        self.post(f"/student/requests/{iss['id']}/cancel")
        self.assertEqual(self.loan(iss["id"])["status"], "cancelled")
        self.assertEqual(self.book("Python Crash Course")["available_copies"], b["available_copies"])

    def test_expired_hold_goes_back_on_shelf(self):
        b = self.book("Python Crash Course")
        self.post(f"/student/book/{b['id']}/borrow")
        iss = self.q("SELECT * FROM issues WHERE member_id=? AND status='requested'", (self.sid,))[0]
        self.run_sql("UPDATE issues SET hold_until='2000-01-01 00:00:00' WHERE id=?", (iss["id"],))
        self.c.get("/student/")  # housekeeping runs on the request
        self.assertEqual(self.loan(iss["id"])["status"], "expired")
        self.assertEqual(self.book("Python Crash Course")["available_copies"], b["available_copies"])

    def test_on_time_return_has_no_fine(self):
        loan = self.q("SELECT * FROM issues WHERE member_id=? AND status='issued' LIMIT 1", (self.sid,))[0]
        lib = self.staff()
        self.post(f"/admin/loans/{loan['id']}/return", c=lib)
        self.assertEqual(self.loan(loan["id"])["status"], "returned")
        self.assertEqual(self.q("SELECT COUNT(*) n FROM fines WHERE issue_id=?", (loan["id"],))[0]["n"], 0)

    def test_late_return_fine_is_days_late_times_rate(self):
        loan = self.q("SELECT * FROM issues WHERE member_id=? AND status='issued' LIMIT 1", (self.sid,))[0]
        due = today().fromordinal(today().toordinal() - 5).isoformat()
        self.run_sql("UPDATE issues SET due_date=? WHERE id=?", (due, loan["id"]))
        r = self.svc(services.return_book, loan["id"])
        self.assertEqual((r["days_late"], r["fine"]), (5, 10))

    def test_unpaid_fine_blocks_borrowing_until_paid(self):
        loan = self.q("SELECT * FROM issues WHERE member_id=? AND status='issued' LIMIT 1", (self.sid,))[0]
        self.run_sql("UPDATE issues SET due_date=? WHERE id=?", (today().fromordinal(today().toordinal() - 3).isoformat(), loan["id"]))
        self.svc(services.return_book, loan["id"])
        ok, why = self.svc(services.eligibility, self.sid, self.book("Cosmos")["id"])
        self.assertFalse(ok)
        self.assertIn("unpaid fine", why)
        fine = self.q("SELECT * FROM fines WHERE member_id=?", (self.sid,))[0]
        self.svc(services.pay_fine, fine["id"])
        self.assertTrue(self.svc(services.eligibility, self.sid, self.book("Cosmos")["id"])[0])

    def test_overdue_book_blocks_new_borrowing(self):
        loan = self.q("SELECT * FROM issues WHERE member_id=? AND status='issued' LIMIT 1", (self.sid,))[0]
        self.run_sql("UPDATE issues SET due_date=?, status='overdue' WHERE id=?", (today().fromordinal(today().toordinal() - 2).isoformat(), loan["id"]))
        ok, why = self.svc(services.eligibility, self.sid, self.book("Cosmos")["id"])
        self.assertFalse(ok)
        self.assertIn("overdue", why)

    def test_renewals_extend_due_date_and_are_limited(self):
        loan = self.q("SELECT * FROM issues WHERE member_id=? AND status='issued' LIMIT 1", (self.sid,))[0]
        d1 = self.svc(services.renew_loan, loan["id"], self.sid)
        self.assertEqual((to_date(d1) - to_date(loan["due_date"])).days, 7)
        self.svc(services.renew_loan, loan["id"], self.sid)
        with self.assertRaises(BusinessError):
            self.svc(services.renew_loan, loan["id"], self.sid)

    def test_waitlist_join_position_and_notification_on_return(self):
        sapiens = self.book("Sapiens")  # seeded with zero copies and the demo student already waiting
        pos = self.svc(services.waitlist_position, self.sid, sapiens["id"])
        self.assertEqual(pos["position"], 1)
        holder = self.q("SELECT * FROM issues WHERE book_id=? AND status='issued'", (sapiens["id"],))[0]
        self.svc(services.return_book, holder["id"])
        note = self.q("SELECT n.* FROM notifications n JOIN users u ON u.id=n.user_id WHERE u.username='student' AND n.title LIKE ?", ("%Sapiens%",))
        self.assertTrue(note)
        self.assertEqual(self.q("SELECT status FROM reservations WHERE book_id=? AND member_id=?", (sapiens["id"], self.sid))[0]["status"], "notified")

    def test_renewal_blocked_when_someone_waits_and_no_copy_free(self):
        sapiens = self.book("Sapiens")
        holder = self.q("SELECT * FROM issues WHERE book_id=? AND status='issued'", (sapiens["id"],))[0]
        with self.assertRaises(BusinessError):
            self.svc(services.renew_loan, holder["id"])

    def test_last_copy_cannot_be_taken_twice(self):
        b = self.book("Ikigai")
        self.run_sql("UPDATE books SET total_copies=1, available_copies=1 WHERE id=?", (b["id"],))
        self.svc(services.request_borrow, self.sid, b["id"])
        with self.assertRaises(BusinessError):
            self.svc(services.request_borrow, self.member("kabir_s")["id"], b["id"])
        self.assertEqual(self.book("Ikigai")["available_copies"], 0)

    def test_double_return_is_rejected_and_stock_not_counted_twice(self):
        loan = self.q("SELECT * FROM issues WHERE member_id=? AND status='issued' LIMIT 1", (self.sid,))[0]
        before = self.q("SELECT available_copies a FROM books WHERE id=?", (loan["book_id"],))[0]["a"]
        self.svc(services.return_book, loan["id"])
        with self.assertRaises(BusinessError):
            self.svc(services.return_book, loan["id"])
        self.assertEqual(self.q("SELECT available_copies a FROM books WHERE id=?", (loan["book_id"],))[0]["a"], before + 1)


class SearchWishlistReviews(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_exact_search_is_not_fuzzy(self):
        r = self.c.get("/student/discover?q=clean+code").get_data(as_text=True)
        self.assertIn("Clean Code", r)
        self.assertNotIn("closest results", r)

    def test_typo_search_finds_book_and_says_so(self):
        r = self.c.get("/student/discover?q=pythn+crash").get_data(as_text=True)
        self.assertIn("Python Crash Course", r)
        self.assertIn("closest results", r)

    def test_author_typo_cormon(self):
        self.assertIn("Introduction to Algorithms", self.c.get("/student/discover?q=cormon").get_data(as_text=True))

    def test_nonsense_search_returns_nothing(self):
        self.assertIn("Nothing matched", self.c.get("/student/discover?q=zzzqqq").get_data(as_text=True))

    def test_available_only_and_category_filters(self):
        r = self.c.get("/student/discover?available=1").get_data(as_text=True)
        self.assertNotIn("Sapiens</a>", r)  # all copies out
        cat = self.q("SELECT id FROM categories WHERE name='Fiction'")[0]["id"]
        self.assertNotIn("Clean Code", self.c.get(f"/student/discover?category={cat}").get_data(as_text=True))

    def test_live_suggest_api(self):
        j = self.c.get("/api/search/suggest?q=pyth").get_json()
        self.assertTrue(any("Python" in x["title"] for x in j["results"]))
        j = self.c.get("/api/search/suggest?q=algoritm").get_json()  # typo
        self.assertTrue(j["results"])

    def test_wishlist_toggle_via_ajax(self):
        b = self.book("Cosmos")
        with self.c.session_transaction() as s:
            s["_csrf"] = "tok"
        r = self.c.post(f"/student/book/{b['id']}/wishlist", headers={"X-CSRF-Token": "tok", "X-Requested-With": "fetch"})
        self.assertTrue(r.get_json()["wished"])
        r = self.c.post(f"/student/book/{b['id']}/wishlist", headers={"X-CSRF-Token": "tok", "X-Requested-With": "fetch"})
        self.assertFalse(r.get_json()["wished"])

    def test_review_requires_having_borrowed_the_book(self):
        sid = self.member("student")["id"]
        with self.assertRaises(BusinessError):
            self.svc(services.add_review, sid, self.book("Cosmos")["id"], 5, "Nice")
        self.svc(services.add_review, sid, self.book("Clean Code")["id"], 4, "Good")
        self.svc(services.add_review, sid, self.book("Clean Code")["id"], 5, "Better on re-read")  # update, not duplicate
        self.assertEqual(len(self.q("SELECT * FROM reviews WHERE member_id=? AND book_id=?", (sid, self.book("Clean Code")["id"]))), 1)

    def test_book_suggestion_reaches_librarian_and_student_is_notified(self):
        self.post("/student/suggest", title="Some New Book", author="Someone", reason="Course")
        lib = self.staff()
        sid = self.q("SELECT id FROM suggestions WHERE title='Some New Book'")[0]["id"]
        self.assertIn("Some New Book", lib.get("/admin/community").get_data(as_text=True))
        self.post(f"/admin/suggestions/{sid}", c=lib, status="ordered")
        self.assertTrue(self.q("SELECT * FROM notifications WHERE title LIKE ?", ("%Some New Book%",)))


class ReadingDNA(Base):
    def test_profile_has_personality_level_radar_and_badges(self):
        from dna import reading_dna
        d = self.svc(reading_dna, self.member("student")["id"])
        self.assertTrue(d["archetype"].startswith("The "))
        self.assertGreaterEqual(len(d["radar"]), 3)
        self.assertGreater(d["xp"], 0)
        self.assertGreaterEqual(d["stats"]["streak"], 3)
        self.assertTrue(any(b["earned"] for b in d["badges"]))

    def test_recommendations_skip_books_already_borrowed_and_explain_why(self):
        from dna import recommend
        sid = self.member("student")["id"]
        recs = self.svc(recommend, sid, 8)
        mine = {r["book_id"] for r in self.q("SELECT book_id FROM issues WHERE member_id=?", (sid,))}
        self.assertTrue(recs)
        for r in recs:
            self.assertNotIn(r["id"], mine)
            self.assertTrue(r["why"])
            self.assertTrue(35 <= r["match"] <= 99)

    def test_new_member_with_interests_gets_matching_recommendations(self):
        from dna import recommend
        with self.app.app_context():
            mid = services.create_member({"username": "newbie", "password": "secret1", "full_name": "New Bie", "interests": ["5"]})
            top = recommend(mid, 3)
        self.assertEqual(top[0]["category_id"], 5)

    def test_dna_page_renders_for_new_member(self):
        self.c.get("/register")
        self.post("/register", full_name="Brand New", username="brandnew", password="secret1", password2="secret1")
        self.login("brandnew", "secret1")
        self.assertEqual(self.c.get("/student/dna").status_code, 200)


class AdminConsole(Base):
    def setUp(self):
        super().setUp()
        self.lib = self.staff()
        self.admin = self.staff("admin", "admin123")

    def test_book_crud_and_delete_protection(self):
        r = self.post("/admin/books/new", c=self.lib, title="Brand New Title", author="Au", isbn="9780306406157", category_id="1", total_copies="3")
        self.assertEqual(r.status_code, 302)
        b = self.book("Brand New Title")
        self.assertEqual((b["total_copies"], b["available_copies"]), (3, 3))
        self.post(f"/admin/books/{b['id']}/edit", c=self.lib, title="Brand New Title", author="Au", isbn="9780306406157", category_id="1", total_copies="5")
        self.assertEqual(self.book("Brand New Title")["available_copies"], 5)
        self.post(f"/admin/books/{b['id']}/delete", c=self.lib)
        self.assertEqual(self.q("SELECT COUNT(*) n FROM books WHERE id=?", (b["id"],))[0]["n"], 0)
        # a book with history cannot be deleted
        used = self.book("Clean Code")
        self.post(f"/admin/books/{used['id']}/delete", c=self.lib)
        self.assertEqual(self.q("SELECT COUNT(*) n FROM books WHERE id=?", (used["id"],))[0]["n"], 1)

    def test_book_validation_rejects_bad_input(self):
        r = self.post("/admin/books/new", c=self.lib, title="", author="A", isbn="123", category_id="1", total_copies="1")
        self.assertEqual(r.status_code, 400)
        r = self.post("/admin/books/new", c=self.lib, title="Dup", author="A", isbn=self.book("Clean Code")["isbn"], category_id="1", total_copies="1")
        self.assertEqual(r.status_code, 400)

    def test_total_copies_cannot_drop_below_copies_out(self):
        b = self.book("Introduction to Algorithms")
        out = b["total_copies"] - b["available_copies"]
        r = self.post(f"/admin/books/{b['id']}/edit", c=self.lib, title=b["title"], author=b["author"], isbn=b["isbn"],
                      category_id=str(b["category_id"]), total_copies=str(out - 1))
        self.assertEqual(r.status_code, 400)

    def test_csv_import_and_export(self):
        csv_data = "isbn,title,author,category,total_copies\n9780131103627,The C Programming Language,Kernighan,Computer Science,2\nbad,Broken,Row,Fiction,1\n"
        with self.lib.session_transaction() as s:
            s["_csrf"] = "tok"
        r = self.lib.post("/admin/books/import", data={"csrf_token": "tok", "file": (io.BytesIO(csv_data.encode()), "b.csv")},
                          content_type="multipart/form-data")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.book("The C Programming Language")["total_copies"], 2)
        out = self.lib.get("/admin/export/books.csv")
        self.assertEqual(out.mimetype, "text/csv")
        self.assertIn(b"The C Programming Language", out.data)

    def test_desk_quick_issue_and_quick_return_by_isbn(self):
        b = self.book("Ikigai")  # one copy, nobody holds it
        code = "SS%05d" % self.member("ishita_v")["id"]
        self.post("/admin/desk/issue", c=self.lib, member=code, book=b["isbn"])
        loan = self.q("SELECT * FROM issues WHERE book_id=? AND status='issued'", (b["id"],))
        self.assertEqual(len(loan), 1)
        self.assertEqual(self.book("Ikigai")["available_copies"], 0)
        self.post("/admin/desk/return", c=self.lib, token=b["isbn"])
        self.assertEqual(self.loan(loan[0]["id"])["status"], "returned")
        self.assertEqual(self.book("Ikigai")["available_copies"], 1)

    def test_desk_refuses_member_with_unpaid_fine(self):
        riya = self.member("riya_s")  # seeded with an unpaid fine
        self.post("/admin/desk/issue", c=self.lib, member="SS%05d" % riya["id"], book=self.book("Ikigai")["isbn"])
        self.assertEqual(self.q("SELECT COUNT(*) n FROM issues WHERE member_id=? AND book_id=?", (riya["id"], self.book("Ikigai")["id"]))[0]["n"], 0)

    def test_unknown_pickup_code_shows_error_not_crash(self):
        self.assertIn("No request found", self.lib.get("/admin/desk?code=SS-ZZZZZ").get_data(as_text=True))

    def test_member_create_suspend_and_borrow_blocked(self):
        r = self.post("/admin/members/new", c=self.lib, full_name="Desk Created", username="deskuser", password="secret1")
        self.assertEqual(r.status_code, 302)
        m = self.member("deskuser")
        self.post(f"/admin/members/{m['id']}/status", c=self.lib)
        ok, why = self.svc(services.eligibility, m["id"], self.book("Cosmos")["id"])
        self.assertFalse(ok)
        self.assertIn("suspended", why)

    def test_fine_pay_and_waive_permissions(self):
        fine = self.q("SELECT * FROM fines WHERE paid=0 AND waived=0")[0]
        self.assertEqual(self.post(f"/admin/fines/{fine['id']}/waive", c=self.lib).status_code, 403)  # librarian cannot waive
        self.post(f"/admin/fines/{fine['id']}/waive", c=self.admin)
        self.assertEqual(self.q("SELECT waived FROM fines WHERE id=?", (fine["id"],))[0]["waived"], 1)

    def test_settings_change_applies_to_new_fines(self):
        self.post("/admin/settings", c=self.admin, library_name="Test Library", loan_days="10", max_loans="3", fine_per_day="5",
                  max_renewals="2", renew_days="7", hold_hours="48", default_goal="2", low_stock="1")
        sid = self.member("student")["id"]
        loan = self.q("SELECT * FROM issues WHERE member_id=? AND status='issued' LIMIT 1", (sid,))[0]
        self.run_sql("UPDATE issues SET due_date=? WHERE id=?", (today().fromordinal(today().toordinal() - 2).isoformat(), loan["id"]))
        self.assertEqual(self.svc(services.return_book, loan["id"])["fine"], 10)

    def test_analytics_numbers_change_after_issue(self):
        import analytics
        before = self.svc(analytics.kpis)
        self.svc(services.issue_direct, self.member("ishita_v")["id"], self.book("Ikigai")["id"])
        after = self.svc(analytics.kpis)
        self.assertEqual(after["loans_out"], before["loans_out"] + 1)
        self.assertEqual(after["on_shelf"], before["on_shelf"] - 1)
        j = self.lib.get("/api/analytics").get_json()
        self.assertEqual(j["kpis"]["loans_out"], after["loans_out"])

    def test_restock_suggestions_flag_high_demand_titles(self):
        import analytics
        titles = [r["title"] for r in self.svc(analytics.restock_suggestions, 10)]
        self.assertIn("Sapiens", titles)  # zero copies, two waiting

    def test_announcement_visible_to_students_and_notifies(self):
        self.post("/admin/announcements", c=self.lib, title="Library closed Sunday", body="Back on Monday.", notify="1")
        self.login()
        page = self.c.get("/student/").get_data(as_text=True)
        self.assertIn("Library closed Sunday", page)
        self.assertTrue(self.q("SELECT * FROM notifications WHERE title='Library closed Sunday'"))

    def test_student_cannot_call_staff_api(self):
        self.login()
        self.assertEqual(self.c.get("/api/analytics").status_code, 403)
        self.assertEqual(self.client().get("/api/books").status_code, 401)

    def test_staff_account_management_admin_only(self):
        self.post("/admin/staff", c=self.admin, username="newlib", password="secret1", role="librarian")
        self.assertEqual(self.q("SELECT role FROM users WHERE username='newlib'")[0]["role"], "librarian")
        self.assertEqual(self.post("/admin/staff", c=self.lib, username="x1y2z3", password="secret1", role="admin").status_code, 403)

    def test_audit_log_records_actions(self):
        self.post("/admin/desk/issue", c=self.lib, member="SS%05d" % self.member("ishita_v")["id"], book=self.book("Ikigai")["isbn"])
        self.assertIn(">issue<", self.admin.get("/admin/audit").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
