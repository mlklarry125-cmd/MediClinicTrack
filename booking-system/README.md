# MediClinicTrack

A clinic website, plus an appointment and follow-up system backed by a database. All patients and staff in it are made up. Do not enter real patient details.

## Start it

You need Python 3.9 or later.

1. Open a terminal in this folder.
2. Run `pip install -r requirements.txt` (first time only).
3. Run `python app.py --reset --demo`
4. Open http://localhost:5000 in your browser.

Next time, run `python app.py --demo` and everything you saved is still there. `--reset` clears the data and loads fresh samples. `--demo` starts the clock at 07:45, so you can show a full clinic day at any hour. Run `--reset` on the morning of your presentation, because the sample appointments are dated from the day you load them.

## Sign in

The password for every account is `Clinic-demo-1`. Usernames: `patient`, `patient2`, `reception`, `clinician`, `clinician2`, `pharmacy`, `manager`, `admin`.

The login page is http://localhost:5000/app, or **Sign in** on the website. Choose the patient photo or the staff photo and the form opens between them. Each stakeholder also has a direct link: `/app#patient`, `/app#reception`, `/app#clinician`, `/app#pharmacy`, `/app#manager` and `/app#admin`. An account works only on its own page. **Use the demo account** fills in the details for you.

## Demonstrate one full journey

Use two browser windows, one of them private, so two people can be signed in at once.

**The visit, from token to medicine**

1. **patient**: under **Get a token**, choose **Choose a different clinic**, then Mafitlhakgosi Clinic, and take a token. The page shows all four steps, who is ahead and when you should finish.
2. **patient**: choose **Show me inside the clinic** and walk to reception. Your figure stands in the line under a **YOU** sign.
3. **clinician2** (the nurse): call the token and save the vital signs.
4. **clinician** (the doctor): call the token, add a medicine and finish.
5. **pharmacy**: mark it ready, then collected. The patient's page follows every step.
6. **manager**: **Where the time goes** shows the average time at each step and the longest wait now.

**A booked visit**

1. **patient**: book a General consultation with Dr Sample A today at 11:00.
2. **patient2** (private window): 11:00 is now crossed out.
3. **reception**: check the patient in. Mark yesterday's unresolved visit as missed.
4. **clinician**: finish the visit and set a follow-up.
5. **patient**: the follow-up is on the page, ready to book.
6. **manager**: the totals have changed, and no patient names are shown.
7. **admin**: every step is in the activity record.

Stop the server, start it again without `--reset`, and show that the booking is still there.

## What the live view shows

Inside each of the 15 clinics the walk-through passes reception, two consulting rooms, treatment, pharmacy, laboratory, child health and the ward. The panel beside it shows:

| Tab | What it answers |
|---|---|
| Right now | The four queues, how long a whole visit takes, your own place if you hold a token here, ways to save time, and which doctors and nurses are in |
| Rooms | Which rooms are open, in use or closed |
| Book | The next free times. Sign in on the spot to take one. |
| Medicine | What is in stock, low or out |
| Find help | Which clinics can help with a need, and how we know |
| Ambulance | The nearest free ambulance, with minutes based on distance and traffic |

**One token, four queues.** A visit goes registration, vital signs, consultation, pharmacy. One digital token, such as M1-06, follows the patient through all four. One person can hold one token. Urgent patients go first at every step, but only after staff confirm it. With distancing on, every second seat stays empty.

**How the system shortens a visit**

| Wait | What removes or cuts it |
|---|---|
| Registration | Patients who register at home skip this queue |
| Choosing a busy clinic | **Get a token** lists the fastest clinics, and each clinic points to a quicker one |
| Consultation | Reception and the manager see the longest queue. A clinician can switch between vital signs and consultations |
| Pharmacy | The prescription arrives when the consultation ends, so packing starts before the patient does |
| Repeat medicine | The patient skips the doctor and goes straight to the pharmacy |
| Waiting room | Patients wait at home and are told when to leave |

Each queue has its own staff. Reception registers patients, clinicians take vital signs and prescribe, and the pharmacy dispenses and updates stock. Reception and managers cannot see vital signs or prescriptions.

**The guide** answers in English and Setswana. It follows fixed rules, gives no medical advice and sends emergencies to 997. A fluent Setswana speaker should check the wording before anyone relies on it.

**Practice data.** Clinic names, addresses, hours and services come from the sources on the website. Lines, staff, rooms, medicine, traffic and ambulances are made up. Waits assume 5 minutes for registration, 5 for vital signs, 12 for a consultation and 6 for the pharmacy. The group should replace these with times measured at a real clinic. Ambulance times use straight-line distance x 1.3.

