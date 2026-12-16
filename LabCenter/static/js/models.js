import {
  state,
  on,
  getJson,
  postJson,
  escapeHtml,
  formatEta,
  setMsg,
  switchTab,
  switchModelsSubtab,
  refreshCatalog,
  updateBottomBarVisibility,
} from './store.js';

let eventSource = null;
let installedWorkflowFiles = [];
let wfFilesLoaded = false;

function cssEscape(str) {
  return String(str || '').replace(/[^a-zA-Z0-9-_]/g, '_');
}

// ================= SELECTION & STORAGE SUMMARY =================
function updateSelectionSummary() {
  const cat = state.catalog;
  if (!cat) return;

  let missingBytes = 0;
  let missingCount = 0;
  let skippedCount = 0;
  let skippedBytes = 0;

  state.selectedModelKeys.forEach((k) => {
    const m = state.modelsByKey[k];
    if (!m) return;
    if (m.status === 'downloaded' || m.status === 'found_secondary') {
      skippedCount += 1;
      skippedBytes += m.size_bytes || 0;
    } else {
      missingBytes += m.size_bytes || 0;
      missingCount += 1;
    }
  });

  const skipChecked = document.getElementById('chk-skip-existing')?.checked ?? true;
  const effectiveBytes = skipChecked ? missingBytes : missingBytes + skippedBytes;
  const effectiveCount = skipChecked ? missingCount : missingCount + skippedCount;
  const effectiveGb = (effectiveBytes / 1024 ** 3).toFixed(2);
  const skippedGb = (skippedBytes / 1024 ** 3).toFixed(1);
  const freeBytes = cat.disk?.free_bytes || 0;

  const elBarCount = document.getElementById('bar-count');
  const elBarSize = document.getElementById('bar-size');
  const elBarHint = document.getElementById('bar-storage-hint');
  const elStripText = document.getElementById('strip-selection-text');
  const elStripBadge = document.getElementById('strip-storage-badge');
  const elStripReady = document.getElementById('strip-total-ready');
  const elMainBtn = document.getElementById('btn-main-download');
  const elMainLabel = document.getElementById('btn-main-label');

  if (elBarCount) elBarCount.textContent = effectiveCount;
  if (elBarSize) elBarSize.textContent = `${effectiveGb} GB`;

  if (elStripText) {
    elStripText.innerHTML =
      skippedCount > 0 && skipChecked
        ? `<strong>${effectiveCount}</strong> to download (${effectiveGb} GB) • <span style="color:var(--success);">${skippedCount} already on disk (${skippedGb} GB skipped)</span>`
        : `<strong>${effectiveCount}</strong> models selected (${effectiveGb} GB)`;
  }
  if (elStripReady) {
    elStripReady.textContent = `Ready on disk: ${cat.ready_count || 0} / ${cat.models?.length || 0} models (${cat.ready_gb || 0} GB)`;
  }

  const fits = effectiveBytes === 0 || effectiveBytes < freeBytes * 0.96;
  if (elStripBadge) {
    if (effectiveBytes === 0) {
      elStripBadge.textContent = '';
      elStripBadge.className = 'strip-status-badge';
    } else if (fits) {
      elStripBadge.textContent = '✓ Fits on disk';
      elStripBadge.className = 'strip-status-badge badge-ok';
    } else {
      elStripBadge.textContent = '⚠ Low disk space';
      elStripBadge.className = 'strip-status-badge badge-warn';
    }
  }
  if (elBarHint) {
    elBarHint.textContent =
      effectiveBytes > 0 && !fits ? `Warning: Needs ${effectiveGb} GB, only ${cat.disk?.free_gb || 0} GB free!` : '';
  }
  if (elMainBtn) elMainBtn.disabled = effectiveCount === 0;
  if (elMainLabel) {
    elMainLabel.textContent = effectiveCount > 0 ? `Download ${effectiveCount} Model${effectiveCount > 1 ? 's' : ''}` : 'Download Selected';
  }
  updateBottomBarVisibility();
}

