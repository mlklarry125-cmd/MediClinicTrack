"""Run with:  python tests.py     Uses its own temporary database, never yours."""
import os, sqlite3, subprocess, sys, tempfile, threading, time, unittest
from datetime import date, datetime, timedelta
import app as m

H = {"X-Requested-With": "MediClinicTrack"}

class Tests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        m.app.config["DATABASE"] = os.path.join(self.dir.name, "t.db"); m.app.secret_key = "test"
        m.demo_clock(); m.reset(); m.TRIES.clear(); m.FROM.clear()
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
        """The next clinic day at least two days ahead: a weekday that is not a public holiday."""
        return next(d for d in range(2, 12) if (self.today + timedelta(d)).weekday() < 5 and not m.public_holiday(self.today + timedelta(d)))

    def test_T01_full_journey_book_checkin_followup_report(self):
        p = self.who("patient"); r = self.post(p, "appointments", type_id=1, slot_id=self.slot())
        self.assertEqual((r.status_code, r.json["status"]), (201, "Confirmed")); a = r.json["appointment_id"]
        self.assertEqual(self.post(self.who("reception"), f"appointments/{a}/status", status="Arrived").status_code, 200)
        self.assertIn(("Arrived", a), [(x["status"], x["appointment_id"]) for x in self.who("clinician").get("/api/clinic").json["today"]])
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
        a = self.post(self.who("patient2"), "appointments", type_id=1, slot_id=self.slot()).json["appointment_id"]
        with m.app.app_context():
            m.db().execute("UPDATE slot SET starts_at=? WHERE slot_id=(SELECT slot_id FROM appointment WHERE appointment_id=?)", (f"{self.today} 00:01", a)); m.db().commit()
        self.assertEqual(self.post(r, f"appointments/{a}/status", status="Missed").status_code, 200); self.assertIn("missed", str(self.who("patient2").get("/api/my").json["messages"]).lower())
    def test_T08_check_in_only_on_the_day(self):
        r = self.who("reception"); a = self.post(r, "appointments", patient_id=3, type_id=1, slot_id=self.slot(self.far())).json["appointment_id"]
        self.assertEqual(self.post(r, f"appointments/{a}/status", status="Arrived").status_code, 409)
    def test_T09_each_role_is_kept_to_its_own_pages(self):
        pages = {"my": "patient", f"day?date={self.today}": "reception", "patients?q=sample": "reception", "clinic": "clinician",
                 f"report?from={self.today}&to={self.today}": "manager", "admin": "admin", "pharmacy": "pharmacy"}
        for user in ("patient", "reception", "clinician", "pharmacy", "manager", "admin"):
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
        day = self.who("reception").get(f"/api/day?date={self.today}"); self.assertNotIn("Repeat weight check", day.text); self.assertIn("Sample Patient Five", day.text)
        rep = self.who("manager").get(f"/api/report?from={self.today}&to={self.today}").text
        self.assertNotIn("Sample Patient", rep)
    def test_T13_bad_phone_numbers_refused(self):
        r = self.who("reception")
        for bad in ("abc", "123", "7123456789012"):
            self.assertEqual(self.post(r, "patients", full_name="X Y", date_of_birth="1990-01-01", phone=bad).status_code, 400)
        new = dict(username="newperson", full_name="New Person", date_of_birth="1995-05-05", phone="71 555 123", consent=True)
        for weak in ("1234567890", "aaaaaaaaaa", "short"):
            self.assertEqual(self.post(m.app.test_client(), "register", password=weak, **new).status_code, 400, weak)
        self.assertEqual(self.post(m.app.test_client(), "register", password="Good-pass-77", **new).json["role"], "patient")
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

    def google(self, c, sub="g-1", nonce=None, **claims):
        m.app.config["GOOGLE_CLIENT_ID"] = "test-client"; real = c.get("/api/google").json["nonce"]; keep = m.verify_google
        m.verify_google = lambda token: {"sub": sub, "name": "Sample Google User", "nonce": nonce or real, **claims}
        try: return self.post(c, "google", credential="token")
        finally: m.verify_google = keep
    def test_T23_google_patient_registers_once_then_signs_in(self):
        c = m.app.test_client(); self.assertEqual(c.get("/api/my").status_code, 401); self.assertTrue(self.google(c).json["needs_details"])
        r = self.post(c, "google/finish", full_name="Sample Google User", date_of_birth="1995-05-05", phone="71 555 555", consent=True)
        self.assertEqual((r.status_code, r.json["role"]), (200, "patient"))
        again = m.app.test_client(); self.assertEqual(self.google(again).json["name"], "Sample Google User"); self.assertEqual(again.get("/api/my").status_code, 200)
    def test_T24_fake_or_replayed_google_answers_refused(self):
        m.app.config["GOOGLE_CLIENT_ID"] = "test-client"; c = m.app.test_client(); c.get("/api/google")
        self.assertEqual(self.post(c, "google", credential="not-a-real-token").status_code, 401)
        self.assertEqual(self.google(m.app.test_client(), nonce="someone-else").status_code, 401)
        self.assertEqual(self.post(m.app.test_client(), "google/finish", full_name="X", date_of_birth="1990-01-01", phone="71000009", consent=True).status_code, 401)
    def test_T25_staff_accounts_cannot_use_google(self):
        con = sqlite3.connect(m.app.config["DATABASE"]); con.execute("UPDATE user SET google_sub='g-staff' WHERE username='admin'"); con.commit(); con.close()
        self.assertEqual(self.google(m.app.test_client(), sub="g-staff").status_code, 403)
    def test_T26_google_off_until_configured(self):
        m.app.config["GOOGLE_CLIENT_ID"] = ""; self.assertEqual(self.post(m.app.test_client(), "google", credential="x").status_code, 503)
    def test_T27_older_database_is_kept_and_replaced(self):
        con = sqlite3.connect(m.app.config["DATABASE"]); con.execute("DROP TABLE visit_step"); con.commit(); con.close()
        m.upgrade(); self.assertTrue(os.path.exists(m.app.config["DATABASE"] + ".old")); self.assertEqual(self.who("patient").code, 200)
    def test_T28_each_stakeholder_signs_in_on_their_own_page(self):
        for user, role in (("patient", "patient"), ("reception", "reception"), ("clinician", "clinician"), ("pharmacy", "pharmacy"), ("manager", "manager"), ("admin", "admin")):
            for page in ("patient", "reception", "clinician", "pharmacy", "manager", "admin"):
                r = self.post(m.app.test_client(), "login", username=user, password=m.DEMO_PASSWORD, **{"as": page})
                self.assertEqual(r.status_code, 200 if page == role else 403, (user, page))
        r = self.post(m.app.test_client(), "login", username="admin", password="wrong", **{"as": "patient"})
        self.assertNotIn("Administrator", r.json["error"])       # a wrong password never reveals the role
    def test_T29_day_list_counts_free_times(self):
        p = self.who("patient"); free = lambda: p.get("/api/days?clinician_id=1").json[0]["free"]; n = free()
        self.post(p, "appointments", type_id=1, slot_id=self.slot()); self.assertEqual(free(), n - 1)
    def test_T30_every_clinic_shows_rooms_and_free_times_without_sign_in(self):
        c = m.app.test_client(); net = c.get("/api/public/clinics").json; self.assertEqual(len(net["clinics"]), 15)
        for k in range(1, 16):
            d = c.get(f"/api/public/clinics/{k}"); self.assertEqual(len(d.json["rooms"]), 8); self.assertTrue(d.json["clinicians"][0]["times"]); self.assertNotIn("Sample Patient", d.text)
    def test_T31_need_matches_the_right_clinics(self):
        net = m.app.test_client().get("/api/public/clinics").json["clinics"]; who = lambda n: [c["clinic_id"] for c in net if n in c["services"]]
        self.assertEqual(who("Maternity"), [1, 4, 6]); self.assertEqual(who("Open at night"), [1, 2, 3, 4, 5]); self.assertEqual(net[14]["services"]["Dental care"][0], "reported")
    def test_T32_booked_time_leaves_the_public_list(self):
        c = m.app.test_client(); t = c.get("/api/public/clinics/9").json["clinicians"][0]["times"][0]["slot_id"]
        self.assertEqual(self.post(self.who("patient"), "appointments", type_id=1, slot_id=t).status_code, 201)
        self.assertNotIn(t, [x["slot_id"] for x in c.get("/api/public/clinics/9").json["clinicians"][0]["times"]])
        r = self.who("reception"); self.assertEqual(len(r.get(f"/api/day?date={self.today}&clinic_id=9").json["appointments"]), 1); self.assertEqual(len(r.get(f"/api/day?date={self.today}&clinic_id=8").json["appointments"]), 0)
    def test_T33_only_reception_changes_rooms(self):
        self.assertEqual(self.post(self.who("patient"), "rooms/1", state="closed").status_code, 403)
        self.assertEqual(self.post(self.who("reception"), "rooms/1", state="closed").status_code, 200)
        self.assertEqual(m.app.test_client().get("/api/public/clinics/1").json["rooms"][0]["state"], "closed")
    def test_T34_nearest_free_ambulance_comes_first(self):
        c = m.app.test_client(); a = c.get("/api/public/clinics/7").json["ambulances"]; free = [x for x in a if x["state"] == "available"]
        self.assertEqual(a[:len(free)], free); self.assertEqual([x["minutes"] for x in free], sorted(x["minutes"] for x in free)); self.assertEqual(a[0]["callsign"], "A1")
    def test_T35_an_ambulance_is_sent_only_once(self):
        r = self.who("reception"); self.assertEqual(self.post(r, "ambulances/1", action="send", clinic_id=7).status_code, 200)
        self.assertEqual(self.post(r, "ambulances/1", action="send", clinic_id=9).status_code, 409)
        self.assertNotEqual(r.get("/api/ambulances?clinic_id=7").json[0]["callsign"], "A1"); self.post(r, "ambulances/1", action="free")
        self.assertEqual(r.get("/api/ambulances?clinic_id=7").json[0]["callsign"], "A1"); self.assertEqual(self.post(self.who("patient"), "ambulances/1", action="send", clinic_id=7).status_code, 403)
    def stages(self, cid=1):
        return {x["stage"]: x for x in m.app.test_client().get(f"/api/public/clinics/{cid}").json["line"]["stages"]}
    def go(self, staff, qid, act, **body):
        r = self.post(staff, f"queue/{qid}/{act}", **body); self.assertEqual(r.status_code, 200, (act, r.json)); return r
    def test_T36_whole_visit_through_every_queue(self):
        p = self.who("patient"); r = self.post(p, "line", clinic_id=9).json                      # clinic 9 is empty: see the steps in order
        self.assertEqual((r["token"], r["stage"], r["ahead"], r["place"]), ("B9-01", "vitals", 0, "home")); self.assertEqual([x["state"] for x in r["steps"]], ["skipped", "now", "next", "next"])
        self.post(p, "line/leave"); r = self.post(p, "line", clinic_id=1).json; self.assertEqual((r["token"], r["ahead"]), ("M1-06", 2))
        self.assertEqual(self.post(p, "line", clinic_id=2).status_code, 409)                       # one token at a time
        doc, nurse, ph = self.who("clinician"), self.who("clinician2"), self.who("pharmacy")
        q = next(x for x in nurse.get("/api/clinic").json["queues"]["vitals"] if x["token"] == "M1-06")["queue_id"]
        self.go(nurse, q, "call"); self.assertEqual(p.get("/api/line").json["status"], "called")
        self.go(nurse, q, "vitals", temperature=36.8, systolic=120, diastolic=80, pulse=72); x = p.get("/api/line").json; self.assertEqual((x["stage"], x["ahead"]), ("consult", 2))
        self.go(doc, q, "call"); self.assertEqual(p.get("/api/line").json["served_by"]["full_name"], "Dr Sample A")
        self.go(doc, q, "consult", medicines=[dict(medicine_id=2, directions="One, three times a day", repeats=0)]); x = p.get("/api/line").json; self.assertEqual((x["stage"], x["medicines"][0]["status"]), ("pharmacy", "sent"))
        self.go(ph, q, "ready"); self.assertEqual(p.get("/api/line").json["medicines"][0]["status"], "ready"); self.go(ph, q, "collected"); self.assertIsNone(p.get("/api/line").json["ticket"])
    def test_T37_urgent_goes_first_only_when_staff_agree(self):
        p = self.who("patient"); self.assertEqual(self.post(p, "line", clinic_id=1, urgent=True).json["ahead"], 2)
        desk = self.who("reception"); q = next(x for x in desk.get("/api/desk/line?clinic_id=1").json["stages"]["vitals"] if x["priority"] == "check")
        self.post(desk, f"desk/line/{q['queue_id']}", action="urgent"); self.assertEqual(p.get("/api/line").json["ahead"], 1)
    def test_T38_distancing_leaves_every_second_seat_empty(self):
        desk = self.who("reception"); self.post(desk, "desk/distancing", clinic_id=9, on=True)
        for _ in range(8): self.post(desk, "desk/walk-in", clinic_id=9)
        self.assertEqual([x["seat"] for x in desk.get("/api/desk/line?clinic_id=9").json["stages"]["registration"]], [1, 3, 5, 7, 9, 11, None, None])
    def test_T39_register_changes_the_wait(self):
        c = self.who("clinician"); self.assertEqual(self.stages()["consult"]["wait"], 24)
        self.post(c, "my-register", state="out"); self.assertIsNone(self.stages()["consult"]["wait"])
        self.assertEqual(self.post(c, "my-register", state="away", back_at="06:00").status_code, 400)
        self.post(c, "my-register", state="away", back_at="10:15"); self.assertEqual(self.stages()["consult"]["wait"], 150 + 24)
        self.post(c, "my-register", state="in"); self.post(self.who("clinician2"), "my-register", state="in", duty="consult"); self.assertEqual(self.stages()["consult"]["wait"], 12); self.assertIsNone(self.stages()["vitals"]["wait"])
    def test_T40_public_view_names_no_one_in_the_line(self):
        self.post(self.who("patient"), "line", clinic_id=1); self.assertNotIn("Sample Patient", m.app.test_client().get("/api/public/clinics/1").text)
        self.assertEqual(self.who("patient").get("/api/desk/line?clinic_id=1").status_code, 403)
    def test_T41_medicine_shortage_shows_to_everyone(self):
        self.post(self.who("pharmacy"), "pharmacy/stock/2", clinic_id=3, level="out")
        self.assertEqual(m.app.test_client().get("/api/public/clinics/3").json["medicines"][1]["level"], "out")
        self.assertEqual(self.post(self.who("patient"), "pharmacy/stock/2", clinic_id=3, level="in stock").status_code, 403)
    def test_T42_each_queue_belongs_to_its_own_staff(self):
        q = self.who("clinician").get("/api/clinic").json["queues"]; desk, ph, doc = self.who("reception"), self.who("pharmacy"), self.who("clinician")
        self.assertEqual(self.post(desk, f"queue/{q['consult'][0]['queue_id']}/call").status_code, 403); self.assertEqual(self.post(ph, f"queue/{q['vitals'][0]['queue_id']}/call").status_code, 403)
        self.assertEqual(self.post(doc, f"queue/{q['consult'][0]['queue_id']}/consult").status_code, 409)      # must be called first
        self.go(doc, q["consult"][0]["queue_id"], "call"); self.assertEqual(self.post(doc, f"queue/{q['consult'][0]['queue_id']}/call").status_code, 409)
        other = next(x for x in desk.get("/api/desk/line?clinic_id=2").json["stages"]["consult"]); self.assertEqual(self.post(doc, f"queue/{other['queue_id']}/call").status_code, 404)
    def test_T43_health_details_reach_only_those_who_need_them(self):
        self.assertNotIn("122", self.who("reception").get("/api/desk/line?clinic_id=1").text); self.assertNotIn("vitals\":{", self.who("pharmacy").get("/api/pharmacy?clinic_id=2").text)
        self.assertNotIn("Sample directions", self.who("reception").get("/api/desk/line?clinic_id=2").text); self.assertIn("Sample directions", self.who("pharmacy").get("/api/pharmacy?clinic_id=2").text)
    def test_T44_repeat_medicine_skips_to_the_pharmacy_once_each_time(self):
        p = self.who("patient"); r = self.post(p, "line", clinic_id=9, repeat=True).json; self.assertEqual((r["stage"], [x["state"] for x in r["steps"]]), ("pharmacy", ["skipped", "skipped", "skipped", "now"]))
        self.assertEqual(self.post(p, "line/leave").status_code, 409); ph = self.who("pharmacy"); q = ph.get("/api/pharmacy?clinic_id=9").json["waiting"][0]["queue_id"]
        self.go(ph, q, "collected"); self.assertEqual(p.get("/api/line").json["repeats"][0]["repeats_left"], 1)
        self.assertEqual(self.post(self.who("patient2"), "line", clinic_id=9, repeat=True).status_code, 409)
    def test_T45_registering_at_home_and_extra_desks_save_time(self):
        l = m.app.test_client().get("/api/public/clinics/6").json["line"]; self.assertLessEqual(l["total"] or 0, l["walk_in_total"] or 0)
        desk = self.who("reception"); [self.post(desk, "desk/walk-in", clinic_id=9) for _ in range(4)]; self.assertEqual(self.stages(9)["registration"]["wait"], 20)
        self.post(desk, "desk/points", clinic_id=9, stage="registration", points=2); self.assertEqual(self.stages(9)["registration"]["wait"], 10)
    def test_T46_arriving_for_a_booking_starts_at_vital_signs(self):
        p = self.who("patient"); a = self.post(p, "appointments", type_id=1, slot_id=self.slot()).json["appointment_id"]; self.post(self.who("reception"), f"appointments/{a}/status", status="Arrived")
        self.assertEqual(p.get("/api/line").json["stage"], "vitals")
    def test_T47_quick_lists_the_fastest_clinics_first(self):
        q = self.who("patient").get("/api/quick").json; self.assertEqual([x["total"] for x in q["today"]], sorted(x["total"] for x in q["today"])); self.assertEqual(len(q["soonest"]), 3)
        self.assertEqual({x["clinic_id"] for x in self.who("patient").get("/api/quick?need=Maternity").json["soonest"]}, {1, 4, 6})
        p = self.who("patient2"); busy = {a["starts_at"] for a in p.get("/api/my").json["appointments"]}; self.assertTrue(busy); self.assertFalse(busy & {x["starts_at"] for x in p.get("/api/quick").json["soonest"]})
    def test_T48_sprint_board_needs_sign_in_and_evidence(self):
        m.app.config["TEAM_DATABASE"] = os.path.join(tempfile.mkdtemp(), "team.db"); out = m.app.test_client().get("/api/team").json
        self.assertEqual((len(out["sprints"]), len(out["team"]), out["can_edit"], out["notes"]), (7, 6, False, [])); self.assertEqual(sum(t["hours"] for s in out["sprints"] for t in s["tasks"]), 224)
        self.assertEqual(self.post(self.who("patient"), "team/task/S1-1", status="Doing", member="Larry").status_code, 403); a = self.who("admin")
        self.assertEqual(self.post(a, "team/task/S1-1", status="Done", member="Larry").status_code, 400); self.assertEqual(self.post(a, "team/task/S1-1", status="Done", member="Nobody", evidence="x").status_code, 400)
        self.assertEqual(self.post(a, "team/task/S1-1", status="Done", member="Wetso", evidence="Board photo").json["state"]["S1-1"]["status"], "Done")
        self.post(a, "team/note", sprint=1, member="Wetso", kind="Check-in", text="Private note"); m.reset()
        self.assertEqual(m.app.test_client().get("/api/team").json["state"]["S1-1"]["evidence"], "Board photo"); self.assertNotIn("Private note", m.app.test_client().get("/api/team").text)

    def test_T49_staff_tied_to_a_clinic_cannot_open_another(self):
        """An administrator can tie a reception account to one clinic. After that the
        system refuses every other clinic, whatever the page asks for."""
        a = self.who("admin")
        rid = next(u["user_id"] for u in a.get("/api/admin").json["users"] if u["username"] == "reception")
        self.assertEqual(self.post(a, f"users/{rid}/clinic", clinic_id=2).json["clinic_id"], 2)

        r = self.who("reception")
        self.assertEqual(r.get("/api/rooms?clinic_id=2").status_code, 200)      # its own clinic
        bad = r.get("/api/rooms?clinic_id=3")
        self.assertEqual(bad.status_code, 403)                                  # any other clinic
        self.assertIn("one clinic only", bad.json["error"])

        # untying puts it back to covering the network
        self.assertIsNone(self.post(a, f"users/{rid}/clinic", clinic_id=None).json["clinic_id"])
        self.assertEqual(self.who("reception").get("/api/rooms?clinic_id=3").status_code, 200)

    def test_T50_the_only_administrator_is_never_locked_out(self):
        """Locking the last administrator would leave nobody able to unlock anyone.
        That account is slowed down instead. A second administrator is still locked."""
        c = m.app.test_client()
        for _ in range(m.MAX_FAILED_LOGINS + 2):
            c.post("/api/login", json={"username": "admin", "password": "wrong"}, headers=H)
        start = time.time()
        r = c.post("/api/login", json={"username": "admin", "password": m.DEMO_PASSWORD}, headers=H)
        self.assertEqual(r.status_code, 200)                 # still able to sign in
        self.assertGreater(time.time() - start, 1)           # but slowed, so guessing is not cheap

        with m.app.app_context():                            # once a second administrator exists
            d = m.connect()
            d.execute("INSERT INTO user(user_id,username,password_hash,role) VALUES(99,'admin2',?,'admin')",
                      (m.generate_password_hash(m.DEMO_PASSWORD),))
            d.commit()
        c2 = m.app.test_client()
        for _ in range(m.MAX_FAILED_LOGINS + 1):
            c2.post("/api/login", json={"username": "admin2", "password": "wrong"}, headers=H)
        self.assertEqual(c2.post("/api/login", json={"username": "admin2", "password": m.DEMO_PASSWORD},
                                 headers=H).status_code, 403)

    def test_T51_a_patient_may_follow_only_so_many_services(self):
        """Following a service is cheap to ask for, so it is capped."""
        p = self.who("patient")
        added = 0
        for cid in range(2, 16):
            for sid in range(1, 11):
                if self.post(p, "watch", clinic_id=cid, service_id=sid).status_code == 200:
                    added += 1
                if added >= m.WATCH_LIMIT:
                    break
            if added >= m.WATCH_LIMIT:
                break
        self.assertEqual(added, m.WATCH_LIMIT)
        over = self.post(p, "watch", clinic_id=15, service_id=9)
        self.assertEqual(over.status_code, 400)
        self.assertIn("at a time", over.json["error"])

    def test_T52_the_activity_record_can_be_searched_and_paged(self):
        """Forty rows and no filter is not an audit trail. An administrator must be able
        to narrow it down and page through what is left."""
        for _ in range(24):                      # every sign-in is one entry
            c = m.app.test_client()
            c.post("/api/login", json={"username": "admin", "password": m.DEMO_PASSWORD}, headers=H)
        a = self.who("admin")

        first = a.get("/api/audit?size=10").json
        self.assertGreaterEqual(first["total"], 25)
        self.assertGreater(first["pages"], 2)
        self.assertEqual(len(first["entries"]), 10)
        self.assertEqual(len(a.get("/api/audit?page=2&size=10").json["entries"]), 10)

        # entries come back newest first, and the pages do not repeat each other
        seen = [(e["created_at"], e["action"]) for p in (1, 2, 3)
                for e in a.get(f"/api/audit?page={p}&size=10").json["entries"]]
        self.assertEqual(len(seen), min(30, first["total"]))

        self.assertEqual(a.get("/api/audit?who=nobody").json["total"], 0)
        self.assertGreater(a.get("/api/audit?who=admin").json["total"], 0)
        self.assertEqual(a.get("/api/audit?from=2020-01-01&to=2020-01-02").json["total"], 0)
        self.assertGreater(a.get("/api/audit?text=signed").json["total"], 0)
        self.assertEqual(a.get("/api/audit?text=no-such-action-anywhere").json["total"], 0)

    def test_T53_the_activity_record_exports_and_the_export_is_recorded(self):
        """An investigator needs a copy. Taking that copy is itself worth recording."""
        a = self.who("admin")
        r = a.get("/api/audit.csv")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/csv", r.headers["Content-Type"])
        self.assertIn("activity-record.csv", r.headers["Content-Disposition"])
        lines = r.get_data(as_text=True).strip().split("\n")
        self.assertEqual(lines[0].strip(), "when,who,what")
        self.assertGreater(len(lines), 1)
        self.assertTrue(any("exported" in e["action"] for e in a.get("/api/audit").json["entries"]))

        self.assertEqual(self.who("patient").get("/api/audit.csv").status_code, 403)
        self.assertEqual(self.who("manager").get("/api/audit").status_code, 403)

    def test_T54_looking_at_patient_names_is_recorded_once_not_once_per_poll(self):
        """Most abuse is reading, not changing. The live queue is polled every few seconds,
        so the record must catch the read without drowning in it."""
        m.SEEN_READS.clear()
        r = self.who("reception")
        for _ in range(6):
            r.get("/api/desk/line?clinic_id=1")
        reads = [e for e in self.who("admin").get("/api/audit?text=read").json["entries"]
                 if e["action"].startswith("read ")]
        self.assertEqual(len(reads), 1)
        self.assertEqual(reads[0]["username"], "reception")
        self.assertIn("clinic 1", reads[0]["action"])

    def test_T55_the_activity_record_cannot_be_changed_by_anybody(self):
        """The database refuses it, so no route through the program can get round it."""
        a = self.who("admin")                     # make sure there is something to try to delete
        self.assertGreater(a.get("/api/audit").json["total"], 0)
        with m.app.app_context():
            d = m.connect()
            for sql in ("DELETE FROM audit_log", "UPDATE audit_log SET action='tidied up'"):
                with self.assertRaises(sqlite3.IntegrityError) as caught:
                    d.execute(sql)
                self.assertIn("append-only", str(caught.exception))
        self.assertTrue(a.get("/api/audit").json["append_only"])

    def test_T56_a_reminder_goes_out_once_before_a_confirmed_visit(self):
        """Missed appointments are the client's second problem. A reminder is the cheapest fix,
        and sending it twice is its commonest bug."""
        p = self.who("patient")
        soon = m.stamp(m.now() + m.timedelta(hours=m.REMIND_HOURS))
        slot = None
        for d in (x["date"] for x in p.get("/api/days?clinician_id=1").json if x["free"]):
            for x in p.get(f"/api/slots?clinician_id=1&date={d}").json:
                if not x["taken"] and not x["past"] and f"{d} {x['time']}" <= soon:
                    slot = x; break
            if slot: break
        self.assertIsNotNone(slot, "the demo data should have a free time inside the reminder window")
        self.assertEqual(self.post(p, "appointments", slot_id=slot["slot_id"], type_id=1).status_code, 201)

        first = [x for x in p.get("/api/my").json["messages"] if x["message"].startswith("Reminder")]
        again = [x for x in p.get("/api/my").json["messages"] if x["message"].startswith("Reminder")]
        self.assertEqual(len(first), 1)
        self.assertEqual(len(again), 1)                                   # never sent twice
        self.assertIn("call reception", first[0]["message"])
        sent = self.who("admin").get("/api/audit?text=reminder").json["entries"]
        self.assertEqual(sent[0]["username"], "system")                  # not whoever triggered it

    def test_T57_one_person_cannot_get_two_records_by_changing_phone(self):
        """Duplicate patient records are on the client's list of problems. A new phone
        number is how they usually happen."""
        r = self.who("reception")
        self.assertEqual(self.post(r, "patients", full_name="Neo Dube", date_of_birth="1990-05-01", phone="71111111").status_code, 201)
        twin = self.post(r, "patients", full_name="neo dube", date_of_birth="1990-05-01", phone="72222222")
        self.assertEqual(twin.status_code, 409)
        self.assertIn("already registered", twin.json["error"])
        self.assertEqual(self.post(r, "patients", full_name="Neo Dube", date_of_birth="1991-05-01", phone="72222222").status_code, 201)

    def test_T58_reception_can_pass_a_practical_note_to_the_clinician(self):
        """Communication between reception and clinical staff is on the client's list.
        The note travels with the token; the record says a note changed, never what it says."""
        r, c = self.who("reception"), self.who("clinician")
        line = r.get("/api/desk/line?clinic_id=1").json["stages"]
        q = (line["vitals"] or line["consult"] or line["registration"])[0]
        self.assertEqual(self.post(r, f"desk/line/{q['queue_id']}/note", note="Uses a wheelchair").status_code, 200)
        seen = [t for st in ("vitals", "consult") for t in c.get("/api/clinic").json["queues"][st]]
        if any(t["queue_id"] == q["queue_id"] for t in seen):
            self.assertEqual(next(t for t in seen if t["queue_id"] == q["queue_id"])["note"], "Uses a wheelchair")
        self.assertEqual(self.post(r, f"desk/line/{q['queue_id']}/note", note="x" * 121).status_code, 400)
        self.assertEqual(self.post(self.who("patient"), f"desk/line/{q['queue_id']}/note", note="hi").status_code, 403)
        log = self.who("admin").get("/api/audit?text=note").json["entries"]
        self.assertTrue(log and "wheelchair" not in log[0]["action"])

    def test_T59_chasing_an_overdue_follow_up_is_recorded(self):
        """How follow-ups are monitored is one of the brief's open questions. Our answer:
        reception records the call, the clinician closes it once the patient is seen."""
        r = self.who("reception")
        today = m.now().date().isoformat()
        fu = r.get(f"/api/day?date={today}&clinic_id=1").json["follow_ups"]
        self.assertTrue(fu)
        self.assertIsNone(fu[0]["contacted_at"])
        self.assertEqual(self.post(r, f"follow-ups/{fu[0]['follow_up_id']}/contacted").status_code, 200)
        after = r.get(f"/api/day?date={today}&clinic_id=1").json["follow_ups"]
        self.assertIsNotNone(after[0]["contacted_at"])
        self.assertEqual(self.post(self.who("clinician"), f"follow-ups/{fu[0]['follow_up_id']}/contacted").status_code, 403)

    def test_T60_a_manager_can_say_a_service_is_back_and_waiting_patients_are_told(self):
        """Without this screen, a patient's alert could never fire through the system."""
        p, mg = self.who("patient"), self.who("manager")
        missing = [x for x in mg.get("/api/clinics/2/services").json["services"] if not x["offered"]]
        self.assertTrue(missing, "clinic 2 should lack at least one service in the demo data")
        sid = missing[0]["service_id"]
        self.assertEqual(self.post(p, "watch", clinic_id=2, service_id=sid).status_code, 200)
        again = next(x for x in mg.get("/api/clinics/2/services").json["services"] if x["service_id"] == sid)
        self.assertEqual(again["waiting"], 1)
        told = self.post(mg, "clinics/2/services", service_id=sid)
        self.assertEqual(told.json["told"], 1)
        self.assertTrue(any("can help with" in x["message"] for x in p.get("/api/my").json["messages"]))
        self.assertEqual(self.who("patient").get("/api/clinics/2/services").status_code, 403)

    def test_T61_the_emergency_message_goes_to_the_nearest_clinic_that_can_receive_it(self):
        """In an emergency the first clinic in a list is not good enough. The patient's own
        position decides, and a clinic with no WhatsApp number is skipped."""
        c = m.app.test_client()
        none = c.get("/api/emergency/nearest?lat=-24.655&lon=25.97").json
        self.assertIsNone(none["whatsapp"])                    # nobody has given a number yet
        self.assertEqual(none["call_first"], "997")
        a = self.who("admin")
        self.post(a, "clinics/12/whatsapp", whatsapp="26771000012")
        far = c.get("/api/emergency/nearest?lat=-24.655&lon=25.97").json["whatsapp"]
        self.post(a, "clinics/1/whatsapp", whatsapp="26771000001")
        near = c.get("/api/emergency/nearest?lat=-24.655&lon=25.97").json["whatsapp"]
        self.assertLess(near["km"], far["km"])                 # the nearer clinic wins once it can receive
        self.assertEqual(near["whatsapp"], "26771000001")
        self.assertEqual(c.get("/api/emergency/nearest?lat=x").status_code, 400)
        self.assertIn("clinics", a.get("/api/admin").json)     # the admin screen can show every number

    def test_T62_a_taken_time_is_refused_with_the_next_free_time_offered(self):
        """Two people choose the same time. The second is refused, and told the next free time,
        so the refusal is a step forward rather than a dead end."""
        a, b = self.who("patient"), self.who("patient2")
        day = next(x["date"] for x in a.get("/api/days?clinician_id=1").json if x["free"])
        slot = next(x for x in a.get(f"/api/slots?clinician_id=1&date={day}").json if not x["taken"] and not x["past"])
        self.assertEqual(self.post(a, "appointments", slot_id=slot["slot_id"], type_id=1).status_code, 201)
        r = self.post(b, "appointments", slot_id=slot["slot_id"], type_id=1)
        self.assertEqual(r.status_code, 409)
        self.assertIn("next free time", r.json["error"])
        sug = r.json["suggest"]
        self.assertGreater(sug["starts_at"], slot["starts_at"] if " " in slot.get("starts_at", "") else f"{day} {slot['time']}")
        self.assertEqual(self.post(b, "appointments", slot_id=sug["slot_id"], type_id=1).status_code, 201)

    def test_T63_two_bookings_at_the_same_instant_and_a_cancelled_slot_comes_back(self):
        """Fired together from two threads, not one after the other. Exactly one wins, because
        the database's unique index decides, not the application. Cancelling frees the slot."""
        a, b = self.who("patient"), self.who("patient2")
        later = (m.now() + m.timedelta(days=1)).date().isoformat()   # outside the cancelling window
        day = next(x["date"] for x in a.get("/api/days?clinician_id=1").json if x["free"] and x["date"] >= later)
        sid = next(x for x in a.get(f"/api/slots?clinician_id=1&date={day}").json
                   if not x["taken"] and not x["past"])["slot_id"]
        go, codes = threading.Barrier(2), {}
        def book(name, c):
            go.wait()                                     # both start at the same moment
            codes[name] = self.post(c, "appointments", slot_id=sid, type_id=1)
        ts = [threading.Thread(target=book, args=(n, c)) for n, c in (("a", a), ("b", b))]
        [t.start() for t in ts]; [t.join() for t in ts]
        got = sorted(r.status_code for r in codes.values())
        self.assertEqual(got, [201, 409])                 # one booking, one refusal, never two
        with m.app.app_context():
            live = m.connect().execute("SELECT COUNT(*) FROM appointment WHERE slot_id=? AND status<>'Cancelled'",
                                       (sid,)).fetchone()[0]
        self.assertEqual(live, 1)

        winner = next(c for n, c in (("a", a), ("b", b)) if codes[n].status_code == 201)
        loser = b if winner is a else a
        aid = next(r for r in codes.values() if r.status_code == 201).json["appointment_id"]
        self.assertEqual(self.post(winner, f"appointments/{aid}/status", status="Cancelled").status_code, 200)
        self.assertEqual(self.post(loser, "appointments", slot_id=sid, type_id=1).status_code, 201)

    def test_T64_one_patient_from_booking_to_the_overdue_call(self):
        """One patient, one continuous journey, every role in turn: book, arrive, vital signs,
        consultation with a prescription and a follow-up, pharmacy, then the follow-up falls
        overdue, reception calls, and the clinician closes it. Each step reads what the last wrote."""
        p, rec, nurse, doc, ph = (self.who(x) for x in ("patient", "reception", "clinician2", "clinician", "pharmacy"))
        r = self.post(p, "appointments", type_id=1, slot_id=self.slot())                         # 1 book
        self.assertEqual(r.status_code, 201); aid = r.json["appointment_id"]
        self.assertEqual(self.post(rec, f"appointments/{aid}/status", status="Arrived").status_code, 200)   # 2 arrive
        line = p.get("/api/line").json; self.assertEqual(line["stage"], "vitals")
        q = next(x for x in nurse.get("/api/clinic").json["queues"]["vitals"] if x["token"] == line["token"])["queue_id"]
        self.go(nurse, q, "call"); self.go(nurse, q, "vitals", temperature=37.1, systolic=128, diastolic=84, pulse=76)  # 3 vital signs
        row = next(x for x in doc.get("/api/clinic").json["queues"]["consult"] if x["queue_id"] == q)
        self.assertTrue(row["booked"]); self.assertEqual(row["vitals"]["systolic"], 128)          # the doctor sees what the nurse wrote
        self.go(doc, q, "call")
        due = str(self.today + timedelta(7))
        bad = self.post(doc, f"queue/{q}/consult", medicines=[], due_date=str(self.today), instruction="x")
        self.assertEqual(bad.status_code, 400)                                                    # a follow-up date must be after today
        self.go(doc, q, "consult", medicines=[dict(medicine_id=2, directions="One, three times a day", repeats=0)],
                due_date=due, instruction="Recheck blood pressure")                                # 4 consultation
        mine = p.get("/api/my").json
        self.assertEqual(mine["follow_ups"][0]["due_date"], due)                                  # the patient sees the follow-up
        self.assertTrue(any("follow-up is due" in x["message"] for x in mine["messages"]))
        self.go(ph, q, "ready"); self.go(ph, q, "collected")                                      # 5 pharmacy
        self.assertIsNone(p.get("/api/line").json["ticket"])
        self.assertIn(("Seen", aid), [(x["status"], x["appointment_id"]) for x in p.get("/api/my").json["appointments"]])
        rec_day = lambda: rec.get(f"/api/day?date={m.now().date()}&clinic_id=1").json["follow_ups"]
        self.assertFalse(any(f["patient"] == "Neo Patient" and f["due_date"] == due for f in rec_day()))
        m.app.config["CLOCK_OFFSET"] += timedelta(8)                                              # 6 a week passes, nobody books
        try:
            fu = next(f for f in rec_day() if f["due_date"] == due)
            self.assertNotIn("instruction", fu)                                                   # reception never sees why
            self.assertEqual(self.post(rec, f"follow-ups/{fu['follow_up_id']}/contacted").status_code, 200)   # 7 reception calls
            self.assertIsNotNone(next(f for f in rec_day() if f["follow_up_id"] == fu["follow_up_id"])["contacted_at"])
            self.assertEqual(self.post(doc, f"follow-ups/{fu['follow_up_id']}/done").status_code, 200)        # 8 clinician closes it
            self.assertFalse(any(f["follow_up_id"] == fu["follow_up_id"] for f in rec_day()))
        finally:
            m.app.config["CLOCK_OFFSET"] -= timedelta(8)

    def test_T65_a_walk_in_cannot_be_given_a_follow_up_without_a_booking(self):
        p, nurse, doc = self.who("patient"), self.who("clinician2"), self.who("clinician")
        t = self.post(p, "line", clinic_id=1).json
        q = next(x for x in nurse.get("/api/clinic").json["queues"]["vitals"] if x["token"] == t["token"])["queue_id"]
        self.go(nurse, q, "call"); self.go(nurse, q, "vitals", temperature=36.6, systolic=118, diastolic=76, pulse=70)
        self.assertFalse(next(x for x in doc.get("/api/clinic").json["queues"]["consult"] if x["queue_id"] == q)["booked"])
        self.go(doc, q, "call")
        r = self.post(doc, f"queue/{q}/consult", medicines=[], due_date=str(self.today + timedelta(7)), instruction="Recheck")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.post(doc, f"queue/{q}/consult", medicines=[]).status_code, 200)   # nothing was half-written

    # ---------- added on 18 December 2026, after the requirements, security and database reviews ----------
    def sql(self, *q):
        con = sqlite3.connect(m.app.config["DATABASE"]); con.execute("PRAGMA foreign_keys = ON")
        try: r = con.execute(*q).fetchall(); con.commit(); return r
        finally: con.close()
    def test_T66_public_holidays_stay_closed(self):
        """FR12. Before 18 December a manager could open Christmas Day and a patient could book it."""
        for d, closed in ((date(2026, 12, 25), 1), (date(2026, 12, 26), 1), (date(2027, 1, 1), 1), (date(2027, 1, 2), 1), (date(2027, 3, 26), 1), (date(2027, 3, 29), 1),
                          (date(2027, 5, 6), 1), (date(2027, 7, 19), 1), (date(2027, 7, 20), 1), (date(2027, 12, 27), 1), (date(2026, 12, 28), 0), (date(2027, 1, 4), 0)):
            self.assertEqual(bool(m.public_holiday(d)), bool(closed), d)
        day = next(self.today + timedelta(d) for d in range(1, 400) if m.public_holiday(self.today + timedelta(d)))
        r = self.post(self.who("manager"), "schedule", clinician_id=1, date=str(day), action="open"); self.assertEqual(r.status_code, 409); self.assertIn("closed", r.json["error"])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM slot WHERE date(starts_at)=?", (str(day),)), [(0,)])
        self.sql("INSERT INTO slot(slot_id,clinician_id,starts_at) VALUES(99999,1,?)", (f"{day} 09:00",))            # a time left over from an older database
        self.assertEqual(self.post(self.who("patient"), "appointments", type_id=1, slot_id=99999).status_code, 409)
    def test_T67_a_copied_cookie_stops_working_after_sign_out(self):
        """Before 18 December a cookie copied before sign-out still opened the clinician's list."""
        c = self.who("clinician"); copy = m.app.test_client(); copy.set_cookie("session", c.get_cookie("session").value)
        self.assertEqual(copy.get("/api/clinic").status_code, 200); self.post(c, "logout")
        self.assertEqual(copy.get("/api/clinic").status_code, 401); self.assertEqual(self.who("clinician").get("/api/clinic").status_code, 200)
    def test_T68_sign_in_never_shows_which_names_exist(self):
        """Before 18 December only a real name was ever locked, and a made-up name was refused 100 times faster."""
        real, made_up = [self.who("patient", "wrong").code for _ in range(7)], [self.who("nobody-here", "wrong").code for _ in range(7)]
        self.assertEqual(real, made_up); self.assertEqual(real, [401] * 5 + [403] * 2)
        def took(name): t = time.perf_counter(); self.who(name, "wrong"); return time.perf_counter() - t
        a, b = min(took("reception") for _ in range(3)), min(took("nobody-else") for _ in range(3)); self.assertLess(max(a, b) / min(a, b), 3)
    def test_T69_one_address_cannot_keep_guessing(self):
        """Before 18 December one computer could try 60 names in a row."""
        codes = [self.who(f"name{i}", "wrong").code for i in range(m.ADDRESS_LIMIT + 5)]; self.assertEqual(codes, [401] * m.ADDRESS_LIMIT + [429] * 5)
        m.FROM["127.0.0.1"] = [t - m.ADDRESS_MINUTES * 60 for t in m.FROM["127.0.0.1"]]; self.assertEqual(self.who("patient").code, 200)          # after the wait
    def test_T70_the_database_refuses_bad_values_itself(self):
        """Before 18 December the program refused these, but a tool writing straight to the database could save them."""
        person = "INSERT INTO patient(full_name,date_of_birth,phone) VALUES('New Person',?,?)"; self.sql(person, ("1990-01-01", "71000009"))
        for what, q in (("birth date in words", (person, ("not a date", "71000009"))), ("30 February", (person, ("1990-02-30", "71000009"))), ("born in 2090", (person, ("2090-01-01", "71000009"))),
                        ("phone in letters", (person, ("1991-01-01", "abc"))), ("short phone", (person, ("1991-01-01", "123"))),
                        ("made-up stage", ("INSERT INTO visit_step(queue_id,stage,entered_at) VALUES(1,'banana','2026-12-18 08:00')",)),
                        ("temperature of 400", ("UPDATE vitals SET temperature=400",)), ("temperature in words", ("UPDATE vitals SET temperature='hot'",)),
                        ("a room in another clinic", ("UPDATE clinician SET room_id=10 WHERE clinician_id=1",)), ("follow-up due soon", ("UPDATE follow_up SET due_date='soon'",))):
            with self.subTest(what), self.assertRaises(sqlite3.IntegrityError): self.sql(*q)
    def test_T71_reception_confirms_a_visit_that_needs_approval(self):
        """FR4, the second half: what happens after a visit is held."""
        p = self.who("patient"); a = self.post(p, "appointments", type_id=4, slot_id=self.slot()).json["appointment_id"]
        self.assertEqual(self.post(p, f"appointments/{a}/status", status="Confirmed").status_code, 409)               # a patient cannot approve their own visit
        self.assertEqual(self.post(self.who("reception"), f"appointments/{a}/status", status="Confirmed").status_code, 200)
        mine = p.get("/api/my").json; self.assertEqual(mine["appointments"][0]["status"], "Confirmed"); self.assertTrue(any("is confirmed" in x["message"] for x in mine["messages"]))
    def test_T72_the_report_counts_missed_cancelled_and_overdue(self):
        """FR11. T01 checked only the visits that were seen."""
        r, g = self.who("reception"), self.who("manager"); url = f"/api/report?from={self.today - timedelta(1)}&to={self.today}"; before = g.get(url).json
        self.post(r, "appointments/104/status", status="Missed"); a = self.post(r, "appointments", patient_id=3, type_id=1, slot_id=self.slot()).json["appointment_id"]
        self.post(r, f"appointments/{a}/status", status="Cancelled"); after = g.get(url).json
        self.assertEqual((after["counts"]["Missed"], after["counts"]["Cancelled"]), (before["counts"].get("Missed", 0) + 1, before["counts"].get("Cancelled", 0) + 1))
        self.assertEqual((after["missed_rate"], after["overdue"]), (100, 1))
    def test_T73_the_administrator_adds_staff_and_sets_the_approval_rule(self):
        """FR13."""
        a = self.who("admin"); body = dict(role="reception", username="newdesk", password="Front-desk-88")
        self.assertEqual(self.post(self.who("manager"), "admin/staff", **body).status_code, 403); self.assertEqual(self.post(a, "admin/staff", **body).status_code, 201)
        self.assertEqual(self.who("newdesk", "Front-desk-88").get(f"/api/day?date={self.today}").status_code, 200)
        self.post(a, "admin/types/1"); self.assertEqual(self.post(self.who("patient"), "appointments", type_id=1, slot_id=self.slot()).json["status"], "Pending")
    def test_T74_the_manager_sees_the_minutes_at_each_stage(self):
        """FR25."""
        t = {x["stage"]: x for x in self.who("manager").get(f"/api/report?from={self.today}&to={self.today}").json["times"]}
        self.assertTrue({"registration", "vitals"} <= set(t)); self.assertTrue(all(x["n"] > 0 and x["minutes"] >= 0 for x in t.values()))
    def test_T75_on_a_host_the_cookie_travels_only_over_https(self):
        """Before 18 December the cookie was not marked Secure on the live site."""
        code = "import app as m; m.app.secret_key='x'; print(m.app.config['SESSION_COOKIE_SECURE'], m.app.test_client().get('/').headers.get('Strict-Transport-Security'))"
        out = subprocess.run([sys.executable, "-c", code], env={**os.environ, "RENDER": "true"}, capture_output=True, text=True, cwd=m.HERE).stdout
        self.assertIn("True max-age=31536000", out); self.assertFalse(m.app.config["SESSION_COOKIE_SECURE"])                      # off on your own computer, which has no HTTPS
    def test_T76_an_older_database_is_brought_up_to_date(self):
        """The live site keeps its data, so the new column and the holiday rule must reach it."""
        day = next(self.today + timedelta(d) for d in range(1, 400) if m.public_holiday(self.today + timedelta(d)))
        self.sql("ALTER TABLE user DROP COLUMN session_no"); self.sql("INSERT INTO slot(clinician_id,starts_at) VALUES(1,?)", (f"{day} 09:00",)); m.upgrade()
        self.assertEqual(self.sql("SELECT COUNT(*) FROM slot WHERE date(starts_at)=?", (str(day),)), [(0,)]); self.assertEqual(self.who("patient").get("/api/my").status_code, 200)
    def code_for(self, who, url, **body):
        r = self.post(who, url, **body); self.assertEqual(r.status_code, 200); return r.get_json()
    def test_T77_a_forgotten_password_is_changed_with_a_code_from_the_desk(self):
        """FR18. All six members rated this the worst open problem on 18 December."""
        desk, old = self.who("reception"), self.who("patient"); [self.who("patient", "wrong") for _ in range(5)]; self.assertEqual(self.who("patient").code, 403)   # locked out
        got = self.code_for(desk, "desk/password-code", patient_id=1); self.assertRegex(got["code"], r"^\d{6}$")
        any_one = m.app.test_client(); new = dict(username=got["username"], code=got["code"], password="Kgosi-new-2026")
        self.assertEqual(self.post(any_one, "password", **new).status_code, 200); self.assertEqual(self.who("patient", "Kgosi-new-2026").code, 200)        # signs in, and no longer locked
        self.assertEqual(self.who("patient").code, 401); self.assertEqual(old.get("/api/my").status_code, 401)                                     # old password and old session are gone
        self.assertEqual(self.post(any_one, "password", **new).status_code, 401)                                                                 # the code works once
        self.assertTrue(any("password was changed" in x["message"] for x in self.who("patient", "Kgosi-new-2026").get("/api/my").get_json()["messages"]))
        con = sqlite3.connect(m.app.config["DATABASE"]); acts = [r[0] for r in con.execute("SELECT action FROM audit_log")]; con.close()
        self.assertTrue(any("gave a password code" in a for a in acts)); self.assertFalse(any(got["code"] in a for a in acts))                    # recorded, without the code
    def test_T78_a_password_code_cannot_be_guessed_or_kept(self):
        desk, x = self.who("reception"), m.app.test_client(); new = lambda c, n="patient": self.post(x, "password", username=n, code=c, password="Kgosi-new-2026").status_code
        c = self.code_for(desk, "desk/password-code", patient_id=1)["code"]; bad = "000000" if c != "000000" else "111111"
        self.assertEqual([new(bad) for _ in range(5)], [401] * 5); self.assertEqual(new(c), 401)                                                    # five wrong codes, and the code is gone
        c = self.code_for(desk, "desk/password-code", patient_id=1)["code"]; self.sql("UPDATE user SET reset_until='2020-01-01 00:00' WHERE username='patient'"); self.assertEqual(new(c), 401)   # too old
        self.assertEqual(new(c, "nobody-here"), 401)                                                                                              # a name nobody has gets the same answer
        con = sqlite3.connect(m.app.config["DATABASE"]); h = con.execute("SELECT reset_hash FROM user WHERE username='patient'").fetchone()[0]; con.close(); self.assertNotIn(c, h); self.assertTrue(h.startswith("scrypt"))
        m.FROM.clear(); c = self.code_for(desk, "desk/password-code", patient_id=1)["code"]; self.assertEqual(self.post(x, "password", username="patient", code=c, password="short").status_code, 400); self.assertEqual(new(c), 200)  # a weak password does not burn the code
    def test_T79_each_role_gives_codes_only_to_its_own_people(self):
        desk, boss = self.who("reception"), self.who("admin"); ids = {u["username"]: u["user_id"] for u in boss.get("/api/admin").get_json()["users"]}
        for n in ("patient", "clinician", "pharmacy", "manager", "admin"): self.assertEqual(self.post(self.who(n), "desk/password-code", patient_id=1).status_code, 403)
        for n in ("patient", "reception", "clinician", "pharmacy", "manager"): self.assertEqual(self.post(self.who(n), f"admin/users/{ids['pharmacy']}/password-code", x=1).status_code, 403)
        c = self.code_for(boss, f"admin/users/{ids['pharmacy']}/password-code", x=1)["code"]; self.assertEqual(self.post(m.app.test_client(), "password", username="pharmacy", code=c, password="Kgosi-new-2026").status_code, 200)
        self.assertEqual(self.post(boss, f"admin/users/{ids['admin']}/password-code", x=1).status_code, 409)                                       # not for yourself
        self.assertEqual(self.post(boss, "admin/users/1/password-code", x=1).status_code, 409)                                                  # not for a patient
        self.sql("INSERT INTO patient(full_name,date_of_birth,phone) VALUES('Walk In','1980-01-01','71000088')"); con = sqlite3.connect(m.app.config["DATABASE"]); pid = con.execute("SELECT MAX(patient_id) FROM patient").fetchone()[0]; con.close()
        self.assertEqual(self.post(desk, "desk/password-code", patient_id=pid).status_code, 409)                                                  # no account, so no code

if __name__ == "__main__":
    unittest.main(verbosity=2)
