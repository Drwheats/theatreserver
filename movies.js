import { rateLimit } from 'express-rate-limit';

function movieTitle(event) {
  let title = event.title.replace('$5 ', '');
  if (/revue/i.test(event.source)) {
    title = title.replace(/^[^:]+:\s*/, '').replace(/ - .*$/, '').replace(/\s*\(\d{4}\)$/, '');
  }
  return title.trim();
}

export function registerMovies(app, { findMovie, tmdbKey, movieRequestsPerMinute, tmdbFetch }) {
  const cache = new Map();
  const pending = new Map();
  let upstreamRetryAt = 0;

  function limited(res) {
    return res.set({ 'Cache-Control': 'no-store', 'X-RateLimit-Scope': 'movies' }).status(429)
      .json({ error: 'Too many movie requests. Try again shortly.' });
  }

  function upstreamLimited(res) {
    const seconds = Math.max(1, Math.ceil((upstreamRetryAt - Date.now()) / 1000));
    res.set('Retry-After', String(seconds));
    return limited(res);
  }

  async function tmdb(path, params = {}) {
    const url = new URL('https://api.themoviedb.org/3/' + path);
    url.search = new URLSearchParams({ ...params, api_key: tmdbKey });
    const response = await tmdbFetch(url, { redirect: 'error', signal: AbortSignal.timeout(5000) });
    if (response.status === 429) {
      const retry = response.headers.get('Retry-After');
      const seconds = Number(retry) || (Date.parse(retry) - Date.now()) / 1000;
      upstreamRetryAt = Math.max(upstreamRetryAt, Date.now() + (seconds > 0 ? seconds : 60) * 1000);
    }
    if (!response.ok) throw new Error('Movie service unavailable');
    return response.json();
  }

  async function lookup(query, needRuntime) {
    const movie = (await tmdb('search/movie', { query })).results?.[0];
    if (!movie) return {};
    // Only these fields are used by the calendar. Never forward upstream errors or URLs.
    const details = {
      overview: movie.overview,
      release_date: movie.release_date,
      genre_ids: movie.genre_ids,
    };
    if (needRuntime && Number.isInteger(movie.id) && Date.now() >= upstreamRetryAt) {
      try {
        const { runtime } = await tmdb('movie/' + movie.id);
        if (Number.isInteger(runtime) && runtime > 0) details.runtime = runtime;
      } catch { /* A missing runtime shouldn't hide the overview. */ }
    }
    return details;
  }

  const limit = rateLimit({
    windowMs: 60_000, limit: movieRequestsPerMinute, standardHeaders: 'draft-7',
    legacyHeaders: false, handler: (_req, res) => limited(res),
  });
  app.get('/api/movies/details', limit, async (req, res) => {
    res.set('Cache-Control', 'no-store');
    if (!tmdbKey) return res.status(503).json({ error: 'Movie details are unavailable.' });
    const { kind, source, title } = req.query;
    if (!['cinema', 'cineplex'].includes(kind) || typeof source !== 'string' || typeof title !== 'string') {
      return res.status(400).json({ error: 'Provide a listed movie and theatre.' });
    }
    try {
      // Look up only published screenings. Visitors cannot supply an upstream URL or search.
      const event = await findMovie(kind, source, title);
      const query = event && movieTitle(event);
      if (!query) return res.status(404).json({ error: 'Screening not found.' });
      const key = JSON.stringify([query, !event.runtime]);
      let entry = cache.get(key);
      if (!entry || entry.until <= Date.now()) {
        if (Date.now() < upstreamRetryAt) return upstreamLimited(res);
        if (!pending.has(key)) {
          const request = lookup(query, !event.runtime).then(details => {
            const value = { details, until: Date.now() + 6 * 60 * 60_000 };
            cache.delete(key);
            if (cache.size >= 1000) cache.delete(cache.keys().next().value);
            cache.set(key, value);
            return value;
          }).finally(() => pending.delete(key));
          pending.set(key, request);
        }
        entry = await pending.get(key);
      }
      return res.set('Cache-Control', 'private, max-age=3600').json(entry.details);
    } catch {
      // Fetch errors can contain the URL and API key. Keep them out of responses and logs.
      if (Date.now() < upstreamRetryAt) return upstreamLimited(res);
      return res.status(502).json({ error: 'Movie details are unavailable.' });
    }
  });
}
