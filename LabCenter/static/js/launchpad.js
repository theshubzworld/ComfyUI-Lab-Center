import { state, on, postJson, switchTab, refreshLabInfo, refreshCatalog, copyText } from './store.js';

let lastConsoleText = '';
let consoleAutoFollow = true;

function isNearBottom(el) {
  if (!el) return true;
  return el.scrollHeight - el.scrollTop - el.clientHeight <= 32;
}

function updateFollowBtn() {
  const btn = document.getElementById('btn-console-follow');
  if (!btn) return;
  btn.classList.toggle('paused', !consoleAutoFollow);
  btn.textContent = consoleAutoFollow ? 'Following Bottom' : 'Scroll Paused · Jump to Bottom ↓';
}

function renderLabInfo(info) {
  if (!info) return;
  const elVer = document.getElementById('hdr-version');
  const elRoot = document.getElementById('lab-root-label');
  const elStatus = document.getElementById('lab-comfy-status');
  const elGpu = document.getElementById('spec-gpu');
  const elVram = document.getElementById('spec-vram');
  const elRam = document.getElementById('spec-ram');
  const elDisk = document.getElementById('spec-disk');
  const elExtraBadge = document.getElementById('lab-extra-badge');
  const elExtraList = document.getElementById('lab-extra-list');
  const elConsole = document.getElementById('lab-console-out');

  if (elVer && info.version) elVer.textContent = info.version;
  if (elRoot) elRoot.textContent = info.lab_root || '';
  if (info.gpu) {
    if (elGpu) {
      elGpu.textContent = info.gpu.name || 'Not detected';
      elGpu.title = info.gpu.name || '';
    }
    if (elVram) elVram.textContent = info.gpu.vram_gb ? `${info.gpu.vram_gb} GB` : '—';
  }
  if (elRam) elRam.textContent = info.ram_gb ? `${info.ram_gb} GB` : '—';
  if (elDisk && info.disk) {
    elDisk.textContent = `${info.disk.drive} ${info.disk.free_gb} GB free`;
    elDisk.title = `${info.disk.free_gb} GB free / ${info.disk.total_gb} GB total`;
  }

  if (info.extra_paths) {
    const ep = info.extra_paths;
    const count = ep.linked_count || 0;
    if (elExtraBadge) {
      elExtraBadge.textContent = count > 0 ? `Auto-Synced (${count})` : 'Local Only';
      elExtraBadge.classList.toggle('running', count > 0);
    }
    if (elExtraList) {
      if (count > 0 && Array.isArray(ep.linked_paths)) {
        elExtraList.innerHTML = ep.linked_paths
          .map(
            (item) =>
              `<div class="lab-extra-item"><span class="lab-extra-name">${item.name}</span><span class="lab-extra-path">${item.path}</span></div>`,
          )
          .join('');
      } else {
        elExtraList.innerHTML =
          '<span class="hint">No external libraries linked yet. Add folders in Model Libraries to share them with ComfyUI.</span>';
      }
    }
  }

  if (info.comfyui) {
    const c = info.comfyui;
    if (elStatus) {
      if (c.running && c.managed) {
        elStatus.textContent = `Running (${c.mode} · PID ${c.pid})`;
      } else if (c.running && c.external) {
        elStatus.textContent = 'Running (External :8188)';
      } else {
        elStatus.textContent = 'Stopped';
      }
      elStatus.classList.toggle('running', Boolean(c.running));
    }

    if (elConsole && Array.isArray(c.logs) && c.logs.length > 0) {
      const nextText = c.logs.join('\n');
      if (nextText !== lastConsoleText) {
        const shouldStick = consoleAutoFollow && isNearBottom(elConsole);
        const prevTop = elConsole.scrollTop;
        elConsole.textContent = nextText;
        lastConsoleText = nextText;
        if (shouldStick) {
          elConsole.scrollTop = elConsole.scrollHeight;
        } else {
          elConsole.scrollTop = prevTop;
          consoleAutoFollow = false;
          updateFollowBtn();
        }
      }
    }
  }
}

