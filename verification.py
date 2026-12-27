import re
import time
from decimal import Decimal
from datetime import datetime, timezone
from urllib.parse import urlsplit
from extraction import generate, Problem
from evidence import circular_context, matched_date, summaries


def compare(left, right):
    """Only subtract simple quantities with exactly matching units."""
    pattern = r"([₹$]?)(-?[0-9]{1,16}(?:\.[0-9]{1,8})?)([% a-zA-Z]*)"
    a, b = (re.fullmatch(pattern, v) for v in (left, right))
    if a and b and (a[1], a[3]) == (b[1], b[3]):
        unit = " percentage points" if a[3].strip() == "%" else a[3]
        return f"{left} − {right} = {a[1]}{Decimal(a[2])-Decimal(b[2])}{unit}"
    return left + " vs " + right

REG = ["sebi.gov.in", "bseindia.com"]
PRIMARY = REG + ["nseindia.com", "rbi.org.in"]
UNAVAILABLE = "Source unavailable"
UNKNOWN = "Unverified"


def read_page(client, url):
    result = client.extract(urls=[url], extract_depth="basic", timeout=25)
    for row in result.get("results", []):
        if row.get("url") == url and row.get("raw_content"):
            return row["raw_content"]
    raise Problem("No readable page. Paste article or video transcript manually.")


def search(client, query, domains):
    try:
        rows = client.search(query=query[:380], include_domains=domains, max_results=3,
            include_raw_content=True, include_answer=False, search_depth="basic", timeout=25)["results"]
        docs = []
        for row in rows:
            url = row["url"]
            p = urlsplit(url)
            if p.scheme != "https" or not any(p.netloc == d or p.netloc.endswith("." + d) for d in domains):
                continue
            if not re.fullmatch(r'[a-zA-Z0-9.-]+', p.netloc) or re.search(r'[\s\\]', url):
                continue
            raw = row.get("raw_content")
            if isinstance(raw, str) and raw.strip():
                docs.append({"url": url, "text": " ".join(raw.split())[:6500]})
        return docs
    except Exception:
        return []


def citation(row, docs, required):
    if not isinstance(row, dict):
        return {}
    i, q = row.get("doc"), row.get("excerpt")
    if type(i) != int or not 0 <= i < len(docs) or not isinstance(q, str) or not 15 <= len(q) <= 900 or q not in docs[i]["text"]:
        return {}
    out = {"source": docs[i]["url"], "excerpt": q}
    for key in required:
        v = row.get(key)
        if not isinstance(v, str) or not v.strip() or v not in q:
            return {}
        out[key] = v
    return out


def note(value):
    if isinstance(value, str) and not re.search(r'https?://|www\.|\[[0-9]+\]', value, re.I):
        return value[:600]
    return ""


def identity(record, docs, handle):
    data = citation(record, docs, ["legal_name", "registration", "category"])
    if not data:
        return {"identity": "No match found" if docs and record == {} else UNAVAILABLE}
    if not re.fullmatch(r'IN[A-Z0-9]{8,15}', data["registration"]):
        return {"identity": UNAVAILABLE}
    dated = citation(record, docs, ["status", "as_of"])
    data.update(status=dated.get("status", UNKNOWN), as_of=dated.get("as_of", ""))
    confirmed = handle and re.search(r'(?<![\w.])(?:@|instagram\.com/)' + re.escape(handle) + r'(?![\w.])', data["excerpt"], re.I) and "instagram" in data["excerpt"].lower()
    data["identity"] = "Confirmed identity" if confirmed else "Record found but identity unconfirmed"
    return data


def registry_candidate(name, docs):
    tokens = re.findall(r"[a-z]{2,}", name.lower())
    if len(tokens) < 2:
        return {}
    found = {}
    for i, doc in enumerate(docs):
        text = doc["text"]
        match = re.search(r"Name ([A-Za-z .&'-]+?) Registration No\. (IN[A-Z0-9]{8,15})", text)
        if not match or text.count(" Registration No. IN") != 1 or "Investment Adviser" not in text:
            continue
        if re.findall(r"[a-z]{2,}", match[1].lower()) != tokens:
            continue
        start = text.find("Investment Adviser")
        q = text[start:match.end()]
        if len(q)>900:
            continue
        found[match[2]] = dict(doc=i, excerpt=q, legal_name=match[1], registration=match[2],
                               category="Investment Adviser")
    return next(iter(found.values())) if len(found)==1 else {}


