"""Update the Toronto cinema and music calendars served by this project."""

import argparse
import fcntl
import html
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from calendar_http import CalendarHTTP, atomic_json

ROOT = Path(__file__).resolve().parent
TORONTO = ZoneInfo("America/Toronto")
OUTPUT_MOVIES_FILE = "all_movies.json"
OUTPUT_MUSIC_FILE = "all_music.json"
OUTPUT_CINEPLEX_FILE = "all_cineplex.json"
BLACKLIST_TITLES = {
    "film reference library public hours",
    "closed for private rental",
    "private rental",
    "secret movie club",
    "international cinema cafe",
    "setting the scene exhibition",
    "closed for staff party",
}
TRACKER = "https://whats-screening-to.ca/"
TIME = re.compile(r"(?<!\d)(\d{1,2})(?::(\d{2})(?::\d{2})?)?\s*([ap])\.?\s*m\.?(?!\w)", re.I)


def load_dotenv(path=".env"):
    if not os.path.exists(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and not os.environ.get(key):
                    os.environ[key] = value
    except Exception as e:
        print(f"⚠️ Could not load .env file: {e}")


def send_matrix_alert(message):
    homeserver = os.getenv("MATRIX_HOMESERVER_URL", "").rstrip("/")
    access_token = os.getenv("MATRIX_ACCESS_TOKEN", "")
    room_id = os.getenv("MATRIX_ROOM_ID", "")
    if not homeserver or not access_token or not room_id:
        return False

    txn_id = uuid4().hex
    url = f"{homeserver}/_matrix/client/v3/rooms/{room_id}/send/m.room.message/{txn_id}"
    payload = {"msgtype": "m.text", "body": message}
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    try:
        response = requests.put(url, headers=headers, json=payload, timeout=20)
        response.raise_for_status()
        return True
    except Exception as e:
        print(f"⚠️ Failed to send Matrix alert: {e}")
        return False


def text(tag):
    return " ".join(tag.stripped_strings) if tag else ""


def normalize_text(value):
    if not isinstance(value, str):
        return ""
    value = html.unescape(value)
    value = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m[1], 16)), value)
    value = re.sub(r"u00([0-9a-fA-F]{2})", lambda m: chr(int(m[1], 16)), value)
    return " ".join(value.encode("utf-8", "replace").decode().split())


def clean_time(value):
    """Return a validated HHMM integer, with zero reserved for TBD by DayView."""
    if type(value) is int:
        hour, minute = divmod(value, 100)
    elif isinstance(value, str):
        match = TIME.search(value)
        if match:
            hour, minute = int(match[1]), int(match[2] or 0)
            if not 1 <= hour <= 12:
                return 0
            hour = hour % 12 + (12 if match[3].lower() == "p" else 0)
        else:
            match = re.fullmatch(r"(\d{1,2}):?(\d{2})(?::\d{2})?", value.strip())
            if not match:
                return 0
            hour, minute = map(int, match.groups())
    else:
        return 0
    return hour * 100 + minute if 0 <= hour < 24 and 0 <= minute < 60 else 0


def extract_runtime_minutes(value):
    if isinstance(value, (int, float)):
        return max(0, int(value))
    if not isinstance(value, str):
        return 0
    hours = re.search(r"\b(\d{1,2})\s*h(?:rs?|ours?)?(?:\s*(\d{1,2})\s*m(?:in(?:ute)?s?)?)?\b", value, re.I)
    if hours:
        return int(hours[1]) * 60 + int(hours[2] or 0)
    minutes = re.search(r"\b(\d{1,3})\s*m(?:in(?:ute)?s?)?\b", value, re.I)
    if minutes:
        return int(minutes[1])
    return int(value) if value.isdecimal() else 0


def parse_date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def local_datetime(value):
    if not isinstance(value, str) or ":" not in value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.astimezone(TORONTO) if dt.tzinfo else dt.replace(tzinfo=TORONTO)


def listing(title, day, time, link, runtime=0, **extra):
    return dict(title=title, date=str(day), showtime=time, link=link, runtime=runtime, **extra)


