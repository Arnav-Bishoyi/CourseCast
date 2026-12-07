import logging
import os
from base64 import b64encode
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
import streamlit as st


API = os.environ.get("COURSECAST_API_URL", "http://127.0.0.1:8000").rstrip("/")
CHICAGO = ZoneInfo("America/Chicago")
FRONTEND = Path(__file__).resolve().parent
FORECAST = "Illinois forecasts"
DEMO = "Synthetic demo"
HISTORICAL_CALENDAR = "Historical replay"
SPRING_CALENDAR = "Spring 2027"
LOGGER = logging.getLogger("coursecast.frontend")


def show_banner(mode):
    if mode == FORECAST:
        image = b64encode((FRONTEND / "assets" / "illinois-quad.webp").read_bytes()).decode("ascii")
        st.html(f"""
            <section class="cc-hero cc-hero--replay" style="--cc-campus: url(data:image/webp;base64,{image})">
                <h1>Illinois course<br>forecasts</h1>
                <p>A seat-availability forecast prototype for University of Illinois Urbana-Champaign courses.</p>
            </section>
        """)
    else:
        st.html("""
            <section class="cc-hero cc-hero--demo">
                <h1>Synthetic forecast demo</h1>
                <p>Try the original CourseCast workflow with sample sections and a synthetic probability curve.</p>
            </section>
        """)


def api_call(method, path, **kwargs):
    try:
        response = requests.request(method, API + path, timeout=10, **kwargs)
        if response.status_code < 400:
            return response.json()
        LOGGER.warning("%s %s returned HTTP %s: %s", method, path, response.status_code, response.text)
    except (requests.RequestException, ValueError) as error:
        LOGGER.warning("Could not load %s %s: %s", method, path, error)
    st.error("Forecast data is temporarily unavailable.")
    return None


def central_time(value, *, include_date=True):
    local = datetime.fromisoformat(value).astimezone(CHICAGO)
    clock = local.strftime("%I:%M").lstrip("0")
    if local.second or local.microsecond:
        clock += local.strftime(":%S")
    if local.microsecond:
        clock += f".{local.microsecond:06d}".rstrip("0")
    label = f"{clock} {local:%p %Z}"
    return f"{local:%b %d, %Y} at {label}" if include_date else label


def pick_replay_ticket(sections):
    selected = sections[0]
    if len(sections) > 1:
        examples = {
            f'Example {index} · {central_time(section["origin_at"])}': section
            for index, section in enumerate(sections, start=1)
        }
        label = st.selectbox("Historical example", list(examples),
                             help="Multiple historical sections can match the same Illinois course.")
        selected = examples[label]

    tickets_by_date = defaultdict(list)
    origin = datetime.fromisoformat(selected["origin_at"])
    tickets = selected["ticket_times"]
    default_ticket = tickets[0]
    for ticket in tickets:
        instant = datetime.fromisoformat(ticket)
        tickets_by_date[instant.astimezone(CHICAGO).date()].append(ticket)
        if instant - origin == timedelta(hours=24):
            default_ticket = ticket

    date_column, time_column = st.columns(2)
    with date_column:
        ticket_date = st.date_input(
            "Ticket date", datetime.fromisoformat(default_ticket).astimezone(CHICAGO).date(),
            min_value=min(tickets_by_date), max_value=max(tickets_by_date), format="MM/DD/YYYY",
        )
    choices = tickets_by_date.get(ticket_date, [])
    with time_column:
        ticket = st.selectbox(
            "Ticket time (Central time)", choices,
            index=choices.index(default_ticket) if default_ticket in choices else 0,
            format_func=lambda value: central_time(value, include_date=False),
            placeholder="No forecast times", disabled=not choices, key=f"replay_ticket_time_{ticket_date}",
        )
    return selected, ticket