function renderReadiness(cat) {
  if (!cat) return;
  const total = cat.total_models || 0;
  const ready = cat.ready_count || 0;
  const wfCount = cat.total_workflows || 0;
  const pct = total > 0 ? Math.min(100, Math.round((ready / total) * 100)) : 0;

  const elSub = document.getElementById('lab-readiness-sub');
  const elFill = document.getElementById('lab-readiness-fill');
  const elCount = document.getElementById('lab-readiness-count');
  const elGb = document.getElementById('lab-readiness-gb');

  if (elSub) elSub.textContent = `${wfCount} workflow packs indexed across ${state.locations.length} model library folder(s)`;
  if (elFill) elFill.style.width = `${pct}%`;
  if (elCount) elCount.textContent = `${ready} / ${total} models ready (${pct}%)`;
  if (elGb) elGb.textContent = `${cat.ready_gb || 0} / ${cat.total_size_gb || 0} GB`;
}

export function initLaunchpad() {
  const elConsole = document.getElementById('lab-console-out');

  on('labinfo:updated', renderLabInfo);
  on('catalog:updated', renderReadiness);

  elConsole?.addEventListener('scroll', () => {
    const atBottom = isNearBottom(elConsole);
    if (atBottom !== consoleAutoFollow) {
      consoleAutoFollow = atBottom;
      updateFollowBtn();
    }
  });

  document.getElementById('btn-console-follow')?.addEventListener('click', () => {
    if (!elConsole) return;
    consoleAutoFollow = true;
    elConsole.scrollTop = elConsole.scrollHeight;
    updateFollowBtn();
  });

  document.getElementById('btn-console-copy')?.addEventListener('click', (e) => {
    copyText(elConsole?.textContent || '', e.currentTarget);
  });

  document.getElementById('btn-console-expand')?.addEventListener('click', (e) => {
    const box = document.getElementById('lab-terminal-box');
    if (!box) return;
    const expanded = box.classList.toggle('expanded');
    e.currentTarget.textContent = expanded ? 'Compact' : 'Expand';
  });

  document.getElementById('btn-lab-refresh')?.addEventListener('click', () => {
    refreshLabInfo();
    refreshCatalog();
  });

  document.getElementById('btn-lab-start-sage')?.addEventListener('click', async () => {
    consoleAutoFollow = true;
    lastConsoleText = '';
    updateFollowBtn();
    const res = await postJson('/api/lab/start', { sage: true });
    if (!res.success && elConsole) elConsole.textContent = res.error || 'Failed to start ComfyUI';
    await refreshLabInfo();
  });

  document.getElementById('btn-lab-start-std')?.addEventListener('click', async () => {
    consoleAutoFollow = true;
    lastConsoleText = '';
    updateFollowBtn();
    const res = await postJson('/api/lab/start', { sage: false });
    if (!res.success && elConsole) elConsole.textContent = res.error || 'Failed to start ComfyUI';
    await refreshLabInfo();
  });

  const doRestart = async (btn) => {
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Restarting...';
    }
    consoleAutoFollow = true;
    lastConsoleText = '';
    updateFollowBtn();
    try {
      await postJson('/api/lab/restart', {});
      await refreshLabInfo();
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = btn.id === 'btn-banner-restart-comfy' ? 'Restart ComfyUI Now' : 'Restart';
      }
    }
  };

  document.getElementById('btn-lab-restart')?.addEventListener('click', (e) => doRestart(e.currentTarget));
  document.getElementById('btn-banner-restart-comfy')?.addEventListener('click', (e) => doRestart(e.currentTarget));

  document.getElementById('btn-lab-stop')?.addEventListener('click', async () => {
    await postJson('/api/lab/stop', {});
    await refreshLabInfo();
  });

  document.querySelectorAll('[data-open-folder]').forEach((btn) => {
    btn.addEventListener('click', () => {
      postJson('/api/lab/open-folder', { key: btn.getAttribute('data-open-folder') });
    });
  });

  document.getElementById('btn-jump-models')?.addEventListener('click', () => switchTab('models', 'packs'));
  document.getElementById('btn-extra-manage')?.addEventListener('click', () => switchTab('libraries'));
  document.getElementById('btn-jump-doctor')?.addEventListener('click', () => {
    switchTab('maintenance');
    document.getElementById('btn-run-doctor')?.click();
  });
}
