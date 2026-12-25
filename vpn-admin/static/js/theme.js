function applyAdminTheme(theme) {
    document.documentElement.dataset.theme = theme;
    document.querySelector('meta[name="theme-color"]').content = theme === 'light' ? '#edf1ed' : '#151b1d';
}

try {
    applyAdminTheme(localStorage.getItem('admin_theme_v5') === 'light' ? 'light' : 'dark');
} catch {
    applyAdminTheme('dark');
}

function toggleAdminTheme(button) {
    const theme = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
    applyAdminTheme(theme);
    try { localStorage.setItem('admin_theme_v5', theme); } catch {}
    labelAdminTheme(button);
    window.dispatchEvent(new Event('admin:themechange'));
}

function labelAdminTheme(button) {
    const label = document.documentElement.dataset.theme === 'light' ? 'тёмная тема' : 'светлая тема';
    button.setAttribute('aria-label', label);
    button.title = label;
}
