import asyncio
from playwright.async_api import async_playwright as P
AX=open(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)),"node_modules/axe-core/axe.min.js")).read();U="http://127.0.0.1:5000/app";n=0;bad=[];seen=[]
async def main():
  global n
  async with P() as p:
    b=await p.chromium.launch(executable_path="/usr/bin/google-chrome",args=["--no-sandbox"])
    for w,h,cs in((1280,900,"light"),(320,700,"light"),(1280,900,"dark")):
      c=await b.new_context(viewport={"width":w,"height":h},color_scheme=cs,reduced_motion="reduce");g=await c.new_page();g.set_default_timeout(9000)
      async def ax(t):
        global n
        await g.wait_for_timeout(500);await g.evaluate(AX);r=await g.evaluate("axe.run(document,{runOnly:['wcag2a','wcag2aa','wcag21aa','wcag22aa']}).then(r=>r.violations.map(v=>v.id+' '+v.nodes[0].html.slice(0,110)))");o=await g.evaluate("document.documentElement.scrollWidth-innerWidth");n+=1;seen.append(f"{w}px {cs}: {t}")
        if r or o>0:bad.append((w,cs,t,r,o))
      await g.goto(U);await ax("sign-in page")
      for r,tabs in(("patient",5),("reception",6),("clinician",0),("pharmacy",0),("manager",0),("admin",0)):
        await g.goto(U);await g.reload();await g.wait_for_selector("#f");await ax("in "+r);await g.fill("#username",r);await g.fill("#password","Clinic-demo-1");await g.click("#f button:not(.alt)");await g.wait_for_selector("#out:not([hidden])");await ax(r+" 0")
        for i in range(1,tabs):
          await g.locator(".sidenav button").nth(i).click();await ax(f"{r} {i}")
        if r=="patient":
          await g.locator(".sidenav button").nth(0).click();await g.wait_for_timeout(400)
          if not await g.locator(".tok").count():await g.locator("[data-a=token]").first.click()
          await ax("tracker")
          if w==1280 and cs=="light":await g.wait_for_timeout(300);await g.screenshot(path="/tmp/f_track.png")
        await g.click("#out");await g.wait_for_timeout(400)
  print(n,"states",len(bad),"bad");print("\n".join(seen));[print(x) for x in bad]
asyncio.run(main())
