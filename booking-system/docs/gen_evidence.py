"""Produce the test log, the role matrix and the restart proof from the running code.

    python docs/gen_evidence.py

Nothing here is typed in by hand except which story each test checks.
"""
import ast, csv, datetime, json, os, re, shutil, socket, subprocess, sys, tempfile, time, unittest
import urllib.request, http.cookiejar

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(HERE, "out")
os.makedirs(OUT, exist_ok=True)

# Which backlog story each test checks. US28 to US34 are the stories built on 16 and 17 December
# that the group still needs to add to the backlog (see the report). "Quality" means a rule
# every story must meet (security, privacy, data) rather than one story.
STORY = {
 "T01": "US3 US6 US9 US11", "T02": "US3", "T03": "US3", "T04": "US4", "T05": "US4", "T06": "US15",
 "T07": "US7", "T08": "US6", "T09": "US1", "T10": "Quality: privacy", "T11": "US9",
 "T12": "Quality: privacy", "T13": "US5", "T14": "US5", "T15": "US1", "T16": "Quality: security",
 "T17": "Quality: security", "T18": "Quality: security", "T19": "US14", "T20": "US13", "T21": "US3",
 "T22": "US12", "T23": "US26", "T24": "US26", "T25": "US26", "T26": "US26", "T27": "Quality: data",
 "T28": "US1", "T29": "US2", "T30": "US2 US17", "T31": "US24", "T32": "US2", "T33": "US8",
 "T34": "US17", "T35": "US17", "T36": "US21 US22 US23", "T37": "US22", "T38": "US21", "T39": "US25",
 "T40": "Quality: privacy", "T41": "US23", "T42": "US22", "T43": "Quality: privacy", "T44": "US23",
 "T45": "US25", "T46": "US22", "T47": "US24", "T48": "Quality: process", "T49": "US13", "T50": "US13",
 "T51": "US29", "T52": "US14", "T53": "US14", "T54": "US14", "T55": "US14", "T56": "US34",
 "T57": "US5", "T58": "US31", "T59": "US10 US32", "T60": "US29", "T61": "US28", "T62": "US33",
 "T63": "US3 US4", "T64": "US3 US6 US9 US10 US21 US22 US23 US32", "T65": "US9",
 "T66": "US12", "T67": "Quality: security", "T68": "US1", "T69": "US1", "T70": "Quality: data", "T71": "US15",
 "T72": "US11", "T73": "US13 US15", "T74": "US25", "T75": "Quality: security", "T76": "Quality: data", "T77": "US20", "T78": "US20", "T79": "US20",
}

# ---------- 1. run every test and keep each result ----------
work = tempfile.mkdtemp()
for f in os.listdir(ROOT):
    if f.endswith((".py", ".sql", ".json")) or f == "site":
        src = os.path.join(ROOT, f)
        (shutil.copytree if os.path.isdir(src) else shutil.copy)(src, os.path.join(work, f))
sys.path.insert(0, work)
os.chdir(work)
import tests  # noqa: E402

docs = {}
for node in ast.parse(open(os.path.join(work, "tests.py")).read()).body:
    if isinstance(node, ast.ClassDef):
        for fn in node.body:
            if isinstance(fn, ast.FunctionDef) and fn.name.startswith("test_"):
                docs[fn.name] = " ".join((ast.get_docstring(fn) or "").split())

class Keep(unittest.TextTestResult):
    def __init__(s, *a, **k):
        super().__init__(*a, **k); s.rows = {}
    def addSuccess(s, t): super().addSuccess(t); s.rows[t._testMethodName] = "Pass"
    def addFailure(s, t, e): super().addFailure(t, e); s.rows[t._testMethodName] = "FAIL"
    def addError(s, t, e): super().addError(t, e); s.rows[t._testMethodName] = "ERROR"

ran = datetime.datetime.now().strftime("%d %b %Y %H:%M")
suite = unittest.defaultTestLoader.loadTestsFromModule(tests)
res = unittest.TextTestRunner(resultclass=Keep, verbosity=0, stream=open(os.devnull, "w")).run(suite)
log = []
for name in sorted(res.rows, key=lambda n: int(re.search(r"T(\d+)", n).group(1))):
    tid = re.search(r"(T\d+)", name).group(1)
    title = name.split("_", 2)[2].replace("_", " ")
    log.append(dict(test=tid, checks=title[0].upper() + title[1:], story=STORY.get(tid, "?"),
                    why=docs.get(name, ""), result=res.rows[name], run=ran))
missing = [r["test"] for r in log if r["story"] == "?"]
if missing:
    sys.exit("No story given for " + ", ".join(missing))
