"""Build the data dictionary and the ER diagram from the live schema.

    python docs/gen_db.py

Reads schema.sql into a scratch database, so what it draws is what the system really
creates. Fails if a table or column has no meaning in meanings.py.
"""
import csv, html, os, re, sqlite3, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from meanings import TABLES, COLUMNS

src = open(os.path.join(ROOT, "schema.sql")).read()
db = sqlite3.connect(":memory:")
db.executescript(src)

tables = [r[0] for r in db.execute(
    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]

# ---- the text of each column's own line, for its CHECK and DEFAULT ----
blocks = {m.group(1): m.group(2) for m in re.finditer(r"CREATE TABLE (\w+)\s*\((.*?)\n\);", src, re.S)}

def col_line(t, c):
    for line in blocks[t].split("\n"):
        if re.match(rf"\s*{c}\s+[A-Z]", line):
            return line.split("--")[0]
    return ""

def paren(s, start):
    """Text inside the brackets that open at s[start]."""
    depth = 0
    for i in range(start, len(s)):
        depth += s[i] == "("
        depth -= s[i] == ")"
        if depth == 0:
            return s[start + 1:i]
    return ""

def rule_of(t, c):
    line = col_line(t, c)
    i = line.find("CHECK")
    rule = paren(line, line.find("(", i)) if i >= 0 else ""
    # table-level CHECKs that mention this column
    for m in re.finditer(r"^\s*CHECK\s*\(", blocks[t], re.M):
        r = paren(blocks[t], m.end() - 1)
        if re.search(rf"\b{c}\b", r):
            rule = (rule + "; " if rule else "") + r
    return " ".join(rule.split())

def default_of(t, c):
    m = re.search(r"DEFAULT\s+('[^']*'|\S+)", col_line(t, c))
    return m.group(1).rstrip(",") if m else ""

# unique sets: table UNIQUE(...) clauses, column UNIQUE, and unique indexes
def uniques(t):
    sets = []
    for m in re.finditer(r"UNIQUE\s*\(([^)]*)\)", blocks[t]):
        sets.append(tuple(x.strip() for x in m.group(1).split(",")))
    for _seq, name, unique, *_ in db.execute(f"PRAGMA index_list({t})"):
        if unique and not name.startswith("sqlite_autoindex"):
            cols = tuple(r[2] for r in db.execute(f"PRAGMA index_info({name})"))
            sql = db.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0] or ""
            where = sql.split(" WHERE ", 1)[1] if " WHERE " in sql else ""
            sets.append(cols + ((f"where {where}",) if where else ()))
    for line in blocks[t].split("\n"):
        m = re.match(r"\s*(\w+)\s+[A-Z].*\bUNIQUE\b", line.split("--")[0])
        if m and "UNIQUE (" not in line:
            sets.append((m.group(1),))
    return sets

missing = [t for t in tables if t not in TABLES]
missing += [f"{t}.{c[1]}" for t in tables for c in db.execute(f"PRAGMA table_info({t})")
            if c[1] not in COLUMNS.get(t, {})]
if missing:
    sys.exit("No meaning written for: " + ", ".join(missing))

rows, fks_all = [], []
for t in tables:
    info = list(db.execute(f"PRAGMA table_info({t})"))
    fks = {r[3]: (r[2], r[4]) for r in db.execute(f"PRAGMA foreign_key_list({t})")}
    pk = [c[1] for c in sorted(info, key=lambda c: c[5]) if c[5]]
    us = uniques(t)
    for cid, c, typ, notnull, dflt, pkpos in info:
        key = []
        if pkpos:
            key.append("PK" if len(pk) == 1 else f"PK ({', '.join(pk)})")
        if c in fks:
            key.append(f"FK to {fks[c][0]}")
        for u in us:
            if c in u and not (pkpos and len(pk) == 1):
                others = [x for x in u if x != c and not x.startswith("where ")]
                cond = [x[6:] for x in u if x.startswith("where ")]
                key.append("Unique" + (f" with {', '.join(others)}" if others else "")
                           + (f" while {cond[0]}" if cond else ""))
        rows.append(dict(table=t, column=c, type=typ or "TEXT", key="; ".join(key),
                         required="Yes" if notnull or pkpos else "No",
                         default=default_of(t, c), rule=rule_of(t, c), meaning=COLUMNS[t][c]))
    for c, (parent, _) in fks.items():
        col = next(x for x in info if x[1] == c)
        one_to_one = (col[5] and len(pk) == 1) or any(u == (c,) for u in us)
        fks_all.append((t, c, parent, bool(col[3] or col[5]), one_to_one))