// ================= WORKFLOW PACKS =================
function toggleWorkflow(wfName, enable) {
  const wf = state.workflowsByName[wfName];
  if (!wf) return;
  if (enable) {
    state.selectedWorkflowNames.add(wfName);
    wf.model_keys.forEach((k) => state.selectedModelKeys.add(k));
  } else {
    state.selectedWorkflowNames.delete(wfName);
    wf.model_keys.forEach((k) => {
      let needed = false;
      for (const other of state.selectedWorkflowNames) {
        if (state.workflowsByName[other]?.model_keys.includes(k)) {
          needed = true;
          break;
        }
      }
      if (!needed) state.selectedModelKeys.delete(k);
    });
  }
  renderWorkflows();
  renderModelsTable();
  updateSelectionSummary();
}

function renderWorkflows() {
  const el = document.getElementById('workflows-list');
  if (!el || !state.catalog) return;

  const q = state.searchQuery;
  const list = (state.catalog.workflows || []).filter((wf) => {
    if (!q) return true;
    if (wf.name.toLowerCase().includes(q)) return true;
    return wf.model_keys.some((k) => state.modelsByKey[k]?.filename.toLowerCase().includes(q));
  });

  if (list.length === 0) {
    el.innerHTML = '<div class="empty-state">No workflow packs match your search.</div>';
    return;
  }

  el.innerHTML = list
    .map((wf) => {
      const selected = state.selectedWorkflowNames.has(wf.name);
      const szGb = (wf.size_bytes / 1024 ** 3).toFixed(1);
      let ready = 0;
      let missingBytes = 0;
      wf.model_keys.forEach((k) => {
        const m = state.modelsByKey[k];
        if (!m) return;
        if (m.status === 'downloaded' || m.status === 'found_secondary') ready += 1;
        else missingBytes += m.size_bytes || 0;
      });
      const missingGb = (missingBytes / 1024 ** 3).toFixed(1);
      const statusLine =
        ready === wf.model_count
          ? `<span style="color: var(--success); font-weight: 500;">✓ All ${wf.model_count} models ready</span>`
          : ready > 0
            ? `<span style="color: var(--success);">${ready}/${wf.model_count} ready</span> • Needs ~${missingGb} GB`
            : `Needs ${wf.model_count} models (~${szGb} GB)`;

      return `
        <div class="workflow-row ${selected ? 'selected' : ''}" data-wf="${escapeHtml(wf.name)}">
          <div class="wf-left">
            <input type="checkbox" class="wf-checkbox" data-wf="${escapeHtml(wf.name)}" ${selected ? 'checked' : ''}>
            <div class="wf-details">
              <span class="wf-title">${escapeHtml(wf.name)}</span>
              <span class="wf-subtitle">${statusLine}</span>
            </div>
          </div>
          <div class="wf-size">~${szGb} GB</div>
        </div>`;
    })
    .join('');

  el.querySelectorAll('.workflow-row').forEach((row) => {
    row.addEventListener('click', (e) => {
      if (e.target.tagName === 'INPUT') return;
      const wfName = row.getAttribute('data-wf');
      toggleWorkflow(wfName, !state.selectedWorkflowNames.has(wfName));
    });
  });
  el.querySelectorAll('.wf-checkbox').forEach((chk) => {
    chk.addEventListener('change', (e) => toggleWorkflow(e.target.getAttribute('data-wf'), e.target.checked));
  });
}

function applyPreset(preset) {
  if (!state.catalog) return;
  const rules = {
    essentials: (n) => n.includes('upscale') || n.includes('detailer') || n.includes('sdxl') || n.includes('controlnet'),
    flux: (n) => n.includes('flux') || n.includes('kontext'),
    wan: (n) => n.includes('wan') || n.includes('video'),
    qwen: (n) => n.includes('qwen'),
    zimage: (n) => n.includes('z-image') || n.includes('zimage') || n.includes('z_image'),
  };
  const fn = rules[preset];
  if (!fn) return;
  state.catalog.workflows.forEach((wf) => {
    if (fn(wf.name.toLowerCase())) toggleWorkflow(wf.name, true);
  });
}

