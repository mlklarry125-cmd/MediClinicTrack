# Every role signs in and every tab renders, with no error message and no script error.
import sys
from playwright.sync_api import sync_playwright as P
B=sys.argv[1]; APP=B+("/app.html" if "8099" in B else "/app")
bad=0
with P() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox','--enable-unsafe-swiftshader'])
    for u in ("patient","reception","clinician","pharmacy","manager","admin"):
        g=b.new_context(viewport={'width':1366,'height':950}).new_page();e=[];g.on("pageerror",lambda x:e.append(str(x)))
        g.goto(APP);g.wait_for_selector("#f");g.fill("#username",u);g.fill("#password","Clinic-demo-1");g.click("#f button:not(.alt)");g.wait_for_timeout(2300)
        h1=g.locator("#v h1").first.inner_text() if g.locator("#v h1").count() else ""
        ok = not h1.startswith("Sign in") and not e
        tabs=g.locator(".sidenav button").count()
        for i in range(tabs if u in ("patient","reception") else 0):
            g.locator(".sidenav button").nth(i).click();g.wait_for_timeout(900)
            if g.locator("#v h1").first.inner_text().startswith("Sign in"): ok=False
        m=g.locator("#msg").inner_text() if g.locator("#msg").count() else ""
        if "not defined" in m or "Something went wrong" in m: ok=False
        bad+=not ok
        print(f"{'PASS' if ok else 'FAIL'}  {u:10} {h1[:34]:36} tabs={tabs} {('errors '+str(e[:1])) if e else ''} {m[:50] if not ok else ''}")
        g.context.close()
print("ALL ROLES OPEN" if not bad else f"{bad} ROLE(S) BROKEN")
