import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { once } from 'node:events';
import { randomBytes } from 'node:crypto';
import { createApp } from '../app.js';

const adminToken = randomBytes(32).toString('hex');
const auth = { Authorization: 'Bearer ' + adminToken };
const json = { ...auth, 'Content-Type': 'application/json' };
const site = 'https://calendar.example.org';
const api = 'https://api.example.org';

function fixture(t) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'calendar-'));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  return directory;
}

async function serve(t, directory, options = {}) {
  const server = createApp({ directory, adminToken, publicUrl: site, apiUrl: api,
    trustProxy: 'loopback', requestsPerMinute: 120, ...options }).listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => {
    server.close();
    server.closeAllConnections();
  });
  return (route, options) => fetch('http://127.0.0.1:' + server.address().port + route, options);
}

test('calendar includes quiet venues, compresses and invalidates on file replacement', async t => {
  const directory = fixture(t);
  const file = path.join(directory, 'all_movies.json');
  const events = [{ source: 'New Cinema', title: 'Film' }];
  fs.writeFileSync(file, JSON.stringify(events));
  fs.writeFileSync(path.join(directory, 'all_music.json'), '[]');
  const show = { title: 'Film', source: 'Scotiabank Theatre Toronto', event_type: 'cineplex', format: 'IMAX' };
  fs.writeFileSync(path.join(directory, 'all_cineplex.json'), JSON.stringify([show]));
  const get = await serve(t, directory);
  const cineplex = await (await get('/calendar/cineplex?include=sources')).json();
  assert.deepEqual(cineplex.events, [show]);
  assert.deepEqual(cineplex.sources, [
    'Cineplex Cinemas Varsity and VIP', 'Cineplex Cinemas Yonge-Dundas and VIP', 'Scotiabank Theatre Toronto',
  ]);
  assert.deepEqual(await (await get('/calendar/cineplex')).json(), [show]);
  const route = '/calendar?include=sources';
  const response = await get(route, { headers: { Origin: site, 'Accept-Encoding': 'gzip' } });
  assert.equal(response.headers.get('content-encoding'), 'gzip');
  assert.equal(response.headers.get('access-control-allow-origin'), site);
  assert.match(response.headers.get('cache-control'), /max-age=300/);
  const data = await response.json();
  assert.deepEqual(data.events, events);
  assert.ok(data.sources.includes('New Cinema'));
  assert.ok(data.sources.includes('Innis College'));
  assert.deepEqual(await (await get('/calendar')).json(), events);
  const music = await (await get('/calendar/music?include=sources')).json();
  for (const venue of ["The Great Hall", "Lee's Palace", "Danforth Music Hall", "Meridian Hall", "Roy Thomson Hall"]) {
    assert.ok(music.sources.includes(venue), venue);
  }
  const headers = { 'If-None-Match': response.headers.get('etag'), 'Cache-Control': 'max-age=0' };
  assert.equal((await get(route, { headers })).status, 304);
  fs.writeFileSync(file + '.next', '[]');
  fs.renameSync(file + '.next', file);
  assert.deepEqual((await (await get(route, { headers })).json()).events, []);
});

test('request limit separates clients behind a trusted proxy', async t => {
  const get = await serve(t, fixture(t), { requestsPerMinute: 2 });
  const make = ip => get('/blog', { headers: { 'X-Forwarded-For': ip } });
  assert.equal((await make('192.0.2.1')).status, 200);
  assert.equal((await make('192.0.2.1')).status, 200);
  const blocked = await make('192.0.2.1');
  assert.equal(blocked.status, 429);
  assert.equal(blocked.headers.get('x-ratelimit-scope'), 'all');
  assert.ok(Number(blocked.headers.get('retry-after')) > 0);
  const html = await get('/blog/example', { headers: { 'X-Forwarded-For': '192.0.2.1', Accept: 'text/html' } });
  assert.equal(html.status, 429);
  assert.match(await html.text(), /angry-clock.svg/);
  assert.equal((await make('192.0.2.2')).status, 200);
});

test('failed logins are throttled independently of public pages', async t => {
  const get = await serve(t, fixture(t));
  for (let i = 0; i < 8; i++) assert.equal((await get('/api/blog/admin')).status, 401);
  assert.equal((await get('/api/blog/admin')).status, 429);
  assert.equal((await get('/blog')).status, 200);
});

