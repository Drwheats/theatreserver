# theatreserver
Express server for Local Theatre app calendar and blog content.

## Features
- Calendar JSON endpoint used by the frontend.
- File-backed blog CMS API (create, read, update, delete posts).
- Blog image upload support.
- SEO-friendly blog pages for crawler indexing.
- `sitemap.xml` and `robots.txt` generation.

## Tech Stack
- Node.js + Express (`type: module`)
- Multer for multipart image uploads
- JSON file persistence (`data/blog_posts.json`)

## Project Layout
- `server.js`: main Express app and all routes.
- `all_movies.json`: generated movie calendar payload.
- `data/blog_posts.json`: blog post storage (auto-created).
- `uploads/blog-images/`: uploaded image storage (auto-created).

## Setup
1. Install dependencies:
   - `npm install`
2. Configure blog auth token env var:
   - `export BLOG_ADMIN_TOKEN="Zx7ZUXjoM9gn7W7p8omm"`
3. Start the server:
   - `npm start`
3. Server listens on:
   - `http://0.0.0.0:3000`

## Existing Calendar API
- `GET /`
  - health/info payload.
- `GET /calendar`
  - returns parsed `all_movies.json`.
- `GET /calendar/music`
  - returns parsed `all_music.json` with the venue room on each music event.

## Blog API
Base URL examples below assume local server: `http://localhost:3000`

### Data Model
Each post stores:
- `id`: unique id string
- `title`: post title
- `slug`: URL-safe unique slug
- `excerpt`: short summary
- `content`: full text content
- `seoTitle`: title used in metadata
- `seoDescription`: description used in metadata
- `imagePath`: server-relative image path (if uploaded)
- `publishedAt`: ISO timestamp
- `updatedAt`: ISO timestamp
- `imageUrl`: absolute URL added in API responses

### Endpoints
- `GET /api/blog/posts`
  - returns all posts, newest first.
- `GET /api/blog/posts/:slug`
  - returns one post by slug.
- `POST /api/blog/posts`
  - creates a post.
  - requires `Authorization: Bearer <BLOG_ADMIN_TOKEN>`
  - content type: `multipart/form-data`
  - required fields: `title`, `content`
  - optional fields: `excerpt`, `slug`, `seoTitle`, `seoDescription`, `image`
- `PUT /api/blog/posts/:id`
  - updates post by id.
  - requires `Authorization: Bearer <BLOG_ADMIN_TOKEN>`
  - content type: `multipart/form-data`
  - supports same fields as create.
- `DELETE /api/blog/posts/:id`
  - requires `Authorization: Bearer <BLOG_ADMIN_TOKEN>`
  - deletes a post and its image file (if present).

### Example: Create Post with Image
```bash
curl -X POST "http://localhost:3000/api/blog/posts" \
  -H "Authorization: Bearer Zx7ZUXjoM9gn7W7p8omm" \
  -F "title=TIFF Hidden Gems" \
  -F "content=Long-form content here..." \
  -F "excerpt=Quick summary for cards" \
  -F "seoTitle=TIFF Hidden Gems You Shouldn't Miss" \
  -F "seoDescription=A curated list of TIFF hidden gems." \
  -F "image=@/absolute/path/to/image.jpg"
```

### Example: Update Post
```bash
curl -X PUT "http://localhost:3000/api/blog/posts/<POST_ID>" \
  -H "Authorization: Bearer Zx7ZUXjoM9gn7W7p8omm" \
  -F "title=Updated title" \
  -F "content=Updated content"
```

### Example: Delete Post
```bash
curl -X DELETE "http://localhost:3000/api/blog/posts/<POST_ID>" \
  -H "Authorization: Bearer Zx7ZUXjoM9gn7W7p8omm"
```

## SEO / Indexing Routes
- `GET /blog`
  - HTML blog index page with links to each post.
- `GET /blog/:slug`
  - HTML detail page for one post.
  - includes canonical link and Open Graph metadata.
- `GET /sitemap.xml`
  - includes `/blog` and each `/blog/:slug` URL.
- `GET /robots.txt`
  - allows crawling and points crawlers to sitemap.

## Static Uploads
- Uploaded files are served from:
  - `GET /uploads/blog-images/<filename>`

## CORS
Whitelist currently includes:
- `https://calendar.ben.place`
- `http://localhost:3000`
- `http://localhost:5173`

If you deploy frontend/backend on different domains, add frontend origin to `whitelist` in `server.js`.

## Frontend Integration (localtheatreapp)
Frontend at `/home/ben/Programming/localtheatreapp` now uses this blog backend directly.

### Frontend changes made
- `src/Components/BlogView.tsx`
  - now calls `GET /api/blog/posts`
  - links posts by slug: `/blog/<slug>`
- `src/Components/BlogPage.tsx`
  - now calls `GET /api/blog/posts/:slug`
  - uses `useParams()` instead of URL splitting
- `src/main.tsx`
  - blog detail route changed to `/blog/:slug`

### API base URL used by frontend
- Uses `VITE_API_BASE` when provided.
- Falls back to `https://api.ben.place` if not set.

For local development, set this in `/home/ben/Programming/localtheatreapp/.env`:
```env
VITE_API_BASE=http://localhost:3000
```

Then run frontend normally.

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
and replaces `all_movies.json` and `all_music.json` beside `server.js`. Express
reads the movie file for every `GET /calendar` request. No restart is needed
when just the listings change.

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
| The Great Hall | Separate music file with `event_type` set to `music` and a `venue` field |

The shared calendar supplies public listings for two venues whose ticketing
sites returned challenges. Its coverage can differ from the venues' own
calendars. When no event URL is supplied, the link opens the venue's calendar.
The same data can fill missing days if another supported cinema fails.

### Scheduling and failures

The scheduled GitHub workflow runs every six hours over SSH, using the same
`OCI_HOST` and `OCI_SSH_KEY` secrets, `deploy` user, `/var/www/theatreserver`
directory and `venv` environment as the deployment workflow. For AWS, these
secrets must point to the instance serving the API. Use one schedule per
installation. The GitHub Actions **Scrape Theatres** workflow can also be
run manually. Deployments refresh missing calendar files and listings older than
six hours, then check both the local and public cinema and music feeds.

The scraper identifies itself as `TorontoCalendar`, checks robots.txt, spaces
requests to the same host at least four seconds apart, and respects longer
crawl delays. Challenges and rate limits stop requests to that host. Keep
`.calendar-backoff.json` between runs so Retry-After deadlines and the default
24-hour cooldown survive restarts. The `.calendar.lock` file prevents overlap.

A partial run keeps valid prior listings for missing days at affected venues,
reports the affected sources, and exits with status 1. Each file is replaced
atomically only when it has fresh listings. A run with no fresh data for a
file leaves the entire existing file in place. Check the workflow summary
for warnings and the dates in `GET /calendar` for freshness.

Optional Matrix alerts use `MATRIX_HOMESERVER_URL`, `MATRIX_ROOM_ID`, and
`MATRIX_ACCESS_TOKEN` from the environment or the server's `.env` file.

## Operational Notes
- Blog persistence is filesystem-based, not database-backed.
- Back up `data/blog_posts.json` and `uploads/blog-images/`.
- On multi-instance deployments, move storage to shared object storage/database.
- Blog write endpoints require `BLOG_ADMIN_TOKEN`.

## Quick Smoke Checklist
1. `npm start` in this repo.
2. `GET /api/blog/posts` returns JSON array.
3. `POST /api/blog/posts` with image succeeds.
4. `GET /blog/<slug>` returns HTML with correct metadata.
5. Frontend `Blog` view loads posts from this backend.
