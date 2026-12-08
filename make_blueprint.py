from pathlib import Path
import re, csv, html
from markdown_it import MarkdownIt

ROOT=Path(r"D:\Projects\forge")
DOC=ROOT/"docs"
files=[DOC/f"{i:02d}-{name}.md" for i,name in [
(1,"vision-and-principles"),(2,"requirements"),(3,"lifecycle-and-gates"),(4,"architecture"),
(5,"spec-driven-development"),(6,"research-and-question-protocol"),(7,"repository-integration"),
(8,"state-resume-and-checkpointing"),(9,"documentation-and-evidence"),(10,"markitdown-intake"),
(11,"validation-and-pilots"),(12,"roadmap-and-risks")]]
md=MarkdownIt("commonmark",{"html":False,"linkify":True,"typographer":True}).enable("table").enable("strikethrough")

def slug(s):
    s=re.sub(r"<[^>]+>","",s)
    s=html.unescape(s).lower()
    s=re.sub(r"[^a-z0-9]+","-",s).strip("-")
    return s or "section"

parts=[]; toc=[]
for f in files:
    if not f.exists():
        raise SystemExit(f"missing {f}")
    text=f.read_text(encoding="utf-8")
    body=md.render(text)
    # add heading ids and collect toc
    def repl(m):
        level=m.group(1); inner=m.group(2); sid=slug(inner)
        if level=="2": toc.append((sid,re.sub(r"<[^>]+>","",inner)))
        return f'<h{level} id="{sid}">{inner}</h{level}>'
    body=re.sub(r"<h([23])>(.*?)</h\1>",repl,body,flags=re.S)
    parts.append(f'<section class="chapter">{body}</section>')

# matrix summary
mfile=DOC/"repo-integration"/"forge-repo-capability-matrix.csv"
counts={}; mods={}
with mfile.open(encoding="utf-8-sig") as fh:
    for row in csv.DictReader(fh):
        counts[row["forge_decision"]]=counts.get(row["forge_decision"],0)+1
        mods[row["forge_module"]]=mods.get(row["forge_module"],0)+1
count_rows="".join(f"<tr><td>{html.escape(k)}</td><td class='num'>{v}</td></tr>" for k,v in sorted(counts.items(), key=lambda x:-x[1]))
mod_rows="".join(f"<tr><td>{html.escape(k)}</td><td class='num'>{v}</td></tr>" for k,v in sorted(mods.items(), key=lambda x:-x[1]))

cover=f'''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Forge — Requirements and Architecture Blueprint</title>
<style>
:root{{--ink:#17202c;--navy:#0f2039;--navy2:#193458;--gold:#b7862f;--paper:#f5f1e8;--card:#fffdf8;--line:#c9d3df;--blue:#eaf1fa;--muted:#5d6878;--green:#166534;--red:#991b1b}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:12.5px/1.48 Georgia,serif}}
header{{background:linear-gradient(135deg,#0d192b,#1b3155 55%,#3b2a46);color:#fff;padding:38px 30px 30px;border-bottom:5px solid var(--gold)}}
header h1{{margin:0 0 8px;font:700 34px/1.12 Georgia,serif;letter-spacing:-.4px}}header p{{margin:5px 0;color:#dce7f4;max-width:1100px}}
.kicker{{text-transform:uppercase;letter-spacing:.16em;font:700 10px/1.2 Arial,sans-serif;color:#e7c77d}}
.wrap{{max-width:1180px;margin:0 auto;padding:20px}}
h1,h2,h3,h4{{color:var(--navy);font-family:Georgia,serif}}h2{{font-size:21px;margin:30px 0 10px;border-bottom:2px solid var(--gold);padding-bottom:5px}}h3{{font-size:15px;margin:19px 0 6px}}h4{{font-size:13px;margin:14px 0 4px}}
p{{margin:7px 0}}a{{color:#174a8b;text-decoration:none}}a:hover{{text-decoration:underline}}
code,pre{{font-family:Consolas,"Cascadia Mono",monospace}}code{{background:#ece7db;padding:1px 4px;border-radius:3px;font-size:11px}}pre{{background:#0f1b2c;color:#e8eef7;padding:11px 13px;border-left:4px solid var(--gold);overflow:auto;font-size:10.7px;line-height:1.42}}
table{{width:100%;border-collapse:collapse;background:var(--card);font-size:10.8px;line-height:1.37;margin:9px 0}}th{{background:var(--navy);color:#fff;text-align:left;padding:6px;vertical-align:top}}td{{border:1px solid var(--line);padding:5px 6px;vertical-align:top}}tr:nth-child(even) td{{background:var(--blue)}}
.num{{text-align:right;white-space:nowrap}}.toc{{columns:2;column-gap:34px;background:var(--card);border:1px solid var(--line);padding:14px 18px}}.toc a{{display:block;padding:2px 0}}
.box{{background:var(--card);border:1px solid var(--line);border-top:4px solid var(--gold);padding:12px 15px;margin:10px 0}}
.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}}.metric{{background:var(--card);border:1px solid var(--line);padding:10px}}.metric b{{display:block;font-size:20px;color:var(--navy)}}
.small{{font-size:10.5px;color:var(--muted)}}.chapter{{page-break-before:always}}footer{{border-top:1px solid var(--line);margin-top:26px;padding:12px 0;color:var(--muted);font:10.5px Arial,sans-serif}}
@media print{{body{{background:#fff;font-size:9.4px}}header{{padding:18px}}.wrap{{max-width:none;padding:0 8px}}h2{{page-break-after:avoid}}.chapter{{page-break-before:always}}table,pre,.box{{break-inside:avoid}}}}
@media(max-width:900px){{.grid{{grid-template-columns:1fr}}.toc{{columns:1}}}}
</style></head><body><header><div class="kicker">Requirements and architecture blueprint · 8 December 2026</div>
<h1>Forge</h1><p>A research-first, spec-driven engine for taking a software product idea to a production-grade, evidence-backed release — and resuming at any point with full recall.</p>
<p>Single user · Python core · Kilo `/forge` command · local-first · adaptive enterprise lifecycle · full checkpointing · 500-repository capability matrix.</p></header><div class="wrap">'''

