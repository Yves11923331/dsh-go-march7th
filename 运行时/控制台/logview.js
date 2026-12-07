// —— 单份日志页：每 2 秒拉一次尾巴（日志名来自 ?f=，服务端校验过） ——
const 日志文件=new URLSearchParams(location.search).get('f');
async function tick(){
  try{
    const t=await (await fetch('/logtail?f='+encodeURIComponent(日志文件)+'&n=400')).text();
    const el=document.getElementById('term');
    const atBottom=el.scrollTop+el.clientHeight>=el.scrollHeight-40;
    el.innerHTML=t.split('\n').map(l=>`<div class="${paint(l)}">${esc(l)||'&nbsp;'}</div>`).join('');
    if(atBottom) el.scrollTop=el.scrollHeight;
    document.getElementById('meta').textContent=t.split('\n').length+' 行';
  }catch(e){}
}
tick(); setInterval(tick,2000);
