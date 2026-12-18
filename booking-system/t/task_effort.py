# Keystroke-level model (Card, Moran and Newell, 1980) counted from real runs in Chrome at 1280 px.
from playwright.sync_api import sync_playwright as P
import datetime as D,json
INIT="""(()=>{const L=JSON.parse(sessionStorage.k||'[]');const s=x=>{L.push(x);sessionStorage.k=JSON.stringify(L)};addEventListener('pointerdown',()=>s('P'),true);addEventListener('keydown',()=>s('K'),true);window.__t=()=>{const r=[...L];L.length=0;sessionStorage.k='[]';return r}})()"""
def klm(L):
    c=L.count('P');k=L.count('K');sw=sum(1 for a,b in zip(L,L[1:]) if a!=b);f=sum(1 for i,x in enumerate(L) if x=='K' and (i==0 or L[i-1]!='K'))
    return c,k,round(c*(1.35+1.1+.2)+f*1.35+k*.28+sw*.4,1)
day=D.date(2026,12,22);R={}
with P() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    for v,port in(('now',5000),):
        U=f'http://127.0.0.1:{port}/app';R[v]={}
        def new(u):
            c=b.new_context(viewport={'width':1280,'height':900},reduced_motion='reduce');c.add_init_script(INIT);g=c.new_page();g.set_default_timeout(7000);g.goto(U);g.wait_for_selector('#f');g.wait_for_timeout(700)
            g.click('input[name=username]');g.keyboard.press('Control+A');g.keyboard.type(u);g.click('input[name=password]');g.keyboard.type('Clinic-demo-1');g.locator('#f button:not(.alt)').first.click();g.wait_for_timeout(1800);return g
        def T(g,n): g.wait_for_timeout(900);L=g.evaluate('__t()');R[v][n]=klm(L);print(v,n,klm(L),(g.locator('#msg').inner_text()[:80] if g.locator('#msg').count() else ''),flush=True)
        g=new('patient');T(g,'Sign in')
        try:
            if v=='15 Dec':
                d=g.locator('input[type=date]').first;d.click(position={'x':12,'y':20});g.keyboard.type(day.strftime('%m%d%Y'));g.wait_for_timeout(900)
                g.locator('label',has_text='10:00').first.click() if g.locator('label',has_text='10:00').count() else g.get_by_role('button',name='10:00').first.click();g.wait_for_timeout(300);g.get_by_role('button',name='Book appointment').click()
            else:
                g.get_by_role('button',name='Book a time').first.click();g.wait_for_timeout(900);g.locator('.cgr label:not(.off),.cgr .dy:not(.off)').filter(has_text='22').first.click();g.wait_for_timeout(700);g.locator('.slots label',has_text='10:00').first.click();g.wait_for_timeout(300);g.get_by_role('button',name='Book this visit').first.click()
            T(g,'Book 22 December, 10:00')
            g.get_by_role('button',name='Cancel').first.click();g.wait_for_timeout(400)
            if g.get_by_role('button',name='Yes, cancel it').count(): g.get_by_role('button',name='Yes, cancel it').first.click()
            g.wait_for_timeout(900)
            assert g.get_by_text('Cancelled').count() or 'cancelled' in g.locator('#msg').inner_text().lower(),'not cancelled: '+g.locator('#v').inner_text()[:300]
            T(g,'Cancel that visit')
        except Exception as e: print(v,'ERR',str(e)[:300]);g.screenshot(path=f'err_{port}.png')
        g=new('reception');g.evaluate('__t()')
        try:
            g.get_by_role('button',name='Check in').first.click();T(g,'Check a patient in')
            for q in('To resolve',):
                x=g.get_by_role('button',name=q)
                if x.count() and v!='15 Dec': x.first.click();g.wait_for_timeout(700)
            g.get_by_role('button',name='Mark missed').first.click();T(g,'Mark a missed visit')
        except Exception as e: print(v,'ERR',str(e)[:300]);g.screenshot(path=f'errr_{port}.png')
        g=new('clinician');g.evaluate('__t()');pass
