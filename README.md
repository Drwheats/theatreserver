# Theatre server

Express serves the Toronto calendar API, blog editor API and public blog HTML.
Use Node 20+ and one persistent server process. Run `npm ci`, `npm test` and
`npm start` in this directory. The default port is 3000. The scraper below
produces the three calendar files. Use `.env.example` to configure local overrides.

## Venue discovery and caching

Edit `venues.json` to register a venue. Use `scraper` for a
Python function, `tracker` for a Toronto Film Tracker identifier, or both. For
a single-stage music venue on EventsToronto, set `eventsToronto` to the venue
URL slug. For Cineplex, use the theatre name as shown on Front Row Centre,
`frontRow` for its Toronto URL slug and `cineplex` if its booking slug differs.
Set `allowEmpty` only for venues that sometimes publish no dates. Run the
scraper and restart the API after changing the registry. The frontend reads the names
automatically, including venues awaiting their next listing.

| Endpoint | Format |
| --- | --- |
| `GET /calendar` and `GET /calendar/music` | Original arrays of events |
| `GET /calendar/cineplex` | Cineplex screenings with presentation formats |
| Any endpoint with `?include=sources` | Object with `sources` (venue names) and `events` (same array) |

The API keeps the serialized JSON and gzip versions in memory per file revision.
It supports ETag revalidation, five minutes of browser caching and fifteen
minutes of shared caching. Preserve the query string in any CDN cache key.

Requests are limited to 120 per minute per client IP by default. Health checks
and CORS preflight are exempt. Set `REQUESTS_PER_MINUTE` to tune the limit.
A 429 response includes Retry-After. Counters are local to one process.
By default Express trusts only a loopback proxy. Configure `TRUST_PROXY` with
the actual trusted proxy IPs or CIDRs, comma-separated, if needed. Have the
trusted ingress restore the original visitor IP and sanitize forwarded headers.
Verify that different visitors get independent limits behind your CDN and proxy.

## Movie details and request limits

