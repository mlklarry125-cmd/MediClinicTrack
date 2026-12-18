"""MediClinicTrack: appointment and follow-up system.

First run:   python app.py --reset --demo
Later runs:  python app.py --demo          (keeps everything you saved)
--reset  deletes the database and loads made-up sample data
--demo   starts the system clock at 07:45 so a whole clinic day can be shown at any hour
"""
import os, re, secrets, sqlite3, sys
from datetime import date, datetime, timedelta
from functools import wraps
from flask import Flask, g, jsonify, request, send_from_directory, session
from werkzeug.security import check_password_hash, generate_password_hash

HERE = os.path.dirname(os.path.abspath(__file__))
CANCEL_HOURS = 24          # patients can cancel online up to this long before the appointment
MAX_FAILED_LOGINS = 5
DEMO_PASSWORD = "Clinic-demo-1"

app = Flask(__name__, static_folder=None)
app.config.update(DATABASE=os.path.join(HERE, "mediclinictrack.db"), CLOCK_OFFSET=timedelta(0),
                  SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
                  PERMANENT_SESSION_LIFETIME=timedelta(minutes=20), MAX_CONTENT_LENGTH=64 * 1024)


# ---------- helpers ----------
class Problem(Exception):
    def __init__(self, message, code=400):
        self.message, self.code = message, code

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
    return p

def role(*allowed):
    """Check the role on the server for every request. Hiding a button is not security."""
    def wrap(f):
        @wraps(f)
        def inner(*a, **k):
            u = one("SELECT user_id, username, role FROM user WHERE user_id=? AND active=1", session.get("uid"))
            if not u:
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

@app.after_request
def headers(r):
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "same-origin"
    if request.path.startswith("/api"):
        r.headers["Cache-Control"] = "no-store"
    return r

@app.errorhandler(Problem)
def show_problem(e):
    if "db" in g:
        g.db.rollback()
    return jsonify(error=e.message), e.code


# ---------- pages ----------
@app.get("/")
def home():
    return send_from_directory(os.path.join(HERE, "site"), "index.html")

@app.get("/app")
def booking_app():
    return send_from_directory(os.path.join(HERE, "site"), "app.html")

@app.get("/img/<path:name>")
def images(name):
    return send_from_directory(os.path.join(HERE, "site", "img"), name)


# ---------- accounts ----------
@app.post("/api/login")
def login():
    name, pw = field("username", "your username"), field("password", "your password", 200)
    u = one("SELECT * FROM user WHERE username=?", name)
    if u and u["failed_logins"] >= MAX_FAILED_LOGINS:
        raise Problem("This account is locked. Ask the administrator to unlock it.", 403)
    if not u or not u["active"] or not check_password_hash(u["password_hash"], pw):
        if u:
            db().execute("UPDATE user SET failed_logins=failed_logins+1 WHERE user_id=?", (u["user_id"],))
            audit("failed sign-in", u["user_id"]); db().commit()
        raise Problem("The username or password is wrong.", 401)
    db().execute("UPDATE user SET failed_logins=0 WHERE user_id=?", (u["user_id"],))
    session.clear(); session["uid"] = u["user_id"]; session.permanent = True
    audit("signed in"); db().commit()
    return me()

@app.post("/api/logout")
def logout():
    session.clear()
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
    try:
        return db().execute("INSERT INTO patient(user_id,full_name,date_of_birth,phone) VALUES(?,?,?,?)",
                            (user_id, name, dob.isoformat(), phone)).lastrowid
    except sqlite3.IntegrityError:
        raise Problem("A record with this name, date of birth and phone already exists. Reception can help.", 409)

def add_user(role_name):
    try:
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


# ---------- booking ----------
@app.get("/api/options")
@role()
def options():
    return jsonify(types=rows("SELECT * FROM appointment_type ORDER BY type_id"),
                   clinicians=rows("SELECT clinician_id, full_name, profession FROM clinician ORDER BY full_name"))