// ================= ALL MODELS TABLE =================
function renderCategoryPills() {
  const sel = document.getElementById('select-model-category');
  if (!sel || !state.catalog) return;
  const cats = Object.entries(state.catalog.categories || {}).sort((a, b) => b[1].count - a[1].count);
  let html = `<option value="ALL" ${state.activeCategory === 'ALL' ? 'selected' : ''}>All Categories (${state.catalog.models.length})</option>`;
  cats.forEach(([name, info]) => {
    html += `<option value="${escapeHtml(name)}" ${state.activeCategory === name ? 'selected' : ''}>${escapeHtml(name)} (${info.count})</option>`;
  });
  sel.innerHTML = html;
}

function renderModelsTable() {
  const tbody = document.getElementById('models-table-rows');
  if (!tbody || !state.catalog) return;

  const q = state.searchQuery;
  const filtered = (state.catalog.models || []).filter((m) => {
    if (state.activeCategory !== 'ALL' && m.category !== state.activeCategory) return false;
    const isReady = m.status === 'downloaded' || m.status === 'found_secondary' || m.status === 'completed';
    if (state.activeStatusFilter === 'MISSING' && (isReady || m.status === 'partial')) return false;
    if (state.activeStatusFilter === 'READY' && !isReady) return false;
    if (state.activeStatusFilter === 'PARTIAL' && m.status !== 'partial') return false;
    if (q && !m.filename.toLowerCase().includes(q) && !m.folder.toLowerCase().includes(q) && !m.category.toLowerCase().includes(q)) {
      return false;
    }
    return true;
  });

  if (filtered.length === 0) {
    tbody.innerHTML = '<tr><td colspan="6" class="empty-state">No models match your filters.</td></tr>';
    return;
  }

  tbody.innerHTML = filtered
    .map((m) => {
      const sel = state.selectedModelKeys.has(m.key);
      const sz = m.size_bytes >= 1024 ** 3 ? `${(m.size_bytes / 1024 ** 3).toFixed(2)} GB` : `${(m.size_bytes / 1024 ** 2).toFixed(0)} MB`;
      let badge = '<span class="status-badge status-missing">Missing</span>';
      if (m.status === 'downloaded' || m.status === 'completed') {
        badge = '<span class="status-badge status-ready">✓ Ready (Primary)</span>';
      } else if (m.status === 'found_secondary') {
        const lbl = (m.location_name || 'External').replace('(Primary Target)', '').trim();
        badge = `<span class="badge-secondary-found"><span>✓ in ${escapeHtml(lbl)}</span><span class="badge-skipped-tag">Skipped</span></span>`;
      } else if (m.status === 'partial') {
        badge = `<span class="status-badge status-partial">Partial (${m.percent || 0}%)</span>`;
      } else if (m.status === 'downloading') {
        badge = '<span class="status-badge status-downloading">Downloading</span>';
      }

      const isReady = m.status === 'downloaded' || m.status === 'completed' || m.status === 'found_secondary';
      const dlLabel = isReady ? 'Re-dl' : 'Download';
      const dlBtnClass = isReady ? 'btn btn-subtle' : 'btn lab-btn-emerald';

      return `
        <tr>
          <td><input type="checkbox" class="chk-model" data-key="${escapeHtml(m.key)}" ${sel ? 'checked' : ''}></td>
          <td>
            <div class="filename-cell">${escapeHtml(m.filename)}</div>
            <div style="font-size: 11px; color: var(--text-dim);">${escapeHtml(m.folder)}/</div>
          </td>
          <td>${escapeHtml(m.category)}</td>
          <td style="font-family: var(--font-mono); font-weight: 500;">${sz}</td>
          <td>${badge}</td>
          <td>
            <div style="display:flex; gap:6px; align-items:center;">
              <button class="${dlBtnClass}" style="padding:3px 9px; font-size:11px;" data-dl-key="${escapeHtml(m.key)}">${dlLabel}</button>
              <button class="btn btn-subtle" style="padding:3px 8px; font-size:11px;" title="Search Hugging Face for a working mirror" data-hf-find="${escapeHtml(m.filename)}" data-hf-folder="${escapeHtml(m.folder)}">Mirror</button>
            </div>
          </td>
        </tr>`;
    })
    .join('');

  tbody.querySelectorAll('.chk-model').forEach((chk) => {
    chk.addEventListener('change', (e) => {
      const k = e.target.getAttribute('data-key');
      if (e.target.checked) state.selectedModelKeys.add(k);
      else state.selectedModelKeys.delete(k);
      updateSelectionSummary();
    });
  });
  tbody.querySelectorAll('[data-dl-key]').forEach((btn) => {
    btn.addEventListener('click', () => startDownload([btn.getAttribute('data-dl-key')]));
  });
  tbody.querySelectorAll('[data-hf-find]').forEach((btn) => {
    btn.addEventListener('click', () => openHfSearchModal(btn.getAttribute('data-hf-find'), btn.getAttribute('data-hf-folder')));
  });
}

