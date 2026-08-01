document.addEventListener('DOMContentLoaded', () => {
  // Elements
  const statusBadge = document.getElementById('statusBadge');
  const statusText = document.getElementById('statusText');
  const btnRun = document.getElementById('btnRun');
  const btnStop = document.getElementById('btnStop');
  const btnSaveConfig = document.getElementById('btnSaveConfig');
  const configForm = document.getElementById('configForm');

  const statProcessed = document.getElementById('statProcessed');
  const statSuccess = document.getElementById('statSuccess');
  const statFailed = document.getElementById('statFailed');
  const statElapsed = document.getElementById('statElapsed');

  const logConsole = document.getElementById('logConsole');
  const btnClearLog = document.getElementById('btnClearLog');
  const btnCopyLog = document.getElementById('btnCopyLog');

  const failedTableBody = document.getElementById('failedTableBody');
  const rawTableBody = document.getElementById('rawTableBody');
  const failedCount = document.getElementById('failedCount');
  const btnRefreshResults = document.getElementById('btnRefreshResults');

  let eventSource = null;
  let statusPollInterval = null;

  // Initialize
  loadConfig();
  startStatusPolling();
  connectSSE();
  fetchResults();

  // Tab Switching (Config Tabs)
  document.querySelectorAll('.tabs-header .tab-btn').forEach((btn) => {
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      document.querySelectorAll('.tabs-header .tab-btn').forEach((b) => b.classList.remove('active'));
      document.querySelectorAll('.tabs-body .tab-content').forEach((c) => c.classList.remove('active'));

      btn.classList.add('active');
      const tabId = btn.getAttribute('data-tab');
      document.getElementById(tabId).classList.add('active');
    });
  });

  // Tab Switching (Table Tabs)
  document.querySelectorAll('.table-tabs .table-tab-btn').forEach((btn) => {
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      document.querySelectorAll('.table-tabs .table-tab-btn').forEach((b) => b.classList.remove('active'));
      document.querySelectorAll('.table-body .table-content').forEach((c) => c.classList.remove('active'));

      btn.classList.add('active');
      const tableId = btn.getAttribute('data-table');
      document.getElementById(tableId).classList.add('active');
    });
  });

  // Load Config from Backend
  async function loadConfig() {
    try {
      const resp = await fetch('/api/config');
      if (!resp.ok) return;
      const data = await resp.json();

      for (const [key, value] of Object.entries(data)) {
        const input = document.getElementById(key);
        if (input) {
          if (input.type === 'checkbox') {
            input.checked = value === 'true' || value === '1';
          } else {
            input.value = value || '';
          }
        }
      }
    } catch (err) {
      console.error('Lỗi nạp cấu hình:', err);
    }
  }

  // Save Config to Backend
  btnSaveConfig.addEventListener('click', async () => {
    const formData = new FormData(configForm);
    const configData = {};

    formData.forEach((val, key) => {
      configData[key] = val;
    });

    try {
      const resp = await fetch('/api/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(configData),
      });

      const result = await resp.json();
      if (resp.ok) {
        appendLog(`[SYSTEM] ${result.message}`, 'system');
      } else {
        appendLog(`[SYSTEM ERROR] ${result.message}`, 'error');
      }
    } catch (err) {
      appendLog(`[SYSTEM ERROR] Không thể lưu cấu hình: ${err.message}`, 'error');
    }
  });

  // Start Runner Process
  btnRun.addEventListener('click', async () => {
    const formData = new FormData(configForm);
    const reqBody = {};

    formData.forEach((val, key) => {
      reqBody[key] = val;
    });

    reqBody.skip_filled = document.getElementById('skip_filled').checked;
    reqBody.dry_run = document.getElementById('dry_run').checked;
    reqBody.allow_insecure_ssl = document.getElementById('allow_insecure_ssl').checked;

    btnRun.disabled = true;

    try {
      const resp = await fetch('/api/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(reqBody),
      });

      const result = await resp.json();
      if (resp.ok) {
        appendLog(`[SYSTEM] ${result.message}`, 'system');
      } else {
        appendLog(`[SYSTEM ERROR] ${result.message}`, 'error');
        btnRun.disabled = false;
      }
    } catch (err) {
      appendLog(`[SYSTEM ERROR] Không thể kết nối server: ${err.message}`, 'error');
      btnRun.disabled = false;
    }
  });

  // Stop Runner Process
  btnStop.addEventListener('click', async () => {
    btnStop.disabled = true;
    try {
      const resp = await fetch('/api/stop', { method: 'POST' });
      const result = await resp.json();
      appendLog(`[SYSTEM] ${result.message}`, 'system');
    } catch (err) {
      appendLog(`[SYSTEM ERROR] Lỗi khi dừng tiến trình: ${err.message}`, 'error');
    }
  });

  // Status Polling
  function startStatusPolling() {
    statusPollInterval = setInterval(async () => {
      try {
        const resp = await fetch('/api/status');
        if (!resp.ok) return;
        const data = await resp.json();

        // Update Status Badge & Controls
        if (data.is_running) {
          statusBadge.className = 'status-badge running';
          statusText.textContent = 'ĐANG CHẠY';
          btnRun.disabled = true;
          btnStop.disabled = false;
        } else {
          statusBadge.className = 'status-badge';
          statusText.textContent = data.status || 'SẴN SÀNG';
          btnRun.disabled = false;
          btnStop.disabled = true;
        }

        // Update Stats
        statProcessed.textContent = data.stats.processed || 0;
        statSuccess.textContent = data.stats.success || 0;
        statFailed.textContent = data.stats.failed || 0;
        statElapsed.textContent = `${data.elapsed_seconds || 0}s`;

      } catch (err) {
        console.error('Lỗi poll status:', err);
      }
    }, 1000);
  }

  // Connect SSE for Real-time Log Streaming
  function connectSSE() {
    if (eventSource) {
      eventSource.close();
    }

    eventSource = new EventSource('/api/logs/stream');

    eventSource.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        if (data.line) {
          appendLog(data.line);
        }
      } catch (err) {
        // keepalive or raw line
      }
    };

    eventSource.onerror = () => {
      setTimeout(connectSSE, 3000);
    };
  }

  // Append Log to Console
  function appendLog(lineText, forceType = '') {
    const div = document.createElement('div');
    div.className = 'log-line';

    if (forceType) {
      div.classList.add(forceType);
    } else if (lineText.includes('[SYSTEM]')) {
      div.classList.add('system');
    } else if (lineText.includes('SBD') && lineText.includes('=')) {
      div.classList.add('success');
    } else if (lineText.includes('Loi') || lineText.includes('thieu') || lineText.includes('that bai')) {
      div.classList.add('error');
    } else if (lineText.includes('Canh bao') || lineText.includes('Luu y')) {
      div.classList.add('warning');
    }

    div.textContent = lineText;
    logConsole.appendChild(div);

    // Auto-scroll to bottom
    logConsole.scrollTop = logConsole.scrollHeight;
  }

  // Log Console Buttons
  btnClearLog.addEventListener('click', () => {
    logConsole.innerHTML = '';
  });

  btnCopyLog.addEventListener('click', () => {
    const text = Array.from(logConsole.children).map((c) => c.textContent).join('\n');
    navigator.clipboard.writeText(text).then(() => {
      alert('Đã sao chép toàn bộ log vào clipboard!');
    });
  });

  // Fetch Results & Failed Data
  btnRefreshResults.addEventListener('click', fetchResults);

  async function fetchResults() {
    try {
      const resp = await fetch('/api/results');
      if (!resp.ok) return;
      const data = await resp.json();

      // Render Failed Table
      if (data.failed && data.failed.length > 0) {
        failedCount.textContent = data.failed.length;
        failedTableBody.innerHTML = data.failed.map((row) => `
          <tr>
            <td><strong>${row.SBD || ''}</strong></td>
            <td><span class="log-line error">${row.error || ''}</span></td>
          </tr>
        `).join('');
      } else {
        failedCount.textContent = '0';
        failedTableBody.innerHTML = '<tr><td colspan="2" class="empty-msg">Chưa có dữ liệu SBD lỗi.</td></tr>';
      }

      // Render Raw Table
      if (data.results && data.results.length > 0) {
        rawTableBody.innerHTML = data.results.slice().reverse().map((row) => `
          <tr>
            <td>${row.row || ''}</td>
            <td><strong>${row.SBD || ''}</strong></td>
            <td><span class="log-line success">${row.parsed_subjects || ''}</span></td>
            <td><small>${row.raw_from_site || ''}</small></td>
          </tr>
        `).join('');
      } else {
        rawTableBody.innerHTML = '<tr><td colspan="4" class="empty-msg">Chưa có dữ liệu nhật ký.</td></tr>';
      }

    } catch (err) {
      console.error('Lỗi lấy kết quả:', err);
    }
  }
});
