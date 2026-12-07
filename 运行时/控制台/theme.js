// —— 主题：三个页面共用（默认跟随系统，手动切换记在 localStorage）——
function applyTheme(t){
  document.documentElement.dataset.theme=t;
  localStorage.setItem('theme',t);
}
document.documentElement.dataset.theme=new URLSearchParams(location.search).get('theme')
  || localStorage.getItem('theme')
  || (matchMedia('(prefers-color-scheme: light)').matches?'light':'dark');
function toggleTheme(){
  applyTheme(document.documentElement.dataset.theme==='dark'?'light':'dark');
}
