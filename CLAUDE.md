# MediClinicTrack: notes for Claude

A student project: a Flask + SQLite appointment and follow-up system for community clinics.
All data is made up. Never add real names, phone numbers or health details.

Two people work on this repo, each with their own Claude account. Read
[CONTRIBUTING.md](CONTRIBUTING.md) before changing anything; it is the source of truth.
The points below are the ones most often needed.

## Run and test

```
cd booking-system
pip install -r requirements.txt
python app.py --reset --demo     # http://localhost:5000, every demo password is Clinic-demo-1
python tests.py                  # must end with OK
```

## Rules for every change

- Work on a branch with a short hyphenated name, never on `main`. Open a pull request; never merge your own.
- One change per branch. Keep `python tests.py` at OK.
- If behaviour changes, add a test to `tests.py` with the next number (T66, T67 ...) and add its story to the `STORY` table in `docs/gen_evidence.py`.
- If you change `site/` or a rule in `app.py`: mirror rule changes in `tools/demo-api.js`, then run `python build_live.py`. Never edit `live/` by hand.
- Database changes: update `schema.sql`, add an `ALTER TABLE` to `upgrade()` in `app.py`, describe the column in `docs/meanings.py`, then run `python docs/gen_db.py` and `python data_check.py`.
- Never remove the `audit_log` append-only triggers or the unique index that stops double booking (tests T03, T19, T55).
- Never commit `*.db`, `secret.key`, `google_client_id.txt`, `.env` or `.venv/`.

## Code notes

- In `app.py`, use `db()` for a connection: it is closed when the request or app context ends.
  `connect()` opens a raw connection that the caller must close. In tests, an unclosed connection
  stops Windows deleting the temporary database.
- Screen text is plain English. Emergency messages always say "call 997" first.
