import { on, getJson, postJson, escapeHtml, formatBytes, setMsg } from './store.js';

let gallerySource = 'output';
let galleryTypeFilter = 'all';
let gallerySearch = '';
let galleryItems = [];
let galleryFiltered = [];
let galleryVisibleCount = 48;
let lbIndex = -1;
let galleryLoadedOnce = false;

function mediaUrl(source, relPath) {
  return `/api/gallery/file?source=${encodeURIComponent(source)}&path=${encodeURIComponent(relPath)}`;
}

function thumbUrl(source, relPath) {
  return `/api/gallery/thumb?source=${encodeURIComponent(source)}&path=${encodeURIComponent(relPath)}&size=360`;
}

export async function refreshGalleryCounts() {
  try {
    const [outData, inData] = await Promise.all([
      getJson('/api/gallery?source=output&limit=1'),
      getJson('/api/gallery?source=input&limit=1'),
    ]);
    const outCount = outData.total || 0;
    const inCount = inData.total || 0;
    const elOut = document.getElementById('gal-count-output');
    const elIn = document.getElementById('gal-count-input');
    const elSide = document.getElementById('badge-gallery-count');
    if (elOut) elOut.textContent = outCount;
    if (elIn) elIn.textContent = inCount;
    if (elSide) elSide.textContent = outCount + inCount;
  } catch (e) {}
}

function getExt(name) {
  const m = String(name || '').match(/(\.[a-z0-9]+)$/i);
  return m ? m[1].replace('.', '').toUpperCase() : 'FILE';
}

