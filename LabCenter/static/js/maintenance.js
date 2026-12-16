import {
  state,
  on,
  getJson,
  postJson,
  escapeHtml,
  setMsg,
  copyText,
  switchTab,
  refreshCatalog,
  refreshLabInfo,
  refreshSettings,
} from './store.js';

let lastLogText = '';

function syncSettingsUI(s) {
  if (!s) return;
  const w = typeof s.max_workers === 'number' ? s.max_workers : 3;
  const m = Boolean(s.use_mirror);
  const t = typeof s.hf_token === 'string' ? s.hf_token : '';

  // Modal fields
  const mW = document.getElementById('set-workers');
  const mWv = document.getElementById('set-workers-val');
  const mM = document.getElementById('set-use-mirror');
  const mT = document.getElementById('set-hf-token');
  if (mW) mW.value = String(w);
  if (mWv) mWv.textContent = String(w);
  if (mM) mM.checked = m;
  if (mT) mT.value = t;

  // Inline Maintenance fields
  const iW = document.getElementById('inline-workers');
  const iWv = document.getElementById('inline-workers-val');
  const iM = document.getElementById('inline-use-mirror');
  const iT = document.getElementById('inline-hf-token');
  if (iW) iW.value = String(w);
  if (iWv) iWv.textContent = String(w);
  if (iM) iM.checked = m;
  if (iT) iT.value = t;

  // Destination card inside Settings Modal
  if (state.primaryLocation) {
    const clean = (state.primaryLocation.name || 'ComfyUI Models').replace('(Primary Target)', '').trim();
    const elName = document.getElementById('set-target-name');
    const elPath = document.getElementById('set-target-display');
    if (elName) elName.textContent = clean;
    if (elPath) elPath.textContent = state.primaryLocation.path;
  }
}

async function runSetupDoctor() {
  const list = document.getElementById('doctor-list');
  const btn = document.getElementById('btn-run-doctor');
  if (!list) return;
  if (btn) {
    btn.disabled = true;
    btn.textContent = 'Running...';
  }
  list.innerHTML = '<div class="empty-state">Running preflight diagnostics...</div>';
  try {
    const data = await getJson('/api/lab/doctor');
    const checks = data.checks || [];
    list.innerHTML = checks
      .map(
        (c) => `
        <div class="doctor-row">
          <div class="doctor-row-main">
            <strong>${escapeHtml(c.label)}</strong>
            <span>${escapeHtml(c.detail)}</span>
          </div>
          <span class="doc-badge doc-badge-${escapeHtml(c.status)}">${escapeHtml(c.status)}</span>
        </div>`,
      )
      .join('');
  } catch (e) {
    list.innerHTML = '<div class="empty-state">Failed to run Setup Doctor.</div>';
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'Run Setup Doctor';
    }
  }
}