def timed_listing(title, start, end, link, runtime=0):
    dt = local_datetime(start)
    if not dt:
        return None
    finish = local_datetime(end)
    if finish and finish > dt:
        runtime = int((finish.timestamp() - dt.timestamp()) // 60)
    return listing(title, dt.date(), dt.hour * 100 + dt.minute, link, runtime)


def build_output_entries(raw_data, default_event_type="cinema", apply_blacklist=True, today=None):
    earliest = (today or datetime.now(TORONTO).date()) - timedelta(days=1)
    entries = {}
    for row in raw_data:
        if not isinstance(row, dict):
            continue
        source = row.get("source")
        title = normalize_text(row.get("title"))
        day = parse_date(row.get("date"))
        link = row.get("link") or ""
        if not isinstance(source, str) or not source or not title or not day or day < earliest:
            continue
        if apply_blacklist and (title.casefold() in BLACKLIST_TITLES or title.lower().startswith("closed for ")):
            continue
        if not isinstance(link, str) or not re.fullmatch(r"https?://[^/\s]+(?:/\S*)?", link, re.I):
            continue
        times = [row["showtime"]] if "showtime" in row else row.get("showtimes") or []
        if not isinstance(times, list):
            continue
        for value in times:
            time = clean_time(value)
            if not time:
                continue
            venue = normalize_text(row.get("venue")) or (source if default_event_type == "music" else "")
            key = (day, time, source, title.casefold(), venue)
            entry = listing(title, day, time, link, extract_runtime_minutes(row.get("runtime")),
                            source=source, event_type=default_event_type)
            if venue:
                entry["venue"] = venue
            if default_event_type == "cineplex" and row.get("format"):
                entry["format"] = normalize_text(row["format"])
            if key not in entries or entry["runtime"] > entries[key]["runtime"]:
                entries[key] = entry
    return [entries[key] for key in sorted(entries)]


def scrape_paradise(client, today):
    # Coming Soon has runtimes and dates beyond this month. The calendar also
    # includes current releases that have already opened.
    url = "https://paradiseonbloor.com/coming-soon/"
    soup = BeautifulSoup(client.fetch(url), "html.parser")
    seen = set()
    for block in soup.select(".showtimes-description-inner"):
        anchor = block.select_one("h2 a[href]")
        if not anchor:
            continue
        link = urljoin(url, anchor["href"])
        runtime = extract_runtime_minutes(text(block.select_one(".show-specs")))
        for li in block.select("ol.showtimes li[data-date]"):
            stamp = li["data-date"]
            if stamp.isdecimal() and len(stamp) == 10:
                day = datetime.fromtimestamp(int(stamp), timezone.utc).date()
            else:
                day = parse_date(stamp)
            time = clean_time(text(li))
            if day and time:
                seen.add((day, time, link))
                yield listing(text(anchor), day, time, link, runtime)

    url = "https://paradiseonbloor.com/calendar-view/"
    calendar = BeautifulSoup(client.fetch(url), "html.parser")
    for cell in calendar.select(".calendar-day[data-date]"):
        day = parse_date(cell["data-date"])
        if not day or day < today - timedelta(days=1):
            continue
        for item in cell.select("[data-show-card]"):
            card = BeautifulSoup(item["data-show-card"], "html.parser")
            anchor = card.select_one(".show a[href]")
            if not anchor:
                continue
            link = urljoin(url, anchor["href"])
            for showing in card.select(".showtimes .showtime"):
                time = clean_time(text(showing))
                if (day, time, link) not in seen:
                    yield listing(text(anchor.select_one("h2")), day, time, link)


def scrape_revue(client, today):
    url = "https://revuecinema.ca/calendar/"
    page = client.fetch(url)
    for match in re.finditer(r"""(?:\bevents|["']events["'])\s*:\s*(?=\[)""", page):
        try:
            events, _ = json.JSONDecoder().raw_decode(page, match.end())
        except ValueError:
            continue
        for event in events:
            if isinstance(event, dict):
                row = timed_listing(event.get("title"), event.get("start"), event.get("end"),
                                    urljoin(url, event.get("url") or ""), event.get("runtime"))
                if row:
                    yield row


def scrape_imagine_carlton(client, today):
    url = "https://imaginecinemas.com/cinema/carlton/"
    available = None
    for i in range(7):
        day = (today + timedelta(days=i)).isoformat()
        if available is not None and day not in available:
            continue
        page = client.fetch(url if not i else f"{url}?date={day}")
        soup = BeautifulSoup(page, "html.parser")
        if not i:
            option = soup.select_one('option[data-url*="/cinema/carlton/"][data-available-dates]')
            if option:
                available = set(json.loads(option["data-available-dates"]))
        if not soup.select_one(".movie-showtime") and (available is None or day in available):
            raise ValueError(f"No Carlton listing cards for {day}")
        for card in soup.select(".movie-showtime"):
            title = text(card.select_one(".movie-title"))
            runtime = extract_runtime_minutes(text(card.select_one(".runtime")))
            for perf in card.select("a.movie-performance[href]"):
                link = urljoin(url, perf["href"]) if perf["href"] != "#" else f"{url}?date={day}"
                ticket_day = parse_qs(urlsplit(link).query).get("schdate", [day])[0]
                if ticket_day != day:
                    raise ValueError(f"Carlton returned {ticket_day} for {day}")
                yield listing(title, day, text(perf), link, runtime)


def innis_date(value, today):
    iso = re.search(r"\b\d{4}-\d{2}-\d{2}\b", value)
    if iso:
        return parse_date(iso[0])
    match = re.search(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2})\b(?:,?\s+(20\d\d)\b)?", value)
    if not match:
        return None
    try:
        year = int(match[3] or today.year)
        day = datetime.strptime(f"{match[1][:3]} {match[2]} {year}", "%b %d %Y").date()
        if not match[3] and (today - day).days > 180:
            day = day.replace(year=year + 1)
        elif not match[3] and (day - today).days > 180:
            day = day.replace(year=year - 1)
        return day
    except ValueError:
        return None