// ================= DOWNLOAD QUEUE & SSE =================
async function startDownload(customKeys = null) {
  const keys = customKeys || Array.from(state.selectedModelKeys);
  if (!keys.length) return;
  const skipExisting = document.getElementById('chk-skip-existing')?.checked ?? true;
  await postJson('/api/download', { model_keys: keys, skip_existing: skipExisting });
  switchTab('models', 'queue');
}

function updateQueueSummary(data) {
  if (!data) return;
  const active = data.active_count || 0;
  const queued = data.queued_count || 0;
  const done = data.completed_count || 0;

  const qBadge = document.getElementById('badge-queue-count');
  if (qBadge) qBadge.textContent = active + queued;

  const elA = document.getElementById('q-count-active');
  const elQ = document.getElementById('q-count-queued');
  const elD = document.getElementById('q-count-done');
  const elDl = document.getElementById('overall-downloaded-str');
  const elSp = document.getElementById('overall-speed-str');
  const elFill = document.getElementById('overall-fill');

  if (elA) elA.textContent = `${active} downloading`;
  if (elQ) elQ.textContent = `${queued} queued`;
  if (elD) elD.textContent = `${done} done`;
  if (elDl) elDl.textContent = `${data.downloaded_gb || 0} / ${data.total_gb || 0} GB`;
  if (elSp) elSp.textContent = `${data.speed_mb || 0} MB/s`;
  if (elFill) elFill.style.width = `${data.overall_percent || 0}%`;

  if (Array.isArray(data.jobs)) {
    data.jobs.forEach(upsertJobCard);
  }
}

function upsertJobCard(job) {
  const container = document.getElementById('queue-jobs-container');
  if (!container) return;
  const empty = container.querySelector('.empty-state');
  if (empty) empty.remove();

  const id = `job-card-${cssEscape(job.key)}`;
  let el = document.getElementById(id);
  if (!el) {
    el = document.createElement('div');
    el.id = id;
    el.className = 'job-item';
    container.prepend(el);
  }

  const szMb = (job.bytes_downloaded / 1024 ** 2).toFixed(1);
  const totMb = (job.total_bytes / 1024 ** 2).toFixed(1);
  const eta = job.eta_seconds > 0 && job.status === 'downloading' ? formatEta(job.eta_seconds) : '--';
  let stClass = 'status-missing';
  if (job.status === 'downloading') stClass = 'status-downloading';
  else if (job.status === 'completed') stClass = 'status-ready';
  else if (job.status === 'error') stClass = 'status-error';

  const errHtml =
    job.error && job.status === 'error'
      ? `<div style="display:flex; justify-content:space-between; align-items:center; gap:8px; margin-top:4px;">
          <div style="font-size:11px; color:var(--danger);">${escapeHtml(job.error)}</div>
          <button class="btn btn-subtle btn-sm" data-queue-hf="${escapeHtml(job.filename)}" data-queue-folder="${escapeHtml(job.folder)}">Find Working Link on HF</button>
        </div>`
      : '';

  el.innerHTML = `
    <div class="job-hdr">
      <div class="job-title">${escapeHtml(job.filename)} <span style="color:var(--text-dim); font-weight:400;">(${escapeHtml(job.folder)}/)</span></div>
      <span class="status-badge ${stClass}">${escapeHtml(job.status)}</span>
    </div>
    <div class="progress-bar-bg"><div class="progress-bar-active" style="width:${job.percent || 0}%;"></div></div>
    <div class="job-meta">
      <span>${(job.percent || 0).toFixed(0)}% • ${szMb}/${totMb} MB</span>
      <span>${job.speed_mb || 0} MB/s • ETA: ${eta}</span>
    </div>
    ${errHtml}
  `;

  el.querySelector('[data-queue-hf]')?.addEventListener('click', (e) => {
    const b = e.currentTarget;
    openHfSearchModal(b.getAttribute('data-queue-hf'), b.getAttribute('data-queue-folder'));
  });
}

