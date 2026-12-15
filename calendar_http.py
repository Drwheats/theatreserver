"""One paced, identifiable HTTP session per calendar update."""

import json
import os
import re
import tempfile
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from protego import Protego

AGENT = "TorontoCalendar"
USER_AGENT = f"{AGENT}/1.0 (+https://calendar.ben.place/)"
CHALLENGE = re.compile(
    r"_incapsula_resource|cf-chl-|/challenge-platform/|<title>\s*(just a moment|access denied|attention required)",
    re.I,
)


def atomic_json(path, data):
    """Keep the current file readable until the replacement is complete."""
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as f:
        try:
            json.dump(data, f, indent=2, ensure_ascii=False, allow_nan=False)
            f.write("\n")
            f.close()
            os.chmod(f.name, path.stat().st_mode & 0o777 if path.exists() else 0o644)
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def retry_at(header):
    if not header:
        return 0
    try:
        return time.time() + int(header)
    except (TypeError, ValueError):
        try:
            return parsedate_to_datetime(header).timestamp()
        except (TypeError, ValueError, OverflowError):
            return 0


class CalendarHTTP:
    def __init__(self, directory):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.rules = {}
        self.last = {}
        self.paused = set()
        self.state = Path(directory) / ".calendar-backoff.json"
        self.until = json.loads(self.state.read_text()) if self.state.exists() else {}

    def _request(self, url, data=None, *, robots=False, delay=4):
        host = urlsplit(url).netloc
        if host in self.paused or self.until.get(host, 0) > time.time():
            raise RuntimeError(f"{host} is on cooldown")
        if host in self.last:
            time.sleep(max(0, self.last[host] + delay - time.monotonic()))
        try:
            response = self.session.request(
                "POST" if data else "GET", url, data=data, timeout=(8, 25), allow_redirects=False
            )
            self.last[host] = time.monotonic()
            if robots and response.status_code in (404, 410):
                return ""
            blocked = response.status_code in (202, 401, 403, 429) or CHALLENGE.search(response.text[:8192])
            retry = response.headers.get("Retry-After")
            if blocked or retry:
                deadline = retry_at(retry)
                now = time.time()
                self.until[host] = deadline if deadline > now else now + 86400
                atomic_json(self.state, self.until)
                raise RuntimeError(f"{host} requested a pause or returned a challenge (HTTP {response.status_code})")
            if response.status_code != 200:
                raise RuntimeError(f"{host} returned HTTP {response.status_code}")
            if response.encoding in (None, "ISO-8859-1"):
                response.encoding = "utf-8"
            return response.text
        except (requests.RequestException, RuntimeError):
            self.paused.add(host)
            raise

    def fetch(self, url, data=None):
        host = urlsplit(url).netloc
        if host not in self.rules:
            policy = self._request(urljoin(url, "/robots.txt"), robots=True)
            self.rules[host] = Protego.parse(policy)
        rules = self.rules[host]
        if not rules.can_fetch(url, AGENT):
            raise RuntimeError(f"robots.txt disallows {url}")
        # The Great Hall also publishes a delay before its first user-agent group.
        delay = max(10 if host == "thegreathall.ca" else 4, rules.crawl_delay(AGENT) or 0)
        return self._request(url, data, delay=delay)
