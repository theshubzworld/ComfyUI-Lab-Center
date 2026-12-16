// Shared state, API helpers, navigation & theme controller (single source of truth)

export const state = {
  activeTab: 'launchpad',
  activeModelsSubtab: 'packs',
  catalog: null,
  modelsByKey: {},
  workflowsByName: {},
  locations: [],
  primaryLocation: null,
  suggestions: [],
  yamlImports: [],
  labInfo: null,
  settings: { max_workers: 3, use_mirror: false, hf_token: '' },
  selectedModelKeys: new Set(),
  manuallySelectedModelKeys: new Set(),
  selectedWorkflowNames: new Set(),
  activeCategory: 'ALL',
  activeStatusFilter: 'ALL',
  searchQuery: '',
};

const listeners = new Map();

export function on(event, fn) {
  if (!listeners.has(event)) listeners.set(event, new Set());
  listeners.get(event).add(fn);
}

export function emit(event, payload) {
  const set = listeners.get(event);
  if (!set) return;
  set.forEach((fn) => {
    try {
      fn(payload);
    } catch (err) {
      console.error(`[LabCenter] listener error for ${event}:`, err);
    }
  });
}

export async function getJson(url) {
  const resp = await fetch(url);
  return resp.json();
}

export async function postJson(url, body = {}) {
  const resp = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  return resp.json();
}