def scrape_innis(client, today):
    url = "https://innis.utoronto.ca/happening-at-innis/"
    soup = BeautifulSoup(client.fetch(url), "html.parser")
    cards = soup.select(".e-loop-item.type-events") or soup.select("section.elementor-section")
    if not cards:
        raise ValueError("Missing Innis event list")
    incomplete = []
    for card in cards:
        for anchor in card.select("a[href]"):
            if card.name == "section" and anchor.find_parent("section", class_="elementor-section") is not card:
                continue
            title = text(anchor)
            if not re.search(r"\b(?:free friday films?|film (?:screening|showcase|festival)|cinssu)\b", title, re.I):
                continue
            title = re.sub(r"^(?:CINSSU presents:?\s*)?Free Friday Films?\s*[:–—-]*\s*", "", title, flags=re.I)
            details = text(card)
            start = TIME.search(details)
            day = innis_date(details, today)
            if not start or not day:
                incomplete.append(title)
                continue
            yield listing(title, day, start[0], urljoin(url, anchor["href"]))
    if incomplete:
        raise ValueError(f"Missing Innis screening date or time for {incomplete}")


def scrape_fox(client, today):
    base = "https://www.foxtheatre.ca/"
    cutoff = today + timedelta(days=14)
    loaded = set()
    for _ in range(5):  # The public date view returns three days per request.
        params = dict(action="now_showing_query", paged=1, view_type="date-view", keyword="",
                      dates="", genres="", series="", dates_per_page=3, page_id=2588)
        if loaded:
            params["loaded_dates[]"] = sorted(loaded)
        else:
            params["loaded_dates"] = ""
        payload = json.loads(client.fetch(base + "wp-admin/admin-ajax.php", data=params))
        soup = BeautifulSoup(payload["posts"], "html.parser")
        for card in soup.select(".item[data-date]"):
            day = parse_date(card["data-date"])
            anchor = card.select_one('a[href*="/movies/"]')
            if not day or day > cutoff or not anchor:
                continue
            link = urljoin(base, anchor["href"]).split("#")[0]
            title = text(card.select_one("h4, h3, h2, .elementor-heading-title"))
            runtime = extract_runtime_minutes(text(card))
            times = [text(t) for t in card.select("span[data-date]") if t["data-date"] == str(day)]
            for time in times or [card.get("data-time")]:
                yield listing(title, day, time, link, runtime)
        new = {d for d in payload["loaded_dates"] if parse_date(d)} - loaded
        if not new:
            if payload["posts"].strip():
                raise ValueError("Fox pagination stalled")
            break
        loaded.update(new)
        if max(loaded) >= cutoff.isoformat():
            break