@app.get("/api/slots")
@role("patient", "reception", "manager")
def slots():
    d = a_date(request.args.get("date"), "the day")
    return jsonify(rows("""SELECT s.slot_id, substr(s.starts_at,12) AS time,
                             (s.starts_at <= ?) AS past,
                             EXISTS(SELECT 1 FROM appointment a WHERE a.slot_id=s.slot_id AND a.status<>'Cancelled') AS taken
                           FROM slot s WHERE s.clinician_id=? AND date(s.starts_at)=? ORDER BY s.starts_at""",
                        stamp(), request.args.get("clinician_id"), d.isoformat()))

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
    if one("""SELECT 1 FROM appointment a JOIN slot USING(slot_id) WHERE a.patient_id=? AND starts_at=? AND status<>'Cancelled'""",
           p["patient_id"], s["starts_at"]):
        raise Problem("This patient already has an appointment at that time.", 409)
    status = "Pending" if t["needs_approval"] and g.user["role"] == "patient" else "Confirmed"
    try:
        aid = db().execute("INSERT INTO appointment(patient_id,slot_id,type_id,status,booked_by,created_at) VALUES(?,?,?,?,?,?)",
                           (p["patient_id"], s["slot_id"], t["type_id"], status, g.user["user_id"], stamp())).lastrowid
    except sqlite3.IntegrityError:      # the unique index refused a second live booking
        db().rollback(); audit(f"double booking refused for slot {s['slot_id']}"); db().commit()
        raise Problem("Sorry, that time has just been taken. Choose another.", 409)
    notify(p["patient_id"], f"MCT-{aid}: {t['name']} with {s['full_name']} on {s['starts_at']} is " +
           ("waiting for reception to confirm." if status == "Pending" else "confirmed."))
    audit(f"MCT-{aid} booked as {status}"); db().commit()
    return jsonify(appointment_id=aid, status=status, starts_at=s["starts_at"]), 201

LIST = """SELECT a.appointment_id, a.status, s.starts_at, t.name AS type, c.full_name AS clinician {extra}
          FROM appointment a JOIN slot s USING(slot_id) JOIN appointment_type t USING(type_id)
          JOIN clinician c USING(clinician_id) JOIN patient p USING(patient_id) {join} WHERE {where} ORDER BY s.starts_at"""

@app.get("/api/my")
@role("patient")
def my():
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
    text = {"Confirmed": "is confirmed.", "Cancelled": "is cancelled.", "Missed": "was missed. Book a new time or call reception."}
    if new in text:
        notify(a["patient_id"], f"MCT-{aid} on {a['starts_at']} {text[new]}")
    audit(f"MCT-{aid} {a['status']} to {new}"); db().commit()
    return jsonify(status=new)


