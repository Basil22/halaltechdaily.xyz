(() => {
    const originalFetch = window.fetch.bind(window);
    const csrfToken = () => document.querySelector('meta[name="csrf-token"]')?.content || '';
    document.addEventListener('submit', (event) => {
        const form = event.target;
        const action = new URL(form.action || window.location.href, window.location.href);
        if ((action.pathname === '/admin' || action.pathname.startsWith('/admin/')) && !form.elements.csrf_token) {
            const input = document.createElement('input');
            input.type = 'hidden';
            input.name = 'csrf_token';
            input.value = csrfToken();
            form.appendChild(input);
        }
    });
    window.fetch = (input, init = {}) => {
        const request = input instanceof Request ? input : null;
        const url = new URL(request ? request.url : input, window.location.href);
        const method = String(init.method || (request && request.method) || 'GET').toUpperCase();
        if (method !== 'GET' && (url.pathname === '/admin' || url.pathname.startsWith('/admin/') || url.pathname.startsWith('/api/admin/'))) {
            const headers = new Headers(init.headers || (request && request.headers) || {});
            headers.set('X-CSRF-Token', csrfToken());
            init = {...init, headers};
        }
        return originalFetch(input, init);
    };
})();
