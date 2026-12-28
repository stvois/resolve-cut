'use strict';
const search=document.getElementById('search'),sections=[...document.querySelectorAll('main section')],links=[...document.querySelectorAll('nav a')];
function filterManual(){const query=search.value.trim().toLocaleLowerCase();let count=0;for(const section of sections){const match=!query||section.textContent.toLocaleLowerCase().includes(query);section.hidden=!match;if(match)count++;const link=links.find(a=>a.getAttribute('href')==='#'+section.id);if(link)link.hidden=!match;}document.getElementById('search-count').textContent=query?`${count}개 항목`:'목차에서 바로 이동하세요';document.getElementById('no-results').hidden=count!==0;}
search.addEventListener('input',filterManual);filterManual();
for(const link of [...links,...document.querySelectorAll('.pills a')])link.addEventListener('click',()=>{search.value='';filterManual();});
const theme=document.getElementById('theme');function applyTheme(light){document.body.classList.toggle('light',light);theme.textContent=light?'다크 모드':'라이트 모드';theme.setAttribute('aria-pressed',String(light));}
let light=false;try{light=localStorage.getItem('resolve-cut-manual-light')==='true';}catch{}applyTheme(light);theme.onclick=()=>{light=!light;applyTheme(light);try{localStorage.setItem('resolve-cut-manual-light',String(light));}catch{}};
document.getElementById('print').onclick=()=>{for(const detail of document.querySelectorAll('details')){detail.dataset.printOpen=String(detail.open);detail.open=true;}window.print();};
window.addEventListener('afterprint',()=>{for(const detail of document.querySelectorAll('details'))if(detail.dataset.printOpen!==undefined){detail.open=detail.dataset.printOpen==='true';delete detail.dataset.printOpen;}});
function saveManualFile(url){const link=document.createElement('a');link.href=url;link.download='ResolveCut_사용매뉴얼_공유용.html';document.body.append(link);link.click();link.remove();}
document.getElementById('download').onclick=()=>{
 if(document.documentElement.dataset.standalone!=='true'){saveManualFile('manual-download');return;}
 const copy=document.documentElement.cloneNode(true);copy.querySelector('body').classList.remove('light');copy.querySelector('#search').value='';copy.querySelector('#search').removeAttribute('value');
 for(const section of copy.querySelectorAll('main section,nav a'))section.removeAttribute('hidden');copy.querySelector('#no-results').setAttribute('hidden','');
 const url=URL.createObjectURL(new Blob(['<!doctype html>\n'+copy.outerHTML],{type:'text/html;charset=utf-8'}));saveManualFile(url);setTimeout(()=>URL.revokeObjectURL(url),30000);
};
