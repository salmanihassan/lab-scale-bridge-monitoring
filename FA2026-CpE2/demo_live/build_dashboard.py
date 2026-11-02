#!/usr/bin/env python3
"""build_dashboard.py: assemble dashboard/index.html from the original preview's styles, the new template and the twin."""
import json, os, re
H = os.path.dirname(os.path.abspath(__file__))
orig = open(os.path.join(H, "dashboard", "original_preview.html")).read()
css = re.search(r"<style>(.*?)</style>", orig, re.S).group(1)
tpl = open(os.path.join(H, "dashboard", "index.template.html")).read()
twin = open(os.path.join(H, "twin_v2_export.json")).read()
out = tpl.replace("/*CSS_ORIGINAL*/", css).replace("/*TWIN_JSON*/", twin)
open(os.path.join(H, "dashboard", "index.html"), "w").write(out)
print("wrote dashboard/index.html", len(out), "bytes")