test('private token and previous posts survive migration and a fresh app', async t => {
  const directory = fixture(t);
  fs.mkdirSync(path.join(directory, 'data'));
  const legacy = path.join(directory, 'data/blog_posts.json');
  fs.writeFileSync(legacy, JSON.stringify([{ title: 'Legacy', slug: 'old', publishedAt: '2026-01-01', content: 'Old article' }]));
  const get = await serve(t, directory, { adminToken: '' });
  const token = path.join(directory, 'data/blog/admin-token');
  assert.equal(fs.statSync(token).mode & 0o777, 0o600);
  const headers = { Authorization: 'Bearer ' + fs.readFileSync(token, 'utf8').trim() };
  assert.equal((await get('/api/blog/admin', { headers })).status, 200);
  fs.writeFileSync(legacy, '[]');
  const next = await serve(t, directory, { adminToken: '' });
  assert.equal((await next('/api/blog/admin', { headers })).status, 200);
  assert.match(await (await next('/blog/old')).text(), /Old article/);
  assert.equal((await next('/data/blog/admin-token')).status, 404);
});

test('publish, render HTML and metadata, edit, restart and delete', async t => {
  const directory = fixture(t);
  const get = await serve(t, directory);
  const url = '/api/blog/posts';
  assert.equal((await get(url, { method: 'POST' })).status, 401);
  const body = new FormData();
  body.set('title', 'Café & Film');
  body.set('content', 'First paragraph\n\n<script>example</script>');
  body.set('seoTitle', 'Toronto screenings');
  body.set('seoDescription', 'Watch </script> & enjoy');
  body.set('image', new Blob(['bad'], { type: 'image/jpeg' }), 'photo.jpg');
  assert.equal((await get(url, { method: 'POST', headers: auth, body })).status, 400);
  body.set('image', new Blob([Buffer.from('R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==', 'base64')]), 'cover.gif');
  const response = await get(url, { method: 'POST', headers: auth, body });
  assert.equal(response.status, 201);
  const post = await response.json();
  assert.equal(post.slug, 'cafe-film');
  assert.equal(post.imageUrl, api + post.imagePath);
  assert.equal((await get(post.imagePath)).status, 200);
  const article = '/blog/' + post.slug;
  assert.ok((await (await get('/blog')).text()).includes('href="' + article + '"'));
  const html = await (await get(article)).text();
  assert.ok(html.includes('<title>Toronto screenings</title>'));
  assert.ok(html.includes('rel="canonical" href="' + site + article + '"'));
  assert.ok(html.includes('property="og:image" content="' + post.imageUrl + '"'));
  assert.ok(html.includes('<p>First paragraph</p><p>&lt;script&gt;example&lt;/script&gt;</p>'));
  const structured = JSON.parse(html.split('application/ld+json">')[1].split('</script>')[0]);
  assert.equal(structured['@type'], 'BlogPosting');
  assert.equal(structured.description, 'Watch </script> & enjoy');
  assert.ok((await (await get('/sitemap.xml')).text()).includes(site + article));
  assert.ok((await (await get('/robots.txt')).text()).includes(site + '/sitemap.xml'));
  const duplicate = await get(url, { method: 'POST', headers: json, body: JSON.stringify({ title: post.title, content: 'Other' }) });
  assert.equal((await duplicate.json()).slug, 'cafe-film-2');
  const edit = url + '/' + post.id;
  assert.equal((await get(edit, { method: 'PUT', headers: json, body: '{"content":"Updated"}' })).status, 200);
  const restart = await serve(t, directory);
  assert.match(await (await restart(article)).text(), /Updated/);
  assert.equal((await restart(edit, { method: 'DELETE' })).status, 401);
  assert.equal((await restart(edit, { method: 'DELETE', headers: auth })).status, 200);
  assert.equal((await restart(article)).status, 404);
  assert.equal((await restart(post.imagePath)).status, 404);
});

const moviePath = (title = 'Festival: Test (2026)') => '/api/movies/details?' +
  new URLSearchParams({ kind: 'cinema', source: 'Revue Cinema', title });

function filmFixture(t) {
  const directory = fixture(t);
  fs.writeFileSync(path.join(directory, 'all_movies.json'), JSON.stringify([
    { source: 'Revue Cinema', title: 'Festival: Test (2026)', runtime: 0 },
  ]));
  fs.writeFileSync(path.join(directory, 'all_cineplex.json'), JSON.stringify([
    { source: 'Varsity', title: 'Test', runtime: 120 },
  ]));
  return directory;
}