function initEventStream() {
  if (eventSource) eventSource.close();
  eventSource = new EventSource('/api/stream');
  eventSource.onmessage = (e) => {
    try {
      const payload = JSON.parse(e.data);
      if (payload.event === 'initial_state' || payload.event === 'summary') {
        updateQueueSummary(payload.data);
      } else if (payload.event === 'job_update') {
        upsertJobCard(payload.data);
        if (payload.data.status === 'completed') refreshCatalog();
      }
    } catch (err) {}
  };
}

// ================= WORKFLOW .JSON SCANNER (INSTALLED + DROP) =================
async function loadInstalledWorkflowFiles() {
  try {
    const data = await getJson('/api/lab/workflow-files');
    installedWorkflowFiles = data.files || [];
    wfFilesLoaded = true;
    const badge = document.getElementById('badge-wf-files-count');
    if (badge) badge.textContent = installedWorkflowFiles.length;
    renderInstalledWorkflowFiles();
  } catch (e) {}
}

function renderInstalledWorkflowFiles() {
  const listEl = document.getElementById('wf-files-list');
  if (!listEl) return;
  const q = (document.getElementById('wf-files-search')?.value || '').trim().toLowerCase();
  const filtered = installedWorkflowFiles.filter(
    (f) => !q || f.name.toLowerCase().includes(q) || f.rel_path.toLowerCase().includes(q),
  );
  if (filtered.length === 0) {
    listEl.innerHTML = '<div class="empty-state">No installed .json workflows match your filter.</div>';
    return;
  }
  listEl.innerHTML = filtered
    .map(
      (f) => `
      <button class="wf-file-item" data-wf-rel="${escapeHtml(f.rel_path)}">
        <span class="wf-file-name">${escapeHtml(f.name)}</span>
        <span class="wf-file-cat">${escapeHtml(f.category)}</span>
      </button>`,
    )
    .join('');

  listEl.querySelectorAll('.wf-file-item').forEach((btn) => {
    btn.addEventListener('click', async () => {
      listEl.querySelectorAll('.wf-file-item').forEach((b) => b.classList.toggle('active', b === btn));
      const rel = btn.getAttribute('data-wf-rel');
      const out = document.getElementById('wf-scan-results');
      if (out) out.innerHTML = `<div class="empty-state">Scanning ${escapeHtml(rel)}...</div>`;
      const data = await postJson('/api/tools/scan-workflow-file', { rel_path: rel });
      renderWorkflowScanResults(data, rel);
    });
  });
}

