import {
  state,
  on,
  getJson,
  postJson,
  escapeHtml,
  copyText,
  refreshCatalog,
  refreshLabInfo,
} from './store.js';

function renderLocationCard(loc) {
  const isPrimary = Boolean(loc.is_primary);
  const scanEnabled = loc.scan_enabled !== false;
  const disk = loc.disk || {};
  const diskStr = disk.free_gb
    ? `${disk.free_gb} GB Free on ${disk.drive} (${disk.total_gb} GB total)`
    : 'Checking space...';
  const modelsCount = loc.models_found || 0;
  const gbCount = loc.gb_found || 0.0;
  const indexedFiles = loc.total_files_indexed || 0;
  const driveMatch = (loc.path || '').match(/^([A-Za-z]:)/);
  const driveTag = driveMatch ? driveMatch[1].toUpperCase() : 'Drive';

  return `
    <div class="loc-card ${isPrimary ? 'is-primary' : ''}">
      <div class="loc-card-hdr">
        <div class="loc-card-title">
          <span>${escapeHtml(loc.name)}</span>
          <span class="loc-card-badge ${isPrimary ? 'badge-primary-target' : 'badge-scan-target'}">
            ${isPrimary ? '● Active Download Destination' : 'Synced to ComfyUI'}
          </span>
        </div>
        ${!isPrimary && state.locations.length > 1
          ? `<button class="btn btn-danger-subtle btn-sm btn-remove-location" data-loc-id="${escapeHtml(loc.id)}" title="Disconnect this library">✕</button>`
          : ''}
      </div>

      <div class="loc-path-container" title="${escapeHtml(loc.path)}">
        <div class="loc-path-left">
          <span class="loc-path-drive-tag">${escapeHtml(driveTag)}</span>
          <span class="loc-path-code">${escapeHtml(loc.path)}</span>
        </div>
        <button class="btn-copy-loc" data-copy-path="${escapeHtml(loc.path)}" type="button">
          <span class="copy-lbl">Copy</span>
        </button>
      </div>

      <div class="loc-card-stats">
        <div class="loc-stat-item"><span>Disk: <strong>${diskStr}</strong></span></div>
        <div class="loc-stat-item loc-stat-found"><span>✓ ${modelsCount} catalog models (${gbCount} GB saved)</span></div>
      </div>

      <div style="font-size: 11.5px; color: var(--text-dim); display: flex; justify-content: space-between;">
        <span>${indexedFiles} model files detected on disk</span>
        ${isPrimary ? '<span style="color: var(--primary); font-weight: 600;">Receives newly downloaded models</span>' : ''}
      </div>

      <div class="loc-card-actions">
        <label class="clean-checkbox" style="font-size: 12px; color: var(--text-dim);">
          <input type="checkbox" class="chk-loc-scan" data-loc-id="${escapeHtml(loc.id)}" ${scanEnabled ? 'checked' : ''} ${isPrimary ? 'disabled' : ''}>
          <span>Scan &amp; share with ComfyUI</span>
        </label>
        ${!isPrimary
          ? `<button class="btn btn-subtle btn-sm btn-set-primary" data-loc-id="${escapeHtml(loc.id)}">Set as Download Target</button>`
          : `<span style="font-size: 11px; font-weight: 700; color: var(--primary);">★ Active Destination</span>`}
      </div>
    </div>
  `;
}

