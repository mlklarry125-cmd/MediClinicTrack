# Browser checks

These drive Google Chrome through Playwright against a running copy of the system.

    pip install playwright
    npm install axe-core          # inside this folder, for scan3.py and zoom.py
    python app.py --reset --demo  # in another window

| Script | What it checks |
|---|---|
| `roles_open.py http://127.0.0.1:5000` | Every role signs in and every tab opens |
| `demo_walk.py http://127.0.0.1:5000` | The 25-step leader demonstration |
| `scan3.py` | WCAG 2.2 A and AA rules on 69 screen states (axe-core) |
| `keyboard_only.py http://127.0.0.1:5000` | Signs in, books and takes a token with the keyboard only |
| `phone_walk.py` | A new patient and reception on a 390 px phone, with a picture of each step |
| `task_effort.py` | Counts clicks and keys for five tasks and predicts the time (keystroke-level model) |
| `in_view.py http://127.0.0.1:5000` | No panel covers a clinic name on the map, and Call 997 stays in view on a phone |
| `zoom.py` | 200% zoom, text spacing and visible focus on 17 screens |

They expect Chrome at `/usr/bin/google-chrome`; change `executable_path` for your computer.
