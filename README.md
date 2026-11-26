# SmartShelf: Scalable Digital Library Management System

A complete library system with two separate interfaces:

| Interface | URL | Who | Look and feel |
|---|---|---|---|
| **Student portal** | `/student/` | Students | Warm, bookish, mobile-first: discover, borrow, track, Reading DNA |
| **Staff console** | `/admin/` | Librarians and admins | Calm sidebar console: circulation desk, catalogue, fines, analytics |

Built from your Milestones 1 to 4: Flask + SQLite/MySQL, three tiers, role-based access, fuzzy search, circulation with fines,
analytics, hardening, tests. Then extended far beyond them.

---------------------------------------------------------------------------------------------------

## 1. What is inside

**Student portal**
- Register, log in, pick interests (feeds recommendations), library card with barcode
- **Discover**: typo-tolerant search, live suggestions as you type, subject filters, availability filter, sort, grid/list view
- **Borrow flow**: press *Borrow*, a copy is held for 48 h, you get a **pickup pass with a scannable barcode**; the librarian scans it and your 14-day loan starts
- Renew (twice), cancel a request, **waitlist** for books that are out (notified when a copy returns), wishlist hearts
- Reviews and ratings (verified borrowers only), "readers also borrowed" and similar books
- Due-date alerts, overdue and fines page, notification centre, announcements, suggest a book to the library
- **Reading DNA** (the signature feature, see section 6)

**Staff console**
- Dashboard: pickups waiting, overdue, utilisation, loans per month, borrowing by subject, restock suggestions, low stock
- **Circulation desk**: scan a pickup code, hand over, quick issue, quick return (by ISBN or loan ID), reminders
- Books: add/edit/delete, search with typo tolerance, low-stock filter, **CSV import and export**, generated covers or your own image link
- Categories, members (create, suspend, reset password, history), fines (mark paid, admin can waive)
- Requests and reviews: approve/order student book suggestions, view waitlists, moderate reviews
- Announcements (optionally notify every student), reports with CSV exports and print
- Admin only: staff accounts, **library rules** (loan days, fine per day, limits, hold hours), **audit log**

**Under the hood**: CSRF tokens on every POST, hashed passwords, parameterised SQL, login throttling (5 tries / 10 min),
security headers + strict CSP (no inline scripts), input validation, atomic stock updates (no double-issue of the last copy),
58 automated tests.

---------------------------------------------------------------------------------------------------

## 2. Step 1: run it on your computer (10 minutes)

Install Python 3.10 or newer, then in a terminal inside the project folder:

```bash
# Windows                          # macOS / Linux
python -m venv venv                python3 -m venv venv
venv\Scripts\activate              source venv/bin/activate
pip install -r requirements.txt    pip install -r requirements.txt
python app.py                      python app.py
```

Open **http://127.0.0.1:5000**. On the very first start SmartShelf creates the database and loads demo data
(40 books, 13 students, six months of history).

| Account | Username | Password | Opens |
|---|---|---|---|
| Student | `student` | `student123` | Student portal (Aarav Mehta) |
| Student with an unpaid fine | `riya_s` | `student123` | Shows the "fine blocks borrowing" rule |
| Librarian | `librarian` | `librarian123` | Staff console (no admin pages) |
| Admin | `admin` | `admin123` | Staff console (everything) |

Reset the demo data any time: `python seed.py --reset`.  Start with an **empty** library instead:
set `AUTO_SEED=0`, then `flask --app app create-admin yourname` and add your own books.

---------------------------------------------------------------------------------------------------

## 3. Step 2: how the frontend, backend and database connect

```
Browser  ──HTTP──▶  Flask routes (student.py, admin*.py, auth.py, api.py)
                          │  thin: read the form, call a service, show a template
                          ▼
                    services.py  (ALL library rules: borrow, pickup, return, fines, renew, waitlist)
                    search.py    (normal + fuzzy search)     dna.py (Reading DNA)    analytics.py
                          │
                          ▼
                    db.py  query() / one() / scalar() / execute() / transaction()
                          │
                          ▼
              SQLite file (default)   or   MySQL server  ← chosen by DB_BACKEND in config.py
```