## The group's sprint board

Open **Sprint board** on the website, or http://localhost:5000/sprints. It holds the group's seven-sprint plan, with an owner for every task. Anyone can read it. To update it, sign in as `admin`, choose your name, then change a task or add to the team log. A task can be marked done only when you say where the evidence is.

Progress is saved in `team.db`, apart from clinic data, so loading fresh sample data does not erase it. Each computer keeps its own copy, so let one person update the board, or copy `team.db` when you change computers.

## Day and night

The site opens in day or night colours by the time on your computer. The **Day view / Night view** button changes the map, the clinic streets and the booking system together, and your choice is remembered.

## Switch on Google sign-in

Patients can sign in with Google once you add a free client ID. Staff always use a username, so nobody can reach a staff role through Google.

1. Go to https://console.cloud.google.com and create a project called MediClinicTrack.
2. Open **Google Auth Platform** and fill in the app name and support email. Choose **External**, and add your group's Gmail addresses as test users.
3. Under **Clients**, choose **Create client**, then **Web application**.
4. Under **Authorized JavaScript origins**, add both `http://localhost` and `http://localhost:5000`.
5. Copy the client ID, which ends in `.apps.googleusercontent.com`. You do not need the client secret.
6. Save it as the only line in a file called `google_client_id.txt` next to `app.py`, then restart the system.

Open the site as http://localhost:5000. The first time, the patient adds a date of birth and phone number. The system stores Google's account number, not the email address. Google sign-in needs the internet; everything else works offline.

## Run the tests

`python tests.py` runs 79 tests on a temporary database. T64 follows one patient from booking to the overdue follow-up call.

`python docs/gen_db.py` draws the ER diagram and writes the data dictionary from `schema.sql` (needs Graphviz). It refuses to run if a column has no meaning written in `docs/meanings.py`.

`python docs/gen_evidence.py` runs every test and logs it against its story, reads the role checks into a route table, and proves the data survives a restart. Results go to `docs/out/`.

`python data_check.py` shows the main database rules working, one by one, in plain words. It also uses a temporary database.

`python security_check.py` signs in as each role, shows who can open what, and tries some attacks. It uses a temporary database too.

## Files

| File | What it does |
|---|---|
| `schema.sql` | Tables, keys and the rule that stops double booking |
| `app.py` | Server: sign-in, role checks, booking rules, sample data |
| `site/index.html` | Public website with the 3D clinic finder |
| `site/app.html` | Booking system screens for all six roles |
| `site/vendor/` | Three.js (MIT licence) and the Inter Tight font (SIL Open Font Licence), kept here so the site works offline |
| `clinics.json` | The 15 clinics, their services, and the practice data |
| `site/sprints.html`, `sprints.json` | The sprint board and the plan it shows |
| `site/guide.js` | The guide in English and Setswana |
| `tests.py` | Automated tests |
| `data_check.py` | Plain-language check of the database rules |
| `security_check.py` | Plain-language check of roles and common attacks |
| `docs/gen_db.py`, `docs/meanings.py` | ER diagram and data dictionary, generated from the schema |
| `docs/gen_evidence.py` | Test log, route table and restart proof |
| `docs/out/` | The generated evidence: `erd.svg`, `data_dictionary.csv`, `test_log.csv`, `role_matrix.csv`, `restart_proof.txt`, `screens_200pct.csv` |

## WhatsApp

Two things use WhatsApp, and neither sends a message on anybody's behalf.

**In an emergency.** A patient taps *Send my location on WhatsApp*. The browser asks
for their location, and WhatsApp opens with the message already written. They press
send themselves. The page says call 997 first, because the link does not call anyone.
The clinic's WhatsApp number starts empty; an administrator sets it.

**When a service comes back.** A patient asks once to be told when a clinic can help
with something again. The list only offers what that clinic does not currently do.
When a manager turns the service on, everyone waiting is told inside the system.
One patient may follow ten services at a time.

## How the client's problems are answered

Section 3 of the brief lists eight problems with paper diaries, spreadsheets, phone calls
and WhatsApp. Section 5 leaves nine workflows open. Every one now has a decision and a
feature; the full record, with the reason for each decision, is the Requirements
decisions document.