def scrape_cineplex(client, today, *, theatre, front_row, cineplex):
    """Use one public weekly page per theatre and link to Cineplex for tickets."""
    url = f"https://www.frontrowcentre.com/cinema/ontario/toronto/{front_row}/"
    soup = BeautifulSoup(client.fetch(url), "html.parser")
    if text(soup.select_one("h1")) != theatre:
        raise ValueError(f"Unexpected Front Row Centre theatre for {theatre}")

    # The showtime rows omit the year. Match them to the dated filter links,
    # including weeks spanning New Year's Day, without executing JavaScript.
    dates = {}
    for anchor in soup.select('a[href*="dateFilterChanged"]'):
        match = re.search(r"\b\d{1,2}/\d{1,2}/\d{4}\b", anchor["href"])
        if match:
            day = datetime.strptime(match[0], "%m/%d/%Y").date()
            dates[day.strftime("%a, %b ") + str(day.day)] = day

    for movie in soup.select(".movie-info-box"):
        title = text(movie.select_one(".media-heading"))
        runtime = extract_runtime_minutes(text(movie.select_one(".media-body p")))
        slots = {}
        presentation = ""
        day = None
        for field in movie.select("h3, .ticket-date, .buttonticket"):
            if field.name == "h3":
                presentation = re.split(r"\bShowtimes?\b", text(field), flags=re.I)[0].strip()
                day = None
            elif "ticket-date" in field["class"]:
                label = re.sub(r"\b0(\d)$", r"\1", text(field).rstrip(":"))
                day = dates.get(label)
            elif day and day >= today:
                start = clean_time(text(field))
                if start:
                    slots.setdefault((day, start), set()).add(presentation)
        for (day, start), formats in slots.items():
            # D-BOX seats are also listed under the underlying auditorium format.
            for variant in list(formats):
                if variant.startswith("D-BOX / "):
                    formats.discard(variant.removeprefix("D-BOX / "))
            link = f"https://www.cineplex.com/theatre/{cineplex}?date={day}"
            yield listing(title, day, start, link, runtime, format=" or ".join(sorted(formats)))


def scrape_local_music(client, today):
    url = "https://thegreathall.ca/calendar/"
    soup = BeautifulSoup(client.fetch(url), "html.parser")
    for card in soup.select(".tgh-event-item-container .tgh-e-container"):
        try:
            day = datetime.strptime(text(card.select_one(".tgh-e-date")), "%a %b %d %Y").date()
        except ValueError:
            continue
        if day < today - timedelta(days=1):
            continue
        anchor = card.select_one(".tgh-e-button a[href], .tgh-e-img a[href]")
        yield listing(text(card.select_one(".tgh-e-title")), day, text(card.select_one(".tgh-e-time")),
                      urljoin(url, anchor["href"]) if anchor else url, venue=text(card.select_one(".tgh-e-venue")))


def scrape_lees_palace(client, today):
    url = "https://www.leespalace.com/events"
    soup = BeautifulSoup(client.fetch(url), "html.parser")
    shows = {}
    for card in soup.select(".schedule-event"):
        # Lee's and the upstairs Dance Cave share this calendar.
        fields = [text(tag) for tag in card.select(".schedule-event-time")]
        anchor = card.select_one('a[href^="/event/"]')
        if "Lee's Palace" not in fields or not anchor:
            continue
        try:
            day = datetime.strptime(fields[0], "%A, %B %d, %Y").date()
        except ValueError:
            continue
        if day >= today:
            shows[urljoin(url, anchor["href"])] = (day, text(card.select_one(".schedule-speaker-name")))

    # Times are published on individual event pages. Bound the number of requests.
    for link, (day, title) in sorted(shows.items(), key=lambda item: item[1][0])[:12]:
        detail = BeautifulSoup(client.fetch(link), "html.parser")
        cells = [text(cell) for cell in detail.select(".event-info-cell:not(.w-condition-invisible)")]
        start = next((value for value in cells if TIME.fullmatch(value)), None)
        if start and "Lee's Palace" in cells:
            yield listing(title, day, start, link)