def pick_spring_ticket(starts_at, ends_at):
    starts = datetime.fromisoformat(starts_at).astimezone(CHICAGO)
    ends = datetime.fromisoformat(ends_at).astimezone(CHICAGO)
    date_column, time_column = st.columns(2)
    with date_column:
        ticket_date = st.date_input(
            "Ticket date", starts.date(), min_value=starts.date(), max_value=ends.date(),
            format="MM/DD/YYYY", key="spring_ticket_date",
        )
    with time_column:
        if ticket_date is None:
            return None
        slots = [time(hour) for hour in range(0, 24, 3)]
        if ticket_date == starts.date():
            first_time = starts.time()
            slots = [first_time, *(slot for slot in slots if slot > first_time)]
        elif ticket_date == ends.date():
            slots.append(ends.time())
        clock = st.selectbox(
            "Ticket time (Central time)", slots,
            format_func=lambda slot: datetime.combine(ticket_date, slot, tzinfo=CHICAGO)
            .strftime("%I:%M %p %Z").lstrip("0"),
            key="spring_ticket_time",
        )
        return datetime.combine(ticket_date, clock, tzinfo=CHICAGO).isoformat()


def show_forecasts():
    picker, forecast_panel = st.columns([1, 1], gap="medium")
    with picker, st.container(border=True, key="replay_picker"):
        st.subheader("Choose a course and ticket", anchor=False)
        calendar = st.segmented_control(
            "Calendar", [SPRING_CALENDAR, HISTORICAL_CALENDAR], default=SPRING_CALENDAR,
            required=True, key="ticket_calendar",
        )
        spring = calendar == SPRING_CALENDAR
        if spring:
            options = api_call("GET", "/scenarios/options")
            if options is None:
                return
            course = st.selectbox("Illinois course", options["courses"], key="spring_course")
            ticket = pick_spring_ticket(options["starts_at"], options["ends_at"])
        else:
            options = api_call("GET", "/replay/options")
            if options is None:
                return
            if options["contains_fixture_predictions"]:
                st.warning("**Fixture data** · This export includes fictional predictions for testing.")
            courses = defaultdict(list)
            for section in options["sections"]:
                if course := section["uiuc_analog"]:
                    courses[course].append(section)
            if not courses:
                st.info("No Illinois course matches are available in this export.")
                return
            course = st.selectbox("Illinois course", sorted(courses), key="replay_course")
            selected, ticket = pick_replay_ticket(courses[course])
        submitted = st.button("Show forecast", type="primary", width="stretch",
                              disabled=ticket is None)

    with forecast_panel, st.container(border=True, key="replay_forecast"):
        st.subheader(f"{course} seat estimate", anchor=False)
        with st.container(key="forecast_display"):
            if ticket is None:
                st.info("Choose a date with available forecast times.")
            elif submitted and spring:
                result = api_call("POST", "/scenarios/forecast", json={
                    "course": course, "ticket_at": ticket,
                })
                if result is not None:
                    show_probability(result["probability"], "Chance an open section stays open through this ticket")
            elif submitted:
                show_replay_result(selected, ticket, options["contains_fixture_predictions"])
            else:
                st.caption("Select **Show forecast** to see the estimate for this ticket.")
        with st.container(key="forecast_context", gap="xxsmall"):
            if not spring:
                st.caption(f'Forecast made as of {central_time(selected["origin_at"])}')
            elif ticket is not None:
                st.caption(f"Selected ticket · {central_time(ticket)}")

def show_replay_result(selected, ticket, contains_fixture):
    result = api_call("POST", "/replay/forecast", json={
        "source_term": selected["source_term"],
        "section_id": selected["section_id"],
        "origin_at": selected["origin_at"],
        "ticket_at": ticket,
    })
    if result is None:
        return
    if result["forecast_status"] == "unavailable" or result["uiuc_analog"] != selected["uiuc_analog"]:
        st.info("Unavailable.")
        return
    if result["model_version"] == "fixture-v1" and not contains_fixture:
        st.warning("Fixture data. This prediction is fictional.")
    show_probability(result["probability"])


