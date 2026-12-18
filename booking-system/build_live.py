"""Build the browser-only copy of the site into ../live (the folder GitHub Pages serves).

    python build_live.py              # writes ../live next to booking-system/
    python build_live.py --out DIR    # writes somewhere else

The browser-only copy has no server. tools/demo-api.js stands in for app.py, keeping the
practice data in the browser tab. So a change to a rule in app.py must also be made in
tools/demo-api.js, or the online demo will behave differently from the real system.
"""
import argparse, json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("--out", default=os.path.join(os.path.dirname(HERE), "live"))
out = os.path.abspath(ap.parse_args().out)


def swap(text, pairs, name):
    for a, b in pairs:
        if a not in text:
            sys.exit(f"build_live: '{a[:60]}' is no longer in {name}. Update the matching line in build_live.py.")
        text = text.replace(a, b)
    return text


def path(*p):
    return os.path.join(out, *p)


if os.path.exists(out):
    shutil.rmtree(out)
shutil.copytree(os.path.join(HERE, "site"), out)
open(path(".nojekyll"), "w").close()

# the stand-in server, with the clinics and the sprint plan written into it
api = open(os.path.join(HERE, "tools", "demo-api.js"), encoding="utf-8").read()
packed = lambda f: json.dumps(json.load(open(os.path.join(HERE, f), encoding="utf-8")), separators=(",", ":"))
api = swap(api, [("/*NET*/null", packed("clinics.json")), ("/*PLAN*/null", packed("sprints.json"))], "tools/demo-api.js")
open(path("demo-api.js"), "w", encoding="utf-8").write(api)

g = open(path("guide.js"), encoding="utf-8").read()
g = g.replace('"/app#patient"', '"app.html#patient"').replace('"/#map"', '"index.html#map"')
open(path("guide.js"), "w", encoding="utf-8").write(g)

q = open(path("sprints.html"), encoding="utf-8").read().replace('src="/img/', 'src="img/')
q = swap(q, [("url(/vendor/", "url(vendor/"), ('href="/app#admin"', 'href="app.html#admin"'), ('href="/app"', 'href="app.html"'),
             ('href="/#map"', 'href="index.html#map"'), ('href="/"', 'href="index.html"'), ('"/sprints"', '"sprints.html"'),
             ('<script src="/guide.js">', '<script src="guide.js">'),
             ("<script>\nconst $=", '<script src="demo-api.js"></script>\n<script>\nconst $=')], "sprints.html")
open(path("sprints.html"), "w", encoding="utf-8").write(q)

s = open(path("index.html"), encoding="utf-8").read()
s = s.replace('src="/img/', 'src="img/').replace('href="/app', 'href="app.html').replace('location.href="/app', 'location.href="app.html')
i = s.index("<style>")
s = s[:i] + '<script src="demo-api.js"></script>\n' + s[i:]
s = s.replace('href="/sprints"', 'href="sprints.html"').replace('href="/user"', 'href="app.html"')
open(path("index.html"), "w", encoding="utf-8").write(s)

s = open(path("app.html"), encoding="utf-8").read()
s = (s.replace('src="/img/', 'src="img/').replace('location.href="/"', 'location.href="index.html"')
      .replace('src="/guide.js"', 'src="guide.js"').replace("url(/vendor/", "url(vendor/").replace('<a href="/">', '<a href="index.html">')
      .replace('"/sprints"', '"sprints.html"'))
# without a server, /user/<role> addresses cannot be reloaded, so the copy keeps app.html in the address bar
s = swap(s, [('const rolePath="/user/"+me.role;if(location.pathname!==rolePath)history.replaceState(null,"",rolePath);', "")], "app.html")
i = s.index("<script>\nconst $=")
s = s[:i] + '<script src="demo-api.js"></script>\n' + s[i:]
s = s.replace("Google sign-in is not switched on yet. Add the client ID as README.md explains, or use your username and password.",
              "Google sign-in works only in the full system, once its client ID is added. Use the demo account here.")
open(path("app.html"), "w", encoding="utf-8").write(s)

left = [f for f in ("index.html", "app.html") for bad in ('"/app', '"/vendor') if bad in open(path(f), encoding="utf-8").read()]
if left:
    sys.exit("build_live: server-only links are still in " + ", ".join(sorted(set(left))))
print("Built the browser-only copy in", out)
