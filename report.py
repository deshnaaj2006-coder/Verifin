"""Standalone, script-free, escaped HTML report."""
from html import escape
from urllib.parse import urlsplit
from verification import PRIMARY


def render(r):
    def e(x):
        return escape(str(x)).replace("\n","<br>")

    def fields(obj):
        html = ""
        for k,v in obj.items():
            if not v or k=="ids":
                continue
            text = e(v)
            if k=="source":
                u=urlsplit(v)
                if u.scheme=="https" and any(u.netloc==d or u.netloc.endswith("."+d) for d in PRIMARY):
                    text=f'<a href="{text}" rel="noreferrer">{text}</a>'
            html+=f"<dt>{e(k.replace('_',' ').title())}</dt><dd>{text}</dd>"
        return "<dl>"+html+"</dl>"

    css = """body{font:16px/1.55 system-ui;background:#f3f7f6;color:#133341;margin:4% auto;max-width:820px;padding:0 4%;overflow-wrap:anywhere}
    header,section,details{padding:22px;border-radius:18px;background:white;margin:14px 0}
    header{background:#103c43;color:white}b{color:#ffc989}h1,h2,h3{margin:0 0 .4em}
    dt{font-size:.85rem;color:#116c62;font-weight:bold}dd{margin:0 0 9px}a{color:#05675f}
    summary{cursor:pointer} @media print{section{break-inside:avoid}header{color:black}}"""
    html = '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>FinVerify report</title><style>'+css+'</style>'
    html += f'<header>FINVERIFY · {e(r["checked_utc"])}<h1>{e(r["creator"] or "Claim review")}</h1>{e(r["url"])}<p><b>Caution Meter · {e(r["caution"])}</b></p>{e(r["notice"])}</header>'
    html += '<section>'+fields({k:r.get(k) for k in ["instagram","posted","error","warnings","tone","tone_quote"]})+fields(r.get("summaries",{}))+'</section>'
    html += '<section><h2>Registration</h2>'+fields(r["registration"])+'<h2>Enforcement</h2>'+e(r["order_search"])
    html += ("".join(fields(x) for x in r["orders"]) or " · No attributable order established. Current status and subsequent changes unresolved.")+'</section>'
    for i,c in enumerate(r["claims"],1):
        html+=f'<section><h3>{i} · {e(c.get("topic") or c["kind"])}</h3>'+fields({k:v for k,v in c.items() if k not in ("topic","evidence")})+fields(c["evidence"])+'</section>'
    return html+'<details><summary>Original inputs</summary>'+fields(dict(transcript=r["transcript"],caption=r.get("caption","")))+'</details>'
