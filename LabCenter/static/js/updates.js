import { on, getJson, postJson, escapeHtml, setMsg, switchTab, refreshCatalog } from './store.js';

let loadedOnce = false;
let currentFeed = null;
let storeCatFilter = 'ALL';
let storeSubFilter = 'ALL';
let storeSearch = '';
let activeDetailWf = null;
let activeMissingKeys = [];

function renderStoreBrowser() {
  const catPills = document.getElementById('upd-cat-pills');
  const subPills = document.getElementById('upd-subcat-pills');
  const grid = document.getElementById('upd-store-grid');
  if (!grid || !currentFeed) return;

  const cats = currentFeed.store_categories || [];
  const wfs = currentFeed.store_workflows || [];

  if (catPills) {
    let html = `<button class="cat-pill ${storeCatFilter === 'ALL' ? 'active' : ''}" data-sc-cat="ALL">All (${wfs.length})</button>`;
    cats.forEach((c) => {
      const cnt = wfs.filter((w) => w.category_id === c.id).length;
      html += `<button class="cat-pill ${storeCatFilter === c.id ? 'active' : ''}" data-sc-cat="${escapeHtml(c.id)}">${escapeHtml(c.name)} (${cnt})</button>`;
    });
    catPills.innerHTML = html;
    catPills.querySelectorAll('[data-sc-cat]').forEach((b) => {
      b.addEventListener('click', () => {
        storeCatFilter = b.getAttribute('data-sc-cat');
        storeSubFilter = 'ALL';
        renderStoreBrowser();
      });
    });
  }

  const activeCatObj = cats.find((c) => c.id === storeCatFilter);
  const subs = activeCatObj?.subcategories || [];
  if (subPills) {
    if (storeCatFilter !== 'ALL' && subs.length > 0) {
      subPills.style.display = 'flex';
      let shtml = `<button class="cat-pill ${storeSubFilter === 'ALL' ? 'active' : ''}" data-sc-sub="ALL">All ${escapeHtml(activeCatObj.name)}</button>`;
      subs.forEach((s) => {
        shtml += `<button class="cat-pill ${storeSubFilter === s.id ? 'active' : ''}" data-sc-sub="${escapeHtml(s.id)}">${escapeHtml(s.name)}</button>`;
      });
      subPills.innerHTML = shtml;
      subPills.querySelectorAll('[data-sc-sub]').forEach((b) => {
        b.addEventListener('click', () => {
          storeSubFilter = b.getAttribute('data-sc-sub');
          renderStoreBrowser();
        });
      });
    } else {
      subPills.style.display = 'none';
    }
  }

  const q = storeSearch.trim().toLowerCase();
  const filtered = wfs.filter((w) => {
    if (storeCatFilter !== 'ALL' && w.category_id !== storeCatFilter) return false;
    if (storeSubFilter !== 'ALL' && w.subcategory_id !== storeSubFilter) return false;
    if (q && !w.name.toLowerCase().includes(q) && !(w.description || '').toLowerCase().includes(q)) return false;
    return true;
  });

  if (wfs.length === 0) {
    const errRaw = currentFeed.store_error || '';
    const msg = /404|not found/i.test(errRaw)
      ? 'No versioned workflows published to your remote store yet. Open Shubz Publisher (:7870), click Import 1-WORKFLOWS, and Push Store to GitHub.'
      : (errRaw || 'No individual versioned workflows published to store catalog yet.');
    grid.innerHTML = `<div class="empty-state">${escapeHtml(msg)}</div>`;
    return;
  }

  if (filtered.length === 0) {
    grid.innerHTML = '<div class="empty-state">No workflows match this category or search.</div>';
    return;
  }

  grid.innerHTML = filtered
    .map((w) => {
      const badgeClass =
        w.status === 'installed' ? 'doc-badge-ok' : w.status === 'update_available' ? 'doc-badge-warn' : 'doc-badge-ok';
      const badgeText =
        w.status === 'installed'
          ? `Installed ${w.installed_version}`
          : w.status === 'update_available'
            ? `Update ${w.installed_version} → ${w.current_version}`
            : `New ${w.current_version}`;
      const catLabel = w.subcategory_name ? `${w.category_name} › ${w.subcategory_name}` : w.category_name;
      return `
        <div class="pack-card store-wf-card" data-open-wf="${escapeHtml(w.id)}" style="cursor:pointer;">
          <div class="pack-card-hdr">
            <div>
              <strong>${escapeHtml(w.name)}</strong>
              <div class="hint">${escapeHtml(catLabel)} · ${w.min_vram_gb || 8}GB+ VRAM</div>
            </div>
            <span class="doc-badge ${badgeClass}">${escapeHtml(badgeText)}</span>
          </div>
          <p class="pack-desc">${escapeHtml(w.latest_changelog || w.description || '')}</p>
          <div class="pack-card-ftr" style="justify-content:space-between;">
            <span class="hint mono-hint">${(w.latest_models || []).length} model(s)${w.show_guide ? ' · Guide' : ''}</span>
            <button class="btn ${w.status === 'installed' ? 'btn-subtle' : 'lab-btn-emerald'} btn-sm">Open &amp; Install →</button>
          </div>
        </div>`;
    })
    .join('');

  grid.querySelectorAll('[data-open-wf]').forEach((card) => {
    card.addEventListener('click', () => {
      const wf = wfs.find((x) => x.id === card.getAttribute('data-open-wf'));
      if (wf) openWorkflowDetail(wf);
    });
  });
}

