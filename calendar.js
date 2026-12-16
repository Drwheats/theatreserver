import { createHash } from 'node:crypto';
import { readFile, stat } from 'node:fs/promises';
import { promisify } from 'node:util';
import { gzip } from 'node:zlib';
import { join } from 'node:path';

const compress = promisify(gzip);

async function representation(value) {
  const body = Buffer.from(JSON.stringify(value));
  const etag = 'W/"' + createHash('sha256').update(body).digest('hex') + '"';
  return { body, etag, gzip: await compress(body) };
}

// One parse and compression per file revision, including during concurrent requests.
function calendarFile(file, sources) {
  let snapshot;
  let pending;
  async function readSnapshot() {
    const info = await stat(file);
    const revision = [info.ino, info.size, info.mtimeMs].join('-');
    if (snapshot?.revision === revision) return snapshot;
    const events = JSON.parse(await readFile(file, 'utf8'));
    if (!Array.isArray(events)) throw new Error('Expected a calendar array');
    const names = [...new Set([...sources, ...events.map(event => event.source).filter(Boolean)])];
    const [legacy, full] = await Promise.all([
      representation(events), representation({ sources: names, events }),
    ]);
    snapshot = { revision, events, legacy, full };
    return snapshot;
  }

  function load() {
    pending ??= readSnapshot().finally(() => { pending = undefined; });
    return pending;
  }

  async function serve(req, res) {
    try {
      const current = await load();
      const data = req.query.include === 'sources' ? current.full : current.legacy;
      res.type('json').vary('Accept-Encoding').set({
        'Cache-Control': 'public, max-age=300, s-maxage=900, stale-while-revalidate=60',
        ETag: data.etag,
      });
      if (req.fresh) return res.status(304).end();
      if (req.acceptsEncodings('gzip', 'identity') === 'gzip') {
        return res.set('Content-Encoding', 'gzip').send(data.gzip);
      }
      return res.send(data.body);
    } catch (error) {
      console.error('Calendar read failed', error.message);
      return res.set('Cache-Control', 'no-store').status(503).json({ error: 'Calendar temporarily unavailable' });
    }
  }
  return { load, serve };
}

export function registerCalendars(app, directory, venues) {
  const movies = new Map();
  for (const [kind, url, file] of [
    ['cinema', '/calendar', 'all_movies.json'],
    ['music', '/calendar/music', 'all_music.json'],
    ['cineplex', '/calendar/cineplex', 'all_cineplex.json'],
  ]) {
    const calendar = calendarFile(join(directory, file), Object.keys(venues[kind]));
    app.get(url, calendar.serve);
    if (kind !== 'music') movies.set(kind, calendar.load);
  }
  return async (kind, source, title) => {
    const load = movies.get(kind);
    if (!load) return;
    const { events } = await load();
    return events.find(event => event.source === source && event.title === title);
  };
}
