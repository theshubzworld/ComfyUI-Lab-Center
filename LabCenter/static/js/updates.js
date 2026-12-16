import { on, getJson, postJson, escapeHtml, setMsg, switchTab } from './store.js';

let loadedOnce = false;
let currentFeed = null;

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

  if (verEl) verEl.textContent = `v${data.current_version || '4.1'}`;
  if (sideVerEl) sideVerEl.textContent = `v${data.current_version || '4.1'}`;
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

  const updatesCount =
    (data.update_available ? 1 : 0) +
    (data.workflow_packs || []).filter((p) => p.status === 'update_available' || p.status === 'new').length;
  if (badge) {
    badge.textContent = String(updatesCount);
    badge.style.display = updatesCount > 0 ? '' : 'none';
  }

  if (statusEl) {
    if (!data.success) {
      statusEl.textContent = `Offline / feed not yet published at this URL. Host updates_manifest_template.json on GitHub to push live updates.`;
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

  // Announcements
  if (annList) {
    const anns = data.announcements || [];
    if (anns.length === 0) {
      annList.innerHTML =
        '<div class="empty-state">No announcements yet. Publish <code>updates_manifest_template.json</code> to your GitHub repo to broadcast updates directly to clients.</div>';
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

  // Workflow Packs
  if (packsGrid) {
    const packs = data.workflow_packs || [];
    if (packs.length === 0) {
      packsGrid.innerHTML =
        '<div class="empty-state">No online workflow packs listed yet. Add packs to your GitHub <code>manifest.json</code> to deliver 1-click workflow updates.</div>';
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
              await loadUpdatesFeed();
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

  document.getElementById('btn-upd-refresh')?.addEventListener('click', loadUpdatesFeed);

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
      if (res.success) await loadUpdatesFeed();
    } finally {
      btn.disabled = false;
      btn.textContent = 'Git Pull Update';
    }
  });

  document.getElementById('btn-upd-self-update')?.addEventListener('click', async (e) => {
    if (!currentFeed?.labcenter_update_url) return;
    if (!confirm(`Update ComfyUI Lab Control Center to v${currentFeed.latest_version}? Your locations, settings, and HF token will be preserved.`)) return;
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
