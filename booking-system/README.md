# MediClinicTrack

A clinic website, plus an appointment and follow-up system backed by a database. All patients and staff in it are made up. Do not enter real patient details.

## Start it

You need Python 3.9 or later.

1. Open a terminal in this folder.
2. Run `pip install flask` (first time only).
3. Run `python app.py --reset --demo`
4. Open http://127.0.0.1:5000 in your browser.

Next time, run `python app.py --demo` and everything you saved is still there. `--reset` clears the data and loads fresh samples. `--demo` starts the clock at 07:45, so you can show a full clinic day at any hour. Run `--reset` on the morning of your presentation, because the sample appointments are dated from the day you load them.

## Sign in

The password for every account is `Clinic-demo-1`. Usernames: `patient`, `patient2`, `reception`, `clinician`, `clinician2`, `manager`, `admin`.

## Demonstrate one full journey

Use two browser windows, one of them private, so two people can be signed in at once.

1. **patient**: book a General consultation with Dr Sample A today at 11:00.
2. **patient2** (private window): 11:00 is now crossed out.
3. **reception**: check the patient in. Mark yesterday's unresolved visit as missed.
4. **clinician**: finish the visit and set a follow-up.
5. **patient**: the follow-up is on the page, ready to book.
6. **manager**: the totals have changed, and no patient names are shown.
7. **admin**: every step is in the activity record.

Stop the server, start it again without `--reset`, and show that the booking is still there.

## Run the tests

`python tests.py` runs 22 tests on a temporary database.

## Files

| File | What it does |
|---|---|
| `schema.sql` | Tables, keys and the rule that stops double booking |
| `app.py` | Server: sign-in, role checks, booking rules, sample data |
| `site/index.html` | Public website with the 3D clinic finder |
| `site/app.html` | Booking system screens for all five roles |
| `tests.py` | Automated tests |

## Before any real use

This is a prototype. A live system would also need HTTPS, a production server, encrypted backups, password reset, SMS reminders and a data protection review.
