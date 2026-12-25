(function () {
    const form = document.getElementById('notificationForm');
    const textField = document.getElementById('notificationText');
    const length = document.getElementById('notificationLength');
    const previewPanel = document.getElementById('notificationPreview');
    const previewButton = document.getElementById('previewButton');
    const editButton = document.getElementById('editButton');
    const sendButton = document.getElementById('sendButton');
    const status = document.getElementById('notificationStatus');
    const workspace = document.querySelector('.notifications-workspace');
    const jobPanel = document.getElementById('notificationJob');
    const jobStep = document.getElementById('jobStep');
    const jobProgress = document.getElementById('jobProgress');
    const jobSummary = document.getElementById('jobSummary');
    const csrf = document.querySelector('meta[name="csrf-token"]').content;
    let previewId = null;
    let jobId = null;

    function setStatus(message, isError) {
        status.textContent = message;
        status.dataset.state = isError ? 'error' : '';
    }

    async function request(path, method, payload) {
        const response = await fetch(path, {
            method: method,
            credentials: 'same-origin',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRF-Token': csrf
            },
            body: payload ? JSON.stringify(payload) : undefined
        });
        const data = await response.json().catch(function () { return {}; });
        if (response.status === 428 && data.step_up_url) {
            window.location.assign(data.step_up_url);
            return null;
        }
        if (!response.ok) {
            const error = new Error(data.error || 'запрос не выполнен');
            error.status = response.status;
            throw error;
        }
        return data;
    }

    function resetPreview() {
        previewId = null;
        previewPanel.hidden = true;
        workspace.classList.remove('has-preview');
        sendButton.disabled = true;
    }

    async function loadJob() {
        if (!jobId) return;
        jobPanel.hidden = false;
        try {
            const data = await request('/admin/api/notifications/jobs/' + encodeURIComponent(jobId), 'GET');
            if (!data) return;
            if (data.status === 'previewed') {
                sessionStorage.removeItem('deyttNotificationJob');
                jobId = null;
                jobPanel.hidden = true;
                textField.disabled = false;
                previewButton.disabled = false;
                sendButton.disabled = !previewId;
                setStatus(previewId
                    ? 'задание не создано · можно повторить подтверждение'
                    : 'предпросмотр не использован · составьте сообщение и проверьте аудиторию снова', true);
                return;
            }
            jobStep.textContent = data.step || 'отправка';
            jobProgress.value = data.progress;
            jobSummary.textContent = 'принято Telegram: ' + data.delivered_count + ' из ' + data.recipient_count
                + ' · без подтверждения: ' + data.unresolved_count;
            const finished = ['ready', 'partial', 'interrupted', 'failed', 'expired'].includes(data.status);
            if (!finished) {
                window.setTimeout(loadJob, 1500);
                return;
            }
            sessionStorage.removeItem('deyttNotificationJob');
            previewId = null;
            previewPanel.hidden = true;
            workspace.classList.remove('has-preview');
            sendButton.disabled = true;
            jobPanel.dataset.state = data.status === 'ready' ? '' : 'error';
            if (data.status === 'interrupted') {
                jobSummary.textContent = 'задание прервано. Часть сообщений могла быть доставлена; повтор может привести к дублям.';
            } else if (data.status === 'partial') {
                jobSummary.textContent += ' · повтор может привести к дублям';
            }
            if (data.status === 'ready') setStatus('отправка завершена', false);
            else if (data.status === 'partial') setStatus('часть отправок не подтверждена · повтор может привести к дублям', true);
            else if (data.status === 'interrupted') setStatus('отправка прервана · проверьте частичный результат', true);
            else setStatus('предпросмотр устарел · подготовьте новый', true);
            textField.disabled = false;
            previewButton.disabled = false;
        } catch (error) {
            jobStep.textContent = 'статус временно недоступен';
            jobSummary.textContent = error.message;
            jobPanel.dataset.state = 'error';
            window.setTimeout(loadJob, 3000);
        }
    }

    function updateLength() {
        length.textContent = textField.value.length + ' / 4096';
    }

    textField.addEventListener('input', function () {
        resetPreview();
        updateLength();
    });

    form.addEventListener('submit', async function (event) {
        event.preventDefault();
        const text = textField.value.trim();
        if (!text) {
            textField.focus();
            setStatus('напишите текст сообщения', true);
            return;
        }
        resetPreview();
        previewButton.disabled = true;
        textField.disabled = true;
        setStatus('считаем аудиторию…', false);
        try {
            const data = await request('/admin/api/notifications/preview', 'POST', {text: text});
            if (!data) return;
            previewId = data.preview_id;
            textField.value = text;
            document.getElementById('audienceCount').textContent = data.recipient_count.toLocaleString('ru-RU');
            document.getElementById('messagePreview').textContent = text;
            previewPanel.hidden = false;
            workspace.classList.add('has-preview');
            sendButton.disabled = false;
            setStatus('предпросмотр готов · действует 10 минут', false);
        } catch (error) {
            setStatus(error.message, true);
        } finally {
            textField.disabled = false;
            previewButton.disabled = false;
        }
    });

    editButton.addEventListener('click', function () {
        resetPreview();
        setStatus('черновик изменён · сделайте новый предпросмотр', false);
        textField.focus();
    });

    sendButton.addEventListener('click', async function () {
        if (!previewId || sendButton.disabled) return;
        const count = document.getElementById('audienceCount').textContent;
        if (!window.confirm('Отправить это сообщение ' + count + ' пользователям?')) return;
        const confirmedPreviewId = previewId;
        jobId = confirmedPreviewId;
        sessionStorage.setItem('deyttNotificationJob', jobId);
        sendButton.disabled = true;
        textField.disabled = true;
        previewButton.disabled = true;
        jobPanel.hidden = false;
        jobStep.textContent = 'проверяем подтверждение';
        setStatus('проверяем подтверждение…', false);
        try {
            const data = await request('/admin/api/notifications/send', 'POST', {
                preview_id: confirmedPreviewId,
                text: textField.value.trim()
            });
            if (!data) return;
            previewId = null;
            previewPanel.hidden = true;
            workspace.classList.remove('has-preview');
            jobId = data.job_id;
            sessionStorage.setItem('deyttNotificationJob', jobId);
            textField.disabled = true;
            previewButton.disabled = true;
            jobPanel.hidden = false;
            jobPanel.dataset.state = '';
            setStatus('отправка запущена', false);
            await loadJob();
        } catch (error) {
            if (error.status && error.status < 500) {
                sessionStorage.removeItem('deyttNotificationJob');
                jobId = null;
                jobPanel.hidden = true;
                textField.disabled = false;
                previewButton.disabled = false;
                sendButton.disabled = !previewId;
                if (
                    error.status === 404
                    || /текст или аудитория изменились|предпросмотр уже использован|предпросмотр устарел/.test(error.message)
                ) {
                    resetPreview();
                }
                setStatus(error.message, true);
            } else {
                await loadJob();
            }
        }
    });

    updateLength();
    jobId = sessionStorage.getItem('deyttNotificationJob');
    if (jobId) loadJob();
}());
