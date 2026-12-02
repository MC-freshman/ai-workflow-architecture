// Online discovery of public mind maps ("别人的成果").
// Real endpoints (verified 2026-11-08):
//   XMind Gallery   https://xmind.app/_api/share/maps?limit=&offset=&lang=
//   Featured maps   https://xmind.app/_api/share/featured-maps?limit=&offset=&lang=
//   Shared files    https://xmindshare.xmind.com/files/<fileUrl>  (+ fallback hosts)
//   Templates       https://templates.xmind.com  (Nuxt SSR) / sitemap.xml
//   GitHub API      https://api.github.com/search/repositories | /search/code (token)
//   Web search      Bing -> DuckDuckGo -> Google -> Baidu (automatic fallback)
import path from 'node:path';
import { parse as parseHtml } from 'node-html-parser';
import { httpGet, httpGetJson, httpFirst, fail, need, clamp, stripTags, atomicWrite, normalizePath, log } from './util.mjs';
import { readXmind } from './xmind.mjs';
import { toIndented, parseHtmlOutline } from './convert.mjs';
import { stats, sheetSummary } from './model.mjs';

const GALLERY = 'https://xmind.app';
const TEMPLATES = 'https://templates.xmind.com';
const FILE_HOSTS = ['https://xmindshare.xmind.com/', 'https://share.xmind.app/', 'https://xmind.app/'];
// Cache gallery records so detail/download calls do not re-page the whole catalogue.
const galleryCache = new Map();

const slug = (s) => String(s || '').toLowerCase().trim().replace(/[^a-z0-9\u4e00-\u9fff]+/g, '-').replace(/^-|-$/g, '').slice(0, 80);
const clean = (s) => stripTags(String(s || '')).replace(/\s+/g, ' ').trim();
const abs = (href, base) => { try { return new URL(href, base).toString(); } catch { return href; } };

function mapRecord(m) {
  const title = m.topic || '(未命名)';
  const id = m.id || '';
  return {
    id, title, description: clean(m.description), author: clean(m.userName || m.socialName || m.profileName || ''),
    lang: m.lang || '', downloads: m.downloads ?? 0, views: m.views ?? 0,
    created: m.created || m.formatedTime || null, downloadable: m.downloadable === 1 || m.downloadable === true,
    previewUrl: m.previewUrl || null, thumbnailUrl: m.thumbnailUrl || null,
    galleryUrl: `${GALLERY}/mindmap/${encodeURIComponent(slug(title))}/${id}/?from=gallery`,
    templateUrl: `${TEMPLATES}/templates/${slug(title)}-${id.toLowerCase()}`,
    fileUrl: m.fileUrl || null,
  };
}

// ---------------------------------------------------------------- XMind official gallery

/**
 * Search the official XMind Gallery (public maps submitted by users).
 * The upstream API has no keyword parameter, so we page through and filter locally.
 */
export async function gallerySearch({ query = '', lang = 'all', limit = 20, featured = false, maxPages = 6, sortBy = 'views' } = {}) {
  const want = clamp(limit, 1, 100, 20);
  const pages = clamp(maxPages, 1, 20, 6);
  const q = String(query || '').trim().toLowerCase();
  const endpoint = featured ? '/_api/share/featured-maps' : '/_api/share/maps';
  const collected = [], errors = [];
  const langs = (lang && lang !== 'all') ? [String(lang)] : ['', 'zh', 'en'];
  let nextFromApi = null;
  for (const lg of langs) {
    let cursor = '', page = 0, batchCount = 0;
    while (page < pages && batchCount < want * (q ? 6 : 1)) {
      const params = new URLSearchParams({ limit: '99' });
      if (lg) params.set('lang', lg);
      if (cursor) params.set('offset', String(cursor));
      let data;
      try { data = await httpGetJson(`${GALLERY}${endpoint}?${params.toString()}`); }
      catch (e) { errors.push({ lang: lg, page, message: e.message }); break; }
      const list = Array.isArray(data?.mapList) ? data.mapList : [];
      collected.push(...list);
      batchCount += list.length;
      for (const m of list) if (m?.id) galleryCache.set(String(m.id), m);
      nextFromApi = data?.next ?? null;
      if (!list.length || nextFromApi == null || String(nextFromApi) === String(cursor)) break;
      cursor = String(nextFromApi);
      page++;
    }
    const hits = q ? collected.filter(m => `${m.topic || ''} ${m.description || ''} ${m.userName || ''}`.toLowerCase().includes(q)).length : collected.length;
    if (hits >= want) break;
  }
  let rows = collected.map(mapRecord);
  if (q) rows = rows.filter(r => `${r.title} ${r.description} ${r.author}`.toLowerCase().includes(q));
  const sorters = {
    views: (a, b) => (b.views || 0) - (a.views || 0),
    downloads: (a, b) => (b.downloads || 0) - (a.downloads || 0),
    newest: (a, b) => String(b.created || '').localeCompare(String(a.created || '')),
    relevance: (a, b) => (a.title.toLowerCase().includes(q) ? -1 : 0) - (b.title.toLowerCase().includes(q) ? -1 : 0) || (b.views - a.views),
  };
  rows.sort(sorters[sortBy] || sorters.views);
  const seen = new Set();
  rows = rows.filter(r => { if (!r.id || seen.has(r.id)) return false; seen.add(r.id); return true; });
  return {
    source: 'xmind-gallery', endpoint: featured ? 'featured-maps' : 'maps', query, lang,
    totalScanned: collected.length, matched: rows.length, returned: Math.min(want, rows.length),
    nextCursor: nextFromApi, errors,
    items: rows.slice(0, want),
  };
}

