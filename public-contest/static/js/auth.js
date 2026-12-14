import { initializeTheme } from './theme.js';

initializeTheme();

for (const toggle of document.querySelectorAll('.auth-password button[aria-controls]')) {
    const password = document.getElementById(toggle.getAttribute('aria-controls'));
    if (!password) continue;
    toggle.hidden = false;
    toggle.addEventListener('click', () => {
        const visible = password.type === 'password';
        password.type = visible ? 'text' : 'password';
        toggle.setAttribute('aria-label', visible ? 'パスワードを隠す' : 'パスワードを表示');
    });
}
