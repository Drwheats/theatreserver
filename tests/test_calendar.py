"""Offline parser, publishing and request-policy regressions."""

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

import requests

import scrape_paradise as app
from calendar_http import CalendarHTTP, atomic_json


DAY = date(2026, 12, 14)


def pages(*bodies):
    client = Mock()
    client.fetch.side_effect = bodies
    return client


def sample(title="Film", day=DAY, time=1930, **kwargs):
    return app.listing(title, day, time, "https://example.org/film", **kwargs)


class ParserTests(unittest.TestCase):
    def test_paradise_dates_per_performance_and_current_releases(self):
        coming = """
        <div class="showtimes-description-inner">
          <h2><a href="/movies/test/">Test</a></h2>
          <ol class="showtimes">
            <li data-date="1797321600">6:00 pm</li>
            <li data-date="2027-01-10">1:00 pm SOLD OUT</li>
          </ol>
          <p class="show-specs">98 min.</p>
        </div>"""
        calendar = """
        <div class="calendar-day" data-date="2026-12-14">
          <li data-show-card='<div class="show"><a href="/movies/current/"><h2>Current</h2></a></div>
             <ol class="showtimes"><a class="showtime">8:00 pm</a></ol>'></li>
        </div>"""
        rows = list(app.scrape_paradise(pages(coming, calendar), DAY))
        self.assertEqual([(r["date"], r["showtime"], r["runtime"]) for r in rows], [
            ("2026-12-15", 1800, 98), ("2027-01-10", 1300, 98), ("2026-12-14", 2000, 0)
        ])

    def test_revue_uses_one_request_even_with_nested_brackets(self):
        events = [
            {"title": "[Rec]", "start": "2026-12-15 21:30:00", "url": "/films/rec/"},
            {"title": "Second", "start": "2026-12-15T22:30:00-05:00", "end": "2026-12-16T00:05:00-05:00"},
        ]
        client = pages("calendar({events: " + json.dumps(events) + ", other: true})")
        rows = list(app.scrape_revue(client, DAY))
        self.assertEqual(rows[0]["link"], "https://revuecinema.ca/films/rec/")
        self.assertEqual(rows[1]["runtime"], 95)
        self.assertEqual(client.fetch.call_count, 1)

    def test_tracker_split_scripts_month_rollover_and_timezone(self):
        def script(chunk):
            return "<script>self.__next_f.push(" + json.dumps([1, chunk]) + ")</script>"

        blob = json.dumps({"screenings": [
            {"theatre": {"slug": "tiff", "source_url": "https://www.tiff.net/calendar"},
             "movie": {"title": "A: 4K Restoration!"}, "raw_source_ref": "/events/a",
             "start_time": "2027-01-01T00:30:00Z"},
            {"theatre": {"slug": "hotdocs", "source_url": "https://hotdocs.ca/whats-on"},
             "movie": {"title": "Documentary"}, "start_time": "2026-12-16T20:15:00Z"},
            {"theatre": {"slug": "other"}},
        ]})
        client = pages(script(blob[:90]) + script(blob[90:]), script('{"screenings":[]}'))
        data, errors = app.read_tracker(client, DAY)
        self.assertFalse(errors)
        self.assertEqual(set(data), {"tiff", "hotdocs"})
        self.assertEqual(data["tiff"][0], app.listing("A", "2026-12-31", 1930, "https://www.tiff.net/events/a"))
        self.assertEqual(data["hotdocs"][0]["showtime"], 1515)
        self.assertEqual(client.fetch.call_args.args[0], app.TRACKER + "?month=2027-01")
        self.assertEqual(app.local_datetime("2026-06-12T00:30:00Z").hour, 20)

    def test_carlton_only_published_dates_and_no_relabelled_cached_day(self):
        body = """
        <option data-url="/cinema/carlton/" data-available-dates='["2026-12-14","2026-12-17"]'></option>
        <div class="movie-showtime"><h2 class="movie-title">Title</h2>
          <span class="runtime">1h 56min</span>
          <a class="movie-performance" href="/tickets?schdate=2026-12-14">6:50PM</a>
        </div>"""
        client = pages(body, body)
        rows = app.scrape_imagine_carlton(client, DAY)
        self.assertEqual(next(rows)["runtime"], 116)
        with self.assertRaisesRegex(ValueError, "2026-12-17"):
            next(rows)
        self.assertEqual(client.fetch.call_count, 2)

    def test_innis_uses_nearest_event_and_preserves_repeat_titles(self):
        def card(day, title):
            return f"""<div class="type-events e-loop-item">Jan {day} 7:30 pm - 9:00 pm
                       <a href="/events/{day}"><b>{title}</b></a></div>"""
        film = "CINSSU presents: Free Friday Film – Test"
        page = card(1, "Council meeting") + card(8, film) + card(15, film) + card(16, "Film Showcase")
        rows = list(app.scrape_innis(pages(page), DAY))
        self.assertEqual([(r["date"], r["title"]) for r in rows],
                         [("2027-01-08", "Test"), ("2027-01-15", "Test"), ("2027-01-16", "Film Showcase")])

    def test_innis_incomplete_card_keeps_later_events(self):
        page = """<div class="type-events e-loop-item"><a href="/tba">Film Festival</a></div>
                  <div class="type-events e-loop-item">Feb 6 7:30 pm
                     <a href="/showcase">Film Showcase</a></div>"""
        rows = []
        with self.assertRaisesRegex(ValueError, "Film Festival"):
            rows.extend(app.scrape_innis(pages(page), DAY))
        self.assertEqual([r["title"] for r in rows], ["Film Showcase"])

    def test_fox_matches_only_card_date_and_stops_stalled_pagination(self):
        page = json.dumps({"loaded_dates": ["2026-12-15"], "posts": """
          <div class="item" data-date="2026-12-15">
          <h4><a href="/movies/test">Test</a></h4>105 mins
          <span data-date="2026-12-15">4:00 pm</span>
          <span data-date="2026-12-16">7:00 pm</span></div>"""})
        client = pages(page, page)
        rows = []
        with self.assertRaisesRegex(ValueError, "stalled"):
            rows.extend(app.scrape_fox(client, DAY))
        self.assertEqual({r["showtime"] for r in rows}, {"4:00 pm"})
        self.assertEqual(rows[0]["runtime"], 105)
        self.assertEqual(client.fetch.call_count, 2)

    def test_great_hall_separate_music_schema(self):
        page = """
        <div class="tgh-event-item-container"><div class="tgh-e-container">
         <div class="tgh-e-title">Concert</div><div class="tgh-e-date">Sun Dec 20 2026</div>
         <div class="tgh-e-time">7:00 pm</div><div class="tgh-e-venue">Main Hall</div>
         <div class="tgh-e-button"><a href="/event/one">Info</a></div></div></div>"""
        rows = [dict(r, source="The Great Hall") for r in app.scrape_local_music(pages(page), DAY)]
        entry, = app.build_output_entries(rows, "music", False, DAY)
        self.assertEqual((entry["event_type"], entry["venue"], entry["showtime"]), ("music", "Main Hall", 1900))

    def test_frontend_schema_deduplication_and_validation(self):
        event = sample("A &amp; B", source="Revue Cinema")
        event.pop("showtime")
        rows = [dict(event, showtimes=["6:50PM", "12:00 p.m.", "18:50", "TBD", "25:12", "12:00 am"]),
                dict(event, date="2026-12-12", showtime=900), dict(event, showtime=1260),
                dict(event, date="invalid", showtime=900), dict(event, showtime=900, link="javascript:x"),
                dict(event, title="Private rental", showtime=900), dict(event, showtime=1850, runtime="126 mins")]
        output = app.build_output_entries(rows, today=DAY)
        self.assertEqual([e["showtime"] for e in output], [1200, 1850])
        self.assertEqual(output[1], sample("A & B", time=1850, source="Revue Cinema", runtime=126, event_type="cinema"))


class RefreshTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "calendar.json"

    def test_partial_failure_keeps_fresh_pages_and_only_missing_valid_days(self):
        def fail(client, today):
            yield sample("New")
            raise RuntimeError("cooldown")

        atomic_json(self.path, [sample("Old", source="Fox Theatre"),
                                sample("Later", "2026-12-17", source="Fox Theatre"),
                                sample("Expired", "2026-01-01", source="Fox Theatre")])
        warnings = []
        tracker = {"fox": [sample("Duplicate"), sample("Backup", "2026-12-16")]}, []
        jobs = {"Fox Theatre": fail, "Revue Cinema": lambda *_: [sample("Other")]}
        app.update_group(self.path, jobs, "cinema", None, DAY, tracker, warnings)
        self.assertTrue(warnings)
        self.assertEqual([r["title"] for r in json.loads(self.path.read_text())], ["New", "Other", "Backup", "Later"])

    def test_empty_refresh_and_failed_write_preserve_existing_file(self):
        self.path.write_text("[]\n")
        warnings = []
        app.update_group(self.path, {"Hot Docs": None}, "cinema", None, DAY, ({}, []), warnings)
        self.assertTrue(warnings)
        with self.assertRaises(TypeError):
            atomic_json(self.path, [object()])
        self.assertEqual(self.path.read_text(), "[]\n")
        self.assertEqual(list(self.root.iterdir()), [self.path])

    @staticmethod
    def response(status, body="", **headers):
        r = requests.Response()
        r.status_code = status
        r._content = body.encode()
        r.headers.update(headers)
        return r

    @patch("calendar_http.time.sleep")
    def test_robots_delay_and_persistent_retry_after(self, sleep):
        client = CalendarHTTP(self.root)
        client.session.request = Mock(side_effect=[
            self.response(200, "User-agent: *\nDisallow: /private\nCrawl-delay: 9"),
            self.response(429, **{"Retry-After": "7200"}),
        ])
        with self.assertRaisesRegex(RuntimeError, "robots.txt"):
            client.fetch("https://example.org/private")
        with self.assertRaisesRegex(RuntimeError, "pause"):
            client.fetch("https://example.org/list")
        self.assertGreater(sleep.call_args.args[0], 8)
        with self.assertRaisesRegex(RuntimeError, "cooldown"):
            client.fetch("https://example.org/list")
        self.assertEqual(client.session.request.call_count, 2)
        following = CalendarHTTP(self.root)
        following.session.request = Mock()
        with self.assertRaisesRegex(RuntimeError, "cooldown"):
            following.fetch("https://example.org/list")
        following.session.request.assert_not_called()

    @patch("calendar_http.time.sleep")
    def test_challenge_even_on_http_success(self, sleep):
        client = CalendarHTTP(self.root)
        client.session.request = Mock(side_effect=[
            self.response(404), self.response(200, '<script src="/_Incapsula_Resource"></script>')])
        with self.assertRaisesRegex(RuntimeError, "challenge"):
            client.fetch("https://example.org/list")
        self.assertEqual(client.session.request.call_count, 2)
