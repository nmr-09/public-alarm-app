/** Theme toggle behavior. */

export function initializeTheme() {
    const themeButton = document.getElementById('theme-toggle-btn');
    if (!themeButton) return;

    function updateButton(dark) {
        themeButton.setAttribute('aria-pressed', String(dark));
        if (!themeButton.hasAttribute('data-theme-icons')) {
            themeButton.innerText = dark ? '☀️' : '🌙';
        }
    }
    updateButton(document.documentElement.classList.contains('dark-mode'));

    themeButton.addEventListener('click', () => {
        const dark = document.documentElement.classList.toggle('dark-mode');
        updateButton(dark);
        localStorage.setItem('theme', dark ? 'dark' : 'light');
    });
}