function renderWorkflowScanResults(data, label) {
  const out = document.getElementById('wf-scan-results');
  if (!out) return;
  if (!data.success) {
    out.innerHTML = `<div class="empty-state">${escapeHtml(data.error || 'Failed to parse JSON')}</div>`;
    return;
  }
  const ready = data.ready || [];
  const inCat = data.in_catalog || [];
  const unk = data.unknown || [];

  let html = `<div class="hf-result-row">
    <div class="hf-result-info">
      <span class="hf-result-repo">${escapeHtml(label)} — ${data.total_found} model(s) referenced</span>
      <span class="hf-result-file">${ready.length} ready · ${inCat.length} missing in catalog · ${unk.length} not in catalog</span>
    </div>
    ${inCat.length > 0 ? '<button class="btn lab-btn-emerald btn-sm" id="btn-wf-dl-all-missing">Download All Missing</button>' : ''}
  </div>`;

  inCat.forEach((m) => {
    html += `<div class="hf-result-row">
      <div class="hf-result-info">
        <span class="hf-result-repo">${escapeHtml(m.filename)} <span class="status-badge status-missing">Missing (${m.size_gb} GB)</span></span>
        <span class="hf-result-file">${escapeHtml(m.folder)}/ (in catalog)</span>
      </div>
      <button class="btn btn-subtle btn-sm" data-wf-dl-key="${escapeHtml(m.key)}">Get</button>
    </div>`;
  });

  unk.forEach((u) => {
    html += `<div class="hf-result-row">
      <div class="hf-result-info">
        <span class="hf-result-repo">${escapeHtml(u.filename)} <span class="status-badge status-missing">Not in Catalog</span></span>
        <span class="hf-result-file">Suggested folder: ${escapeHtml(u.suggested_folder)}/</span>
      </div>
      <button class="btn btn-subtle btn-sm" data-wf-hf="${escapeHtml(u.filename)}" data-wf-folder="${escapeHtml(u.suggested_folder)}">Find on HF</button>
    </div>`;
  });

  ready.forEach((r) => {
    html += `<div class="hf-result-row">
      <div class="hf-result-info">
        <span class="hf-result-repo">${escapeHtml(r.filename)} <span class="status-badge status-ready">✓ Ready (${escapeHtml(r.location_name)})</span></span>
        <span class="hf-result-file">${escapeHtml(r.folder)}/</span>
      </div>
    </div>`;
  });

  out.innerHTML = html;

  document.getElementById('btn-wf-dl-all-missing')?.addEventListener('click', () => {
    startDownload(inCat.map((m) => m.key));
  });
  out.querySelectorAll('[data-wf-dl-key]').forEach((btn) => {
    btn.addEventListener('click', () => startDownload([btn.getAttribute('data-wf-dl-key')]));
  });
  out.querySelectorAll('[data-wf-hf]').forEach((btn) => {
    btn.addEventListener('click', () => openHfSearchModal(btn.getAttribute('data-wf-hf'), btn.getAttribute('data-wf-folder')));
  });
}

// ================= HF SEARCH & CUSTOM URL MODALS =================
export function openHfSearchModal(filename = '', folder = 'checkpoints') {
  const modal = document.getElementById('modal-hf-search');
  const qEl = document.getElementById('input-hf-query');
  const fEl = document.getElementById('input-hf-folder');
  if (qEl) qEl.value = filename || '';
  if (fEl) fEl.value = folder || 'checkpoints';
  modal?.classList.add('open');
  if (filename) runHfSearch();
}

