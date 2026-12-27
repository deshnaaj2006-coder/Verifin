"""Extract dated regulatory context from raw documents. Never infer current terms."""
import re
from datetime import datetime


def circular_context(claim, docs, corpus):
    if claim["kind"] != "fact" or not re.search(r"structured products?|market.linked debentures?",corpus,re.I):
        return {}
    subject = (claim.get("topic","")+" "+claim["security"]+" "+claim["metric"]).lower()
    if "minimum" in subject or "ticket" in subject:
        pattern = r"Minimum Ticket Size: .{1,550}?in any issue\."
    elif re.search(r"\bstock\b|equity.linked",subject):
        pattern = r"Since such returns are linked .{1,260}?stock linked debentures etc\."
    elif re.search(r"nifty|indices|index|definition|introduction to structured|underlying asset|linked to something else",subject):
        pattern = r"These guidelines shall be applicable to .{1,520}?securities/ indices\."
    else:
        return {}
    for doc in docs:
        text = doc["text"]
        if "Securities and Exchange Board of India" not in text[:500] or "CIRCULAR" not in text[:500]:
            continue
        date = re.search(r"[A-Z][a-z]+ \d{1,2}, 20\d\d",text[:400])
        q = re.search(pattern,text,re.I)
        if date and q:
            proof = dict(source=doc["url"],date=date[0],excerpt=q[0])
            amount = re.search(r"Rs\.\s*\d+\s*lakh",q[0],re.I)
            if amount:
                proof["figure"]=amount[0]
            return proof
    return {}


def matched_date(value, text):
    if not isinstance(value,str) or not re.search(r"\b(?:19|20)\d\d\b",value):
        return ""
    if value in text:
        return value
    try:
        d=datetime.strptime(value,"%Y-%m-%d")
    except ValueError:
        return ""
    for fmt in ("%B %d, %Y","%b %d, %Y","%d %B %Y"):
        for token in (d.strftime(fmt),d.strftime(fmt).replace(" 0"," ")):
            if token in text:
                return token
    return ""


def summaries(results):
    n = sum(c["finding"]=="Unverified" for c in results)
    context = sum(c["finding"]=="General context only" for c in results)
    return dict(english=f"{n} items remain unverified. {context} have only general background evidence. An illustration does not establish a guaranteed return.",
        hindi=f"{n} कथनों की पुष्टि नहीं हुई। {context} के लिए केवल सामान्य जानकारी मिली। उदाहरण से रिटर्न की गारंटी नहीं मिलती।",
        hinglish=f"{n} baatein verify nahi hui. {context} ke liye sirf general context mila. Example se return guarantee nahi hota.")


def tone_summary(row,report,language):
    body = row.get("transcript","")+"\n"+row.get("caption","")
    promo = re.search(r"[^.!?\n]*(?:follow us|subscribe|explore the|sign up|join us|फॉलो)[^.!?\n]*",body,re.I)
    if promo:
        report["tone_quote"]=promo[0].strip()
        report["tone"]={"हिन्दी":"प्रचार की भाषा है। वक्ता दर्शकों से जुड़ने को कहता है।",
                        "Hinglish":"Promotional wording hai. Speaker audience ko engage kar raha hai."}.get(
                        language,"Promotional wording. The creator invites viewers to engage. Text only, not vocal delivery.")
    elif "brief cautious analysis" in report["tone"].lower():
        report["tone"]=""
