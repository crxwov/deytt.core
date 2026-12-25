const sidebar = document.getElementById('sidebar');
const menu = document.getElementById('mobileMenuToggle');
const menuOverlay = document.getElementById('mobileMenuOverlay');
const mobile = matchMedia('(max-width: 980px)');
const content = document.getElementById('main-content');

function setMenu(open, restoreFocus = true) {
    sidebar.classList.toggle('open', open);
    sidebar.inert = mobile.matches && !open;
    content.inert = open;
    menuOverlay.classList.toggle('active', open);
    menu.setAttribute('aria-expanded', String(open));
    menu.setAttribute('aria-label', open ? 'закрыть меню' : 'открыть меню');
    document.body.classList.toggle('menu-open', open);
    if (open) sidebar.querySelector('.nav-item')?.focus();
    else if (restoreFocus) menu.focus();
}

setMenu(false, false);
mobile.addEventListener('change', () => setMenu(false, false));
menu.addEventListener('click', () => setMenu(!sidebar.classList.contains('open')));
menuOverlay.addEventListener('click', () => setMenu(false));

const themeButton = document.getElementById('themeToggle');
labelAdminTheme(themeButton);
themeButton.addEventListener('click', () => toggleAdminTheme(themeButton));

function getCsrfToken() {
    return document.querySelector('meta[name="csrf-token"]')?.content || '';
}

function confirmAction(message, options = {}) {
    const dialog = document.getElementById('confirmOverlay');
    if (dialog.open) return Promise.resolve(false);
    document.getElementById('confirmTitle').textContent = options.title || 'подтвердить действие?';
    document.getElementById('confirmMessage').textContent = message;
    document.getElementById('confirmAccept').textContent = options.acceptLabel || 'подтвердить';
    dialog.returnValue = 'cancel';
    dialog.showModal();
    return new Promise(resolve => {
        dialog.addEventListener('close', () => resolve(dialog.returnValue === 'accept'), { once: true });
    });
}

const command = document.getElementById('commandOverlay');
const commandInput = document.getElementById('commandInput');
const commandItems = [...command.querySelectorAll('.command-item')];

function filterCommands() {
    const query = commandInput.value.trim().toLowerCase();
    for (const item of commandItems) {
        item.hidden = ![item.textContent, item.dataset.keywords].join(' ').toLowerCase().includes(query);
    }
    document.getElementById('commandEmpty').hidden = commandItems.some(item => !item.hidden);
}

function openCommandPalette() {
    if (command.open || document.getElementById('confirmOverlay').open) return;
    if (mobile.matches) setMenu(false, false);
    commandInput.value = '';
    filterCommands();
    command.showModal();
    commandInput.focus();
}

commandInput.addEventListener('input', filterCommands);
command.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
        event.preventDefault();
        command.close();
    }
});
commandInput.addEventListener('keydown', event => {
    if (event.key === 'ArrowDown') {
        event.preventDefault();
        commandItems.find(item => !item.hidden)?.focus();
    }
});
document.getElementById('commandClose').addEventListener('click', () => command.close());
document.getElementById('commandTrigger').addEventListener('click', openCommandPalette);
document.addEventListener('keydown', event => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        openCommandPalette();
    }
    if (event.key === 'Escape' && sidebar.classList.contains('open')) setMenu(false);
});