async function runHfSearch() {
  const q = document.getElementById('input-hf-query')?.value.trim() || '';
  const folder = document.getElementById('input-hf-folder')?.value.trim() || 'checkpoints';
  const list = document.getElementById('hf-results-list');
  if (!q || !list) return;
  list.innerHTML = '<div class="empty-state">Searching live Hugging Face repositories...</div>';
  const data = await postJson('/api/tools/hf-search', { filename: q });
  if (!data.success || !data.results || data.results.length === 0) {
    list.innerHTML = `<div class="empty-state">${escapeHtml(data.error || `No matching files found on Hugging Face for "${q}".`)}</div>`;
    return;
  }
  list.innerHTML = data.results
    .map(
      (r) => `
      <div class="hf-result-row">
        <div class="hf-result-info">
          <span class="hf-result-repo">${escapeHtml(r.repo_id)} ${r.exact_match ? '<span class="status-badge status-ready">Exact</span>' : ''}</span>
          <span class="hf-result-file">${escapeHtml(r.path_in_repo)} · ${r.size_gb ? `${r.size_gb} GB` : 'Size on download'} · ↓ ${r.downloads || 0}</span>
        </div>
        <button class="btn lab-btn-emerald btn-sm" data-hf-dl-url="${escapeHtml(r.url)}" data-hf-dl-name="${escapeHtml(r.filename)}">Download</button>
      </div>`,
    )
    .join('');

  list.querySelectorAll('[data-hf-dl-url]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      await postJson('/api/tools/download-custom', {
        url: btn.getAttribute('data-hf-dl-url'),
        folder,
        filename: btn.getAttribute('data-hf-dl-name'),
      });
      document.getElementById('modal-hf-search')?.classList.remove('open');
      switchTab('models', 'queue');
    });
  });
}

