"""MediClinicTrack: appointment and follow-up system.

First run:   python app.py --reset --demo
Later runs:  python app.py --demo          (keeps everything you saved)
--reset  deletes the database and loads made-up sample data
--demo   starts the system clock at 07:45 so a whole clinic day can be shown at any hour
"""
import gzip, json, math, os, re, secrets, sqlite3, sys, time
from datetime import date, datetime, timedelta
from functools import wraps
import csv
import io
from flask import Flask, Response, g, jsonify, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

HERE = os.path.dirname(os.path.abspath(__file__))
CANCEL_HOURS = 24          # patients can cancel online up to this long before the appointment
SEEN_READS = set()        # read entries already written today, so polling does not flood the record
# The activity record is append-only: two database triggers refuse any UPDATE or DELETE,
# so neither this program nor an administrator can change or remove an entry. Nothing is
# purged on a timer. The record holds codes and reference numbers, never patient names.
WATCH_LIMIT = 10          # one patient may follow this many services at once
MAX_FAILED_LOGINS = 5
ADDRESS_LIMIT, ADDRESS_MINUTES = 30, 10   # wrong sign-ins allowed from one address before it has to wait
DEMO_PASSWORD = "Clinic-demo-1"
ONLINE = bool(os.environ.get("RENDER") or os.environ.get("MCT_HTTPS"))   # on a host, behind HTTPS

app = Flask(__name__, static_folder=None)
# A host sets DATA_DIR to a folder that survives a restart. Locally it is just this folder.
DATA = os.environ.get("DATA_DIR") or HERE
os.makedirs(DATA, exist_ok=True)
app.config.update(DATABASE=os.path.join(DATA, "mediclinictrack.db"), CLOCK_OFFSET=timedelta(0),
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_SECURE=ONLINE,
                  PERMANENT_SESSION_LIFETIME=timedelta(minutes=20), MAX_CONTENT_LENGTH=64 * 1024)

if ONLINE:
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)   # the host passes on the visitor's own address


# ---------- helpers ----------
class Problem(Exception):
    def __init__(self, message, code=400, **extra):
        self.message, self.code, self.extra = message, code, extra

def now():
    return datetime.now() + app.config["CLOCK_OFFSET"]

def stamp(d=None):
    return (d or now()).strftime("%Y-%m-%d %H:%M")

