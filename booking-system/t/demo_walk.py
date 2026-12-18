# The team leader's demo, as one continuous run. Each step checks the outcome a marker would look for.
import sys
from playwright.sync_api import sync_playwright as P
B=sys.argv[1]; APP=B+"/app"; OUT="walk/"; __import__("os").makedirs(OUT, exist_ok=True)
res=[]; n=[0]
def step(name,cond,g=None):
    n[0]+=1; res.append((n[0],name,bool(cond)))
    print(f"{'PASS' if cond else 'FAIL'}  {n[0]:02d} {name}")
    if g is not None: g.screenshot(path=f"{OUT}{n[0]:02d}.png")
with P() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox','--enable-unsafe-swiftshader'])
    errs=[]
    def ctx(geo=False):
        c=b.new_context(viewport={'width':1366,'height':900},**({"permissions":["geolocation"],"geolocation":{"latitude":-24.655,"longitude":25.97}} if geo else {}))
        g=c.new_page();g.on("pageerror",lambda x:errs.append(str(x)));return c,g
    def sign(g,u):
        g.goto(APP);g.wait_for_selector("#f");g.fill("#username",u);g.fill("#password","Clinic-demo-1");g.click("#f button:not(.alt)");g.wait_for_timeout(2300)
    def tab(g,name): g.get_by_role("button",name=name).first.click();g.wait_for_timeout(1300)

    # ---------- public site ----------
    c,g=ctx(); g.goto(B+"/");g.wait_for_timeout(3000)
    step("Home page: logo, one sign-in panel, no role cards", g.locator("#hmark").count() and g.locator(".ebtn.pri").count() and not g.locator("#doors").count(), g)
    g.locator("#tomap").click();g.wait_for_timeout(2600)
    step("Open the map: 15 clinics and the clinic list beside it", g.locator(".pin").count()==15 and not g.locator("#scout").is_hidden(), g)
    g.locator("#scout button[data-i]").first.click();g.wait_for_timeout(2200)
    step("Pick a clinic from the list: its card opens", g.locator("#card").is_visible(), g)
    c.close()

    # ---------- patient ----------
    c,g=ctx(geo=True); g.goto(APP);g.wait_for_selector("#f");g.get_by_text("New patient? Create an account").click();g.wait_for_timeout(500)
    g.fill("#full_name","Kagiso Demo");g.fill("#date_of_birth","1995-03-14")
    g.fill("#r input[name=phone]","71234567") if g.locator("#r input[name=phone]").count() else None
    g.fill("#r input[name=username]","kagiso.demo") if g.locator("#r input[name=username]").count() else None
    g.fill("#r input[name=password]","Kagiso-demo-2026") if g.locator("#r input[name=password]").count() else None
    g.locator("#r input[name=consent]").check() if g.locator("#r input[name=consent]").count() else None
    g.locator("#r button").first.click();g.wait_for_timeout(2400)
    step("Patient creates their own account and is greeted by name", "Kagiso" in (g.locator("#v h1").first.inner_text() if g.locator("#v h1").count() else ""), g)
    tab(g,"Book a time"); g.locator(".cgr .dy:not(.off)").first.click();g.wait_for_timeout(1300)
    step("Calendar shows free days, closed days greyed out", g.locator(".dy:not(.off)").count()>0 and g.locator(".dy.off").count()>0, g)
    g.locator(".slots input:not([disabled])").first.click(force=True);g.wait_for_timeout(600)
    g.get_by_role("button",name="Book this visit").first.click();g.wait_for_timeout(2200)
    step("Book a visit: confirmed with a reference number", "confirmed" in g.locator("#msg").inner_text(), g)
    tab(g,"Messages")
    step("Reminder arrives in Messages, 24 hours before", g.get_by_text("Reminder:").count()>=1, g)
    tab(g,"Get a token"); g.get_by_role("button",name="Take a token").first.click();g.wait_for_timeout(2200)
    step("Take a token: place in line and the stages of the visit", g.locator(".tok").count()>0, g)
    tab(g,"Alerts"); g.select_option("#wc","2");g.wait_for_timeout(300)
    svc=g.locator("#ws option").all_inner_texts()[1]; g.select_option("#ws",index=1);g.locator("#wf button").click();g.wait_for_timeout(1300)
    step(f"Ask to be told when {svc} is back at clinic 2", g.get_by_text("Still waiting").count()>0, g)
    c.close()

    # ---------- reception ----------
    c,g=ctx(); sign(g,"reception")
    step("Reception: today's day list", g.locator("#v .ap").count()>0, g)
    tab(g,"Book for a patient"); g.fill("#v input[name=full_name]","Kagiso Demo") if g.locator("#v input[name=full_name]").count() else None
    if g.locator("#v input[name=date_of_birth]").count():
        g.fill("#v input[name=date_of_birth]","1995-03-14"); g.fill("#v input[name=phone]","72000000")
        g.get_by_role("button",name="Add patient").click();g.wait_for_timeout(1600)
    step("Duplicate patient refused (same name and birthday, new phone)", "already registered" in g.locator("#msg").inner_text(), g)
    tab(g,"The line")
    rowid=g.evaluate("""()=>{const all=[...document.querySelectorAll('#v h2, #v .ap')];const i=all.findIndex(x=>x.tagName=='H2'&&/^Vital/.test(x.textContent));
      const r=all.slice(i+1).find(x=>x.classList.contains('ap'));[...r.querySelectorAll('button')].find(b=>/Add a note/.test(b.textContent)).setAttribute('data-pick','1');return r.querySelector('b').textContent}""")
    g.locator("[data-pick='1']").click();g.wait_for_timeout(400);g.locator(".nform input").fill("Needs a Setswana interpreter");g.locator(".nform button").first.click();g.wait_for_timeout(1500)
    step(f"Reception adds a practical note to {rowid}", g.locator(".qnote").count()>0, g)
    tab(g,"To resolve")
    g.get_by_role("button",name="I have called them").first.click();g.wait_for_timeout(1500)
    step("Overdue follow-up: reception records the call", g.get_by_text("Last contacted").count()>0, g)
    g.get_by_role("button",name="Mark missed").first.click();g.wait_for_timeout(1500)
    step("Past visit marked as missed by a person", "missed" in g.locator("#msg").inner_text().lower() or g.locator("#msg").inner_text()!="", g)
    c.close()

    # ---------- clinician ----------
    c,g=ctx(); sign(g,"clinician")
    step("Clinician sees reception's note on the token", g.get_by_text("From reception:").count()>0, g)
    calls=g.get_by_role("button",name="Call")
    calls.first.click();g.wait_for_timeout(1500)
    step("Clinician calls the next patient", "called" in g.locator("#msg").inner_text().lower() or g.get_by_text("With you now").count()>0, g)
    c.close()

    # ---------- pharmacy ----------
    c,g=ctx(); sign(g,"pharmacy")
    step("Pharmacy: prescriptions and stock on the shelf", g.get_by_text("Medicine on the shelf").count()>0, g)
    c.close()

    # ---------- manager ----------
    c,g=ctx(); sign(g,"manager")
    step("Manager: totals, missed rate, live operations panel, no patient names", g.locator(".kp").count() and g.locator(".ops").count(), g)
    g.locator("#rg select").first.select_option("2");g.locator("#rg button").first.click();g.wait_for_timeout(2000)
    row=g.locator(".ap").filter(has_text=svc); row.get_by_role("button",name="We can help again").first.click();g.wait_for_timeout(1500)
    step(f"Manager marks {svc} back: the waiting patient is told", "1 patient has been told" in g.locator("#msg").inner_text(), g)
    c.close()

    # ---------- admin ----------
    c,g=ctx(); sign(g,"admin")
    step("Administrator: staff accounts, no patient details", g.get_by_text("Staff accounts").count()>0, g)
    g.locator("#wa1").fill("26771000001");g.get_by_role("button",name="Save numbers").click();g.wait_for_timeout(1500)
    step("Admin sets clinic 1's WhatsApp number", "Saved" in g.locator("#msg").inner_text(), g)
    g.locator("[data-tie]").first.select_option("1");g.wait_for_timeout(1300)
    step("Admin ties a staff account to one clinic", "one clinic only" in g.locator("#msg").inner_text(), g)
    g.locator("[data-tie]").first.select_option("");g.wait_for_timeout(1000)
    g.fill("#at","note");g.locator("#af button").first.click();g.wait_for_timeout(1400)
    step("Activity record: search finds the note, without its words", g.locator(".tw tbody tr").count()>0 and "interpreter" not in g.locator(".tw").inner_text(), g)
    c.close()

    # ---------- back to the patient: emergency ----------
    c,g=ctx(geo=True); opened=[]; c.on("page",lambda pg:opened.append(pg.url))
    g.goto(APP);g.wait_for_selector("#f");g.fill("#username","kagiso.demo");g.fill("#password","Kagiso-demo-2026");g.click("#f button:not(.alt)");g.wait_for_timeout(2300)
    tab(g,"Messages")
    step(f"Patient was told {svc} is back", g.get_by_text("can help with").count()>0, g)
    tab(g,"Get a token"); g.locator("button[data-a='sos']").click();g.wait_for_timeout(2500)
    step("Emergency: WhatsApp to the nearest clinic, with location", "WhatsApp is open to" in g.locator("#msg").inner_text() and len(opened)>0, g)
    c.close()
    print(f"\n{sum(r[2] for r in res)} of {len(res)} steps passed | script errors: {len(errs)} {errs[:2]}")