Store a [TMDB v3 API key](https://www.themoviedb.org/settings/api) as
`TMDB_API_KEY` in the backend's ignored `.env`. Use the key alone, without
an `api_key=` prefix. Keep this file readable only by the service user.
For production, set the backend repository's Actions secret
`TMDB_API_KEY` before deploying. The SSH workflow passes the key to PM2.
Alternatively, set it in the server's `.env` and restart the service.
Rotate keys previously published in client bundles or repository history.
Remove old movie credentials from the frontend hosting environment.

The client calls `GET /api/movies/details` with `kind`, `source` and `title`.
Express verifies the movie against the cinema or Cineplex feed before
requesting metadata. The server caches up to 1,000 lookups for six hours
and shares concurrent requests. With no key, movie details return 503 and
showtimes still work.

The movie endpoint has a separate default of 20 requests per IP per minute.
Set `MOVIE_REQUESTS_PER_MINUTE` to change it. The browser uses `Retry-After`
and `X-RateLimit-Scope` on a 429 to display a countdown and pause affected
requests. A movie limit leaves calendar browsing available. The server
also observes TMDB's own retry period on upstream throttling.

## Blog and admin

Deploy the API before deploying localtheatreapp. Vercel forwards `/blog`,
`/blog/:slug`, `/sitemap.xml` and `/robots.txt` to Express. The article title,
description, canonical URL, sharing tags, BlogPosting metadata and full text
are present in the HTML. Use `PUBLIC_SITE_URL` for the canonical frontend origin
and `PUBLIC_API_URL` for the API and image origin. For local testing use
`http://localhost:5173` and `http://localhost:3000` respectively.

Open `https://calendar.ben.place/admin` on the frontend. If `BLOG_ADMIN_TOKEN`
is unset, the first API start generates a private key. Read it on the server
as the deploy user in a private terminal.

```sh
cat /var/www/theatreserver/data/blog/admin-token
```

Alternatively set a long random `BLOG_ADMIN_TOKEN` in the API environment only.
The previously published example and values shorter than 20 characters disable
login. Replace any exposed key and restart the server with the updated
environment. Never put the token in a frontend variable. The editor keeps the
token in memory until sign-out or reload. Eight failed attempts in fifteen
minutes trigger a separate login limit.

Use **New article** to write a title and plain text, with blank lines between
paragraphs. Add an optional excerpt, cover (JPEG, PNG, WebP or GIF up to 8 MiB)
and image description. **Search and sharing** sets the slug, search title and
description. Publishing is immediate. Keep the slug unchanged when editing to
preserve links.

Public JSON is available at `GET /api/blog/posts` and
`GET /api/blog/posts/:slug`. The editor sends a bearer token to
`GET /api/blog/admin`, `POST /api/blog/posts`, and
`PUT` or `DELETE /api/blog/posts/:id`. Use multipart form data for images.

Keep `data/blog/` and `uploads/blog-images/` on persistent storage. Back up
both privately. The deploy workflow preserves legacy `data/blog_posts.json`
before resetting tracked files. A manual deployment must copy the old posts
to `data/blog/posts.json` first if they exist only on the server. New writes
replace the ignored posts file atomically. Multiple workers or instances would
require a shared data store and rate limiter.

## Scraper

Use Python 3.10+ on Linux or macOS with timezone data for `America/Toronto`.
Run these commands from the repository root.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests
.venv/bin/python scrape_paradise.py
```

The tests use offline fixtures. The last command contacts the listing providers
and replaces `all_movies.json`, `all_music.json` and `all_cineplex.json` beside
`server.js`. Express detects file replacement on the next request. No restart
is needed when just the listings change.

### Calendar data

The API returns one row per performance, sorted by Toronto date and time.
The day view matches the theatre name in `source` and reads `showtime` as an
integer in 24-hour HHMM format. It treats zero as TBD, so the scraper omits
unknown times and exact midnight. Missing runtimes use zero minutes.

```json
{
  "source": "The Paradise",
  "title": "Winter Light",
  "date": "2026-12-15",
  "showtime": 1800,
  "runtime": 80,
  "link": "https://paradiseonbloor.com/movies/winter-light/",
  "event_type": "cinema"
}
```

| Source | Schedule |
| --- | --- |
| The Paradise | Current monthly calendar plus dated Coming Soon performances |
| Revue Cinema | Embedded calendar, with no per-film detail requests |
| TIFF Lightbox and Hot Docs | Current and following months from [Toronto Film Tracker](https://whats-screening-to.ca/) |
| Imagine Cinemas : Carlton | Up to seven days of published showtimes |
| Innis College | Free Friday Films and film events on the college calendar |
| Fox Theatre | Up to five pages of the public date view, through 14 days ahead |
| The Great Hall | Public calendar, including room names |
| [Lee's Palace](https://www.leespalace.com/events) | Next 12 main-room listings with times from individual event pages. Excludes Dance Cave |
| [Danforth Music Hall](https://eventstoronto.ca/venues/the-danforth-music-hall), [Meridian Hall](https://eventstoronto.ca/venues/meridian-hall) and [Roy Thomson Hall](https://eventstoronto.ca/venues/roy-thomson-hall) | Up to six EventsToronto pages per hall, filtered to scheduled live music with a published time |

All five music venues use `GET /calendar/music`. The `source` matches the venue
registry and `venue` identifies the room where available. EventsToronto coverage
depends on its category labels and may differ from the venue calendar. For
these three halls, duplicate listings at the same local start time count once.
Links open the matching event or performance. Durations are left unknown when
the directory provides estimates.

Toronto Film Tracker supplies public listings for two venues whose ticketing
sites returned challenges. Its coverage can differ from the venues' own
calendars. When no event URL is supplied, the link opens the venue's calendar.
The same data can fill missing days if another supported cinema fails.

### Cineplex

The **Cineplex** filter and **All events** include listings from Front Row
Centre for [Varsity and VIP](https://www.frontrowcentre.com/cinema/ontario/toronto/cineplex-cinemas-varsity-and-vip/),
[Yonge-Dundas and VIP](https://www.frontrowcentre.com/cinema/ontario/toronto/cineplex-cinemas-yonge-dundas-and-vip/)
and [Scotiabank Theatre Toronto](https://www.frontrowcentre.com/cinema/ontario/toronto/scotiabank-theatre-toronto/).
The **Cinema** filter retains the original venues.

Each run requests one weekly page per theatre. The scraper uses Toronto dates,
combines simultaneous formats in the `format` field, and sets `event_type` to
`cineplex`. The screening link opens the corresponding date on the official
Cineplex theatre page. Listings can change between scheduled refreshes.
To refresh just this feed, run `.venv/bin/python scrape_paradise.py --cineplex-only`.

### Scheduling and failures

The scheduled GitHub workflow runs on Mondays and Thursdays at 6:17 a.m.
Toronto time, including daylight saving time. It connects over SSH using the same
`OCI_HOST` and `OCI_SSH_KEY` secrets, `deploy` user, `/var/www/theatreserver`
directory and `venv` environment as the deployment workflow. For AWS, these
secrets must point to the instance serving the API. Use one schedule per
installation. The GitHub Actions **Scrape Theatres** workflow can also be
run manually. Deployments run the scraper only if a calendar file is missing or
empty, then check all three local and public feeds. When the only missing
file is `all_cineplex.json`, deployment runs the Cineplex-only refresh.

The scraper identifies itself as `TorontoCalendar`, checks robots.txt, spaces
requests to the same host at least four seconds apart, and respects longer
crawl delays. Challenges and rate limits stop requests to that host. Keep
`.calendar-backoff.json` between runs so Retry-After deadlines and the default
24-hour cooldown survive restarts. The `.calendar.lock` file prevents overlap.

A partial run keeps valid prior listings for missing days at affected venues,
reports the affected sources, and exits with status 1. Each file is replaced
atomically only when it has fresh listings. A run with no fresh data for a
file leaves the entire existing file in place. Check the workflow summary
for warnings and the dates in each calendar feed for freshness.

Optional Matrix alerts use `MATRIX_HOMESERVER_URL`, `MATRIX_ROOM_ID`, and
`MATRIX_ACCESS_TOKEN` from the environment or the server's `.env` file.
