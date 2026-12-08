# 10. MarkItDown intake

## 10.1 Status

MarkItDown is installed on this machine and is the default document-to-Markdown intake for Forge and for Kilo work that needs to read documents.

| Item | Value |
|---|---|
| Package | `markitdown` 0.1.6 |
| Extra | `pdf,docx,xlsx,pptx` |
| Import | `from markitdown import MarkItDown` |
| Executable | `C:\Users\Ted Simwa\AppData\Roaming\Python\Python312\Scripts\markitdown.exe` |
| PATH shim | `C:\Users\Ted Simwa\AppData\Roaming\npm\markitdown.cmd` |
| MCP executable | `...\Python312\Scripts\markitdown-mcp.exe` |

## 10.2 Supported input

MarkItDown converts:

- PDF;
- Word `.docx`;
- Excel `.xlsx` and `.xls`;
- PowerPoint `.pptx`;
- HTML;
- CSV, JSON, XML and plain text;
- EPUB;
- ZIP archives;
- Outlook `.msg`;
- Jupyter notebooks;
- RSS/Atom;
- images (metadata; OCR requires a plugin or cloud service);
- audio (basic transcription; may require external tooling).

Unsupported or weak formats:

- legacy `.doc`, `.ppt`, `.odt`, `.odp`, `.ods` — convert with LibreOffice first;
- scanned PDFs — no local OCR in the core converter;
- PDF tables and headings — extraction quality varies;
- PDF/PowerPoint hyperlinks are often lost;
- images other than JPEG/PNG may be refused.

## 10.3 Forge policy

1. Every document input is converted to Markdown before analysis.
2. The original file is stored unchanged in `.forge/inputs/`.
3. The converted Markdown, converter version, source path, timestamp and content hash are recorded.
4. The agent may read the Markdown, not the binary, unless a fallback converter is required.
5. If the document is scanned or structure-heavy, use Docling or MinerU as a fallback and record which converter was used.
6. MarkItDown is never pointed at an untrusted URL without fetching through a controlled, validated path.
7. Image captioning and speech transcription that call hosted services require explicit network approval.

## 10.4 Command forms

```powershell
# CLI
markitdown "C:\path\document.pdf" -o "D:\Projects\forge-projects\demo\.forge\inputs\document.md"

# Python
python -c "from markitdown import MarkItDown; print(MarkItDown().convert('document.pdf').text_content)"
```

Forge uses the Python API through `adapters/markitdown_adapter.py`, with narrow conversion functions and explicit error handling.

## 10.5 Security

MarkItDown performs I/O with the privileges of the current process. It can read any file or URL the process can access. Forge therefore:

- accepts local paths only from the user or approved project folders;
- validates path containment;
- does not pass arbitrary URLs;
- runs conversion in a subprocess with a timeout for large files;
- never logs document contents into global logs;
- strips macro-bearing Office files from execution paths; conversion only.

## 10.6 Limitations and fallback

MarkItDown is fast and lightweight but not a high-fidelity PDF layout engine. Use:

- MarkItDown for clean text, Word, HTML, Excel, CSV and routine PDFs;
- Docling for table-heavy or layout-sensitive PDFs;
- MinerU for complex/scanned documents;
- OCR plugins only with explicit approval.

Every fallback is recorded as a provenance event.

## 10.7 Verification evidence

| Check | Result |
|---|---|
| `python -c "from markitdown import MarkItDown"` | OK |
| `markitdown --version` | 0.1.6 |
| Biashara extraction | `docs/context/13-projects-and-shipped-systems.md`, 89,030 bytes |
| LLM-readable output | Markdown with headings, lists and tables preserved where source permits |
| Network | Local conversion; no network by default |
