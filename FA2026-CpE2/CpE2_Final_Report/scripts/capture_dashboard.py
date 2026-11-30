#!/usr/bin/env python3
"""
capture_dashboard.py: screenshots of the dashboard for the report, using a recorded ME-2 run (labeled RECORDED on screen).

Start the demo stack first (demo_live/run_demo.sh), then:  python capture_dashboard.py --out <figures folder>
Drives a headless Chrome over its debugging port; needs aiohttp and Google Chrome.
"""
import argparse
import asyncio
import base64
import os
import subprocess
import tempfile

import aiohttp

p = argparse.ArgumentParser()
p.add_argument("--out", required=True)
p.add_argument("--url", default="http://127.0.0.1:8080")
p.add_argument("--chrome", default="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
args = p.parse_args()

PORT = 9333


async def main():
    prof = tempfile.mkdtemp(prefix="report-chrome-")
    proc = subprocess.Popen([args.chrome, "--headless=new", f"--remote-debugging-port={PORT}", f"--user-data-dir={prof}",
                             "--window-size=1400,900", "--hide-scrollbars", "--no-first-run", args.url],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        async with aiohttp.ClientSession() as http:
            target = None
            for _ in range(60):
                await asyncio.sleep(0.5)
                try:
                    async with http.get(f"http://127.0.0.1:{PORT}/json") as r:
                        pages = [t for t in await r.json() if t.get("type") == "page"]
                    if pages:
                        target = pages[0]["webSocketDebuggerUrl"]
                        break
                except aiohttp.ClientError:
                    pass
            if target is None:
                raise SystemExit("Chrome did not start")
            async with http.ws_connect(target, max_msg_size=0) as cdp:
                n = 0

                async def call(method, **params):
                    nonlocal n
                    n += 1
                    await cdp.send_json({"id": n, "method": method, "params": params})
                    async for m in cdp:
                        d = m.json()
                        if d.get("id") == n:
                            return d.get("result", {})

                async def js(expr):
                    return (await call("Runtime.evaluate", expression=expr, returnByValue=True)).get("result", {}).get("value")

                async def shot(name, selector=None):
                    """Whole page, or the panel(s) from the first selector to the last one."""
                    params = {"format": "png", "captureBeyondViewport": True}
                    if selector:
                        box = await js(
                            "(()=>{const els=%s.map(s=>document.querySelector(s)).map(e=>e&&(e.closest('section')||e.closest('.panel')||e));"
                            "if(els.some(e=>!e))return null;const r=els.map(e=>e.getBoundingClientRect());"
                            "const y0=Math.min(...r.map(b=>b.top))+scrollY,y1=Math.max(...r.map(b=>b.bottom))+scrollY;"
                            "const x0=Math.min(...r.map(b=>b.left)),x1=Math.max(...r.map(b=>b.right));"
                            "return {x:x0,y:y0,width:x1-x0,height:y1-y0,scale:1}})()" % selector)
                        if box:
                            params["clip"] = box
                        else:
                            print("selector not found:", selector)
                    data = (await call("Page.captureScreenshot", **params))["data"]
                    with open(os.path.join(args.out, name), "wb") as f:
                        f.write(base64.b64decode(data))
                    print("saved", name)

                await call("Emulation.setDeviceMetricsOverride", width=1400, height=900, deviceScaleFactor=1.5, mobile=False)
                await asyncio.sleep(2)
                async with http.ws_connect(args.url.replace("http", "ws") + "/ws") as srv:
                    drain = asyncio.ensure_future(_drain(srv))
                    await srv.send_json({"type": "source", "source": "recorded", "run": "T0170"})
                    await asyncio.sleep(40)
                    await shot("report_dashboard_full.png")
                    await srv.send_json({"type": "control", "payload": {"mode": "offset", "channel": "strain_right", "delta": 150000}})
                    await asyncio.sleep(12)
                    await shot("report_dashboard_alert_page.png")
                    await shot("report_dashboard_alert.png", "['#alert-body']")
                    await srv.send_json({"type": "control", "payload": {"mode": "pass"}})
                    await asyncio.sleep(14)
                    await shot("report_dashboard_scorecard.png", "['#score-rows']")
                    await srv.send_json({"type": "source", "source": "live"})
                    drain.cancel()
                ids = await js("Array.from(document.querySelectorAll('[id]')).map(e=>e.id).join(' ')")
                print("page ids:", ids)
    finally:
        proc.terminate()


async def _drain(ws):
    async for _ in ws:
        pass


asyncio.run(main())
