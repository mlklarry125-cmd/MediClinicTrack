-- MediClinicTrack database (SQLite, third normal form)
CREATE TABLE user (
  user_id       INTEGER PRIMARY KEY,
  username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password_hash TEXT NOT NULL,
  role          TEXT NOT NULL CHECK (role IN ('patient','reception','clinician','manager','admin')),
  active        INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  failed_logins INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE clinic (
  clinic_id INTEGER PRIMARY KEY,
  name      TEXT NOT NULL UNIQUE,
  area      TEXT NOT NULL
);
CREATE TABLE patient (
  patient_id    INTEGER PRIMARY KEY,
  user_id       INTEGER UNIQUE REFERENCES user,          -- NULL for walk-in patients with no login
  full_name     TEXT NOT NULL COLLATE NOCASE,
  date_of_birth TEXT NOT NULL,
  phone         TEXT NOT NULL,
  UNIQUE (full_name, date_of_birth, phone)                -- blocks duplicate patient records
);
CREATE TABLE clinician (
  clinician_id INTEGER PRIMARY KEY,
  user_id      INTEGER NOT NULL UNIQUE REFERENCES user,
  clinic_id    INTEGER NOT NULL REFERENCES clinic,
  full_name    TEXT NOT NULL,
  profession   TEXT NOT NULL
);
CREATE TABLE appointment_type (
  type_id        INTEGER PRIMARY KEY,
  name           TEXT NOT NULL UNIQUE,
  needs_approval INTEGER NOT NULL DEFAULT 0 CHECK (needs_approval IN (0,1))
);
CREATE TABLE slot (                                       -- the clinic schedule
  slot_id      INTEGER PRIMARY KEY,
  clinician_id INTEGER NOT NULL REFERENCES clinician,
  starts_at    TEXT NOT NULL,
  UNIQUE (clinician_id, starts_at)
);
CREATE TABLE appointment (
  appointment_id INTEGER PRIMARY KEY,
  patient_id     INTEGER NOT NULL REFERENCES patient,
  slot_id        INTEGER NOT NULL REFERENCES slot,
  type_id        INTEGER NOT NULL REFERENCES appointment_type,
  status         TEXT NOT NULL CHECK (status IN ('Pending','Confirmed','Arrived','Seen','Missed','Cancelled')),
  booked_by      INTEGER NOT NULL REFERENCES user,
  created_at     TEXT NOT NULL
);
-- The rule that makes double booking impossible: one live appointment per slot.
-- A cancelled appointment releases the slot, so it can be booked again.
CREATE UNIQUE INDEX one_live_booking_per_slot ON appointment(slot_id) WHERE status <> 'Cancelled';
CREATE INDEX appointment_by_patient ON appointment(patient_id);
CREATE TABLE follow_up (
  follow_up_id   INTEGER PRIMARY KEY,
  appointment_id INTEGER NOT NULL UNIQUE REFERENCES appointment,
  due_date       TEXT NOT NULL,
  instruction    TEXT NOT NULL,                           -- seen by the clinician and the patient only
  status         TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open','Done'))
);
CREATE TABLE notification (
  notification_id INTEGER PRIMARY KEY,
  patient_id      INTEGER NOT NULL REFERENCES patient,
  message         TEXT NOT NULL,
  created_at      TEXT NOT NULL
);
CREATE TABLE audit_log (
  audit_id   INTEGER PRIMARY KEY,
  user_id    INTEGER REFERENCES user,
  action     TEXT NOT NULL,                               -- codes and reference numbers only, never patient names
  created_at TEXT NOT NULL
);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log BEGIN SELECT RAISE(ABORT,'audit log is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log BEGIN SELECT RAISE(ABORT,'audit log is append-only'); END;