The connection is one small file, **`db.py`**:

1. `get_db()` opens one connection per request (SQLite file, or MySQL through PyMySQL) and stores it in Flask's `g`.
2. `query("SELECT ... WHERE id=?", (5,))` runs SQL with `?` placeholders (so user text can never become SQL) and returns a list of dicts.
3. `with transaction():` groups several writes so they all succeed or all roll back.
4. `init_db()` builds every table from `SCHEMA` the first time the app starts. `schema_sqlite.sql` and `schema_mysql.sql` are generated copies for your report.

A route, end to end (student presses *Borrow*):

```python
# student.py: the route is thin
@bp.post("/book/<int:book_id>/borrow")
def borrow(book_id):
    iss = services.request_borrow(mid(), book_id)       # services.py does the work
    return redirect(url_for("student.pickup_pass", issue_id=iss["id"]))

# services.py: the rules, inside one transaction
def request_borrow(member_id, book_id):
    with transaction():
        borrow_checks(member_id, book_id)               # active? unpaid fine? overdue? limit? duplicate?
        _take_copy(book_id)                             # UPDATE books SET available_copies = available_copies - 1
                                                        #   WHERE id=? AND available_copies > 0   (atomic)
        ...INSERT INTO issues (... status 'requested', pickup_code, hold_until ...)
```

Pages are **Jinja templates** in `templates/` (`student/`, `admin/`, `public/`); one design system lives in `static/css/app.css`;
`static/js/app.js` adds live search, hearts, menus; `static/js/charts.js` draws the charts (no libraries).

### Switching to MySQL (one line)
```bash
pip install PyMySQL
# create an empty database first:  CREATE DATABASE smartshelf CHARACTER SET utf8mb4;
export DB_BACKEND=mysql MYSQL_HOST=localhost MYSQL_USER=root MYSQL_PASSWORD=... MYSQL_DATABASE=smartshelf
python app.py          # tables are created on first start
```
> Honest note: the SQL is written to be portable (no engine-specific functions, dates stored as ISO text) and the MySQL schema is generated,
> but the whole test-suite and every screenshot here ran on **SQLite**. Run `python -m unittest discover -s tests` once against your MySQL
> server before presenting it as MySQL-verified. Your Milestone 4 listed exactly this as pending work.

---------------------------------------------------------------------------------------------------

## 4. Step 3: how a student borrows a book

1. **Log in** on the *Student* tab.
2. **Find the book**: type in the top search box (suggestions appear; typos like "pythn crash" still work) or open **Discover** and filter.
3. Open the book and press **Borrow this book**. If you cannot, a yellow box tells you why (unpaid fine, overdue book, limit of 3, suspended).
4. You land on your **pickup pass**: a code like `SS-7K4Q9` and a barcode. The copy is **held for 48 hours**.
5. Go to the library desk, show the pass. The librarian opens **Staff console > Desk**, scans or types the code, presses **Hand over**.
6. Your 14-day loan starts. See it under **My books > Reading now** with a progress bar, **Renew** twice, and get alerts 2 days before the due date.
7. Return the book at the desk. Late? Fine = days late x Rs. 2, shown on **Fines**. Unpaid fines block new borrowing until paid.

Book is out? Press **Join the waitlist**. When a copy returns you get a notification, first come first served.
If you never collect a request, the hold expires automatically and the copy goes back on the shelf.

---------------------------------------------------------------------------------------------------

## 5. Step 4: a 6-minute demo script for your mentor

1. Landing page, then **Log in** and click the **Student** demo chip. Show Home: level, streak, due dates, Smart Match picks.
2. Search `pythn crash`: typo-tolerant notice and results. Type `algoritm` in the top box: live suggestions.
3. Open *Python Crash Course*, press **Borrow**, show the **pickup pass** and barcode.
4. Open **Reading DNA**: personality, radar, XP, badges, monthly goal, Smart Match with reasons.
5. In another window log in as **Librarian** (Staff tab). **Desk**: type the code, **Hand over**. Show dashboard, restock suggestions, overdue list.
6. As student: **Renew**, join the **Sapiens** waitlist (zero copies). As librarian: return a late loan to show the **fine**, then block/unblock borrowing.
7. Admin: **Library rules** (change fine per day), **Audit log**, **Reports** CSV export.
8. Finish with `python -m unittest discover -s tests -v`: 58 tests pass.