def assess(cfg, task, payload):
    try:
        return generate(cfg, task, payload)
    except Exception as exc:
        if getattr(exc, "code", None) != 503:
            raise
        time.sleep(2)
        return generate(cfg, task, payload)


def review(cfg, client, creator, handle, claims, tone, language, queries=None):
    name = creator or handle
    reg = search(client, handle.split("_")[0] + " " + name + " intermediary registered number investment adviser distributor", REG) if name else []
    checks = []
    cache = {}
    pool = {}
    for query in dict.fromkeys((queries or [])[:5]):
        for d in search(client, query, PRIMARY):
            pool[d["url"]] = d
    if queries:
        terms = set(re.findall(r"[a-z]{4,}", " ".join(queries).lower()))
        def relevance(d):
            words = set(re.findall(r"[a-z]{4,}", d["text"].lower()))
            return len(terms & words)
        pool = {d["url"]:d for d in sorted(pool.values(), key=relevance, reverse=True)[:6]}
    for c in claims:
        if queries:
            checks.append(list(pool.values()))
            continue
        query = " ".join([c["security"], c["period"], c["metric"], c["quote"][:150], "filing results annual report publication"])
        if query not in cache and len(cache) < 5:
            cache[query] = search(client, query, PRIMARY)
        checks.append(cache.get(query))
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    language_rule = " Write commentary in " + language + ". Keep exact fields verbatim. "
    record = None
    if reg:
        try:
            record = generate(cfg, """Find one unambiguous official registration for the named subject only.
Return {} for no match. Otherwise return {doc:zero-based index,excerpt:literal contiguous text,
legal_name,registration,category,status,as_of}. Each field must be an exact substring of excerpt.
Only populate status and as_of for explicit current status with dated evidence, never infer from validity.
Include Instagram identifier in excerpt if explicitly tied to this registrant.""",
                dict(name=name, handle=handle, docs=reg))
        except Exception:
            pass
    person = identity(record, reg, handle)
    if "registration" not in person and creator:
        candidate = registry_candidate(creator, reg)
        if candidate:
            person = identity(candidate, reg, "")
    if "registration" in person:
        page = next(d["text"] for d in reg if d["url"]==person["source"])
        if page.count(" Registration No. IN")==1:
            date = re.search(r"as on date ([A-Za-z]+ \d+, \d{4})",page)
            term = re.search(r"Validity ([A-Za-z]+ \d+, \d{4} - Perpetual)",page)
            if date:
                person["snapshot"]=date[1]
            if term:
                person["validity"]=term[1]
    subject = person.get("legal_name", name) + " " + person.get("registration", "")
    orders = search(client, subject + " SEBI enforcement order SAT appeal modification revocation stay", REG) if name else []
    later = search(client, subject + " subsequent final order settlement lifted superseded appeal date", REG) if orders else []
    order_docs = list({d["url"]:d for d in orders + later}.values())
    if queries:
        order_docs = [d for d in order_docs if (person.get("registration") and person["registration"] in d["text"])
                      or (handle and handle.lower() in d["text"].lower())]
    payload = dict(tone_quote=tone, subject=subject, order_docs=order_docs,
        items=[dict(index=i, claim=c, docs=[] if queries else d or []) for i, (c, d) in enumerate(zip(claims, checks))])
    if queries:
        payload["shared_documents"]=list(pool.values())
    error = ""
    try:
        answer = assess(cfg, """
Only compare a fact to a primary filing, annual report or regulator publication with identical
entity, metric, units, basis and period. Never treat a target, forecast, suggestion or opinion as fact.
Return {tone:brief cautious analysis of wording only, urgency:boolean,
orders:[{doc,excerpt,date,subject,action,status}],items:[{index,doc,excerpt,date,figure,
relation:"supports"|"contradicts"|"unclear",limitation:brief explanation}]}.
doc is zero-based in that item's docs or order_docs. Never output URLs. excerpt must be one
literal contiguous passage with date and relevant figures. date is publication or order date.
figure is the literal relevant figure with units. Leave unavailable fields empty.
For orders include only exact subject matches, separate each later change, action and status
must be literal substrings, status only if explicit. Do not infer current effect.
If shared_documents exists, all item doc indexes refer to it. Review EVERY claim. For general definitions
use relation "context" only with direct primary support, never to confirm a product or named offering.
Historical rules are context only for current claims. For context the publication date may be elsewhere
in the SAME document. Quote the exact relevant passage, not a paraphrase. If no evidence return
an empty excerpt and explain the missing inputs in limitation. Distinguish projected from realised.
No speculation. Do not repeat advice. No new numbers in explanations.""" + language_rule, payload)
        items = {x["index"]: x for x in answer["items"]}
        events = [citation(o, order_docs, ["date", "subject", "action"]) for o in answer["orders"]]
        for event, o in zip(events, answer["orders"]):
            if event:
                event["status"] = citation(o, order_docs, ["status"]).get("status", UNKNOWN)
        events = [e for e in events if e and (not queries or
                  (person.get("registration") and person["registration"] in e["excerpt"]) or
                  (handle and handle.lower() in e["excerpt"].lower()))]
    except Exception:
        error = "Evidence analysis failed. Findings unavailable."
        answer, items, events = {}, {}, []
    results = []
    corpus = " ".join(c["quote"] for c in claims)
    for i, (claim, docs) in enumerate(zip(claims, checks)):
        item = items.get(i, {})
        proof = citation(item, docs or [], ["date"])
        context = citation(item, docs or [], [])
        if context and not proof and item.get("relation")=="context":
            date = matched_date(item.get("date"),docs[item["doc"]]["text"])
            if date:
                proof = dict(context,date=date)
        figure = citation(item, docs or [], ["date", "figure"])
        verdict = UNKNOWN
        if proof and item.get("relation")=="context" and claim["kind"]=="fact" and not claim["value"]:
            verdict = "General context only"
        if claim["kind"] == "fact" and figure and all(claim[k] and claim[k].casefold() in figure["excerpt"].casefold() for k in ("security", "period", "metric")):
            if item.get("relation") == "supports" and claim["value"] == figure["figure"] and re.search(r'\d', claim["value"]):
                verdict = "Literal match"
            elif item.get("relation") == "contradicts" and claim["value"] and claim["value"] != figure["figure"]:
                verdict = "Possible discrepancy"
        reason = ("Search limit reached" if docs is None else UNAVAILABLE if not docs else
                  "No dated passage accepted" if not proof else note(item.get("limitation")))
        background = circular_context(claim, docs or [], corpus)
        if queries and proof and "structured product" in corpus.lower() and not re.search(
                r"structured product|market.linked debenture", docs[item["doc"]]["text"], re.I):
            proof,figure,verdict,reason = {},{},UNKNOWN,"Source does not establish the same product."
        if background and verdict in (UNKNOWN,"General context only"):
            proof, figure = background, {}
            if not claim["value"]:
                verdict = "General context only"
            reason = "Historical rule for covered issues only. Current eligibility and offering terms remain unverified."
        if claim["kind"] != "fact":
            proof,figure = {},{}
            reason = {"prediction":"Illustrative target or condition. No matching dated term sheet verified.",
                "recommendation":"Creator promotion or suggestion. No endorsement.",
                "disclosure":"Statement from the post. No independent assurance."}.get(claim["kind"],reason)
        calc = ""
        if figure and claim["value"] and verdict != UNKNOWN:
            calc = compare(claim["value"], figure["figure"])
        results.append({**claim, "finding": verdict, "evidence": figure or proof,
                        "comparison": calc, "limitation": reason})
    high = any(r["kind"] != "fact" or r["finding"] != "Literal match" for r in results)
    level = "Very high" if answer.get("urgency") is True or any(r["finding"] == "Possible discrepancy" for r in results) else "High" if high or not results or person["identity"] != "Confirmed identity" or events or person.get("status") in (None, UNKNOWN) or not orders or not later else "Some"
    return dict(checked_utc=stamp, language=language, creator=creator, instagram=handle,
        summaries=summaries(results),
        registration=person, orders=events, order_search=UNAVAILABLE if error or not orders or not later else "Limited search",
        claims=results, tone=note(answer.get("tone")) if tone else "", tone_quote=tone,
        caution=level, error=error)