function formatSizeKb(kb) {
  const n = Number(kb || 0);
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(2)} GB`;
  if (n >= 1024) return `${(n / 1024).toFixed(1)} MB`;
  return `${n.toFixed(1)} KB`;
}

function renderGalleryGrid(resetBatch = true) {
  const grid = document.getElementById('gallery-grid');
  const showingEl = document.getElementById('gallery-showing-label');
  if (!grid) return;

  if (resetBatch) galleryVisibleCount = 48;
  const q = gallerySearch.trim().toLowerCase();
  galleryFiltered = galleryItems.filter((item) => {
    const kind = item.media_type || item.kind || 'image';
    if (galleryTypeFilter !== 'all' && kind !== galleryTypeFilter) return false;
    if (q && !item.name.toLowerCase().includes(q) && !item.rel_path.toLowerCase().includes(q)) return false;
    return true;
  });

  const visibleSlice = galleryFiltered.slice(0, galleryVisibleCount);
  if (showingEl) {
    showingEl.textContent =
      visibleSlice.length < galleryFiltered.length
        ? `Showing ${visibleSlice.length} of ${galleryFiltered.length} items`
        : `${galleryFiltered.length} item${galleryFiltered.length === 1 ? '' : 's'}`;
  }

  if (galleryFiltered.length === 0) {
    grid.innerHTML = `<div class="empty-state">No media files found in ComfyUI ${gallerySource} folder.</div>`;
    return;
  }

  let html = visibleSlice
    .map((item, idx) => {
      const kind = item.media_type || item.kind || 'image';
      const extLabel = getExt(item.name);
      const szLabel = item.size_bytes != null ? formatBytes(item.size_bytes) : formatSizeKb(item.size_kb);
      const thumb =
        kind === 'video'
          ? `<div class="gallery-video-poster"><svg width="32" height="32" viewBox="0 0 24 24" fill="currentColor"><polygon points="6 4 20 12 6 20 6 4"/></svg><span>${escapeHtml(extLabel)} Video</span></div><span class="gallery-kind-badge">VIDEO</span>`
          : `<img src="${thumbUrl(gallerySource, item.rel_path)}" alt="${escapeHtml(item.name)}" loading="lazy" decoding="async" fetchpriority="low" onerror="this.outerHTML='<div class=&quot;gallery-broken-fallback&quot;><span>${escapeHtml(extLabel)}</span><span>No preview</span></div>'">`;
      return `
        <div class="gallery-card" data-gal-idx="${idx}">
          <div class="gallery-thumb">${thumb}</div>
          <div class="gallery-card-meta">
            <div class="gallery-card-name" title="${escapeHtml(item.rel_path)}">${escapeHtml(item.name)}</div>
            <div class="gallery-card-sub">
              <span>${szLabel}</span>
              <span>${escapeHtml(extLabel)}</span>
            </div>
          </div>
        </div>`;
    })
    .join('');

  if (visibleSlice.length < galleryFiltered.length) {
    const remaining = galleryFiltered.length - visibleSlice.length;
    html += `<div class="gallery-load-more-wrap"><button class="btn btn-subtle" id="btn-gallery-load-more">Load More (${Math.min(48, remaining)} of ${remaining} remaining)</button></div>`;
  }

  grid.innerHTML = html;
  grid.querySelectorAll('.gallery-card').forEach((card) => {
    card.addEventListener('click', () => openLightbox(parseInt(card.getAttribute('data-gal-idx'), 10)));
  });
  document.getElementById('btn-gallery-load-more')?.addEventListener('click', () => {
    galleryVisibleCount += 48;
    renderGalleryGrid(false);
  });
}

async function loadGallery() {
  const grid = document.getElementById('gallery-grid');
  const pathEl = document.getElementById('gallery-path-label');
  if (grid) grid.innerHTML = '<div class="empty-state">Loading media...</div>';
  try {
    const data = await getJson(`/api/gallery?source=${encodeURIComponent(gallerySource)}&limit=300`);
    galleryItems = data.items || [];
    galleryLoadedOnce = true;
    if (pathEl) pathEl.textContent = data.folder || data.directory || '';
    const countBadge = document.getElementById(gallerySource === 'output' ? 'gal-count-output' : 'gal-count-input');
    if (countBadge) countBadge.textContent = data.total || 0;
    renderGalleryGrid();
    refreshGalleryCounts();
  } catch (e) {
    if (grid) grid.innerHTML = '<div class="empty-state">Failed to load gallery folder.</div>';
  }
}

function openLightbox(idx) {
  if (idx < 0 || idx >= galleryFiltered.length) return;
  lbIndex = idx;
  const item = galleryFiltered[idx];
  const modal = document.getElementById('modal-gallery-lightbox');
  const wrap = document.getElementById('lb-media-wrap');
  const fnEl = document.getElementById('lb-filename');
  const metaEl = document.getElementById('lb-meta');
  const counterEl = document.getElementById('lb-counter');
  const dlBtn = document.getElementById('lb-btn-download');
  const toInputBtn = document.getElementById('lb-btn-to-input');
  const msgEl = document.getElementById('lb-action-msg');

  const kind = item.media_type || item.kind || 'image';
  const szLabel = item.size_bytes != null ? formatBytes(item.size_bytes) : formatSizeKb(item.size_kb);
  const url = mediaUrl(gallerySource, item.rel_path);
  if (fnEl) fnEl.textContent = item.name;
  if (metaEl) metaEl.textContent = `${item.rel_path} · ${szLabel}`;
  if (counterEl) counterEl.textContent = `${idx + 1} / ${galleryFiltered.length}`;
  if (dlBtn) {
    dlBtn.href = url;
    dlBtn.setAttribute('download', item.name);
  }
  if (toInputBtn) toInputBtn.style.display = gallerySource === 'output' ? '' : 'none';
  if (msgEl) msgEl.textContent = '';

  if (wrap) {
    wrap.innerHTML =
      kind === 'video'
        ? `<video src="${url}" controls autoplay loop></video>`
        : `<img src="${url}" alt="${escapeHtml(item.name)}">`;
  }
  modal?.classList.add('open');
}

function closeLightbox() {
  lbIndex = -1;
  document.getElementById('modal-gallery-lightbox')?.classList.remove('open');
  const wrap = document.getElementById('lb-media-wrap');
  if (wrap) wrap.innerHTML = '';
}

export function initGallery() {
  on('tab:changed', ({ tabId }) => {
    if (tabId === 'gallery' && !galleryLoadedOnce) loadGallery();
  });

  document.querySelectorAll('[data-gallery-source]').forEach((btn) => {
    btn.addEventListener('click', () => {
      gallerySource = btn.getAttribute('data-gallery-source');
      document.querySelectorAll('[data-gallery-source]').forEach((b) => b.classList.toggle('active', b === btn));
      loadGallery();
    });
  });

  document.querySelectorAll('[data-gallery-type]').forEach((pill) => {
    pill.addEventListener('click', () => {
      galleryTypeFilter = pill.getAttribute('data-gallery-type');
      document.querySelectorAll('[data-gallery-type]').forEach((p) => p.classList.toggle('active', p === pill));
      renderGalleryGrid();
    });
  });

  document.getElementById('gallery-search')?.addEventListener('input', (e) => {
    gallerySearch = e.target.value || '';
    renderGalleryGrid();
  });

  document.getElementById('btn-gallery-refresh')?.addEventListener('click', loadGallery);
  document.getElementById('btn-gallery-open-folder')?.addEventListener('click', () => {
    postJson('/api/lab/open-folder', { key: gallerySource });
  });

  document.getElementById('lb-btn-close')?.addEventListener('click', closeLightbox);
  document.getElementById('modal-gallery-lightbox')?.addEventListener('click', (e) => {
    if (e.target.id === 'modal-gallery-lightbox') closeLightbox();
  });
  document.getElementById('lb-btn-prev')?.addEventListener('click', () => {
    if (galleryFiltered.length > 0) openLightbox((lbIndex - 1 + galleryFiltered.length) % galleryFiltered.length);
  });
  document.getElementById('lb-btn-next')?.addEventListener('click', () => {
    if (galleryFiltered.length > 0) openLightbox((lbIndex + 1) % galleryFiltered.length);
  });
  document.getElementById('lb-btn-reveal')?.addEventListener('click', () => {
    if (lbIndex >= 0) postJson('/api/gallery/reveal', { source: gallerySource, rel_path: galleryFiltered[lbIndex].rel_path });
  });
  document.getElementById('lb-btn-to-input')?.addEventListener('click', async () => {
    if (lbIndex < 0) return;
    const msgEl = document.getElementById('lb-action-msg');
    const res = await postJson('/api/gallery/send-to-input', {
      source: 'output',
      rel_path: galleryFiltered[lbIndex].rel_path,
    });
    if (res.success) {
      setMsg(msgEl, `Copied to Input as ${res.filename}`, false);
      refreshGalleryCounts();
    } else {
      setMsg(msgEl, res.error || 'Copy failed.', true);
    }
  });
  document.getElementById('lb-btn-delete')?.addEventListener('click', async () => {
    if (lbIndex < 0) return;
    const item = galleryFiltered[lbIndex];
    if (!confirm(`Delete "${item.name}" from ${gallerySource}?`)) return;
    const res = await postJson('/api/gallery/delete', { source: gallerySource, rel_path: item.rel_path });
    if (res.success) {
      closeLightbox();
      await loadGallery();
    }
  });

  document.addEventListener('keydown', (e) => {
    if (lbIndex < 0) return;
    if (e.key === 'Escape') closeLightbox();
    if (e.key === 'ArrowLeft' && galleryFiltered.length > 0) {
      openLightbox((lbIndex - 1 + galleryFiltered.length) % galleryFiltered.length);
    }
    if (e.key === 'ArrowRight' && galleryFiltered.length > 0) {
      openLightbox((lbIndex + 1) % galleryFiltered.length);
    }
  });
}
