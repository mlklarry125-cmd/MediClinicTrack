-- MediClinicTrack database (SQLite, third normal form)
CREATE TABLE user (
  user_id       INTEGER PRIMARY KEY,
  username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password_hash TEXT NOT NULL,
  role          TEXT NOT NULL CHECK (role IN ('patient','reception','clinician','pharmacy','manager','admin')),
  active        INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  failed_logins INTEGER NOT NULL DEFAULT 0,
  session_no    INTEGER NOT NULL DEFAULT 0,               -- goes up at sign-out, which ends every open session
  google_sub    TEXT,                                     -- Google's permanent account number; patients only
  reset_hash    TEXT,                                     -- a one-time password code, hashed like a password
  reset_until   TEXT,                                     -- when that code stops working
  clinic_id     INTEGER REFERENCES clinic,                -- staff tied to one clinic; NULL means the whole network
  CHECK ((reset_hash IS NULL) = (reset_until IS NULL))
);
CREATE UNIQUE INDEX one_account_per_google ON user(google_sub);
CREATE TABLE clinic (
  clinic_id INTEGER PRIMARY KEY,
  name      TEXT NOT NULL UNIQUE,
  area      TEXT NOT NULL,
  sector    TEXT NOT NULL CHECK (sector IN ('government','private')),
  lat       REAL NOT NULL,
  lon       REAL NOT NULL,
  traffic   TEXT NOT NULL DEFAULT 'light' CHECK (traffic IN ('light','busy','heavy')),  -- on the road to the clinic
  seats      INTEGER NOT NULL DEFAULT 12 CHECK (seats > 0),
  distancing INTEGER NOT NULL DEFAULT 0 CHECK (distancing IN (0,1)),       -- when 1, every second seat stays empty
  whatsapp   TEXT NOT NULL DEFAULT ''                                      -- clinic WhatsApp number, digits only, no +. Empty means not given yet
);
CREATE TABLE service (                                    -- what a patient may need
  service_id INTEGER PRIMARY KEY,
  name       TEXT NOT NULL UNIQUE
);
CREATE TABLE clinic_service (                             -- which clinic can help, and how we know
  clinic_id  INTEGER NOT NULL REFERENCES clinic,
  service_id INTEGER NOT NULL REFERENCES service,
  basis      TEXT NOT NULL CHECK (basis IN ('reported','usual')),
  reason     TEXT NOT NULL,
  PRIMARY KEY (clinic_id, service_id)
);
CREATE TABLE room (
  room_id   INTEGER PRIMARY KEY,
  clinic_id INTEGER NOT NULL REFERENCES clinic,
  name      TEXT NOT NULL,
  kind      TEXT NOT NULL CHECK (kind IN ('waiting','consulting','treatment','pharmacy','laboratory','child','ward')),
  state     TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open','in use','closed')),
  UNIQUE (clinic_id, name),
  UNIQUE (room_id, clinic_id)                             -- lets clinician point at a room and its clinic together
);
CREATE TABLE patient (
  patient_id    INTEGER PRIMARY KEY,
  user_id       INTEGER UNIQUE REFERENCES user,          -- NULL for walk-in patients with no login
  full_name     TEXT NOT NULL COLLATE NOCASE,
  date_of_birth TEXT NOT NULL CHECK (date_of_birth IS date(date_of_birth) AND date_of_birth >= '1900-01-01'),
  phone         TEXT NOT NULL CHECK (length(phone) BETWEEN 7 AND 8 AND phone NOT GLOB '*[^0-9]*'),
  UNIQUE (full_name, date_of_birth)                       -- one person, one record: a new phone number is not a new person
);
CREATE TABLE clinician (
  clinician_id INTEGER PRIMARY KEY,
  user_id      INTEGER UNIQUE REFERENCES user,              -- NULL until the administrator creates a login
  clinic_id    INTEGER NOT NULL REFERENCES clinic,
  room_id      INTEGER REFERENCES room,
  full_name    TEXT NOT NULL,
  profession   TEXT NOT NULL,
  FOREIGN KEY (room_id, clinic_id) REFERENCES room (room_id, clinic_id)   -- a clinician's room is always in the clinician's own clinic
);
CREATE TABLE ambulance (
  ambulance_id INTEGER PRIMARY KEY,
  callsign     TEXT NOT NULL UNIQUE,
  base_id      INTEGER NOT NULL REFERENCES clinic,
  going_to     INTEGER REFERENCES clinic,                  -- set only while on a call
  state        TEXT NOT NULL CHECK (state IN ('available','on a call','off duty')),
  CHECK (going_to IS NULL OR state = 'on a call')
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
CREATE TABLE medicine (
  medicine_id INTEGER PRIMARY KEY,
  name        TEXT NOT NULL UNIQUE
);
CREATE TABLE medicine_stock (
  clinic_id   INTEGER NOT NULL REFERENCES clinic,
  medicine_id INTEGER NOT NULL REFERENCES medicine,
  level       TEXT NOT NULL CHECK (level IN ('in stock','low','out')),
  PRIMARY KEY (clinic_id, medicine_id)
);
CREATE TABLE register (                                   -- the sign-in register: the newest row says where a clinician is
  register_id  INTEGER PRIMARY KEY,
  clinician_id INTEGER NOT NULL REFERENCES clinician,
  state        TEXT NOT NULL CHECK (state IN ('in','away','out')),
  back_at      TEXT,                                      -- expected return, only while away
  duty         TEXT NOT NULL DEFAULT 'consult' CHECK (duty IN ('vitals','consult')),   -- the queue this person serves
  signed_at    TEXT NOT NULL,
  CHECK (back_at IS NULL OR state = 'away')
);
CREATE TABLE service_point (                              -- how many desks or windows are open
  clinic_id INTEGER NOT NULL REFERENCES clinic,
  stage     TEXT NOT NULL CHECK (stage IN ('registration','pharmacy')),
  points    INTEGER NOT NULL DEFAULT 1 CHECK (points BETWEEN 1 AND 3),
  PRIMARY KEY (clinic_id, stage)
);
CREATE TABLE queue_entry (                                -- one visit, from token to medicine
  queue_id   INTEGER PRIMARY KEY,
  clinic_id  INTEGER NOT NULL REFERENCES clinic,
  patient_id INTEGER REFERENCES patient,                  -- NULL for a walk-in not yet registered
  appointment_id INTEGER REFERENCES appointment,          -- set when the visit began as a booking
  stage      TEXT NOT NULL DEFAULT 'registration' CHECK (stage IN ('registration','vitals','consult','pharmacy')),
  served_by  INTEGER REFERENCES clinician,
  ticket     INTEGER NOT NULL,                            -- shown as a token such as M1-06
  seat       INTEGER,                                     -- NULL when no seat is free: wait at home or outside
  priority   TEXT NOT NULL DEFAULT 'routine' CHECK (priority IN ('routine','check','urgent')),  -- 'check' = patient says urgent, nurse decides
  place      TEXT NOT NULL CHECK (place IN ('home','here')),
  status     TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting','called','done','left')),
  joined_at  TEXT NOT NULL,
  called_at  TEXT,
  note       TEXT CHECK (note IS NULL OR length(note) <= 120),   -- practical only, from reception: never clinical
  UNIQUE (clinic_id, joined_at, ticket)
);
CREATE TABLE visit_step (                                 -- when each stage began and ended, to find the slow ones
  queue_id    INTEGER NOT NULL REFERENCES queue_entry,
  stage       TEXT NOT NULL CHECK (stage IN ('registration','vitals','consult','pharmacy')),
  entered_at  TEXT NOT NULL,
  called_at   TEXT,
  finished_at TEXT,
  PRIMARY KEY (queue_id, stage)
);
CREATE TABLE vitals (                                     -- seen by clinicians only
  queue_id    INTEGER PRIMARY KEY REFERENCES queue_entry,
  temperature REAL NOT NULL CHECK (temperature BETWEEN 30 AND 45),
  systolic    REAL NOT NULL CHECK (systolic BETWEEN 50 AND 260),
  diastolic   REAL NOT NULL CHECK (diastolic BETWEEN 30 AND 160),
  pulse       REAL NOT NULL CHECK (pulse BETWEEN 25 AND 230),
  taken_by    INTEGER NOT NULL REFERENCES clinician
);
CREATE TABLE prescription (                               -- seen by the patient, clinicians and the pharmacy
  prescription_id INTEGER PRIMARY KEY,
  queue_id     INTEGER NOT NULL REFERENCES queue_entry,
  medicine_id  INTEGER NOT NULL REFERENCES medicine,
  directions   TEXT NOT NULL,
  repeats_left INTEGER NOT NULL DEFAULT 0 CHECK (repeats_left BETWEEN 0 AND 5),
  status       TEXT NOT NULL DEFAULT 'sent' CHECK (status IN ('sent','ready','collected'))
);
CREATE UNIQUE INDEX one_person_per_seat ON queue_entry(clinic_id, seat) WHERE status = 'waiting' AND seat IS NOT NULL;
CREATE UNIQUE INDEX one_line_per_person ON queue_entry(patient_id) WHERE status IN ('waiting','called') AND patient_id IS NOT NULL;
CREATE TABLE follow_up (
  follow_up_id   INTEGER PRIMARY KEY,
  appointment_id INTEGER NOT NULL UNIQUE REFERENCES appointment,
  due_date       TEXT NOT NULL CHECK (due_date IS date(due_date)),
  instruction    TEXT NOT NULL,                           -- seen by the clinician and the patient only
  status         TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open','Done')),
  contacted_at   TEXT,                                    -- when reception last chased an overdue follow-up
  contacted_by   INTEGER REFERENCES user
);

CREATE TABLE reminder (                                   -- one reminder per visit, so nobody is told twice
  appointment_id INTEGER PRIMARY KEY REFERENCES appointment,
  sent_at        TEXT NOT NULL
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
CREATE TRIGGER no_future_birth BEFORE INSERT ON patient WHEN NEW.date_of_birth > date('now','+1 day') BEGIN SELECT RAISE(ABORT,'date of birth is in the future'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log BEGIN SELECT RAISE(ABORT,'audit log is append-only'); END;

CREATE TABLE service_watch (                              -- a patient asks to be told when a clinic can help with something
  watch_id    INTEGER PRIMARY KEY,
  patient_id  INTEGER NOT NULL REFERENCES patient,
  clinic_id   INTEGER NOT NULL REFERENCES clinic,
  service_id  INTEGER NOT NULL REFERENCES service,
  created_at  TEXT NOT NULL,
  notified_at TEXT,                                       -- NULL until we told them
  UNIQUE (patient_id, clinic_id, service_id)
);
