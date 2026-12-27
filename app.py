import json
import re
from datetime import datetime, timezone
from threading import Lock
import streamlit as st
from tavily import TavilyClient
from extraction import validate, upload, reel, extract, Problem
from verification import review, read_page
from reels import analyze
from report import render

st.set_page_config(page_title="FinVerify", page_icon="🔎", layout="centered")
st.markdown("""<style>
.block-container{max-width:850px;padding-top:3rem}
.hero{background:linear-gradient(115deg,#09263c,#00675e);border-radius:22px;
padding:clamp(18px,5vw,38px);color:white;margin-bottom:20px}
.hero b{font-size:2.35rem;letter-spacing:-1.6px}.hero small{letter-spacing:2px;color:#99eed8}
.hero p{margin:6px 0 0} [data-testid=stText]{white-space:pre-wrap;overflow-wrap:anywhere}
</style><div class="hero"><small>INDIA &nbsp; / &nbsp; INVESTOR RESEARCH</small><br>
<b>FinVerify</b><p>What was said? What do the records show?</p></div>""", unsafe_allow_html=True)

try:
    cfg = st.secrets.to_dict()
except Exception:
    cfg = {}
state = st.session_state
state.setdefault("history", [])
state.setdefault("runs", 0)
limit = min(3, max(0, int(cfg.get("MAX_RUNS", 1))))
enabled = cfg.get("ENABLE_LIVE") is True


@st.cache_resource
def shared_counter():
    return Lock(), {"day": None, "attempts": 0}


def reserve_attempt():
    lock, counter = shared_counter()
    today = datetime.now(timezone.utc).date()
    with lock:
        if counter["day"] != today:
            counter.update(day=today, attempts=0)
        if counter["attempts"] >= int(cfg.get("DAILY_RUNS", 5)):
            raise Problem("Server daily limit reached. Try again tomorrow.")
        counter["attempts"] += 1
if not enabled:
    st.info("Live checks are off. Configure .streamlit/secrets.toml locally. Never paste keys into this form.")
prefill = ""
try:
    kind, candidate = validate(st.query_params.get("reel",""))
    if kind == "Instagram":
        prefill = candidate
except Problem:
    st.warning("Invalid incoming reel link.")
with st.form("verify"):
    language = st.selectbox("Report language", ["Simple English", "हिन्दी", "Hinglish"])
    url = st.text_input("Public URL", value=prefill, placeholder="Instagram Reel, YouTube video or article", max_chars=1500)
    creator = st.text_input("Creator name (optional)", max_chars=100)
    body = st.text_area("Transcript or pasted text", placeholder="Paste here to skip URL extraction. For YouTube, paste captions for spoken claims.", max_chars=16000)
    transcript = st.file_uploader("Transcript · UTF-8", type=["txt"])
    caption = st.text_area("Manual caption (optional, skips URL retrieval)", max_chars=16000)
    photo = st.file_uploader("Screenshot · optional", type=["jpg", "jpeg", "png"])
    st.caption("Only public content. Inputs may go to Gemini, Tavily and Apify. Screenshot text may contain OCR errors. One item per run.")
    consent = st.checkbox("I have permission to submit this public content for one check using the server’s API quota.")
    submitted = st.form_submit_button("Verify", type="primary", use_container_width=True)
budget = st.empty()
success = False
if submitted:
    stage = "Input"
    try:
        kind, link = validate(url.strip())
        if transcript:
            body += "\n" + upload(transcript.getvalue(), transcript.name)
        photo = upload(photo.getvalue(), photo.name) if photo else None
        body = body.strip()
        if len(body) > 16000 or not (body or photo or link or caption):
            raise Problem("Provide a URL, screenshot or up to 16,000 characters.")
        if not consent or not enabled or state.runs >= limit:
            raise Problem("Check approval, live settings and session limit.")
        if not all(cfg.get(k) for k in ("GEMINI_MODEL", "GEMINI_API_KEY", "TAVILY_API_KEY")):
            raise Problem("Configure Gemini and Tavily in local secrets.")
        reserve_attempt()
        state.runs += 1
        with st.spinner("Reading input and checking primary sources…"):
            client = TavilyClient(api_key=cfg["TAVILY_API_KEY"])
            handle = ""
            origin = "Manual"
            row = None
            if caption or (kind=="Instagram" and body):
                row = dict(url=link, transcript=body, caption=caption)
            elif not body and link:
                stage = kind + " retrieval"
                origin = kind
                if kind == "Instagram":
                    row = reel(cfg, link, metadata=True)
                else:
                    body = read_page(client, link)
            stage = "Gemini extraction"
            if row:
                report = analyze(cfg, client, row, creator.strip(), language, photo)
                report["origin"] = origin
            else:
                body, claims, tone = extract(cfg, body, photo)
                stage = "Evidence review"
                report = review(cfg, client, creator.strip(), handle, claims, tone, language)
                report.update(url=link, origin=origin, screenshot=bool(photo), transcript=body)
            state.history.insert(0, report)
            success = True
    except Problem as exc:
        st.error(str(exc))
    except Exception as exc:
        st.error(f"{stage} failed ({type(exc).__name__}). Check configuration and usage. Try manual input.")
    if state.history and not success:
        st.warning("Previous session report below.")

