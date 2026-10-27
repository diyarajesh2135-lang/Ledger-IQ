from pathlib import Path
p=Path(__file__).resolve().parent / "client" / "src" / "pages" / "CopilotPage.tsx"
s=p.read_text()
old='{doc.chunk_count} chunks · {doc.file_type}'
new='{doc.chunk_count ? `${doc.chunk_count} chunks` : "Uploaded"} · {doc.file_type}'
if old not in s: raise SystemExit('target not found')
p.write_text(s.replace(old,new))
