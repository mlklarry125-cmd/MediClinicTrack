# second walkthrough, phone size, as a first-time patient and as reception and clinician
import os,sys
from playwright.sync_api import sync_playwright as P
B=sys.argv[1] if len(sys.argv)>1 else "http://127.0.0.1:5000";k=[0]
os.makedirs('phone_walk',exist_ok=True)
with P() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    c=b.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,reduced_motion='reduce');g=c.new_page();g.set_default_timeout(6000)
    def s(n): k[0]+=1;g.wait_for_timeout(900);g.screenshot(path=f'phone_walk/{k[0]:02d}_{n}.png');print(k[0],n,'| scrollY',g.evaluate('Math.round(scrollY)'),'| focus',g.evaluate('document.activeElement.tagName+"#"+document.activeElement.id+" "+(document.activeElement.innerText||"").slice(0,30)'))
    g.goto(B+"/app");s('signin')
    g.get_by_text("New patient? Create an account").click();s('signup_open')
    g.locator("#r button").first.click();s('signup_empty')
    g.fill("#full_name","Lesego Try");g.fill("#date_of_birth","1990-02-02");g.fill("#r input[name=phone]","abc");g.fill("#r input[name=username]","lesego.try");g.fill("#r input[name=password]","short")
    g.locator("#r input[name=consent]").check() if g.locator("#r input[name=consent]").count() else None
    g.locator("#r button").first.click();s('signup_bad')
    g.fill("#r input[name=phone]","71234567");g.fill("#r input[name=password]","Lesego-try-2026");g.locator("#r button").first.click();g.wait_for_timeout(1500);s('home')
    g.locator(".sidenav button",has_text="Book a time").click();s('book')
    g.evaluate("scrollTo(0,700)");s('book2')
    g.locator(".cgr .dy:not(.off)").nth(2).click();s('book_day');g.locator(".slots input:not([disabled])").nth(2).click(force=True);s('book_time')
    g.get_by_role("button",name="Book this visit").first.click();g.wait_for_timeout(1500);s('booked')
    g.locator(".ap button").first.click();s('cancel_click');g.get_by_role('button',name='No, keep it').click();s('kept');g.locator('.ap button').first.click();g.get_by_role('button',name='Yes, cancel it').click();s('after_cancel')
    g.locator("#out").click();g.wait_for_timeout(800);g.fill("#username","reception");g.fill("#password","Clinic-demo-1");g.click("#f button:not(.alt)");g.wait_for_timeout(1500);s('reception')
    g.get_by_role("button",name="Check in").first.click();g.wait_for_timeout(900);s('checked_in')
