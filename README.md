# MediClinicTrack

A web-based appointment and follow-up system for community clinics. This is a student project: all patients, staff and bookings are made up. Do not enter real patient details.

## What is here

| Folder | Contents | Status |
|---|---|---|
| `booking-system/` | Website, booking system, SQLite database and tests | Submitted prototype |
| `supabase/` | PostgreSQL security policies and audit triggers | Alternative backend, not connected to the prototype |
| `docs/` | Notes on the Supabase backend | Reference |

## Run the prototype

You need Python 3.11 or later.

```
cd booking-system
pip install -r requirements.txt
python app.py --reset --demo
```

Open http://127.0.0.1:5000. Sign-in details and a demonstration script are in [booking-system/README.md](booking-system/README.md).

## Test it

```
cd booking-system
python tests.py
```

The 65 tests cover booking rules, role access and security, including 20 people booking one time at once.

## Why two backends

The prototype uses SQLite because it needs no setup, runs offline and enforces the booking rule in the database. SQLite allows one writer at a time, so PostgreSQL through Supabase is a possible next step for several clinics. See [docs/SUPABASE_BACKEND.md](docs/SUPABASE_BACKEND.md).

## Working on the code

Team members: read [CONTRIBUTING.md](CONTRIBUTING.md) for how to set up, make a change and send it for review.