| Problem | What the system does | Test |
| --- | --- | --- |
| Double-booked appointments | The database refuses a second booking on one time | `data_check.py` |
| Missed appointments | A reminder 24 hours before each confirmed visit, sent once | T56 |
| Hard to see free slots | A month calendar with free times per day | accessibility scan |
| Inconsistent follow-ups | Due date and instruction on every follow-up; reception records each call | T59 |
| Duplicate patients | One name and date of birth, one record, whatever the phone number | T57 |
| Reception and clinicians talk badly | The queue hands patients on; reception adds a short practical note the clinician sees | T58 |
| Little management information | Totals, missed rate, stage times, by clinician, live panel | manager screen |
| Confidentiality | Least privilege per role, staff tied to a clinic, every change and every look recorded | T49, T52 to T55 |

Reminders are in-system only. Email and SMS need a paid gateway and the patient's consent
to that channel, so they are the next step rather than part of this release.

The reception note is practical only, at most 120 characters: an interpreter, a wheelchair,
a sleeping child. The activity record says a note changed, never what it says.

Missed visits are marked by a person, never automatically, because a late arrival is not a
missed visit. Duplicates are refused, never merged automatically, because merging on name and
birthday would let anybody who knew those two facts take over another person's record.

## The activity record

Every change an administrator makes is written to it, and so is every time a member of
staff opens a screen showing patient names. Reads are recorded once per person, per
clinic, per day, because the queue is polled every few seconds and logging every poll
would bury everything else.

An administrator can filter it by account, by date range or by any words, page through
the result 25 at a time, and download the matching entries as a CSV file. Taking that
copy is itself recorded.

The record holds codes and reference numbers only, never a patient's name. Two database
triggers refuse any UPDATE or DELETE on it, so nothing in this program and nobody using
it can change or remove an entry. That means nothing is purged on a timer either: the
record grows without end, and in exchange nobody can quietly tidy away what they did.
A retention decision would be made by the data controller, on the database, not silently
by the program.

    GET /api/audit?who=&from=&to=&text=&page=&size=     the record, filtered and paged
    GET /api/audit.csv?who=&from=&to=&text=             the same filter, as a file

Proved by tests T52 to T55.

## Known limits

Written down so nobody has to discover them in the demo.

| Limit | Why it is still there |
| --- | --- |
| Password reset needs a visit to the desk | Reception or the administrator gives a one-time code, because there is no email or SMS |
| No SMS reminders | Same reason |
| No HTTPS or encryption at rest | Needs a production server |
| Moving a visit takes two steps | Book the new time, then cancel the old one |
| Managers see all 15 clinics | By design for the demo; see the row below |
| `start-fresh.bat` untested on Windows | Nobody in the group runs Windows |

Two limits from earlier versions are now fixed:

- **Staff tied to one clinic.** An administrator can tie a reception, pharmacy or
  manager account to one clinic with `POST /api/users/<id>/clinic`. The system then
  refuses every other clinic, whatever the page asks for. The demo accounts are left
  untied so one sign-in can show all 15 clinics. Proved by test T49 and by part 3 of
  `security_check.py`.
- **The only administrator can no longer be locked out.** Five wrong passwords lock any
  account, except the last administrator who can still sign in. Locking that one would
  leave nobody able to unlock anyone. Guessing is slowed down instead, and every attempt
  is written to the audit log. Proved by test T50.

## Putting it online

The site runs two ways.

**The real system, with the database.** This is the one to show. It needs Python,
so it needs a host that runs Python; it will not run on GitHub Pages.

On your own machine:

    python app.py --reset --demo

Then open http://localhost:5000

On a host, free tier, about three minutes. `render.yaml` in this repository already
has the settings, so there is nothing to type:

1. Sign in at render.com with the GitHub account that owns this repository.
2. New > Blueprint, and choose this repository.
3. Apply. Render reads `render.yaml`, installs the three packages, builds the
   database on first start and gives you a web address.

It works because `app.py` now reads three things from the host: `PORT` for the port,
`DATA_DIR` for a folder the database can live in, and `MCT_SERVER=1` to tell it to
build the database at start-up instead of waiting for `__main__`. Locally none of
them are set, so nothing changes.

On a free tier the service sleeps when nobody uses it, so the first visit after a
quiet spell takes about thirty seconds to wake.

**The browser-only copy.** `live/` is the same pages with `demo-api.js` standing in
for `app.py`. There is no server and no database: the data lives in the browser tab
and resets when you reload. Good for a quick look on any device, and it is what is
behind the shared link. To publish it on GitHub Pages: Settings > Pages > Source:
main, folder /live.

## Before any real use

This is a prototype. A live system would also need HTTPS, a production server, encrypted
backups, SMS reminders and a data protection review.
