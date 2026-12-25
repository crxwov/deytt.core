const button = document.getElementById('loginThemeToggle');
labelAdminTheme(button);
button.addEventListener('click', () => toggleAdminTheme(button));

document.getElementById('loginForm')?.addEventListener('submit', () => {
    document.getElementById('submitBtn').disabled = true;
});
window.addEventListener('pageshow', () => {
    const submit = document.getElementById('submitBtn');
    if (submit) submit.disabled = false;
});