with open(os.path.join(OUT, "test_log.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(log[0])); w.writeheader(); w.writerows(log)
passed = sum(r["result"] == "Pass" for r in log)
print(f"tests: {passed} of {len(log)} pass")

# ---------- 2. role matrix, read from the @role lines in app.py ----------
app_src = open(os.path.join(ROOT, "app.py")).read()
ROLES = ["patient", "reception", "clinician", "pharmacy", "manager", "admin"]
routes = []
for m in re.finditer(r'@app\.(get|post|put|delete)\("([^"]+)"\)\s*\n((?:@[^\n]+\n)*)def (\w+)', app_src):
    method, path, decos, fn = m.groups()
    if not path.startswith("/api/"):
        continue
    r = re.search(r"@role\(([^)]*)\)", decos)
    who = re.findall(r'"(\w+)"', r.group(1)) if r else []
    def cell(x):
        if not r:
            return "Public"                      # no role check at all
        if not who:
            return "Yes"                         # @role() with no names: any signed-in account
        return "Yes" if x in who else "-"
    routes.append(dict(method=method.upper(), path=path, fn=fn, **{x: cell(x) for x in ROLES}))
with open(os.path.join(OUT, "role_matrix.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["method", "path", "fn"] + ROLES); w.writeheader(); w.writerows(routes)
print(f"role matrix: {len(routes)} routes")

# ---------- 3. create, read, update, delete, then restart and check nothing was lost ----------
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

data = tempfile.mkdtemp()
port = free_port()
env = dict(os.environ, DATA_DIR=data, PORT=str(port))

def start(*extra):
    p = subprocess.Popen([sys.executable, "app.py", *extra], cwd=work, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1); return p
        except urllib.error.HTTPError:
            return p
        except Exception:
            time.sleep(0.2)
    p.kill(); sys.exit("server did not start")

class Client:
    def __init__(s):
        s.jar = http.cookiejar.CookieJar()
        s.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(s.jar))
    def call(s, method, path, body=None):
        h = {"Content-Type": "application/json", "X-Requested-With": "MediClinicTrack"}
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, headers=h,
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            r = s.op.open(req, timeout=10); code, txt = r.status, r.read()
        except urllib.error.HTTPError as e:
            code, txt = e.code, e.read()
        j = json.loads(txt or "{}")
        return code, j

def sign_in(name):
    c = Client()
    code, _ = c.call("POST", "/api/login", {"username": name, "password": "Clinic-demo-1"})
    assert code == 200, (name, code)
    return c

steps = []
def step(what, ok, detail=""):
    steps.append((what, "Pass" if ok else "FAIL", detail)); return ok

server = start("--reset", "--demo")
try:
    rec = sign_in("reception")
    code, j = rec.call("POST", "/api/patients", {"full_name": "Kago Restart-Proof", "date_of_birth": "1988-03-14", "phone": "71234567"})
    pid = j.get("patient_id")
    step("Create: reception registers a patient", code == 201 and pid, f"patient_id {pid}")
    pat = sign_in("patient")
    later = (datetime.date.today() + datetime.timedelta(days=2)).isoformat()
    days = pat.call("GET", "/api/days?clinician_id=1")[1]
    day = next(d["date"] for d in days if d["free"] and d["date"] >= later)
    slot = next(s for s in pat.call("GET", f"/api/slots?clinician_id=1&date={day}")[1] if not s["taken"] and not s["past"])
    code, j = pat.call("POST", "/api/appointments", {"slot_id": slot["slot_id"], "type_id": 1})
    aid = j.get("appointment_id")
    step("Create: patient books a time", code == 201, f"MCT-{aid} on {day} at {slot['time']}")
    mine = pat.call("GET", "/api/my")[1]
    step("Read: the booking is in the patient's list", any(a.get("appointment_id") == aid for a in mine.get("appointments", [])))
    was = next(a["status"] for a in mine["appointments"] if a.get("appointment_id") == aid)
    code, _ = rec.call("POST", f"/api/appointments/{aid}/status", {"status": "Cancelled"})
    step("Update: reception cancels the booking", code == 200, f"{was} to Cancelled")
    admin = sign_in("admin")
    users = admin.call("GET", "/api/admin")[1].get("users", [])
    target = next(u for u in users if u["username"] == "pharmacy")
    code, _ = admin.call("POST", f"/api/admin/users/{target['user_id']}", {"action": "deactivate"})
    step("Delete (soft): administrator deactivates a staff account", code == 200,
         "Accounts are deactivated, not erased, so the activity record still names who did what")
    audit_before = admin.call("GET", "/api/audit?size=10")[1].get("total")
finally:
    server.terminate(); server.wait(10)

server = start("--demo")     # no --reset: the same database file, the same practice clock
try:
    admin = sign_in("admin")
    pat = sign_in("patient")
    rec = sign_in("reception")
    found = rec.call("GET", "/api/patients?q=Restart-Proof")[1] or []
    mine = pat.call("GET", "/api/my")[1]
    a = next((x for x in mine.get("appointments", []) if x.get("appointment_id") == aid), None)
    step("After restart: the cancelled booking is still there, still cancelled", a is not None and a.get("status") == "Cancelled",
         f"status {a and a.get('status')}")
    step("After restart: the new patient is still registered", bool(found), f"{len(found)} found")
    c = Client()
    code, _ = c.call("POST", "/api/login", {"username": "pharmacy", "password": "Clinic-demo-1"})
    step("After restart: the deactivated account still cannot sign in", code in (401, 403), f"sign-in answered {code}")
    audit_after = admin.call("GET", "/api/audit?size=10")[1].get("total")
    step("After restart: the activity record kept every entry", audit_after is not None and audit_after >= audit_before,
         f"{audit_before} entries before, {audit_after} after")
finally:
    server.terminate(); server.wait(10)

with open(os.path.join(OUT, "restart_proof.txt"), "w") as f:
    f.write(f"Create, read, update, delete and restart proof. Run {ran}. Practice data only.\n\n")
    for what, r, d in steps:
        f.write(f"{r:5} {what}{'  (' + d + ')' if d else ''}\n")
for what, r, d in steps:
    print(f"  {r:5} {what}  {d}")
if any(r != "Pass" for _, r, _ in steps) or passed != len(log):
    sys.exit(1)