export function initModels() {
  // Restore auto-skip preference
  const skipChk = document.getElementById('chk-skip-existing');
  try {
    const saved = localStorage.getItem('comfylab-skip-existing');
    if (skipChk && saved !== null) skipChk.checked = saved === 'true';
  } catch (e) {}
  skipChk?.addEventListener('change', () => {
    try {
      localStorage.setItem('comfylab-skip-existing', String(skipChk.checked));
    } catch (e) {}
    updateSelectionSummary();
  });

  on('catalog:updated', () => {
    renderCategoryPills();
    renderWorkflows();
    renderModelsTable();
    updateSelectionSummary();
  });

  on('subtab:changed', (sub) => {
    if (sub === 'scanner' && !wfFilesLoaded) loadInstalledWorkflowFiles();
  });
  on('tab:changed', ({ tabId }) => {
    if (tabId === 'models' && !wfFilesLoaded) loadInstalledWorkflowFiles();
  });

  document.querySelectorAll('#models-subtabs .subtab-btn').forEach((btn) => {
    btn.addEventListener('click', () => switchModelsSubtab(btn.getAttribute('data-subtab')));
  });

  document.querySelectorAll('.preset-btn').forEach((btn) => {
    btn.addEventListener('click', () => applyPreset(btn.getAttribute('data-preset')));
  });

  document.getElementById('global-search')?.addEventListener('input', (e) => {
    state.searchQuery = e.target.value.trim().toLowerCase();
    renderWorkflows();
    renderModelsTable();
  });

  document.getElementById('btn-toggle-all')?.addEventListener('click', () => {
    if (state.activeModelsSubtab === 'packs') {
      (state.catalog?.workflows || []).forEach((w) => {
        state.selectedWorkflowNames.add(w.name);
        w.model_keys.forEach((k) => state.selectedModelKeys.add(k));
      });
    } else {
      (state.catalog?.models || []).forEach((m) => state.selectedModelKeys.add(m.key));
    }
    renderWorkflows();
    renderModelsTable();
    updateSelectionSummary();
  });

  document.getElementById('btn-clear-all')?.addEventListener('click', () => {
    state.selectedModelKeys.clear();
    state.selectedWorkflowNames.clear();
    renderWorkflows();
    renderModelsTable();
    updateSelectionSummary();
  });

  document.getElementById('chk-models-all')?.addEventListener('change', (e) => {
    const check = e.target.checked;
    document.querySelectorAll('#models-table-rows .chk-model').forEach((chk) => {
      const k = chk.getAttribute('data-key');
      chk.checked = check;
      if (check) state.selectedModelKeys.add(k);
      else state.selectedModelKeys.delete(k);
    });
    updateSelectionSummary();
  });

  document.getElementById('select-model-category')?.addEventListener('change', (e) => {
    state.activeCategory = e.target.value || 'ALL';
    renderModelsTable();
  });

  document.querySelectorAll('[data-status-filter]').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('[data-status-filter]').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      state.activeStatusFilter = btn.getAttribute('data-status-filter');
      renderModelsTable();
    });
  });

  document.getElementById('btn-main-download')?.addEventListener('click', () => startDownload());
  document.getElementById('btn-queue-pause')?.addEventListener('click', () => postJson('/api/pause', {}));
  document.getElementById('btn-queue-resume')?.addEventListener('click', () => postJson('/api/resume', {}));
  document.getElementById('btn-queue-cancel')?.addEventListener('click', () => {
    if (confirm('Cancel all active & queued downloads?')) postJson('/api/cancel', {});
  });

  // Installed workflow search & dropzone
  document.getElementById('wf-files-search')?.addEventListener('input', renderInstalledWorkflowFiles);

  const wfFileInput = document.getElementById('input-wf-json-file');
  const wfDropzone = document.getElementById('wf-dropzone');
  const handleFile = async (file) => {
    if (!file) return;
    const out = document.getElementById('wf-scan-results');
    if (out) out.innerHTML = `<div class="empty-state">Scanning ${escapeHtml(file.name)}...</div>`;
    const text = await file.text();
    const data = await postJson('/api/tools/scan-workflow', { filename: file.name, content: text });
    renderWorkflowScanResults(data, file.name);
  };
  wfFileInput?.addEventListener('change', (e) => handleFile(e.target.files?.[0]));
  wfDropzone?.addEventListener('dragover', (e) => {
    e.preventDefault();
    wfDropzone.classList.add('dragover');
  });
  wfDropzone?.addEventListener('dragleave', () => wfDropzone.classList.remove('dragover'));
  wfDropzone?.addEventListener('drop', (e) => {
    e.preventDefault();
    wfDropzone.classList.remove('dragover');
    handleFile(e.dataTransfer?.files?.[0]);
  });

  // HF Search Modal
  const hfModal = document.getElementById('modal-hf-search');
  document.getElementById('btn-open-hf-quick')?.addEventListener('click', () => openHfSearchModal('', 'checkpoints'));
  document.getElementById('btn-close-hf-modal')?.addEventListener('click', () => hfModal?.classList.remove('open'));
  hfModal?.addEventListener('click', (e) => {
    if (e.target === hfModal) hfModal.classList.remove('open');
  });
  document.getElementById('btn-run-hf-search')?.addEventListener('click', runHfSearch);
  document.getElementById('input-hf-query')?.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') runHfSearch();
  });

  // Custom URL Modal
  const customModal = document.getElementById('modal-custom-dl');
  document.getElementById('btn-open-custom-dl')?.addEventListener('click', () => {
    setMsg(document.getElementById('custom-dl-msg'), '');
    customModal?.classList.add('open');
  });
  document.getElementById('btn-close-custom-dl')?.addEventListener('click', () => customModal?.classList.remove('open'));
  document.getElementById('btn-cancel-custom-dl')?.addEventListener('click', () => customModal?.classList.remove('open'));
  customModal?.addEventListener('click', (e) => {
    if (e.target === customModal) customModal.classList.remove('open');
  });
  document.getElementById('btn-submit-custom-dl')?.addEventListener('click', async () => {
    const url = document.getElementById('input-custom-url')?.value.trim() || '';
    const folder = document.getElementById('select-custom-folder')?.value || 'checkpoints';
    const filename = document.getElementById('input-custom-filename')?.value.trim() || '';
    const msgEl = document.getElementById('custom-dl-msg');
    if (!url) {
      setMsg(msgEl, 'Please paste a direct Hugging Face or model file URL.', true);
      return;
    }
    const res = await postJson('/api/tools/download-custom', { url, folder, filename });
    if (res.success) {
      document.getElementById('input-custom-url').value = '';
      document.getElementById('input-custom-filename').value = '';
      customModal?.classList.remove('open');
      switchTab('models', 'queue');
    } else {
      setMsg(msgEl, res.error || 'Invalid URL', true);
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      hfModal?.classList.remove('open');
      customModal?.classList.remove('open');
    }
  });

  initEventStream();
}