test('only published films reach TMDB, simultaneous requests share a lookup and responses omit credentials', async t => {
  const directory = filmFixture(t);
  const tmdbKey = randomBytes(16).toString('hex');
  const calls = [];
  const tmdbFetch = async (url, options) => {
    assert.equal(url.origin, 'https://api.themoviedb.org');
    assert.equal(options.redirect, 'error');
    assert.ok(url.searchParams.get('api_key') === tmdbKey);
    calls.push(url.pathname);
    if (url.pathname === '/3/movie/7') return Response.json({ runtime: 93 });
    assert.equal(url.searchParams.get('query'), 'Test');
    await new Promise(resolve => setTimeout(resolve, 25));
    return Response.json({ results: [{
      id: 7, overview: 'A film', release_date: '2026-01-01', genre_ids: [18], privateField: tmdbKey,
    }] });
  };
  const get = await serve(t, directory, { tmdbKey, tmdbFetch });
  assert.equal((await get(moviePath('Unlisted'))).status, 404);
  assert.equal((await get('/api/movies/details?kind=music&source=x&title=y')).status, 400);
  assert.equal(calls.length, 0);
  const responses = await Promise.all([get(moviePath()), get(moviePath())]);
  responses.push(await get(moviePath()));
  for (const response of responses) {
    assert.equal(response.status, 200);
    assert.ok(!JSON.stringify([...response.headers]).includes(tmdbKey));
    assert.deepEqual(await response.json(), {
      overview: 'A film', release_date: '2026-01-01', genre_ids: [18], runtime: 93,
    });
  }
  assert.deepEqual(calls, ['/3/search/movie', '/3/movie/7']);
  const cineplex = await get('/api/movies/details?kind=cineplex&source=Varsity&title=Test');
  assert.equal((await cineplex.json()).overview, 'A film');
  assert.deepEqual(calls, ['/3/search/movie', '/3/movie/7', '/3/search/movie']);
  fs.writeFileSync(path.join(directory, 'all_movies.json'), '[]');
  assert.equal((await get(moviePath())).status, 404);
});

test('movie throttling is per IP, exposes retry time and leaves calendars available', async t => {
  const get = await serve(t, filmFixture(t), {
    tmdbKey: 'test', movieRequestsPerMinute: 1, tmdbFetch: async () => Response.json({ results: [] }),
  });
  const lookup = ip => get(moviePath(), { headers: { 'X-Forwarded-For': ip, Origin: site } });
  assert.equal((await lookup('192.0.2.1')).status, 200);
  const limited = await lookup('192.0.2.1');
  assert.equal(limited.status, 429);
  assert.equal(limited.headers.get('x-ratelimit-scope'), 'movies');
  assert.match(limited.headers.get('access-control-expose-headers'), /Retry-After/);
  assert.ok(Number(limited.headers.get('retry-after')) > 0);
  assert.equal(limited.headers.get('cache-control'), 'no-store');
  assert.equal((await lookup('192.0.2.2')).status, 200);
  assert.equal((await get('/calendar', { headers: { 'X-Forwarded-For': '192.0.2.1' } })).status, 200);
});

test('upstream cooldown is honored, failures never forward the upstream URL', async t => {
  const directory = filmFixture(t);
  let calls = 0;
  const get = await serve(t, directory, { tmdbKey: 'test', tmdbFetch: async () => {
    calls++;
    return new Response('Private upstream error', { status: 429, headers: { 'Retry-After': '90' } });
  } });
  for (let i = 0; i < 2; i++) {
    const res = await get(moviePath());
    assert.equal(res.status, 429);
    assert.ok(Number(res.headers.get('Retry-After')) >= 89);
    assert.doesNotMatch(await res.text(), /Private/);
  }
  assert.equal(calls, 1);
  const offline = await serve(t, directory, {
    tmdbKey: 'test', tmdbFetch: async url => { throw new Error(String(url)); },
  });
  const response = await offline(moviePath());
  assert.equal(response.status, 502);
  assert.doesNotMatch(await response.text(), /api_key|themoviedb/);
  const unconfigured = await serve(t, directory, { tmdbKey: '' });
  assert.equal((await unconfigured(moviePath())).status, 503);
  assert.equal((await unconfigured('/calendar')).status, 200);
});
