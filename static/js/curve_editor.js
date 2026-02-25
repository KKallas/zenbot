/* ============================================================
   Panel 2: Tone Curve Editor
   ============================================================ */

const curveCanvas = document.getElementById('curve-canvas');
const curveCtx    = curveCanvas.getContext('2d');
const CSIZ = 200;

let curvePoints = [{x:0,y:0},{x:255,y:255}];
let dragging = null;
let curveDebounce = null;

function drawCurve() {
  const c = curveCtx;
  c.fillStyle = '#111'; c.fillRect(0,0,CSIZ,CSIZ);
  c.strokeStyle = '#2a2a2a'; c.lineWidth = 1;
  for (let i=1;i<4;i++) {
    const p = Math.round(i*CSIZ/4)+0.5;
    c.beginPath(); c.moveTo(p,0); c.lineTo(p,CSIZ); c.stroke();
    c.beginPath(); c.moveTo(0,p); c.lineTo(CSIZ,p); c.stroke();
  }
  c.strokeStyle='#333'; c.beginPath(); c.moveTo(0,CSIZ); c.lineTo(CSIZ,0); c.stroke();

  const sorted=[...curvePoints].sort((a,b)=>a.x-b.x);
  const xs=sorted.map(p=>p.x), ys=sorted.map(p=>p.y);
  const scale = CSIZ/255;

  c.strokeStyle='#7c83ff'; c.lineWidth=2; c.beginPath();
  for(let px=0;px<256;px++){
    const ov=lerpArr(xs,ys,px);
    const cx=px*scale, cy=CSIZ-1-ov*scale;
    px===0?c.moveTo(cx,cy):c.lineTo(cx,cy);
  }
  c.stroke();

  for(const p of curvePoints){
    const cx=p.x*scale, cy=CSIZ-1-p.y*scale;
    c.fillStyle='#7c83ff'; c.beginPath(); c.arc(cx,cy,4,0,Math.PI*2); c.fill();
    c.strokeStyle='#fff'; c.lineWidth=1; c.stroke();
  }
}

function lerpArr(xs,ys,v){
  if(v<=xs[0])return ys[0]; if(v>=xs[xs.length-1])return ys[ys.length-1];
  for(let i=0;i<xs.length-1;i++){
    if(v>=xs[i]&&v<=xs[i+1]){const t=(v-xs[i])/(xs[i+1]-xs[i]);return ys[i]+t*(ys[i+1]-ys[i]);}
  }
  return v;
}

function curveFromMouse(e){
  const r=curveCanvas.getBoundingClientRect();
  const scale=CSIZ/255;
  const mx=e.clientX-r.left, my=e.clientY-r.top;
  return {x:Math.round(Math.max(0,Math.min(255,mx/scale))), y:Math.round(Math.max(0,Math.min(255,(CSIZ-1-my)/scale)))};
}

function findNear(e,radius){
  const r=curveCanvas.getBoundingClientRect();
  const mx=e.clientX-r.left, my=e.clientY-r.top;
  const scale=CSIZ/255;
  let best=-1,bd=Infinity;
  for(let i=0;i<curvePoints.length;i++){
    const p=curvePoints[i];
    const d=Math.sqrt((p.x*scale-mx)**2+((CSIZ-1-p.y*scale)-my)**2);
    if(d<radius&&d<bd){best=i;bd=d;}
  }
  return best;
}

curveCanvas.addEventListener('mousedown',e=>{
  if(e.button===2){e.preventDefault();
    const i=findNear(e,10);
    if(i>0&&i<curvePoints.length-1){curvePoints.splice(i,1);drawCurve();scheduleTune();}
    return;
  }
  const i=findNear(e,10);
  if(i>=0){dragging=i;}else{curvePoints.push(curveFromMouse(e));dragging=curvePoints.length-1;drawCurve();}
});
curveCanvas.addEventListener('mousemove',e=>{
  if(dragging===null)return;
  const v=curveFromMouse(e);
  if(dragging===0){curvePoints[0].y=v.y;curvePoints[0].x=0;}
  else if(curvePoints[dragging]===curvePoints.find(p=>p.x===255)){curvePoints[dragging].y=v.y;curvePoints[dragging].x=255;}
  else{curvePoints[dragging].x=v.x;curvePoints[dragging].y=v.y;}
  drawCurve();
});
curveCanvas.addEventListener('mouseup',()=>{if(dragging!==null){dragging=null;scheduleTune();}});
curveCanvas.addEventListener('mouseleave',()=>{if(dragging!==null){dragging=null;scheduleTune();}});
curveCanvas.addEventListener('contextmenu',e=>e.preventDefault());
document.getElementById('curve-reset').addEventListener('click',()=>{
  curvePoints=[{x:0,y:0},{x:255,y:255}]; drawCurve(); scheduleTune();
});

function scheduleTune(){
  clearTimeout(curveDebounce);
  curveDebounce=setTimeout(tuneImage,200);
}

async function tuneImage(){
  if(!window.imageUploaded)return;
  const sorted=[...curvePoints].sort((a,b)=>a.x-b.x);
  const res=await fetch('/api/tune',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({curve_points:sorted.map(p=>[p.x,p.y])})});
  if(!res.ok)return;
  const data=await res.json();
  imgAdjusted.src=data.adjusted;
}

drawCurve();