/** Look up one gallery item by id, including its public detail page metadata. */
export async function galleryDetail(id, { fetchPage = true } = {}) {
  need(id, 'MISSING_ID', 'gallery id is required');
  let raw = galleryCache.get(String(id));
  if (!raw) {
    try {
      const one = await httpGetJson(`${GALLERY}/_api/share/maps/${encodeURIComponent(id)}`, { timeout: 15000 });
      if (one?.id) { raw = one; galleryCache.set(String(id), one); }
    } catch (e) { log(`gallery single-item API failed for ${id}: ${e.message}`); }
  }
  if (!raw) {
    const scan = await gallerySearch({ limit: 100, maxPages: 4 });
    raw = galleryCache.get(String(id)) || scan.items.find(r => String(r.id).toLowerCase() === String(id).toLowerCase());
  }
  const rec = raw?.id ? mapRecord(raw) : null;
  const out = { source: 'xmind-gallery', id, record: rec || null, page: null, candidateFileUrls: [] };
  if (rec?.fileUrl) for (const host of FILE_HOSTS) out.candidateFileUrls.push(`${host}${rec.fileUrl}`);
  if (!fetchPage) return out;
  const urls = rec ? [rec.templateUrl, rec.galleryUrl] : [`${GALLERY}/mindmap/x/${id}/`];
  for (const u of urls) {
    try {
      const r = await httpGet(u, { timeout: 15000 });
      if (r.status !== 200) continue;
      const root = parseHtml(r.text);
      out.page = {
        url: r.url,
        title: clean(root.querySelector('title')?.text || ''),
        description: clean(root.querySelector('meta[name="description"]')?.getAttribute('content') || ''),
        ogImage: root.querySelector('meta[property="og:image"]')?.getAttribute('content') || null,
        headings: root.querySelectorAll('h1,h2,h3').map(h => clean(h.text)).filter(Boolean).slice(0, 20),
      };
      const m = /https?:\/\/[^"'\s<>]+\.xmind/iu.exec(r.text);
      if (m) out.directFileUrl = m[0];
      break;
    } catch (e) { log(`galleryDetail page fetch failed for ${u}: ${e.message}`); }
  }
  return out;
}

/** Download a public gallery .xmind, optionally return its outline so it can be read inline. */
export async function galleryDownload(id, { dest = null, outline = true, maxOutlineChars = 20000 } = {}) {
  const detail = await galleryDetail(id, { fetchPage: true });
  const rec = detail.record;
  need(rec, 'GALLERY_ITEM_NOT_FOUND', `Cannot find gallery item ${id} in the public listing`);
  if (rec.downloadable === false) fail('NOT_DOWNLOADABLE', `Gallery item ${id} is marked as not downloadable by its author`, { id });
  const candidates = [];
  if (detail.directFileUrl) candidates.push(detail.directFileUrl);
  for (const u of detail.candidateFileUrls) candidates.push(u);
  if (rec.fileUrl) {
    candidates.push(`${GALLERY}/_api/share/download/${encodeURIComponent(rec.fileUrl)}`);
    candidates.push(`${GALLERY}/_api/share/files/${encodeURIComponent(path.basename(rec.fileUrl))}`);
  }
  let res;
  try {
    res = await httpFirst(candidates, { maxBytes: 32 * 1024 * 1024, timeout: 25000 });
    if (!(res.body[0] === 0x50 && res.body[1] === 0x4b)) fail('NOT_XMIND_FILE', `Downloaded content from ${res.url} is not a ZIP/.xmind package`, { head: res.text.slice(0, 200) });
  } catch (e) {
    fail('GALLERY_ORIGINAL_FILE_UNAVAILABLE',
      `图库作品 ${id}《${rec.title}》的原始 .xmind 当前不提供公开直链下载（已实测候选地址均 403/404/超时；XMind 图库已迁移至模板市集）。这不代表作品不可查看。`,
      {
        id, title: rec.title, author: rec.author, previewUrl: rec.previewUrl,
        galleryUrl: rec.galleryUrl, templateUrl: rec.templateUrl,
        attempted: candidates.slice(0, 8), underlying: `${e.code || ''} ${e.message}`,
        alternatives: [
          'xmind_gallery_detail —— 查看元数据、描述、浏览量与高清预览图',
          'xmind_github_search(deep=true) —— 找 GitHub 上可公开下载的 .xmind，把返回的 rawUrl 交给 xmind_fetch_url',
          'xmind_fetch_url(url=<.xmind 直链>) —— 直接下载并解析成大纲查看',
          'xmind_search_all / xmind_web_search —— 找同主题别人分享的成果与文章',
        ],
      });
  }
  const out = { ok: true, source: res.url, id, title: rec.title, author: rec.author, bytes: res.body.length, savedTo: null, outline: null, validation: null };
  if (dest) {
    const target = normalizePath(dest);
    const final = target.toLowerCase().endsWith('.xmind') ? target : path.join(target, `${slug(rec.title) || id}.xmind`);
    out.savedTo = atomicWrite(final, res.body).path;
  }
  if (outline) {
    const parsed = readXmind(res.body);
    out.format = parsed.meta.format;
    out.sheets = parsed.model.sheets.map((s, i) => sheetSummary(s, i));
    out.stats = parsed.model.sheets.reduce((a, s) => {
      const x = stats(s); for (const k of Object.keys(x)) if (typeof x[k] === 'number') a[k] = (a[k] || 0) + x[k];
      return a;
    }, {});
    out.outline = toIndented(parsed.model).slice(0, maxOutlineChars);
    out.outlineTruncated = out.outline.length >= maxOutlineChars;
  }
  return out;
}

// ---------------------------------------------------------------- XMind Template Marketplace

function templateLinksFromHtml(html, base) {
  const root = parseHtml(html);
  const out = new Map();
  for (const a of root.querySelectorAll('a[href]')) {
    const href = a.getAttribute('href') || '';
    if (!/\/templates\/[^/?#]+/i.test(href)) continue;
    const url = abs(href, base).split(/[?#]/)[0];
    const s = url.split('/').filter(Boolean).pop();
    if (!s) continue;
    const label = clean(a.text || a.innerHTML || '');
    const prev = out.get(s);
    out.set(s, { slug: s, url, title: label || prev?.title || s.replace(/-/g, ' '), previewUrl: prev?.previewUrl || null });
  }
  return [...out.values()];
}

let templateCatalogue = { at: 0, items: [], categories: [], sources: [], errors: [] };
const CATALOGUE_TTL = 30 * 60 * 1000;
const prettySlug = (s) => String(s).replace(/-[a-z0-9]{4,6}$/i, '').replace(/-/g, ' ').trim();

/** Load the full public catalogue from the marketplace sitemap index (33k+ templates). */
async function loadTemplateCatalogue() {
  if (templateCatalogue.at && Date.now() - templateCatalogue.at < CATALOGUE_TTL) return templateCatalogue;
  const sources = [], errors = [], items = new Map(), categories = [];
  let children = [];
  try {
    const idx = await httpGet(`${TEMPLATES}/sitemap_index.xml`, { timeout: 20000 });
    sources.push(`${TEMPLATES}/sitemap_index.xml`);
    children = [...idx.text.matchAll(/<loc>\s*([^<]+)\s*<\/loc>/gi)].map(m => m[1].trim());
  } catch (e) { errors.push({ url: 'sitemap_index.xml', error: e.message }); }
  for (const u of children.filter(x => /templates-\d+\.xml$/i.test(x))) {
    try {
      const r = await httpGet(u, { timeout: 35000, maxBytes: 8 * 1024 * 1024 });
      sources.push(u);
      for (const m of r.text.matchAll(/<loc>\s*(https?:\/\/[^<]*\/templates\/[^<]+)\s*<\/loc>/gi)) {
        const url = m[1].trim().split(/[?#]/)[0];
        const s = url.split('/').filter(Boolean).pop();
        if (s) items.set(s, { slug: s, url, title: prettySlug(s), previewUrl: null });
      }
    } catch (e) { errors.push({ url: u, error: e.message }); }
  }
  for (const u of children.filter(x => /categories\.xml$/i.test(x))) {
    try {
      const r = await httpGet(u, { timeout: 20000 });
      for (const m of r.text.matchAll(/<loc>\s*(https?:\/\/[^<]*\/category\/[^<]+)\s*<\/loc>/gi)) categories.push(m[1].trim());
    } catch (e) { errors.push({ url: u, error: e.message }); }
  }
  templateCatalogue = { at: Date.now(), items: [...items.values()], categories, sources, errors };
  return templateCatalogue;
}

export async function templatesSearch({ query = '', category = '', lang = 'en', limit = 20, withDetails = false } = {}) {
  const want = clamp(limit, 1, 60, 20);
  const q = String(query || '').trim().toLowerCase();
  const cat = await loadTemplateCatalogue();
  const errors = [...cat.errors];
  const sources = [...cat.sources];
  // Home page curated picks first, then the full sitemap catalogue.
  const featured = [];
  try {
    const u = `${TEMPLATES}/?lang=${encodeURIComponent(lang)}`;
    const r = await httpGet(u, { timeout: 20000 });
    if (r.status === 200) { sources.push(u); featured.push(...templateLinksFromHtml(r.text, u)); }
  } catch (e) { errors.push({ url: 'home', error: e.message }); }
  let pool = [...featured];
  const seen = new Set(pool.map(x => x.slug));
  for (const x of cat.items) if (!seen.has(x.slug)) { seen.add(x.slug); pool.push(x); }
  let categorySlugs = null;
  if (category) {
    const cu = `${TEMPLATES}/category/${String(category).replace(/^\/+/, '')}`;
    try {
      const r = await httpGet(cu, { timeout: 20000 });
      sources.push(cu);
      categorySlugs = new Set(templateLinksFromHtml(r.text, cu).map(x => x.slug));
      if (!categorySlugs.size) errors.push({ url: cu, note: 'no template links parsed from category page' });
    } catch (e) { errors.push({ url: cu, error: e.message }); }
    if (categorySlugs?.size) pool = pool.filter(x => categorySlugs.has(x.slug));
  }
  if (q) pool = pool.filter(x => `${x.title} ${x.slug}`.toLowerCase().includes(q));
  const matched = pool.length;
  const items = pool.slice(0, want).map(x => ({ ...x }));
  if (withDetails) {
    for (const it of items) {
      try {
        const r = await httpGet(it.url, { timeout: 15000 });
        if (r.status !== 200) continue;
        const root = parseHtml(r.text);
        it.title = clean(root.querySelector('h1')?.text || root.querySelector('title')?.text || '') || it.title;
        it.description = clean(root.querySelector('meta[name="description"]')?.getAttribute('content') || '');
        it.previewUrl = root.querySelector('meta[property="og:image"]')?.getAttribute('content') || it.previewUrl;
      } catch (e) { it.detailError = e.message; }
    }
  }
  return {
    source: 'xmind-template-marketplace', query, category, lang,
    catalogueSize: cat.items.length, featuredCount: featured.length, matched, returned: items.length,
    sources, availableCategories: cat.categories.slice(0, 40), errors, items,
  };
}

// ---------------------------------------------------------------- GitHub

let githubCache = { at: 0, key: '', data: null };

export async function githubSearch({ query = '', limit = 10, token = null, deep = false } = {}) {
  const want = clamp(limit, 1, 30, 10);
  const ghToken = token || process.env.GITHUB_TOKEN || process.env.XMIND_GITHUB_TOKEN || null;
  const headers = { accept: 'application/vnd.github+json', 'x-github-api-version': '2022-11-28' };
  if (ghToken) headers.authorization = `Bearer ${ghToken}`;
  const q = [String(query || '').trim(), 'xmind'].filter(Boolean).join(' ');
  const cacheKey = `${q}|${want}|${deep}|${ghToken ? 'auth' : 'anon'}`;
  if (githubCache.data && githubCache.key === cacheKey && Date.now() - githubCache.at < 10 * 60 * 1000) return { ...githubCache.data, cached: true };
  const url = `https://api.github.com/search/repositories?q=${encodeURIComponent(q)}&sort=stars&order=desc&per_page=${Math.min(want, 30)}`;
  let data;
  try { data = await httpGetJson(url, { headers, timeout: 20000 }); }
  catch (e) {
    if (/HTTP 403/.test(e.message)) fail('GITHUB_RATE_LIMIT',
      'GitHub API 速率限制已触发（匿名 search 约 10 次/分钟、core 60 次/小时）。稍后重试，或设置 GITHUB_TOKEN 提高到 5000 次/小时。',
      { original: e.message, url, hint: 'Set GITHUB_TOKEN / XMIND_GITHUB_TOKEN in the MCP env.' });
    throw e;
  }
  const items = (data.items || []).map(r => ({
    name: r.name, fullName: r.full_name, htmlUrl: r.html_url, description: r.description || '',
    stars: r.stargazers_count, language: r.language, updatedAt: r.updated_at, defaultBranch: r.default_branch,
    xmindFiles: [],
  }));
  let codeResults = [];
  if (ghToken) {
    try {
      const cq = `${String(query || '').trim()} extension:xmind`.trim();
      const c = await httpGetJson(`https://api.github.com/search/code?q=${encodeURIComponent(cq)}&per_page=${Math.min(want, 30)}`, { headers, timeout: 20000 });
      codeResults = (c.items || []).map(i => ({ name: i.name, path: i.path, repo: i.repository?.full_name, htmlUrl: i.html_url, rawUrl: i.html_url?.replace('github.com', 'raw.githubusercontent.com').replace('/blob/', '/') }));
    } catch (e) { codeResults = [{ error: e.message, note: 'code search needs a token with code:read scope' }]; }
  }
  if (deep) {
    for (const it of items) {
      try {
        const tree = await httpGetJson(`https://api.github.com/repos/${it.fullName}/git/trees/${encodeURIComponent(it.defaultBranch)}?recursive=1`, { headers, timeout: 20000 });
        it.xmindFiles = (tree.tree || []).filter(f => /\.xmind$/i.test(f.path)).slice(0, 20).map(f => ({
          path: f.path, size: f.size,
          rawUrl: `https://raw.githubusercontent.com/${it.fullName}/${it.defaultBranch}/${f.path.split('/').map(encodeURIComponent).join('/')}`,
          apiUrl: `https://api.github.com/repos/${it.fullName}/contents/${f.path.split('/').map(encodeURIComponent).join('/')}?ref=${encodeURIComponent(it.defaultBranch)}`,
          hint: 'Pass rawUrl to xmind_fetch_url to download and read the outline (auto-routed via GitHub contents API).',
        }));
      } catch (e) { it.treeError = e.message; }
    }
  }
  const result = {
    source: 'github', query, totalCount: data.total_count ?? null, codeSearchEnabled: !!ghToken,
    note: ghToken ? null : 'Anonymous GitHub API only supports repository search. Set GITHUB_TOKEN to enable code search for .xmind files.',
    items, codeResults,
  };
  githubCache = { at: Date.now(), key: cacheKey, data: result };
  return result;
}

// ---------------------------------------------------------------- general web search

const ENGINES = {
  bing: { build: q => `https://www.bing.com/search?q=${encodeURIComponent(q)}&count=20`, parse: (h) => {
    const root = parseHtml(h);
    return root.querySelectorAll('li.b_algo').map(li => ({ title: clean(li.querySelector('h2')?.text), url: li.querySelector('h2 a')?.getAttribute('href') || '', snippet: clean(li.querySelector('.b_caption p')?.text || li.querySelector('p')?.text) })).filter(x => x.title && x.url);
  } },
  duckduckgo: { build: q => `https://html.duckduckgo.com/html/?q=${encodeURIComponent(q)}`, parse: (h) => {
    const root = parseHtml(h);
    return root.querySelectorAll('.result').map(r => ({ title: clean(r.querySelector('.result__a')?.text), url: r.querySelector('.result__a')?.getAttribute('href') || '', snippet: clean(r.querySelector('.result__snippet')?.text) })).filter(x => x.title && x.url);
  } },
  google: { build: q => `https://www.google.com/search?q=${encodeURIComponent(q)}&num=20`, parse: (h) => {
    const root = parseHtml(h); const out = [];
    for (const h3 of root.querySelectorAll('h3')) {
      const a = h3.closest('a') || h3.parentElement?.querySelector?.('a');
      if (!a) continue;
      out.push({ title: clean(h3.text), url: abs(a.getAttribute('href') || '', 'https://www.google.com'), snippet: clean(a.parentElement?.parentElement?.text || '').slice(0, 220) });
    }
    return out.filter(x => x.url).slice(0, 20);
  } },
  baidu: { build: q => `https://www.baidu.com/s?wd=${encodeURIComponent(q)}&rn=20`, parse: (h) => {
    const root = parseHtml(h);
    return root.querySelectorAll('.result, .c-container').map(r => ({ title: clean(r.querySelector('h3')?.text), url: r.querySelector('h3 a')?.getAttribute('href') || '', snippet: clean(r.querySelector('.c-abstract')?.text || '') })).filter(x => x.title && x.url);
  } },
};

export async function webSearch({ query = '', engines = ['bing', 'duckduckgo', 'google', 'baidu'], limit = 10 } = {}) {
  const q = String(query || '').trim();
  need(q, 'MISSING_QUERY', 'query is required');
  const want = clamp(limit, 1, 30, 10);
  const tried = [];
  for (const name of (Array.isArray(engines) ? engines : [engines])) {
    const e = ENGINES[name];
    if (!e) { tried.push({ engine: name, error: 'unknown engine' }); continue; }
    try {
      const r = await httpGet(e.build(q), { timeout: 18000 });
      if (r.status !== 200) { tried.push({ engine: name, status: r.status }); continue; }
      const items = e.parse(r.text);
      if (!items.length) { tried.push({ engine: name, status: r.status, note: 'no results parsed' }); continue; }
      return { source: 'web', engine: name, query, returned: Math.min(want, items.length), tried, items: items.slice(0, want) };
    } catch (err) { tried.push({ engine: name, error: err.message, code: err.code }); }
  }
  fail('ALL_SEARCH_ENGINES_FAILED', `All ${tried.length} search engines failed for "${q}"`, { tried, hint: 'Check XMIND_PROXY / network, or pass a different engine list.' });
}

// ---------------------------------------------------------------- arbitrary URL

/** Map a GitHub raw/blob URL to the (reachable) contents API URL. */
function githubContentsUrl(url) {
  let u; try { u = new URL(url); } catch { return null; }
  let m = null;
  if (u.hostname === 'raw.githubusercontent.com') m = /^\/([^/]+)\/([^/]+)\/([^/]+)\/(.+)$/.exec(u.pathname);
  else if (u.hostname === 'github.com') m = /^\/([^/]+)\/([^/]+)\/(?:blob|raw)\/([^/]+)\/(.+)$/.exec(u.pathname);
  else return null;
  if (!m) return null;
  return {
    api: `https://api.github.com/repos/${m[1]}/${m[2]}/contents/${m[4].split('/').map(encodeURIComponent).join('/')}?ref=${encodeURIComponent(decodeURIComponent(m[3]))}`,
    owner: m[1], repo: m[2],
  };
}

/** Fetch any URL. .xmind/ZIP -> parsed outline; HTML -> readable outline; else raw text.
 *  GitHub raw/blob URLs are auto-routed through the GitHub contents API (raw host is often blocked). */
export async function fetchUrl({ url, as = 'auto', saveTo = null, maxOutlineChars = 20000 } = {}) {
  need(url, 'MISSING_URL', 'url is required');
  let body, finalUrl = String(url), status = 200, contentType = '', via = 'direct';
  const gh = githubContentsUrl(url);
  if (gh && as !== 'html' && as !== 'text') {
    const headers = { accept: 'application/vnd.github+json', 'x-github-api-version': '2022-11-28' };
    const tok = process.env.GITHUB_TOKEN || process.env.XMIND_GITHUB_TOKEN;
    if (tok) headers.authorization = `Bearer ${tok}`;
    let d = await httpGetJson(gh.api, { headers, timeout: 45000 });
    if (d?.encoding === 'none' && d?.sha) d = await httpGetJson(`https://api.github.com/repos/${gh.owner}/${gh.repo}/git/blobs/${d.sha}`, { headers, timeout: 45000 });
    if (!d?.content || d.encoding !== 'base64') fail('GITHUB_CONTENTS_ERROR', `Cannot read file content from ${gh.api}`, { name: d?.name, size: d?.size, message: d?.message });
    body = Buffer.from(String(d.content).replace(/\s/g, ''), 'base64');
    contentType = 'application/zip'; via = 'github-contents-api';
  } else {
    const r = await httpGet(url, { timeout: 30000 });
    if (r.status < 200 || r.status >= 300) fail('HTTP_ERROR', `HTTP ${r.status} from ${r.url}`, { head: r.text.slice(0, 300) });
    body = r.body; finalUrl = r.url; status = r.status; contentType = r.contentType;
  }
  const rawText = body.toString('utf8');
  const looksZip = body[0] === 0x50 && body[1] === 0x4b;
  const kind = as === 'auto' ? (looksZip || /\.xmind(\?|$)/i.test(finalUrl) || /application\/(zip|x-xmind)/i.test(contentType) ? 'xmind' : (/html/i.test(contentType) || /^\s*<(!doctype|html)/i.test(rawText) ? 'html' : 'text')) : as;
  const out = { url: finalUrl, via, status, contentType, bytes: body.length, kind, savedTo: null };
  if (saveTo) out.savedTo = atomicWrite(normalizePath(saveTo), body).path;
  if (kind === 'xmind') {
    const parsed = readXmind(body);
    out.format = parsed.meta.format;
    out.sheets = parsed.model.sheets.map((s, i) => sheetSummary(s, i));
    out.outline = toIndented(parsed.model).slice(0, maxOutlineChars);
    out.outlineTruncated = out.outline.length >= maxOutlineChars;
  } else if (kind === 'html') {
    const root = parseHtml(rawText);
    out.title = clean(root.querySelector('title')?.text || '');
    out.description = clean(root.querySelector('meta[name="description"]')?.getAttribute('content') || '');
    out.links = root.querySelectorAll('a[href]').map(a => ({ text: clean(a.text).slice(0, 80), href: abs(a.getAttribute('href'), finalUrl) })).filter(x => x.text && /^https?:/.test(x.href)).slice(0, 60);
    const sheets = parseHtmlOutline(rawText, { maxItems: 300, baseUrl: finalUrl });
    out.outline = toIndented({ sheets }).slice(0, maxOutlineChars);
    out.text = clean(root.querySelector('main')?.text || root.querySelector('article')?.text || root.querySelector('body')?.text || '').slice(0, maxOutlineChars);
  } else {
    if (/\bjson\b/i.test(contentType) || /^\s*[{[]/.test(rawText)) { try { out.json = JSON.parse(rawText); } catch { /* keep text */ } }
    out.text = rawText.slice(0, maxOutlineChars);
  }
  return out;
}

// ---------------------------------------------------------------- aggregated search

/** One call that searches every available public source and merges the results. */
export async function searchAll({ query = '', limit = 8, lang = 'all', includeWeb = true, includeGithub = true } = {}) {
  const q = String(query || '').trim();
  need(q, 'MISSING_QUERY', 'query is required');
  const per = clamp(limit, 1, 20, 8);
  const tasks = [
    ['gallery', () => gallerySearch({ query: q, lang, limit: per, maxPages: 8 })],
    ['templates', () => templatesSearch({ query: q, limit: per })],
    ['github', () => includeGithub ? githubSearch({ query: q, limit: per }) : Promise.resolve(null)],
    ['web', () => includeWeb ? webSearch({ query: `${q} 思维导图 xmind`, limit: per }) : Promise.resolve(null)],
  ];
  const settled = await Promise.allSettled(tasks.map(([, fn]) => fn()));
  const result = { query: q, sources: {}, errors: [], total: 0 };
  settled.forEach((s, i) => {
    const key = tasks[i][0];
    if (s.status === 'fulfilled' && s.value) {
      result.sources[key] = s.value;
      result.total += (s.value.returned ?? s.value.matched ?? s.value.items?.length ?? 0);
    } else if (s.status === 'rejected') result.errors.push({ source: key, code: s.reason?.code, message: s.reason?.message });
  });
  return result;
}