function wireCardEvents(container) {
  if (!container) return;
  container.querySelectorAll('.btn-copy-loc').forEach((btn) => {
    btn.addEventListener('click', () => copyText(btn.getAttribute('data-copy-path'), btn, '.copy-lbl'));
  });
  container.querySelectorAll('.btn-set-primary').forEach((btn) => {
    btn.addEventListener('click', async () => {
      await postJson('/api/locations/set-primary', { id: btn.getAttribute('data-loc-id') });
      await Promise.all([refreshCatalog(), refreshLabInfo()]);
    });
  });
  container.querySelectorAll('.btn-remove-location').forEach((btn) => {
    btn.addEventListener('click', async () => {
      if (!confirm('Disconnect this model library? (No files on disk will be deleted.)')) return;
      await postJson('/api/locations/remove', { id: btn.getAttribute('data-loc-id') });
      await Promise.all([refreshCatalog(), refreshLabInfo()]);
    });
  });
  container.querySelectorAll('.chk-loc-scan').forEach((chk) => {
    chk.addEventListener('change', async (e) => {
      await postJson('/api/locations/toggle-scan', {
        id: e.target.getAttribute('data-loc-id'),
        scan_enabled: e.target.checked,
      });
      await Promise.all([refreshCatalog(), refreshLabInfo()]);
    });
  });
}

async function addLibrary(path, name = '', isPrimary = false, scanEnabled = true) {
  const res = await postJson('/api/locations/add', {
    path,
    name,
    is_primary: isPrimary,
    scan_enabled: scanEnabled,
  });
  if (res.success) {
    await Promise.all([refreshCatalog(), refreshLabInfo()]);
  }
  return res;
}

function renderLibraries() {
  const cat = state.catalog;
  if (!cat) return;

  const readyCount = cat.ready_count || 0;
  const readyGb = cat.ready_gb || 0;
  const totalModels = cat.models ? cat.models.length : 0;

  const titleEl = document.getElementById('loc-banner-title');
  const descEl = document.getElementById('loc-banner-desc');
  if (titleEl) {
    titleEl.textContent = `${state.locations.length} Model Librar${state.locations.length === 1 ? 'y' : 'ies'} Configured`;
  }
  if (descEl) {
    descEl.innerHTML = `Found <strong>${readyCount} of ${totalModels} catalog models</strong> already on your drives (saving <strong>${readyGb} GB</strong> of downloads). All enabled libraries are synced into <code>extra_model_paths.yaml</code>.`;
  }

  // YAML Chain Import Chips
  const yamlBox = document.getElementById('yaml-imports-box');
  const yamlChips = document.getElementById('yaml-imports-chips');
  if (yamlBox && yamlChips) {
    if (state.yamlImports.length > 0) {
      yamlBox.style.display = 'flex';
      yamlChips.innerHTML = state.yamlImports
        .map(
          (imp) => `
          <button class="suggestion-chip" data-imp-path="${escapeHtml(imp.path)}" data-imp-name="${escapeHtml(imp.name)}">
            <span class="chip-add">+ Connect ${escapeHtml(imp.name)}</span>
            <span>from ${escapeHtml(imp.source_name)}'s YAML (${escapeHtml(imp.path)})</span>
          </button>`,
        )
        .join('');
      yamlChips.querySelectorAll('.suggestion-chip').forEach((chip) => {
        chip.addEventListener('click', () =>
          addLibrary(chip.getAttribute('data-imp-path'), chip.getAttribute('data-imp-name'), false, true),
        );
      });
    } else {
      yamlBox.style.display = 'none';
    }
  }

  // Auto-detected system suggestions
  const sugBox = document.getElementById('suggestions-box');
  const sugChips = document.getElementById('suggestions-chips');
  if (sugBox && sugChips) {
    if (state.suggestions.length > 0) {
      sugBox.style.display = 'block';
      sugChips.innerHTML = state.suggestions
        .map(
          (s) => `
          <button class="suggestion-chip" data-sug-path="${escapeHtml(s.path)}" data-sug-name="${escapeHtml(s.name)}">
            <span class="chip-add">+ Add</span>
            <span>${escapeHtml(s.name)} (${escapeHtml(s.path)})</span>
          </button>`,
        )
        .join('');
      sugChips.querySelectorAll('.suggestion-chip').forEach((chip) => {
        chip.addEventListener('click', () =>
          addLibrary(chip.getAttribute('data-sug-path'), chip.getAttribute('data-sug-name'), false, true),
        );
      });
    } else {
      sugBox.style.display = 'none';
    }
  }

  // Split Primary vs External Libraries
  const primaryLoc = state.locations.find((l) => l.is_primary) || state.locations[0];
  const secondaryLocs = state.locations.filter((l) => l !== primaryLoc);

  const primaryContainer = document.getElementById('primary-location-card');
  const secondaryContainer = document.getElementById('secondary-locations-grid');

  if (primaryContainer && primaryLoc) {
    primaryContainer.innerHTML = renderLocationCard(primaryLoc);
    wireCardEvents(primaryContainer);
  }
  if (secondaryContainer) {
    if (secondaryLocs.length === 0) {
      secondaryContainer.innerHTML =
        '<div class="empty-state">No external model libraries connected yet. Click <strong>+ Browse &amp; Add Folder</strong> above to share an existing ComfyUI or models drive.</div>';
    } else {
      secondaryContainer.innerHTML = secondaryLocs.map(renderLocationCard).join('');
      wireCardEvents(secondaryContainer);
    }
  }
}