def connect():
    con = sqlite3.connect(app.config["DATABASE"], timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con

def db():
    if "db" not in g:
        g.db = connect()
    return g.db

@app.teardown_appcontext
def close_db(_):
    if "db" in g:
        g.pop("db").close()

def rows(sql, *args):
    return [dict(r) for r in db().execute(sql, args)]

def one(sql, *args):
    r = db().execute(sql, args).fetchone()
    return dict(r) if r else None

def audit(action, user_id=None):
    db().execute("INSERT INTO audit_log(user_id,action,created_at) VALUES(?,?,?)",
                 (user_id or session.get("uid"), action, stamp()))

def audit_read(what):
    """Record that somebody looked at patient names. Once per person per day per thing."""
    key = f"{session.get('uid')}:{what}:{now().date().isoformat()}"
    if key in SEEN_READS:
        return
    SEEN_READS.add(key)
    if len(SEEN_READS) > 5000:            # a long-running server should not grow forever
        SEEN_READS.clear()
    audit(f"read {what}")
    db().commit()


REMIND_HOURS = 24          # a reminder goes out this long before a confirmed visit

def send_reminders():
    """In-system reminders for confirmed visits in the next REMIND_HOURS, each sent once.
    Run whenever a patient or reception looks, so there is no worker to keep alive."""
    start, end = stamp(), stamp(now() + timedelta(hours=REMIND_HOURS))
    due = rows("""SELECT a.appointment_id, a.patient_id, s.starts_at, k.name AS clinic
                  FROM appointment a JOIN slot s USING(slot_id) JOIN clinician c USING(clinician_id)
                  JOIN clinic k USING(clinic_id)
                  WHERE a.status='Confirmed' AND s.starts_at > ? AND s.starts_at <= ?
                    AND a.appointment_id NOT IN (SELECT appointment_id FROM reminder)""", start, end)
    for a in due:
        when = datetime.fromisoformat(a["starts_at"]).strftime("%a %d %b at %H:%M")
        notify(a["patient_id"],
               f"Reminder: MCT-{a['appointment_id']} is on {when} at {a['clinic']}. "
               f"If you cannot come, please call reception so somebody else can have the time.")
        db().execute("INSERT INTO reminder VALUES(?,?)", (a["appointment_id"], stamp()))
    if due:
        # written by the system, not by whoever happened to trigger the sweep
        db().execute("INSERT INTO audit_log(user_id,action,created_at) VALUES(NULL,?,?)",
                     (f"{len(due)} reminder{'s' if len(due) != 1 else ''} sent", stamp()))
        db().commit()
    return len(due)

def notify(patient_id, message):
    db().execute("INSERT INTO notification(patient_id,message,created_at) VALUES(?,?,?)", (patient_id, message, stamp()))

def field(name, label, limit=80):
    v = str((request.get_json(silent=True) or {}).get(name) or "").strip()
    if not v:
        raise Problem(f"Enter {label}.")
    if len(v) > limit:
        raise Problem(f"Use {limit} characters or fewer for {label}.")
    return v

def number(name, label):
    try:
        return int((request.get_json(silent=True) or {}).get(name))
    except (TypeError, ValueError):
        raise Problem(f"Choose {label}.")

def a_date(text, label):
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        raise Problem(f"Enter {label} as a date.")

def phone_field():
    raw = field("phone", "a phone number", 20)
    digits = re.sub(r"[\s\-()]", "", raw)
    if digits.startswith("+267"):
        digits = digits[4:]
    if not re.fullmatch(r"\d{7,8}", digits):
        raise Problem("Enter a Botswana phone number with 7 or 8 digits, for example 71 234 567.")
    return digits

def password_field():
    p = str((request.get_json(silent=True) or {}).get("password") or "")
    if len(p) < 10:
        raise Problem("Use a password with at least 10 characters.")
    if p.isdigit() or len(set(p.lower())) < 5:
        raise Problem("That password is easy to guess. Mix letters with numbers or words.")
    return p

def role(*allowed):
    """Check the role on the server for every request. Hiding a button is not security."""
    def wrap(f):
        @wraps(f)
        def inner(*a, **k):
            u = one("SELECT user_id, username, role, clinic_id, session_no FROM user WHERE user_id=? AND active=1", session.get("uid"))
            if not u or u["session_no"] != session.get("n", 0):      # signing out raises session_no, so a copied cookie stops working
                session.clear()
                raise Problem("Sign in to continue.", 401)
            if allowed and u["role"] not in allowed:
                audit(f"refused: {request.method} {request.path}"); db().commit()
                raise Problem("Your role cannot do this.", 403)
            g.user = u
            return f(*a, **k)
        return inner
    return wrap

@app.before_request
def same_site_only():
    # A cross-site form cannot set a custom header, so this blocks forged requests (CSRF).
    if request.method != "GET" and request.headers.get("X-Requested-With") != "MediClinicTrack":
        raise Problem("Request refused.", 403)

SQUEEZE = {"text/html", "text/css", "text/javascript", "application/javascript", "image/svg+xml"}

@app.after_request
def headers(r):
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    if ONLINE:
        r.headers["Strict-Transport-Security"] = "max-age=31536000"
    # Google sign-in needs the address of this page when it runs on http://localhost
    r.headers["Referrer-Policy"] = "no-referrer-when-downgrade" if request.path == "/app" and google_client_id() else "same-origin"
    if request.path.startswith("/api"):
        r.headers["Cache-Control"] = "no-store"
    elif r.status_code == 200 and "gzip" in request.headers.get("Accept-Encoding", "") and r.mimetype in SQUEEZE:
        # pages and scripts are sent compressed: about a quarter of the size, so less mobile data
        r.direct_passthrough = False
        r.set_data(gzip.compress(r.get_data(), 6))
        r.headers["Content-Encoding"] = "gzip"
        r.headers["Vary"] = "Accept-Encoding"
    return r

@app.errorhandler(Problem)
def show_problem(e):
    if "db" in g:
        g.db.rollback()
    return jsonify(error=e.message, **e.extra), e.code


# ---------- pages ----------
@app.get("/")
def home():
    return send_from_directory(os.path.join(HERE, "site"), "index.html")

@app.get("/app")
def booking_app():
    return send_from_directory(os.path.join(HERE, "site"), "app.html")

@app.get("/user")
@app.get("/user/<role_name>")
def user_portal(role_name=None):
    """Unified sign-in entry point; the authenticated account determines its workspace."""
    if role_name is not None and role_name not in {"patient", "reception", "clinician", "pharmacy", "manager", "admin"}:
        return jsonify(error="Unknown user role."), 404
    return send_from_directory(os.path.join(HERE, "site"), "app.html")

@app.get("/guide.js")
def guide():
    return send_from_directory(os.path.join(HERE, "site"), "guide.js")

@app.get("/sprints")
def sprint_page():
    return send_from_directory(os.path.join(HERE, "site"), "sprints.html")

@app.get("/vendor/<path:name>")
def vendor(name):
    return send_from_directory(os.path.join(HERE, "site", "vendor"), name)

@app.get("/img/<path:name>")
def images(name):
    return send_from_directory(os.path.join(HERE, "site", "img"), name)


# ---------- the group's sprint board ----------
# Project records live in their own file, team.db. They are not clinic data, and loading fresh sample data never erases them.
TEAM_STATES = ("To do", "Doing", "Done")
TEAM_NOTES = ("Check-in", "Impediment", "Decision", "Review", "Retro")

def team_db():
    if "team" not in g:
        g.team = sqlite3.connect(app.config.get("TEAM_DATABASE") or os.path.join(DATA, "team.db"), timeout=10)
        g.team.row_factory = sqlite3.Row
        g.team.executescript("""
            CREATE TABLE IF NOT EXISTS task_state (task_id TEXT PRIMARY KEY, status TEXT NOT NULL CHECK (status IN ('To do','Doing','Done')),
                evidence TEXT NOT NULL DEFAULT '', member TEXT NOT NULL, updated_at TEXT NOT NULL, CHECK (status <> 'Done' OR evidence <> ''));
            CREATE TABLE IF NOT EXISTS team_note (note_id INTEGER PRIMARY KEY, sprint INTEGER NOT NULL CHECK (sprint BETWEEN 1 AND 7), member TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('Check-in','Impediment','Decision','Review','Retro')), text TEXT NOT NULL, created_at TEXT NOT NULL);""")
    return g.team

@app.teardown_appcontext
def close_team(_):
    if "team" in g:
        g.pop("team").close()

def sprint_plan():
    with open(os.path.join(HERE, "sprints.json"), encoding="utf-8") as f:
        return json.load(f)

def team_member():
    who = field("member", "your name")
    if who not in [m["name"] for m in sprint_plan()["team"]]:
        raise Problem("Choose your name.")
    return who

@app.get("/api/team")
def team_board():
    editor = bool(one("SELECT 1 FROM user WHERE user_id=? AND active=1 AND role='admin'", session.get("uid")))
    states = {r["task_id"]: dict(r) for r in team_db().execute("SELECT * FROM task_state")}
    notes = [dict(r) for r in team_db().execute("SELECT * FROM team_note ORDER BY note_id DESC")] if editor else []
    return jsonify(**sprint_plan(), state=states, notes=notes, kinds=TEAM_NOTES, can_edit=editor)

@app.post("/api/team/task/<tid>")
@role("admin")
def team_task(tid):
    who, status = team_member(), field("status", "a status")
    proof = str((request.get_json(silent=True) or {}).get("evidence") or "").strip()[:300]
    if tid not in [t["id"] for s in sprint_plan()["sprints"] for t in s["tasks"]]:
        raise Problem("That task is not in the plan.", 404)
    if status not in TEAM_STATES:
        raise Problem("Choose To do, Doing or Done.")
    if status == "Done" and not proof:
        raise Problem("Say where the evidence is before you mark this done.")
    team_db().execute("INSERT OR REPLACE INTO task_state VALUES(?,?,?,?,?)", (tid, status, proof, who, datetime.now().strftime("%Y-%m-%d %H:%M")))
    team_db().commit()
    return team_board()

@app.post("/api/team/note")
@role("admin")
def team_note():
    who, kind, text, n = team_member(), field("kind", "the type of note"), field("text", "the note", 600), number("sprint", "a sprint")
    if kind not in TEAM_NOTES or not 1 <= n <= 7:
        raise Problem("Choose a sprint and a type of note.")
    team_db().execute("INSERT INTO team_note(sprint,member,kind,text,created_at) VALUES(?,?,?,?,?)", (n, who, kind, text, datetime.now().strftime("%Y-%m-%d %H:%M")))
    team_db().commit()
    return team_board()


# ---------- accounts ----------
ROLE_NAMES = {"patient": "Patient", "reception": "Reception", "clinician": "Clinician", "pharmacy": "Pharmacy", "manager": "Clinic manager", "admin": "Administrator"}


def last_admin(u):
    """True when this is the only administrator who can still sign in."""
    if u["role"] != "admin":
        return False
    n = one("""SELECT COUNT(*) AS n FROM user
               WHERE role='admin' AND active=1 AND failed_logins < ?""", MAX_FAILED_LOGINS)["n"]
    return n == 0

TRIES, FROM = {}, {}       # wrong sign-ins for names nobody has, and wrong sign-ins by address
NOBODY = generate_password_hash(secrets.token_hex(16))     # checked for unknown names, so both answers take the same time

@app.post("/api/login")
def login():
    name, pw = field("username", "your username"), field("password", "your password", 200)
    where, t = request.remote_addr or "?", time.time()
    recent = [x for x in FROM.get(where, []) if t - x < ADDRESS_MINUTES * 60]
    if len(recent) >= ADDRESS_LIMIT:
        raise Problem(f"Too many wrong tries from this address. Wait {ADDRESS_MINUTES} minutes and try again.", 429)
    u = one("SELECT * FROM user WHERE username=?", name)
    # A name nobody has locks after five tries too, so the answer never shows which names are real.
    if (u["failed_logins"] if u else TRIES.get(name.lower(), 0)) >= MAX_FAILED_LOGINS and not (u and last_admin(u)):
        raise Problem("This account is locked. Ask the administrator to unlock it.", 403)
    if u and u["failed_logins"] >= MAX_FAILED_LOGINS and last_admin(u):
        # Locking the only administrator would leave nobody able to unlock anyone.
        # Slow the guessing down instead, and leave the attempt in the audit log.
        time.sleep(min(8, u["failed_logins"] - MAX_FAILED_LOGINS + 2))
    right = check_password_hash(u["password_hash"] if u else NOBODY, pw)
    if not u or not u["active"] or not right:
        if len(FROM) > 5000: FROM.clear()
        FROM[where] = recent + [t]
        if u:
            db().execute("UPDATE user SET failed_logins=failed_logins+1 WHERE user_id=?", (u["user_id"],))
            audit("failed sign-in", u["user_id"]); db().commit()
        else:
            if len(TRIES) > 5000: TRIES.clear()
            TRIES[name.lower()] = TRIES.get(name.lower(), 0) + 1
        raise Problem("The username or password is wrong.", 401)
    page = (request.get_json(silent=True) or {}).get("as")        # each stakeholder has a sign-in page
    if page and page != u["role"]:                                # said only after the password is proved right
        raise Problem(f"This account belongs on another page. Choose {ROLE_NAMES[u['role']]} to sign in.", 403)
    db().execute("UPDATE user SET failed_logins=0 WHERE user_id=?", (u["user_id"],))
    session.clear(); session["uid"] = u["user_id"]; session["n"] = u["session_no"]; session.permanent = True
    audit("signed in"); db().commit()
    return me()

# ---------- a forgotten password ----------
# There is no email or SMS, so a person proves who they are at the desk. Reception checks a patient's ID,
# the administrator knows the staff member, and either gives a code that works once for 15 minutes.
CODE_MINUTES = 15

def new_code(u):
    code = f"{secrets.randbelow(10 ** 6):06d}"
    until = (now() + timedelta(minutes=CODE_MINUTES)).strftime("%Y-%m-%d %H:%M")
    db().execute("UPDATE user SET reset_hash=?, reset_until=? WHERE user_id=?", (generate_password_hash(code), until, u["user_id"]))
    TRIES.pop(("code", u["username"].lower()), None)
    audit(f"gave a password code for account {u['user_id']}"); db().commit()
    return jsonify(username=u["username"], code=code, until=until[11:])

@app.post("/api/desk/password-code")
@role("reception")
def patient_code():
    u = one("SELECT u.* FROM patient p JOIN user u USING(user_id) WHERE p.patient_id=? AND u.active=1", number("patient_id", "a patient"))
    if not u:
        raise Problem("This patient has no online account, so there is no password to change.", 409)
    return new_code(u)

@app.post("/api/admin/users/<int:uid>/password-code")
@role("admin")
def staff_code(uid):
    u = one("SELECT * FROM user WHERE user_id=? AND role!='patient' AND active=1", uid)
    if not u or uid == g.user["user_id"]:
        raise Problem("Choose another active staff account. Patients get their code at reception.", 409)
    return new_code(u)

@app.post("/api/password")
def choose_password():
    name, code, where, t = field("username", "your username"), field("code", "the six-digit code", 12).replace(" ", ""), request.remote_addr or "?", time.time()
    recent = [x for x in FROM.get(where, []) if t - x < ADDRESS_MINUTES * 60]
    if len(recent) >= ADDRESS_LIMIT:
        raise Problem(f"Too many wrong tries from this address. Wait {ADDRESS_MINUTES} minutes and try again.", 429)
    pw = password_field(); key = ("code", name.lower())
    u = one("SELECT * FROM user WHERE username=? AND active=1", name)
    right = check_password_hash(u["reset_hash"] if u and u["reset_hash"] else NOBODY, code)
    if not u or not u["reset_hash"] or not right or u["reset_until"] < now().strftime("%Y-%m-%d %H:%M"):
        FROM[where] = recent + [t]; TRIES[key] = TRIES.get(key, 0) + 1
        if u and TRIES[key] >= MAX_FAILED_LOGINS:              # five wrong codes, and the code is gone
            db().execute("UPDATE user SET reset_hash=NULL, reset_until=NULL WHERE user_id=?", (u["user_id"],))
        if u: audit("wrong password code", u["user_id"]); db().commit()
        raise Problem("That code is wrong, used or too old. Ask for a new one at reception, or from your administrator.", 401)
    db().execute("UPDATE user SET password_hash=?, failed_logins=0, session_no=session_no+1, reset_hash=NULL, reset_until=NULL WHERE user_id=?",
                 (generate_password_hash(pw), u["user_id"]))
    TRIES.pop(key, None); audit("chose a new password with a code", u["user_id"])
    p = one("SELECT patient_id FROM patient WHERE user_id=?", u["user_id"])
    if p: notify(p["patient_id"], "Your password was changed with a code from reception. If this was not you, call the clinic.")
    db().commit(); session.clear()
    return jsonify(ok=True)

# ---------- Google sign-in, for patients only ----------
def google_client_id():
    path = os.path.join(HERE, "google_client_id.txt")
    if app.config.get("GOOGLE_CLIENT_ID") is None:
        text = os.environ.get("GOOGLE_CLIENT_ID", "")
        if not text and os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                text = f.read()
        app.config["GOOGLE_CLIENT_ID"] = text.strip()
    return app.config["GOOGLE_CLIENT_ID"]

def verify_google(token):
    """Google's own library checks the signature, the audience, the issuer and the expiry."""
    from google.auth.transport import requests
    from google.oauth2 import id_token
    return id_token.verify_oauth2_token(token, requests.Request(), google_client_id())

@app.get("/api/google")
def google_setup():
    session["google_nonce"] = secrets.token_urlsafe(16)      # ties the answer from Google to this browser
    return jsonify(client_id=google_client_id(), nonce=session["google_nonce"])

@app.post("/api/google")
def google_login():
    if not google_client_id():
        raise Problem("Google sign-in is not switched on yet. Use your username and password.", 503)
    nonce = session.pop("google_nonce", None)
    try:
        who = verify_google(field("credential", "the Google answer", 5000))
    except ImportError:
        raise Problem("Google sign-in needs one more install: pip install google-auth requests", 503)
    except Problem:
        raise
    except Exception:
        raise Problem("Google could not confirm this sign-in. Try again.", 401)
    if not nonce or who.get("nonce") != nonce:
        raise Problem("This Google sign-in has expired. Try again.", 401)
    u = one("SELECT * FROM user WHERE google_sub=?", who["sub"])     # the account number, because an email can change
    session.clear()
    if not u:
        session["google_new"] = who["sub"]
        return jsonify(needs_details=True, name=who.get("name", ""))
    if not u["active"] or u["role"] != "patient":
        raise Problem("This account cannot sign in with Google.", 403)
    session["uid"] = u["user_id"]; session["n"] = u["session_no"]; session.permanent = True
    audit("signed in with Google"); db().commit()
    return me()

@app.post("/api/google/finish")
def google_finish():
    """First visit: Google does not know the date of birth or phone number, so ask once."""
    sub = session.get("google_new")
    if not sub:
        raise Problem("Start again with Google.", 401)
    if not (request.get_json(silent=True) or {}).get("consent"):
        raise Problem("Tick the box to agree to how your details are used.")
    try:
        uid = db().execute("INSERT INTO user(username,password_hash,role,google_sub) VALUES(?,?,'patient',?)",
                           ("google-" + secrets.token_hex(4), generate_password_hash(secrets.token_urlsafe(32)), sub)).lastrowid
    except sqlite3.IntegrityError:
        raise Problem("This Google account is already registered. Sign in again.", 409)
    pid = add_patient(uid)
    audit(f"registered patient {pid} with Google", uid); db().commit()
    session.clear(); session["uid"] = uid; session.permanent = True
    return me()

@app.post("/api/logout")
def logout():
    """Ends every open session of this account, on every computer. On a shared clinic computer that is the safe choice."""
    if db().execute("UPDATE user SET session_no=session_no+1 WHERE user_id=? AND session_no=?", (session.get("uid"), session.get("n", 0))).rowcount:
        audit("signed out")
    db().commit(); session.clear()
    return jsonify(ok=True)

@app.get("/api/me")
@role()
def me():
    u = one("""SELECT u.username, u.role, COALESCE(p.full_name, c.full_name, u.username) AS name
               FROM user u LEFT JOIN patient p USING(user_id) LEFT JOIN clinician c USING(user_id) WHERE u.user_id=?""", session["uid"])
    return jsonify(**u, now=stamp(), demo=bool(app.config["CLOCK_OFFSET"]), cancel_hours=CANCEL_HOURS)

def add_patient(user_id=None):
    name, phone = field("full_name", "the full name"), phone_field()
    dob = a_date(field("date_of_birth", "the date of birth"), "the date of birth")
    if not date(1900, 1, 1) <= dob <= now().date():
        raise Problem("Check the date of birth.")
    # A new phone number is the commonest way one person ends up with two records.
    # Name and date of birth together decide it; reception can check and join records.
    if one("SELECT 1 FROM patient WHERE full_name=? AND date_of_birth=?", name, dob.isoformat()):
        raise Problem("A patient with this name and date of birth is already registered. "
                      "Reception can check it is you and update the phone number.", 409)
    try:
        return db().execute("INSERT INTO patient(user_id,full_name,date_of_birth,phone) VALUES(?,?,?,?)",
                            (user_id, name, dob.isoformat(), phone)).lastrowid
    except sqlite3.IntegrityError:
        raise Problem("A record with this name, date of birth and phone already exists. Reception can help.", 409)

def add_user(role_name):
    try:
        TRIES.pop(field("username", "a username", 30).lower(), None)
        return db().execute("INSERT INTO user(username,password_hash,role) VALUES(?,?,?)",
                            (field("username", "a username", 30), generate_password_hash(password_field()), role_name)).lastrowid
    except sqlite3.IntegrityError:
        raise Problem("That username is taken. Choose another.", 409)

@app.post("/api/register")
def register():
    if not (request.get_json(silent=True) or {}).get("consent"):
        raise Problem("Tick the box to agree to how your details are used.")
    uid = add_user("patient"); pid = add_patient(uid)
    audit(f"registered patient {pid}", uid); db().commit()
    session.clear(); session["uid"] = uid; session.permanent = True
    return me()


# ---------- public: what the walk-through shows. No patient details, so no sign-in ----------
FREE = "s.starts_at > ? AND NOT EXISTS (SELECT 1 FROM appointment a WHERE a.slot_id=s.slot_id AND a.status<>'Cancelled')"

@app.get("/api/public/clinics")
def public_clinics():
    today = now().date().isoformat()
    free = {r["clinic_id"]: r for r in rows(f"""SELECT c.clinic_id, SUM(date(s.starts_at)=?) AS today, MIN(s.starts_at) AS next
                                               FROM slot s JOIN clinician c USING(clinician_id) WHERE {FREE} GROUP BY c.clinic_id""", today, stamp())}
    clinics = rows("SELECT clinic_id, name FROM clinic ORDER BY clinic_id")
    for c in clinics:
        f = free.get(c["clinic_id"], {})
        c.update(free_today=f.get("today") or 0, next=f.get("next"), services={}, line=line_now(c["clinic_id"], False))
    for r in rows("SELECT clinic_id, name, basis, reason FROM clinic_service JOIN service USING(service_id)"):
        clinics[r["clinic_id"] - 1]["services"][r["name"]] = [r["basis"], r["reason"]]
    return jsonify(now=stamp(), traffic=[r["traffic"] for r in rows("SELECT traffic FROM clinic ORDER BY clinic_id")], ambulances=fleet(), needs=[r["name"] for r in rows("SELECT name FROM service ORDER BY service_id")], clinics=clinics)

@app.get("/api/public/medicines")
def public_medicines():
    out = {r["name"]: {"name": r["name"], "in stock": [], "low": [], "out": []} for r in rows("SELECT name FROM medicine ORDER BY medicine_id")}
    for r in rows("SELECT m.name, s.level, c.name AS clinic FROM medicine_stock s JOIN medicine m USING(medicine_id) JOIN clinic c USING(clinic_id) ORDER BY clinic_id"):
        out[r["name"]][r["level"]].append(r["clinic"])
    return jsonify(list(out.values()))

@app.get("/api/public/clinics/<int:cid>")
def public_clinic(cid):
    rooms = rows("SELECT room_id, name, kind, state FROM room WHERE clinic_id=? ORDER BY room_id", cid)
    if not rooms:
        raise Problem("Clinic not found.", 404)
    people = staff(cid)
    for p in people:
        first = one(f"SELECT date(MIN(s.starts_at)) AS d FROM slot s WHERE s.clinician_id=? AND {FREE}", p["clinician_id"], stamp())["d"]
        p["day"] = first
        p["times"] = rows(f"SELECT s.slot_id, substr(s.starts_at,12) AS time FROM slot s WHERE s.clinician_id=? AND date(s.starts_at)=? AND {FREE} ORDER BY s.starts_at",
                          p["clinician_id"], first, stamp()) if first else []
    best = min((dict(clinic_id=k["clinic_id"], clinic=k["name"], total=line_now(k["clinic_id"], False)["total"]) for k in rows("SELECT clinic_id, name FROM clinic WHERE clinic_id<>?", cid)), key=lambda x: 9999 if x["total"] is None else x["total"])
    return jsonify(quicker=best, rooms=rooms, clinicians=people, ambulances=fleet(cid), line=line_now(cid), medicines=shelf(cid))

# ---------- the visit: four queues, one token ----------
STAGES = ["registration", "vitals", "consult", "pharmacy"]
STAGE_NAMES = {"registration": "Registration", "vitals": "Vital signs", "consult": "Consultation", "pharmacy": "Pharmacy"}
MINUTES = {"registration": 5, "vitals": 5, "consult": 12, "pharmacy": 6}      # assumptions for the prototype; the manager's page shows real averages
STAGE_ROLE = {"registration": "reception", "vitals": "clinician", "consult": "clinician", "pharmacy": "pharmacy"}
ORDER = "ORDER BY q.priority='urgent' DESC, q.queue_id"                        # urgent first, then the token order, at every stage

def staff(cid):
    """Where each clinician is now: the newest line in the register."""
    return rows("""SELECT c.clinician_id, c.full_name, c.profession, c.room_id, m.name AS room, COALESCE(r.state,'out') AS state, r.back_at, COALESCE(r.duty,'consult') AS duty
                   FROM clinician c LEFT JOIN room m USING(room_id)
                   LEFT JOIN register r ON r.register_id=(SELECT MAX(register_id) FROM register x WHERE x.clinician_id=c.clinician_id)
                   WHERE c.clinic_id=? ORDER BY c.clinician_id""", cid)

def token(cid, ticket):
    """What people see: the clinic's letter and number, then their place in today's count, such as M1-06."""
    return f"{one('SELECT name FROM clinic WHERE clinic_id=?', cid)['name'][0]}{cid}-{ticket:02d}"

def board(cid):
    """Who is at each stage of one clinic, and how many people can be served there at once."""
    if g.get("user") and g.user["role"] in ("reception", "clinician"):
        audit_read(f"patient names at clinic {cid}")
    people, b = staff(cid), {}
    active = rows(f"SELECT q.*, p.full_name AS patient FROM queue_entry q LEFT JOIN patient p USING(patient_id) WHERE q.clinic_id=? AND q.status IN ('waiting','called') {ORDER}", cid)
    desks = {r["stage"]: r["points"] for r in rows("SELECT stage, points FROM service_point WHERE clinic_id=?", cid)}
    clock = now().strftime("%H:%M")
    for st in STAGES:
        here = [q for q in active if q["stage"] == st]
        points, delay = desks.get(st, 0), 0
        if st in ("vitals", "consult"):
            on = [p for p in people if p["duty"] == st]
            points = sum(p["state"] == "in" for p in on)
            back = sorted(p["back_at"] for p in on if p["state"] == "away" and p["back_at"])
            if not points:
                delay = max(0, int(back[0][:2]) * 60 + int(back[0][3:]) - int(clock[:2]) * 60 - int(clock[3:])) if back else None
        b[st] = dict(waiting=[q for q in here if q["status"] == "waiting"], called=[q for q in here if q["status"] == "called"], points=points, delay=delay)
    return b, people

def plan(b, stage, ahead):
    """Walk one person through the stages that are left. Queues ahead keep moving while they are busy elsewhere."""
    t, steps = 0, []
    for st in STAGES[STAGES.index(stage):]:
        q = b[st]
        n = ahead if st == stage else len(q["waiting"])
        if q["delay"] is None or t is None:
            t = None; steps.append(dict(stage=st, wait=None, start=None, end=None)); continue
        start = max(t, q["delay"] + math.ceil(n / max(q["points"], 1)) * MINUTES[st])
        steps.append(dict(stage=st, wait=start - t, start=start, end=start + MINUTES[st])); t = start + MINUTES[st]
    return steps

def at(minutes):
    return None if minutes is None else (now() + timedelta(minutes=minutes)).strftime("%H:%M")

def line_now(cid, full=True):
    b, people = board(cid)
    c = one("SELECT seats, distancing FROM clinic WHERE clinic_id=?", cid)
    waiting = [q for st in STAGES for q in b[st]["waiting"]]
    home, desk = plan(b, "vitals", len(b["vitals"]["waiting"])), plan(b, "registration", len(b["registration"]["waiting"]))
    total, wait = home[-1]["end"], None if home[-1]["end"] is None else sum(x["wait"] for x in home)
    usable = (c["seats"] + 1) // 2 if c["distancing"] else c["seats"]
    out = dict(waiting=len(waiting), urgent=sum(q["priority"] == "urgent" for q in waiting), minutes=wait, total=total, leave=at(total), walk_in_total=desk[-1]["end"],
               level="busy" if wait is None or wait >= 45 else "steady" if wait >= 15 else "quiet", distancing=c["distancing"],
               seats_free=max(0, usable - sum(q["seat"] is not None for q in waiting)))
    if full:
        out["stages"] = [dict(stage=st, name=STAGE_NAMES[st], waiting=len(b[st]["waiting"]), points=b[st]["points"], serving=[token(cid, q["ticket"]) for q in b[st]["called"]],
                              wait=None if b[st]["delay"] is None else b[st]["delay"] + math.ceil(len(b[st]["waiting"]) / max(b[st]["points"], 1)) * MINUTES[st],
                              tokens=[dict(token=token(cid, q["ticket"]), urgent=q["priority"] == "urgent") for q in b[st]["waiting"][:12]]) for st in STAGES]
        slow = [x for x in out["stages"] if x["waiting"]]
        out["slowest"] = max(slow, key=lambda x: 999 if x["wait"] is None else x["wait"])["stage"] if slow else None
    return out

def step(qid, stage, **when):
    """The visit record: when a person entered, was called to and finished each stage."""
    db().execute("INSERT OR IGNORE INTO visit_step(queue_id,stage,entered_at) VALUES(?,?,?)", (qid, stage, stamp()))
    for k in when:
        db().execute(f"UPDATE visit_step SET {k}=? WHERE queue_id=? AND stage=?", (stamp(), qid, stage))

def join(cid, patient_id, place, priority="routine", stage=None, appointment_id=None, commit=True):
    c = one("SELECT seats, distancing FROM clinic WHERE clinic_id=?", cid)
    if not c:
        raise Problem("Choose a clinic.", 404)
    stage = stage or ("vitals" if patient_id else "registration")            # registered patients skip the first queue
    taken = {r["seat"] for r in rows("SELECT seat FROM queue_entry WHERE clinic_id=? AND status='waiting' AND seat IS NOT NULL", cid)}
    seat = next((n for n in range(1, c["seats"] + 1, 2 if c["distancing"] else 1) if n not in taken), None)
    ticket = one("SELECT COALESCE(MAX(ticket),0)+1 AS n FROM queue_entry WHERE clinic_id=? AND date(joined_at)=?", cid, now().date().isoformat())["n"]
    try:
        qid = db().execute("INSERT INTO queue_entry(clinic_id,patient_id,appointment_id,ticket,seat,priority,place,stage,joined_at) VALUES(?,?,?,?,?,?,?,?,?)",
                           (cid, patient_id, appointment_id, ticket, seat, priority, place, stage, stamp())).lastrowid
    except sqlite3.IntegrityError:
        db().rollback()
        if patient_id and one("SELECT 1 FROM queue_entry WHERE patient_id=? AND status IN ('waiting','called')", patient_id):
            raise Problem("This patient already has a token. Finish or give up that visit first.", 409)
        raise Problem("Someone took that place at the same moment. Try again.", 409)
    step(qid, stage); audit(f"token {token(cid, ticket)} starts at {stage}")
    if commit:
        db().commit()
    return qid

def advance(q, after=None):
    """Finish this stage and move to the next one, or end the visit."""
    i = STAGES.index(q["stage"]) + 1
    step(q["queue_id"], q["stage"], finished_at=1)
    nxt = after or (STAGES[i] if i < len(STAGES) else "done")
    if nxt == "done":
        db().execute("UPDATE queue_entry SET status='done' WHERE queue_id=?", (q["queue_id"],))
        if q["appointment_id"]:
            db().execute("UPDATE appointment SET status='Seen' WHERE appointment_id=? AND status='Arrived'", (q["appointment_id"],))
    else:
        db().execute("UPDATE queue_entry SET stage=?, status='waiting', served_by=NULL WHERE queue_id=?", (nxt, q["queue_id"]))
        step(q["queue_id"], nxt)
    audit(f"token {token(q['clinic_id'], q['ticket'])}: {q['stage']} to {nxt}")

def my_patient_id():
    return one("SELECT patient_id FROM patient WHERE user_id=?", g.user["user_id"])["patient_id"]

def my_repeats(pid):
    return rows("""SELECT r.prescription_id, m.name, r.directions, r.repeats_left FROM prescription r JOIN queue_entry q USING(queue_id) JOIN medicine m USING(medicine_id)
                   WHERE q.patient_id=? AND r.status='collected' AND r.repeats_left>0 ORDER BY r.prescription_id""", pid)

@app.get("/api/line")
@role("patient")
def my_line():
    pid = my_patient_id()
    q = one("SELECT q.*, k.name AS clinic, k.distancing FROM queue_entry q JOIN clinic k USING(clinic_id) WHERE patient_id=? AND status IN ('waiting','called')", pid)
    if not q:
        return jsonify(ticket=None, repeats=my_repeats(pid))
    cid = q["clinic_id"]; b, people = board(cid); here = b[q["stage"]]
    ids = [x["queue_id"] for x in here["waiting"]]; called = q["status"] == "called"
    ahead = 0 if called else ids.index(q["queue_id"])
    todo = plan(b, q["stage"], ahead)
    if called:                                                              # being served now, so there is no wait at this stage
        b[q["stage"]]["delay"], b[q["stage"]]["points"] = 0, max(1, here["points"]); todo = plan(b, q["stage"], 0)
    past = {r["stage"]: r for r in rows("SELECT * FROM visit_step WHERE queue_id=?", q["queue_id"])}
    steps = []
    for st in STAGES:
        x = next((t for t in todo if t["stage"] == st), None)
        state = "now" if st == q["stage"] else "next" if x else "done" if st in past else "skipped"
        steps.append(dict(stage=st, name=STAGE_NAMES[st], state=state, at=at(x["start"]) if x else (past[st]["finished_at"] or "")[11:] if st in past else None, waiting=len(b[st]["waiting"])))
    who = next((p for p in people if p["clinician_id"] == q["served_by"]), None)
    doctor = min((p for p in people if p["duty"] == "consult" and p["state"] != "out"), key=lambda p: (p["state"] != "in", p["back_at"] or ""), default=None)
    meds = rows("SELECT m.medicine_id, m.name, r.directions, r.status FROM prescription r JOIN medicine m USING(medicine_id) WHERE queue_id=?", q["queue_id"])
    for x in meds:
        x["level"] = one("SELECT level FROM medicine_stock WHERE clinic_id=? AND medicine_id=?", cid, x["medicine_id"])["level"]
        x["elsewhere"] = [r["name"] for r in rows("SELECT k.name FROM medicine_stock s JOIN clinic k USING(clinic_id) WHERE medicine_id=? AND level='in stock' ORDER BY clinic_id LIMIT 3", x["medicine_id"])] if x["level"] == "out" else []
    return jsonify(ticket=q["ticket"], token=token(cid, q["ticket"]), clinic=q["clinic"], clinic_id=cid, seat=q["seat"], priority=q["priority"], place=q["place"], status=q["status"],
                   stage=q["stage"], stage_name=STAGE_NAMES[q["stage"]], ahead=ahead, minutes=todo[0]["wait"], total=todo[-1]["end"], leave=at(todo[-1]["end"]), steps=steps,
                   serving=[token(cid, x["ticket"]) for x in here["called"]], distancing=q["distancing"], staff=people, served_by=who, doctor=doctor, medicines=meds, now=stamp())

@app.post("/api/line")
@role("patient")
def join_line():
    body, pid, cid = request.get_json(silent=True) or {}, my_patient_id(), number("clinic_id", "a clinic")
    if body.get("repeat"):                                                  # repeat medicine goes straight to the pharmacy
        again = my_repeats(pid)
        if not again:
            raise Problem("You have no repeat medicine left. Take a normal token to see a clinician.", 409)
        qid = join(cid, pid, "home", stage="pharmacy", commit=False)
        for r in again:
            db().execute("INSERT INTO prescription(queue_id,medicine_id,directions,repeats_left,status) SELECT ?,medicine_id,directions,repeats_left-1,'sent' FROM prescription WHERE prescription_id=?", (qid, r["prescription_id"]))
            db().execute("UPDATE prescription SET repeats_left=0 WHERE prescription_id=?", (r["prescription_id"],))
        db().commit()
    else:
        join(cid, pid, "home", "check" if body.get("urgent") else "routine")
    return my_line()

@app.post("/api/line/here")
@role("patient")
def i_am_here():
    db().execute("UPDATE queue_entry SET place='here' WHERE patient_id=? AND status='waiting'", (my_patient_id(),)); audit("arrived, by phone"); db().commit()
    return my_line()

@app.post("/api/line/leave")
@role("patient")
def leave_line():
    if one("SELECT 1 FROM queue_entry q JOIN prescription USING(queue_id) WHERE patient_id=? AND q.status='waiting'", my_patient_id()):
        raise Problem("Your medicine is being prepared. Please tell the pharmacy if you cannot collect it.", 409)
    db().execute("UPDATE queue_entry SET status='left' WHERE patient_id=? AND status='waiting'", (my_patient_id(),)); audit("left the line"); db().commit()
    return jsonify(ok=True)

@app.get("/api/quick")
@role("patient")
def quick():
    """The fastest ways to be seen: clinics by total visit time today, and the soonest bookable times."""
    need = request.args.get("need") or None
    ok = {r["clinic_id"] for r in rows("SELECT clinic_id FROM clinic_service JOIN service USING(service_id) WHERE name=?", need)} if need else None
    names = {r["clinic_id"]: r["name"] for r in rows("SELECT clinic_id, name FROM clinic")}
    today = []
    for cid in names:
        if ok is None or cid in ok:
            l = line_now(cid, False)
            if l["total"] is not None:
                today.append(dict(clinic_id=cid, clinic=names[cid], waiting=l["waiting"], total=l["total"], leave=l["leave"], walk_in_total=l["walk_in_total"]))
    soon = rows(f"""SELECT k.clinic_id, k.name AS clinic, c.clinician_id, c.full_name AS clinician, s.slot_id, MIN(s.starts_at) AS starts_at
                    FROM slot s JOIN clinician c USING(clinician_id) JOIN clinic k USING(clinic_id) WHERE {FREE} AND c.profession='Doctor'
                    AND s.starts_at NOT IN (SELECT x.starts_at FROM appointment a JOIN slot x USING(slot_id) WHERE a.patient_id=? AND a.status<>'Cancelled')
                    GROUP BY k.clinic_id ORDER BY starts_at, k.clinic_id""", stamp(), my_patient_id())
    return jsonify(today=sorted(today, key=lambda x: x["total"])[:3], soonest=[x for x in soon if ok is None or x["clinic_id"] in ok][:3], needs=[r["name"] for r in rows("SELECT name FROM service ORDER BY service_id")])


# ---------- staff at each stage ----------
def in_line(qid):
    q = one("SELECT * FROM queue_entry WHERE queue_id=? AND status IN ('waiting','called')", qid)
    if not q:
        raise Problem("That token is no longer in the line.", 404)
    if STAGE_ROLE[q["stage"]] != g.user["role"]:
        raise Problem(f"This token is at {STAGE_NAMES[q['stage']].lower()}. Staff there will call it.", 403)
    if g.user["role"] == "clinician" and q["clinic_id"] != one("SELECT clinic_id FROM clinician WHERE user_id=?", g.user["user_id"])["clinic_id"]:
        raise Problem("That token belongs to another clinic.", 404)
    return q

def tags(cid, l):
    return [dict(queue_id=q["queue_id"], token=token(cid, q["ticket"]), patient=q["patient"] or "Walk-in", priority=q["priority"], place=q["place"], seat=q["seat"], status=q["status"], note=q["note"]) for q in l]

@app.get("/api/desk/line")
@role("reception")
def desk_line():
    cid = clinic_filter() or 1
    b, _ = board(cid)
    return jsonify(now=line_now(cid), stages={st: tags(cid, b[st]["called"] + b[st]["waiting"]) for st in STAGES})

@app.post("/api/queue/<int:qid>/call")
@role("reception", "clinician", "pharmacy")
def call_token(qid):
    q = in_line(qid)
    who = my_clinician_id() if g.user["role"] == "clinician" else None
    if not db().execute("UPDATE queue_entry SET status='called', place='here', called_at=?, served_by=? WHERE queue_id=? AND status='waiting'", (now().isoformat(), who, qid)).rowcount:
        raise Problem("Someone has just called this token. Call the next one.", 409)
    step(qid, q["stage"], called_at=1)
    room = {"registration": "the reception desk", "vitals": "the treatment room", "pharmacy": "the pharmacy"}.get(q["stage"]) or (one("SELECT m.name FROM clinician JOIN room m USING(room_id) WHERE clinician_id=?", who) or {"name": "the consulting room"})["name"]
    if q["patient_id"]:
        notify(q["patient_id"], f"Token {token(q['clinic_id'], q['ticket'])}: it is your turn. Please go to {room}.")
    audit(f"token {token(q['clinic_id'], q['ticket'])} called to {q['stage']}"); db().commit()
    return jsonify(ok=True)

@app.post("/api/desk/line/<int:qid>")
@role("reception")
def desk_move(qid):
    act = field("action", "an action")
    q = one("SELECT * FROM queue_entry WHERE queue_id=? AND status IN ('waiting','called')", qid)
    sql = {"arrive": "place='here'", "urgent": "priority='urgent'", "routine": "priority='routine'", "left": "status='left'"}.get(act)
    if not q or not (sql or act == "registered"):
        raise Problem("That token is no longer in the line.", 404)
    if act == "registered":
        in_line(qid); advance(q)
    else:
        db().execute(f"UPDATE queue_entry SET {sql} WHERE queue_id=?", (qid,)); audit(f"token {token(q['clinic_id'], q['ticket'])}: {act}")
    db().commit()
    return jsonify(ok=True)

@app.post("/api/desk/line/<int:qid>/note")
@role("reception")
def desk_note(qid):
    """A practical note for the next person who calls this token: an interpreter, a wheelchair,
    a parent with a sleeping child. Never clinical: that belongs to the clinician."""
    q = one("SELECT * FROM queue_entry WHERE queue_id=? AND status IN ('waiting','called')", qid)
    if not q:
        raise Problem("That token is no longer in the line.", 404)
    text = str((request.get_json(silent=True) or {}).get("note") or "").strip()
    if len(text) > 120:
        raise Problem("Keep the note to 120 characters.")
    db().execute("UPDATE queue_entry SET note=? WHERE queue_id=?", (text or None, qid))
    # the record says a note changed, never what it says: notes can name a person's needs
    audit(f"note {'set' if text else 'cleared'} on token {token(q['clinic_id'], q['ticket'])}")
    db().commit()
    return jsonify(note=text or None)

@app.post("/api/desk/walk-in")
@role("reception")
def walk_in():
    join(number("clinic_id", "a clinic"), None, "here")
    return jsonify(ok=True), 201

@app.post("/api/desk/points")
@role("reception")
def points():
    """Open or close an extra registration desk or pharmacy window."""
    cid, st, n = number("clinic_id", "a clinic"), field("stage", "a stage"), number("points", "how many")
    if st not in ("registration", "pharmacy") or not 1 <= n <= 3:
        raise Problem("Choose 1 to 3 desks at registration or the pharmacy.")
    db().execute("UPDATE service_point SET points=? WHERE clinic_id=? AND stage=?", (n, cid, st)); audit(f"{st} at clinic {cid}: {n} open"); db().commit()
    return jsonify(ok=True)

@app.post("/api/desk/distancing")
@role("reception")
def distancing():
    cid, on = allowed_clinic(number("clinic_id", "a clinic")), int(bool((request.get_json(silent=True) or {}).get("on")))
    db().execute("UPDATE clinic SET distancing=? WHERE clinic_id=?", (on, cid)); audit(f"distancing {'on' if on else 'off'} at clinic {cid}"); db().commit()
    return jsonify(ok=True)

@app.post("/api/queue/<int:qid>/vitals")
@role("clinician")
def save_vitals(qid):
    q = in_line(qid)
    if q["stage"] != "vitals" or q["status"] != "called":
        raise Problem("Call this token first.", 409)
    body, vals = request.get_json(silent=True) or {}, []
    for key, label, low, high in (("temperature", "temperature", 30, 45), ("systolic", "upper blood pressure", 50, 260), ("diastolic", "lower blood pressure", 30, 160), ("pulse", "pulse", 25, 230)):
        try:
            v = float(body.get(key))
        except (TypeError, ValueError):
            raise Problem(f"Enter the {label}.")
        if not low <= v <= high:
            raise Problem(f"Check the {label}. It should be between {low} and {high}.")
        vals.append(v)
    db().execute("INSERT OR REPLACE INTO vitals(queue_id,temperature,systolic,diastolic,pulse,taken_by) VALUES(?,?,?,?,?,?)", (qid, *vals, my_clinician_id()))
    advance(q); db().commit()
    return jsonify(ok=True)

@app.post("/api/queue/<int:qid>/consult")
@role("clinician")
def finish_consult(qid):
    """End the consultation. The prescription reaches the pharmacy at once, so packing starts while the patient walks over."""
    q = in_line(qid)
    if q["stage"] != "consult" or q["status"] != "called":
        raise Problem("Call this token first.", 409)
    body = request.get_json(silent=True) or {}
    meds = body.get("medicines") or []
    due = None
    if body.get("due_date"):
        # a follow-up hangs on a booking; a walk-in gets one by booking a visit first
        if not q["appointment_id"]:
            raise Problem("A follow-up needs a booking. Finish without one, then ask reception to book the patient's next visit.", 409)
        due = a_date(field("due_date", "the follow-up date"), "the follow-up date")
        if due <= now().date():
            raise Problem("Choose a follow-up date after today.")
        note = field("instruction", "what the follow-up is for", 200)
    for x in meds:
        if not one("SELECT 1 FROM medicine WHERE medicine_id=?", x.get("medicine_id")) or not str(x.get("directions") or "").strip():
            raise Problem("Add directions for each medicine.")
    for x in meds:
        if not one("SELECT 1 FROM medicine WHERE medicine_id=?", x.get("medicine_id")) or not str(x.get("directions") or "").strip():
            raise Problem("Add directions for each medicine.")
        db().execute("INSERT INTO prescription(queue_id,medicine_id,directions,repeats_left,status) VALUES(?,?,?,?,'sent')",
                     (qid, x["medicine_id"], str(x["directions"]).strip()[:200], max(0, min(5, int(x.get("repeats") or 0)))))
    advance(q, None if meds else "done")
    if q["appointment_id"]:
        db().execute("UPDATE appointment SET status='Seen' WHERE appointment_id=? AND status='Arrived'", (q["appointment_id"],))
        if due:
            pid = one("SELECT patient_id FROM appointment WHERE appointment_id=?", q["appointment_id"])["patient_id"]
            db().execute("INSERT INTO follow_up(appointment_id,due_date,instruction) VALUES(?,?,?)", (q["appointment_id"], due.isoformat(), note))
            notify(pid, f"A follow-up is due by {due.isoformat()}. Book a follow-up visit before then.")
            audit(f"MCT-{q['appointment_id']} follow-up set")
    db().commit()
    return jsonify(ok=True)

@app.get("/api/pharmacy")
@role("pharmacy")
def pharmacy():
    cid = clinic_filter() or 1
    b, _ = board(cid)
    out = tags(cid, b["pharmacy"]["called"] + b["pharmacy"]["waiting"])
    for q in out:
        q["medicines"] = rows("""SELECT m.name, r.directions, r.status, s.level FROM prescription r JOIN medicine m USING(medicine_id)
                                 JOIN medicine_stock s ON s.medicine_id=r.medicine_id AND s.clinic_id=? WHERE queue_id=?""", cid, q["queue_id"])
    return jsonify(now=line_now(cid), waiting=out, stock=shelf(cid))

@app.post("/api/queue/<int:qid>/<act>")
@role("pharmacy")
def dispense(qid, act):
    q = in_line(qid)
    if act == "ready":
        db().execute("UPDATE prescription SET status='ready' WHERE queue_id=? AND status='sent'", (qid,))
        if q["patient_id"]:
            notify(q["patient_id"], f"Token {token(q['clinic_id'], q['ticket'])}: your medicine is ready to collect.")
        audit(f"token {token(q['clinic_id'], q['ticket'])}: medicine ready")
    elif act == "collected":
        db().execute("UPDATE prescription SET status='collected' WHERE queue_id=?", (qid,)); advance(q)
    else:
        raise Problem("Page not found.", 404)
    db().commit()
    return jsonify(ok=True)

def shelf(cid):
    return rows("SELECT medicine_id, name, level FROM medicine_stock JOIN medicine USING(medicine_id) WHERE clinic_id=? ORDER BY medicine_id", cid)

@app.post("/api/pharmacy/stock/<int:mid>")
@role("pharmacy")
def set_stock(mid):
    cid, level = allowed_clinic(number("clinic_id", "a clinic")), field("level", "a stock level")
    if level not in ("in stock", "low", "out"):
        raise Problem("Choose in stock, low or out.")
    db().execute("UPDATE medicine_stock SET level=? WHERE clinic_id=? AND medicine_id=?", (level, cid, mid)); audit(f"medicine {mid} at clinic {cid}: {level}"); db().commit()
    return jsonify(ok=True)

@app.post("/api/my-register")
@role("clinician")
def sign_register():
    """The doctor's register: in, away until a time, or out for the day, and which queue this person is serving."""
    state, back, duty = field("state", "a status"), None, (request.get_json(silent=True) or {}).get("duty")
    if state not in ("in", "away", "out"):
        raise Problem("Choose in, away or out.")
    if state == "away":
        back = field("back_at", "the time you will be back", 5)
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", back) or back <= now().strftime("%H:%M"):
            raise Problem("Enter a time later today that you will be back.")
    if duty not in ("vitals", "consult"):
        me = my_clinician_id(); duty = next(p["duty"] for p in staff(one("SELECT clinic_id FROM clinician WHERE clinician_id=?", me)["clinic_id"]) if p["clinician_id"] == me)
    db().execute("INSERT INTO register(clinician_id,state,back_at,duty,signed_at) VALUES(?,?,?,?,?)", (my_clinician_id(), state, back, duty, stamp()))
    audit(f"register: {state}" + (f" until {back}" if back else "") + f", {duty}"); db().commit()
    return jsonify(ok=True)

SPEED = {"light": 50, "busy": 30, "heavy": 18}      # km per hour, an assumption for the prototype

def fleet(cid=None):
    """Ambulances, nearest first for one clinic. Minutes are an estimate: straight line x 1.3, slowed by traffic, plus 2 to set off."""
    cars = rows("""SELECT a.ambulance_id, a.callsign, a.state, a.base_id, a.going_to, b.name AS base, g.name AS going, b.lat, b.lon, b.traffic
                   FROM ambulance a JOIN clinic b ON b.clinic_id=a.base_id LEFT JOIN clinic g ON g.clinic_id=a.going_to ORDER BY a.callsign""")
    to = one("SELECT lat, lon, traffic FROM clinic WHERE clinic_id=?", cid) if cid else None
    for c in cars:
        lat, lon, jam = c.pop("lat"), c.pop("lon"), c.pop("traffic")
        if to:
            km = 1.3 * math.hypot((lat - to["lat"]) * 110.8, (lon - to["lon"]) * 101.2)
            worst = min(SPEED[jam], SPEED[to["traffic"]]) if km else SPEED["light"]
            c.update(km=round(km, 1), minutes=round(2 + 60 * km / worst), traffic=to["traffic"])
    return sorted(cars, key=lambda c: (c["state"] != "available", c["minutes"])) if to else cars


# ---------- booking ----------
@app.get("/api/options")
@role()
def options():
    return jsonify(types=rows("SELECT * FROM appointment_type ORDER BY type_id"),
                   clinics=rows("SELECT clinic_id, name, area, sector FROM clinic ORDER BY clinic_id"),
                   clinicians=rows("""SELECT c.clinician_id, c.full_name, c.profession, c.clinic_id, r.name AS room
                                      FROM clinician c LEFT JOIN room r USING(room_id) ORDER BY c.clinician_id"""))

@app.get("/api/slots")
@role("patient", "reception", "manager")
def slots():
    d = a_date(request.args.get("date"), "the day")
    return jsonify(rows("""SELECT s.slot_id, substr(s.starts_at,12) AS time,
                             (s.starts_at <= ?) AS past,
                             EXISTS(SELECT 1 FROM appointment a WHERE a.slot_id=s.slot_id AND a.status<>'Cancelled') AS taken
                           FROM slot s WHERE s.clinician_id=? AND date(s.starts_at)=? ORDER BY s.starts_at""",
                        stamp(), request.args.get("clinician_id"), d.isoformat()))

@app.get("/api/days")
@role("patient", "reception")
def days():
    """The next four weeks of clinic days for one clinician, with how many times are still free."""
    last = stamp(now() + timedelta(28))
    return jsonify(rows("""SELECT date(s.starts_at) AS date, SUM(s.starts_at > ? AND a.appointment_id IS NULL) AS free
                           FROM slot s LEFT JOIN appointment a ON a.slot_id=s.slot_id AND a.status<>'Cancelled'
                           WHERE s.clinician_id=? AND date(s.starts_at)>=? AND s.starts_at<=? GROUP BY date(s.starts_at) ORDER BY 1""",
                        stamp(), request.args.get("clinician_id"), now().date().isoformat(), last))

@app.post("/api/appointments")
@role("patient", "reception")
def book():
    if g.user["role"] == "patient":
        p = one("SELECT patient_id FROM patient WHERE user_id=?", g.user["user_id"])   # never trust an id from the browser
    else:
        p = one("SELECT patient_id FROM patient WHERE patient_id=?", number("patient_id", "a patient"))
    if not p:
        raise Problem("Choose a patient.", 404)
    t = one("SELECT * FROM appointment_type WHERE type_id=?", number("type_id", "a visit type"))
    s = one("SELECT s.*, c.full_name FROM slot s JOIN clinician c USING(clinician_id) WHERE slot_id=?", number("slot_id", "a time"))
    if not t or not s:
        raise Problem("Choose a visit type and a time.")
    if s["starts_at"] <= stamp():
        raise Problem("That time has passed. Choose a later one.")
    d = date.fromisoformat(s["starts_at"][:10])
    if d != now().date() and public_holiday(d):
        raise Problem(f"The clinics are closed on {d.day} {d:%B}, {public_holiday(d)}. Choose another day.", 409)
    if one("""SELECT 1 FROM appointment a JOIN slot USING(slot_id) WHERE a.patient_id=? AND starts_at=? AND status<>'Cancelled'""",
           p["patient_id"], s["starts_at"]):
        raise Problem("This patient already has an appointment at that time.", 409)
    status = "Pending" if t["needs_approval"] and g.user["role"] == "patient" else "Confirmed"
    try:
        aid = db().execute("INSERT INTO appointment(patient_id,slot_id,type_id,status,booked_by,created_at) VALUES(?,?,?,?,?,?)",
                           (p["patient_id"], s["slot_id"], t["type_id"], status, g.user["user_id"], stamp())).lastrowid
    except sqlite3.IntegrityError:      # the unique index refused a second live booking
        db().rollback(); audit(f"double booking refused for slot {s['slot_id']}"); db().commit()
        alt = next_free(s)
        if alt:
            when = datetime.fromisoformat(alt["starts_at"]).strftime("%a %d %b at %H:%M")
            raise Problem(f"Sorry, that time has just been taken. The next free time with {alt['full_name']} is {when}.",
                          409, suggest=dict(slot_id=alt["slot_id"], starts_at=alt["starts_at"], clinician=alt["full_name"]))
        raise Problem("Sorry, that time has just been taken, and this clinician has no free time in the next four weeks. "
                      "Choose another clinician.", 409)
    notify(p["patient_id"], f"MCT-{aid}: {t['name']} with {s['full_name']} on {s['starts_at']} is " +
           ("waiting for reception to confirm." if status == "Pending" else "confirmed."))
    audit(f"MCT-{aid} booked as {status}"); db().commit()
    return jsonify(appointment_id=aid, status=status, starts_at=s["starts_at"]), 201

def next_free(s):
    """The first free time after a taken one: the same clinician first, then anyone at that clinic."""
    after, until = max(s["starts_at"], stamp()), stamp(now() + timedelta(28))
    q = f"""SELECT s.slot_id, s.starts_at, c.full_name FROM slot s JOIN clinician c USING(clinician_id)
              WHERE {FREE} AND s.starts_at > ? AND s.starts_at <= ? AND {{who}} ORDER BY s.starts_at LIMIT 1"""
    return (one(q.format(who="s.clinician_id=?"), stamp(), after, until, s["clinician_id"])
            or one(q.format(who="c.clinic_id=(SELECT clinic_id FROM clinician WHERE clinician_id=?)"),
                   stamp(), after, until, s["clinician_id"]))

LIST = """SELECT a.appointment_id, a.status, s.starts_at, t.name AS type, c.full_name AS clinician, k.name AS clinic {extra}
          FROM appointment a JOIN slot s USING(slot_id) JOIN appointment_type t USING(type_id)
          JOIN clinician c USING(clinician_id) JOIN clinic k USING(clinic_id) JOIN patient p USING(patient_id) {join} WHERE {where} ORDER BY s.starts_at"""

@app.get("/api/my")
@role("patient")
def my():
    send_reminders()
    pid = one("SELECT patient_id FROM patient WHERE user_id=?", g.user["user_id"])["patient_id"]
    cutoff = stamp(now() + timedelta(hours=CANCEL_HOURS))
    appts = rows(LIST.format(extra="", join="", where="a.patient_id=?"), pid)
    for a in appts:
        a["can_cancel"] = a["status"] in ("Pending", "Confirmed") and a["starts_at"] >= cutoff
        a["upcoming"] = a["status"] in ("Pending", "Confirmed", "Arrived")
    return jsonify(appointments=appts,
        follow_ups=rows("""SELECT f.due_date, f.instruction, f.due_date < ? AS overdue FROM follow_up f JOIN appointment a USING(appointment_id)
                           WHERE a.patient_id=? AND f.status='Open' ORDER BY f.due_date""", now().date().isoformat(), pid),
        messages=rows("SELECT message, created_at FROM notification WHERE patient_id=? ORDER BY notification_id DESC LIMIT 6", pid))

# which status may follow which, and who may make the change
MOVES = {("Pending", "Confirmed"): ("reception",), ("Pending", "Cancelled"): ("reception", "patient"),
         ("Confirmed", "Arrived"): ("reception",), ("Confirmed", "Missed"): ("reception",),
         ("Confirmed", "Cancelled"): ("reception", "patient")}

@app.post("/api/appointments/<int:aid>/status")
@role("patient", "reception")
def change_status(aid):
    new = field("status", "a status")
    a = one("""SELECT a.*, s.starts_at, p.user_id AS owner FROM appointment a JOIN slot s USING(slot_id)
               JOIN patient p USING(patient_id) WHERE appointment_id=?""", aid)
    if not a or (g.user["role"] == "patient" and a["owner"] != g.user["user_id"]):
        raise Problem("Appointment not found.", 404)
    if g.user["role"] not in MOVES.get((a["status"], new), ()):
        raise Problem(f"An appointment that is {a['status'].lower()} cannot be changed to {new.lower()}.", 409)
    today = now().date().isoformat()
    if new == "Arrived" and a["starts_at"][:10] != today:
        raise Problem("You can check in a patient only on the day of the appointment.", 409)
    if new == "Missed" and a["starts_at"] > stamp():
        raise Problem("You can mark this as missed only after the start time.", 409)
    if g.user["role"] == "patient" and a["starts_at"] < stamp(now() + timedelta(hours=CANCEL_HOURS)):
        raise Problem(f"Online cancelling closes {CANCEL_HOURS} hours before. Please call reception.", 409)
    changed = db().execute("UPDATE appointment SET status=? WHERE appointment_id=? AND status=?", (new, aid, a["status"])).rowcount
    if not changed:
        raise Problem("Someone else has just changed this appointment. Refresh the list.", 409)
    if new == "Arrived" and not one("SELECT 1 FROM queue_entry WHERE patient_id=? AND status IN ('waiting','called')", a["patient_id"]):
        join(one("SELECT clinic_id FROM slot JOIN clinician USING(clinician_id) WHERE slot_id=?", a["slot_id"])["clinic_id"], a["patient_id"], "here", appointment_id=aid, commit=False)
    text = {"Confirmed": "is confirmed.", "Cancelled": "is cancelled.", "Missed": "was missed. Book a new time or call reception."}
    if new in text:
        notify(a["patient_id"], f"MCT-{aid} on {a['starts_at']} {text[new]}")
    audit(f"MCT-{aid} {a['status']} to {new}"); db().commit()
    return jsonify(status=new)


# ---------- reception ----------
def my_clinic():
    """The clinic this staff account belongs to, or None when they cover the whole network."""
    return (g.user or {}).get("clinic_id")

def allowed_clinic(cid):
    """Staff tied to one clinic may only read and change that clinic."""
    mine = my_clinic()
    if mine is None:
        return cid
    if cid is None:
        return mine
    if int(cid) != int(mine):
        raise Problem("Your account works at one clinic only. Ask the administrator to move it.", 403)
    return mine

def clinic_filter():
    """Reception and managers choose a clinic; staff tied to one clinic get only theirs."""
    return allowed_clinic(request.args.get("clinic_id", type=int))

@app.get("/api/rooms")
@role("reception")
def room_list():
    return jsonify(rows("SELECT room_id, name, state FROM room WHERE clinic_id=? ORDER BY room_id", clinic_filter()))

@app.post("/api/rooms/<int:rid>")
@role("reception")
def room_state(rid):
    state = field("state", "a room status")
    if state not in ("open", "in use", "closed"):
        raise Problem("Choose open, in use or closed.")
    if not db().execute("UPDATE room SET state=? WHERE room_id=?", (state, rid)).rowcount:
        raise Problem("Room not found.", 404)
    audit(f"room {rid} set to {state}"); db().commit()
    return jsonify(ok=True)

@app.get("/api/ambulances")
@role("reception")
def ambulances():
    return jsonify(fleet(clinic_filter()))

@app.post("/api/ambulances/<int:aid>")
@role("reception")
def move_ambulance(aid):
    """Send a free ambulance to a clinic, or mark it free again."""
    if field("action", "an action") == "send":
        cid = number("clinic_id", "a clinic")
        n = db().execute("UPDATE ambulance SET state='on a call', going_to=? WHERE ambulance_id=? AND state='available'", (cid, aid)).rowcount
        if not n:
            raise Problem("That ambulance has just been sent elsewhere. Choose another.", 409)
        audit(f"ambulance {aid} sent to clinic {cid}")
    else:
        db().execute("UPDATE ambulance SET state='available', going_to=NULL WHERE ambulance_id=?", (aid,))
        audit(f"ambulance {aid} free again")
    db().commit()
    return jsonify(ok=True)

@app.get("/api/day")
@role("reception")
def day():
    send_reminders()
    d, k = a_date(request.args.get("date"), "the day").isoformat(), clinic_filter()
    return jsonify(appointments=rows(LIST.format(extra=", p.full_name AS patient, p.date_of_birth, p.phone", join="", where="date(s.starts_at)=? AND (? IS NULL OR c.clinic_id=?)"), d, k, k),
        unresolved=rows(LIST.format(extra=", p.full_name AS patient, p.phone", join="", where="a.status='Confirmed' AND date(s.starts_at)<? AND (? IS NULL OR c.clinic_id=?)"), now().date().isoformat(), k, k),
        follow_ups=rows("""SELECT f.follow_up_id, f.due_date, f.contacted_at, p.full_name AS patient, p.phone, c.full_name AS clinician
                           FROM follow_up f JOIN appointment a USING(appointment_id) JOIN patient p USING(patient_id)
                           JOIN slot USING(slot_id) JOIN clinician c USING(clinician_id)
                           WHERE f.status='Open' AND f.due_date < ? AND (? IS NULL OR c.clinic_id=?) ORDER BY f.due_date""", now().date().isoformat(), k, k))   # no instruction: that is clinical

@app.get("/api/patients")
@role("reception")
def find_patients():
    q = (request.args.get("q") or "").strip()
    if len(q) < 3:
        raise Problem("Type at least 3 letters or digits to search.")
    like = "%" + q.replace("%", "").replace("_", "") + "%"
    audit("searched patients"); db().commit()
    return jsonify(rows("SELECT patient_id, full_name, date_of_birth, phone FROM patient WHERE full_name LIKE ? OR phone LIKE ? ORDER BY full_name LIMIT 10",
                        like, like.replace(" ", "") if q.replace(" ", "").isdigit() else like))

@app.post("/api/patients")
@role("reception")
def new_patient():
    body = request.get_json(silent=True) or {}
    phone = phone_field()
    same = rows("SELECT full_name FROM patient WHERE phone=?", phone)
    if same and not body.get("confirm_shared_phone"):
        return jsonify(warning=f"This phone number already belongs to {', '.join(r['full_name'] for r in same)}. Families can share a phone. Is this a different person?"), 200
    pid = add_patient(); audit(f"registered patient {pid}"); db().commit()
    return jsonify(patient_id=pid), 201


# ---------- clinician ----------
def my_clinician_id():
    return one("SELECT clinician_id FROM clinician WHERE user_id=?", g.user["user_id"])["clinician_id"]

@app.get("/api/clinic")
@role("clinician")
def clinic_list():
    cid, today = my_clinician_id(), now().date().isoformat()
    home = one("SELECT clinic_id FROM clinician WHERE clinician_id=?", cid)["clinic_id"]
    b, _ = board(home)
    queues = {st: tags(home, b[st]["called"] + b[st]["waiting"]) for st in ("vitals", "consult")}
    for q in queues["consult"]:
        q["vitals"] = one("SELECT temperature, systolic, diastolic, pulse FROM vitals WHERE queue_id=?", q["queue_id"])
        q["booked"] = bool(one("SELECT appointment_id FROM queue_entry WHERE queue_id=?", q["queue_id"])["appointment_id"])
    return jsonify(queues=queues, stock=shelf(home), line=line_now(home), register=next(p for p in staff(one("SELECT clinic_id FROM clinician WHERE clinician_id=?", cid)["clinic_id"]) if p["clinician_id"] == cid),
        today=rows(LIST.format(extra=", p.full_name AS patient, p.date_of_birth", join="", where="c.clinician_id=? AND date(s.starts_at)=? AND a.status IN ('Confirmed','Arrived','Seen')"), cid, today),
        follow_ups=rows("""SELECT f.follow_up_id, f.due_date, f.instruction, p.full_name AS patient, f.due_date < ? AS overdue
                           FROM follow_up f JOIN appointment a USING(appointment_id) JOIN slot s USING(slot_id) JOIN patient p USING(patient_id)
                           WHERE s.clinician_id=? AND f.status='Open' ORDER BY f.due_date""", today, cid))

@app.post("/api/appointments/<int:aid>/finish")
@role("clinician")
def finish(aid):
    a = one("SELECT a.* FROM appointment a JOIN slot s USING(slot_id) WHERE appointment_id=? AND s.clinician_id=?", aid, my_clinician_id())
    if not a:
        raise Problem("Appointment not found.", 404)
    due = None
    if (request.get_json(silent=True) or {}).get("due_date"):
        due = a_date(field("due_date", "the follow-up date"), "the follow-up date")
        if due <= now().date():
            raise Problem("Choose a follow-up date after today.")
        note = field("instruction", "what the follow-up is for", 200)
    if not db().execute("UPDATE appointment SET status='Seen' WHERE appointment_id=? AND status='Arrived'", (aid,)).rowcount:
        raise Problem("Reception must check the patient in first.", 409)
    db().execute("UPDATE queue_entry SET status='done' WHERE appointment_id=? AND status IN ('waiting','called')", (aid,))
    if due:
        db().execute("INSERT INTO follow_up(appointment_id,due_date,instruction) VALUES(?,?,?)", (aid, due.isoformat(), note))
        notify(a["patient_id"], f"A follow-up is due by {due.isoformat()}. Book a follow-up visit before then.")
    audit(f"MCT-{aid} seen" + (", follow-up set" if due else "")); db().commit()
    return jsonify(ok=True)

@app.post("/api/follow-ups/<int:fid>/done")
@role("clinician")
def follow_up_done(fid):
    n = db().execute("""UPDATE follow_up SET status='Done' WHERE follow_up_id=? AND status='Open' AND appointment_id IN
                        (SELECT appointment_id FROM appointment JOIN slot USING(slot_id) WHERE clinician_id=?)""", (fid, my_clinician_id())).rowcount
    if not n:
        raise Problem("Follow-up not found.", 404)
    audit(f"follow-up {fid} done"); db().commit()
    return jsonify(ok=True)


@app.post("/api/follow-ups/<int:fid>/contacted")
@role("reception")
def follow_contacted(fid):
    """Reception chased an overdue follow-up. The clinician still closes it once the patient is seen."""
    f = one("""SELECT f.follow_up_id FROM follow_up f JOIN appointment a USING(appointment_id)
               JOIN slot USING(slot_id) JOIN clinician c USING(clinician_id)
               WHERE f.follow_up_id=? AND f.status='Open' AND (? IS NULL OR c.clinic_id=?)""",
            fid, my_clinic(), my_clinic())
    if not f:
        raise Problem("Follow-up not found.", 404)
    db().execute("UPDATE follow_up SET contacted_at=?, contacted_by=? WHERE follow_up_id=?",
                 (stamp(), g.user["user_id"], fid))
    audit(f"follow-up {fid}: patient contacted")
    db().commit()
    return jsonify(contacted_at=stamp())


# ---------- manager: totals and schedule, no patient details ----------
@app.get("/api/report")
@role("manager")
def report():
    today = now().date()
    a, b = a_date(request.args.get("from"), "the first day"), a_date(request.args.get("to"), "the last day")
    if b < a:
        raise Problem("The last day must be after the first day.")
    span, k = (a.isoformat(), b.isoformat()), clinic_filter()
    counts = {r["status"]: r["n"] for r in rows("""SELECT status, COUNT(*) AS n FROM appointment JOIN slot USING(slot_id) JOIN clinician c USING(clinician_id)
                                                   WHERE date(starts_at) BETWEEN ? AND ? AND (? IS NULL OR c.clinic_id=?) GROUP BY status""", *span, k, k)}
    finished = counts.get("Seen", 0) + counts.get("Missed", 0)
    times = rows("""SELECT v.stage, COUNT(*) AS n, ROUND(AVG((julianday(finished_at)-julianday(entered_at))*1440)) AS minutes FROM visit_step v JOIN queue_entry q USING(queue_id)
                    WHERE finished_at IS NOT NULL AND date(entered_at) BETWEEN ? AND ? AND (? IS NULL OR q.clinic_id=?) GROUP BY v.stage""", *span, k, k)
    return jsonify(times=times, line=line_now(k or 1), counts=counts, missed_rate=round(100 * counts.get("Missed", 0) / finished) if finished else None,
        overdue=one("""SELECT COUNT(*) AS n FROM follow_up f JOIN appointment USING(appointment_id) JOIN slot USING(slot_id) JOIN clinician c USING(clinician_id)
                       WHERE f.status='Open' AND due_date<? AND (? IS NULL OR c.clinic_id=?)""", today.isoformat(), k, k)["n"],
        clinicians=rows("""SELECT c.clinician_id, c.full_name, COUNT(s.slot_id) AS slots, COUNT(a.appointment_id) AS booked,
                             COALESCE(SUM(a.status='Missed'),0) AS missed
                           FROM clinician c LEFT JOIN slot s ON s.clinician_id=c.clinician_id AND date(s.starts_at) BETWEEN ? AND ?
                           LEFT JOIN appointment a ON a.slot_id=s.slot_id AND a.status<>'Cancelled'
                           WHERE (? IS NULL OR c.clinic_id=?) GROUP BY c.clinician_id ORDER BY c.full_name""", *span, k, k))

def public_holiday(d):
    """The name of Botswana's public holiday on this day, or None. A fixed holiday on a Sunday also gives the Monday."""
    fixed = {(1, 1): "New Year's Day", (1, 2): "the New Year holiday", (5, 1): "Labour Day", (7, 1): "Sir Seretse Khama Day",
             (9, 30): "Botswana Day", (10, 1): "the Botswana Day holiday", (12, 25): "Christmas Day", (12, 26): "Boxing Day"}
    y = d.year; a, b, c = y % 19, y // 100, y % 100                                  # Easter Sunday
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    l = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7; m = (a + 11 * h + 22 * l) // 451
    easter = date(y, (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1)
    moving = {-2: "Good Friday", -1: "Easter Saturday", 1: "Easter Monday", 39: "Ascension Day"}
    third = next(date(y, 7, k) for k in range(15, 22) if date(y, 7, k).weekday() == 0)   # third Monday of July
    yesterday = d - timedelta(1)
    return (fixed.get((d.month, d.day)) or moving.get((d - easter).days) or {third: "President's Day", third + timedelta(1): "the President's Day holiday"}.get(d)
            or ("a public holiday" if d.weekday() == 0 and (yesterday.month, yesterday.day) in fixed else None))

def open_slots(con, clinician_id, d, start="08:00", end="16:30"):
    t = datetime.fromisoformat(f"{d} {start}"); stop = datetime.fromisoformat(f"{d} {end}"); n = 0
    while t < stop:
        if t.strftime("%H:%M") not in ("13:00", "13:30"):        # lunch
            n += con.execute("INSERT OR IGNORE INTO slot(clinician_id,starts_at) VALUES(?,?)", (clinician_id, stamp(t))).rowcount
        t += timedelta(minutes=30)
    return n

@app.post("/api/schedule")
@role("manager")
def schedule():
    cid, d = number("clinician_id", "a clinician"), a_date(field("date", "the day"), "the day")
    if d < now().date():
        raise Problem("Choose today or a later day.")
    if not one("SELECT 1 FROM clinician WHERE clinician_id=?", cid):
        raise Problem("Choose a clinician.", 404)
    if field("action", "an action") == "open":
        if public_holiday(d):
            raise Problem(f"{d.day} {d:%B} is {public_holiday(d)}. The clinics are closed, so no times can be opened.", 409)
        n = open_slots(db(), cid, d); msg = f"{n} times opened."
    else:
        n = db().execute("DELETE FROM slot WHERE clinician_id=? AND date(starts_at)=? AND slot_id NOT IN (SELECT slot_id FROM appointment)", (cid, d.isoformat())).rowcount
        msg = f"{n} free times closed. Booked times stay until reception moves the patients."
    audit(f"schedule for clinician {cid} on {d}: {msg.split('.')[0]}"); db().commit()
    return jsonify(message=msg)


# ---------- administrator: accounts, rules and audit, no patient details ----------
@app.get("/api/admin")
@role("admin")
def admin():
    return jsonify(clinics=rows("SELECT clinic_id, name, whatsapp FROM clinic ORDER BY clinic_id"),
        users=rows("""SELECT user_id, username, role, active, clinic_id, failed_logins>=? AS locked FROM user
                                 WHERE role<>'patient' ORDER BY role, username""", MAX_FAILED_LOGINS),
        locked_patients=rows("SELECT user_id, username FROM user WHERE role='patient' AND failed_logins>=?", MAX_FAILED_LOGINS),
        types=rows("SELECT * FROM appointment_type ORDER BY type_id"),
        audit=rows("SELECT a.created_at, COALESCE(u.username,'unknown') AS username, a.action FROM audit_log a LEFT JOIN user u USING(user_id) ORDER BY audit_id DESC LIMIT 40"))

@app.post("/api/admin/staff")
@role("admin")
def add_staff():
    r = field("role", "a role")
    if r not in ("reception", "clinician", "pharmacy", "manager", "admin"):
        raise Problem("Choose a staff role.")
    uid = add_user(r)
    if r == "clinician":
        db().execute("INSERT INTO clinician(user_id,clinic_id,full_name,profession) VALUES(?,?,?,?)",
                     (uid, number("clinic_id", "a clinic"), field("full_name", "the clinician's name"), field("profession", "the profession")))
    audit(f"created {r} account {uid}"); db().commit()
    return jsonify(ok=True), 201

@app.post("/api/admin/users/<int:uid>")
@role("admin")
def change_user(uid):
    act = field("action", "an action")
    if uid == g.user["user_id"]:
        raise Problem("You cannot change your own account.", 409)
    sql = {"unlock": "failed_logins=0", "deactivate": "active=0", "activate": "active=1"}.get(act)
    if not sql or not db().execute(f"UPDATE user SET {sql} WHERE user_id=?", (uid,)).rowcount:
        raise Problem("Account not found.", 404)
    audit(f"{act} account {uid}"); db().commit()
    return jsonify(ok=True)

@app.post("/api/admin/types/<int:tid>")
@role("admin")
def change_type(tid):
    if not db().execute("UPDATE appointment_type SET needs_approval=1-needs_approval WHERE type_id=?", (tid,)).rowcount:
        raise Problem("Visit type not found.", 404)
    audit(f"approval rule changed for visit type {tid}"); db().commit()
    return jsonify(ok=True)


# ---------- sample data: every person here is made up ----------
def reset():
    path = app.config["DATABASE"]
    if os.path.exists(path):
        os.remove(path)
    con = connect()
    with open(os.path.join(HERE, "schema.sql"), encoding="utf-8") as f:
        con.executescript(f.read())
    h = generate_password_hash(DEMO_PASSWORD)
    for i, (u, r) in enumerate([("patient", "patient"), ("reception", "reception"), ("clinician", "clinician"), ("clinician2", "clinician"),
                                ("manager", "manager"), ("admin", "admin"), ("patient2", "patient"), ("pharmacy", "pharmacy")], 1):
        con.execute("INSERT INTO user(user_id,username,password_hash,role) VALUES(?,?,?,?)", (i, u, h, r))
    with open(os.path.join(HERE, "clinics.json"), encoding="utf-8") as f:
        net = json.load(f)                                    # real clinic names; rooms, staff and times are practice data
    con.executemany("INSERT INTO service VALUES(?,?)", enumerate(net["services"], 1))
    states = ["open", "in use", "open", "closed", "open", "open", "in use"]
    for k, c in enumerate(net["clinics"], 1):
        con.execute("INSERT INTO clinic VALUES(?,?,?,?,?,?,?,12,?,'')", (k, c["name"], c["area"], c["sector"], c["lat"], c["lon"], c["traffic"], c["distancing"]))
        for name, (basis, reason) in c["services"].items():
            con.execute("INSERT INTO clinic_service VALUES(?,?,?,?)", (k, net["services"].index(name) + 1, basis, reason))
        for r, (name, kind) in enumerate(net["rooms"]):
            state = "open" if kind == "waiting" else ["open", "in use"][(k + r) % 2] if kind == "consulting" else states[(k * 3 + r) % 7]
            con.execute("INSERT INTO room VALUES(?,?,?,?,?)", ((k - 1) * 8 + r + 1, k, c["ward"] if kind == "ward" else name, kind, state))
        for r, (title, job) in enumerate([("Dr Sample", "Doctor"), ("Nurse Sample", "Nurse")]):
            n = (k - 1) * 2 + r + 1
            con.execute("INSERT INTO clinician VALUES(?,?,?,?,?,?)", (n, n + 2 if n < 3 else None, k, (k - 1) * 8 + r + 2, f"{title} {chr(64 + n) if n < 27 else 'A' + chr(38 + n)}", job))
    # Demo accounts are left covering the whole network so one sign-in can show all 15 clinics.
    # In real use the administrator ties each reception and pharmacy account to its own clinic
    # with /api/users/<id>/clinic, and the system then refuses every other clinic.
    con.executemany("INSERT INTO medicine VALUES(?,?)", enumerate(net["medicines"], 1))
    for k, c in enumerate(net["clinics"], 1):
        con.executemany("INSERT INTO medicine_stock VALUES(?,?,?)", [(k, i, lv) for i, lv in enumerate(c["stock"], 1)])
        con.executemany("INSERT INTO register(clinician_id,state,back_at,duty,signed_at) VALUES(?,?,?,?,?)",
                        [((k - 1) * 2 + i, st, bk, ["consult", "vitals"][i - 1], stamp()) for i, (st, bk) in enumerate(c["register"], 1)])
        con.executemany("INSERT INTO service_point VALUES(?,?,1)", [(k, "registration"), (k, "pharmacy")])
        for n in range(1, c["waiting"] + 1):
            seat, stage = n * 2 - 1 if c["distancing"] else n, ["consult", "consult", "vitals", "vitals", "registration", "consult", "pharmacy"][(n - 1) % 7]
            q = con.execute("INSERT INTO queue_entry(clinic_id,ticket,seat,priority,place,stage,joined_at) VALUES(?,?,?,?,'here',?,?)",
                            (k, n, seat if seat <= 12 else None, "urgent" if n == 4 else "routine", stage, stamp())).lastrowid
            for st in STAGES[:STAGES.index(stage) + 1]:
                con.execute("INSERT INTO visit_step(queue_id,stage,entered_at,finished_at) VALUES(?,?,?,?)", (q, st, stamp(now() - timedelta(minutes=8 * (STAGES.index(stage) - STAGES.index(st)))), stamp(now() - timedelta(minutes=8 * (STAGES.index(stage) - STAGES.index(st) - 1))) if st != stage else None))
            if stage == "pharmacy":
                con.execute("INSERT INTO prescription(queue_id,medicine_id,directions,repeats_left,status) VALUES(?,2,'Sample directions from the clinician',0,'sent')", (q,))
            if stage == "consult":
                con.execute("INSERT INTO vitals VALUES(?,36.7,122,78,74,?)", (q, k * 2))
    con.executemany("INSERT INTO ambulance(callsign,base_id,state) VALUES(?,?,?)", net["ambulances"])
    con.execute("UPDATE ambulance SET going_to=8 WHERE callsign='A2'")
    con.executemany("INSERT INTO appointment_type VALUES(?,?,?)", [(1, "General consultation", 0), (2, "Follow-up visit", 0), (3, "Child health visit", 0), (4, "Minor procedure", 1)])
    con.executemany("INSERT INTO patient VALUES(?,?,?,?,?)", [
        (1, 1, "Sample Patient One", "1990-04-12", "71000001"), (2, 7, "Sample Patient Two", "1984-09-30", "71000002"),
        (3, None, "Sample Patient Three", "1957-01-21", "71000003"), (4, None, "Sample Patient Four", "2001-06-08", "71000004"),
        (5, None, "Sample Patient Five", "1975-11-17", "71000005")])
    old = stamp(now() - timedelta(7))
    q = con.execute("INSERT INTO queue_entry(clinic_id,patient_id,ticket,place,stage,status,joined_at) VALUES(1,1,3,'here','pharmacy','done',?)", (old,)).lastrowid
    con.execute("INSERT INTO prescription(queue_id,medicine_id,directions,repeats_left,status) VALUES(?,5,'Sample directions from the clinician',2,'collected')", (q,))
    today = now().date()
    days = [today + timedelta(d) for d in range(-7, 22)]      # today always has times, so the demo works on any day
    days = [d for d in days if (today - d).days in (0, 1, 7) or (d.weekday() < 5 and not public_holiday(d))]
    for d in days:
        for c in range(1, 31):
            open_slots(con, c, d)
    def put(aid, pid, cid, d, t, ty, st):
        sid = con.execute("SELECT slot_id FROM slot WHERE clinician_id=? AND starts_at=?", (cid, f"{today + timedelta(d)} {t}")).fetchone()[0]
        con.execute("INSERT INTO appointment VALUES(?,?,?,?,?,2,?)", (aid, pid, sid, ty, st, stamp(now() - timedelta(8))))
    for a in [(101, 3, 1, -7, "08:30", 1, "Seen"), (102, 4, 1, -7, "09:00", 1, "Missed"), (103, 5, 2, -7, "10:00", 3, "Seen"),
              (104, 4, 1, -1, "10:00", 1, "Confirmed"), (105, 2, 1, 0, "08:00", 1, "Confirmed"), (106, 3, 1, 0, "08:30", 2, "Arrived"),
              (107, 5, 2, 0, "09:00", 4, "Pending")]:
        put(*a)
    con.execute("INSERT INTO follow_up(follow_up_id,appointment_id,due_date,instruction,status) VALUES(1,101,?,'Blood pressure check','Open')", (str(today + timedelta(14)),))
    con.execute("INSERT INTO follow_up(follow_up_id,appointment_id,due_date,instruction,status) VALUES(2,103,?,'Repeat weight check','Open')", (str(today - timedelta(2)),))
    con.commit(); con.close()

def upgrade():
    """A database from an earlier version lacks the clinic network. Keep it as a copy and start again."""
    con = connect()
    old = not con.execute("SELECT 1 FROM sqlite_master WHERE name='visit_step'").fetchone()
    con.close()
    if old:
        os.replace(app.config["DATABASE"], app.config["DATABASE"] + ".old")
        reset()
        print("Your older data is kept in mediclinictrack.db.old. Fresh sample data has been loaded.")
        return
    con = connect()
    have = lambda t: {r[1] for r in con.execute(f"PRAGMA table_info({t})")}
    if "note" not in have("queue_entry"):
        con.execute("ALTER TABLE queue_entry ADD COLUMN note TEXT")
    if "contacted_at" not in have("follow_up"):
        con.execute("ALTER TABLE follow_up ADD COLUMN contacted_at TEXT")
        con.execute("ALTER TABLE follow_up ADD COLUMN contacted_by INTEGER REFERENCES user")
    if "session_no" not in have("user"):
        con.execute("ALTER TABLE user ADD COLUMN session_no INTEGER NOT NULL DEFAULT 0")
    if "reset_hash" not in have("user"):
        con.execute("ALTER TABLE user ADD COLUMN reset_hash TEXT")
        con.execute("ALTER TABLE user ADD COLUMN reset_until TEXT")
    for s in con.execute("SELECT DISTINCT date(starts_at) FROM slot WHERE date(starts_at) > ?", (now().date().isoformat(),)).fetchall():
        if public_holiday(date.fromisoformat(s[0])):             # free times opened on a holiday before 18 Dec 2026
            con.execute("DELETE FROM slot WHERE date(starts_at)=? AND slot_id NOT IN (SELECT slot_id FROM appointment)", (s[0],))
    con.execute("CREATE TABLE IF NOT EXISTS reminder (appointment_id INTEGER PRIMARY KEY REFERENCES appointment, sent_at TEXT NOT NULL)")
    # Databases made before 17 Dec 2026 allowed one person twice with a new phone number.
    # SQLite cannot change a table's UNIQUE rule in place, so the rule is added as an index.
    try:
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_record_per_person ON patient(full_name COLLATE NOCASE, date_of_birth)")
    except sqlite3.IntegrityError:
        print("Warning: some patients are registered twice under one name and date of birth. "
              "Reception should merge them by hand; the app keeps refusing new duplicates.")
    con.commit(); con.close()

def secret_key():
    p = os.path.join(HERE, "secret.key")
    if not os.path.exists(p):
        with open(p, "w") as f:
            f.write(secrets.token_hex(32))
    with open(p) as f:
        return f.read()

def demo_clock():
    n = datetime.now()
    app.config["CLOCK_OFFSET"] = n.replace(hour=7, minute=45, second=0, microsecond=0) - n


# ---- WhatsApp: emergency location, and "tell me when this service is back"
# The system never sends a WhatsApp message itself. It builds a wa.me link the
# person taps, so the message leaves from their own WhatsApp, with their consent.

def wa_clean(v):
    """Keep digits only. WhatsApp links use the country code with no plus sign."""
    d = re.sub(r"\D", "", v or "")
    if d and not (8 <= len(d) <= 15):
        raise Problem("A WhatsApp number is 8 to 15 digits, including the country code.")
    return d

def me_patient():
    return one("SELECT patient_id FROM patient WHERE user_id=?", g.user["user_id"])["patient_id"]

@app.get("/api/emergency/<int:cid>")
def emergency(cid):
    """What a patient needs in an emergency at one clinic."""
    c = one("SELECT name, whatsapp, lat, lon FROM clinic WHERE clinic_id=?", cid)
    if not c:
        raise Problem("No such clinic.", 404)
    return jsonify(clinic=c["name"], whatsapp=c["whatsapp"], lat=c["lat"], lon=c["lon"],
                   call_first="997",
                   note="Call 997 first. The WhatsApp link only opens a message for you to send; it does not call anyone.")

@app.get("/api/emergency/nearest")
def emergency_nearest():
    """The nearest clinic that has given a WhatsApp number, from the patient's own position.
    The position is used for this one answer and never stored."""
    try:
        lat, lon = float(request.args["lat"]), float(request.args["lon"])
    except (KeyError, ValueError):
        raise Problem("Send a position.")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise Problem("Send a real position.")
    def km(c):                       # flat-earth distance is accurate enough inside one city
        dy = (c["lat"] - lat) * 111.32
        dx = (c["lon"] - lon) * 111.32 * math.cos(math.radians(lat))
        return math.hypot(dx, dy)
    all_ = rows("SELECT clinic_id, name, whatsapp, lat, lon FROM clinic")
    reach = [c for c in all_ if c["whatsapp"]]
    near = min(all_, key=km)
    best = min(reach, key=km) if reach else None
    return jsonify(call_first="997",
                   nearest=dict(clinic=near["name"], km=round(km(near), 1)),
                   whatsapp=(dict(clinic=best["name"], whatsapp=best["whatsapp"], km=round(km(best), 1)) if best else None))


@app.post("/api/clinics/<int:cid>/whatsapp")
@role("admin")
def set_whatsapp(cid):
    if not one("SELECT 1 FROM clinic WHERE clinic_id=?", cid):
        raise Problem("No such clinic.", 404)
    n = wa_clean((request.get_json(silent=True) or {}).get("whatsapp"))
    db().execute("UPDATE clinic SET whatsapp=? WHERE clinic_id=?", (n, cid))
    audit(f"set WhatsApp number for clinic {cid}")
    db().commit()
    return jsonify(whatsapp=n)

@app.get("/api/watch")
@role("patient")
def watch_list():
    pid = me_patient()
    return jsonify(
        watching=rows("""SELECT w.watch_id, k.name AS clinic, s.name AS service, w.created_at, w.notified_at,
                                EXISTS(SELECT 1 FROM clinic_service cs WHERE cs.clinic_id=w.clinic_id AND cs.service_id=w.service_id) AS available
                         FROM service_watch w JOIN clinic k USING(clinic_id) JOIN service s USING(service_id)
                         WHERE w.patient_id=? ORDER BY w.watch_id DESC""", pid),
        services=rows("SELECT service_id, name FROM service ORDER BY name"),
        # which services each clinic already offers, so the screen only asks about the rest
        have={str(k["clinic_id"]): [int(x) for x in k["ids"].split(",")] if k["ids"] else []
              for k in rows("""SELECT c.clinic_id, COALESCE(GROUP_CONCAT(cs.service_id),'') AS ids
                               FROM clinic c LEFT JOIN clinic_service cs USING(clinic_id)
                               GROUP BY c.clinic_id""")})

@app.post("/api/watch")
@role("patient")
def watch_add():
    pid = me_patient()
    d = request.get_json(silent=True) or {}
    cid, sid = int(d.get("clinic_id") or 0), int(d.get("service_id") or 0)
    if not one("SELECT 1 FROM clinic WHERE clinic_id=?", cid):
        raise Problem("Choose a clinic.")
    if not one("SELECT 1 FROM service WHERE service_id=?", sid):
        raise Problem("Choose what you need.")
    if one("SELECT 1 FROM service_watch WHERE patient_id=? AND clinic_id=? AND service_id=?", pid, cid, sid):
        raise Problem("You already asked to be told about this one.")
    if one("SELECT 1 FROM clinic_service WHERE clinic_id=? AND service_id=?", cid, sid):
        raise Problem("This clinic can already help with that. You can book now.")
    if one("SELECT COUNT(*) AS n FROM service_watch WHERE patient_id=?", pid)["n"] >= WATCH_LIMIT:
        raise Problem(f"You can follow {WATCH_LIMIT} services at a time. Stop one first.")
    db().execute("INSERT INTO service_watch(patient_id,clinic_id,service_id,created_at) VALUES(?,?,?,?)",
                 (pid, cid, sid, stamp()))
    audit(f"patient asked to be told when clinic {cid} can help with service {sid}")
    db().commit()
    return jsonify(ok=True)

@app.post("/api/watch/<int:wid>/stop")
@role("patient")
def watch_stop(wid):
    pid = me_patient()
    if not one("SELECT 1 FROM service_watch WHERE watch_id=? AND patient_id=?", wid, pid):
        raise Problem("Not found.", 404)
    db().execute("DELETE FROM service_watch WHERE watch_id=?", (wid,))
    db().commit()
    return jsonify(ok=True)

@app.get("/api/clinics/<int:cid>/services")
@role("manager", "admin")
def clinic_services(cid):
    """Every service, whether this clinic offers it, and how many patients asked to be told."""
    cid = allowed_clinic(cid)
    if not one("SELECT 1 FROM clinic WHERE clinic_id=?", cid):
        raise Problem("No such clinic.", 404)
    return jsonify(services=rows("""SELECT s.service_id, s.name,
              EXISTS(SELECT 1 FROM clinic_service cs WHERE cs.clinic_id=? AND cs.service_id=s.service_id) AS offered,
              (SELECT COUNT(*) FROM service_watch w WHERE w.clinic_id=? AND w.service_id=s.service_id AND w.notified_at IS NULL) AS waiting
            FROM service s ORDER BY s.name""", cid, cid))


@app.post("/api/clinics/<int:cid>/services")
@role("manager", "admin")
def service_on(cid):
    """A manager says the clinic can help with something again. Everyone waiting is told."""
    cid = allowed_clinic(cid)
    d = request.get_json(silent=True) or {}
    sid = int(d.get("service_id") or 0)
    s = one("SELECT name FROM service WHERE service_id=?", sid)
    k = one("SELECT name FROM clinic WHERE clinic_id=?", cid)
    if not s or not k:
        raise Problem("Choose a clinic and a service.")
    reason = str(d.get("reason") or "").strip()[:80] or "reported by the clinic"
    if one("SELECT 1 FROM clinic_service WHERE clinic_id=? AND service_id=?", cid, sid):
        raise Problem("That is already listed at this clinic.")
    db().execute("INSERT INTO clinic_service VALUES(?,?,'reported',?)", (cid, sid, reason))
    told = rows("SELECT watch_id, patient_id FROM service_watch WHERE clinic_id=? AND service_id=? AND notified_at IS NULL",
                cid, sid)
    for w in told:
        notify(w["patient_id"], f"{k['name']} can help with {s['name']} again. You asked to be told.")
        db().execute("UPDATE service_watch SET notified_at=? WHERE watch_id=?", (stamp(), w["watch_id"]))
    audit(f"clinic {cid} can help with service {sid} again; {len(told)} patients told")
    db().commit()
    return jsonify(told=len(told))


def audit_where():
    """Build the filter the administrator asked for. Returns the SQL and its values."""
    who = (request.args.get("who") or "").strip()
    frm = (request.args.get("from") or "").strip()[:10]
    to = (request.args.get("to") or "").strip()[:10]
    text = (request.args.get("text") or "").strip()[:60]
    sql, vals = [], []
    if who:
        sql.append("u.username = ?"); vals.append(who)
    if frm:
        sql.append("a.created_at >= ?"); vals.append(frm + " 00:00")
    if to:
        sql.append("a.created_at <= ?"); vals.append(to + " 23:59")
    if text:
        sql.append("a.action LIKE ?"); vals.append(f"%{text}%")
    return (" WHERE " + " AND ".join(sql)) if sql else "", vals


AUDIT_SELECT = """SELECT a.created_at, COALESCE(u.username,'system') AS username, a.action
                  FROM audit_log a LEFT JOIN user u USING(user_id)"""


@app.get("/api/audit")
@role("admin")
def audit_list():
    """The activity record, filtered and paged. The administrator reading it is recorded too."""
    where, vals = audit_where()
    page = max(1, request.args.get("page", type=int) or 1)
    size = min(200, max(10, request.args.get("size", type=int) or 40))
    total = one(f"SELECT COUNT(*) AS n FROM audit_log a LEFT JOIN user u USING(user_id){where}", *vals)["n"]
    entries = rows(f"{AUDIT_SELECT}{where} ORDER BY a.audit_id DESC LIMIT ? OFFSET ?", *vals, size, (page - 1) * size)
    oldest = one("SELECT MIN(created_at) AS d FROM audit_log")["d"]
    return jsonify(entries=entries, total=total, page=page, size=size,
                   pages=max(1, -(-total // size)), append_only=True, kept_since=oldest,
                   people=[r["username"] for r in rows(
                       "SELECT DISTINCT COALESCE(u.username,'system') AS username FROM audit_log a "
                       "LEFT JOIN user u USING(user_id) ORDER BY username")])


@app.get("/api/audit.csv")
@role("admin")
def audit_csv():
    """The same filter, as a file an investigator or an auditor can keep."""
    where, vals = audit_where()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["when", "who", "what"])
    for r in rows(f"{AUDIT_SELECT}{where} ORDER BY a.audit_id DESC LIMIT 5000", *vals):
        w.writerow([r["created_at"], r["username"], r["action"]])
    audit(f"exported the activity record ({out.getvalue().count(chr(10)) - 1} entries)")
    db().commit()
    return Response(out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=activity-record.csv"})


@app.get("/api/flow")
@role("manager", "admin")
def flow():
    """How many people joined the line in each hour of one day, and how full the clinic is now."""
    cid = allowed_clinic(request.args.get("clinic_id", type=int)) or 1
    day = (request.args.get("date") or now().date().isoformat())[:10]
    k = one("SELECT name, seats FROM clinic WHERE clinic_id=?", cid)
    if not k:
        raise Problem("No such clinic.", 404)
    per = {int(r["h"]): r["n"] for r in rows(
        """SELECT CAST(substr(joined_at,12,2) AS INTEGER) AS h, COUNT(*) AS n
           FROM queue_entry WHERE clinic_id=? AND substr(joined_at,1,10)=? GROUP BY h""", cid, day)}
    hours = [{"hour": f"{h:02d}:00", "joined": per.get(h, 0)} for h in range(7, 19)]
    waiting = rows("""SELECT stage, COUNT(*) AS n FROM queue_entry
                      WHERE clinic_id=? AND status='waiting' GROUP BY stage""", cid)
    here = one("""SELECT COUNT(*) AS n FROM queue_entry
                  WHERE clinic_id=? AND status IN ('waiting','called') AND place='here'""", cid)["n"]
    rms = rows("SELECT name, kind, state FROM room WHERE clinic_id=? ORDER BY room_id", cid)
    return jsonify(clinic=k["name"], date=day, hours=hours,
                   seats=k["seats"], here=here,
                   waiting={w["stage"]: w["n"] for w in waiting},
                   rooms=rms,
                   rooms_open=sum(1 for r in rms if r["state"] == "open"), rooms_total=len(rms))


@app.post("/api/users/<int:uid>/clinic")
@role("admin")
def tie_user(uid):
    """Tie a reception or pharmacy account to one clinic, or untie it with null."""
    u = one("SELECT user_id, username, role FROM user WHERE user_id=?", uid)
    if not u:
        raise Problem("No such account.", 404)
    if u["role"] not in ("reception", "pharmacy", "manager"):
        raise Problem("Only reception, pharmacy and manager accounts belong to one clinic.")
    v = (request.get_json(silent=True) or {}).get("clinic_id")
    if v in (None, "", 0):
        cid = None
    else:
        cid = int(v)
        if not one("SELECT 1 FROM clinic WHERE clinic_id=?", cid):
            raise Problem("No such clinic.", 404)
    db().execute("UPDATE user SET clinic_id=? WHERE user_id=?", (cid, uid))
    audit(f"tied {u['username']} to clinic {cid}" if cid else f"untied {u['username']} from any clinic")
    db().commit()
    return jsonify(username=u["username"], clinic_id=cid)

def boot(demo=True):
    """Set the database up once, for a production server that never runs __main__."""
    if demo:
        demo_clock()
    if not os.path.exists(app.config["DATABASE"]):
        reset()
    upgrade()
    app.secret_key = secret_key()
    return app


if os.environ.get("MCT_SERVER"):      # set by the host's start command
    boot(demo=os.environ.get("MCT_DEMO", "1") != "0")


if __name__ == "__main__":
    if "--demo" in sys.argv:
        demo_clock()
    if "--reset" in sys.argv or not os.path.exists(app.config["DATABASE"]):
        reset()
    upgrade()
    app.secret_key = secret_key()
    # A host gives us PORT and expects us on every interface. On your own machine
    # neither is set, so it stays on localhost:5000 exactly as before.
    port = int(os.environ.get("PORT") or 5000)
    host = os.environ.get("HOST") or ("0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    print(f"\nMediClinicTrack is running. Open http://localhost:{port} in your browser. Press Ctrl+C to stop.\n")
    app.run(host=host, port=port, debug=False, threaded=True)