---------------------------------------------------------------------------------------------------

## 6. The novelty feature: Reading DNA + Smart Match

SmartShelf turns borrowing history into a profile no ordinary library system has (`dna.py`):

- **Genre map**: radar chart from loans (weight 3), interests (2), 4-5 star reviews (2) and wishlist (1)
- **Reading personality** ("The Code Whisperer", "The Story Wanderer"...) plus traits (Explorer, Deep diver, Always on time, streak)
- **XP, levels, 8 badges, weekly streak and monthly goal**: gentle gamification that rewards returning on time and reading widely
- **Smart Match**: every recommendation has a match % and a plain reason. Score = genre 40% + favourite authors 20% + collaborative signal
  ("readers of your books also borrowed this") 20% + rating 10% + popularity 5% + availability 5%. No external AI service, so it works offline and is fully explainable in your viva.

---------------------------------------------------------------------------------------------------

## 7. Step 5: publish it online

Free tiers change, so check the host's current terms. I checked these on the day this was written (November 2026):

### Option A (recommended): PythonAnywhere free account, keeps your data
- Free: 1 web app, 512 MB disk, persistent files, so **SQLite works and your data survives**.
- Accounts created after 15 Jan 2026 do **not** get MySQL on the free plan. Use SQLite (the default).
- A free web app expires after 1 month unless you press the "keep it running" button on the *Web* tab.

1. Push the project to GitHub (section 8). Create an account at pythonanywhere.com.
2. **Consoles > Bash**:
   ```bash
   git clone https://github.com/YOURNAME/smartshelf.git
   cd smartshelf
   mkvirtualenv smartshelf-env --python=python3.10     # use a Python version the Web tab offers (3.10+)
   pip install -r requirements.txt
   ```
3. **Web > Add a new web app > Manual configuration** > pick the same Python version.
   Set *Virtualenv* to `/home/YOURNAME/.virtualenvs/smartshelf-env`.
4. **Static files**: URL `/static/` to directory `/home/YOURNAME/smartshelf/static`.
5. Open the **WSGI configuration file**, delete its contents and paste:
   ```python
   import os, sys
   path = "/home/YOURNAME/smartshelf"
   if path not in sys.path:
       sys.path.insert(0, path)
   os.environ["SECRET_KEY"] = "PASTE-A-LONG-RANDOM-STRING"      # python -c "import secrets;print(secrets.token_hex(32))"
   os.environ["SESSION_COOKIE_SECURE"] = "1"
   os.environ["BEHIND_PROXY"] = "1"
   os.environ["SQLITE_PATH"] = "/home/YOURNAME/smartshelf/smartshelf.db"
   os.environ["AUTO_SEED"] = "1"             # demo data on first start; use 0 for an empty library
   os.environ["SHOW_DEMO_LOGINS"] = "1"      # set 0 once you stop demoing
   from app import create_app
   application = create_app()
   ```
6. Press **Reload**. Your site is live at `https://YOURNAME.pythonanywhere.com`. The first visit creates the database.

Update later: Bash console, `cd smartshelf && git pull`, then press **Reload**.

### Option B: Render free web service (demo only)
Render's free tier sleeps after 15 minutes idle (first request takes about a minute) and **wipes local files on every restart**,
so SQLite data resets. SmartShelf re-seeds the demo automatically (`AUTO_SEED=1`), which is fine for a demo link, not for real records.
Free Render Postgres is not supported by this project (it supports SQLite and MySQL).
Push to GitHub, create a *Web Service* from the repo (it reads `render.yaml`), or set: build `pip install -r requirements.txt`,
start `gunicorn wsgi:app`, env vars from `.env.example`.

### Before you show it publicly
- Set a real `SECRET_KEY`; set `SHOW_DEMO_LOGINS=0`; change `admin123` / `librarian123` (Staff accounts page) if real data is stored.
- The pages load fonts from Google Fonts; without internet they fall back to system fonts and still work.

