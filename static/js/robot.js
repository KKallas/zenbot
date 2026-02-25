/* ============================================================
   Panel 3: Robot Connection, Drawing, Status Polling
   ============================================================ */

const connectBtn   = document.getElementById('connect-btn');
const connStatus   = document.getElementById('conn-status');
const readPosBtn   = document.getElementById('read-pos-btn');
const posDisplay   = document.getElementById('pos-display');
const executeBtn   = document.getElementById('execute-btn');
const stopBtn      = document.getElementById('stop-btn');
const drawStatus   = document.getElementById('draw-status');
const progressWrap = document.getElementById('progress-bar-wrap');
const progressBar  = document.getElementById('progress-bar');
const gotoDrawBtn  = document.getElementById('goto-draw-btn');
const gotoPullBtn  = document.getElementById('goto-pull-btn');
const drawModeSelect = document.getElementById('draw-mode');
const lineFields   = document.getElementById('line-fields');

/* --- Draw mode toggle (show/hide line fields) --- */
drawModeSelect.addEventListener('change', () => {
  lineFields.style.display = drawModeSelect.value === 'line' ? '' : 'none';
});

let robotConnected = false;
let statusPollTimer = null;
let logSeen = 0;
let drawStartTime = null;
const robotLog = document.getElementById('robot-log');

/* --- Connect / Disconnect --- */
connectBtn.addEventListener('click', async () => {
  if (robotConnected) {
    connectBtn.textContent = 'Disconnecting...';
    connectBtn.disabled = true;
    const res = await fetch('/api/robot/disconnect', {method:'POST'});
    connectBtn.disabled = false;
    if (res.ok) {
      robotConnected = false;
      connectBtn.textContent = 'Connect';
      connStatus.textContent = 'Disconnected';
      connStatus.className = 'status-disconnected';
      readPosBtn.disabled = true;
      executeBtn.disabled = true;
      gotoDrawBtn.disabled = true;
      gotoPullBtn.disabled = true;
      posDisplay.textContent = '--';
      stopStatusPoll();
    } else {
      const d = await res.json();
      connStatus.textContent = 'Error: ' + d.error;
      connectBtn.textContent = 'Disconnect';
    }
  } else {
    const ip = document.getElementById('robot-ip').value;
    connectBtn.textContent = 'Connecting...';
    connectBtn.disabled = true;
    connStatus.textContent = 'Connecting...';
    connStatus.className = 'status-connecting';
    const res = await fetch('/api/robot/connect', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({ip})
    });
    connectBtn.disabled = false;
    if (res.ok) {
      robotConnected = true;
      connectBtn.textContent = 'Disconnect';
      connStatus.textContent = 'Connected to ' + ip;
      connStatus.className = 'status-connected';
      readPosBtn.disabled = false;
      executeBtn.disabled = false;
      gotoDrawBtn.disabled = false;
      gotoPullBtn.disabled = false;
      startStatusPoll();
    } else {
      const d = await res.json();
      connStatus.textContent = 'Failed: ' + d.error;
      connStatus.className = 'status-disconnected';
      connectBtn.textContent = 'Connect';
    }
  }
});

/* --- Read from Head --- */
readPosBtn.addEventListener('click', async () => {
  readPosBtn.textContent = 'Reading...';
  readPosBtn.disabled = true;
  const res = await fetch('/api/robot/read_position', {method:'POST'});
  readPosBtn.textContent = 'Read from Head';
  readPosBtn.disabled = false;
  if (res.ok) {
    const d = await res.json();
    const o = d.origin;
    document.getElementById('center-x').value = o.x;
    document.getElementById('center-y').value = o.y;
    document.getElementById('center-z').value = o.z;
    posDisplay.textContent = `Read: X=${o.x}  Y=${o.y}  Z=${o.z}  R=${o.r}`;
  } else {
    const d = await res.json();
    posDisplay.textContent = 'Error: ' + d.error;
  }
});

/* --- Speed --- */
document.getElementById('robot-speed').addEventListener('change', async () => {
  if (!robotConnected) return;
  const speed = parseInt(document.getElementById('robot-speed').value);
  await fetch('/api/robot/speed', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({speed})
  });
});

/* --- Go to Z buttons --- */
async function gotoZ(zVal) {
  const cx = parseFloat(document.getElementById('center-x').value);
  const cy = parseFloat(document.getElementById('center-y').value);
  const cz = parseFloat(document.getElementById('center-z').value);
  await fetch('/api/robot/goto', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({x: cx, y: cy, z: cz + zVal, r: 0})
  });
}
gotoDrawBtn.addEventListener('click', () => gotoZ(parseFloat(document.getElementById('z-offset').value)));
gotoPullBtn.addEventListener('click', () => gotoZ(parseFloat(document.getElementById('z-pullaway').value)));

