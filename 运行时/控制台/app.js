// 访问码只用于换 cookie，换完从地址栏抹掉，避免被书签/截图带出去。
(()=>{const u=new URL(location.href); if(u.searchParams.has('t')){u.searchParams.delete('t'); history.replaceState(null,'',u.pathname+u.hash);}})();

// —— 视图切换 ——
let cur='tasks';
let screenImg=null;
function stopScreen(){
  if(screenImg){ screenImg.src=''; screenImg=null; }
  document.getElementById('screen').innerHTML='<div class="hint">已暂停（回到本页会继续）</div>';
}
const 页=['tasks','logs','view','login'];
function applyView(v){
  cur=v;
  document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('on',b.dataset.view===v));
  document.querySelectorAll('.view').forEach(s=>s.classList.toggle('on',s.id==='v-'+v));
  if(v==='view'){ startScreen(); requestAnimationFrame(fitScreen); }
  else { if(screenOn) stopScreen(); if(v!=='login') hideQr(); }
  if(v==='login') pollLogin();
}
// 切页用 hash 留一条历史：返回键 / 浏览器后退回上一个页签，而不是直接退出。
function show(v){
  if(location.hash.slice(1)===v){ applyView(v); return; }
  location.hash=v;
}

// —— 任务状态 ——
let lastLog='';
async function poll(){
  try{
    const s=await (await fetch('/status')).json();
    const pz=document.getElementById('pulse');
    const 在跑 = s.running || s.external;
    pz.classList.toggle('on', 在跑);
    if(在跑){
      document.getElementById('pulseName').textContent = s.task || '任务';
      document.getElementById('pulseTime').textContent =
        (s.external?'后台 · ':'') + Math.round(s.elapsed) + ' 秒';
      // 外部/AI 起的任务也能从这里停：以锁为准，不再只认本页启动的进程。
      document.getElementById('stop').hidden = false;

      document.title = '⏺ ' + (s.task||'运行中') + ' · dsh-go-march7th';
    }else{
      document.title = 'dsh-go-march7th';
    }
    const bar=document.getElementById('bar');
    bar.innerHTML = 在跑 ? ''
      : (s.code===null?'<span>空闲 · 点右边的「跑」开始</span>'
        : `<span>上次：${esc(s.task)} · ${esc(s.verdict)}</span>`);
    document.querySelectorAll('.run').forEach(b=>{ b.disabled = s.running || b.dataset.locked==='1'; });
    if(s.log && s.log!==lastLog){ lastLog=s.log; renderLog(s.log); }
  }catch(e){}
}
function renderLog(text){
  const el=document.getElementById('term');
  const atBottom = el.scrollTop+el.clientHeight >= el.scrollHeight-40;
  el.innerHTML = text.split('\n').map(l=>
    `<div class="${paint(l)}">${esc(l)||'&nbsp;'}</div>`).join('');
  if(atBottom) el.scrollTop = el.scrollHeight;
}
async function go(n){
  if(!confirm('确定要跑这个任务？云游戏按时长计费。')) return;
  const r=await fetch('/run?n='+n,{method:'POST'});
  if(!r.ok){ let m='失败'; try{m=(await r.json()).error||m}catch(e){}
    document.getElementById('bar').textContent='没能启动：'+m; show('tasks'); }
  poll();
}
async function stopIt(){
  if(!confirm('确定停止？会整组结束子进程。')) return;
  await fetch('/stop',{method:'POST'}); poll();
}

// —— 登录页签 ——
let 登录页签='qr';
function switchTab(t){
  登录页签=t;
  document.querySelectorAll('.ltab').forEach(b=>b.classList.toggle('on',b.dataset.tab===t));
  const qr=document.getElementById('tab-qr'), ph=document.getElementById('tab-phone');
  if(qr) qr.hidden = t!=='qr';
  if(ph) ph.hidden = t!=='phone';
}