export function initMaintenance() {
  const elToolsMsg = document.getElementById('lab-tools-msg');
  const elErrorLog = document.getElementById('lab-error-log-out');
  const settingsModal = document.getElementById('modal-settings');

  on('settings:updated', syncSettingsUI);
  on('catalog:updated', () => syncSettingsUI(state.settings));
  on('labinfo:updated', (info) => {
    if (!info?.detected_folders) return;
    const df = info.detected_folders;
    const sw = document.getElementById('sub-sync-wf');
    const sp = document.getElementById('sub-sync-prompts');
    const sr = document.getElementById('sub-rescan-catalog');
    if (sw && df.workflows) sw.textContent = `Source: ${df.workflows}/ (with auto-backup)`;
    if (sp && df.prompts) sp.textContent = `Source: ${df.prompts}/`;
    if (sr && df.models_manifests) sr.textContent = `Source: ${df.models_manifests}/`;
  });

  // Setup Doctor
  document.getElementById('btn-run-doctor')?.addEventListener('click', runSetupDoctor);

  // Maintenance Tools
  document.getElementById('btn-lab-sync-wf')?.addEventListener('click', async () => {
    setMsg(elToolsMsg, 'Backing up and syncing workflows...');
    const res = await postJson('/api/lab/sync-workflows', {});
    setMsg(elToolsMsg, res.success ? `Synced ${res.source}/! Backup: ${res.backup}` : res.error || 'Sync failed.', !res.success);
  });

  document.getElementById('btn-lab-sync-prompts')?.addEventListener('click', async () => {
    setMsg(elToolsMsg, 'Syncing prompts...');
    const res = await postJson('/api/lab/sync-prompts', {});
    setMsg(elToolsMsg, res.success ? `Synced ${res.source}/ into ComfyUI.` : res.error || 'Sync failed.', !res.success);
  });

  document.getElementById('btn-lab-shortcuts')?.addEventListener('click', async () => {
    setMsg(elToolsMsg, 'Creating desktop shortcuts...');
    const res = await postJson('/api/lab/shortcuts', {});
    setMsg(elToolsMsg, res.success ? `Created ${res.created.length} desktop shortcut(s).` : res.error || 'Failed.', !res.success);
  });

  document.getElementById('btn-lab-rescan-catalog')?.addEventListener('click', async () => {
    setMsg(elToolsMsg, 'Rebuilding model catalog...');
    const res = await postJson('/api/catalog/rebuild', { probe_remote: false });
    if (res.success) {
      setMsg(elToolsMsg, `Indexed ${res.catalog.total_models} models across ${res.catalog.total_workflows} workflows.`);
      await refreshCatalog();
    } else {
      setMsg(elToolsMsg, 'Catalog rebuild failed.', true);
    }
  });

  document.getElementById('btn-extra-sync')?.addEventListener('click', async () => {
    setMsg(elToolsMsg, 'Syncing extra_model_paths.yaml...');
    const res = await postJson('/api/lab/sync-extra-paths', {});
    setMsg(
      elToolsMsg,
      res.success
        ? res.linked_count > 0
          ? `Synced ${res.linked_count} external library(s) to extra_model_paths.yaml.`
          : 'Local-only mode (no external libraries active).'
        : res.error || 'YAML sync failed.',
      !res.success,
    );
    await refreshLabInfo();
  });

  document.getElementById('btn-extra-open')?.addEventListener('click', async () => {
    const res = await postJson('/api/lab/open-extra-paths', {});
    if (!res.success) setMsg(elToolsMsg, res.error || 'extra_model_paths.yaml not created yet.', true);
  });

  // Logs
  document.getElementById('btn-lab-load-logs')?.addEventListener('click', async () => {
    const data = await getJson('/api/lab/logs?tail=2000');
    if (data.exists) {
      lastLogText = data.content || '';
      if (elErrorLog) {
        elErrorLog.textContent = lastLogText || '(Log file is empty)';
        elErrorLog.scrollTop = elErrorLog.scrollHeight;
      }
    } else if (elErrorLog) {
      elErrorLog.textContent = `Log not found at: ${data.path}`;
    }
  });

  document.getElementById('btn-lab-copy-logs')?.addEventListener('click', async (e) => {
    if (!lastLogText) {
      const data = await getJson('/api/lab/logs?tail=2000');
      lastLogText = data.content || '';
      if (elErrorLog && data.exists) elErrorLog.textContent = lastLogText;
    }
    copyText(lastLogText, e.currentTarget);
  });

  // Settings (Modal + Inline both save cleanly)
  document.getElementById('set-workers')?.addEventListener('input', (e) => {
    const el = document.getElementById('set-workers-val');
    if (el) el.textContent = e.target.value;
  });
  document.getElementById('inline-workers')?.addEventListener('input', (e) => {
    const el = document.getElementById('inline-workers-val');
    if (el) el.textContent = e.target.value;
  });

  const wireTokenToggle = (btnId, inputId) => {
    document.getElementById(btnId)?.addEventListener('click', (e) => {
      const inp = document.getElementById(inputId);
      if (!inp) return;
      const show = inp.type === 'password';
      inp.type = show ? 'text' : 'password';
      e.currentTarget.textContent = show ? 'Hide Token' : 'Show Token';
    });
  };
  wireTokenToggle('btn-toggle-token-vis', 'set-hf-token');
  wireTokenToggle('btn-inline-token-vis', 'inline-hf-token');

  document.getElementById('btn-open-settings')?.addEventListener('click', async () => {
    await refreshSettings();
    settingsModal?.classList.add('open');
  });
  document.getElementById('btn-close-modal')?.addEventListener('click', () => settingsModal?.classList.remove('open'));
  document.getElementById('btn-close-settings-btn')?.addEventListener('click', () => settingsModal?.classList.remove('open'));
  settingsModal?.addEventListener('click', (e) => {
    if (e.target === settingsModal) settingsModal.classList.remove('open');
  });
  document.getElementById('btn-settings-to-libraries')?.addEventListener('click', () => {
    settingsModal?.classList.remove('open');
    switchTab('libraries');
  });
  document.getElementById('btn-copy-primary-path')?.addEventListener('click', (e) => {
    if (state.primaryLocation?.path) copyText(state.primaryLocation.path, e.currentTarget, '.copy-label');
  });

  document.getElementById('btn-save-settings')?.addEventListener('click', async () => {
    await postJson('/api/settings', {
      max_workers: parseInt(document.getElementById('set-workers').value, 10),
      hf_token: document.getElementById('set-hf-token').value.trim(),
      use_mirror: document.getElementById('set-use-mirror').checked,
    });
    settingsModal?.classList.remove('open');
    await Promise.all([refreshSettings(), refreshCatalog()]);
  });

  document.getElementById('btn-inline-save-settings')?.addEventListener('click', async () => {
    const msgEl = document.getElementById('inline-settings-msg');
    await postJson('/api/settings', {
      max_workers: parseInt(document.getElementById('inline-workers').value, 10),
      hf_token: document.getElementById('inline-hf-token').value.trim(),
      use_mirror: document.getElementById('inline-use-mirror').checked,
    });
    setMsg(msgEl, '✓ Settings saved to settings.json & hf_token.txt');
    await Promise.all([refreshSettings(), refreshCatalog()]);
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') settingsModal?.classList.remove('open');
  });
}