def next_page_data(page):
    """Decode the public calendar's embedded JSON without executing site scripts."""
    chunks = []
    decoder = json.JSONDecoder()
    for script in BeautifulSoup(page, "html.parser").find_all("script"):
        body = script.string or ""
        marker = "self.__next_f.push("
        if marker in body:
            chunk, _ = decoder.raw_decode(body.split(marker, 1)[1].lstrip())
            if len(chunk) >= 2 and chunk[0] == 1 and isinstance(chunk[1], str):
                chunks.append(chunk[1])
    return "".join(chunks)


def tracker_screenings(page):
    payload = next_page_data(page)
    match = re.search(r'"screenings"\s*:\s*(?=\[)', payload)
    if not match:
        raise ValueError("Missing Toronto Film Tracker calendar data")
    return json.JSONDecoder().raw_decode(payload, match.end())[0]


def scrape_events_toronto(client, today, *, slug):
    base = "https://eventstoronto.ca/venues/" + slug
    seen = set()
    # Bound pagination even if the site reports an endless next page.
    for page in range(1, 7):
        url = base if page == 1 else f"{base}?page={page}"
        payload = next_page_data(client.fetch(url))
        marker = re.search(r'\{\s*"slug"\s*:\s*"' + re.escape(slug) + r'"\s*,\s*"items"\s*:', payload)
        if not marker:
            raise ValueError(f"Missing EventsToronto schedule for {slug}")
        schedule, _ = json.JSONDecoder().raw_decode(payload, marker.start())
        pagination = schedule["pagination"]
        if pagination["page"] != page:
            raise ValueError(f"Unexpected EventsToronto page for {slug}")
        for item in schedule["items"]:
            event = item["event"]
            if ((event.get("venue") or {}).get("slug") != slug or event["status"] != "SCHEDULED"
                    or event["primaryType"] != "LIVE_MUSIC" or item.get("allDay")
                    or item.get("hoursVary") or item.get("isLapsed")):
                continue
            link = "https://eventstoronto.ca/event/" + event["slug"]
            if event.get("occurrenceCount", 1) > 1:
                link += "?occurrence=" + item["id"]
            # The directory often assigns a default three-hour duration.
            row = timed_listing(event["title"], item["startAt"], None, link)
            if not row or row["date"] < today.isoformat():
                continue
            # These single-stage halls can list the same performance under
            # different titles from the presenter and the venue.
            key = (row["date"], row["showtime"])
            if key not in seen:
                seen.add(key)
                yield row
        if not pagination["hasNextPage"]:
            break


def read_tracker(client, today):
    """Share two monthly calendars across TIFF, Hot Docs and any failed sources."""
    by_slug = {}
    errors = []
    first = today.replace(day=1)
    following = (first + timedelta(days=32)).replace(day=1)
    for month in (first, following):
        try:
            page = client.fetch(f"{TRACKER}?month={month:%Y-%m}")
            for item in tracker_screenings(page):
                if not isinstance(item, dict):
                    continue
                theatre = item.get("theatre") or {}
                slug = theatre.get("slug")
                if slug not in TRACKER_SLUGS.values():
                    continue
                title = (item.get("movie") or {}).get("title") or ""
                if slug == "tiff":
                    title = re.sub(r": 4K Restoration!$", "", title, flags=re.I)
                link = urljoin(theatre.get("source_url") or TRACKER, item.get("raw_source_ref") or "")
                row = timed_listing(title, item.get("start_time"), item.get("end_time"), link)
                if row:
                    by_slug.setdefault(slug, []).append(row)
        except Exception as exc:
            errors.append(f"Toronto Film Tracker {month:%Y-%m}: {exc}")
            if month == first:
                break
    return by_slug, errors


# Shared with Express, including venues with no currently announced dates.
VENUES = json.loads((ROOT / "venues.json").read_text(encoding="utf-8"))
TRACKER_SLUGS = {name: spec["tracker"] for group in VENUES.values()
                 for name, spec in group.items() if spec.get("tracker")}


def registered_sources(kind):
    sources = {}
    for name, spec in VENUES[kind].items():
        fn = spec.get("scraper")
        if kind == "cineplex" and spec.get("frontRow"):
            sources[name] = partial(scrape_cineplex, theatre=name, front_row=spec["frontRow"],
                                    cineplex=spec.get("cineplex", spec["frontRow"]))
        elif kind == "music" and spec.get("eventsToronto"):
            sources[name] = partial(scrape_events_toronto, slug=spec["eventsToronto"])
        elif fn and fn.startswith("scrape_") and callable(globals().get(fn)):
            sources[name] = globals()[fn]
        elif not fn and spec.get("tracker"):
            sources[name] = None
        else:
            raise ValueError(f"Missing scraper for {name}")
    return sources


