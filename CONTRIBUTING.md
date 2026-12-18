# Working on MediClinicTrack

This guide is for a team member who has just been added to the repository and wants to change the code. Follow sections 1 to 4 once. After that, section 5 is the routine for every change.

All data in the system is made up. Never put a real patient's details anywhere in this project.

## 1. Before you start

You need:

- **A GitHub account**, added as a collaborator. The owner adds you under **Settings → Collaborators → Add people**. GitHub then emails you an invitation: open it and press **Accept**. You cannot push until you accept.
- **Git**: https://git-scm.com/downloads. Check it works by typing `git --version` in a terminal.
- **Python 3.11 or newer**: https://www.python.org/downloads/. On Windows, tick **Add python.exe to PATH** during setup. Check with `python --version`.
- **A terminal.** On Windows use *Git Bash* (installed with Git) or *PowerShell*; on a Mac use *Terminal*.

## 2. Download the project and sign Git in

Introduce yourself to Git once, using the email address on your GitHub account:

```bash
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

Download the repository:

```bash
git clone https://github.com/mlklarry125-cmd/MediClinicTrack.git
cd MediClinicTrack
```

GitHub no longer accepts your account password when you push. Use one of these instead:

- **Easiest:** install GitHub CLI (https://cli.github.com), then run `gh auth login` and follow the prompts. Git then pushes without asking again.
- **Or:** create a token at **GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens**. Give it access to this repository, with *Contents: Read and write* and *Pull requests: Read and write*. When Git asks for a password, paste the token. Treat it like a password and never commit it.
- **Or:** use GitHub Desktop (https://desktop.github.com), which signs you in through the browser.

## 3. What is in the repository

| Folder or file | What it is | Edit it? |
|---|---|---|
| `booking-system/` | The real system: Flask server, database and screens | Yes, this is where you work |
| `booking-system/app.py` | Server: sign-in, role checks, booking rules, sample data | Yes |
| `booking-system/schema.sql` | Database tables and the rules the database enforces | Yes, carefully (section 6) |
| `booking-system/site/` | The screens: `index.html` public site, `app.html` the six roles | Yes |
| `booking-system/tests.py` | 79 automated tests | Yes: add a test for each change |
| `booking-system/tools/demo-api.js` | Stand-in for the server, used by the online demo | Yes, when you change a rule in `app.py` |
| `booking-system/build_live.py` | Builds the online demo into `live/` | Run it; rarely edit it |
| `booking-system/docs/` | Scripts that generate the ER diagram, data dictionary and test log | Run them after database or test changes |
| `booking-system/t/` | Browser checks: every role opens, accessibility, the demo walk | Run them before a big merge |
| `live/` | The online demo that GitHub Pages serves | **Never edit by hand.** Always rebuild it |
| `render.yaml`, `booking-system/Procfile` | Settings for putting the real server online | Only if you are changing hosting |

## 4. Run it on your computer

```bash
cd booking-system
python -m venv .venv
```

Activate the environment. You need to do this each time you open a new terminal:

- Windows PowerShell: `.venv\Scripts\Activate.ps1`
- Windows Git Bash: `source .venv/Scripts/activate`
- Mac or Linux: `source .venv/bin/activate`

Then install and start:

```bash
pip install -r requirements.txt
python app.py --reset --demo
```

Open http://localhost:5000. Every demo account uses the password `Clinic-demo-1`: `patient`, `patient2`, `reception`, `clinician`, `clinician2`, `pharmacy`, `manager` and `admin`. Press **Ctrl+C** in the terminal to stop the server.

- `--reset` starts again from fresh sample data. Leave it off to keep what you saved.
- `--demo` sets the clock to 07:45 so the sample day looks the same each time.
- On Windows you can instead double-click `start-fresh.bat` (fresh data) or `start-again.bat` (keep data).

Check everything works before you change anything:

```bash
python tests.py
```

It should end with `OK` after about 30 seconds. If it doesn't, tell the team before you start; don't build on a broken copy.

## 5. Every change, step by step

Work on your own branch, never straight on `main`. The owner reviews your work before it joins `main`, so a mistake never reaches the version the group submits.

**Step 1. Get the newest version.**

```bash
git checkout main
git pull
```

**Step 2. Make a branch named after the change.**

```bash
git checkout -b fix-booking-message
```

Use short names with hyphens, such as `add-password-reset` or `reception-search-wording`.

**Step 3. Make your change,** then check it in the browser with `python app.py --reset --demo`.

**Step 4. Test it.**

```bash
python tests.py
```

If you changed what the system does, add a test to `tests.py` that would fail without your change. Copy the pattern of the test above it and give it the next number (T66, T67 and so on). Add the story it checks to the `STORY` table in `docs/gen_evidence.py`.

**Step 5. If you changed anything in `site/` or a rule in `app.py`, rebuild the online demo.**

```bash
python build_live.py
```

This rewrites the `live/` folder. If you changed a rule in `app.py`, such as who may do something or what is refused, make the same change in `tools/demo-api.js` first. Otherwise the online demo will behave differently from the real system.

**Step 6. Look at what you are about to save.**

```bash
git status
git diff
```

Make sure no database, key or password file appears in the list (section 7).

**Step 7. Save the change with a message that says what it does.**

```bash
git add -A
git commit -m "Show the clinic's phone number when online cancelling has closed"
```

Write the message as what the change does, not "update" or "fix stuff". Several small commits are better than one huge one.

**Step 8. Send your branch to GitHub.**

```bash
git push -u origin fix-booking-message
```

**Step 9. Open a pull request.** Git prints a link after the push; open it, or go to the repository on GitHub and press **Compare & pull request**. In the description, write:

- what you changed and why;
- which user story it belongs to (for example US33);
- the test that proves it (for example T66);
- a screenshot if a screen changed.

The owner reviews it and either merges it or asks for changes. To change it, edit on the same branch and repeat steps 4 to 8: the pull request updates itself.

**Step 10. After it is merged, tidy up.**

```bash
git checkout main
git pull
git branch -d fix-booking-message
```

## 6. Changing the database

`schema.sql` creates a fresh database. Existing databases are changed by the `upgrade()` function in `app.py`. If you add a column:

1. Add it to `schema.sql`.
2. Add an `ALTER TABLE ... ADD COLUMN` line to `upgrade()`, so older databases get it too.
3. Write its meaning in `docs/meanings.py`. The generator refuses to run until every column has one.
4. Regenerate the ER diagram and data dictionary (this needs Graphviz: https://graphviz.org/download/):

```bash
python docs/gen_db.py
```

5. Run `python tests.py` and `python data_check.py`.

Never remove the triggers that stop the activity record (`audit_log`) being changed, or the unique index that stops double booking. Tests T03, T19 and T55 check them.

## 7. Never commit these

The `.gitignore` file already blocks them, but check `git status` before every commit:

| File | Why |
|---|---|
| `*.db`, `*.db-wal`, `*.db-shm` | Databases. Each computer makes its own |
| `secret.key` | Signs everyone's sign-in sessions. Anyone holding it could pose as any user |
| `google_client_id.txt` | The group's Google sign-in setting |
| `.env`, `.venv/` | Local settings and your Python environment |

If you commit one of these by mistake, **tell the owner at once**. Deleting it in a later commit is not enough, because it stays in the history. A leaked `secret.key` must be deleted from every computer so a new one is made.

## 8. When something goes wrong

| Problem | What to do |
|---|---|
| `Permission denied` or `403` when pushing | You have not accepted the invitation, or you typed your password instead of a token (section 2) |
| `rejected ... (fetch first)` when pushing | Someone pushed first. Run `git pull`, fix any conflict, test, then push again |
| `CONFLICT` after `git pull` | Open the file and look for `<<<<<<<` and `>>>>>>>`. Keep the right lines, delete the markers, then `git add` the file and `git commit` |
| `ModuleNotFoundError: flask` | The environment is not active, or not installed. Activate it (section 4) and run `pip install -r requirements.txt` |
| `Address already in use` | The server is already running in another terminal. Stop it with Ctrl+C |
| A test fails that you did not touch | Run `git checkout main` and `git pull`, then test again. If it still fails, report it rather than changing the test to pass |
| `build_live: ... is no longer in app.html` | A line the build script adjusts has changed. Update the matching line in `build_live.py` |
| You want to throw away all your unsaved changes | `git checkout -- .` (it cannot be undone) |

## 9. Ground rules for the group

- One change per branch, one branch per pull request.
- Every pull request keeps `python tests.py` at `OK`.
- Do not merge your own pull request; another member or the owner reviews it.
- Write messages and screen text in plain English. Emergencies always say "call 997" first.
- Use made-up data only, and never real names, phone numbers or health details.
- If your change answers a story, a test or a decision in the report, say which in the pull request, so the documentation can be kept true.