async function openWorkflowDetail(wf) {
  activeDetailWf = wf;
  activeMissingKeys = [];

  const modal = document.getElementById('modal-wf-detail');
  const titleEl = document.getElementById('wfd-title');
  const verBadge = document.getElementById('wfd-ver-badge');
  const metaEl = document.getElementById('wfd-meta');
  const logEl = document.getElementById('wfd-changelog');
  const guideWrap = document.getElementById('wfd-guide-wrap');
  const guideEl = document.getElementById('wfd-guide');
  const histWrap = document.getElementById('wfd-history-wrap');
  const histList = document.getElementById('wfd-history-list');
  const modelsList = document.getElementById('wfd-models-list');
  const dlMissingBtn = document.getElementById('btn-wfd-dl-missing');
  const instBtn = document.getElementById('btn-wfd-install');
  const msgEl = document.getElementById('wfd-msg');

  const catLabel = wf.subcategory_name ? `${wf.category_name} › ${wf.subcategory_name}` : wf.category_name;
  if (titleEl) titleEl.textContent = wf.name;
  if (verBadge) verBadge.textContent = wf.current_version || 'v1.0';
  if (metaEl) metaEl.textContent = `${catLabel} · ${wf.min_vram_gb || 8}GB+ VRAM`;
  if (logEl) logEl.textContent = wf.latest_changelog || wf.description || 'Verified studio workflow.';
  if (msgEl) msgEl.textContent = '';

  if (guideWrap && guideEl) {
    if (wf.show_guide && wf.latest_guide_md) {
      guideWrap.style.display = '';
      guideEl.textContent = wf.latest_guide_md;
    } else {
      guideWrap.style.display = 'none';
    }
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
    instBtn.disabled = false;
    instBtn.textContent =
      wf.status === 'update_available'
        ? `Update ${wf.installed_version} → ${wf.current_version}`
        : wf.status === 'installed'
          ? `Reinstall ${wf.current_version}`
          : `Install ${wf.current_version}`;
  }
  if (dlMissingBtn) dlMissingBtn.style.display = 'none';
  if (modelsList) modelsList.innerHTML = '<div class="empty-state">Checking your connected Model Libraries...</div>';

  modal?.classList.add('open');

  try {
    const det = await postJson('/api/updates/workflow-details', { workflow: wf });
    const ready = det.ready || [];
    const inCat = det.in_catalog || [];
    const unk = det.unknown || [];
    activeMissingKeys = inCat.map((m) => m.key);

    if (dlMissingBtn) dlMissingBtn.style.display = activeMissingKeys.length > 0 ? '' : 'none';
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
  const verEl = document.getElementById('upd-current-version');
  const sideVerEl = document.getElementById('sidebar-app-version');
  const gitBadge = document.getElementById('upd-git-badge');
  const gitPullBtn = document.getElementById('btn-upd-git-pull');
  const statusEl = document.getElementById('upd-status-text');
  const selfBtn = document.getElementById('btn-upd-self-update');
  const urlInput = document.getElementById('input-upd-manifest-url');
  const badge = document.getElementById('badge-updates-count');
  const annList = document.getElementById('upd-announcements-list');
  const packsGrid = document.getElementById('upd-packs-grid');

  if (verEl) verEl.textContent = `v${data.current_version || '4.2'}`;
  if (sideVerEl) sideVerEl.textContent = `v${data.current_version || '4.2'}`;
  if (urlInput && data.manifest_url) urlInput.value = data.manifest_url;

  const gs = data.git_status || {};
  if (gitBadge) {
    if (gs.is_git_repo) {
      gitBadge.style.display = '';
      gitBadge.textContent = `git: ${gs.branch || 'main'} @ ${gs.commit || 'HEAD'}`;
    } else {
      gitBadge.style.display = 'none';
    }
  }
  if (gitPullBtn) {
    gitPullBtn.style.display = gs.is_git_repo ? '' : 'none';
  }

  const storeUpdCount = (data.store_workflows || []).filter((w) => w.status === 'update_available').length;
  const packUpdCount = (data.workflow_packs || []).filter((p) => p.status === 'update_available' || p.status === 'new').length;
  const updatesCount = (data.update_available ? 1 : 0) + storeUpdCount + packUpdCount;
  if (badge) {
    badge.textContent = String(updatesCount);
    badge.style.display = updatesCount > 0 ? '' : 'none';
  }

  if (statusEl) {
    if (!data.success) {
      statusEl.textContent = 'Offline / feed not reachable right now.';
    } else if (data.update_available) {
      statusEl.textContent = `Update available: v${data.current_version} → v${data.latest_version}${data.labcenter_changelog ? ` — ${data.labcenter_changelog}` : ''}`;
    } else {
      const modeTag = data.source_mode === 'cached' ? ' (cached)' : '';
      statusEl.textContent = `You're up to date (v${data.current_version})${modeTag}.`;
    }
  }

  if (selfBtn) {
    selfBtn.style.display = data.update_available && data.labcenter_update_url ? '' : 'none';
  }

  renderStoreBrowser();

  if (annList) {
    const anns = data.announcements || [];
    if (anns.length === 0) {
      annList.innerHTML = '<div class="empty-state">No announcements yet.</div>';
    } else {
      annList.innerHTML = anns
        .map(
          (a) => `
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
          </div>`,
        )
        .join('');
    }
  }

  if (packsGrid) {
    const packs = data.workflow_packs || [];
    if (packs.length === 0) {
      packsGrid.innerHTML = '<div class="empty-state">No bulk packs listed.</div>';
    } else {
      packsGrid.innerHTML = packs
        .map((p) => {
          const badgeClass =
            p.status === 'installed' ? 'doc-badge-ok' : p.status === 'update_available' ? 'doc-badge-warn' : 'doc-badge-ok';
          const badgeText =
            p.status === 'installed' ? `Installed v${p.installed_version}` : p.status === 'update_available' ? `Update → v${p.version}` : `New v${p.version}`;
          const btnText = p.status === 'installed' ? 'Reinstall' : p.status === 'update_available' ? 'Update Pack' : 'Install Pack';
          return `
            <div class="pack-card">
              <div class="pack-card-hdr">
                <div>
                  <strong>${escapeHtml(p.name)}</strong>
                  <div class="hint">${escapeHtml(p.category)} · ${p.min_vram_gb || 8}GB+ VRAM</div>
                </div>
                <span class="doc-badge ${badgeClass}">${escapeHtml(badgeText)}</span>
              </div>
              <p class="pack-desc">${escapeHtml(p.description || '')}</p>
              ${p.changelog ? `<div class="hint mono-hint">${escapeHtml(p.changelog)}</div>` : ''}
              <div class="pack-card-ftr">
                <button class="btn ${p.status === 'installed' ? 'btn-subtle' : 'lab-btn-emerald'} btn-sm" data-install-pack="${escapeHtml(p.id)}">${btnText}</button>
                <span class="lab-action-msg" id="pack-msg-${escapeHtml(p.id)}"></span>
              </div>
            </div>`;
        })
        .join('');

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
}

export async function loadUpdatesFeed(silent = false) {
  const btn = document.getElementById('btn-upd-refresh');
  if (btn && !silent) {
    btn.disabled = true;
    btn.textContent = 'Checking...';
  }
  try {
    const data = await getJson('/api/updates/feed');
    loadedOnce = true;
    renderFeed(data);
  } finally {
    if (btn && !silent) {
      btn.disabled = false;
      btn.textContent = 'Check for Updates';
    }
  }
}

export function initUpdates() {
  on('tab:changed', ({ tabId }) => {
    if (tabId === 'updates' && !loadedOnce) loadUpdatesFeed();
  });

  document.getElementById('upd-store-search')?.addEventListener('input', (e) => {
    storeSearch = e.target.value || '';
    renderStoreBrowser();
  });

  const wfdModal = document.getElementById('modal-wf-detail');
  document.getElementById('btn-close-wfd')?.addEventListener('click', () => wfdModal?.classList.remove('open'));
  document.getElementById('btn-close-wfd-2')?.addEventListener('click', () => wfdModal?.classList.remove('open'));
  wfdModal?.addEventListener('click', (e) => {
    if (e.target === wfdModal) wfdModal.classList.remove('open');
  });

  document.getElementById('btn-wfd-install')?.addEventListener('click', async (e) => {
    if (!activeDetailWf) return;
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
      btn.textContent = `Installed ${activeDetailWf.current_version}`;
    }
  });

  document.getElementById('btn-wfd-dl-missing')?.addEventListener('click', async () => {
    if (!activeMissingKeys.length) return;
    await postJson('/api/download', { model_keys: activeMissingKeys, skip_existing: true });
    wfdModal?.classList.remove('open');
    switchTab('models', 'queue');
  });

  document.getElementById('btn-upd-refresh')?.addEventListener('click', () => loadUpdatesFeed(false));

  document.getElementById('btn-upd-save-config')?.addEventListener('click', async () => {
    const url = document.getElementById('input-upd-manifest-url')?.value.trim() || '';
    const key = document.getElementById('input-upd-access-key')?.value.trim() || '';
    const msgEl = document.getElementById('upd-config-msg');
    setMsg(msgEl, 'Saving feed settings...');
    const res = await postJson('/api/updates/config', { manifest_url: url, access_key: key });
    if (res.success) {
      setMsg(msgEl, '✓ Saved feed settings.');
      if (res.feed) renderFeed(res.feed);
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
      btn.textContent = 'Git Pull Update';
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
    btn.textContent = 'Update Control Center';
  });

  document.getElementById('btn-upd-scan-models')?.addEventListener('click', () => {
    switchTab('models', 'scanner');
  });
}