const params = new URLSearchParams(location.search);
if (params.has('error')) showToast(params.get('error'), 'error');
else if (params.has('success')) showToast('операция выполнена', 'success');

    /* ========== Toast Notifications ========== */
    function showToast(message, type) {
        type = type || 'info';
        var container = document.getElementById('toastContainer');
        var toast = document.createElement('div');
        toast.className = 'toast ' + type;
        toast.setAttribute('role', 'status');

        var icons = {
            success: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg>',
            error: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="15" y1="9" x2="9" y2="15"></line><line x1="9" y1="9" x2="15" y2="15"></line></svg>',
            warning: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"></path><line x1="12" y1="9" x2="12" y2="13"></line><line x1="12" y1="17" x2="12.01" y2="17"></line></svg>',
            info: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="16" x2="12" y2="12"></line><line x1="12" y1="8" x2="12.01" y2="8"></line></svg>'
        };

        toast.insertAdjacentHTML('afterbegin', icons[type] || icons.info);
        var toastMessage = document.createElement('span');
        toastMessage.textContent = String(message || '');
        toast.appendChild(toastMessage);
        var closeToast = document.createElement('button');
        closeToast.type = 'button';
        closeToast.className = 'toast-dismiss';
        closeToast.setAttribute('aria-label', 'Закрыть уведомление');
        closeToast.textContent = '×';
        toast.appendChild(closeToast);
        container.appendChild(toast);

        var closed = false;
        function dismissToast() {
            if (closed) return;
            closed = true;
            toast.classList.remove('show');
            setTimeout(function() { toast.remove(); }, 300);
        }
        closeToast.addEventListener('click', dismissToast);

        /* Swipe Toast: local gesture only, bounded to this toast. */
        var swipeStartX = null;
        var swipePointerId = null;
        toast.addEventListener('pointerdown', function(event) {
            if (event.target.closest('button')) return;
            swipeStartX = event.clientX;
            swipePointerId = event.pointerId;
            toast.classList.add('is-swiping');
            toast.setPointerCapture(event.pointerId);
        });
        toast.addEventListener('pointermove', function(event) {
            if (swipePointerId !== event.pointerId || swipeStartX === null) return;
            var offset = event.clientX - swipeStartX;
            if (Math.abs(offset) > 4) toast.style.transform = 'translateX(' + offset + 'px)';
        });
        function finishSwipe(event) {
            if (swipePointerId !== event.pointerId) return;
            var offset = swipeStartX === null ? 0 : event.clientX - swipeStartX;
            swipeStartX = null;
            swipePointerId = null;
            toast.classList.remove('is-swiping');
            toast.style.transform = '';
            if (Math.abs(offset) > 82) dismissToast();
        }
        toast.addEventListener('pointerup', finishSwipe);
        toast.addEventListener('pointercancel', finishSwipe);

        requestAnimationFrame(function() {
            requestAnimationFrame(function() {
                toast.classList.add('show');
            });
        });

        setTimeout(dismissToast, 4000);
    }

    /* Hold confirmation protects destructive actions from accidental clicks. */
    (function initMotionPrimitives() {
        var holds = new WeakMap();
        function stopHold(button, event) {
            var state = holds.get(button);
            if (!state || (event && state.pointerId !== event.pointerId)) return;
            holds.delete(button);
            button.classList.remove('is-holding');
            var progress = button.querySelector('.hold-progress');
            if (progress) progress.style.width = '0%';
            if (state.ready) button.dataset.holdPassed = 'true';
        }
        document.addEventListener('pointerdown', function(event) {
            var button = event.target.closest('[data-hold-button]');
            if (!button || button.disabled) return;
            var state = {pointerId: event.pointerId, started: performance.now(), ready: false};
            holds.set(button, state);
            button.setPointerCapture(event.pointerId);
            button.classList.add('is-holding');
            var progress = button.querySelector('.hold-progress');
            function tick(now) {
                if (holds.get(button) !== state) return;
                var ratio = Math.min(1, (now - state.started) / 680);
                if (progress) progress.style.width = (ratio * 100) + '%';
                if (ratio >= 1) { state.ready = true; return; }
                requestAnimationFrame(tick);
            }
            requestAnimationFrame(tick);
        }, true);
        document.addEventListener('pointerup', function(event) {
            var button = event.target.closest('[data-hold-button]');
            if (button) stopHold(button, event);
        }, true);
        document.addEventListener('pointercancel', function(event) {
            var button = event.target.closest('[data-hold-button]');
            if (button) stopHold(button, event);
        }, true);
        document.addEventListener('click', function(event) {
            var button = event.target.closest('[data-hold-button]');
            if (!button || event.detail === 0 || button.dataset.holdPassed === 'true') {
                if (button) delete button.dataset.holdPassed;
                return;
            }
            event.preventDefault();
            event.stopImmediatePropagation();
            showToast('удерживай кнопку, чтобы продолжить', 'warning');
        }, true);
    }());
