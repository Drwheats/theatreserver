"""Offline tests for Toronto music venues and the public calendar format."""

import json
import unittest
from datetime import date
from unittest.mock import Mock

import scrape_paradise as app


DAY = date(2026, 12, 15)


def pages(*responses):
    client = Mock()
    client.fetch.side_effect = responses
    return client


def event(slug, title, start="2026-12-17T00:30:00Z"):
    return {
        "id": "show-1", "startAt": start,
        "event": {
            "title": title, "venue": {"slug": slug}, "slug": "concert",
            "status": "SCHEDULED", "primaryType": "LIVE_MUSIC", "occurrenceCount": 2,
        },
    }


def calendar(slug, items, page=1, more=False):
    payload = json.dumps({"slug": slug, "items": items,
                          "pagination": {"page": page, "hasNextPage": more}})
    return "".join("<script>self.__next_f.push(" + json.dumps([1, part]) + ")</script>"
                   for part in (payload[:50], payload[50:]))


class MusicTests(unittest.TestCase):
    def test_lees_palace_skips_dance_cave_and_uses_published_time(self):
        def card(room, path):
            return f"""<div class="schedule-event">
                <a href="/event/{path}"><div class="schedule-speaker-name">A &amp; B</div></a>
                <div class="schedule-event-time">Friday, December 18, 2026</div>
                <div class="schedule-event-time">{room}</div></div>"""

        main = card("Lee's Palace", "concert")
        client = pages(card("Dance Cave", "upstairs") + main + main, """
            <div class="event-info-cell w-condition-invisible">6:00 pm</div>
            <div class="event-info-cell">8:15 pm</div>
            <div class="event-info-cell">Lee's Palace</div>""")
        entry, = app.MUSIC_SCRAPER_SOURCES["Lee's Palace"](client, DAY)
        self.assertEqual(client.fetch.call_count, 2)
        self.assertEqual(client.fetch.call_args.args[0], "https://www.leespalace.com/event/concert")
        self.assertEqual(entry, app.listing("A & B", "2026-12-18", "8:15 pm", client.fetch.call_args.args[0]))

    def test_roy_thomson_merges_tso_duplicates_but_keeps_separate_performances(self):
        slug = "roy-thomson-hall"
        evening = event(slug, "Overture")
        matinee = event(slug, "Overture", "2026-12-16T19:00:00Z")
        matinee["id"] = "show-2"
        client = pages(calendar(slug, [matinee, evening], more=True),
                       calendar(slug, [event(slug, "TSO - Overture")], page=2))
        name = "Roy Thomson Hall"
        rows = app.MUSIC_SCRAPER_SOURCES[name](client, DAY)
        items = app.build_output_entries((dict(row, source=name) for row in rows), "music", False, DAY)
        self.assertEqual(client.fetch.call_args.args[0], "https://eventstoronto.ca/venues/roy-thomson-hall?page=2")
        self.assertEqual([(i["date"], i["showtime"]) for i in items], [("2026-12-16", 1400), ("2026-12-16", 1930)])
        self.assertEqual(items[0]["link"], "https://eventstoronto.ca/event/concert?occurrence=show-2")
        self.assertEqual((items[0]["source"], items[0]["venue"], items[0]["event_type"]), (name, name, "music"))

    def test_meridian_uses_only_scheduled_timed_music_at_the_correct_hall(self):
        slug = "meridian-hall"
        comedy, cancelled = event(slug, "Comedy"), event(slug, "Cancelled")
        comedy["event"]["primaryType"] = "NIGHTLIFE"
        cancelled["event"]["status"] = "CANCELLED"
        client = pages(calendar(slug, [
            comedy, cancelled, event("meridian-arts-centre", "Other venue"),
            dict(event(slug, "TBA"), hoursVary=True), dict(event(slug, "Festival"), allDay=True),
            event(slug, "Old show", "2026-01-10T01:00:00Z"),
            event(slug, "Summer", "2027-06-01T00:30:00Z"),
        ]))
        row, = app.MUSIC_SCRAPER_SOURCES["Meridian Hall"](client, DAY)
        self.assertEqual((row["title"], row["date"], row["showtime"]), ("Summer", "2027-05-31", 2030))

    def test_danforth_repeated_page_stops_without_losing_first_page(self):
        slug = "the-danforth-music-hall"
        page = calendar(slug, [event(slug, "Band"), event(slug, "Band - Moved To Danforth Music Hall")], more=True)
        client = pages(page, page)
        rows = []
        with self.assertRaisesRegex(ValueError, "Unexpected EventsToronto page"):
            rows.extend(app.MUSIC_SCRAPER_SOURCES["Danforth Music Hall"](client, DAY))
        self.assertEqual([row["title"] for row in rows], ["Band"])
        self.assertEqual(client.fetch.call_count, 2)