MOVIE_SCRAPER_SOURCES = registered_sources("cinema")
MUSIC_SCRAPER_SOURCES = registered_sources("music")
CINEPLEX_SCRAPER_SOURCES = registered_sources("cineplex")


def update_group(path, sources, kind, client, today, tracker, warnings):
    by_slug, tracker_errors = tracker

    def normalize(rows):
        return build_output_entries(rows, kind, kind == "cinema", today)

    previous = []
    if path.exists():
        try:
            previous = normalize(json.loads(path.read_text(encoding="utf-8")))
        except (ValueError, TypeError) as exc:
            warnings.append(f"Cannot reuse {path.name}: {exc}")

    results = []
    fresh_count = 0
    for name, scrape in sources.items():
        raw = []
        error = None
        shared = by_slug.get(TRACKER_SLUGS.get(name), [])
        try:
            # Keep completed pages if a later request fails.
            raw.extend(scrape(client, today) if scrape else shared)
            if not scrape and tracker_errors:
                error = "incomplete monthly calendar"
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
        rows = normalize(dict(row, source=name) for row in raw if row)
        if not rows and not VENUES[kind].get(name, {}).get("allowEmpty"):
            error = error or "no usable screenings"
        if error and scrape and shared:
            covered = {r["date"] for r in rows}
            rows.extend(normalize(dict(row, source=name) for row in shared if row["date"] not in covered))
        fresh_count += len(rows)
        if error:
            covered = {r["date"] for r in rows}
            cached = [r for r in previous if r["source"] == name and r["date"] not in covered]
            rows.extend(cached)
            warnings.append(f"{name}: {error}, retained {len(cached)} prior listings")
        results.extend(rows)
        print(f"{name}: {len(rows)} listings")

    results = normalize(results)
    if fresh_count:
        atomic_json(path, results)
    else:
        warnings.append(f"No fresh {kind} data, left {path.name} untouched")
    return len(results)


def main(directory=ROOT, *, cineplex_only=False):
    started = datetime.now(TORONTO)
    warnings = []
    with (directory / ".calendar.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        client = CalendarHTTP(directory)
        with client.session:
            today = started.date()
            movie_count = music_count = 0
            if not cineplex_only:
                tracker = read_tracker(client, today)
                warnings.extend(tracker[1])
                movie_count = update_group(directory / OUTPUT_MOVIES_FILE, MOVIE_SCRAPER_SOURCES,
                                           "cinema", client, today, tracker, warnings)
                music_count = update_group(directory / OUTPUT_MUSIC_FILE, MUSIC_SCRAPER_SOURCES,
                                           "music", client, today, tracker, warnings)
            cineplex_count = update_group(directory / OUTPUT_CINEPLEX_FILE, CINEPLEX_SCRAPER_SOURCES,
                                         "cineplex", client, today, ({}, []), warnings)
    finished = datetime.now(TORONTO)
    return dict(movie_count=movie_count, music_count=music_count, cineplex_count=cineplex_count, warnings=warnings,
                started_at=started, finished_at=finished, elapsed_seconds=(finished - started).total_seconds())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cineplex-only", action="store_true", help="Refresh only the Cineplex calendar")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    try:
        result = main(cineplex_only=args.cineplex_only)
    except Exception as exc:
        send_matrix_alert(f"Theatre scrape failed: {type(exc).__name__}: {exc}")
        raise
    issues = result["warnings"]
    status = "partial" if issues else "succeeded"
    counts = "" if args.cineplex_only else f"Movies: {result['movie_count']} · Music: {result['music_count']} · "
    summary = (f"Theatre scrape {status} at {result['finished_at']:%Y-%m-%d %H:%M %Z}\n"
               f"{counts}Cineplex: {result['cineplex_count']} · "
               f"Duration: {result['elapsed_seconds']:.1f}s")
    message = "\n".join([summary, *issues])
    print(message)
    send_matrix_alert(message)
    if issues:
        raise SystemExit(1)
