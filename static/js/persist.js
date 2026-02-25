/* ============================================================
   Persist input fields via localStorage
   ============================================================ */

const STORAGE_KEY = 'zenbot_fields';
const persistIds = [
  'robot-ip', 'center-x', 'center-y', 'center-z',
  'z-offset', 'z-pullaway', 'robot-speed', 'draw-mode',
  'line-x1', 'line-y1', 'line-x2', 'line-y2',
  'geo-type', 'rect-w', 'rect-h', 'circle-cx', 'circle-cy', 'circle-r',
  'offset', 'angle', 'step', 'threshold', 'min-gap', 'target-gap',
];

function saveFields() {
  const data = {};
  for (const id of persistIds) {
    const el = document.getElementById(id);
    if (el) data[id] = el.value;
  }
  localStorage.setItem(STORAGE_KEY, JSON.stringify(data));
}

function loadFields() {
  const raw = localStorage.getItem(STORAGE_KEY);
  if (!raw) return;
  try {
    const data = JSON.parse(raw);
    for (const id of persistIds) {
      if (data[id] !== undefined) {
        const el = document.getElementById(id);
        if (el) el.value = data[id];
      }
    }
    // Sync visibility of conditional fields
    document.getElementById('geo-type').dispatchEvent(new Event('change'));
    document.getElementById('draw-mode').dispatchEvent(new Event('change'));
  } catch(e) {}
}

loadFields();

for (const id of persistIds) {
  const el = document.getElementById(id);
  if (el) el.addEventListener('change', saveFields);
}
