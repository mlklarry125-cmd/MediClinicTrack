# Two things that must never be hidden: every clinic name on the map, and Call 997 on a phone.
# Run against a server started with: python app.py --reset --demo      python t/in_view.py http://127.0.0.1:5000
import sys
from playwright.sync_api import sync_playwright as P
B=sys.argv[1] if len(sys.argv)>1 else "http://127.0.0.1:5000"; bad=0
FREE="""()=>{const out=[],panel=e=>e&&e.closest('#side,#scout,#nav3d,#key,#top,#gd');for(const b of document.querySelectorAll('.pin')){const r=b.getBoundingClientRect();
 const p=[[.06,.5],[.3,.5],[.5,.5],[.7,.5],[.94,.5]].map(([a,c])=>document.elementFromPoint(r.left+r.width*a,r.top+r.height*c)),hid=p.filter(e=>!e||panel(e)).length;if(hid)out.push(b.querySelector('span').textContent+(hid==5?' (all)':' (part)'))}return out}"""
with P() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox','--use-angle=swiftshader','--enable-unsafe-swiftshader'])
    print('Names on the map after "Open the map"')
    for w,h in ((1200,800),(1280,720),(1280,800),(1366,768),(1440,900),(1536,864),(1680,1050),(1920,1080),(2560,1440),(1100,800),(768,1024),(390,844)):
        c=b.new_context(viewport={'width':w,'height':h},reduced_motion='reduce'); g=c.new_page(); g.set_default_timeout(60000); g.goto(B+'/'); g.wait_for_timeout(3500)
        g.locator('#tomap').click(); g.wait_for_timeout(2500); L=g.evaluate(FREE); n=g.locator('.pin').count(); bad+=len(L)
        print(f"  {w} x {h}: {n-len(L)} of {n} free"+('' if not L else '. Covered: '+', '.join(L))); c.close()
    print('Call 997 for a signed-in patient')
    for w,h in ((390,844),(360,640),(320,568),(412,915)):
        c=b.new_context(viewport={'width':w,'height':h},is_mobile=True,has_touch=True,reduced_motion='reduce'); g=c.new_page(); g.goto(B+'/app'); g.fill('#username','patient'); g.fill('#password','Clinic-demo-1'); g.click('#f button:not(.alt)'); g.wait_for_timeout(1500)
        res=[]
        for name in ('Get a token','Book a time','My visits','Messages','Alerts'):
            g.locator('.sidenav button',has_text=name).click(); g.wait_for_timeout(700)
            for y in (0,99999):
                g.evaluate('y=>scrollTo(0,y)',y); g.wait_for_timeout(150)
                res.append(g.evaluate("""()=>{const a=document.querySelector('#em a'),r=a.getBoundingClientRect(),h=document.querySelector('#gd .fab').getBoundingClientRect(),e=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);return r.bottom<=innerHeight&&r.top>0&&r.height>=44&&!!e&&a.contains(e)&&h.left>=r.right&&h.bottom<=innerHeight}"""))
        bad+=res.count(False); print(f"  {w} x {h}: in view in {res.count(True)} of {len(res)} places (five pages, top and bottom)"); c.close()
    c=b.new_context(viewport={'width':390,'height':844},is_mobile=True); g=c.new_page(); g.goto(B+'/app'); g.wait_for_timeout(800)
    seen=g.locator('#em').is_visible(); bad+=seen; print('  Hidden before sign-in:',not seen)
    b.close()
print('PASS' if not bad else f'FAIL: {bad}'); sys.exit(bool(bad))