/* --- Execute Drawing --- */
executeBtn.addEventListener('click', async () => {
  const mode = document.getElementById('draw-mode').value;

  if (mode === 'hatch' && (!window.lastHatchData || !window.lastHatchData.segments.length)) {
    drawStatus.textContent = 'Generate hatch first before drawing.';
    return;
  }

  const body = {
    mode,
    center_x: parseFloat(document.getElementById('center-x').value),
    center_y: parseFloat(document.getElementById('center-y').value),
    center_z: parseFloat(document.getElementById('center-z').value),
    z_offset: parseFloat(document.getElementById('z-offset').value),
    z_pullaway: parseFloat(document.getElementById('z-pullaway').value),
    rect_w: parseFloat(document.getElementById('rect-w').value),
    rect_h: parseFloat(document.getElementById('rect-h').value),
    circle_cx: parseFloat(document.getElementById('circle-cx').value),
    circle_cy: parseFloat(document.getElementById('circle-cy').value),
    circle_r: parseFloat(document.getElementById('circle-r').value),
    offset_mm: parseFloat(document.getElementById('offset').value),
    line_x1: parseFloat(document.getElementById('line-x1').value),
    line_y1: parseFloat(document.getElementById('line-y1').value),
    line_x2: parseFloat(document.getElementById('line-x2').value),
    line_y2: parseFloat(document.getElementById('line-y2').value),
  };
  executeBtn.disabled = true;
  stopBtn.style.display = '';
  drawStatus.textContent = 'Starting...';
  progressWrap.style.display = '';
  progressBar.style.width = '0%';
  drawStartTime = null;

  const res = await fetch('/api/robot/draw', {
    method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify(body)
  });

  if (!res.ok) {
    const d = await res.json();
    drawStatus.textContent = 'Error: ' + d.error;
    executeBtn.disabled = false;
    stopBtn.style.display = 'none';
    progressWrap.style.display = 'none';
  }
});

/* --- Stop --- */
stopBtn.addEventListener('click', async () => {
  stopBtn.disabled = true;
  await fetch('/api/robot/stop', {method:'POST'});
  stopBtn.disabled = false;
});

/* --- Status Polling --- */
function startStatusPoll() {
  if (statusPollTimer) return;
  statusPollTimer = setInterval(pollStatus, 500);
}

function stopStatusPoll() {
  if (statusPollTimer) {
    clearInterval(statusPollTimer);
    statusPollTimer = null;
  }
}

async function pollStatus() {
  try {
    const res = await fetch('/api/robot/status?log_since=' + logSeen);
    if (!res.ok) return;
    const data = await res.json();

    if (data.log && data.log.length > 0) {
      robotLog.textContent += data.log.join('\n') + '\n';
      logSeen = data.log_total;
      robotLog.scrollTop = robotLog.scrollHeight;
    }

    if (data.position) {
      const p = data.position;
      posDisplay.textContent = `Live: X=${p.x}  Y=${p.y}  Z=${p.z}  R=${p.r}`;
    }

    if (data.drawing) {
      const prog = data.progress;
      const pct = prog.total > 0 ? Math.round(100 * prog.current / prog.total) : 0;

      // ETA calculation
      let etaStr = '';
      if (prog.current > 0 && prog.total > 0) {
        if (!drawStartTime) drawStartTime = Date.now();
        const elapsed = (Date.now() - drawStartTime) / 1000;
        const remaining = (elapsed / prog.current) * (prog.total - prog.current);
        if (remaining >= 60) {
          const mins = Math.floor(remaining / 60);
          const secs = Math.round(remaining % 60);
          etaStr = ` \u2014 ETA ${mins}m ${secs}s`;
        } else {
          etaStr = ` \u2014 ETA ${Math.round(remaining)}s`;
        }
      }

      drawStatus.textContent = `${prog.status} \u2014 ${prog.current}/${prog.total} (${pct}%)${etaStr}`;
      progressWrap.style.display = '';
      progressBar.style.width = pct + '%';
      executeBtn.disabled = true;
      stopBtn.style.display = '';
    } else {
      drawStartTime = null;
      const st = data.progress.status;
      if (st === 'done') {
        drawStatus.textContent = 'Drawing complete!';
        drawStatus.style.color = '#4caf50';
      } else if (st.startsWith('error')) {
        drawStatus.textContent = st;
        drawStatus.style.color = '#ff5252';
      } else if (st === 'stopped') {
        drawStatus.textContent = 'Drawing stopped.';
        drawStatus.style.color = '#ffc107';
      } else {
        drawStatus.style.color = '#888';
      }
      if (st !== 'idle') {
        progressWrap.style.display = 'none';
      }
      executeBtn.disabled = !robotConnected;
      stopBtn.style.display = 'none';
    }

    if (!data.connected && robotConnected) {
      robotConnected = false;
      connectBtn.textContent = 'Connect';
      connStatus.textContent = 'Disconnected';
      connStatus.className = 'status-disconnected';
      readPosBtn.disabled = true;
      executeBtn.disabled = true;
      gotoDrawBtn.disabled = true;
      gotoPullBtn.disabled = true;
      stopStatusPoll();
    }
  } catch(e) { /* polling error, ignore */ }
}
