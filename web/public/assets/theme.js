(() => {
    const root = document.documentElement;
    const storageKey = 'verilens-theme';

    const currentTheme = () => root.dataset.theme === 'midnight' ? 'midnight' : 'light';

    const updateControls = () => {
        const midnight = currentTheme() === 'midnight';
        document.querySelectorAll('[data-theme-toggle]').forEach(control => {
            const nextTheme = midnight ? 'light' : 'midnight';
            control.setAttribute('aria-pressed', midnight ? 'true' : 'false');
            control.setAttribute('aria-label', `Switch to ${nextTheme} mode`);
            const label = control.querySelector('[data-theme-label]');
            if (label) label.textContent = midnight ? 'Light' : 'Midnight';
        });
    };

    const setTheme = (theme, persist = true) => {
        const normalized = theme === 'midnight' ? 'midnight' : 'light';
        root.dataset.theme = normalized;
        root.style.colorScheme = normalized === 'midnight' ? 'dark' : 'light';
        if (persist) localStorage.setItem(storageKey, normalized);
        updateControls();
    };

    const initialize = () => {
        updateControls();
        document.querySelectorAll('[data-theme-toggle]').forEach(control => {
            control.addEventListener('click', () => {
                setTheme(currentTheme() === 'midnight' ? 'light' : 'midnight');
            });
        });
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initialize, { once: true });
    } else {
        initialize();
    }
})();
