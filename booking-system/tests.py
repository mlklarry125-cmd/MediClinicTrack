"""Run with:  python tests.py     Uses its own temporary database, never yours."""
import os, sqlite3, tempfile, threading, unittest
from datetime import datetime, timedelta
import app as m

H = {"X-Requested-With": "MediClinicTrack"}

class Tests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        m.app.config["DATABASE"] = os.path.join(self.dir.name, "t.db"); m.app.secret_key = "test"
        m.demo_clock(); m.reset()
        self.today = m.now().date()
    def tearDown(self):
        self.dir.cleanup()
    def who(self, name, pw=m.DEMO_PASSWORD):
        c = m.app.test_client(); r = c.post("/api/login", json={"username": name, "password": pw}, headers=H); c.code = r.status_code; return c
    def post(self, c, url, **body):
        return c.post("/api/" + url, json=body, headers=H)
    def slot(self, days=0, time="11:00", clinician=1):
        con = sqlite3.connect(m.app.config["DATABASE"]); r = con.execute("SELECT slot_id FROM slot WHERE clinician_id=? AND starts_at=?", (clinician, f"{self.today + timedelta(days)} {time}")).fetchone(); con.close(); return r[0]
    def far(self):
        return next(d for d in range(2, 9) if (self.today + timedelta(d)).weekday() < 5)

    def test_T01_full_journey_book_checkin_followup_report(self):
        p = self.who("patient"); r = self.post(p, "appointments", type_id=1, slot_id=self.slot())
        self.assertEqual((r.status_code, r.json["status"]), (201, "Confirmed")); a = r.json["appointment_id"]
        self.assertEqual(self.post(self.who("reception"), f"appointments/{a}/status", status="Arrived").status_code, 200)
        due = str(self.today + timedelta(7))
        self.assertEqual(self.post(self.who("clinician"), f"appointments/{a}/finish", due_date=due, instruction="Check wound").status_code, 200)
        self.assertEqual(p.get("/api/my").json["follow_ups"][0]["due_date"], due)
        rep = self.who("manager").get(f"/api/report?from={self.today}&to={self.today}").json
        self.assertEqual(rep["counts"]["Seen"], 1)
    def test_T02_twenty_people_book_one_slot_at_once(self):
        s = self.slot(time="14:00"); clients = [self.who(u) for u in ("patient", "patient2") * 10]; out = []; gate = threading.Barrier(20)
        def go(c): gate.wait(); out.append(self.post(c, "appointments", type_id=1, slot_id=s).status_code)
        ts = [threading.Thread(target=go, args=(c,)) for c in clients]; [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual((out.count(201), out.count(409)), (1, 19))
    def test_T03_database_itself_refuses_double_booking(self):
        con = sqlite3.connect(m.app.config["DATABASE"]); s = self.slot(time="08:00")
        with self.assertRaises(sqlite3.IntegrityError):
            con.execute("INSERT INTO appointment VALUES(999,1,?,1,'Confirmed',1,'x')", (s,))
        con.close()
    def test_T04_cancel_frees_the_slot(self):
        p, s = self.who("patient"), self.slot(self.far()); a = self.post(p, "appointments", type_id=1, slot_id=s).json["appointment_id"]
        self.assertEqual(self.post(p, f"appointments/{a}/status", status="Cancelled").status_code, 200)
        self.assertEqual(self.post(self.who("patient2"), "appointments", type_id=1, slot_id=s).status_code, 201)
    def test_T05_late_cancel_refused_for_patient_allowed_for_reception(self):
        p = self.who("patient"); a = self.post(p, "appointments", type_id=1, slot_id=self.slot()).json["appointment_id"]
        self.assertEqual(self.post(p, f"appointments/{a}/status", status="Cancelled").status_code, 409)
        self.assertEqual(self.post(self.who("reception"), f"appointments/{a}/status", status="Cancelled").status_code, 200)
    def test_T06_procedure_waits_for_approval(self):
        self.assertEqual(self.post(self.who("patient"), "appointments", type_id=4, slot_id=self.slot()).json["status"], "Pending")
    def test_T07_missed_only_after_start_time(self):
        r = self.who("reception")
        self.assertEqual(self.post(r, "appointments/105/status", status="Missed").status_code, 409)
        self.assertEqual(self.post(r, "appointments/104/status", status="Missed").status_code, 200)
    def test_T08_check_in_only_on_the_day(self):
        r = self.who("reception"); a = self.post(r, "appointments", patient_id=3, type_id=1, slot_id=self.slot(self.far())).json["appointment_id"]
        self.assertEqual(self.post(r, f"appointments/{a}/status", status="Arrived").status_code, 409)
    def test_T09_each_role_is_kept_to_its_own_pages(self):
        pages = {"my": "patient", f"day?date={self.today}": "reception", "patients?q=sample": "reception", "clinic": "clinician",
                 f"report?from={self.today}&to={self.today}": "manager", "admin": "admin"}
        for user in ("patient", "reception", "clinician", "manager", "admin"):
            c = self.who(user)
            for url, owner in pages.items():
                self.assertEqual(c.get("/api/" + url).status_code, 200 if user == owner else 403, (user, url))
        for url in pages:
            self.assertEqual(m.app.test_client().get("/api/" + url).status_code, 401)
    def test_T10_patient_cannot_touch_another_patients_booking(self):
        self.assertEqual(self.post(self.who("patient"), "appointments/105/status", status="Cancelled").status_code, 404)
        self.post(self.who("patient"), "appointments", type_id=1, slot_id=self.slot(), patient_id=3)
        self.assertEqual(len([a for a in self.who("patient").get("/api/my").json["appointments"]]), 1)   # booked for self, not for 3
    def test_T11_clinician_cannot_finish_another_clinicians_visit(self):
        self.assertEqual(self.post(self.who("clinician2"), "appointments/106/finish").status_code, 404)
    def test_T12_reception_and_manager_never_receive_clinical_notes(self):
        self.assertNotIn("Repeat weight check", self.who("reception").get(f"/api/day?date={self.today}").text)
        rep = self.who("manager").get(f"/api/report?from={self.today}&to={self.today}").text
        self.assertNotIn("Sample Patient", rep)
    def test_T13_bad_phone_numbers_refused(self):
        r = self.who("reception")
        for bad in ("abc", "123", "7123456789012"):
            self.assertEqual(self.post(r, "patients", full_name="X Y", date_of_birth="1990-01-01", phone=bad).status_code, 400)
    def test_T14_duplicate_patient_refused_shared_phone_warned(self):
        r = self.who("reception")
        self.assertIn("warning", self.post(r, "patients", full_name="Child Of One", date_of_birth="2020-01-01", phone="71 000 001").json)
        self.assertEqual(self.post(r, "patients", full_name="Child Of One", date_of_birth="2020-01-01", phone="71 000 001", confirm_shared_phone=True).status_code, 201)
        self.assertEqual(self.post(r, "patients", full_name="sample patient one", date_of_birth="1990-04-12", phone="+267 71000001", confirm_shared_phone=True).status_code, 409)
    def test_T15_account_locks_after_five_wrong_passwords(self):
        for _ in range(5): self.assertEqual(self.who("patient", "wrong").code, 401)
        self.assertEqual(self.who("patient").code, 403)
        self.assertEqual(self.post(self.who("admin"), "admin/users/1", action="unlock").status_code, 200)
        self.assertEqual(self.who("patient").code, 200)
    def test_T16_passwords_are_hashed(self):
        con = sqlite3.connect(m.app.config["DATABASE"]); h = con.execute("SELECT password_hash FROM user").fetchone()[0]; con.close()
        self.assertTrue(h.startswith("scrypt:")); self.assertNotIn(m.DEMO_PASSWORD, h)
    def test_T17_sql_injection_is_treated_as_text(self):
        self.assertEqual(self.who("' OR 1=1 --", "x").code, 401)
        self.assertEqual(self.who("reception").get("/api/patients?q=%27%20OR%201=1%20--").json, [])
    def test_T18_forged_cross_site_request_refused(self):
        self.assertEqual(self.who("patient").post("/api/appointments", json={}).status_code, 403)
    def test_T19_audit_log_cannot_be_edited(self):
        self.who("patient"); con = sqlite3.connect(m.app.config["DATABASE"])
        with self.assertRaises(sqlite3.IntegrityError): con.execute("DELETE FROM audit_log")
        con.close()
    def test_T20_deactivated_staff_lose_access_at_once(self):
        r = self.who("reception"); self.post(self.who("admin"), "admin/users/2", action="deactivate")
        self.assertEqual(r.get(f"/api/day?date={self.today}").status_code, 401)
    def test_T21_past_times_and_same_time_bookings_refused(self):
        p = self.who("patient"); self.assertEqual(self.post(p, "appointments", type_id=1, slot_id=self.slot(-1)).status_code, 400)
        self.post(p, "appointments", type_id=1, slot_id=self.slot())
        self.assertEqual(self.post(p, "appointments", type_id=1, slot_id=self.slot(clinician=2)).status_code, 409)
    def test_T22_closing_a_day_keeps_booked_times(self):
        g = self.who("manager"); self.assertIn("14 free times closed", self.post(g, "schedule", clinician_id=2, date=str(self.today), action="close").json["message"])
        self.assertEqual(len(g.get(f"/api/slots?date={self.today}&clinician_id=2").json), 1)

if __name__ == "__main__":
    unittest.main(verbosity=2)