// —— 登录消息与二维码 ——
let qrTimer=null, qrUntil=0, qrNext=0;
function setLoginMsg(t, kind){
  const el=document.getElementById('lmsg'); if(!el) return;
  el.textContent=t||'';
  el.className = kind || '';
}
let qrBusy=false;
function hideQr(msg, kind){
  const box=document.getElementById('qrwrap');
  if(box) box.hidden=true;
  const bar=document.getElementById('lqrbar'); if(bar) bar.hidden=false;
  if(qrTimer){ clearInterval(qrTimer); qrTimer=null; }
  qrBusy=false; qrUntil=0; qrNext=0;
  if(msg) setLoginMsg(msg, kind);
}
function refreshQr(manual){
  const img=document.getElementById('qrimg');
  if(!img||qrBusy) return;
  qrBusy=true;
  img.onload=()=>{ qrBusy=false; qrNext=Date.now()+15000; };
  img.onerror=()=>{ qrBusy=false;
    setLoginMsg('二维码暂时取不到：登录页可能变了，稍后再点一次。','warn'); };
  img.src='/qr?_'+Date.now();
  if(manual) setLoginMsg('已换一张，请重新扫。');
}
function loadQr(){
  const box=document.getElementById('qrwrap'), img=document.getElementById('qrimg');
  if(!box||!img) return;
  switchTab('qr');
  const bar=document.getElementById('lqrbar'); if(bar) bar.hidden=true;
  box.hidden=false;
  refreshQr();
  clearInterval(qrTimer);
  qrTimer=setInterval(refreshQr,15000);
  qrUntil=Date.now()+10*60*1000;   // 兜底：人走开了也不会一直亮着
  setLoginMsg('没扫会自动换新码；登录成功后自动收起。');
}
setInterval(()=>{
  const el=document.getElementById('qrtxt'), box=document.getElementById('qrwrap');
  if(!el||!box||box.hidden) return;
  const left=Math.max(0, Math.ceil((qrNext-Date.now())/1000));
  el.textContent = left ? `每 15 秒自动换新码 · ${left}s` : '正在换新码…';
},1000);

// —— 登录输入：手机号/验证码/点图（凭证不经过对话） ——
let tapOn=false, 曾见登录框=false, 上次步骤='';
async function postJSON(url, body){
  const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(body)});
  let d={}; try{ d=await r.json(); }catch(e){}
  if(!r.ok) throw new Error(d.error||('HTTP '+r.status));
  return d;
}
async function pollLogin(){
  if(cur!=='login') return;
  let s;
  try{ s=await (await fetch('/login')).json(); }catch(e){ return; }
  const st=document.getElementById('lstate');
  st.dataset.state = s.open ? 'ready' : 'idle';
  if(!s.open){
    const 刚才有 = 曾见登录框;
    曾见登录框=false; 上次步骤='';
    hideQr();
    st.textContent = s.error || s.hint || '没检测到登录框。';
    document.getElementById('lfields').innerHTML='';
    document.getElementById('lbtnrow').innerHTML='';
    if(tapOn) toggleTap(false);
    if(刚才有 && !s.error)
      setLoginMsg('已登录成功。回面板「维护 → 关云游戏浏览器」正常退出（让 cookie 落盘），再跑任务。','ok');
    return;
  }
  曾见登录框=true;
  st.textContent = s.hint || '';
  const qrShown = !document.getElementById('qrwrap').hidden;
  if(s.qr==='scanned'){ hideQr('已扫码，请在手机上点「确认登录」。'); return; }
  if(qrShown && s.qr==='expired'){ refreshQr(); }
  if(qrUntil && Date.now()>qrUntil) hideQr('二维码已收起，需要再点一次。','warn');
  // 只有出现人机验证时才自动切到「手机号 / 点图」并打开点图，别打断正在扫码的人
  if(s.step==='captcha' && 上次步骤!=='captcha'){ switchTab('phone'); toggleTap(true); }
  上次步骤=s.step||'';
  renderLogin(s);
}
function renderLogin(s){
  const wrap=document.getElementById('lfields');
  const key=JSON.stringify(s.inputs||[]);
  if(wrap.dataset.key!==key){
    wrap.dataset.key=key; wrap.innerHTML='';
    (s.inputs||[]).forEach((x,i)=>{
      const row=document.createElement('div'); row.className='fld';
      const lb=document.createElement('span'); lb.className='flabel';
      lb.textContent=(x.p||('输入框 '+(i+1)))+(x.v?' · 已填':'');
      const ip=document.createElement('input'); ip.className='finput';
      ip.type='text'; ip.maxLength=40; ip.autocomplete='off';
      ip.inputMode=/^(tel|number)$/.test(x.t)?'tel':'text';
      ip.placeholder=x.p||'输入内容';
      const bt=document.createElement('button'); bt.className='chip'; bt.textContent='填入';
      bt.onclick=()=>fillField(i, ip, bt);
      ip.addEventListener('keydown', ev=>{
        if(ev.key==='Enter'){ ev.preventDefault(); fillField(i, ip, bt); }
      });
      row.append(lb,ip,bt); wrap.appendChild(row);
    });
  }else{
    (s.inputs||[]).forEach((x,i)=>{
      const lb=wrap.children[i]&&wrap.children[i].querySelector('.flabel');
      if(lb) lb.textContent=(x.p||('输入框 '+(i+1)))+(x.v?' · 已填':'');
    });
  }
  const row=document.getElementById('lbtnrow');
  const bkey=(s.buttons||[]).join('|');
  if(row.dataset.key!==bkey){
    row.dataset.key=bkey; row.innerHTML='';
    (s.buttons||[]).forEach((t,i)=>{
      const b=document.createElement('button'); b.className='chip'; b.textContent=t;
      b.onclick=()=>clickBtn(i,t,b); row.appendChild(b);
    });
  }
}
async function fillField(i, ip, bt){
  const v=(ip.value||'').trim();
  if(!v){ setLoginMsg('先填内容。','warn'); return; }
  if(bt) bt.disabled=true;
  try{
    await postJSON('/login/fill',{i,v});
    ip.value=''; ip.blur();
    setLoginMsg('已填入（不回显内容）。');
    pollLogin();
  }catch(e){ setLoginMsg('没填进去：'+e.message,'err'); }
  finally{ if(bt) bt.disabled=false; }
}
async function clickBtn(i, t, b){
  if(/同意|接受|已知晓/.test(t) && !confirm('「'+t+'」是协议类按钮，确认是你本人同意？')) return;
  if(b) b.disabled=true;
  try{ await postJSON('/login/click',{i}); setLoginMsg('已点「'+t+'」。'); pollLogin(); }
  catch(e){ setLoginMsg('没点成：'+e.message,'err'); }
  finally{ if(b) b.disabled=false; }
}
function toggleTap(force){
  tapOn = force===undefined ? !tapOn : !!force;
  document.getElementById('tapwrap').hidden=!tapOn;
  if(tapOn) document.getElementById('tapimg').src='/login/shot?_'+Date.now();
}
document.getElementById('tapimg').addEventListener('click', async ev=>{
  const im=ev.currentTarget, r=im.getBoundingClientRect();
  if(!im.naturalWidth) return;
  const x=Math.round((ev.clientX-r.left)/r.width*im.naturalWidth);
  const y=Math.round((ev.clientY-r.top)/r.height*im.naturalHeight);
  try{
    await postJSON('/login/tap',{x,y});
    setLoginMsg('点了 ('+x+','+y+')，正在刷新截图…');
    setTimeout(()=>{ im.src='/login/shot?_'+Date.now(); },1200);
  }catch(e){ setLoginMsg('没点成：'+e.message,'err'); }
});


