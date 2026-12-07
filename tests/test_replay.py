import json
import os
import unittest
from datetime import date, time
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
SCENARIO_ENV_KEY = "COURSECAST_SCENARIO_MODEL"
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

    def install_scenario_model(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "spring_model.json"
        path.write_text(json.dumps({
            "model_version": "first-fill-survival-v1",
            "courses": {
                "CS 225": {"fill_rate": 1.5},
                "CS 533": {"fill_rate": 2.5},
            },
        }), encoding="utf-8")
        os.environ[SCENARIO_ENV_KEY] = str(path)
        return path

    def historical_app(self):
        self.install_scenario_model()
        view = AppTest.from_file(str(ROOT / "frontend" / "app.py")).run()
        return view.button_group(key="ticket_calendar").set_value("Historical replay").run()

    def test_scenario_forecast_decreases_for_later_tickets(self):
        model = self.install_scenario_model()
        options = self.client.get("/scenarios/options").json()
        self.assertEqual(options["courses"], ["CS 225", "CS 533"])
        self.assertEqual(options["starts_at"], "2026-11-02T08:40:00-06:00")
        base = {"course": "CS 225", "ticket_at": "2026-12-10T15:00:00-06:00"}

        def probability(**changes):
            response = self.client.post("/scenarios/forecast", json=base | changes)
            self.assertEqual(response.status_code, 200)
            return response.json()["probability"]

        original = probability()
        self.assertEqual(original, probability(ticket_at="2026-12-10T21:00:00Z"))
        self.assertEqual(probability(ticket_at=options["starts_at"]), 1.0)
        self.assertLess(probability(ticket_at="2027-01-20T15:00:00-06:00"), original)
        self.assertGreater(probability(ticket_at="2026-12-10T09:00:00-06:00"), original)
        self.assertLess(probability(course="CS 533"), original)
        for change, code in (
            ({"course": "CS 000"}, 404),
            ({"ticket_at": "2027-02-02T00:00:00-06:00"}, 422),
        ):
            self.assertEqual(self.client.post("/scenarios/forecast", json=base | change).status_code, code)
        os.environ[SCENARIO_ENV_KEY] = str(model.with_name("missing.json"))
        self.assertEqual(self.client.get("/scenarios/options").status_code, 503)
        self.assertEqual(self.request_forecast().status_code, 200)

    def test_spring_training_uses_local_registration_window(self):
        from backend.export_scenario_model import read_training_rows

        with TemporaryDirectory() as directory:
            path = Path(directory) / "observations.csv"
            path.write_text(
                "source_term,section_id,source_course,observed_at,available\n"
                "SP23,001234,CSE 101,2023-02-10T07:59:00Z,5\n"
                "SP23,001234,CSE 101,2023-02-10T08:00:00Z,3\n"
                "SP23,001234,CSE 101,2023-04-15T06:59:00Z,0\n"
                "SP23,001234,CSE 101,2023-04-15T07:00:00Z,7\n",
                encoding="utf-8",
            )
            rows = read_training_rows([path])
        self.assertEqual(rows["section_id"].tolist(), ["001234", "001234"])
        self.assertEqual(rows["course"].tolist(), ["CS 374", "CS 374"])
        self.assertEqual(rows["available"].tolist(), [3, 0])

    def test_spring_training_counts_first_fill_and_censors_snapshot_gaps(self):
        import pandas as pd

        from backend.export_scenario_model import section_follow_up

        opens = pd.Timestamp("2023-03-01T00:00:00Z")
        deadline = opens + pd.Timedelta(days=4)

        def follow_up(hours, available):
            section = pd.DataFrame({
                "observed_at": [opens + pd.Timedelta(hours=hour) for hour in hours],
                "available": available,
            })
            return section_follow_up(section, opens, deadline)

        self.assertEqual(follow_up([0, 12, 24], [5, 0, 4]), (1, 0.125))
        self.assertEqual(follow_up([0, 12, 48], [5, 4, 0]), (0, 0.125))
        self.assertEqual(follow_up([0, 12, 24], [0, 1, 0]), (0, 0.0))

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
            view = self.historical_app()
            self.assertFalse(view.exception)
            self.assertIn("Fixture data", view.warning[0].value)
            self.assertFalse(view.info)
            self.assertEqual([selectbox.label for selectbox in view.selectbox],
                             ["Illinois course", "Ticket time (Central time)"])
            self.assertEqual(view.selectbox[0].options, ["CS 573"])
            self.assertEqual(view.date_input[0].value, date(2022, 11, 16))
            self.assertEqual(view.selectbox[1].options, ["11:00 AM CST"])
            self.assertIn("Forecast made as of Nov 15, 2022 at 11:00 AM CST",
                          [caption.value for caption in view.caption])
            view.button[0].click().run()
            self.assertEqual(view.metric[0].value, "72%")
            view.date_input[0].set_value(date(2022, 11, 17)).run()
            self.assertFalse(view.metric)
            self.assertEqual(view.selectbox[1].value, ZERO_TICKET)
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
            view = self.historical_app()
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

    def test_streamlit_defaults_to_24_hours_and_formats_precise_probabilities(self):
        header = (ROOT / FIXTURE).read_text(encoding="utf-8").splitlines()[0]
        early_ticket = "2022-11-16T15:00:00Z"
        late_ticket = "2022-11-18T17:00:00Z"
        with TemporaryDirectory() as directory, patch("requests.request", side_effect=self.frontend_request):
            path = Path(directory) / "forecast_predictions.csv"
            path.write_text(
                f"{header}\n"
                f"WI23G,001234,CSE 240B,A00,{ORIGIN},{early_ticket},0.000014,fixture-v1\n"
                f"WI23G,001234,CSE 240B,A00,{ORIGIN},{TICKET},0.06501545007364054,fixture-v1\n"
                f"WI23G,001234,CSE 240B,A00,{ORIGIN},{late_ticket},0.999985,fixture-v1\n",
                encoding="utf-8",
            )
            os.environ[ENV_KEY] = str(path)
            view = self.historical_app()
            self.assertFalse(view.exception)
            self.assertEqual(view.selectbox[1].value, TICKET)
            self.assertEqual(view.selectbox[1].options, ["9:00 AM CST", "11:00 AM CST"])
            view.button[0].click().run()
            self.assertEqual(view.metric[0].value, "6.50%")
            view.selectbox[1].select(early_ticket).run()
            self.assertFalse(view.metric)
            view.button[0].click().run()
            self.assertEqual(view.metric[0].value, "<0.01%")
            view.date_input[0].set_value(date(2022, 11, 17)).run()
            self.assertFalse(view.metric)
            self.assertEqual(view.selectbox[1].options, [])
            self.assertTrue(view.button[0].proto.disabled)
            view.date_input[0].set_value(date(2022, 11, 18)).run()
            self.assertEqual(view.selectbox[1].value, late_ticket)
            view.button[0].click().run()
            self.assertEqual(view.metric[0].value, ">99.99%")

    def test_streamlit_spring_calendar_shows_mapped_courses_and_recalculates_results(self):
        self.install_scenario_model()
        with patch("requests.request", side_effect=self.frontend_request) as request:
            view = AppTest.from_file(str(ROOT / "frontend" / "app.py")).run()
            self.assertFalse(view.exception)
            self.assertEqual(view.button_group(key="ticket_calendar").value, "Spring 2027")
            self.assertEqual([widget.label for widget in view.selectbox],
                             ["Illinois course", "Ticket time (Central time)"])
            self.assertEqual(view.selectbox[0].options, ["CS 225", "CS 533"])
            self.assertEqual(view.date_input[0].value, date(2026, 11, 2))
            self.assertEqual(view.selectbox[1].options[0], "8:40 AM CST")

            view.date_input[0].set_value(date(2026, 12, 10)).run()
            self.assertEqual(len(view.selectbox[1].options), 8)
            view.selectbox[1].select(time(15)).run()
            view.button[0].click().run()
            first = view.metric[0].value
            self.assertEqual(urlsplit(request.call_args.args[1]).path, "/scenarios/forecast")
            self.assertEqual(request.call_args.kwargs["json"], {
                "course": "CS 225", "ticket_at": "2026-12-10T15:00:00-06:00",
            })

            view.date_input[0].set_value(date(2027, 1, 20)).run()
            self.assertFalse(view.metric)
            self.assertTrue(any(caption.value.endswith("Jan 20, 2027 at 3:00 PM CST")
                                for caption in view.caption))
            view.button[0].click().run()
            self.assertLess(float(view.metric[0].value.rstrip("%")), float(first.rstrip("%")))

            view.selectbox[0].select("CS 533").run()
            view.date_input[0].set_value(date(2027, 2, 1)).run()
            self.assertEqual(view.selectbox[1].options[-1], "11:59 PM CST")
            self.assertFalse(view.metric)
            view.button[0].click().run()
            self.assertEqual(request.call_args.kwargs["json"]["course"], "CS 533")
            self.assertTrue(view.metric)

    def test_streamlit_keeps_backend_file_details_in_server_logs(self):
        with TemporaryDirectory() as directory, patch("requests.request", side_effect=self.frontend_request):
            os.environ[ENV_KEY] = str(Path(directory) / "private-ucsd-export.csv")
            with self.assertLogs("coursecast.frontend", level="WARNING") as logs:
                view = self.historical_app()
            self.assertFalse(view.exception)
            self.assertEqual(view.error[0].value, "Forecast data is temporarily unavailable.")
            self.assertIn("private-ucsd-export.csv", logs.output[0])
