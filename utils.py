"""Small shared helpers: dates, validation, access control, CSRF, notifications,
generated book covers and a pure-Python Code 39 barcode (no extra libraries)."""
import colorsys
import hashlib
import math
import re
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import abort, current_app, flash, g, jsonify, redirect, request, session, url_for
from markupsafe import Markup

from db import execute, one


# ----------------------------------------------------------------------------- errors
class BusinessError(Exception):
    """A rule was broken (no copies left, unpaid fine, ...). The message is safe to show."""


class ValidationError(BusinessError):
    """Input failed validation."""


# ----------------------------------------------------------------------------- time
def now():
    offset = current_app.config.get("TZ_OFFSET_MIN", 330) if current_app else 330
    return datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=offset)


def now_str():
    return now().strftime("%Y-%m-%d %H:%M:%S")


def today():
    return now().date()


def today_str():
    return today().isoformat()


def to_date(value):
    return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()


def to_dt(value):
    return datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S")


def days_between(later, earlier):
    return (to_date(later) - to_date(earlier)).days


# ----------------------------------------------------------------------------- validation
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(value, label, maxlen=200, required=True, minlen=0):
    if value is None:
        value = ""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValidationError(f"{label} must be plain text.")
    s = str(value).strip()
    if _CONTROL.search(s):
        raise ValidationError(f"{label} contains characters that are not allowed.")
    if required and not s:
        raise ValidationError(f"{label} is required.")
    if s and len(s) < minlen:
        raise ValidationError(f"{label} must be at least {minlen} characters.")
    if len(s) > maxlen:
        raise ValidationError(f"{label} must be at most {maxlen} characters.")
    return s


def clean_int(value, label, lo=0, hi=1_000_000, required=True):
    if value in (None, ""):
        if required:
            raise ValidationError(f"{label} is required.")
        return None
    if isinstance(value, bool):
        raise ValidationError(f"{label} must be a whole number.")
    try:
        n = int(str(value).strip())
    except ValueError:
        raise ValidationError(f"{label} must be a whole number.")
    if not lo <= n <= hi:
        raise ValidationError(f"{label} must be between {lo} and {hi}.")
    return n


def clean_isbn(value):
    s = re.sub(r"[\s-]", "", clean_text(value, "ISBN", 20))
    if not re.fullmatch(r"\d{10}|\d{13}", s):
        raise ValidationError("ISBN must have 10 or 13 digits.")
    return s


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[0-9+\-\s()]{7,20}$")


def clean_email(value, required=False):
    s = clean_text(value, "Email", 120, required=required)
    if s and not EMAIL_RE.match(s):
        raise ValidationError("Enter a valid email address.")
    return s or None


def clean_phone(value):
    s = clean_text(value, "Phone", 20, required=False)
    if s and not PHONE_RE.match(s):
        raise ValidationError("Enter a valid phone number.")
    return s or None


def clean_username(value):
    s = clean_text(value, "Username", 30, minlen=3)
    if not re.fullmatch(r"[A-Za-z0-9_]{3,30}", s):
        raise ValidationError("Username can use letters, digits and underscore only (3 to 30 characters).")
    return s


def clean_password(value):
    if not isinstance(value, str) or len(value) < 6:
        raise ValidationError("Password must be at least 6 characters.")
    if len(value) > 100:
        raise ValidationError("Password is too long.")
    return value


# ----------------------------------------------------------------------------- paging
def page_arg(name="page"):
    try:
        return max(1, int(request.args.get(name, 1)))
    except (TypeError, ValueError):
        return 1


def paginate(total, page, per_page):
    pages = max(1, math.ceil(total / per_page))
    page = min(max(1, page), pages)
    return {"page": page, "pages": pages, "per_page": per_page, "total": total,
            "offset": (page - 1) * per_page, "has_prev": page > 1, "has_next": page < pages}


# ----------------------------------------------------------------------------- access control
def _deny(status, message):
    if request.path.startswith("/api/"):
        return jsonify(error=message), status
    if status == 401:
        return redirect(url_for("auth.login", next=request.path))
    abort(status)


