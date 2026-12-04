from pathlib import Path
import re, html
import markdown
R=Path(__file__).resolve().parent.parent
css='''body{font:16px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#203a30;max-width:1140px;margin:45px auto;padding:0 30px 80px;background:#fafcfb}h1{font-size:32px;line-height:1.2}h2{margin-top:45px;padding-top:15px;border-top:1px solid #dce7df}h3{margin-top:30px}a{color:#176b56}table{border-collapse:collapse;width:100%;font-size:13px;display:block;overflow:auto}th,td{border:1px solid #d7e1d9;padding:11px;vertical-align:top}th{background:#edf4ef}img{max-width:100%;height:auto;background:white;border:1px solid #d9e4dc;border-radius:8px;padding:12px}pre{overflow:auto;background:#eef3ef;padding:18px;border-radius:8px;font-size:13px}code{font-size:.9em}.top{display:flex;gap:24px;padding:15px 0;border-bottom:1px solid #dbe6df;font-size:14px}.intro{background:#e8f2eb;padding:24px;border-radius:12px}.tiles{display:grid;grid-template-columns:1fr 1fr;gap:16px}.tile{display:block;background:white;border:1px solid #d9e6dc;border-radius:10px;padding:20px;text-decoration:none}.tile strong{display:block;font-size:18px}.tile span{color:#657b6a;font-size:14px}.tag{font-size:12px;text-transform:uppercase;letter-spacing:2px;color:#718979}li{margin:7px 0}@media(max-width:700px){body{padding:0 15px}.tiles{grid-template-columns:1fr}}@media print{body{background:white;margin:0;padding:0;font-size:11px;max-width:none}.top{display:none}h2,h3{break-after:avoid}img,pre,tr{break-inside:avoid}img{max-height:240mm}a{color:inherit}}'''
(R/'docs.css').write_text(css, encoding='utf-8')
def doc(source):
 rel='../' if source.parent != R else ''
 t=source.read_text();t=re.sub(r'(?<=\()([^\n)]+)\.md(?=\))',r'\1.html',t)
 body=markdown.markdown(t,extensions=['tables','fenced_code'])
 # Each diagram is also available at natural SVG size.
 body=re.sub(r'<img alt="([^"]*)" src="([^"]+)" />',r'<a href="\2" title="Открыть схему в полном размере"><img alt="\1" src="\2" /></a>',body)
 out='<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>StudyTask · '+html.escape(source.stem)+'</title><link rel="stylesheet" href="'+rel+'docs.css"></head><body><nav class="top"><a href="'+rel+'index.html">← Весь комплект</a><a href="'+rel+'prototype/index.html">Прототип</a><a href="'+rel+'wireframes/index.html">Wireframe</a></nav>'+body+'</body></html>'
 source.with_suffix('.html').write_text(out)
for f in R.glob('*.md'):doc(f)
for f in (R/'adr').glob('*.md'):doc(f)

for f in (R/'checks').glob('*.md'):doc(f)
