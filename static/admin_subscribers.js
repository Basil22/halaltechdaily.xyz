/* Refresh only dynamic panels; preserve filters, report page and email visibility. */
(() => {
    const panel = document.getElementById('subscriber-panel');
    const status = document.getElementById('resend-status');
    const feedback = new Map();
    let showEmails = false;
    let refreshing = false;
    let sending = false;
    let job = null;
    let reportPage = 1;
    let reportPages = 1;
    let running = false;
    let reportLoading = false;
    let starting = false;
    let lastReportStatus = null;
    let reportVersion = 0;
    let historySignature = null;
    let hasHistory = false;
    let retryReport = true;
    const readableTime = value => value ? ` Next eligible: ${new Date(value * 1000).toLocaleString()}.` : '';

    function restorePanel() {
        panel.querySelectorAll('.email-cell').forEach(cell => {
            cell.textContent = showEmails && cell.dataset.email ? cell.dataset.email : cell.dataset.masked;
        });
        const toggle = document.getElementById('email-toggle');
        if (toggle) toggle.textContent = showEmails ? 'Hide emails' : 'Show emails';
        panel.querySelectorAll('[data-feedback]').forEach(el => {
            if (feedback.has(el.dataset.feedback)) el.textContent = feedback.get(el.dataset.feedback);
        });
        const bulk = document.getElementById('resend-all-btn');
        if (bulk) bulk.disabled = running || starting;
    }

    function editingPageSize() {
        const select = document.getElementById('subscriber-page-size');
        return select && (document.activeElement === select || select.value !== select.dataset.appliedSize);
    }

    async function refreshSubscribers() {
        if (refreshing || sending || document.hidden || editingPageSize()) return;
        refreshing = true;
        try {
            const res = await fetch('/admin/subscriber-table' + location.search, {cache: 'no-store'});
            if (!res.ok) return;
            const body = await res.json();
            // Do not replace a row while its send request is in flight.
            if (sending || editingPageSize()) return;
            const active = document.activeElement;
            const focusId = active && panel.contains(active) ? active.id : null;
            panel.innerHTML = body.html;
            for (const key of ['confirmed', 'pending', 'total']) {
                document.getElementById(key + '-count').textContent = body[key];
            }
            restorePanel();
            if (focusId) document.getElementById(focusId)?.focus({preventScroll: true});
        } catch (_) { /* Keep the last usable table on temporary network failure. */ }
        finally { refreshing = false; }
    }

    async function loadReport() {
        if (reportLoading || starting || document.hidden) return;
        reportLoading = true;
        const version = reportVersion;
        try {
            const params = new URLSearchParams({page: reportPage});
            if (job) params.set('job_id', job);
            const res = await fetch('/api/admin/resend-status?' + params, {cache: 'no-store'});
            if (!res.ok) throw new Error('Could not refresh resend results.');
            const body = await res.json();
            if (version !== reportVersion) return;
            retryReport = false;
            job = body.id || null;
            const history = document.getElementById('resend-job');
            hasHistory = body.jobs.length > 0;
            const signature = JSON.stringify(body.jobs.map(entry => [entry.id, entry.status, entry.started_at]));
            // Keep an open native picker intact, and avoid replacing its options
            // on every poll when the history has not changed.
            if (signature !== historySignature && document.activeElement !== history) {
                history.replaceChildren();
                if (!hasHistory) {
                    const option = document.createElement('option');
                    option.value = '';
                    option.textContent = 'No resend history yet';
                    history.append(option);
                }
                for (const entry of body.jobs) {
                    const option = document.createElement('option');
                    option.value = entry.id;
                    option.textContent = `${new Date(entry.started_at * 1000).toLocaleString()} — ${entry.status}`;
                    history.append(option);
                }
                historySignature = signature;
            }
            if (history.value !== (job || '')) history.value = job || '';
            history.disabled = !hasHistory || starting;
            running = body.status === 'running';
            reportPage = body.page;
            reportPages = body.pages;
            status.textContent = body.message + (body.total !== undefined
                ? ` Accepted by provider: ${body.accepted}; skipped: ${body.skipped}; failed: ${body.failed}; not attempted: ${body.unattempted}.` : '');
            const progress = document.getElementById('resend-progress');
            progress.hidden = body.total === undefined;
            if (!progress.hidden) {
                const done = body.accepted + body.failed + body.skipped;
                document.getElementById('resend-done').textContent = `Done ${done} of ${body.total}`;
                const bar = document.getElementById('resend-progress-bar');
                bar.max = Math.max(1, body.total);
                bar.value = done;
                for (const [name, value] of Object.entries({sent: body.accepted, failed: body.failed,
                    skipped: body.skipped, remaining: body.unattempted})) {
                    document.getElementById('resend-' + name).textContent = value;
                }
            }
            const tbody = document.getElementById('resend-results');
            tbody.replaceChildren();
            for (const item of body.items) {
                const row = document.createElement('tr');
                const hidden = !showEmails && item.email ? item.email.replace(/^(.{1,2}).*(@.*)$/, '$1***$2') : item.email;
                for (const value of [hidden || `Subscriber #${item.subscriber_id} (removed)`,
                    item.state === 'accepted' ? 'Accepted by provider' : item.state,
                    item.message + readableTime(item.next_eligible_at)]) {
                    const td = document.createElement('td');
                    td.textContent = value;
                    row.append(td);
                }
                tbody.append(row);
            }
            const hasItems = body.items.length > 0;
            const empty = document.getElementById('resend-empty');
            empty.hidden = hasItems;
            empty.textContent = !hasHistory
                ? 'No confirmation resends yet. Results will appear here after a resend job starts.'
                : 'This resend job has no recipients to display.';
            document.getElementById('resend-details').hidden = !hasItems;
            document.getElementById('report-pagination').hidden = !hasItems || reportPages <= 1;
            document.getElementById('report-page').textContent = `Results page ${reportPage} of ${reportPages}`;
            document.getElementById('report-prev').disabled = reportPage <= 1;
            document.getElementById('report-next').disabled = reportPage >= reportPages;
            const retry = document.getElementById('retry-failed');
            const resume = document.getElementById('resume-remaining');
            if (retry) { retry.hidden = !body.failed || running; retry.disabled = starting; }
            if (resume) { resume.hidden = !body.unattempted || running; resume.disabled = starting; }
            restorePanel();
            if (lastReportStatus === 'running' && !running) refreshSubscribers();
            lastReportStatus = body.status;
        } catch (_) {
            if (version !== reportVersion) return;
            retryReport = true;
            status.textContent = 'Could not refresh resend results. Retrying automatically; any counts shown are from the last update.';
            if (historySignature === null) {
                const history = document.getElementById('resend-job');
                const placeholder = document.createElement('option');
                placeholder.value = '';
                placeholder.textContent = 'Resend history unavailable';
                history.replaceChildren();
                history.append(placeholder);
                history.disabled = true;
            }
        }
        finally {
            reportLoading = false;
            if (version !== reportVersion) loadReport();
        }
    }

    async function startJob(mode) {
        if (starting || running) return;
        starting = true;
        reportVersion++;
        status.textContent = 'Starting resend job…';
        document.getElementById('resend-progress').hidden = true;
        document.getElementById('resend-report').scrollIntoView({block: 'nearest'});
        restorePanel();
        for (const id of ['retry-failed', 'resume-remaining']) {
            const button = document.getElementById(id);
            if (button) button.disabled = true;
        }
        try {
            const res = await fetch('/api/admin/resend-all-pending', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({mode, job_id: job})
            });
            const body = await res.json();
            if (body.job_id) { job = body.job_id; reportVersion++; }
            if (!res.ok) throw new Error(body.error || 'Could not start resend job.');
            reportPage = 1;
            running = true;
        } catch (err) { status.textContent = err.message || 'Could not start resend job.'; }
        finally {
            starting = false; restorePanel();
            document.getElementById('resend-job').disabled = !hasHistory;
            for (const id of ['retry-failed', 'resume-remaining']) {
                const button = document.getElementById(id);
                if (button) button.disabled = false;
            }
            if (running) loadReport();
        }
    }

    panel.addEventListener('click', async event => {
        const button = event.target.closest('button');
        if (!button) return;
        if (button.id === 'email-toggle') {
            showEmails = !showEmails; restorePanel(); loadReport(); return;
        }
        if (button.id === 'resend-all-btn') { startJob('all'); return; }
        if (!button.matches('.resend-one') || sending) return;
        sending = true;
        button.disabled = true;
        const id = button.dataset.id;
        const el = panel.querySelector(`[data-feedback="${id}"]`);
        el.textContent = 'Sending…';
        let refresh = false;
        try {
            const res = await fetch('/api/admin/resend-confirmation', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({subscriber_id: Number(id)})
            });
            const body = await res.json();
            feedback.set(id, (body.message || body.error || 'Could not send confirmation.') + readableTime(body.next_eligible_at));
            refresh = body.code === 'already_confirmed' || body.code === 'removed';
            if (refresh) status.textContent = feedback.get(id);
        } catch (_) { feedback.set(id, 'Could not contact the server. Refresh status before trying again.'); }
        finally {
            sending = false; button.disabled = false; restorePanel();
            if (refresh) refreshSubscribers();
        }
    });
    document.getElementById('retry-failed')?.addEventListener('click', () => startJob('failed'));
    document.getElementById('resume-remaining')?.addEventListener('click', () => startJob('remaining'));
    document.getElementById('report-prev').addEventListener('click', () => { reportPage = Math.max(1, reportPage - 1); loadReport(); });
    document.getElementById('report-next').addEventListener('click', () => { reportPage = Math.min(reportPages, reportPage + 1); loadReport(); });
    document.getElementById('resend-job').addEventListener('change', event => {
        job = event.target.value; reportPage = 1; lastReportStatus = null; reportVersion++; loadReport();
    });
    document.getElementById('resend-job').addEventListener('blur', loadReport);
    window.addEventListener('focus', () => { refreshSubscribers(); loadReport(); });
    document.addEventListener('visibilitychange', () => { if (!document.hidden) { refreshSubscribers(); loadReport(); } });
    setInterval(refreshSubscribers, 15000);
    setInterval(() => { if (!starting && (running || retryReport)) loadReport(); }, 2000);
    loadReport();
})();
