from pathlib import Path
from playwright.sync_api import sync_playwright
html=Path("forge-blueprint.html").resolve(); pdf=Path("forge-blueprint.pdf")
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge")
    page=b.new_page(viewport={"width":1400,"height":1000})
    page.goto(html.as_uri(),wait_until="load")
    page.pdf(path=str(pdf),format="A4",landscape=False,print_background=True,margin={"top":"10mm","bottom":"10mm","left":"9mm","right":"9mm"},display_header_footer=True,header_template='<div style="font-size:8px;color:#666;width:100%;text-align:right;padding:0 9mm;">Forge · Requirements and Architecture Blueprint</div>',footer_template='<div style="font-size:8px;color:#666;width:100%;text-align:center;">Page <span class="pageNumber"></span> of <span class="totalPages"></span></div>')
    b.close()
print(pdf.stat().st_size)