budget.caption(f"Session runs remaining · {limit-state.runs}   /   Up to 8 searches, 1 page extraction, 4 Gemini calls plus one retry on temporary failure and 1 Actor run per check.")
if not state.history:
    st.stop()
r = st.selectbox("Session reports", state.history, format_func=lambda x: x["checked_utc"], key=f"history{len(state.history)}")
lang = ["Simple English", "हिन्दी", "Hinglish"].index(r["language"])


def t(en, hi, mix):
    return (en, hi, mix)[lang]


labels = {
    "review": t("Review needed","समीक्षा आवश्यक","Review zaroori"),
    "disclosure": t("Disclosure","खुलासा","Disclosure"),
    "General context only": t("General context only","केवल सामान्य संदर्भ","Sirf general context"),
    "No dated passage accepted": t("No dated passage accepted", "तारीख सहित प्रमाण नहीं मिला", "Date ke saath proof nahi mila"),
    "Search limit reached": t("Search limit reached", "खोज सीमा पूरी", "Search limit poori"),
    "Limited search": t("Limited search", "सीमित खोज", "Limited khoj"),
    "Confirmed identity": t("Confirmed identity", "पहचान पुष्ट", "Pehchaan confirm"),
    "Record found but identity unconfirmed": t("Record found but identity unconfirmed", "रिकॉर्ड मिला, पहचान अपुष्ट", "Record mila, pehchaan confirm nahi"),
    "No match found": t("No match found", "मिलान नहीं मिला", "Match nahi mila"),
    "Source unavailable": t("Source unavailable", "स्रोत उपलब्ध नहीं", "Source nahi mila"),
    "Unverified": t("Unverified", "अपुष्ट", "Verify nahi hua"),
    "Literal match": t("Literal match", "आंकड़े का शाब्दिक मिलान", "Figure ka literal match"),
    "Possible discrepancy": t("Possible discrepancy", "संभावित अंतर", "Mumkin antar"),
    "fact": t("Fact claim", "तथ्य का दावा", "Fact ka daava"),
    "prediction": t("Prediction", "पूर्वानुमान", "Anumaan"),
    "recommendation": t("Recommendation quoted", "वक्ता की सलाह", "Speaker ki salaah"),
}
sections = {}
warning = t("Broker registration alone does not establish advisory authority. Search coverage is partial. Check current status, appeals and later changes directly. Targets are predictions. No investment advice.",
"ब्रोकर का पंजीकरण अपने आप सलाह की अनुमति नहीं देता। खोज सीमित है। वर्तमान स्थिति, अपील और बाद के बदलाव सीधे जाँचें। लक्ष्य अनुमान हैं। यह निवेश सलाह नहीं है।",
"Broker registration se advisory permission confirm nahi hoti. Search limited hai. Current status, appeal aur changes khud check karein. Targets anumaan hain. Yeh investment advice nahi hai.")
st.divider()
st.caption(r["origin"] + " · " + (r["url"] or "Pasted input"))
st.text(" · ".join(filter(None,[r["creator"],"@"+r["instagram"] if r["instagram"] else "",r.get("posted")])))
for issue in r.get("warnings",[]):
    st.warning(issue)
if r["error"]:
    st.error(r["error"])
if r["origin"] == "YouTube":
    st.warning("Page text only. Spoken content and captions are not guaranteed.")
