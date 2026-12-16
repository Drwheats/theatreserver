import express from 'express';
import path from 'node:path';
import fs from 'node:fs';
import cors from 'cors';
import compression from 'compression';
import { rateLimit } from 'express-rate-limit';
import { fileURLToPath } from 'node:url';
import { registerCalendars } from './calendar.js';
import { registerMovies } from './movies.js';
import { registerBlog } from './blog.js';
import { busyPage } from './blog-pages.js';

const entry = fileURLToPath(import.meta.url);
const root = path.dirname(entry);
const venues = JSON.parse(fs.readFileSync(path.join(root, 'venues.json'), 'utf8'));

export function createApp({
  directory = root,
  publicUrl = process.env.PUBLIC_SITE_URL || 'https://calendar.ben.place',
  apiUrl = process.env.PUBLIC_API_URL || 'https://api.ben.place',
  adminToken = process.env.BLOG_ADMIN_TOKEN,
  tmdbKey = process.env.TMDB_API_KEY,
  movieRequestsPerMinute = Number(process.env.MOVIE_REQUESTS_PER_MINUTE || 20),
  tmdbFetch = fetch,
  trustProxy = process.env.TRUST_PROXY || 'loopback',
  requestsPerMinute = Number(process.env.REQUESTS_PER_MINUTE || 120),
} = {}) {
  const app = express();
  const site = new URL(publicUrl).origin;
  const api = new URL(apiUrl).origin;
  app.disable('x-powered-by');
  app.set('trust proxy', trustProxy);
  app.use(cors({
    origin: [site, api, 'http://localhost:3000', 'http://localhost:5173', 'http://127.0.0.1:5173'],
    methods: ['GET', 'POST', 'PUT', 'DELETE'],
    maxAge: 600,
    exposedHeaders: ['Retry-After', 'X-RateLimit-Scope'],
  }));
  app.use((_req, res, next) => {
    res.set('X-Content-Type-Options', 'nosniff');
    next();
  });
  app.get('/', (_req, res) => res.json({ status: 'ok', time: new Date().toISOString() }));
  app.use(rateLimit({
    windowMs: 60_000, limit: requestsPerMinute, standardHeaders: 'draft-7', legacyHeaders: false,
    handler: (req, res) => {
      res.set({ 'Cache-Control': 'no-store', 'X-RateLimit-Scope': 'all' }).status(429);
      if (/^\/blog(?:\/|$)/.test(req.path) && req.accepts(['json', 'html']) === 'html') {
        return res.type('html').send(busyPage(site, Number(res.get('Retry-After')) || 60));
      }
      return res.json({ error: 'Too many requests. Try again shortly.' });
    },
  }));
  const findMovie = registerCalendars(app, directory, venues);
  app.use(compression());
  registerMovies(app, { findMovie, tmdbKey, movieRequestsPerMinute, tmdbFetch });
  registerBlog(app, { directory, site, api, adminToken });
  app.use((error, _req, res, _next) => {
    const status = error.code === 'LIMIT_FILE_SIZE' ? 413 :
      error.name === 'MulterError' ? 400 : error.status || 500;
    if (status >= 500) console.error('Request failed', error.message);
    const message = status === 413 ? 'Upload or post is too large.' :
      status >= 500 ? 'Service temporarily unavailable.' : 'Invalid request.';
    res.status(status).json({ error: message });
  });
  return app;
}
