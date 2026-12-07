// —— 日志着色与转义：主页面和单份日志页共用 ——
const P=[
 [/ERROR|错误|失败|Exception|Traceback|❌|没跑起来/i,'err'],
 [/WARNING|警告|超时|重试|⚠/,'warn'],
 [/已领取|完成|成功|就绪|正常|OK\b/i,'ok'],
 [/当前界面|切换到|进入云游戏|排队|开始/,'info'],
];
function paint(line){
  for(const [re,cls] of P) if(re.test(line)) return cls;
  return '';
}
// 日志和任务名都要先转义再拼 innerHTML：日志里出现 <img onerror=…> 不能当 HTML 执行。
function esc(s){
  return String(s).replace(/[&<>"']/g, c => (
    {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
