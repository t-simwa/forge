from pathlib import Path
from markdown_it import MarkdownIt
from playwright.sync_api import sync_playwright
md=Path("forge-user-guide.md").read_text(encoding="utf-8")
body=MarkdownIt("commonmark",{"html":False,"linkify":True}).enable("table").render(md)
html=f'''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Forge User Guide</title>
<style>
:root{{--ink:#17202c;--navy:#0f2039;--gold:#b7862f;--paper:#f5f1e8;--line:#c9d3df}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:13px/1.5 Georgia,serif}}
header{{background:linear-gradient(135deg,#0d192b,#1b3155 60%,#3b2a46);color:#fff;padding:32px 26px;border-bottom:5px solid var(--gold)}}header h1{{margin:0;font-size:31px}}header p{{color:#dce7f4;margin:6px 0}}
main{{max-width:1050px;margin:0 auto;padding:20px}}h1,h2,h3{{color:var(--navy)}}h2{{border-bottom:2px solid var(--gold);padding-bottom:5px;margin-top:26px}}a{{color:#174a8b}}
code,pre{{font-family:Consolas,monospace}}code{{background:#ece7db;padding:1px 4px;border-radius:3px}}pre{{background:#0f1b2c;color:#e8eef7;padding:11px;overflow:auto;border-left:4px solid var(--gold)}}
table{{width:100%;border-collapse:collapse;background:#fffdf8;font-size:11px}}th{{background:var(--navy);color:#fff;text-align:left;padding:6px}}td{{border:1px solid var(--line);padding:5px}}
@media print{{body{{background:#fff;font-size:9.5px}}header{{padding:18px}}main{{max-width:none;padding:0 8px}}table,pre{{break-inside:avoid}}}}
</style></head><body><header><h1>Forge User Guide</h1><p>Step-approved autonomous product engineering with research, evidence gates and private delivery.</p><p>Version 0.3.0 · 11 December 2026</p></header><main>{body}</main></body></html>'''
Path("forge-user-guide.html").write_text(html,encoding="utf-8")
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge")
    page=b.new_page(viewport={"width":1400,"height":1000})
    page.goto(Path("forge-user-guide.html").resolve().as_uri(),wait_until="load")
    page.pdf(path="forge-user-guide.pdf",format="A4",print_background=True,margin={"top":"10mm","bottom":"10mm","left":"9mm","right":"9mm"},display_header_footer=True,header_template='<div style="font-size:8px;color:#666;text-align:right;width:100%;padding:0 9mm;">Forge User Guide</div>',footer_template='<div style="font-size:8px;color:#666;text-align:center;width:100%;">Page <span class="pageNumber"></span> of <span class="totalPages"></span></div>')
    b.close()
print("guide built")
