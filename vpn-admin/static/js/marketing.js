(function () {
    var campaignId = null;
    var csrf = getCsrfToken();
    var form = document.getElementById('campaignForm');
    var files = document.getElementById('imageFiles');
    var exportButton = document.getElementById('exportButton');
    var selected = document.getElementById('selectedCampaign');
    var assetCount = document.getElementById('assetCount');
    var uploadList = document.getElementById('uploadList');
    var dropzone = document.getElementById('dropzone');
    var pendingFiles = [];
    var uploadPromise = null;
    var selectionVersion = 0;

    function request(url, options) {
        options = options || {};
        options.headers = Object.assign({'X-CSRF-Token': csrf}, options.headers || {});
        return fetch(url, options).then(function (response) {
            return response.json().catch(function () { return {}; }).then(function (body) {
                if (!response.ok) {
                    var detail = Array.isArray(body.detail) ? body.detail.map(function (item) { return item.msg || ''; }).join(', ') : body.detail;
                    throw new Error(body.error || detail || ('операция не выполнена (' + response.status + ')'));
                }
                return body;
            });
        });
    }
    function setCampaign(id, name, count) {
        campaignId = id;
        selected.textContent = name;
        exportButton.disabled = count < 1;
        assetCount.textContent = count + ' изображений';
    }
    function campaignPayload() { return {name: '', board: form.elements.board.value, destination_url: form.elements.destination_url.value}; }
    function ensureCampaign() {
        if (campaignId) return Promise.resolve(campaignId);
        return request('/admin/api/marketing/campaigns', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(campaignPayload())})
            .then(function (body) { setCampaign(body.id, 'новая кампания', 0); showToast('Кампания создана автоматически', 'success'); return body.id; });
    }
    function showFiles(list) {
        pendingFiles = Array.from(list || []);
        selectionVersion += 1;
        uploadList.textContent = '';
        pendingFiles.forEach(function (file) {
            var row = document.createElement('span'); var name = document.createElement('span'); var size = document.createElement('span');
            name.textContent = file.name; size.textContent = Math.round(file.size / 1024) + ' КБ'; row.append(name, size); uploadList.appendChild(row);
        });
        if (pendingFiles.length) uploadPendingFiles();
    }
    function uploadPendingFiles() {
        if (!pendingFiles.length || uploadPromise) return uploadPromise || Promise.resolve();
        // Keep each multipart request below the reverse-proxy limit. The backend
        // validates every file independently, while Nginx limits the whole body.
        var batch = pendingFiles.slice(0, 1);
        var batchVersion = selectionVersion;
        var data = new FormData();
        batch.forEach(function (file) { data.append('files', file); });
        uploadList.classList.add('is-uploading');
        selected.textContent = 'загрузка изображений…';
        uploadPromise = ensureCampaign()
            .then(function () { return request('/admin/api/marketing/campaigns/' + campaignId + '/images', {method: 'POST', body: data}); })
            .then(function (body) {
                setCampaign(campaignId, 'кампания готова', body.total);
                if (batchVersion === selectionVersion) {
                    files.value = '';
                    pendingFiles = pendingFiles.slice(batch.length);
                    uploadList.textContent = '';
                }
                showToast('Изображения загружены', 'success');
            })
            .catch(function (error) { showToast(error.message, 'error'); throw error; })
            .then(function (result) { uploadPromise = null; uploadList.classList.remove('is-uploading'); if (pendingFiles.length) uploadPendingFiles(); return result; }, function (error) { uploadPromise = null; uploadList.classList.remove('is-uploading'); });
        return uploadPromise;
    }
    files.addEventListener('change', function () { showFiles(files.files); });
    ['dragenter', 'dragover'].forEach(function (eventName) { dropzone.addEventListener(eventName, function (event) { event.preventDefault(); dropzone.classList.add('is-dragging'); }); });
    ['dragleave', 'drop'].forEach(function (eventName) { dropzone.addEventListener(eventName, function (event) { event.preventDefault(); dropzone.classList.remove('is-dragging'); }); });
    dropzone.addEventListener('drop', function (event) { showFiles(event.dataTransfer.files); });
    exportButton.addEventListener('click', function () {
        if (!campaignId) return;
        var count = document.getElementById('rowCount').value;
        fetch('/admin/api/marketing/campaigns/' + campaignId + '/generate', {method: 'POST', headers: {'X-CSRF-Token': csrf, 'Content-Type': 'application/json'}, body: JSON.stringify({count: count})})
            .then(function (response) { if (!response.ok) return response.json().then(function (body) { throw new Error(body.error || 'не удалось создать CSV'); }); return response.blob(); })
            .then(function (blob) { var link = document.createElement('a'); link.href = URL.createObjectURL(blob); link.download = 'pinterest.csv'; link.click(); URL.revokeObjectURL(link.href); showToast('CSV выгружен', 'success'); })
            .catch(function (error) { showToast(error.message, 'error'); });
    });
    document.querySelectorAll('.row-select').forEach(function (button) {
        button.addEventListener('click', function () { var row = button.closest('.campaign-row'); setCampaign(row.dataset.campaignId, row.dataset.campaignName, Number(row.dataset.assetCount)); window.scrollTo({top: 0, behavior: 'smooth'}); });
    });
}());
