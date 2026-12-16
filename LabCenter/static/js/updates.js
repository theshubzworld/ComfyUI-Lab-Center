import { on, getJson, postJson, escapeHtml, setMsg, switchTab, refreshCatalog, copyText } from './store.js';

let loadedOnce = false;
let currentFeed = null;
let storeMode = 'task'; // 'task' | 'model'
let storeCatFilter = 'ALL';
let storeSubFilter = 'ALL';
let storeTierFilter = 'ALL'; // 'ALL' | 'standard' | 'vip'
let includeXxx = false;
let storeSearch = '';
let storePage = 1;
let activeDetailWf = null;
let activeMissingKeys = [];

function coverUrl(wf, width = 420) {
  if (!wf?.cover_image || !wf?.base_url) return '';
  return `/api/updates/cover?base_url=${encodeURIComponent(wf.base_url)}&rel=${encodeURIComponent(wf.cover_image)}&w=${width}`;
}

function renderMarkdownSafe(mdText) {
  if (!mdText) return '';
  const lines = String(mdText).replace(/\r\n/g, '\n').split('\n');
  let html = '';
  let inList = false;
  const formatInline = (txt) =>
    escapeHtml(txt)
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');

  lines.forEach((line) => {
    const t = line.trim();
    if (/^[-*]\s+/.test(t)) {
      if (!inList) {
        html += '<ul>';
        inList = true;
      }
      html += `<li>${formatInline(t.replace(/^[-*]\s+/, ''))}</li>`;
      return;
    }
    if (inList) {
      html += '</ul>';
      inList = false;
    }
    if (!t) {
      html += '<div style="height:6px;"></div>';
    } else if (t.startsWith('### ')) {
      html += `<h3>${formatInline(t.slice(4))}</h3>`;
    } else if (t.startsWith('## ')) {
      html += `<h2>${formatInline(t.slice(3))}</h2>`;
    } else if (t.startsWith('# ')) {
      html += `<h1>${formatInline(t.slice(2))}</h1>`;
    } else {
      html += `<p style="margin:0 0 4px;">${formatInline(t)}</p>`;
    }
  });
  if (inList) html += '</ul>';
  return html;
}

function getVisibleBaseWorkflows() {
  const all = currentFeed?.store_workflows || [];
  return all.filter((w) => includeXxx || w.tier !== 'xxx');
}

function computePageSize() {
  const vw = window.innerWidth || 1440;
  const vh = window.innerHeight || 900;
  const cols = vw > 1560 ? 4 : vw > 1080 ? 3 : 2;
  const grid = document.getElementById('upd-store-grid');
  const rect = grid?.getBoundingClientRect();
  const topY = rect && rect.top > 40 && rect.top < vh - 120 ? rect.top : 245;
  const availW = rect && rect.width > 200 ? rect.width : Math.max(600, vw - 290);
  const cardW = (availW - (cols - 1) * 11) / cols;
  const cardH = Math.round((cardW * 9) / 16) + 74;
  const availH = Math.max(240, vh - topY - 28);
  const rows = Math.max(1, Math.min(4, Math.floor((availH + 11) / (cardH + 11))));
  return cols * rows;
}

