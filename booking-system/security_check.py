"""Run with:  python security_check.py
Signs in as each role and shows who can open what, then tries some attacks.
Uses its own temporary copy with made-up data. It never touches your database."""
import os, tempfile
import app as m

ROLES = ["patient", "reception", "clinician", "pharmacy", "manager", "admin"]
H = {"X-Requested-With": "MediClinicTrack"}
MEANS = {200: "open", 401: "sign in", 403: "REFUSED"}
PAGES = [("My visits", "my"), ("Day list", "day?date={d}"), ("Patient search", "patients?q=Sample"), ("Clinician's list", "clinic"),
         ("Prescriptions", "pharmacy"), ("Manager's totals", "report?from={d}&to={d}"), ("Staff accounts", "admin")]

def sign_in(name, password=m.DEMO_PASSWORD):
    c = m.app.test_client()
    c.answer = c.post("/api/login", json={"username": name, "password": password}, headers=H)
    return c

def line(title, good, detail):
    print(f"   {'PASS' if good else 'LOOK'}  {title}: {detail}")

def main():
    with tempfile.TemporaryDirectory() as d:
        m.app.config["DATABASE"] = os.path.join(d, "check.db"); m.app.secret_key = "check"
        m.demo_clock(); m.reset()
        people = {"nobody": m.app.test_client(), **{r: sign_in(r) for r in ROLES}}
        today = m.now().date().isoformat()

        print("\n1. Who can open what\n")
        print("   " + f"{'':18}" + "".join(f"{n:>11}" for n in people))
        for name, url in PAGES:
            codes = [c.get("/api/" + url.format(d=today)).status_code for c in people.values()]
            print("   " + f"{name:18}" + "".join(f"{MEANS.get(x, x):>11}" for x in codes))

        print("\n2. Attacks\n")
        p = people["patient"]
        r = p.post("/api/appointments/105/status", json={"status": "Cancelled"}, headers=H)
        line("A patient cancels another patient's visit", r.status_code == 404, f"{r.status_code}, {r.json['error']}")
        r = p.post("/api/logout", json={})
        line("Another website sends a request", r.status_code == 403, f"{r.status_code}, {r.json['error']}")
        r = sign_in("admin' OR '1'='1", "x").answer
        line("A database command typed as a username", r.status_code == 401, f"{r.status_code}, {r.json['error']}")
        for _ in range(5):
            sign_in("patient2", "wrong password")
        r = sign_in("patient2").answer
        line("The right password after five wrong ones", r.status_code != 200, f"{r.status_code}, {r.json['error']}")
        con = m.connect()
        stored = con.execute("SELECT password_hash FROM user WHERE username='patient'").fetchone()[0]
        line("A password read from the database file", m.DEMO_PASSWORD not in stored, stored[:18] + "... not the password")
        con.close()
        public = m.app.test_client().get("/api/public/clinics/1").get_data(as_text=True)
        line("Patient names on the public page", "Sample Patient" not in public, "none found" if "Sample Patient" not in public else "a name was found")

        print("\n3. Known weak point\n")
        r = people["pharmacy"].get("/api/pharmacy?clinic_id=15")
        line("Pharmacy staff open another clinic's page", r.status_code == 403, f"{r.status_code}, they are not tied to one clinic yet")

if __name__ == "__main__":
    print("MediClinicTrack security check. Made-up data, temporary copy.")
    main()
    print("\nFinished. LOOK in part 3 is expected: it is a limit we know about.")
