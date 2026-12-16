"""Offline checks for Front Row Centre weekly listings and the Cineplex feed."""

import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import scrape_paradise as app


VARSITY = "Cineplex Cinemas Varsity and VIP"
YONGE = "Cineplex Cinemas Yonge-Dundas and VIP"
SCOTIA = "Scotiabank Theatre Toronto"


def weekly_page(name, day, rows):
    return f"""
      <h1>{name}</h1>
      <a href="javascript:dateFilterChanged('week')">This Week</a>
      <a href="javascript:dateFilterChanged('{day:%m/%d/%Y}')">Tomorrow</a>
      <li class="movie-info-box">
        <div class="media-body"><h2 class="media-heading">Film &amp; Music</h2>
        <p>PG | 2h 15m | Drama</p></div>
        {rows}
      </li>"""


def showtimes(label, day, *times):
    buttons = "".join(f'<button class="buttonticket">{value}</button>' for value in times)
    return f"""
        <h3>{label} Showtimes<span> (Closed Caption)</span></h3>
        <span class="ticket-date pull-left">{day:%a, %b %d}:</span>
        <div class="ticketicons">{buttons}</div>"""


class CineplexTests(unittest.TestCase):
    def test_new_year_formats_and_dated_cineplex_link(self):
        day = date(2027, 1, 1)
        rows = (showtimes("Regular", day, "12:00pm", "3:45pm", "TBD")
                + showtimes("VIP", day, "3:45pm")
                + showtimes("UltraAVX", day, "8:00pm")
                + showtimes("D-BOX / UltraAVX", day, "8:00pm"))
        client = Mock()
        client.fetch.return_value = weekly_page(YONGE, day, rows)
        entries = list(app.CINEPLEX_SCRAPER_SOURCES[YONGE](client, date(2026, 12, 31)))
        client.fetch.assert_called_once_with(
            "https://www.frontrowcentre.com/cinema/ontario/toronto/cineplex-cinemas-yonge-dundas-and-vip/")
        self.assertEqual([(r["showtime"], r["format"]) for r in entries],
                         [(1200, "Regular"), (1545, "Regular or VIP"), (2000, "D-BOX / UltraAVX")])
        self.assertEqual(entries[0]["title"], "Film & Music")
        self.assertEqual(entries[0]["runtime"], 135)
        self.assertEqual(entries[0]["date"], "2027-01-01")
        self.assertEqual(entries[0]["link"],
                         "https://www.cineplex.com/theatre/cineplex-cinemas-yongedundas-and-vip?date=2027-01-01")

    def test_wrong_theatre_and_unmatched_or_past_dates_are_not_published(self):
        day = date(2026, 12, 15)
        client = Mock()
        rows = showtimes("Regular", day, "7:00pm") + showtimes("IMAX", day + timedelta(days=2), "9:30pm")
        client.fetch.return_value = weekly_page(SCOTIA, day, rows)
        with self.assertRaisesRegex(ValueError, "Unexpected Front Row Centre theatre"):
            list(app.CINEPLEX_SCRAPER_SOURCES[VARSITY](client, day))
        self.assertEqual(list(app.CINEPLEX_SCRAPER_SOURCES[SCOTIA](client, day + timedelta(days=1))), [])

    def test_cineplex_only_refresh_retains_missing_theatre_and_skips_unrelated_sources(self):
        day = app.datetime.now(app.TORONTO).date() + timedelta(days=1)
        rows = showtimes("IMAX", day, "7:30pm")
        with tempfile.TemporaryDirectory() as folder, patch.object(app.CalendarHTTP, "fetch") as fetch:
            root = Path(folder)
            path = root / app.OUTPUT_CINEPLEX_FILE
            old = app.listing("Previous", day, 2000, "https://example.org/movie", source=YONGE, format="VIP")
            path.write_text(json.dumps([old]))
            fetch.side_effect = [weekly_page(VARSITY, day, rows), RuntimeError("Unavailable"),
                                 weekly_page(SCOTIA, day, rows)]
            result = app.main(root, cineplex_only=True)
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(result["cineplex_count"], 3)
            self.assertIn(YONGE, result["warnings"][0])
            self.assertFalse((root / app.OUTPUT_MUSIC_FILE).exists())
            self.assertFalse((root / app.OUTPUT_MOVIES_FILE).exists())
            entries = json.loads(path.read_text())
            self.assertEqual({r["event_type"] for r in entries}, {"cineplex"})
            self.assertEqual({r["source"]: r["format"] for r in entries},
                             {VARSITY: "IMAX", YONGE: "VIP", SCOTIA: "IMAX"})