level = r["caution"]
st.subheader("Caution Meter · " + level)
st.caption(t("Urgency or conflicting figures raise caution. Missing evidence, predictions and identity gaps also matter.",
"जल्दबाज़ी, अलग आंकड़े, अधूरे प्रमाण, अनुमान और अपुष्ट पहचान सावधानी बढ़ाते हैं।",
"Jaldi ka pressure, alag figures, missing proof, predictions aur unclear identity caution badhate hain."))
st.info(warning)


def section(title, value):
    sections[title] = value
    with st.container(border=True):
        st.subheader(title)
        st.text(value)


def fields(data):
    names = dict(zip("quote security metric period value comparison limitation source excerpt date figure legal_name registration category status as_of identity subject action".split(),
        t("Quote|Security|Metric|Period|Value|Calculation|Limit|Source|Excerpt|Date|Figure|Legal name|Registration|Category|Status|As of|Identity|Subject|Action",
          "कथन|प्रतिभूति|माप|अवधि|मूल्य|गणना|सीमा|स्रोत|अंश|तिथि|आंकड़ा|कानूनी नाम|पंजीकरण|श्रेणी|स्थिति|तिथि तक|पहचान|विषय|कार्रवाई",
          "Bayaan|Security|Metric|Samay|Value|Hisaab|Seema|Source|Ansh|Date|Figure|Legal naam|Registration|Category|Status|Kab tak|Pehchaan|Subject|Action").split("|")))
    return "\n".join(names.get(k, k) + " · " + labels.get(v, v) for k, v in data.items() if v)
 


for key,summary in r.get("summaries",{}).items():
    if summary:
        section({"english":"Simple English","hindi":"हिन्दी","hinglish":"Hinglish"}[key],summary)
section(t("Speaker tone", "बोलने का अंदाज़", "Speaker ka tone"),
        (r["tone"] or labels["Unverified"]) + "\n" + r["tone_quote"])
section(t("Registration", "पंजीकरण", "Registration aur pehchaan"), fields(r["registration"]))
section(t("Enforcement orders", "नियामक आदेश", "Regulator ke orders"),
        labels.get(r["order_search"], r["order_search"]) + "\n" +
        ("\n\n".join(map(fields, r["orders"])) or labels["Unverified"]) +
        "\n" + t("Candidate name matches only.", "केवल संभावित नाम मिलान।", "Sirf naam ka possible match."))
if not r["claims"]:
    st.warning("No grounded claims extracted. Review the input.")
for i, c in enumerate(r["claims"], 1):
    title = f"{i} · " + labels[c["kind"]] + " · " + labels[c["finding"]]
    section(title, c.get("topic","") + "\n" + fields({k: c[k] or "—" for k in ("quote", "security", "metric", "period", "value", "comparison", "limitation")}) + "\n" + fields(c["evidence"]))
    if c["evidence"].get("source"):
        st.link_button("Open primary source", c["evidence"]["source"])
with st.expander("Review input"):
    st.text(r["transcript"])
    if r.get("caption"):
        st.text("Caption\n" + r["caption"])
export = dict(r, notice=warning, rendered=sections)
st.download_button("Download readable report · HTML", render(export).encode(), "FinVerify.html", "text/html")
st.download_button("Download report · JSON", json.dumps(export, ensure_ascii=False, indent=2).encode(),
                   "FinVerify.json", "application/json")
st.subheader(t("Ask this report", "रिपोर्ट से पूछें", "Report se poochhein"))
st.caption("Search by claim number, topic, name or keyword. Answers quote matching sections only.")
question = st.chat_input("Ask about evidence, registration, orders or tone", max_chars=200)
if question:
    with st.chat_message("user"):
        st.text(question)
    with st.chat_message("assistant"):
        words = set(re.findall(r"[\w\u0900-\u097f]+", question.casefold())) - set("what is the of about a and this are for was hai kya ki का है क्या".split())
        ranked = sorted(((len(words & set(re.findall(r"[\w\u0900-\u097f]+", (k+" "+v).casefold()))), k, v)
                        for k, v in sections.items()), reverse=True)
        if not ranked[0][0]:
            st.text(t("Not found in this report.", "रिपोर्ट में नहीं मिला।", "Report mein nahi mila."))
        for score, title, value in ranked[:2]:
            if score:
                st.text(title + "\n" + value)