// —— 画面（MJPEG 推流） ——
let screenOn=false;

// 舞台始终按 16:9 精确算：可用宽、可用高、上限 1200 三者取小。
// 只设 width:100% + max-height 会把盒子拉得比 16:9 更扁，游戏画面看起来就被压扁。
function fitScreen(){
  const view=document.getElementById('v-view'), screen=document.getElementById('screen');
  if(!view || !screen || !view.classList.contains('on') || document.fullscreenElement) return;
  let used=0, n=0;
  for(const el of view.children){
    if(el===screen) continue;
    const h=el.getBoundingClientRect().height;
    if(h>0){ used+=h; n+=1; }
  }
  const gap=8*(Math.max(0,n-1))+12;
  const availW=Math.max(240, view.clientWidth-6);
  const availH=Math.max(150, view.clientHeight-used-gap);
  const w=Math.min(availW, availH*16/9, 1200);
  screen.style.width=Math.round(w)+'px';
  screen.style.height=Math.round(w*9/16)+'px';
}
function toggleFullscreen(){
  const el=document.getElementById('screen');
  if(document.fullscreenElement){ document.exitFullscreen?.(); return; }
  const p=el.requestFullscreen?.() || el.webkitRequestFullscreen?.();
  if(p && p.then) p.then(()=>{ try{ screen.orientation?.lock?.('landscape'); }catch(e){} }).catch(()=>{});
}
document.addEventListener('fullscreenchange', ()=>{
  if(!document.fullscreenElement){ try{ screen.orientation?.unlock?.(); }catch(e){} }
  setTimeout(fitScreen,60);
});
window.addEventListener('resize', ()=>{ if(cur==='view') fitScreen(); });
window.addEventListener('orientationchange', ()=>setTimeout(fitScreen,120));

function startScreen(){
  hideQr();
  if(screenOn && screenImg) return; screenOn=true;
  const box=document.getElementById('screen');
  const img=new Image(); screenImg=img;
  img.onload=()=>{ if(screenImg!==img) return; box.innerHTML=''; box.appendChild(img); fitScreen(); };
  img.onerror=()=>{ if(screenImg!==img) return;
    setTimeout(()=>{ if(screenImg===img) img.src='/frame?_' + Date.now(); }, 2000); };
  // 按舞台 CSS 像素取帧：手机不至于过小，桌面也不至于糊成一片；上限 1280。
  const 目标宽=Math.min(1280, Math.max(960, Math.round((window.devicePixelRatio||1)*(box.clientWidth||960))));
  img.src='/frame?w='+目标宽+'&_'+Date.now();
}

