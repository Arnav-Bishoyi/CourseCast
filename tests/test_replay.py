import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.main import app


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = "tests/fixtures/forecast_predictions.csv"
ENV_KEY = "COURSECAST_FORECAST_CSV"
ORIGIN = "2022-11-15T17:00:00Z"
TICKET = "2022-11-16T17:00:00Z"
ZERO_TICKET = "2022-11-17T17:00:00Z"


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {ENV_KEY: FIXTURE}))
        self.client = self.enterContext(TestClient(app))

    def request_forecast(self, **overrides):
        payload = {
            "source_term": "WI23G",
            "section_id": "001234",
            "origin_at": ORIGIN,
            "ticket_at": TICKET,
        }
        return self.client.post("/replay/forecast", json=payload | overrides)

    def frontend_request(self, method, url, *, timeout, **kwargs):
        return self.client.request(method, urlsplit(url).path, **kwargs)

    def test_options_preserve_source_identity_and_sort_tickets(self):
        response = self.client.get("/replay/options")
        self.assertEqual(response.status_code, 200)
        options = response.json()
        self.assertEqual(options["source"], "UCSD")
        self.assertTrue(options["contains_fixture_predictions"])
        mapped, unmapped = options["sections"]
        self.assertEqual(mapped, {
            "source_term": "WI23G",
            "source_course": "CSE 202",
            "section_code": "A00",
            "section_id": "001234",
            "uiuc_analog": "CS 573",
            "origin_at": ORIGIN,
            "ticket_times": [TICKET, ZERO_TICKET],
        })
        self.assertEqual(unmapped["source_course"], "MATH 280A")
        self.assertIsNone(unmapped["uiuc_analog"])

    def test_available_forecast_matches_equivalent_offsets(self):
        response = self.request_forecast(
            origin_at="2022-11-15T09:00:00-08:00",
            ticket_at="2022-11-16T18:00:00+01:00",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "source": "UCSD",
            "source_term": "WI23G",
            "section_id": "001234",
            "source_course": "CSE 202",
            "section_code": "A00",
            "uiuc_analog": "CS 573",
            "origin_at": ORIGIN,
            "ticket_at": TICKET,
            "forecast_status": "available",
            "probability": 0.72,
            "model_version": "fixture-v1",
        })

    def test_absent_exact_key_is_unavailable(self):
        for overrides in (
            {"ticket_at": "2022-11-16T18:00:00Z"},
            {"origin_at": "2022-11-15T18:00:00Z"},
            {"section_id": "1234"},
            {"source_term": "unknown"},
        ):
            with self.subTest(overrides=overrides):
                response = self.request_forecast(**overrides)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["forecast_status"], "unavailable")
                self.assertIsNone(response.json()["probability"])

    def test_invalid_request_returns_422(self):
        for overrides in (
            {"origin_at": "2022-11-15T17:00:00"},
            {"ticket_at": "2022-11-16T17:00:00"},
            {"ticket_at": "2022-11-15T09:00:00-08:00"},
            {"ticket_at": "2022-11-15T16:59:59Z"},
            {"ticket_at": 1668618000},
            {"section_id": " "},
        ):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.request_forecast(**overrides).status_code, 422)

    def test_missing_export_only_affects_replay(self):
        with TemporaryDirectory() as directory:
            os.environ[ENV_KEY] = str(Path(directory) / "missing.csv")
            for response in (self.client.get("/replay/options"), self.request_forecast()):
                self.assertEqual(response.status_code, 503)
                self.assertIn("Forecast export is missing", response.json()["detail"])
            self.assertEqual(self.client.get("/health").status_code, 200)
            self.assertEqual(self.client.get("/sections").status_code, 200)

    def test_invalid_exports_rejected_and_repaired_file_read_on_next_request(self):
        header, _, _, row = (ROOT / FIXTURE).read_text(encoding="utf-8").splitlines()
        offset_duplicate = row.replace(TICKET, "2022-11-16T09:00:00-08:00")
        bad_exports = (
            (header, "contains no predictions"),
            (header.replace("source_term", "term") + "\n" + row, "expected headers"),
            (f"{header}\n{row}\n{offset_duplicate}", "Duplicate prediction key"),
            (f"{header}\n{row}\n{row.replace(TICKET, ZERO_TICKET).replace('A00', 'B00')}",
             "Inconsistent course or section code"),
            (f"{header}\n{row.replace(',0.72,', ',NaN,')}", "finite number"),
            (f"{header}\n{row.replace(',0.72,', ',1.1,')}", "finite number"),
            (f"{header}\n{row.replace(',0.72,', ',1.00000000000000001,')}", "finite number"),
            (f"{header}\n{row.replace(',0.72,', ',,')}", "finite number"),
            (f"{header}\n{row.replace(ORIGIN, ORIGIN.removesuffix('Z'))}", "UTC offset"),
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "forecast_predictions.csv"
            os.environ[ENV_KEY] = str(path)
            for contents, message in bad_exports:
                with self.subTest(message=message):
                    path.write_text(contents + "\n", encoding="utf-8")
                    response = self.client.get("/replay/options")
                    self.assertEqual(response.status_code, 503)
                    self.assertIn(message, response.json()["detail"])
            path.write_text(f"{header}\n{row}\n", encoding="utf-8")
            self.assertEqual(self.client.get("/replay/options").status_code, 200)

    def test_streamlit_shows_only_mapped_illinois_courses_and_clears_changed_ticket(self):
        with patch("requests.request", side_effect=self.frontend_request):
            view = AppTest.from_file(str(ROOT / "frontend" / "app.py")).run()
            self.assertFalse(view.exception)
            self.assertIn("Fixture data", view.warning[0].value)
            self.assertFalse(view.info)
            self.assertEqual([selectbox.label for selectbox in view.selectbox],
                             ["Illinois course", "Historical ticket time (Central time)"])
            self.assertEqual(view.selectbox[0].options, ["CS 573"])
            self.assertEqual(view.selectbox[1].options[0], "Nov 16, 2022 at 11:00 AM CST")
            self.assertIn("Forecast made as of Nov 15, 2022 at 11:00 AM CST",
                          [caption.value for caption in view.caption])
            view.button[0].click().run()
            self.assertEqual(view.metric[0].value, "72%")
            view.selectbox[1].select(ZERO_TICKET).run()
            self.assertFalse(view.metric)
            view.button[0].click().run()
            self.assertEqual(view.metric[0].value, "0%")

    def test_streamlit_keeps_examples_with_the_same_illinois_course_separate(self):
        header = (ROOT / FIXTURE).read_text(encoding="utf-8").splitlines()[0]
        with TemporaryDirectory() as directory, patch("requests.request", side_effect=self.frontend_request):
            path = Path(directory) / "forecast_predictions.csv"
            path.write_text(
                f"{header}\n"
                f"WI23G,001234,cse  100,A00,{ORIGIN},{TICKET},0.31,fixture-v1\n"
                f"WI24G,001234,CSE 100R,A00,{ORIGIN},{TICKET},0.84,fixture-v1\n",
                encoding="utf-8",
            )
            os.environ[ENV_KEY] = str(path)
            view = AppTest.from_file(str(ROOT / "frontend" / "app.py")).run()
            self.assertFalse(view.exception)
            self.assertEqual(view.selectbox[0].options, ["CS 225"])
            self.assertEqual(view.selectbox[1].options, [
                "Example 1 · Nov 15, 2022 at 11:00 AM CST",
                "Example 2 · Nov 15, 2022 at 11:00 AM CST",
            ])
            view.button[0].click().run()
            self.assertEqual(view.metric[0].value, "31%")
            view.selectbox[1].select(view.selectbox[1].options[1]).run()
            self.assertFalse(view.metric)
            view.button[0].click().run()
            self.assertEqual(view.metric[0].value, "84%")

    def test_streamlit_keeps_backend_file_details_in_server_logs(self):
        with TemporaryDirectory() as directory, patch("requests.request", side_effect=self.frontend_request):
            os.environ[ENV_KEY] = str(Path(directory) / "private-ucsd-export.csv")
            with self.assertLogs("coursecast.frontend", level="WARNING") as logs:
                view = AppTest.from_file(str(ROOT / "frontend" / "app.py")).run()
            self.assertFalse(view.exception)
            self.assertEqual(view.error[0].value, "Forecast data is temporarily unavailable.")
            self.assertIn("private-ucsd-export.csv", logs.output[0])