async function runLiveVerify() {
  const card = document.getElementById('live-verify-card');
  const sub = document.getElementById('live-verify-subtitle');
  const grid = document.getElementById('live-verify-grid');
  if (!card || !sub || !grid) return;

  card.style.display = '';
  sub.textContent = 'Querying live ComfyUI API on http://127.0.0.1:8188...';
  grid.innerHTML = '';

  const res = await getJson('/api/lab/verify-comfyui');
  if (!res.reachable) {
    sub.textContent = 'ComfyUI is not currently running on :8188. Start ComfyUI from Launchpad to verify live model counts.';
    return;
  }

  const dirtyNote = state.labInfo?.comfyui?.yaml_dirty
    ? ' · YAML changed since boot — click Restart ComfyUI above to refresh these counts!'
    : ' · Live counts directly from running ComfyUI';
  sub.textContent = `Connected to ComfyUI :8188 (${res.total} models indexed across core folders)${dirtyNote}`;

  const entries = Object.entries(res.counts || {});
  grid.innerHTML = entries
    .map(
      ([k, v]) => `
      <div class="verify-chip">
        <span>${escapeHtml(k)}</span>
        <strong>${v}</strong>
      </div>`,
    )
    .join('');
}

async function runDuplicateScan() {
  const panel = document.getElementById('duplicates-panel');
  const summary = document.getElementById('dup-summary');
  const list = document.getElementById('dup-groups-list');
  if (!panel || !summary || !list) return;

  panel.style.display = '';
  summary.textContent = 'Scanning all connected libraries for duplicate model files...';
  list.innerHTML = '';

  const data = await getJson('/api/tools/duplicates');
  if (!data.groups || data.groups.length === 0) {
    summary.textContent = 'Clean! Zero duplicate model files found across your libraries.';
    list.innerHTML = '<div class="empty-state">No duplicate model weights detected.</div>';
    return;
  }

  summary.textContent = `Found ${data.group_count} duplicate model group(s) wasting ${data.wasted_gb} GB across libraries.`;
  list.innerHTML = data.groups
    .map(
      (g) => `
      <div class="dup-group-card">
        <div class="dup-group-hdr">
          <strong>${escapeHtml(g.filename)}</strong>
          <span class="hint">Wasted: ${g.wasted_gb} GB (${g.copies.length} copies)</span>
        </div>
        ${g.copies
          .map(
            (c, idx) => `
            <div class="dup-copy-row">
              <div>
                <div style="font-size:12px; font-weight:600;">${escapeHtml(c.location_name)} ${idx === 0 ? '<span class="status-badge status-ready">Keep</span>' : ''}</div>
                <div class="dup-copy-path">${escapeHtml(c.path)} (${c.size_gb} GB)</div>
              </div>
              ${idx > 0
                ? `<button class="btn btn-danger-subtle btn-sm" data-del-dup="${escapeHtml(c.path)}">Delete Copy</button>`
                : '<span class="hint">Primary copy</span>'}
            </div>`,
          )
          .join('')}
      </div>`,
    )
    .join('');

  list.querySelectorAll('[data-del-dup]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const targetPath = btn.getAttribute('data-del-dup');
      if (!confirm(`Permanently delete duplicate file?\n\n${targetPath}`)) return;
      btn.disabled = true;
      btn.textContent = 'Deleting...';
      const res = await postJson('/api/tools/duplicates/delete', { path: targetPath });
      if (res.success) {
        await Promise.all([runDuplicateScan(), refreshCatalog()]);
      } else {
        alert(res.error || 'Delete failed');
        btn.disabled = false;
        btn.textContent = 'Delete Copy';
      }
    });
  });
}