---------------------------------------------------------------------------------------------------

## 8. GitHub (your Milestone 1 plan)
```bash
git init && git add . && git commit -m "SmartShelf"
git branch -M main
git remote add origin https://github.com/YOURNAME/smartshelf.git
git push -u origin main
```
`.gitignore` already excludes the database, virtualenv and `.env`.

---------------------------------------------------------------------------------------------------

## 9. Project map

```
app.py            app factory, security headers, error pages, CLI (init-db, seed, create-admin)
config.py         every setting (DB backend, cookies, defaults); env-var overridable
db.py             database layer + schema (SQLite and MySQL)
services.py       business rules (borrow, pickup, return, fines, renew, waitlist, members, books)
search.py         normal + fuzzy search + live suggestions
dna.py            Reading DNA and Smart Match      analytics.py  dashboard and report queries
auth.py           landing, login (two portals), register, logout
student.py        student portal routes            admin.py / admin_catalog.py / admin_ops.py   staff console routes
api.py            small JSON API                   utils.py   validation, access control, CSRF, barcode, icons
seed.py           demo data                        tests/test_smartshelf.py   58 tests
templates/        public/ student/ admin/ + macros.html      static/css/app.css  static/js/app.js charts.js
schema_sqlite.sql schema_mysql.sql  wsgi.py  Procfile  render.yaml  requirements.txt  .env.example
```

## 10. Rules you can change without code (Admin > Library rules)
Loan days (14), books per student (3), fine per day (Rs. 2), renewals (2) and days per renewal (7), pickup hold (48 h),
default monthly goal, low-stock level.

## 11. JSON API (log in first; POST needs header `X-CSRF-Token` from `GET /api/csrf`)
| Method and URL | Who | Purpose |
|---|---|---|
| `GET /api/books?q=&category=&available=1&page=` | any user | Search (typo-tolerant), returns `fuzzy: true/false` |
| `GET /api/books/<id>` | any user | One book |
| `GET /api/search/suggest?q=` | any user | Live suggestions |
| `GET /api/my/issues` | student | Own loans and unpaid fines |
| `GET /api/analytics` | staff | KPIs, monthly loans, top books, restock |
| `POST /api/issues` `{book_id, member_id}` | staff | Issue a book (409 if a rule is broken) |
| `POST /api/issues/<id>/return` | staff | Return, response includes the fine |

## 12. Database (ER diagram)
```mermaid
erDiagram
  users ||--o| members : "has profile"
  categories ||--o{ books : contains
  members ||--o{ issues : borrows
  books ||--o{ issues : "appears in"
  issues ||--o| fines : "may create"
  members ||--o{ reservations : "waits"
  books ||--o{ reservations : "queue for"
  members ||--o{ wishlist : saves
  books ||--o{ wishlist : "saved in"
  members ||--o{ reviews : writes
  books ||--o{ reviews : receives
  members ||--o{ suggestions : makes
  users ||--o{ notifications : receives
```
15 tables (users, members, categories, books, issues, fines, reservations, wishlist, reviews, notifications, announcements,
suggestions, login_attempts, audit_log, settings), all in 3NF, indexed on the columns the queries filter by.

## 13. Tests
```bash
python -m unittest discover -s tests -v      # 58 tests, each on a fresh copy of the demo database
```
Covers login/portal rules, CSRF, throttling, headers, SQL-injection and XSS text, the full borrow, pickup, return, fine, renew and
waitlist flow, last-copy race, fuzzy search, reviews, Reading DNA, admin CRUD, CSV import, settings and analytics.

## 14. Honest limitations (good to state in your final report)
- Verified on SQLite only; run the tests against MySQL before claiming it.
- Fines are paid at the desk; there is no online payment or email/SMS (notifications are in-app).
- Overdue marking, reminders and hold expiry run lazily at most once a minute while someone uses the site, not from a scheduler.
- Waitlist is first come, first served by notification; the returned copy is not reserved for the first person in the queue.
- Normal search uses `LIKE` (fast at thousands of books); hundreds of thousands would need full-text indexes.