function renderStoreBrowser() {
  const catPills = document.getElementById('upd-cat-pills');
  const subPills = document.getElementById('upd-subcat-pills');
  const grid = document.getElementById('upd-store-grid');
  const pageInfo = document.getElementById('upd-page-info');
  const prevBtn = document.getElementById('btn-upd-prev-page');
  const nextBtn = document.getElementById('btn-upd-next-page');
  const xxxBtn = document.getElementById('btn-upd-xxx-toggle');
  if (!grid || !currentFeed) return;

  if (xxxBtn) {
    xxxBtn.classList.toggle('active', includeXxx);
    xxxBtn.textContent = includeXxx ? '18+ XXX: On' : '18+ XXX: Off';
  }

  const baseWfs = getVisibleBaseWorkflows();
  const tierWfs = baseWfs.filter((w) => storeTierFilter === 'ALL' || w.tier === storeTierFilter);

  if (storeMode === 'task') {
    const cats = (currentFeed.store_categories || []).filter((c) => includeXxx || c.id !== 'vip-xxx');
    if (catPills) {
      let html = `<button class="cat-pill ${storeCatFilter === 'ALL' ? 'active' : ''}" data-sc-cat="ALL">All (${tierWfs.length})</button>`;
      cats.forEach((c) => {
        const cnt = tierWfs.filter((w) => w.category_id === c.id).length;
        if (cnt > 0 || storeCatFilter === c.id) {
          html += `<button class="cat-pill ${storeCatFilter === c.id ? 'active' : ''}" data-sc-cat="${escapeHtml(c.id)}">${escapeHtml(c.name)} (${cnt})</button>`;
        }
      });
      catPills.innerHTML = html;
      catPills.querySelectorAll('[data-sc-cat]').forEach((b) => {
        b.addEventListener('click', () => {
          storeCatFilter = b.getAttribute('data-sc-cat');
          storeSubFilter = 'ALL';
          storePage = 1;
          renderStoreBrowser();
        });
      });
    }

    const activeCatObj = cats.find((c) => c.id === storeCatFilter);
    const subs = activeCatObj?.subcategories || [];
    if (subPills) {
      if (storeCatFilter !== 'ALL' && subs.length > 0) {
        const withCounts = subs
          .map((s) => ({ ...s, count: tierWfs.filter((w) => w.category_id === storeCatFilter && w.subcategory_id === s.id).length }))
          .filter((s) => s.count > 0);
        if (withCounts.length > 0) {
          subPills.style.display = 'flex';
          let shtml = `<button class="cat-pill ${storeSubFilter === 'ALL' ? 'active' : ''}" data-sc-sub="ALL">All ${escapeHtml(activeCatObj.name)}</button>`;
          withCounts.forEach((s) => {
            shtml += `<button class="cat-pill ${storeSubFilter === s.id ? 'active' : ''}" data-sc-sub="${escapeHtml(s.id)}">${escapeHtml(s.name)} (${s.count})</button>`;
          });
          subPills.innerHTML = shtml;
          subPills.querySelectorAll('[data-sc-sub]').forEach((b) => {
            b.addEventListener('click', () => {
              storeSubFilter = b.getAttribute('data-sc-sub');
              storePage = 1;
              renderStoreBrowser();
            });
          });
        } else {
          subPills.style.display = 'none';
        }
      } else {
        subPills.style.display = 'none';
      }
    }
  } else {
    // Model-family classification mode
    const famMap = new Map();
    tierWfs.forEach((w) => {
      const fam = w.model_family || 'Other';
      famMap.set(fam, (famMap.get(fam) || 0) + 1);
    });
    const fams = [...famMap.entries()].sort((a, b) => b[1] - a[1]);
    if (catPills) {
      let html = `<button class="cat-pill ${storeCatFilter === 'ALL' ? 'active' : ''}" data-sc-cat="ALL">All Models (${tierWfs.length})</button>`;
      fams.forEach(([fam, cnt]) => {
        html += `<button class="cat-pill ${storeCatFilter === fam ? 'active' : ''}" data-sc-cat="${escapeHtml(fam)}">${escapeHtml(fam)} (${cnt})</button>`;
      });
      catPills.innerHTML = html;
      catPills.querySelectorAll('[data-sc-cat]').forEach((b) => {
        b.addEventListener('click', () => {
          storeCatFilter = b.getAttribute('data-sc-cat');
          storeSubFilter = 'ALL';
          storePage = 1;
          renderStoreBrowser();
        });
      });
    }

    if (subPills) {
      if (storeCatFilter !== 'ALL') {
        const subMap = new Map();
        tierWfs
          .filter((w) => (w.model_family || 'Other') === storeCatFilter && w.model_subfamily)
          .forEach((w) => subMap.set(w.model_subfamily, (subMap.get(w.model_subfamily) || 0) + 1));
        const subs = [...subMap.entries()].sort((a, b) => b[1] - a[1]);
        if (subs.length > 0) {
          subPills.style.display = 'flex';
          let shtml = `<button class="cat-pill ${storeSubFilter === 'ALL' ? 'active' : ''}" data-sc-sub="ALL">All ${escapeHtml(storeCatFilter)}</button>`;
          subs.forEach(([sf, cnt]) => {
            shtml += `<button class="cat-pill ${storeSubFilter === sf ? 'active' : ''}" data-sc-sub="${escapeHtml(sf)}">${escapeHtml(sf)} (${cnt})</button>`;
          });
          subPills.innerHTML = shtml;
          subPills.querySelectorAll('[data-sc-sub]').forEach((b) => {
            b.addEventListener('click', () => {
              storeSubFilter = b.getAttribute('data-sc-sub');
              storePage = 1;
              renderStoreBrowser();
            });
          });
        } else {
          subPills.style.display = 'none';
        }
      } else {
        subPills.style.display = 'none';
      }
    }
  }

  const q = storeSearch.trim().toLowerCase();
  const filtered = tierWfs.filter((w) => {
    if (storeMode === 'task') {
      if (storeCatFilter !== 'ALL' && w.category_id !== storeCatFilter) return false;
      if (storeSubFilter !== 'ALL' && w.subcategory_id !== storeSubFilter) return false;
    } else {
      if (storeCatFilter !== 'ALL' && (w.model_family || 'Other') !== storeCatFilter) return false;
      if (storeSubFilter !== 'ALL' && (w.model_subfamily || '') !== storeSubFilter) return false;
    }
    if (q) {
      const hay = `${w.name} ${w.description || ''} ${w.model_family || ''} ${w.model_subfamily || ''} ${(w.latest_models || []).join(' ')}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const allRawWfs = currentFeed.store_workflows || [];
  if (allRawWfs.length === 0) {
    const errRaw = currentFeed.store_error || '';
    const msg = /404|not found/i.test(errRaw)
      ? 'No versioned workflows published to your remote store yet. Open Shubz Publisher (:7870) and push your catalog.'
      : (errRaw || 'No individual versioned workflows published to store catalog yet.');
    grid.innerHTML = `<div class="empty-state">${escapeHtml(msg)}</div>`;
    if (pageInfo) pageInfo.textContent = '0 / 0';
    return;
  }

  const pageSize = computePageSize();
  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  if (storePage > totalPages) storePage = totalPages;
  if (storePage < 1) storePage = 1;

  if (pageInfo) pageInfo.textContent = `${storePage} / ${totalPages} (${filtered.length})`;
  if (prevBtn) prevBtn.disabled = storePage <= 1;
  if (nextBtn) nextBtn.disabled = storePage >= totalPages;

  if (filtered.length === 0) {
    grid.innerHTML = '<div class="empty-state">No workflows match this category, tier, or search filter.</div>';
    return;
  }

  const slice = filtered.slice((storePage - 1) * pageSize, storePage * pageSize);
  grid.innerHTML = slice
    .map((w) => {
      const thumbSrc = coverUrl(w, 420);
      let statusChip = `<span class="store-chip">${escapeHtml(w.current_version || 'v1.0')}</span>`;
      if (w.status === 'update_available') {
        statusChip = `<span class="store-chip store-chip-upd">Update ${escapeHtml(w.current_version)}</span>`;
      } else if (w.status === 'installed') {
        statusChip = `<span class="store-chip store-chip-inst">✓ ${escapeHtml(w.installed_version || w.current_version)}</span>`;
      }

      let tierChip = '';
      if (w.tier === 'vip') {
        tierChip = `<span class="store-chip store-chip-vip">${w.vip_locked ? 'VIP 🔒' : 'VIP ✓'}</span>`;
      } else if (w.tier === 'xxx') {
        tierChip = `<span class="store-chip store-chip-xxx">18+ XXX</span>`;
      }

      const metaSub = storeMode === 'model'
        ? `${w.model_subfamily || w.model_family || 'Model'} · ${w.category_name}`
        : `${w.subcategory_name || w.category_name} · ${w.model_family || 'Workflow'}`;

      return `
        <article class="store-card" data-open-wf="${escapeHtml(w.id)}">
          <div class="store-card-thumb">
            ${thumbSrc
              ? `<img src="${thumbSrc}" alt="${escapeHtml(w.name)}" loading="lazy">`
              : `<div style="width:100%;height:100%;display:flex;align-items:center;justify-content:center;color:var(--text-dim);font-size:12px;">${escapeHtml(w.model_family || 'ComfyUI')}</div>`}
            <div class="store-card-scrim"></div>
            <div class="store-card-top-badges">${statusChip}${tierChip}</div>
            ${w.vip_locked ? '<div class="store-card-lock-mask">🔒 VIP Key Required</div>' : ''}
          </div>
          <div class="store-card-body">
            <div class="store-card-title" title="${escapeHtml(w.name)}">${escapeHtml(w.name)}</div>
            <div class="store-card-meta">${escapeHtml(metaSub)}</div>
            <div class="store-card-ftr">
              <span>${(w.latest_models || []).length} models · ${w.min_vram_gb || 8}GB+</span>
              <span class="store-open-link">Open →</span>
            </div>
          </div>
        </article>`;
    })
    .join('');

  grid.querySelectorAll('[data-open-wf]').forEach((card) => {
    card.addEventListener('click', () => {
      const wf = allRawWfs.find((x) => x.id === card.getAttribute('data-open-wf'));
      if (wf) openWorkflowDetail(wf);
    });
  });
}

function closeWorkflowDetail() {
  activeDetailWf = null;
  const browse = document.getElementById('upd-browse-view');
  const detail = document.getElementById('upd-detail-view');
  if (detail) detail.style.display = 'none';
  if (browse) browse.style.display = '';
  renderStoreBrowser();
}

async function openWorkflowDetail(wf) {
  activeDetailWf = wf;
  activeMissingKeys = [];

  const browse = document.getElementById('upd-browse-view');
  const detail = document.getElementById('upd-detail-view');
  if (browse) browse.style.display = 'none';
  if (detail) detail.style.display = '';

  const crumbPath = document.getElementById('wfd-crumb-path');
  const tierBadge = document.getElementById('wfd-tier-badge');
  const verBadge = document.getElementById('wfd-ver-badge');
  const heroImg = document.getElementById('wfd-hero-img');
  const heroBadges = document.getElementById('wfd-hero-badges');
  const titleEl = document.getElementById('wfd-title');
  const metaEl = document.getElementById('wfd-meta');
  const logEl = document.getElementById('wfd-changelog');
  const guideWrap = document.getElementById('wfd-guide-wrap');
  const guideEl = document.getElementById('wfd-guide');
  const promptWrap = document.getElementById('wfd-prompt-wrap');
  const promptEl = document.getElementById('wfd-sample-prompt');
  const setWrap = document.getElementById('wfd-settings-wrap');
  const setEl = document.getElementById('wfd-rec-settings');
  const histWrap = document.getElementById('wfd-history-wrap');
  const histList = document.getElementById('wfd-history-list');
  const modelsList = document.getElementById('wfd-models-list');
  const dlMissingBtn = document.getElementById('btn-wfd-dl-missing');
  const instBtn = document.getElementById('btn-wfd-install');
  const msgEl = document.getElementById('wfd-msg');

  const catLabel = wf.subcategory_name ? `${wf.category_name} › ${wf.subcategory_name}` : wf.category_name;
  if (crumbPath) crumbPath.textContent = `${catLabel} · ${wf.model_subfamily || wf.model_family || 'Studio Workflow'}`;
  if (titleEl) titleEl.textContent = wf.name;
  if (verBadge) verBadge.textContent = wf.current_version || 'v1.0';
  if (metaEl) metaEl.textContent = `${catLabel} · ${wf.model_family || 'Other'} · ${wf.min_vram_gb || 8}GB+ VRAM`;
  if (logEl) logEl.textContent = wf.latest_changelog || wf.description || 'Verified studio workflow.';
  if (msgEl) setMsg(msgEl, '');

  if (tierBadge) {
    tierBadge.className = `doc-badge ${wf.tier === 'xxx' ? 'doc-badge-fail' : wf.tier === 'vip' ? 'doc-badge-warn' : 'doc-badge-ok'}`;
    tierBadge.textContent = wf.tier === 'xxx' ? '18+ XXX' : wf.tier === 'vip' ? (wf.vip_locked ? 'VIP LOCKED' : 'VIP UNLOCKED') : 'STANDARD';
  }

  if (heroImg) {
    const heroUrl = coverUrl(wf, 0) || coverUrl(wf, 420);
    heroImg.src = heroUrl || '';
    heroImg.style.display = heroUrl ? '' : 'none';
  }
  if (heroBadges) {
    const verInfo = wf.versions?.length ? wf.versions[wf.versions.length - 1] : {};
    const nodeCnt = verInfo?.node_count ? `<span class="store-chip">${verInfo.node_count} nodes</span>` : '';
    const vramChip = `<span class="store-chip">${wf.min_vram_gb || 8}GB+ VRAM</span>`;
    const famChip = wf.model_family ? `<span class="store-chip">${escapeHtml(wf.model_family)}</span>` : '';
    heroBadges.innerHTML = `${famChip}${vramChip}${nodeCnt}`;
  }

  if (guideWrap && guideEl) {
    if (wf.latest_guide_md) {
      guideWrap.style.display = '';
      guideEl.innerHTML = renderMarkdownSafe(wf.latest_guide_md);
    } else {
      guideWrap.style.display = 'none';
    }
  }

  if (promptWrap && promptEl) {
    const sp = (wf.sample_prompt || '').trim();
    promptWrap.style.display = sp ? '' : 'none';
    promptEl.textContent = sp;
  }

  if (setWrap && setEl) {
    const rs = (wf.recommended_settings || '').trim();
    setWrap.style.display = rs ? '' : 'none';
    setEl.textContent = rs;
  }

  if (histWrap && histList) {
    const vers = [...(wf.versions || [])].reverse();
    if (vers.length > 0) {
      histWrap.style.display = '';
      histList.innerHTML = vers
        .map(
          (v) => `
          <div class="wfd-hist-row">
            <span class="pill" style="padding:1px 7px; font-size:10.5px;">${escapeHtml(v.version)}</span>
            <span class="hint">${escapeHtml(v.released_at || '')}</span>
            <span>${escapeHtml(v.changelog || '')}</span>
          </div>`,
        )
        .join('');
    } else {
      histWrap.style.display = 'none';
    }
  }

  if (instBtn) {
    if (wf.vip_locked) {
      instBtn.disabled = false;
      instBtn.textContent = '🔒 Enter VIP Key to Install';
    } else {
      instBtn.disabled = false;
      instBtn.textContent =
        wf.status === 'update_available'
          ? `Update ${wf.installed_version} → ${wf.current_version}`
          : wf.status === 'installed'
            ? `Reinstall ${wf.current_version}`
            : `Install ${wf.current_version}`;
    }
  }
  if (dlMissingBtn) dlMissingBtn.style.display = 'none';
  if (modelsList) modelsList.innerHTML = '<div class="empty-state">Checking your connected Model Libraries...</div>';

  try {
    const det = await postJson('/api/updates/workflow-details', { workflow: wf });
    const ready = det.ready || [];
    const inCat = det.in_catalog || [];
    const unk = det.unknown || [];
    activeMissingKeys = inCat.map((m) => m.key);

    if (dlMissingBtn) {
      dlMissingBtn.style.display = activeMissingKeys.length > 0 ? '' : 'none';
      dlMissingBtn.textContent = `Download Missing (${activeMissingKeys.length})`;
    }
    if (modelsList) {
      if (ready.length === 0 && inCat.length === 0 && unk.length === 0) {
        modelsList.innerHTML = '<div class="empty-state">No external weight files referenced.</div>';
      } else {
        let html = '';
        inCat.forEach((m) => {
          html += `<div class="hf-result-row"><div class="hf-result-info"><span class="hf-result-repo">${escapeHtml(m.filename)} <span class="status-badge status-missing">Missing (${m.size_gb} GB)</span></span><span class="hf-result-file">${escapeHtml(m.folder)}/</span></div></div>`;
        });
        unk.forEach((u) => {
          html += `<div class="hf-result-row"><div class="hf-result-info"><span class="hf-result-repo">${escapeHtml(u.filename)} <span class="status-badge status-missing">External</span></span><span class="hf-result-file">${escapeHtml(u.folder)}/</span></div></div>`;
        });
        ready.forEach((r) => {
          html += `<div class="hf-result-row"><div class="hf-result-info"><span class="hf-result-repo">${escapeHtml(r.filename)} <span class="status-badge status-ready">✓ Ready (${escapeHtml(r.location_name)})</span></span><span class="hf-result-file">${escapeHtml(r.folder)}/</span></div></div>`;
        });
        modelsList.innerHTML = html;
      }
    }
  } catch (e) {}
}

function renderFeed(data) {
  currentFeed = data;
  if (typeof data.include_xxx === 'boolean') includeXxx = data.include_xxx;

  const verEl = document.getElementById('upd-current-version');
  const sideVerEl = document.getElementById('sidebar-app-version');
  const gitBadge = document.getElementById('upd-git-badge');
  const gitPullBtn = document.getElementById('btn-upd-git-pull');
  const statusEl = document.getElementById('upd-status-text');
  const selfBtn = document.getElementById('btn-upd-self-update');
  const urlInput = document.getElementById('input-upd-manifest-url');
  const chkXxx = document.getElementById('chk-upd-include-xxx');
  const badge = document.getElementById('badge-updates-count');
  const annCount = document.getElementById('upd-anns-count');
  const packsCount = document.getElementById('upd-packs-count');
  const ticker = document.getElementById('upd-ann-ticker');
  const annList = document.getElementById('upd-announcements-list');
  const packsGrid = document.getElementById('upd-packs-grid');

  if (verEl) verEl.textContent = `v${data.current_version || '4.2'}`;
  if (sideVerEl) sideVerEl.textContent = `v${data.current_version || '4.2'}`;
  if (urlInput && data.manifest_url) urlInput.value = data.manifest_url;
  if (chkXxx) chkXxx.checked = includeXxx;

  const gs = data.git_status || {};
  if (gitBadge) {
    if (gs.is_git_repo) {
      gitBadge.style.display = '';
      gitBadge.textContent = `git: ${gs.branch || 'main'} @ ${gs.commit || 'HEAD'}`;
    } else {
      gitBadge.style.display = 'none';
    }
  }
  if (gitPullBtn) gitPullBtn.style.display = gs.is_git_repo ? '' : 'none';

  const storeUpdCount = (data.store_workflows || []).filter((w) => w.status === 'update_available').length;
  const packUpdCount = (data.workflow_packs || []).filter((p) => p.status === 'update_available' || p.status === 'new').length;
  const updatesCount = (data.update_available ? 1 : 0) + storeUpdCount + packUpdCount;
  if (badge) {
    badge.textContent = String(updatesCount);
    badge.style.display = updatesCount > 0 ? '' : 'none';
  }

  if (statusEl) {
    const totalWfs = (data.store_workflows || []).length;
    if (!data.success) {
      statusEl.textContent = 'Offline / feed unavailable.';
    } else if (data.update_available) {
      statusEl.textContent = `App update v${data.latest_version} ready · ${totalWfs} workflows`;
    } else {
      const modeTag = data.source_mode === 'cached' ? ' (cached)' : '';
      statusEl.textContent = `${totalWfs} workflows indexed${modeTag}`;
    }
  }
  if (selfBtn) selfBtn.style.display = data.update_available && data.labcenter_update_url ? '' : 'none';

  const anns = data.announcements || [];
  if (annCount) annCount.textContent = String(anns.length);
  if (ticker) {
    if (anns.length > 0) {
      ticker.style.display = 'flex';
      document.getElementById('upd-ticker-badge').textContent = anns[0].badge || 'NOTICE';
      document.getElementById('upd-ticker-title').textContent = anns[0].title || 'Studio Announcement';
      document.getElementById('upd-ticker-body').textContent = anns[0].body || '';
    } else {
      ticker.style.display = 'none';
    }
  }

  if (annList) {
    annList.innerHTML = anns.length === 0
      ? '<div class="empty-state">No announcements yet.</div>'
      : anns.map((a) => `
          <div class="announcement-card">
            <div class="ann-hdr">
              <div style="display:flex; align-items:center; gap:8px;">
                ${a.badge ? `<span class="doc-badge doc-badge-ok">${escapeHtml(a.badge)}</span>` : ''}
                <strong>${escapeHtml(a.title || 'Announcement')}</strong>
              </div>
              <span class="hint mono-hint">${escapeHtml(a.date || '')}</span>
            </div>
            <p class="ann-body">${escapeHtml(a.body || '')}</p>
            ${a.cta_url ? `<a href="${escapeHtml(a.cta_url)}" target="_blank" rel="noopener" class="btn btn-subtle btn-sm" style="width:fit-content; text-decoration:none;">${escapeHtml(a.cta_label || 'Open Link')} →</a>` : ''}
          </div>`).join('');
  }

  const packs = data.workflow_packs || [];
  if (packsCount) packsCount.textContent = String(packs.length);
  if (packsGrid) {
    if (packs.length === 0) {
      packsGrid.innerHTML = '<div class="empty-state">No bulk packs listed.</div>';
    } else {
      packsGrid.innerHTML = packs.map((p) => {
        const badgeClass = p.status === 'update_available' ? 'doc-badge-warn' : 'doc-badge-ok';
        const badgeText = p.status === 'installed' ? `Installed v${p.installed_version}` : p.status === 'update_available' ? `Update → v${p.version}` : `New v${p.version}`;
        const btnText = p.status === 'installed' ? 'Reinstall' : p.status === 'update_available' ? 'Update Pack' : 'Install Pack';
        return `
          <div class="pack-card">
            <div class="pack-card-hdr">
              <div><strong>${escapeHtml(p.name)}</strong><div class="hint">${escapeHtml(p.category)} · ${p.min_vram_gb || 8}GB+ VRAM</div></div>
              <span class="doc-badge ${badgeClass}">${escapeHtml(badgeText)}</span>
            </div>
            <p class="pack-desc">${escapeHtml(p.description || '')}</p>
            <div class="pack-card-ftr">
              <button class="btn ${p.status === 'installed' ? 'btn-subtle' : 'lab-btn-emerald'} btn-sm" data-install-pack="${escapeHtml(p.id)}">${btnText}</button>
              <span class="lab-action-msg" id="pack-msg-${escapeHtml(p.id)}"></span>
            </div>
          </div>`;
      }).join('');

      packsGrid.querySelectorAll('[data-install-pack]').forEach((btn) => {
        btn.addEventListener('click', async () => {
          const pid = btn.getAttribute('data-install-pack');
          const pack = (currentFeed?.workflow_packs || []).find((x) => x.id === pid);
          if (!pack) return;
          const msgEl = document.getElementById(`pack-msg-${pid}`);
          btn.disabled = true;
          btn.textContent = 'Installing...';
          setMsg(msgEl, 'Downloading & backing up previous version...');
          try {
            const res = await postJson('/api/updates/install-pack', { pack });
            if (res.success) {
              setMsg(msgEl, `✓ Installed ${res.files_installed} file(s)!`);
              await Promise.all([loadUpdatesFeed(), refreshCatalog()]);
            } else {
              setMsg(msgEl, res.error || 'Install failed.', true);
            }
          } finally {
            btn.disabled = false;
          }
        });
      });
    }
  }

  renderStoreBrowser();
  if (activeDetailWf) {
    const fresh = (data.store_workflows || []).find((w) => w.id === activeDetailWf.id);
    if (fresh) activeDetailWf = fresh;
  }
}

export async function loadUpdatesFeed(silent = false) {
  const btn = document.getElementById('btn-upd-refresh');
  if (btn && !silent) {
    btn.disabled = true;
    btn.textContent = 'Refreshing...';
  }
  try {
    const data = await getJson('/api/updates/feed');
    loadedOnce = true;
    renderFeed(data);
  } finally {
    if (btn && !silent) {
      btn.disabled = false;
      btn.textContent = 'Refresh Store';
    }
  }
}

export function initUpdates() {
  on('tab:changed', ({ tabId }) => {
    if (tabId === 'updates') {
      if (!loadedOnce) loadUpdatesFeed();
      else setTimeout(() => renderStoreBrowser(), 20);
    }
  });

  // View mode switch: By Task | By Model
  document.querySelectorAll('#upd-mode-switch [data-store-mode]').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#upd-mode-switch [data-store-mode]').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      storeMode = btn.getAttribute('data-store-mode') || 'task';
      storeCatFilter = 'ALL';
      storeSubFilter = 'ALL';
      storePage = 1;
      renderStoreBrowser();
    });
  });

  // Tier pills
  document.querySelectorAll('#upd-tier-pills [data-store-tier]').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('#upd-tier-pills [data-store-tier]').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      storeTierFilter = btn.getAttribute('data-store-tier') || 'ALL';
      storePage = 1;
      renderStoreBrowser();
    });
  });

  // 18+ XXX toggle
  document.getElementById('btn-upd-xxx-toggle')?.addEventListener('click', async () => {
    const next = !includeXxx;
    includeXxx = next;
    storePage = 1;
    const res = await postJson('/api/updates/config', { include_xxx: next });
    if (res.feed) renderFeed(res.feed);
    else renderStoreBrowser();
  });

  // Paging & Search
  document.getElementById('btn-upd-prev-page')?.addEventListener('click', () => {
    if (storePage > 1) {
      storePage -= 1;
      renderStoreBrowser();
    }
  });
  document.getElementById('btn-upd-next-page')?.addEventListener('click', () => {
    storePage += 1;
    renderStoreBrowser();
  });
  document.getElementById('upd-store-search')?.addEventListener('input', (e) => {
    storeSearch = e.target.value || '';
    storePage = 1;
    renderStoreBrowser();
  });

  let resizeTimer = null;
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (document.getElementById('tab-panel-updates')?.classList.contains('active') && !activeDetailWf) {
        renderStoreBrowser();
      }
    }, 120);
  });

  // Showcase navigation & actions
  document.getElementById('btn-wfd-back')?.addEventListener('click', closeWorkflowDetail);
  document.getElementById('btn-wfd-copy-prompt')?.addEventListener('click', (e) => {
    copyText(document.getElementById('wfd-sample-prompt')?.textContent || '', e.currentTarget);
  });
  document.getElementById('btn-wfd-copy-settings')?.addEventListener('click', (e) => {
    copyText(document.getElementById('wfd-rec-settings')?.textContent || '', e.currentTarget);
  });

  document.getElementById('btn-wfd-install')?.addEventListener('click', async (e) => {
    if (!activeDetailWf) return;
    if (activeDetailWf.vip_locked) {
      document.getElementById('modal-upd-config')?.classList.add('open');
      return;
    }
    const btn = e.currentTarget;
    const msgEl = document.getElementById('wfd-msg');
    btn.disabled = true;
    btn.textContent = 'Installing...';
    setMsg(msgEl, 'Downloading workflow & archiving old version...');
    try {
      const res = await postJson('/api/updates/install-workflow', { workflow: activeDetailWf });
      if (res.success) {
        const bk = res.backed_up?.length ? ` (archived ${res.backed_up.join(', ')} to _backups)` : '';
        setMsg(msgEl, `✓ Installed ${res.version} cleanly${bk}`);
        await loadUpdatesFeed(true);
      } else {
        setMsg(msgEl, res.error || 'Install failed.', true);
      }
    } finally {
      btn.disabled = false;
      btn.textContent = `Reinstall ${activeDetailWf.current_version}`;
    }
  });

  document.getElementById('btn-wfd-dl-missing')?.addEventListener('click', async () => {
    if (!activeMissingKeys.length) return;
    await postJson('/api/download', { model_keys: activeMissingKeys, skip_existing: true });
    switchTab('models', 'queue');
  });

  // Modals: Config, Announcements, Packs
  const bindModal = (openSel, modalId, closeIds) => {
    const modal = document.getElementById(modalId);
    if (!modal) return;
    document.querySelectorAll(openSel).forEach((el) => el.addEventListener('click', () => modal.classList.add('open')));
    closeIds.forEach((cid) => document.getElementById(cid)?.addEventListener('click', () => modal.classList.remove('open')));
    modal.addEventListener('click', (e) => {
      if (e.target === modal) modal.classList.remove('open');
    });
  };
  bindModal('#btn-upd-open-config', 'modal-upd-config', ['btn-close-upd-config', 'btn-close-upd-config-2']);
  bindModal('#btn-upd-open-anns, #upd-ann-ticker', 'modal-upd-anns', ['btn-close-upd-anns']);
  bindModal('#btn-upd-open-packs', 'modal-upd-packs', ['btn-close-upd-packs']);

  document.getElementById('btn-upd-refresh')?.addEventListener('click', () => loadUpdatesFeed(false));

  document.getElementById('btn-upd-save-config')?.addEventListener('click', async () => {
    const url = document.getElementById('input-upd-manifest-url')?.value.trim() || '';
    const key = document.getElementById('input-upd-access-key')?.value.trim() || '';
    const xxx = Boolean(document.getElementById('chk-upd-include-xxx')?.checked);
    const msgEl = document.getElementById('upd-config-msg');
    setMsg(msgEl, 'Saving feed settings...');
    const res = await postJson('/api/updates/config', { manifest_url: url, access_key: key, include_xxx: xxx });
    if (res.success) {
      setMsg(msgEl, '✓ Saved feed settings.');
      if (res.feed) renderFeed(res.feed);
      document.getElementById('modal-upd-config')?.classList.remove('open');
    } else {
      setMsg(msgEl, 'Failed to save feed settings.', true);
    }
  });

  document.getElementById('btn-upd-git-pull')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    const statusEl = document.getElementById('upd-status-text');
    btn.disabled = true;
    btn.textContent = 'Pulling...';
    try {
      const res = await postJson('/api/updates/git-pull', {});
      if (statusEl) statusEl.textContent = res.success ? `✓ ${res.message} (${res.output})` : `Git pull error: ${res.error}`;
      if (res.success) await loadUpdatesFeed(true);
    } finally {
      btn.disabled = false;
      btn.textContent = 'Git Pull';
    }
  });

  document.getElementById('btn-upd-self-update')?.addEventListener('click', async (e) => {
    if (!currentFeed?.labcenter_update_url) return;
    if (!confirm(`Update ComfyUI Lab Center to v${currentFeed.latest_version}? Your locations, settings, and HF token will be preserved.`)) return;
    const btn = e.currentTarget;
    const statusEl = document.getElementById('upd-status-text');
    btn.disabled = true;
    btn.textContent = 'Updating...';
    const res = await postJson('/api/updates/self-update', { download_url: currentFeed.labcenter_update_url });
    if (statusEl) statusEl.textContent = res.success ? `✓ ${res.message}` : `Error: ${res.error}`;
    btn.disabled = false;
    btn.textContent = 'Update App';
  });

  document.getElementById('btn-upd-scan-models')?.addEventListener('click', () => {
    switchTab('models', 'scanner');
  });
}
