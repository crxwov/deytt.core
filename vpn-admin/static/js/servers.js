(function () {
    var form = document.getElementById('serverForm');
    var button = document.getElementById('provisionBtn');
    var fingerprint = '';
    var slug = document.getElementById('slug');
    if (slug) slug.addEventListener('input', function (event) {
        document.getElementById('domainPreview').textContent = event.target.value || 'region';
    });

    function payload(includePassword) {
        var data = Object.fromEntries(new FormData(form).entries());
        data.ssh_port = Number(data.ssh_port);
        data.fingerprint = fingerprint;
        if (!includePassword) delete data.password;
        return data;
    }

    async function post(url, body) {
        var response = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json','X-CSRF-Token':getCsrfToken()}, body:JSON.stringify(body)});
        var data = await response.json();
        if (!response.ok) throw new Error(data.error || 'операция не выполнена');
        return data;
    }

    var serviceStatusLabels = {active: 'работает', inactive: 'остановлен', failed: 'ошибка', unknown: 'нет данных'};

    function renderServices(card, data) {
        var mode = card.querySelector('[data-service-mode]');
        if (mode) mode.textContent = data.mode === 'ssh' ? 'SSH-проверка' : 'контроль не настроен';
        (data.services || []).forEach(function (service) {
            var row = card.querySelector('[data-service-id="' + service.id + '"]');
            if (!row) return;
            var state = row.querySelector('[data-service-state]');
            if (state) {
                state.textContent = serviceStatusLabels[service.status] || 'нет данных';
                state.className = 'service-state ' + (service.status || 'unknown');
                if (service.detail) state.title = service.detail;
            }
            var restart = row.querySelector('.service-restart');
            if (restart) restart.disabled = data.mode !== 'ssh' || service.status === 'unknown';
        });
    }

    async function refreshServices(card) {
        var serverId = card.dataset.serverId;
        if (!serverId || serverId === 'None') return;
        try {
            var response = await fetch('/admin/api/servers/' + encodeURIComponent(serverId) + '/services');
            var data = await response.json();
            if (!response.ok) throw new Error(data.error || 'не удалось проверить сервисы');
            renderServices(card, data);
        } catch (error) {
            var mode = card.querySelector('[data-service-mode]');
            if (mode) mode.textContent = 'проверка недоступна';
            card.querySelectorAll('.service-restart').forEach(function (button) { button.disabled = true; });
        }
    }

    async function pollServerRestart(card, button, jobId) {
        var serverId = card.dataset.serverId;
        var status = card.querySelector('[data-service-operation-status]');
        while (true) {
            var response = await fetch('/admin/api/servers/' + encodeURIComponent(serverId) + '/operations/' + encodeURIComponent(jobId));
            var job = await response.json();
            if (!response.ok) throw new Error(job.error || 'не удалось получить результат задания');
            if (status) status.textContent = job.step || 'перезапуск выполняется';
            if (job.status === 'ready') {
                if (status) status.textContent = 'перезапуск подтверждён';
                showToast('сервис работает', 'success');
                await refreshServices(card);
                button.disabled = false;
                return;
            }
            if (job.status !== 'queued' && job.status !== 'running') {
                if (status) status.textContent = job.error || job.step || 'состояние не подтверждено';
                showToast(job.error || 'перезапуск не подтверждён', 'error');
                await refreshServices(card);
                button.disabled = false;
                return;
            }
            await new Promise(function (resolve) { setTimeout(resolve, 1200); });
        }
    }

    async function restart(card, button) {
        var row = button.closest('[data-service-id]');
        var serverId = card.dataset.serverId;
        var serviceId = row && row.dataset.serviceId;
        if (!serverId || !serviceId || !confirm('Перезапустить сервис на этом сервере?')) return;
        button.disabled = true;
        try {
            var response = await fetch('/admin/api/servers/' + encodeURIComponent(serverId) + '/services/' + encodeURIComponent(serviceId) + '/restart', {
                method: 'POST', headers: {'X-CSRF-Token': getCsrfToken()}
            });
            var data = await response.json();
            if (response.status === 428 && data.step_up_url) {
                window.location.assign(data.step_up_url);
                return;
            }
            if (!response.ok) throw new Error(data.error || 'перезапуск не выполнен');
            await pollServerRestart(card, button, data.job_id);
        } catch (error) {
            showToast(error.message, 'error');
            button.disabled = false;
        }
    }

    async function refreshDns(panel, resumeJob) {
        var card = panel.closest('[data-server-id]');
        var serverId = card && card.dataset.serverId;
        var mode = panel.querySelector('[data-dns-mode]');
        var recordsBox = panel.querySelector('[data-dns-records]');
        var button = panel.querySelector('[data-dns-submit]');
        var status = panel.querySelector('[data-dns-status]');
        button.disabled = true;
        try {
            var response = await fetch('/admin/api/servers/' + encodeURIComponent(serverId) + '/dns');
            var data = await response.json();
            if (!response.ok) throw new Error(data.error || 'не удалось проверить DNS');
            panel.dataset.revision = data.revision;
            mode.textContent = 'состояние Cloudflare';
            recordsBox.replaceChildren();
            var valid = true;
            [data.edge_name, data.trojan_name].forEach(function (name) {
                var records = data.records[name] || [];
                var line = document.createElement('div');
                if (!records.length) {
                    line.textContent = name + ' · A-запись отсутствует';
                } else if (records.length !== 1 || records[0].type !== 'A') {
                    line.textContent = name + ' · конфликт записей, изменение заблокировано';
                    valid = false;
                } else {
                    var record = records[0];
                    line.textContent = name + ' → ' + record.content + ' · ' +
                        (record.proxied ? 'с прокси Cloudflare' : 'без прокси') + ' · TTL ' + record.ttl + ' с';
                }
                recordsBox.appendChild(line);
            });
            panel.dataset.valid = valid ? 'true' : 'false';
            var lastJob = data.last_job;
            var active = lastJob && (lastJob.status === 'queued' || lastJob.status === 'running');
            panel.dataset.jobActive = active ? 'true' : 'false';
            if (active) {
                status.textContent = lastJob.step || 'изменение DNS выполняется';
                if (resumeJob) await pollDnsJob(panel, lastJob.id);
                return;
            }
            if (lastJob && (lastJob.status === 'interrupted' || lastJob.status === 'verification_required')) {
                status.textContent = lastJob.error || 'сверьте обе записи перед повтором';
            }
            if (status && !status.textContent) status.textContent = '';
            button.disabled = !valid;
            var form = panel.querySelector('[data-dns-form]');
            if (form && !form.dataset.ready) {
                form.dataset.ready = 'true';
                form.addEventListener('submit', function (event) { event.preventDefault(); updateDns(panel); });
            }
        } catch (error) {
            mode.textContent = 'проверка недоступна';
            status.textContent = error.message;
            button.disabled = true;
        }
    }

    async function pollDnsJob(panel, jobId) {
        var card = panel.closest('[data-server-id]');
        var serverId = card.dataset.serverId;
        var button = panel.querySelector('[data-dns-submit]');
        var status = panel.querySelector('[data-dns-status]');
        button.disabled = true;
        while (true) {
            var response = await fetch('/admin/api/servers/' + encodeURIComponent(serverId) +
                '/dns/jobs/' + encodeURIComponent(jobId));
            var job = await response.json();
            if (!response.ok) throw new Error(job.error || 'не удалось получить результат DNS-задания');
            status.textContent = job.step || 'изменение DNS выполняется';
            if (job.status !== 'queued' && job.status !== 'running') {
                if (job.error) status.textContent = job.error;
                else if (job.status === 'ready') status.textContent = 'обе записи подтверждены в Cloudflare';
                else status.textContent = 'сверьте обе DNS-записи перед новым изменением';
                if (job.status === 'ready') showToast('обе DNS-записи обновлены', 'success');
                else showToast(job.error || 'состояние DNS требует проверки', 'error');
                await refreshDns(panel, false);
                return;
            }
            await new Promise(function (resolve) { setTimeout(resolve, 1400); });
        }
    }

    async function updateDns(panel) {
        var card = panel.closest('[data-server-id]');
        var serverId = card.dataset.serverId;
        var form = panel.querySelector('[data-dns-form]');
        var button = panel.querySelector('[data-dns-submit]');
        var status = panel.querySelector('[data-dns-status]');
        var address = form.elements.address.value.trim();
        if (!confirm('Изменить A-записи ' + panel.dataset.edgeName + ' и ' + panel.dataset.trojanName + ' на ' + address + '?')) return;
        button.disabled = true;
        status.textContent = 'сохраняю задание…';
        try {
            panel.dataset.jobActive = 'unknown';
            var response = await fetch('/admin/api/servers/' + encodeURIComponent(serverId) + '/dns', {
                method: 'POST',
                headers: {'Content-Type': 'application/json', 'X-CSRF-Token': getCsrfToken()},
                body: JSON.stringify({address: address, revision: panel.dataset.revision})
            });
            panel.dataset.jobActive = response.status === 202 ? 'true' : 'false';
            var data = await response.json();
            if (response.status === 428 && data.step_up_url) {
                window.location.assign(data.step_up_url);
                return;
            }
            if (response.status === 409) await refreshDns(panel, false);
            if (!response.ok) throw new Error(data.error || 'DNS не изменён');
            panel.dataset.jobActive = 'true';
            await pollDnsJob(panel, data.job_id);
        } catch (error) {
            status.textContent = error.message;
            showToast(error.message, 'error');
            button.disabled = panel.dataset.valid !== 'true' || panel.dataset.jobActive !== 'false';
        }
    }

    async function poll(jobId) {
        var box = document.getElementById('jobBox'); box.classList.add('visible');
        while (true) {
            var response = await fetch('/admin/api/servers/jobs/' + encodeURIComponent(jobId));
            var job = await response.json();
            document.getElementById('jobStep').textContent = job.step;
            document.getElementById('jobProgress').style.width = job.progress + '%';
            document.getElementById('jobPercent').textContent = job.progress + '%';
            document.getElementById('jobLog').innerHTML = (job.messages || []).map(function (line) { var item=document.createElement('div'); item.textContent='› '+line; return item.outerHTML; }).join('');
            if (job.status === 'ready') { showToast('сервер подключён', 'success'); setTimeout(function(){ location.reload(); }, 900); return; }
            if (job.status !== 'queued' && job.status !== 'running') {
                showToast(job.error || 'установка не завершена', 'error');
                button.disabled = false;
                button.textContent = job.status === 'failed' || job.status === 'interrupted'
                    ? 'повторить'
                    : 'проверить сервер';
                return;
            }
            await new Promise(function(resolve){ setTimeout(resolve, 1500); });
        }
    }

    if (form) form.addEventListener('submit', async function (event) {
        event.preventDefault(); button.disabled=true;
        try {
            if (!fingerprint) {
                button.textContent='получаю fingerprint…';
                var result = await post('/admin/api/servers/fingerprint', payload(false));
                fingerprint = result.fingerprint;
                document.getElementById('fingerprintValue').textContent = result.algorithm + ' · ' + fingerprint;
                document.getElementById('fingerprintBox').classList.add('visible');
                button.textContent='установить и подключить'; button.disabled=false; return;
            }
            if (!document.getElementById('fingerprintConfirmed').checked) throw new Error('подтвердите fingerprint сервера');
            button.textContent='запускаю…';
            var result = await post('/admin/api/servers/provision', payload(true));
            document.getElementById('password').value='';
            await poll(result.job_id);
        } catch (error) {
            showToast(error.message, 'error'); button.disabled=false;
            button.textContent = fingerprint ? 'установить и подключить' : 'проверить сервер';
        }
    });

    document.querySelectorAll('[data-server-id]').forEach(function (card) {
        refreshServices(card);
        card.querySelectorAll('.service-restart').forEach(function (restartButton) {
            restartButton.addEventListener('click', function () { restart(card, restartButton); });
        });
        var dnsPanel = card.querySelector('[data-dns-panel]');
        if (dnsPanel && dnsPanel.dataset) refreshDns(dnsPanel, true);
    });
})();
