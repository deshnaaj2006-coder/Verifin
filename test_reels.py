import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from extraction import parse_reel, Problem
from reels import assemble, passages, range_difference
from evidence import matched_date
from verification import assess

URL="https://www.instagram.com/reel/Dgpw3g-NhnQ/"


class ReelTests(unittest.TestCase):
    def test_caption_only(self):
        r=parse_reel([{"caption":"A","url":URL}], URL, metadata=True)
        self.assertEqual(r["caption"],"A")
        with self.assertRaises(Problem):
            parse_reel([{"caption":"A","url":URL.replace("Dgp","ABC")}], URL,metadata=True)

    def test_provenance(self):
        parts=passages(dict(transcript="A. B.",caption="C. D 10%. #Nifty50"))
        claims=assemble(parts,dict(claims=[dict(kind="prediction",ids=[1,3,900],value="fake")],nonclaims=[2,4]))
        self.assertEqual(len(claims),2)
        self.assertEqual(claims[0]["quote"],"Transcript · A.\nCaption · C.")
        self.assertFalse(claims[0]["value"])
        self.assertEqual(claims[1]["kind"],"review")

    def test_range(self):
        result=range_difference(dict(kind="prediction",quote="Target 12–15% if market returns 5-7%"))
        self.assertIn("12 − 7 = 5",result)
        self.assertIn("15 − 5 = 10",result)

    def test_date(self):
        self.assertEqual(matched_date("2011-09-28","September 28, 2011"),"September 28, 2011")
        self.assertFalse(matched_date("2011-09-28","September 29, 2011"))

    @patch("verification.time.sleep")
    @patch("verification.generate")
    def test_retry(self, model, sleep):
        err=RuntimeError()
        err.code=503
        model.side_effect=[err,{}]
        self.assertEqual(assess({},"",{}),{})
        self.assertEqual(model.call_count,2)

    @patch("extraction.reel")
    @patch("reels.generate")
    @patch("verification.generate")
    @patch("tavily.TavilyClient")
    def test_handoff(self, tavily, decision, inventory, actor):
        actor.return_value=dict(url=URL,caption="Potential 15%.",transcript="Returns vary.")
        inventory.return_value=dict(claims=[dict(kind="prediction",topic="Target",ids=[1,2],value="15%")],queries=["target"])
        decision.return_value=dict(items=[],orders=[])
        tavily.return_value.search.return_value={"results":[]}
        app=AppTest.from_file("app.py",default_timeout=20)
        app.secrets.update(dict(GEMINI_API_KEY="mock",GEMINI_MODEL="mock",TAVILY_API_KEY="mock",ENABLE_LIVE=True))
        app.query_params["reel"]=URL+"?igsh=123"
        app.run()
        self.assertEqual(app.text_input[0].value,URL)
        actor.assert_not_called()
        app.checkbox[0].check()
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertFalse(app.error)
        r=app.session_state["history"][0]
        self.assertEqual(r["claims"][0]["finding"],"Unverified")
        self.assertIn("Caption",r["claims"][0]["quote"])
        self.assertEqual(inventory.call_count,2)
        actor.assert_called_once()