def show_probability(probability, label="Estimated chance a seat is available at this ticket time."):
    percent = Decimal(str(probability)) * 100
    if 0 < percent < Decimal("0.01"):
        display = "<0.01%"
    elif Decimal("99.99") < percent < 100:
        display = ">99.99%"
    else:
        display = f"{percent:.2f}".removesuffix(".00") + "%"
    st.metric(label, display)
    st.progress(float(probability))


def show_demo():
    st.warning("**Demo data** · Sample sections and probabilities are synthetic.")
    payload = api_call("GET", "/sections", params={"term": "2027-spring"})
    if payload is None:
        return
    sections = payload["sections"]
    if not sections:
        st.info("No sections found for this term.")
        return
    labels = {s["crn"]: f'{s["subject"]} {s["course_number"]} {s["section_number"]} ({s["crn"]})' for s in sections}
    picker, forecast_panel = st.columns([2, 3], gap="medium")
    with picker, st.container(border=True, key="demo_picker"):
        st.subheader("Choose a ticket", anchor=False)
        with st.form("forecast", border=False):
            crn = st.selectbox("Section", list(labels), format_func=labels.get)
            day = st.date_input("Ticket date (America/Chicago)", value=datetime(2026, 10, 13).date())
            clock = st.time_input("Ticket time (America/Chicago)", value=time(12, 0))
            submitted = st.form_submit_button("Show demo forecast", type="primary", width="stretch")
    if submitted:
        ticket = datetime.combine(day, clock, tzinfo=CHICAGO)
        result = api_call("POST", "/forecast", json={"term": "2027-spring", "crn": crn, "ticket_at": ticket.isoformat()})
        if result:
            st.session_state["result"] = result
            st.session_state["section"] = next(s for s in sections if s["crn"] == crn)
    with forecast_panel, st.container(border=True, key="demo_forecast"):
        st.subheader("Demo result", anchor=False)
        result = st.session_state.get("result")
        if not result:
            st.caption("Run a demo forecast to see the probability curve.")
            return
        st.caption(f'Ticket requested: {result["ticket_at"]} (UTC)')
        if result["forecast_status"] == "available":
            import altair as alt
            import pandas as pd

            st.metric("Demo probability of remaining open", f'{result["probability"]:.0%}')
            frame = pd.DataFrame(result["curve"])
            frame["at"] = pd.to_datetime(frame["at"], utc=True).dt.tz_convert(CHICAGO).dt.tz_localize(None)
            chart = (
                alt.Chart(frame)
                .mark_line(color="#23436e")
                .encode(
                    x=alt.X("at:T", title="America/Chicago"),
                    y=alt.Y("probability:Q", title="Probability (0 to 1)"),
                    tooltip=["at:T", alt.Tooltip("probability:Q", format=".1%")],
                )
                .configure(background="#fffefa")
            )
            st.altair_chart(chart, theme=None, width="stretch")
        else:
            st.info(result["message"])
        if result["is_stale"]:
            st.warning("The synthetic observation is older than two hours.")
        with st.expander("Section detail"):
            section = st.session_state["section"]
            st.write(f'Source status: {section["status"]} (synthetic)')
            st.write(f'Observation: {result["observed_at"]} (UTC)')
            st.write(f'Demo source: {result["source"]}')
            st.json(section)


st.set_page_config(page_title="CourseCast", page_icon="📚", layout="wide")
st.html(FRONTEND / "styles.css")
with st.container(key="coursecast_nav", horizontal=True, horizontal_alignment="distribute",
                  vertical_alignment="center"):
    st.html("""
        <div class="cc-brand">
            <span class="cc-brand-mark" aria-hidden="true"><i></i><i></i><i></i></span>
            <span>CourseCast</span>
        </div>
    """, width="content")
    mode = FORECAST
    if os.environ.get("COURSECAST_ENABLE_DEMO") == "1":
        mode = st.segmented_control("Mode", [FORECAST, DEMO], default=FORECAST, required=True,
                                    label_visibility="collapsed")

show_banner(mode)
if mode == FORECAST:
    show_forecasts()
else:
    show_demo()