def roles_required(*roles):
    def deco(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            if not g.user:
                return _deny(401, "Please log in.")
            if g.user["role"] not in roles:
                return _deny(403, "You do not have access to this page.")
            return f(*args, **kwargs)
        return wrapper
    return deco


login_required = roles_required("admin", "librarian", "member")
staff_required = roles_required("admin", "librarian")
admin_required = roles_required("admin")
member_required = roles_required("member")


def home_for(user):
    return url_for("admin.dashboard") if user["role"] in ("admin", "librarian") else url_for("student.dashboard")


def safe_next(target):
    return target if target and target.startswith("/") and not target.startswith("//") else None


# ----------------------------------------------------------------------------- CSRF
def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


def check_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
        if not sent or not secrets.compare_digest(sent, session.get("_csrf", "")):
            abort(400, "Your security token expired. Reload the page and try again.")


# ----------------------------------------------------------------------------- notifications + audit
def notify(user_id, title, body="", link="", kind="info"):
    if user_id:
        execute("INSERT INTO notifications (user_id, kind, title, body, link, created_at) VALUES (?,?,?,?,?,?)",
                (user_id, kind, title[:150], body[:400], link[:200], now_str()))


def notify_member(member_id, title, body="", link="", kind="info"):
    m = one("SELECT user_id FROM members WHERE id=?", (member_id,))
    if m:
        notify(m["user_id"], title, body, link, kind)


def audit(action, detail=""):
    uid = g.user["id"] if getattr(g, "user", None) else None
    execute("INSERT INTO audit_log (user_id, action, detail, created_at) VALUES (?,?,?,?)",
            (uid, action, detail[:300], now_str()))


def member_code(member_id):
    return f"SS{int(member_id):05d}"


# ----------------------------------------------------------------------------- generated covers
def cover_style(book):
    """A unique, deterministic gradient per book, based on its category colour and title."""
    base = (book.get("category_color") or "#5B3DF5").lstrip("#")
    try:
        r, gr, b = (int(base[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        r, gr, b = 0.36, 0.24, 0.96
    h, _, _ = colorsys.rgb_to_hls(r, gr, b)
    seed = int(hashlib.md5((book.get("title") or "x").encode()).hexdigest()[:6], 16)
    shift = ((seed % 70) - 35) / 360
    c1 = colorsys.hls_to_rgb((h + shift) % 1, 0.36, 0.62)
    c2 = colorsys.hls_to_rgb((h + shift + 0.09) % 1, 0.20, 0.55)
    hexed = lambda c: "#%02x%02x%02x" % tuple(int(x * 255) for x in c)
    angle = 125 + (seed % 5) * 12
    return f"background:linear-gradient({angle}deg,{hexed(c1)},{hexed(c2)})"


# ----------------------------------------------------------------------------- Code 39 barcode
_C39 = {
    "0": "nnnwwnwnn", "1": "wnnwnnnnw", "2": "nnwwnnnnw", "3": "wnwwnnnnn", "4": "nnnwwnnnw",
    "5": "wnnwwnnnn", "6": "nnwwwnnnn", "7": "nnnwnnwnw", "8": "wnnwnnwnn", "9": "nnwwnnwnn",
    "A": "wnnnnwnnw", "B": "nnwnnwnnw", "C": "wnwnnwnnn", "D": "nnnnwwnnw", "E": "wnnnwwnnn",
    "F": "nnwnwwnnn", "G": "nnnnnwwnw", "H": "wnnnnwwnn", "I": "nnwnnwwnn", "J": "nnnnwwwnn",
    "K": "wnnnnnnww", "L": "nnwnnnnww", "M": "wnwnnnnwn", "N": "nnnnwnnww", "O": "wnnnwnnwn",
    "P": "nnwnwnnwn", "Q": "nnnnnnwww", "R": "wnnnnnwwn", "S": "nnwnnnwwn", "T": "nnnnwnwwn",
    "U": "wwnnnnnnw", "V": "nwwnnnnnw", "W": "wwwnnnnnn", "X": "nwnnwnnnw", "Y": "wwnnwnnnn",
    "Z": "nwwnwnnnn", "-": "nwnnnnwnw", ".": "wwnnnnwnn", " ": "nwwnnnwnn", "*": "nwnnwnwnn",
}


def barcode_svg(text, height=56, narrow=2, wide=5):
    """Return a Code 39 barcode as an inline SVG (scannable by any normal barcode scanner)."""
    data = "*" + re.sub(r"[^0-9A-Z\-. ]", "", str(text).upper()) + "*"
    x, bars = 0, []
    for ch in data:
        for i, w in enumerate(_C39[ch]):
            width = wide if w == "w" else narrow
            if i % 2 == 0:
                bars.append(f'<rect x="{x}" y="0" width="{width}" height="{height}"/>')
            x += width
        x += narrow
    x -= narrow
    return Markup(f'<svg class="barcode" viewBox="0 0 {x} {height}" width="{x}" height="{height}" '
                  f'role="img" aria-label="Barcode {text}" fill="currentColor">{"".join(bars)}</svg>')


# ----------------------------------------------------------------------------- icons (stroke icons, 24x24)
ICONS = {k: Markup(v) for k, v in {
    "home": '<path d="M3 11l9-8 9 8"/><path d="M5 10v10h14V10"/><path d="M10 20v-6h4v6"/>',
    "book": '<path d="M2 4h7a3 3 0 0 1 3 3v13a2 2 0 0 0-2-2H2z"/><path d="M22 4h-7a3 3 0 0 0-3 3v13a2 2 0 0 1 2-2h8z"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
    "heart": '<path d="M20.8 5.6a5.2 5.2 0 0 0-7.4 0L12 7l-1.4-1.4a5.2 5.2 0 0 0-7.4 7.4L12 21.7l8.8-8.7a5.2 5.2 0 0 0 0-7.4z"/>',
    "bell": '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2 20a7 7 0 0 1 14 0"/><path d="M16 4.5a3.5 3.5 0 0 1 0 7"/><path d="M18 14.5a7 7 0 0 1 4 5.5"/>',
    "chart": '<path d="M4 20V10"/><path d="M10 20V4"/><path d="M16 20v-7"/><path d="M22 20H2"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "check": '<path d="M4 12l5 5L20 6"/>',
    "x": '<path d="M6 6l12 12M18 6L6 18"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "edit": '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
    "trash": '<path d="M4 7h16"/><path d="M10 11v6M14 11v6"/><path d="M6 7l1 13h10l1-13"/><path d="M9 7V4h6v3"/>',
    "refresh": '<path d="M20 11a8 8 0 0 0-14.5-4M4 4v4h4"/><path d="M4 13a8 8 0 0 0 14.5 4M20 20v-4h-4"/>',
    "alert": '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18h.01"/>',
    "settings": '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
    "logout": '<path d="M9 21H5V3h4"/><path d="M16 17l5-5-5-5M21 12H9"/>',
    "star": '<path d="M12 3l2.7 5.6 6.1.9-4.4 4.3 1 6.1L12 17l-5.4 2.9 1-6.1L3.2 9.5l6.1-.9z"/>',
    "sparkles": '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 16l.7 2 2 .7-2 .7L19 21l-.7-1.6-2-.7 2-.7z"/>',
    "flame": '<path d="M12 22c4 0 7-2.8 7-7 0-3.5-2.2-5.5-3.5-7-.4 1.7-1.3 2.7-2.5 3 .5-3-.8-6.3-4-8.5.3 3-1.5 4.8-2.7 6.4C5.3 10.4 5 12.2 5 15c0 4.2 3 7 7 7z"/>',
    "wallet": '<path d="M3 7h16a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M3 7l12-3v3"/><path d="M17 13.5h.01"/>',
    "megaphone": '<path d="M3 11v3l12 5V6z"/><path d="M15 9a3 3 0 0 1 0 6"/><path d="M6 14v5h3"/>',
    "inbox": '<path d="M3 13l3-8h12l3 8v6H3z"/><path d="M3 13h5l1 2h6l1-2h5"/>',
    "download": '<path d="M12 4v11M7 11l5 5 5-5M4 20h16"/>',
    "upload": '<path d="M12 16V5M7 9l5-5 5 5M4 20h16"/>',
    "shield": '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
    "menu": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5"/>',
    "moon": '<path d="M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z"/>',
    "arrow": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "filter": '<path d="M3 5h18l-7 8v6l-4-2v-4z"/>',
    "grid": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    "list": '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
    "calendar": '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    "trophy": '<path d="M7 4h10v5a5 5 0 0 1-10 0z"/><path d="M7 6H4v2a3 3 0 0 0 3 3M17 6h3v2a3 3 0 0 1-3 3M12 14v4M8 21h8M10 18h4"/>',
    "target": '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
    "idcard": '<rect x="2" y="5" width="20" height="14" rx="2"/><circle cx="8.5" cy="11" r="2"/><path d="M5.5 16a3 3 0 0 1 6 0M14 10h5M14 14h4"/>',
    "layers": '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',
    "scan": '<path d="M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3"/><path d="M8 12h8"/>',
    "message": '<path d="M4 5h16v11H9l-5 4z"/>',
    "pin": '<path d="M12 21s7-6.2 7-11a7 7 0 0 0-14 0c0 4.8 7 11 7 11z"/><circle cx="12" cy="10" r="2.5"/>',
    "lock": '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "log": '<path d="M6 3h12v18H6z"/><path d="M9 8h6M9 12h6M9 16h4"/>',
    "bolt": '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    "print": '<path d="M7 9V3h10v6"/><rect x="4" y="9" width="16" height="8" rx="2"/><path d="M7 14h10v7H7z"/>',
    "eye": '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
}.items()}
