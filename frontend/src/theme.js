const KEY = 'homelab-theme';
const BAR_COLOR = { day: '#cfe3f1', night: '#101a30' };

/** The sky follows the local clock in automatic mode. */
export function skyFor(mode, hour) {
  if (mode !== 'auto') return mode;
  if (hour >= 5 && hour < 7) return 'dawn';
  if (hour >= 7 && hour < 17) return 'day';
  if (hour >= 17 && hour < 19) return 'dusk';
  return 'night';
}

export function readThemeMode() {
  try {
    const saved = localStorage.getItem(KEY);
    if (['auto', 'day', 'night'].includes(saved)) return saved;
  } catch (_) { /* storage may be blocked */ }
  return 'night';
}

export function applyTheme(mode) {
  const sky = skyFor(mode, new Date().getHours());
  const theme = sky === 'day' || sky === 'dawn' ? 'day' : 'night';
  document.documentElement.dataset.theme = theme;
  document.documentElement.dataset.sky = sky;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', BAR_COLOR[theme]);
}

export function saveThemeMode(mode) {
  try { localStorage.setItem(KEY, mode); } catch (_) { /* applies to this visit only */ }
  applyTheme(mode);
}
