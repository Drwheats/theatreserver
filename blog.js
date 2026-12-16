import { randomBytes, randomUUID, timingSafeEqual, createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import express from 'express';
import multer from 'multer';
import { rateLimit } from 'express-rate-limit';
import { registerBlogPages } from './blog-pages.js';

function digest(value) {
  return createHash('sha256').update(value).digest();
}

function adminKey(folder, configured) {
  if (configured) {
    // Never use the example credential published in the original README.
    if (digest(configured).toString('hex') === '991093f30cc60dff5222b15fc3d4b8340a2158a65fecf272aed8f7050c430161' || configured.length < 20) {
      console.error('Replace the insecure BLOG_ADMIN_TOKEN before using the editor.');
      return null;
    }
    return digest(configured);
  }
  const filename = path.join(folder, 'admin-token');
  if (!fs.existsSync(filename)) {
    fs.writeFileSync(filename, randomBytes(32).toString('hex') + '\n', { flag: 'wx', mode: 0o600 });
    console.log('Generated a private blog admin token in data/blog/admin-token');
  }
  const token = fs.readFileSync(filename, 'utf8').trim();
  return token.length >= 32 ? digest(token) : null;
}

function uniqueSlug(posts, desired, id) {
  const base = desired.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
    .replace(/[^a-z0-9]+/g, '-').slice(0, 100).replace(/^-|-$/g, '') || 'post-' + Date.now();
  let slug = base;
  for (let n = 2; posts.some(p => p.slug === slug && p.id !== id); n++) slug = base + '-' + n;
  return slug;
}

function imageExtension(buffer) {
  if (buffer.subarray(0, 3).equals(Buffer.from('ffd8ff', 'hex'))) return 'jpg';
  if (buffer.subarray(0, 8).equals(Buffer.from('89504e470d0a1a0a', 'hex'))) return 'png';
  if (/^GIF8[79]a/.test(buffer.toString('latin1', 0, 6))) return 'gif';
  if (buffer.toString('latin1', 0, 4) === 'RIFF' && buffer.toString('latin1', 8, 12) === 'WEBP') return 'webp';
  return null;
}

export function registerBlog(app, { directory, site, api, adminToken }) {
  const folder = path.join(directory, 'data', 'blog');
  const filename = path.join(folder, 'posts.json');
  const legacy = path.join(directory, 'data', 'blog_posts.json');
  const images = path.join(directory, 'uploads', 'blog-images');
  fs.mkdirSync(folder, { recursive: true, mode: 0o700 });
  fs.mkdirSync(images, { recursive: true });
  if (!fs.existsSync(filename)) {
    if (fs.existsSync(legacy)) fs.copyFileSync(legacy, filename, fs.constants.COPYFILE_EXCL);
    else fs.writeFileSync(filename, '[]', { flag: 'wx' });
  }
  const secret = adminKey(folder, adminToken);
  const imageUrl = p => p.imagePath ? api + p.imagePath : null;
  const publicPost = p => ({ ...p, imageUrl: imageUrl(p) });
  let posts;
  function read() {
    if (!posts) {
      const data = JSON.parse(fs.readFileSync(filename, 'utf8'));
      if (!Array.isArray(data)) throw new Error('Invalid blog data');
      posts = data.sort((a, b) => b.publishedAt.localeCompare(a.publishedAt));
    }
    return posts;
  }

  // All mutations run synchronously inside a single Express process. Publish
  // the new snapshot only after a successful atomic write.
  function save(next) {
    const temp = filename + '.' + randomUUID();
    try {
      fs.writeFileSync(temp, JSON.stringify(next, null, 2), { flag: 'wx', mode: 0o600 });
      fs.renameSync(temp, filename);
      posts = next;
    } finally {
      fs.rmSync(temp, { force: true });
    }
  }
  function removeImage(imagePath) {
    if (!imagePath || !/^\/uploads\/blog-images\/[\w.-]+\.(png|gif|webp|jpe?g)$/i.test(imagePath)) return;
    try {
      fs.rmSync(path.join(images, path.basename(imagePath)), { force: true });
    } catch (error) {
      console.warn('Could not remove obsolete image', error.message);
    }
  }

  const loginLimit = rateLimit({
    limit: 8, windowMs: 15 * 60_000, skipSuccessfulRequests: true,
    requestWasSuccessful: (_req, res) => res.statusCode !== 401,
    standardHeaders: 'draft-7', legacyHeaders: false,
    handler: (_req, res) => res.set('X-RateLimit-Scope', 'admin').status(429)
      .json({ error: 'Too many failed attempts. Please wait 15 minutes.' }),
  });
  const authorize = [
    (_req, res, next) => { res.set('Cache-Control', 'no-store'); next(); },
    loginLimit,
    (req, res, next) => {
      if (!secret) return res.status(503).json({ error: 'Blog login is not configured.' });
      const value = req.get('authorization') || '';
      if (!value.startsWith('Bearer ') || !timingSafeEqual(secret, digest(value.slice(7)))) {
        return res.status(401).json({ error: 'Invalid admin token.' });
      }
      next();
    },
  ];
  const upload = multer({
    storage: multer.memoryStorage(),
    limits: { fileSize: 8 * 1024 * 1024, fields: 10, files: 1, fieldSize: 500_000 },
  });
  const edit = [...authorize, express.json({ limit: '600kb' }), upload.single('image')];
  app.use('/uploads/blog-images', express.static(images, { immutable: true, maxAge: '1y', index: false }));
  app.get('/api/blog/admin', ...authorize, (_req, res) => res.json(read().map(publicPost)));
  app.get('/api/blog/posts', (_req, res) => res.json(read().map(publicPost)));
  app.get('/api/blog/posts/:slug', (req, res) => {
    const post = read().find(p => p.slug === req.params.slug);
    if (!post) return res.status(404).json({ error: 'Post not found' });
    res.json(publicPost(post));
  });

  function publish(req, res) {
    const entries = read();
    const previous = req.params.id ? entries.find(p => p.id === req.params.id) : undefined;
    if (req.params.id && !previous) return res.status(404).json({ error: 'Post not found' });
    const field = (key, fallback = '') => {
      const value = req.body?.[key] ?? previous?.[key] ?? fallback;
      if (typeof value !== 'string') throw Object.assign(new Error('Invalid field'), { status: 400 });
      return value.trim();
    };
    const title = field('title');
    const content = field('content');
    if (!title || !content || title.length > 240 || content.length > 200_000) {
      return res.status(400).json({ error: 'Provide a title and post within the length limits.' });
    }
    const excerpt = field('excerpt');
    const now = new Date().toISOString();
    const post = {
      id: previous?.id ?? randomUUID(), publishedAt: previous?.publishedAt ?? now, updatedAt: now,
      title, content, excerpt,
      slug: uniqueSlug(entries, field('slug') || title, previous?.id),
      seoTitle: field('seoTitle') || title,
      seoDescription: field('seoDescription') || excerpt || content.slice(0, 160),
      imageAlt: field('imageAlt'),
      imagePath: previous?.imagePath ?? null,
    };
    if (req.file) {
      const ext = imageExtension(req.file.buffer);
      if (!ext) return res.status(400).json({ error: 'Use a JPEG, PNG, GIF or WebP image.' });
      const name = randomUUID() + '.' + ext;
      fs.writeFileSync(path.join(images, name), req.file.buffer, { flag: 'wx' });
      post.imagePath = '/uploads/blog-images/' + name;
    } else if (req.body?.removeImage === 'true') {
      post.imagePath = null;
    }
    try {
      save(previous ? entries.map(p => p.id === post.id ? post : p) : [post, ...entries]);
    } catch (error) {
      if (req.file) removeImage(post.imagePath);
      throw error;
    }
    if (previous?.imagePath !== post.imagePath) removeImage(previous?.imagePath);
    res.status(previous ? 200 : 201).json(publicPost(post));
  }

  app.post('/api/blog/posts', ...edit, publish);
  app.put('/api/blog/posts/:id', ...edit, publish);
  app.delete('/api/blog/posts/:id', ...authorize, (req, res) => {
    const entries = read();
    const post = entries.find(p => p.id === req.params.id);
    if (!post) return res.status(404).json({ error: 'Post not found' });
    save(entries.filter(p => p.id !== post.id));
    removeImage(post.imagePath);
    res.json({ ok: true });
  });
  registerBlogPages(app, { site, read, imageUrl });
}