out = os.path.join(HERE, "out")
os.makedirs(out, exist_ok=True)
with open(os.path.join(out, "data_dictionary.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0]))
    w.writeheader(); w.writerows(rows)

# ---- ER diagram: crow's foot notation, grouped by area ----
GROUPS = [
    ("Accounts and audit", ["user", "audit_log"]),
    ("People", ["patient", "clinician", "register"]),
    ("Booking", ["appointment_type", "slot", "appointment", "reminder", "follow_up", "notification"]),
    ("The live visit", ["queue_entry", "visit_step", "vitals", "prescription"]),
    ("Clinic network", ["clinic", "room", "service_point", "ambulance", "service", "clinic_service",
                        "service_watch", "medicine", "medicine_stock"]),
]
assert sorted(sum((g[1] for g in GROUPS), [])) == sorted(tables), "every table must be in a group"
fkcols = {(t, c) for t, c, *_ in fks_all}

def node(t):
    info = list(db.execute(f"PRAGMA table_info({t})"))
    r = [f'<TR><TD BGCOLOR="#0b6b66" ALIGN="LEFT" COLSPAN="2"><FONT COLOR="white"><B>{t}</B></FONT></TD></TR>']
    for cid, c, typ, nn, dflt, pk in info:
        mark = "PK" if pk else ("FK" if (t, c) in fkcols else "")
        if pk and (t, c) in fkcols:
            mark = "PK FK"
        name = f"<U>{c}</U>" if pk else c
        mark = mark or "&#160;"
        r.append(f'<TR><TD ALIGN="LEFT"><FONT COLOR="#0b6b66" POINT-SIZE="9">{mark}</FONT></TD>'
                 f'<TD ALIGN="LEFT">{name} <FONT COLOR="#6b7c79" POINT-SIZE="9">{html.escape(typ or "TEXT")}</FONT></TD></TR>')
    return (f'  {t} [label=<<TABLE BORDER="0" CELLBORDER="1" CELLSPACING="0" CELLPADDING="3" COLOR="#9fb8b2">'
            + "".join(r) + "</TABLE>>];")

dot = ['digraph ERD {', '  graph [rankdir=LR, splines=true, nodesep=0.35, ranksep=1.1, fontname="DejaVu Sans", '
       'fontsize=16, labelloc=t, label="MediClinicTrack database: 24 tables, generated from schema.sql"];',
       '  node [shape=plain, fontname="DejaVu Sans", fontsize=10];',
       '  edge [dir=both, color="#4e625e", penwidth=0.9, arrowsize=0.8];']
for i, (label, ts) in enumerate(GROUPS):
    dot.append(f'  subgraph cluster_{i} {{ label="{label}"; style=rounded; color="#cfe0db"; fontsize=13;')
    dot += [node(t) for t in ts]
    dot.append("  }")
for child, c, parent, required, one in fks_all:
    tail = "teetee" if required else "teeodot"          # at the parent: exactly one, or zero or one
    head = "teeodot" if one else "crowodot"             # at the child: zero or one, or zero or many
    dot.append(f'  {parent} -> {child} [arrowtail={tail}, arrowhead={head}, tooltip="{child}.{c}"];')
dot.append("}")
open(os.path.join(out, "erd.dot"), "w").write("\n".join(dot))
for fmt in ("svg", "png"):
    subprocess.run(["dot", f"-T{fmt}", "-Gdpi=170" if fmt == "png" else "-Gdpi=72",
                    os.path.join(out, "erd.dot"), "-o", os.path.join(out, f"erd.{fmt}")], check=True)

print(f"{len(tables)} tables, {len(rows)} columns, {len(fks_all)} relationships")
print("wrote", ", ".join(sorted(os.listdir(out))))