export function initLibraries() {
  on('catalog:updated', renderLibraries);

  document.getElementById('btn-quick-browse-add')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = 'Picking folder...';
    try {
      const res = await postJson('/api/lab/pick-folder', {});
      if (res.success && res.path) {
        btn.textContent = 'Adding & Scanning...';
        await addLibrary(res.path, '', false, true);
      }
    } finally {
      btn.disabled = false;
      btn.textContent = '+ Browse & Add Folder';
    }
  });

  document.getElementById('btn-verify-comfyui')?.addEventListener('click', runLiveVerify);
  document.getElementById('btn-close-verify')?.addEventListener('click', () => {
    const card = document.getElementById('live-verify-card');
    if (card) card.style.display = 'none';
  });

  document.getElementById('btn-scan-duplicates')?.addEventListener('click', runDuplicateScan);
  document.getElementById('btn-close-duplicates')?.addEventListener('click', () => {
    const panel = document.getElementById('duplicates-panel');
    if (panel) panel.style.display = 'none';
  });

  document.getElementById('btn-rescan-all-locations')?.addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = 'Scanning...';
    try {
      await postJson('/api/catalog/rebuild', { probe_remote: false });
      await Promise.all([refreshCatalog(), refreshLabInfo()]);
    } finally {
      btn.disabled = false;
      btn.textContent = 'Re-scan';
    }
  });

  document.getElementById('btn-lib-open-yaml')?.addEventListener('click', () => {
    postJson('/api/lab/open-extra-paths', {});
  });

  document.getElementById('btn-browse-loc-path')?.addEventListener('click', async () => {
    const res = await postJson('/api/lab/pick-folder', {});
    const input = document.getElementById('tab-input-loc-path');
    if (res.success && res.path && input) {
      input.value = res.path;
      input.focus();
    }
  });

  document.getElementById('btn-paste-loc-path')?.addEventListener('click', async () => {
    const input = document.getElementById('tab-input-loc-path');
    if (!input) return;
    try {
      const text = await navigator.clipboard.readText();
      if (text) input.value = text.trim();
    } catch (e) {}
    input.focus();
  });

  document.getElementById('tab-btn-add-location')?.addEventListener('click', async () => {
    const pathEl = document.getElementById('tab-input-loc-path');
    const nameEl = document.getElementById('tab-input-loc-name');
    const priEl = document.getElementById('tab-chk-loc-primary');
    const scanEl = document.getElementById('tab-chk-loc-scan');
    const pathVal = pathEl?.value.trim() || '';
    if (!pathVal) {
      alert('Please enter or browse to a folder path.');
      return;
    }
    await addLibrary(pathVal, nameEl?.value.trim() || '', Boolean(priEl?.checked), scanEl ? scanEl.checked : true);
    if (pathEl) pathEl.value = '';
    if (nameEl) nameEl.value = '';
    if (priEl) priEl.checked = false;
    if (scanEl) scanEl.checked = true;
  });

  ['tab-input-loc-path', 'tab-input-loc-name'].forEach((id) => {
    document.getElementById(id)?.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        document.getElementById('tab-btn-add-location')?.click();
      }
    });
  });
}