// —— 主动介入：点/长按/拖动画面 = 操作游戏；ESC/回车/空格 = 按键 ——
let actOn=false;
function toggleAct(){
  actOn=!actOn;
  const b=document.getElementById('actBtn'), s=document.getElementById('screen');
  b.classList.toggle('on',actOn);
  b.setAttribute('aria-pressed',actOn?'true':'false');
  b.textContent = actOn ? '介入中 · 操作画面' : '主动介入';
  s.classList.toggle('act',actOn);
  document.getElementById('actTip').textContent = actOn
    ? '已开启：点=点游戏，长按=按住，拖动=拖；下面三个键也发到游戏'
    : '关：只看画面；开：点/按/拖画面 = 操作游戏';
}
function 画面比例(ev){
  const box=document.getElementById('screen'), im=box.querySelector('img');
  if(!im || !im.naturalWidth) return null;
  const r=im.getBoundingClientRect();
  const scale=Math.min(r.width/im.naturalWidth, r.height/im.naturalHeight);
  const dw=im.naturalWidth*scale, dh=im.naturalHeight*scale;
  const ox=r.left+(r.width-dw)/2, oy=r.top+(r.height-dh)/2;
  return {fx:(ev.clientX-ox)/dw, fy:(ev.clientY-oy)/dh, br:box.getBoundingClientRect()};
}
let 按下=null;
const 画布=document.getElementById('screen');
画布.addEventListener('contextmenu', ev=>{ if(actOn) ev.preventDefault(); });
画布.addEventListener('pointerdown', ev=>{
  if(!actOn) return;
  if(ev.pointerType==='mouse' && ev.button!==0) return;
  const p=画面比例(ev);
  if(!p || p.fx<0 || p.fx>1 || p.fy<0 || p.fy>1) return;
  按下={p, x:ev.clientX, y:ev.clientY, t:Date.now()};
  画布.setPointerCapture?.(ev.pointerId);
  ev.preventDefault();
});
画布.addEventListener('pointerup', async ev=>{
  if(!actOn || !按下) return;
  const 起=按下; 按下=null;
  const p=画面比例(ev); if(!p) return;
  if(起.p.fx<0||起.p.fx>1||起.p.fy<0||起.p.fy>1) return;
  if(p.fx<0||p.fx>1||p.fy<0||p.fy>1) return;
  const 按住=Date.now()-起.t, 位移=Math.hypot(ev.clientX-起.x, ev.clientY-起.y);
  const body={fx:起.p.fx, fy:起.p.fy};
  let 说明='点';
  if(位移>10){ body.toFx=p.fx; body.toFy=p.fy; 说明='拖动'; }
  else if(按住>450){ body.hold=按住; 说明='长按'; }
  ev.preventDefault();
  try{
    const res=await postJSON('/screen/click', body);
    if(!res || res.ok!==true) throw new Error('浏览器没响应');
    const br=p.br, dot=document.createElement('div');
    dot.className='ripple';
    dot.style.left=(ev.clientX-br.left)+'px';
    dot.style.top=(ev.clientY-br.top)+'px';
    画布.appendChild(dot); setTimeout(()=>dot.remove(),700);
  }catch(e){
    document.getElementById('actTip').textContent=说明+'没生效：'+(e.message||e);
  }
});
画布.addEventListener('pointercancel', ()=>{ 按下=null; });
document.querySelectorAll('.vkey').forEach(b=>{
  b.addEventListener('click', async ()=>{
    if(!actOn){ document.getElementById('actTip').textContent='先点「主动介入」再按键'; return; }
    try{
      const res=await postJSON('/screen/key',{key:b.dataset.key});
      if(!res || res.ok!==true) throw new Error('浏览器没响应');
      b.classList.add('hit'); setTimeout(()=>b.classList.remove('hit'),150);
    }catch(e){
      document.getElementById('actTip').textContent='按键没生效：'+(e.message||e);
    }
  });
});

// 支持 #logs / #view 直达（方便书签和截图）
function fromHash(){
  const h=location.hash.slice(1);
  applyView(页.includes(h)?h:'tasks');
}
window.addEventListener('hashchange', fromHash);
poll(); setInterval(poll,2000); setInterval(pollLogin,2500); fromHash();
