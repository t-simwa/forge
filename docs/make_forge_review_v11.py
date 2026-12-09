from __future__ import annotations

import html
import re
from pathlib import Path

from markdown_it import MarkdownIt
from pypdf import PdfReader
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
BASE = ROOT / "forge-autonomy-review-2026-12-09-v1.1"
PARTS = [ROOT / "forge-review-part1.md", ROOT / "forge-review-part2.md"]
ADDENDUM = ROOT / "forge-review-v11-addendum.md"

markdown = "\n".join(part.read_text(encoding="utf-8") for part in PARTS)
addendum = ADDENDUM.read_text(encoding="utf-8")
markdown = markdown.replace("Version 1.0 · 9 December 2026", "Version 1.1 · 9 December 2026")
part_ii, appendix_f = addendum.split("## Appendix F", 1)
appendix_f = "## Appendix F" + appendix_f
markdown = markdown.replace("## Appendix A — Forty-repository shortlist", part_ii + "\n## Appendix A — Forty-repository shortlist")
markdown = markdown.rstrip() + "\n\n" + appendix_f

summary = """
### 1.1 What v1.1 adds

The v1.0 review focused on the control plane, the runbook, evidence gates and the first delivery path. The v1.1 research adds the controls that determine whether an autonomous software factory is trustworthy:

- a distinct identity and least-privilege policy for every agent;
- a signed tool registry and exact tool-call approval;
- trajectory, state and recovery evaluation, not only output tests;
- OpenTelemetry observability, cost and FinOps;
- policy-as-code, sandboxing and single-use approvals;
- generated SBOM, provenance, SAST, SCA and image signing;
- data governance, AI management and configurable compliance packs;
- durable execution, deployment proof and rollback;
- accessible CLI and i18n requirements;
- a step-card UX that shows the action, diff, evidence, policy, budget and recovery path.

The original P0 list remains valid. The new P0 items are the identity, policy, evaluation, observability, supply-chain, deployment and accessible-UX controls in Part II.

### 1.2 v1.1 changelog

- Added Part II with sections 17–30 and Appendix F.
- Added 30 new repository analyses, for a total of 70.
- Added agent identity, MCP security, tool registry, OAuth audience and revocation.
- Added trajectory, state and recovery evaluation, hidden tests and judge calibration.
- Added OpenTelemetry, cost, FinOps, policy-as-code, sandbox and durable execution.
- Added SBOM, provenance, SAST, SCA, licence and image-signing gates.
- Added data governance, AI management, privacy and compliance packs.
- Added accessibility, internationalization and CLI UX 2.0.
- Revised the 30/60/90 sequence and added 14 new acceptance tests.
"""
markdown = markdown.replace("## 2. Method and evidence", summary + "\n## 2. Method and evidence")
Path(str(BASE)+".md").write_text(markdown, encoding="utf-8")

md = MarkdownIt("commonmark", {"html": True, "linkify": True}).enable("table")
body = md.render(markdown)

counter = 0


def add_id(match: re.Match[str]) -> str:
    global counter
    counter += 1
    text = re.sub(r"<[^>]+>", "", match.group(1)).strip()
    return f'<h2 id="sec-{counter}">{text}</h2>'


body = re.sub(r"<h2>(.*?)</h2>", add_id, body, flags=re.S)
headings = re.findall(r'<h2 id="sec-(\d+)">(.*?)</h2>', body, flags=re.S)
toc = "\n".join(
    f'<li><a href="#sec-{num}">{html.escape(re.sub(r"^\d+\.\s*", "", re.sub(r"<[^>]+>", "", title)))}</a></li>'
    for num, title in headings
)

template = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Forge Autonomous Delivery Review v1.1</title>
<style>
:root {{
  --ink:#17202c; --navy:#0f2039; --deep:#0b1524; --gold:#b7862f;
  --paper:#f7f3ea; --panel:#fffdf8; --line:#cfd8e3; --muted:#5b6878;
  --red:#9b2c2c; --green:#1f6b45; --blue:#1f4e79;
}}
* {{ box-sizing:border-box; }}
html {{ background:#e8e3d8; }}
body {{ margin:0; color:var(--ink); background:var(--paper); font:11.2pt/1.62 Georgia, "Times New Roman", serif; }}
.cover {{
  min-height:250mm; padding:30mm 22mm 20mm;
  background:radial-gradient(circle at 82% 18%, #3a2a46 0, transparent 30%),
             linear-gradient(135deg,#09111e 0%,#0f2039 52%,#1d2e4c 100%);
  color:#fff; page-break-after:always; position:relative;
}}
.cover:after {{ content:""; position:absolute; left:0; right:0; bottom:0; height:7px;
  background:linear-gradient(90deg,var(--gold),#e4c27b,var(--gold)); }}
.eyebrow {{ color:#d9bf86; letter-spacing:.18em; text-transform:uppercase; font:10pt/1.4 "Segoe UI",sans-serif; }}
.cover h1 {{ font-size:38pt; line-height:1.05; margin:14mm 0 6mm; max-width:160mm; letter-spacing:-.02em; }}
.cover .sub {{ font-size:16pt; line-height:1.4; color:#dce7f4; max-width:150mm; }}
.cover .meta {{ margin-top:24mm; display:grid; grid-template-columns:1fr 1fr; gap:4mm 12mm; font:10pt/1.5 "Segoe UI",sans-serif; color:#dce7f4; }}
.cover .badge {{ display:inline-block; margin-top:8mm; padding:3mm 5mm; border:1px solid #8f7440; color:#f1dfb9; font:9pt/1.4 "Segoe UI",sans-serif; letter-spacing:.08em; text-transform:uppercase; }}
.cover .footer {{ position:absolute; left:22mm; right:22mm; bottom:16mm; font:8.5pt/1.5 "Segoe UI",sans-serif; color:#aebdd0; }}
main {{ max-width:1000px; margin:0 auto; padding:0 18mm 18mm; }}
.toc {{ page-break-after:always; padding-top:12mm; }}
.toc h2 {{ border-bottom:2px solid var(--gold); }}
.toc ol {{ columns:2; column-gap:12mm; padding-left:7mm; font:10pt/1.7 "Segoe UI",sans-serif; }}
.toc li {{ break-inside:avoid; margin-bottom:1.2mm; }}
.toc a {{ color:var(--navy); text-decoration:none; }}
h1 {{ font-size:26pt; line-height:1.1; color:var(--navy); margin:0 0 8mm; }}
h2 {{ font-size:18pt; line-height:1.2; color:var(--navy); border-bottom:2px solid var(--gold); padding-bottom:2mm; margin:10mm 0 5mm; page-break-before:always; }}
h2:first-of-type {{ page-break-before:auto; }}
h3 {{ font-size:13pt; color:var(--deep); margin:7mm 0 2.5mm; }}
h4 {{ font-size:11pt; color:var(--blue); margin:5mm 0 2mm; }}
p {{ margin:0 0 3.2mm; }}
ul, ol {{ margin:0 0 3.5mm 5mm; padding-left:4mm; }}
li {{ margin-bottom:1.4mm; }}
a {{ color:#174a8b; text-decoration:none; border-bottom:1px solid #b9c9dd; }}
strong {{ color:#0d1b2e; }}
blockquote {{ margin:4mm 0; padding:3mm 5mm; background:#f0eadc; border-left:4px solid var(--gold); color:#3b3529; }}
code {{ font-family:Consolas,"Cascadia Mono",monospace; font-size:.88em; background:#ece7db; padding:.3mm 1.2mm; border-radius:2px; }}
pre {{ background:#0c1726; color:#e9f0f9; padding:4mm; overflow:auto; border-left:4px solid var(--gold); font:8.6pt/1.5 Consolas,"Cascadia Mono",monospace; page-break-inside:avoid; margin:3mm 0 5mm; }}
pre code {{ background:transparent; padding:0; color:inherit; }}
table {{ width:100%; border-collapse:collapse; margin:3mm 0 6mm; background:var(--panel); font:8.6pt/1.45 "Segoe UI",sans-serif; page-break-inside:auto; }}
thead {{ display:table-header-group; }}
tr {{ page-break-inside:avoid; }}
th {{ background:var(--navy); color:#fff; text-align:left; padding:2.2mm 2.4mm; font-weight:600; }}
td {{ border:1px solid var(--line); padding:1.8mm 2.2mm; vertical-align:top; }}
tbody tr:nth-child(even) td {{ background:#faf7ef; }}
hr {{ border:0; border-top:1px solid #c7bda9; margin:8mm 0; }}
@media print {{
  html, body {{ background:#fff; }}
  main {{ max-width:none; padding:0 6mm 8mm; }}
  .cover {{ min-height:267mm; margin:-10mm -6mm 0; padding:32mm 20mm 22mm; }}
  .toc {{ padding-top:4mm; }}
  h2 {{ break-before:page; }}
  table, pre, blockquote {{ break-inside:avoid; }}
  a {{ color:#174a8b; }}
}}
</style>
</head>
<body>
<section class="cover">
  <div class="eyebrow">Forge · Autonomy · Delivery · UX · v1.1</div>
  <h1>Forge Autonomous Delivery Review</h1>
  <div class="sub">From a step-approved control plane to a professional software factory</div>
  <div class="badge">Decision brief · 9 December 2026 · v1.1</div>
  <div class="meta">
    <div><b>Prepared for</b><br>Ted Simwa</div>
    <div><b>Version</b><br>1.1</div>
    <div><b>Scope</b><br>Architecture, autonomy, identity, evaluation, security, delivery, operations and Kilo UX</div>
    <div><b>Evidence</b><br>Local audit, 22 tests, 70 repositories, 500-repository screen</div>
  </div>
  <div class="footer">Private working document. v1.1 preserves v1.0 and adds the identity, evaluation, observability, supply-chain, governance and accessibility controls.</div>
</section>
<main>
<section class="toc">
  <h2>Contents</h2>
  <ol>{toc}</ol>
</section>
{body}
</main>
</body>
</html>
"""

html_path = Path(str(BASE)+".html")
html_path.write_text(template, encoding="utf-8")

pdf_path = Path(str(BASE)+".pdf")
with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_page(viewport={"width": 1400, "height": 1000})
    page.goto(html_path.resolve().as_uri(), wait_until="load")
    page.pdf(
        path=str(pdf_path),
        format="A4",
        print_background=True,
        margin={"top": "9mm", "bottom": "10mm", "left": "7mm", "right": "7mm"},
        display_header_footer=True,
        header_template='<div style="font-size:7.5px;color:#6b7280;width:100%;text-align:right;padding:0 9mm;">Forge Autonomous Delivery Review · v1.1 · 9 December 2026</div>',
        footer_template='<div style="font-size:7.5px;color:#6b7280;width:100%;text-align:center;">Page <span class="pageNumber"></span> of <span class="totalPages"></span></div>',
    )
    browser.close()

pages = len(PdfReader(str(pdf_path)).pages)
print(f"markdown={Path(str(BASE)+'.md').stat().st_size} bytes")
print(f"html={html_path.stat().st_size} bytes")
print(f"pdf={pdf_path.stat().st_size} bytes pages={pages}")



