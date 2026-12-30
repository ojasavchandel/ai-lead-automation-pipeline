"""Tests for lead_pipeline. Run: python3 -m unittest -v"""
import unittest

from lead_pipeline import dedupe, email_status, llm_prompt, normalise_row, score, tier


class TestPipeline(unittest.TestCase):
    def test_aliases_and_cleaning(self):
        row = normalise_row({"Full Name": "  Aarav   Mehta ", "Work Email": "A@B.COM",
                             "Job Title": "Head of Marketing"})
        self.assertEqual(row["name"], "Aarav Mehta")
        self.assertEqual(row["email"], "a@b.com")
        self.assertEqual(row["role"], "Head of Marketing")

    def test_email_status(self):
        self.assertEqual(email_status("a@company.com"), "ok")
        self.assertEqual(email_status("a@company"), "invalid_format")
        self.assertEqual(email_status(""), "missing")
        self.assertEqual(email_status("a@mailinator.com"), "disposable_domain")

    def test_dedupe_keeps_most_complete(self):
        rows = [normalise_row({"name": "A", "email": "a@x.com"}),
                normalise_row({"name": "A", "email": "a@x.com", "company": "X"})]
        kept, removed = dedupe(rows)
        self.assertEqual((len(kept), removed), (1, 1))
        self.assertEqual(kept[0]["company"], "X")

    def test_scoring_and_tier(self):
        row = normalise_row({"name": "A", "company": "X", "role": "Founder",
                             "email": "a@x.com", "linkedin": "in/a",
                             "website": "x.com", "signal": "raised funding"})
        points, reasons = score(row)
        self.assertEqual(points, 100)
        self.assertEqual(tier(points), "A")
        self.assertTrue(reasons)

    def test_prompt_forbids_invention(self):
        row = normalise_row({"name": "A", "company": "X"})
        prompt = llm_prompt(row)
        self.assertIn("do not invent facts", prompt)
        self.assertIn("unknown", prompt)


if __name__ == "__main__":
    unittest.main()
