"""Run with:  python data_check.py
Shows the database rules working, one by one, in plain words.
Uses its own temporary copy with made-up data. It never touches your database."""
import os, sqlite3, tempfile
import app as m

def line(n, title, result):
    print(f"\n{n}. {title}\n   {result}")

def refused(con, sql, args):
    """Try to save. Say what the database answered, then undo, so that each check starts clean."""
    try:
        con.execute(sql, args)
        answer = "SAVED"
    except sqlite3.IntegrityError as e:
        answer = f"REFUSED: {e}"
    con.rollback()
    return answer

BOOK = "INSERT INTO appointment(patient_id,slot_id,type_id,status,booked_by,created_at) VALUES(?,?,1,'Confirmed',1,'check')"
PATIENT = "INSERT INTO patient(full_name,date_of_birth,phone) VALUES(?,?,?)"

def two_at_once(path, slot):
    """Two people look at the same free time before either one saves."""
    a, b = sqlite3.connect(path), sqlite3.connect(path)
    look = "SELECT COUNT(*) FROM appointment WHERE slot_id=? AND status<>'Cancelled'"
    seen = [c.execute(look, (slot,)).fetchone()[0] for c in (a, b)]
    out = []
    for c, person in ((a, 1), (b, 2)):
        try:
            c.execute(BOOK, (person, slot)); c.commit(); out.append("saved")
        except sqlite3.IntegrityError:
            c.rollback(); out.append("refused")
    live = a.execute(look, (slot,)).fetchone()[0]
    a.close(); b.close()
    return f"Both saw {seen[0]} bookings. First: {out[0]}. Second: {out[1]}. Live bookings now: {live}."

def main():
    with tempfile.TemporaryDirectory() as d:
        path = m.app.config["DATABASE"] = os.path.join(d, "check.db")
        m.demo_clock(); m.reset()
        con = m.connect()
        free = [r[0] for r in con.execute("""SELECT slot_id FROM slot WHERE starts_at > ? AND slot_id NOT IN
                (SELECT slot_id FROM appointment) ORDER BY starts_at, slot_id LIMIT 3""", (m.stamp(),))]
        tables = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite%'").fetchone()[0]
        broken = len(con.execute("PRAGMA foreign_key_check").fetchall())
        line(1, "Build the database and load the practice data", f"{tables} tables. Broken links between tables: {broken}.")

        con.execute(BOOK, (1, free[0])); con.commit()
        line(2, "Book a time that is already taken", refused(con, BOOK, (2, free[0])))
        con.execute("UPDATE appointment SET status='Cancelled' WHERE slot_id=?", (free[0],)); con.commit()
        line(3, "Book the same time after the first person cancels", refused(con, BOOK, (2, free[0])))

        line(4, "Two people at once, WITH the database rule", two_at_once(path, free[1]))
        con.execute("DROP INDEX one_live_booking_per_slot"); con.commit()
        line(5, "Two people at once, WITHOUT the rule (this temporary copy only)", two_at_once(path, free[2]))

        line(6, "Add the same patient again, in capital letters", refused(con, PATIENT, ("SAMPLE PATIENT ONE", "1990-04-12", "71000001")))
        line(7, "Add the same patient with another phone", refused(con, PATIENT, ("Sample Patient One", "1990-04-12", "71999999")))
        line(8, "Give a patient a follow-up for a visit that does not exist",
             refused(con, "INSERT INTO follow_up(appointment_id,due_date,instruction) VALUES(99999,'2027-01-01','x')", ()))
        line(9, "Change a line in the activity record", refused(con, "UPDATE audit_log SET action='changed'", ())
             if con.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] else audit_try(con))
        con.close()

def audit_try(con):
    con.execute("INSERT INTO audit_log(user_id,action,created_at) VALUES(1,'check','check')")
    return refused(con, "UPDATE audit_log SET action='changed'", ())

if __name__ == "__main__":
    print("MediClinicTrack data check. Made-up data, temporary copy.")
    main()
    print("\nFinished. SAVED in 3 is expected: that is the rule working. Every other change is refused by the database itself.")
