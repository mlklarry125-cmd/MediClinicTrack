# Screen-by-screen checks a marker asks about and axe does not fully cover:
#   200% zoom (1.4.4 / 1.4.10): a 1280px window at 200% is a 640px layout with 2x pixels.
#   Text spacing (1.4.12): the WCAG test spacing is forced on; nothing may be cut off or overlap.
#   Focus visible (2.4.7) and reachable by keyboard (2.1.1): Tab through, every stop must show a ring.
# Writes one CSV row per screen.
import asyncio, csv, sys
from playwright.async_api import async_playwright as P
U = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5000/app"
AX = open(__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)),"node_modules/axe-core/axe.min.js")).read()
SPACING = "*{line-height:1.5!important;letter-spacing:.12em!important;word-spacing:.16em!important}p{margin-bottom:2em!important}"
rows = []

CLIP = """() => { let n = 0, ex = [];
  // a box that hides overflow: is any of its own text drawn outside it?
  for (const box of document.querySelectorAll('*')) {
    if (!box.offsetParent && box !== document.body) continue;
    const s = getComputedStyle(box);
    if (!(s.overflow === 'hidden' || s.overflowX === 'hidden' || s.overflowY === 'hidden' || s.textOverflow === 'ellipsis')) continue;
    if (box.closest('svg,.vh,.sr')) continue;
    const R = box.getBoundingClientRect(); if (R.width < 2 || R.height < 2) continue;
    const w = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
    for (let t; (t = w.nextNode());) {
      if (!t.textContent.trim() || !t.parentElement.offsetParent || t.parentElement.closest('svg,.vh,.sr,[hidden]') || t.parentElement.closest('details:not([open]) > :not(summary)')) continue;
      const r = document.createRange(); r.selectNodeContents(t);
      for (const q of r.getClientRects()) {
        if (q.width && (q.right > R.right + 1 || q.bottom > R.bottom + 1 || q.left < R.left - 1 || q.top < R.top - 1)) {
          n++; if (ex.length < 2) ex.push(box.tagName + '.' + box.className + ' "' + t.textContent.trim().slice(0, 30) + '"'); break; } } } }
  return [n, ex.join('; ')]; }"""

FOCUS = """async (max) => { const seen = new Set(); let stops = 0, noRing = [], i = 0;
  document.body.focus();
  return null; }"""

async def screen(g, name):
    await g.wait_for_timeout(450)
    # 1) 200% zoom: same page, the window is now 640 CSS px wide
    over = await g.evaluate("document.documentElement.scrollWidth - innerWidth")
    await g.evaluate(AX)
    ax = await g.evaluate("axe.run(document,{runOnly:['wcag2a','wcag2aa','wcag21aa','wcag22aa']}).then(r=>r.violations.map(v=>v.id))")
    # 2) text spacing
    h = await g.add_style_tag(content=SPACING)
    await g.wait_for_timeout(150)
    clip, ex = await g.evaluate(CLIP)
    over_sp = await g.evaluate("document.documentElement.scrollWidth - innerWidth")
    await h.evaluate("e => e.remove()")
    # 3) keyboard: Tab through up to 60 stops, every focused element must show an outline or ring
    await g.evaluate("document.activeElement && document.activeElement.blur()")
    stops, no_ring, names = 0, [], set()
    for _ in range(60):
        await g.keyboard.press("Tab")
        info = await g.evaluate("""() => { const e = document.activeElement; if (!e || e === document.body) return null;
            const s = getComputedStyle(e); const ring = (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) || /rgb/.test(s.boxShadow);
            return [e.tagName + (e.id ? '#' + e.id : '') + '|' + (e.innerText || e.value || e.getAttribute('aria-label') || '').slice(0, 25), ring]; }""")
        if not info: break
        if info[0] in names: break
        names.add(info[0]); stops += 1
        if not info[1]: no_ring.append(info[0])
    rows.append(dict(screen=name, axe_faults=len(ax), axe=" ".join(ax),
                     zoom200_sideways_scroll_px=max(over, 0), spacing_cut_off=clip, spacing_example=ex,
                     spacing_sideways_px=max(over_sp, 0), tab_stops=stops, focus_without_ring=len(no_ring),
                     focus_example="; ".join(no_ring[:2])))
    r = rows[-1]
    ok = not ax and r["zoom200_sideways_scroll_px"] == 0 and not clip and not r["spacing_sideways_px"] and not no_ring and stops > 0
    print(f"{'PASS' if ok else 'LOOK'}  {name:26} axe {len(ax)}  zoom {r['zoom200_sideways_scroll_px']}  cut {clip}  tabs {stops}  noring {len(no_ring)} {ex} {r['focus_example']}")

async def main():
    async with P() as p:
        b = await p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox", "--enable-unsafe-swiftshader"])
        c = await b.new_context(viewport={"width": 640, "height": 450}, device_scale_factor=2, reduced_motion="reduce")
        g = await c.new_page(); g.set_default_timeout(9000)
        await g.goto(U); await g.wait_for_selector("#f")
        await screen(g, "Sign in")
        await g.evaluate("document.querySelector('#r').closest('details').open = true")
        await screen(g, "Sign up (new patient)")
        labels = {"patient": ["Home", "Book", "Get a token", "My visits", "Help"], "reception": ["Today", "Line", "Register", "Rooms", "Follow-ups", "Clinic day"]}
        for r in ("patient", "reception", "clinician", "pharmacy", "manager", "admin"):
            await g.goto(U); await g.wait_for_selector("#f")
            await g.fill("#username", r); await g.fill("#password", "Clinic-demo-1"); await g.click("#f button:not(.alt)")
            await g.wait_for_selector("#out:not([hidden])")
            n = await g.locator(".sidenav button").count()
            if n and r in labels:
                for i in range(n):
                    btn = g.locator(".sidenav button").nth(i)
                    if await btn.is_visible():
                        await btn.click()
                    else:
                        await g.evaluate(f"document.querySelectorAll('.sidenav button')[{i}].click()")
                    t = (await g.evaluate(f"document.querySelectorAll('.sidenav button')[{i}].innerText")).strip().split("\n")[0]
                    await screen(g, f"{r.title()}: {t}")
            else:
                await screen(g, f"{r.title()}: main screen")
            await g.evaluate("document.querySelector('#out').click()"); await g.wait_for_timeout(300)
        await b.close()
    with open("docs/out/screens_200pct.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print(len(rows), "screens")
asyncio.run(main())
