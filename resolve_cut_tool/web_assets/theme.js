/* Run before CSS so a saved light theme is applied before the first paint. */
(()=>{
 'use strict';
 const key='resolve-cut-theme',root=document.documentElement;
 let mode='dark';
 try{if(localStorage.getItem(key)==='light')mode='light';}catch(_){/* Storage may be disabled. */}
 function apply(value){
  mode=value==='light'?'light':'dark';root.dataset.theme=mode;
  const button=document.getElementById('theme-toggle');
  if(button){button.setAttribute('aria-checked',String(mode==='light'));button.title=mode==='light'?'다크 모드로 전환':'라이트 모드로 전환';}
 }
 apply(mode);
 document.addEventListener('DOMContentLoaded',()=>{
  apply(mode);const button=document.getElementById('theme-toggle');
  if(button)button.addEventListener('click',()=>{
   apply(mode==='dark'?'light':'dark');try{localStorage.setItem(key,mode);}catch(_){}
  });
 });
 window.addEventListener('storage',event=>{if(event.key===key||event.key===null)apply(event.newValue);});
})();