toc_html="".join(f'<a href="#{sid}">{html.escape(title)}</a>' for sid,title in toc)
out=[cover,f'<h1>Contents</h1><div class="toc">{toc_html}</div>',
'<div class="box"><p><b>Status.</b> Implemented in Forge 0.1.0. The blueprint remains the design reference; the runtime, CLI, tests and private repository are in place.</p></div>']
out+=parts
out.append(f'''<h1>Appendix A — Repository decision summary</h1><p>The complete 500-row decision set is in <code>docs/repo-integration/forge-repo-capability-matrix.csv</code>. Summary:</p>
<div class="grid"><div class="metric"><b>500</b>repositories assessed</div><div class="metric"><b>{len(counts)}</b>decision classes</div><div class="metric"><b>{len(mods)}</b>Forge modules</div></div>
<table><tr><th>Decision</th><th>Count</th></tr>{count_rows}</table>
<h2>Module distribution</h2><table><tr><th>Forge module</th><th>Repositories mapped</th></tr>{mod_rows}</table>
<h2>Runtime integrations selected for v1</h2><table><tr><th>Repository</th><th>Forge use</th><th>Decision</th></tr>
<tr><td>microsoft/markitdown</td><td>Document intake</td><td>RUNTIME</td></tr>
<tr><td>Graphify-Labs/graphify</td><td>Repository context</td><td>RUNTIME</td></tr>
<tr><td>microsoft/playwright</td><td>Verification evidence</td><td>RUNTIME</td></tr>
<tr><td>tt-a1i/archify</td><td>Diagrams and dossiers</td><td>RUNTIME</td></tr>
<tr><td>github/spec-kit</td><td>Spec interoperability</td><td>INTEROP</td></tr>
<tr><td>Fission-AI/OpenSpec</td><td>Change-delta interoperability</td><td>INTEROP</td></tr></table>
<h1>Appendix B — Sources</h1>
<ul>
<li>ISO/IEC/IEEE 12207:2026, Software life cycle processes — <a href="https://www.iso.org/standard/90219.html">iso.org/standard/90219.html</a></li>
<li>ISO/IEC/IEEE 15288:2023 — <a href="https://www.iso.org/standard/81702.html">iso.org/standard/81702.html</a></li>
<li>Google SRE, Production Readiness Review — <a href="https://sre.google/sre-book/evolving-sre-engagement-model">sre.google</a></li>
<li>Google SRE launch checklist — <a href="https://sre.google/sre-book/launch-checklist">sre.google/sre-book/launch-checklist</a></li>
<li>Stage-Gate idea-to-launch model — <a href="https://onlinelibrary.wiley.com/doi/full/10.1002/9781444316568.wiem05014">Wiley</a></li>
<li>Microsoft, Spec-Driven Development — <a href="https://developer.microsoft.com/blog/spec-driven-development-ai-native-engineering">developer.microsoft.com</a></li>
<li>AI-DLC, executable specifications before generated code — <a href="https://builder.aws.com/content/39JQkFAR7GEN9jCF0Wt9J3KYkwp/ai-dlc-put-executable-specifications-before-generated-code">AWS Builder</a></li>
<li>Microsoft Durable Agents patterns — <a href="https://learn.microsoft.com/en-us/azure/durable-task/sdks/durable-agents-patterns">learn.microsoft.com</a></li>
<li>MarkItDown — <a href="https://github.com/microsoft/markitdown">github.com/microsoft/markitdown</a></li>
<li>MarkItDown format matrix — <a href="https://markitdown.dev/formats">markitdown.dev/formats</a></li>
<li>Biashara source — local MarkItDown extraction of <code>13-projects-and-shipped-systems.pdf</code></li>
<li>Top 500 landscape — <code>D:\\Projects\\trending-github-projects\\repo-landscape-2026</code></li>
</ul>
<p class="small">Generated from the Forge Markdown blueprint on 8 December 2026. Forge 0.1.0 implementation is in this repository.</p>
<footer>Forge · Requirements and Architecture Blueprint · Implemented 0.1.0 · 8 December 2026</footer></div></body></html>''')
Path(DOC/"forge-blueprint.html").write_text("".join(out),encoding="utf-8")
print("html",(DOC/"forge-blueprint.html").stat().st_size,"toc",len(toc))
