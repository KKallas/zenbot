/* ============================================================
   Panel 1: Image Upload
   ============================================================ */

const uploadArea  = document.getElementById('upload-area');
const fileInput   = document.getElementById('file-input');
const imgOriginal = document.getElementById('img-original');
const imgAdjusted = document.getElementById('img-adjusted');
const imgRow      = document.getElementById('img-row');

window.imageUploaded = false;
window.imgW = 640;
window.imgH = 480;

uploadArea.addEventListener('click', () => fileInput.click());
uploadArea.addEventListener('dragover', e => { e.preventDefault(); uploadArea.classList.add('dragover'); });
uploadArea.addEventListener('dragleave', () => uploadArea.classList.remove('dragover'));
uploadArea.addEventListener('drop', e => {
  e.preventDefault(); uploadArea.classList.remove('dragover');
  if (e.dataTransfer.files.length) uploadFile(e.dataTransfer.files[0]);
});
fileInput.addEventListener('change', () => { if (fileInput.files.length) uploadFile(fileInput.files[0]); });

async function uploadFile(file) {
  const form = new FormData();
  form.append('image', file);
  uploadArea.innerHTML = '<p>Loading...</p>';
  const res = await fetch('/upload', { method: 'POST', body: form });
  if (!res.ok) { uploadArea.innerHTML = '<p>Error. Try again.</p>'; return; }
  const data = await res.json();
  window.imageUploaded = true;
  window.imgW = data.width;
  window.imgH = data.height;
  uploadArea.innerHTML = '<p>Loaded. Drop another to replace.</p>';
  imgOriginal.src = data.original;
  imgAdjusted.src = data.adjusted;
  imgRow.style.display = '';
  updateFittedRect();
}
