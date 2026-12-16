const entities = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
const escape = s => String(s ?? '').replace(/[&<>"']/g, c => entities[c]);
const formatDate = new Intl.DateTimeFormat('en-CA', {
  month: 'long', day: 'numeric', year: 'numeric', timeZone: 'America/Toronto',
});
const blogTitle = 'Toronto cinema and music journal';
const styles = `
  * { box-sizing:border-box }
  body { margin:0; color:#191c29; background:linear-gradient(135deg,#ede9fe,#fff4f8 45%,#fff); min-height:100vh; font:16px/1.65 system-ui,sans-serif }
  main { width:min(94%,760px); margin:auto; padding:36px 12px 80px }
  nav { display:flex; flex-wrap:wrap; gap:24px; border-bottom:1px solid #db277733; margin-bottom:42px; padding-bottom:20px }
  a { color:#be185d; font-weight:650; text-underline-offset:4px }
  h1,h2 { line-height:1.16; letter-spacing:-.035em; overflow-wrap:anywhere }
  h1 { font-size:clamp(2.3rem,6vw,3.6rem); margin:12px 0 24px }
  h2 { font-size:1.65rem; margin:8px 0 }
  h2 a { color:inherit; text-decoration:none }
  a:hover { text-decoration:underline }
  time { font-size:.92rem; color:#6b5266 }
  img { display:block; width:100%; max-height:70vh; object-fit:contain; border-radius:14px; margin:24px 0 }
  p { overflow-wrap:anywhere; white-space:pre-wrap; font:1.18rem/1.8 Georgia,serif }
  .card { padding:24px; margin:24px 0; background:#ffffffdb; border:1px solid #fbcfe8; border-radius:16px }
  @media(prefers-color-scheme:dark){body{background:#191725;color:#f9fafb}.card{background:#282433;border-color:#493347}time,a{color:#f9a8d4}}
`;

export function busyPage(site, seconds) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>Too many requests</title><style>${styles}</style></head>
    <body><main><article class="card">
    <img src="${escape(site)}/angry-clock.svg" alt="Angry alarm clock" style="width:54px">
    <h2>Too many requests</h2>
    <p id="wait">Try again in <span role="timer">${seconds}</span> seconds.</p>
    <a href="">Reload this page</a></article></main>
    <script>
      const until = Date.now() + ${seconds} * 1000;
      const timer = setInterval(() => {
        const left = Math.ceil((until - Date.now()) / 1000);
        if (left > 0) document.querySelector('[role=timer]').textContent = left;
        else {
          clearInterval(timer);
          document.getElementById('wait').textContent = 'You can try again now.';
        }
      }, 1000);
    </script></body></html>`;
}

function layout({ title, description, canonical, content, post, image }) {
  const structured = post && {
    '@context': 'https://schema.org', '@type': 'BlogPosting',
    headline: post.title, description, datePublished: post.publishedAt, dateModified: post.updatedAt,
    mainEntityOfPage: canonical, image: image || undefined,
    author: { '@type': 'Organization', name: "What's playing in Toronto?" },
  };
  return `<!doctype html>
<html lang="en-CA"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${escape(title)}</title>
<link rel="canonical" href="${escape(canonical)}">
<meta name="description" content="${escape(description)}">
<meta property="og:type" content="${post ? 'article' : 'website'}">
<meta property="og:title" content="${escape(title)}">
<meta property="og:description" content="${escape(description)}">
<meta property="og:url" content="${escape(canonical)}">
<meta name="twitter:card" content="${image ? 'summary_large_image' : 'summary'}">
${image ? `<meta property="og:image" content="${escape(image)}"><meta property="og:image:alt" content="${escape(post.imageAlt || post.title)}">` : ''}
${post ? `<script type="application/ld+json">${JSON.stringify(structured).replace(/</g, '\\u003c')}</script>` : ''}
<style>${styles}</style></head>
<body><main><nav><a href="/">What's playing in Toronto?</a><a href="/today">Today</a><a href="/blog">Blog</a></nav>
${content}</main></body></html>`;
}

export function registerBlogPages(app, { site, read, imageUrl }) {
  const articlePath = p => '/blog/' + encodeURIComponent(p.slug);
  const image = p => p.imagePath
    ? `<img src="${escape(imageUrl(p))}" alt="${escape(p.imageAlt || p.title)}" loading="lazy">` : '';
  const date = p => `<time datetime="${escape(p.publishedAt)}">${formatDate.format(new Date(p.publishedAt))}</time>`;
  app.get('/blog', (_req, res) => {
    const items = read().map(p => `<article class="card">${date(p)}
      <h2><a href="${articlePath(p)}">${escape(p.title)}</a></h2>
      ${image(p)}<p>${escape(p.excerpt || p.content.slice(0, 180))}</p>
      <a href="${articlePath(p)}">Read article →</a></article>`).join('');
    res.type('html').send(layout({
      title: blogTitle, canonical: site + '/blog',
      description: "News and features about Toronto's independent cinemas, screenings and live music.",
      content: `<h1>${blogTitle}</h1>${items || '<p>No stories yet. <a href="/week">Explore this week’s events</a>.</p>'}`,
    }));
  });
  app.get('/blog/:slug', (req, res) => {
    const post = read().find(p => p.slug === req.params.slug);
    if (!post) return res.status(404).type('html').send('<h1>Article not found</h1><a href="/blog">Back to the blog</a>');
    const paragraphs = post.content.split(/\r?\n\s*\r?\n/).map(s => '<p>' + escape(s) + '</p>').join('');
    res.type('html').send(layout({
      title: post.seoTitle || post.title, description: post.seoDescription || post.excerpt || post.content.slice(0, 160),
      canonical: site + articlePath(post), post, image: imageUrl(post),
      content: `<article>${date(post)}<h1>${escape(post.title)}</h1>${image(post)}${paragraphs}</article>
        <a href="/blog">← All articles</a>`,
    }));
  });
  app.get('/sitemap.xml', (_req, res) => {
    const urls = ['/', '/today', '/week', '/month', '/blog'].map(route =>
      `<url><loc>${escape(site + route)}</loc></url>`);
    for (const post of read()) {
      urls.push(`<url><loc>${escape(site + articlePath(post))}</loc><lastmod>${escape(post.updatedAt || post.publishedAt)}</lastmod></url>`);
    }
    res.type('application/xml').send(`<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">${urls.join('\n')}</urlset>`);
  });
  app.get('/robots.txt', (_req, res) => res.type('text/plain').send(
    `User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: ${site}/sitemap.xml\n`));
}
