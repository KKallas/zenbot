/* ============================================================
   Panel 2: Geometry Toggle + Hatch Generation + Preview
   ============================================================ */

const geoSelect    = document.getElementById('geo-type');
const rectFields   = document.getElementById('rect-fields');
const circleFields = document.getElementById('circle-fields');
const generateBtn  = document.getElementById('generate-btn');
const hatchCanvas  = document.getElementById('hatch-preview');
const hatchCtx     = hatchCanvas.getContext('2d');
const hatchStats   = document.getElementById('hatch-stats');
const segBody      = document.getElementById('seg-body');
const tableWrap    = document.getElementById('table-wrap');

/* --- Geometry toggle --- */
geoSelect.addEventListener('change', () => {
  rectFields.style.display = geoSelect.value === 'rect' ? '' : 'none';
  circleFields.style.display = geoSelect.value === 'circle' ? '' : 'none';
});

/* --- Fitted rectangle calc --- */
const rectComputed = document.getElementById('rect-computed');
const rectWInput = document.getElementById('rect-w');
const rectHInput = document.getElementById('rect-h');
const MAX_BOX_W = 200, MAX_BOX_H = 130;

function updateFittedRect() {
  if (!window.imageUploaded) return;
  const aspect = window.imgW / window.imgH;
  let w, h;
  if (MAX_BOX_W / MAX_BOX_H > aspect) {
    h = MAX_BOX_H; w = h * aspect;
  } else {
    w = MAX_BOX_W; h = w / aspect;
  }
  rectWInput.value = w.toFixed(1);
  rectHInput.value = h.toFixed(1);
  rectComputed.textContent = `Fits in ${MAX_BOX_W} \u00d7 ${MAX_BOX_H} mm box`;
}

/* --- Generate hatch --- */
generateBtn.addEventListener('click', generateHatch);

async function generateHatch(){
  if(!window.imageUploaded)return;
  generateBtn.textContent='Generating...';
  const body={
    geo_type: geoSelect.value,
    angle_deg: parseFloat(document.getElementById('angle').value),
    step_mm: parseFloat(document.getElementById('step').value),
    threshold: parseInt(document.getElementById('threshold').value),
    rect_w: parseFloat(document.getElementById('rect-w').value),
    rect_h: parseFloat(document.getElementById('rect-h').value),
    circle_cx: parseFloat(document.getElementById('circle-cx').value),
    circle_cy: parseFloat(document.getElementById('circle-cy').value),
    circle_r: parseFloat(document.getElementById('circle-r').value),
    offset_mm: parseFloat(document.getElementById('offset').value),
    min_gap_mm: parseFloat(document.getElementById('min-gap').value),
    target_gap_mm: parseFloat(document.getElementById('target-gap').value),
  };
  const res=await fetch('/api/hatch',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  generateBtn.textContent='Generate Hatch';
  if(!res.ok)return;
  const data=await res.json();
  renderHatch(data);
}

window.lastHatchData = null;

function renderHatch(data){
  window.lastHatchData = data;
  const geo=data.geometry;
  const segs=data.segments;
  const stats=data.stats;
  const cw=hatchCanvas.width, ch=hatchCanvas.height;
  const c=hatchCtx;

  c.fillStyle='#ffffff'; c.fillRect(0,0,cw,ch);

  const pad=20;
  const scaleX=(cw-2*pad)/geo.w_mm;
  const scaleY=(ch-2*pad)/geo.h_mm;
  const scale=Math.min(scaleX,scaleY);
  const ox=pad+(cw-2*pad-geo.w_mm*scale)/2;
  const oy=pad+(ch-2*pad-geo.h_mm*scale)/2;

  function tx(x){return ox+x*scale;}
  function ty(y){return oy+y*scale;}

  c.strokeStyle='#ccc'; c.lineWidth=1; c.setLineDash([4,4]);
  if(geo.type==='rect'){
    c.strokeRect(tx(0),ty(0),geo.w_mm*scale,geo.h_mm*scale);
  } else {
    const cx=parseFloat(document.getElementById('circle-cx').value);
    const cy=parseFloat(document.getElementById('circle-cy').value);
    const r=parseFloat(document.getElementById('circle-r').value)+parseFloat(document.getElementById('offset').value);
    c.beginPath(); c.arc(tx(cx),ty(cy),r*scale,0,Math.PI*2); c.stroke();
  }
  c.setLineDash([]);

  for(const s of segs){
    if(s.pen_down){
      c.strokeStyle='#000'; c.lineWidth=1.5; c.setLineDash([]);
    } else {
      c.strokeStyle='rgba(200,200,200,0.4)'; c.lineWidth=0.5; c.setLineDash([2,3]);
    }
    c.beginPath();
    c.moveTo(tx(s.x1_mm),ty(s.y1_mm));
    c.lineTo(tx(s.x2_mm),ty(s.y2_mm));
    c.stroke();
  }
  c.setLineDash([]);

  hatchStats.textContent=`${stats.draw_segments} draw + ${stats.retract_segments} retract = ${stats.total_segments} segments | ${geo.w_mm} x ${geo.h_mm} mm`;

  tableWrap.style.display='';
  const show=segs.slice(0,500);
  let html='';
  for(let i=0;i<show.length;i++){
    const s=show[i];
    const cls=s.pen_down?'pen-down':'pen-up';
    html+=`<tr><td>${i+1}</td><td>${s.x1_mm}</td><td>${s.y1_mm}</td><td>${s.x2_mm}</td><td>${s.y2_mm}</td><td class="${cls}">${s.pen_down?'DOWN':'UP'}</td></tr>`;
  }
  if(segs.length>500) html+=`<tr><td colspan="6" style="text-align:center;color:#666">...${segs.length-500} more</td></tr>`;
  segBody.innerHTML=html;
}