# ---------- reception ----------
@app.get("/api/day")
@role("reception")
def day():
    d = a_date(request.args.get("date"), "the day").isoformat()
    return jsonify(appointments=rows(LIST.format(extra=", p.full_name AS patient, p.date_of_birth, p.phone", join="", where="date(s.starts_at)=?"), d),
        unresolved=rows(LIST.format(extra=", p.full_name AS patient, p.phone", join="", where="a.status='Confirmed' AND date(s.starts_at)<?"), now().date().isoformat()),
        follow_ups=rows("""SELECT f.due_date, p.full_name AS patient, p.phone, c.full_name AS clinician
                           FROM follow_up f JOIN appointment a USING(appointment_id) JOIN patient p USING(patient_id)
                           JOIN slot USING(slot_id) JOIN clinician c USING(clinician_id)
                           WHERE f.status='Open' AND f.due_date < ? ORDER BY f.due_date""", now().date().isoformat()))   # no instruction: that is clinical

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
    return jsonify(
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


# ---------- manager: totals and schedule, no patient details ----------
@app.get("/api/report")
@role("manager")
def report():
    today = now().date()
    a, b = a_date(request.args.get("from"), "the first day"), a_date(request.args.get("to"), "the last day")
    if b < a:
        raise Problem("The last day must be after the first day.")
    span = (a.isoformat(), b.isoformat())
    counts = {r["status"]: r["n"] for r in rows("""SELECT status, COUNT(*) AS n FROM appointment JOIN slot USING(slot_id)
                                                   WHERE date(starts_at) BETWEEN ? AND ? GROUP BY status""", *span)}
    finished = counts.get("Seen", 0) + counts.get("Missed", 0)
    return jsonify(counts=counts, missed_rate=round(100 * counts.get("Missed", 0) / finished) if finished else None,
        overdue=one("SELECT COUNT(*) AS n FROM follow_up WHERE status='Open' AND due_date<?", today.isoformat())["n"],
        clinicians=rows("""SELECT c.clinician_id, c.full_name, COUNT(s.slot_id) AS slots, COUNT(a.appointment_id) AS booked,
                             COALESCE(SUM(a.status='Missed'),0) AS missed
                           FROM clinician c LEFT JOIN slot s ON s.clinician_id=c.clinician_id AND date(s.starts_at) BETWEEN ? AND ?
                           LEFT JOIN appointment a ON a.slot_id=s.slot_id AND a.status<>'Cancelled'
                           GROUP BY c.clinician_id ORDER BY c.full_name""", *span))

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
    return jsonify(users=rows("""SELECT user_id, username, role, active, failed_logins>=? AS locked FROM user
                                 WHERE role<>'patient' ORDER BY role, username""", MAX_FAILED_LOGINS),
        locked_patients=rows("SELECT user_id, username FROM user WHERE role='patient' AND failed_logins>=?", MAX_FAILED_LOGINS),
        types=rows("SELECT * FROM appointment_type ORDER BY type_id"),
        audit=rows("SELECT a.created_at, COALESCE(u.username,'unknown') AS username, a.action FROM audit_log a LEFT JOIN user u USING(user_id) ORDER BY audit_id DESC LIMIT 15"))

@app.post("/api/admin/staff")
@role("admin")
def add_staff():
    r = field("role", "a role")
    if r not in ("reception", "clinician", "manager", "admin"):
        raise Problem("Choose a staff role.")
    uid = add_user(r)
    if r == "clinician":
        db().execute("INSERT INTO clinician(user_id,clinic_id,full_name,profession) VALUES(?,1,?,?)",
                     (uid, field("full_name", "the clinician's name"), field("profession", "the profession")))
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
                                ("manager", "manager"), ("admin", "admin"), ("patient2", "patient")], 1):
        con.execute("INSERT INTO user(user_id,username,password_hash,role) VALUES(?,?,?,?)", (i, u, h, r))
    con.execute("INSERT INTO clinic VALUES(1,'MediClinicTrack Sample Clinic','Gaborone')")
    con.executemany("INSERT INTO clinician VALUES(?,?,1,?,?)", [(1, 3, "Dr Sample A", "Doctor"), (2, 4, "Nurse Sample B", "Nurse")])
    con.executemany("INSERT INTO appointment_type VALUES(?,?,?)", [(1, "General consultation", 0), (2, "Follow-up visit", 0), (3, "Child health visit", 0), (4, "Minor procedure", 1)])
    con.executemany("INSERT INTO patient VALUES(?,?,?,?,?)", [
        (1, 1, "Sample Patient One", "1990-04-12", "71000001"), (2, 7, "Sample Patient Two", "1984-09-30", "71000002"),
        (3, None, "Sample Patient Three", "1957-01-21", "71000003"), (4, None, "Sample Patient Four", "2001-06-08", "71000004"),
        (5, None, "Sample Patient Five", "1975-11-17", "71000005")])
    today = now().date()
    days = [today + timedelta(d) for d in range(-7, 22) if d in (0, -1, -7) or (today + timedelta(d)).weekday() < 5]
    for d in days:
        for c in (1, 2):
            open_slots(con, c, d)
    def put(aid, pid, cid, d, t, ty, st):
        sid = con.execute("SELECT slot_id FROM slot WHERE clinician_id=? AND starts_at=?", (cid, f"{today + timedelta(d)} {t}")).fetchone()[0]
        con.execute("INSERT INTO appointment VALUES(?,?,?,?,?,2,?)", (aid, pid, sid, ty, st, stamp(now() - timedelta(8))))
    for a in [(101, 3, 1, -7, "08:30", 1, "Seen"), (102, 4, 1, -7, "09:00", 1, "Missed"), (103, 5, 2, -7, "10:00", 3, "Seen"),
              (104, 4, 1, -1, "10:00", 1, "Confirmed"), (105, 2, 1, 0, "08:00", 1, "Confirmed"), (106, 3, 1, 0, "08:30", 2, "Arrived"),
              (107, 5, 2, 0, "09:00", 4, "Pending")]:
        put(*a)
    con.execute("INSERT INTO follow_up VALUES(1,101,?,'Blood pressure check','Open')", (str(today + timedelta(14)),))
    con.execute("INSERT INTO follow_up VALUES(2,103,?,'Repeat weight check','Open')", (str(today - timedelta(2)),))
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

if __name__ == "__main__":
    if "--demo" in sys.argv:
        demo_clock()
    if "--reset" in sys.argv or not os.path.exists(app.config["DATABASE"]):
        reset()
    app.secret_key = secret_key()
    print("\nMediClinicTrack is running. Open http://127.0.0.1:5000 in your browser. Press Ctrl+C to stop.\n")
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
