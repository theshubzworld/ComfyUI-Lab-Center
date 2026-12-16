import {
  applyTheme,
  switchTab,
  refreshCatalog,
  refreshLabInfo,
  refreshSettings,
} from './store.js';
import { initLaunchpad } from './launchpad.js';
import { initModels } from './models.js';
import { initLibraries } from './libraries.js';
import { initGallery, refreshGalleryCounts } from './gallery.js';
import { initUpdates, loadUpdatesFeed } from './updates.js';
import { initMaintenance } from './maintenance.js';

async function bootstrap() {
  // Theme init
  const currentTheme = document.documentElement.getAttribute('data-theme') || 'dark';
  applyTheme(currentTheme);
  document.getElementById('btn-theme-toggle')?.addEventListener('click', () => {
    const now = document.documentElement.getAttribute('data-theme') || 'dark';
    applyTheme(now === 'dark' ? 'light' : 'dark');
  });

  // Sidebar navigation
  document.querySelectorAll('.tab-item').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.getAttribute('data-tab')));
  });
  document.getElementById('topbar-target-pill')?.addEventListener('click', () => switchTab('libraries'));

  // Init feature workspaces
  initLaunchpad();
  initModels();
  initLibraries();
  initGallery();
  initUpdates();
  initMaintenance();

  // Initial state hydration (including silent background update check for sidebar badge)
  await Promise.all([refreshLabInfo(), refreshCatalog(), refreshSettings(), refreshGalleryCounts()]);
  loadUpdatesFeed(true).catch(() => {});

  // Lightweight background status polling (ComfyUI logs & live status)
  setInterval(refreshLabInfo, 4000);
}

document.addEventListener('DOMContentLoaded', bootstrap);
