"""Reel-only pipeline shared by the web form and local replay."""
import re
from decimal import Decimal
from extraction import Problem, generate
from verification import review, note
from evidence import tone_summary


def passages(row):
    parts = {}
    for key in ("transcript", "caption", "screenshot"):
        body = row.get(key, "")
        if not isinstance(body, str) or len(body) > 16000:
            raise Problem("Each source must contain at most 16,000 characters.")
        for text in re.split(r"(?<=[.!?।])\s+|\n+", body):
            if text.strip():
                parts[str(len(parts)+1)] = [key, text.strip()]
    if not parts:
        raise Problem("No readable reel content.")
    return parts


TASK = """
Input is a numbered list of passages from ONE reel, with separate transcript and caption.
Return a JSON object {claims:[{kind,ids,topic,security,period,value,metric}],queries:[string],
tone_id,nonclaims:[ids]}. For EVERY passage account for all distinct propositions.
kind is fact, prediction (including ANY projected payout), recommendation (including promotional
calls to action), or disclosure. ids is an array of supporting passage numbers.
Use the caption to recover missing words but keep conflicting versions as separate claims.
Merge true duplicates using ids from BOTH sources. Separate historical access, amounts,
present access, eligibility, definitions, each example or listed underlying instrument separately,
each hypothetical payoff and its conditions, disclaimers, brand claims and promotions.
Do not treat a broken fragment as a standalone projection when the caption completes it.
For topic give a short neutral description in the requested language. Avoid new numbers.
security,period,value,metric must each be a literal substring from a cited passage or empty.
Include all principal numerical ranges and units in value. No advice or URLs.
nonclaims is a flat array of passage numbers for greetings, pure questions, hashtags & filler only.
tone_id is one representative passage number. Provide up to five concise English search queries
covering all topics, prioritizing primary SEBI definitions, relevant product synonyms,
historical/current minimum investment, exchange term sheets, benchmarks and illustrative payouts.
"""


def assemble(parts, answer):
    claims, covered, seen = [], set(), set()
    for item in answer.get("claims", []):
        if not isinstance(item, dict) or item.get("kind") not in ("fact","prediction","recommendation","disclosure"):
            continue
        ids = list(dict.fromkeys(str(i) for i in item.get("ids", []) if str(i) in parts))
        if not ids:
            continue
        quotes = [parts[i][1] for i in ids]
        fields = {}
        for k in ("security", "period", "value", "metric"):
            v = item.get(k)
            fields[k] = v if isinstance(v, str) and any(v in q for q in quotes) else ""
        topic = note(item.get("topic"))
        signature = (tuple(sorted(ids)), item["kind"], topic, *fields.values())
        if signature in seen:
            continue
        seen.add(signature)
        covered.update(ids)
        claims.append(dict(kind=item["kind"], topic=topic, quote="\n".join(
            f"{parts[i][0].title()} · {parts[i][1]}" for i in ids), ids=ids, **fields))
    skipped = {str(i) for i in answer.get("nonclaims", [])}
    for i, (origin, q) in parts.items():
        if re.fullmatch(r"(?:#\w+\s*)+",q):
            continue
        if i not in covered and (i not in skipped or re.search(r"\d|%|₹", q)):
            claims.append(dict(kind="review", topic="Unclassified passage", ids=[i],
                quote=f"{origin.title()} · {q}", security="", period="", value="", metric=""))
    return claims


def range_difference(c):
    if c["kind"] != "prediction":
        return ""
    for line in c["quote"].splitlines():
        ranges = re.findall(r"(?<![\d.-])(\d{1,3}(?:\.\d+)?)%?\s*[-–]\s*(\d{1,3}(?:\.\d+)?)%", line)
        if len(ranges) == 2 and re.search("market|benchmark|index", line, re.I):
            (a,b),(x,y) = ranges
            if Decimal(a)<=Decimal(b) and Decimal(x)<=Decimal(y):
                return (f"{a} − {y} = {Decimal(a)-Decimal(y)}; {b} − {x} = {Decimal(b)-Decimal(x)} "
                        "percentage points (first range minus second, assuming equal periods, illustrative only)")
    return ""


def analyze(cfg, client, row, creator="", language="Simple English", photo=None):
    row = dict(row)
    if photo:
        row["screenshot"] = generate(cfg, 'Transcribe visible text only as {"text":string}.', {}, photo)["text"]
        if not row["screenshot"].strip():
            raise Problem("Unreadable screenshot.")
    parts = passages(row)
    data = dict(passages=parts, language=language)
    issues = []
    try:
        result = generate(cfg, TASK, data)
        claims = assemble(parts, result)
    except Exception as e:
        issues.append("First extraction failed (" + type(e).__name__ + ").")
        result, claims = {}, []
    if not photo:
        try:
            audit = generate(cfg, TASK + """
Audit the proposed inventory against every original passage. Return a COMPLETE corrected
inventory including all existing valid claims plus omissions. In particular split every
list into distinct claims and preserve distinct numerical conditions and time periods.""",
                dict(data, proposed=result))
            revised = assemble(parts, audit)
            def quality(items):
                return (sum(c["kind"]!="review" for c in items), -sum(c["kind"]=="review" for c in items))
            if quality(revised) >= quality(claims):
                result, claims = audit, revised
        except Exception as e:
            issues.append("Coverage audit failed (" + type(e).__name__ + ").")
    if not claims:
        raise Problem("No claims extracted. Check the input or Gemini quota.")
    checks = [q for q in result.get("queries", []) if isinstance(q,str) and note(q) and len(q)<=380][:5]
    tone = parts.get(str(result.get("tone_id")), ["",""])[1]
    report = review(cfg, client, creator or row.get("ownerFullName",""), row.get("ownerUsername",""),
                    claims, tone, language, queries=checks)
    tone_summary(row,report,language)
    for c in report["claims"]:
        c["comparison"] = range_difference(c) or c["comparison"]
    if any(c["kind"]=="review" for c in claims):
        issues.append("Some passages need manual classification.")
    for key in ("transcript","caption"):
        if not row.get(key):
            issues.append(key.title()+" missing.")
    report.update(url=row.get("url",""), origin="Instagram", posted=row.get("postedAt",""),
                  transcript=row.get("transcript",""), caption=row.get("caption",""),
                  screenshot=row.get("screenshot",""), warnings=issues,
                  notice="Limited search. Name matches do not establish account ownership. Broker registration alone does not establish advisory authority. Check subsequent orders. Targets are illustrative. No investment advice.")
    return report