export function escapeHtml(str) {
  if (!str) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

export function formatBytes(bytes) {
  const b = Number(bytes || 0);
  if (b >= 1024 ** 3) return `${(b / 1024 ** 3).toFixed(2)} GB`;
  if (b >= 1024 ** 2) return `${(b / 1024 ** 2).toFixed(1)} MB`;
  if (b >= 1024) return `${(b / 1024).toFixed(0)} KB`;
  return `${b} B`;
}

export function formatEta(seconds) {
  const s = Math.max(0, Math.floor(seconds || 0));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}m ${rem < 10 ? '0' : ''}${rem}s`;
}

export function setMsg(el, text, isErr = false) {
  if (!el) return;
  el.textContent = text || '';
  el.classList.toggle('err', Boolean(isErr));
}

export function copyText(text, btn, labelSelector = null) {
  if (!text) return;
  const flash = () => {
    if (!btn) return;
    const lbl = labelSelector ? btn.querySelector(labelSelector) : btn;
    const orig = lbl ? lbl.textContent : '';
    btn.classList.add('copied');
    if (lbl) lbl.textContent = '✓ Copied';
    setTimeout(() => {
      btn.classList.remove('copied');
      if (lbl) lbl.textContent = orig;
    }, 1600);
  };
  if (navigator.clipboard?.writeText) {
    navigator.clipboard.writeText(text).then(flash).catch(() => {
      fallbackCopy(text);
      flash();
    });
  } else {
    fallbackCopy(text);
    flash();
  }
}

function fallbackCopy(str) {
  try {
    const ta = document.createElement('textarea');
    ta.value = str;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    document.execCommand('copy');
    document.body.removeChild(ta);
  } catch (e) {}
}

const STUDIO_THEMES = {
  dark: { label: 'Carbon Dark', dot: '#8b5cf6' },
  espresso: { label: 'Midnight Espresso', dot: '#a78bfa' },
  paper: { label: 'Warm Paper', dot: '#7c3aed' },
  matcha: { label: 'Matcha Cream', dot: '#059669' },
};

export function applyTheme(theme) {
  let key = theme === 'light' ? 'paper' : theme;
  if (!STUDIO_THEMES[key]) key = 'dark';
  document.documentElement.setAttribute('data-theme', key);
  try {
    localStorage.setItem('comfylab-theme', key);
  } catch (e) {}
  const lbl = document.getElementById('theme-label');
  const dot = document.getElementById('active-theme-dot');
  if (lbl) lbl.textContent = STUDIO_THEMES[key].label;
  if (dot) dot.style.background = STUDIO_THEMES[key].dot;
  document.querySelectorAll('[data-theme-pick]').forEach((b) => {
    b.classList.toggle('active', b.getAttribute('data-theme-pick') === key);
  });
}

export function updateBottomBarVisibility() {
  const bar = document.getElementById('bottom-action-bar');
  const toolbar = document.getElementById('models-toolbar-wrap');
  const packsPresets = document.getElementById('packs-presets-wrap');
  const modelsFilters = document.getElementById('models-filters-wrap');

  const onModelsSelectable =
    state.activeTab === 'models' &&
    (state.activeModelsSubtab === 'packs' || state.activeModelsSubtab === 'all');

  if (toolbar) toolbar.style.display = onModelsSelectable ? 'flex' : 'none';
  if (packsPresets) packsPresets.style.display = state.activeModelsSubtab === 'packs' ? 'flex' : 'none';
  if (modelsFilters) modelsFilters.style.display = state.activeModelsSubtab === 'all' ? 'flex' : 'none';
  // Only show sticky bottom action bar when at least 1 model is selected
  if (bar) bar.style.display = onModelsSelectable && state.selectedModelKeys.size > 0 ? '' : 'none';
}

export function switchTab(tabId, subtabId = null) {
  state.activeTab = tabId;
  document.querySelectorAll('.tab-item').forEach((b) => {
    b.classList.toggle('active', b.getAttribute('data-tab') === tabId);
  });
  document.querySelectorAll('.tab-panel').forEach((p) => {
    p.classList.toggle('active', p.id === `tab-panel-${tabId}`);
  });
  if (tabId === 'models' && subtabId) {
    switchModelsSubtab(subtabId);
  } else {
    updateBottomBarVisibility();
  }
  window.scrollTo({ top: 0, behavior: 'smooth' });
  emit('tab:changed', { tabId, subtabId: state.activeModelsSubtab });
}

export function switchModelsSubtab(subtabId) {
  state.activeModelsSubtab = subtabId;
  document.querySelectorAll('#models-subtabs .subtab-btn').forEach((b) => {
    b.classList.toggle('active', b.getAttribute('data-subtab') === subtabId);
  });
  document.querySelectorAll('#tab-panel-models .subtab-panel').forEach((p) => {
    p.classList.toggle('active', p.id === `subpanel-${subtabId}`);
  });
  updateBottomBarVisibility();
  emit('subtab:changed', subtabId);
}

export async function refreshCatalog() {
  try {
    const [cat, locJson] = await Promise.all([
      getJson('/api/catalog'),
      getJson('/api/locations').catch(() => ({ suggestions: [], yaml_imports: [] })),
    ]);

    state.catalog = cat;
    state.modelsByKey = {};
    (cat.models || []).forEach((m) => {
      state.modelsByKey[m.key] = m;
    });
    state.workflowsByName = {};
    (cat.workflows || []).forEach((w) => {
      state.workflowsByName[w.name] = w;
    });
    state.locations = cat.locations || [];
    state.primaryLocation = cat.primary_location || null;
    state.suggestions = locJson.suggestions || [];
    state.yamlImports = locJson.yaml_imports || [];

    updateTopbarMetrics();
    emit('catalog:updated', cat);
  } catch (err) {
    console.error('[LabCenter] Failed to load catalog:', err);
  }
}

export async function refreshLabInfo() {
  try {
    const info = await getJson('/api/lab/info');
    state.labInfo = info;

    const banner = document.getElementById('yaml-dirty-banner');
    if (banner) {
      banner.style.display = info?.comfyui?.yaml_dirty ? '' : 'none';
    }
    const dot = document.getElementById('sidebar-comfy-dot');
    if (dot) {
      dot.classList.toggle('online', Boolean(info?.comfyui?.running));
    }

    emit('labinfo:updated', info);
  } catch (err) {
    console.error('[LabCenter] Failed to load lab info:', err);
  }
}

export async function refreshSettings() {
  try {
    const s = await getJson('/api/settings');
    state.settings = s;
    emit('settings:updated', s);
  } catch (err) {
    console.error('[LabCenter] Failed to load settings:', err);
  }
}

export function updateTopbarMetrics() {
  const cat = state.catalog;
  if (!cat) return;
  const disk = cat.disk || {};
  const elDrive = document.getElementById('hdr-drive');
  const elFree = document.getElementById('hdr-free-gb');
  const elTarget = document.getElementById('hdr-target-folder');
  const elNavModels = document.getElementById('badge-models-nav');
  const elLocBadge = document.getElementById('badge-loc-count');
  const elWfBadge = document.getElementById('badge-wf-count');
  const elModBadge = document.getElementById('badge-models-count');

  if (elDrive) elDrive.textContent = disk.drive || 'D:';
  if (elFree) elFree.textContent = `${disk.free_gb || 0} GB`;
  if (state.primaryLocation && elTarget) {
    const clean = (state.primaryLocation.name || 'ComfyUI Models').replace('(Primary Target)', '').trim();
    elTarget.textContent = clean;
    elTarget.title = state.primaryLocation.path;
  }
  if (elNavModels) elNavModels.textContent = cat.models ? cat.models.length : 0;
  if (elLocBadge) elLocBadge.textContent = state.locations.length;
  if (elWfBadge) elWfBadge.textContent = cat.workflows ? cat.workflows.length : 0;
  if (elModBadge) elModBadge.textContent = cat.models ? cat.models.length : 0;
}
