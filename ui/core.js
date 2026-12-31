"use strict";
const by = id => document.getElementById(id);
const el = (tag, text, cls) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
const fmt = n => Number(n).toLocaleString("zh-CN");
function icon(id,small=false) {
  const ns="http://www.w3.org/2000/svg",svg=document.createElementNS(ns,"svg"),use=document.createElementNS(ns,"use");
  svg.setAttribute("class",small?"i sm":"i"); svg.setAttribute("aria-hidden","true");
  use.setAttribute("href","#i-"+id); svg.append(use);return svg;
}
function getLocal(k){try{return localStorage.getItem(k)}catch{return null}}
function setLocal(k,value){try{localStorage.setItem(k,value)}catch{}}
function theme(value){
  const now=value==="light"?"light":"dark";
  document.documentElement.dataset.theme=now;
  const msg=now==="light"?"切换为深色":"切换为浅色";
  by("theme").setAttribute("aria-label",msg);by("theme").dataset.tip=msg;
}
theme(getLocal("tp.color"));
by("theme").onclick=()=>{
  theme(document.documentElement.dataset.theme==="light"?"dark":"light");setLocal("tp.color",document.documentElement.dataset.theme);
};
let toastTimer;
function toast(msg) {
  const t=by("toast");
  t.hidden=false;t.textContent=msg;
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.hidden=true,2200);
}
function cmd(id,title,fn){
  const b=el("button",undefined,"icon-btn");b.type="button";
  b.setAttribute("aria-label",title);b.dataset.tip=title;
  b.append(icon(id,true));b.onclick=fn;return b;
}
async function copyText(text,button){
  try{
    await navigator.clipboard.writeText(text);
    if(button){
      button.replaceChildren(icon("check",true));button.dataset.tip="已复制";
      setTimeout(()=>{button.replaceChildren(icon("copy",true));button.dataset.tip=button.getAttribute("aria-label")},1450);
    }
    toast("已复制到剪贴板");
  }catch{
    toast("未获得剪贴板权限，可选中文字手动复制。");
  }
}
function copyButton(value,title="复制代码"){
  const b=cmd("copy",title,()=>copyText(typeof value==="function"?value():value,b));return b;
}
function mark(seg,pos) {
  seg.dataset.pos=String(pos);
  seg.querySelectorAll("button").forEach((btn,i)=>btn.setAttribute("aria-pressed",String(pos===i)));
}
document.querySelectorAll(".seg").forEach(group=>{
  group.addEventListener("keydown",e=>{
    if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;
    const opts=[...group.querySelectorAll("button:not(:disabled)")]; if(!opts.length)return;
    e.preventDefault();
    const idx=e.key==="Home"?0:e.key==="End"?opts.length-1:(opts.indexOf(e.target)+(e.key==="ArrowLeft"?-1:1)+opts.length)%opts.length;
    opts[idx].focus(); opts[idx].click();
  });
});
function simpleCode(text){
  const frag=document.createDocumentFragment();
  const lexical=/("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|#[^\n]*|\b(?:def|if|else|elif|in|return|for|raise|try|except|and|not|or|from|import|as|pass|while|True|False|None)\b|\b\d+\b|[a-zA-Z_]\w*(?=\s*\())/g;
  text.split(lexical).forEach((s,i)=>{
    if(i%2===0){frag.append(document.createTextNode(s));return;}
    const cls=/^[\d]/.test(s)?"num":/^['"]/.test(s)?"str":s.startsWith("#")?"comment":
      /^(?:def|if|else|elif|in|return|for|raise|try|except|and|not|or|from|import|as|pass|while|True|False|None)$/.test(s)?"key":"fn";
    frag.append(el("span",s,"syn-"+cls));
  });
  return frag;
}
function editor(name,lines,copy){
  const box=el("div",undefined,"editor");
  const head=el("div",undefined,"editor-head spread"),left=el("div",undefined,"row");
  left.append(icon("code",true),el("span",name));head.append(left,copyButton(copy));
  const pre=el("pre",undefined,"diff");
  for(const [n,text,kind] of lines){
    const line=el("span",undefined,"code-line "+(kind||""));
    const no=el("span",n,"lineno"),sign=el("span",kind==="plus"?"+":kind==="minus"?"−":kind==="issue"?"!":" ","sign");
    no.setAttribute("aria-hidden","true");sign.setAttribute("aria-hidden","true");
    const code=el("code");code.append(simpleCode(text||" "));
    line.append(no,sign,code);pre.append(line);
  }
  box.append(head,pre);
  return box;
}
document.querySelectorAll("dialog").forEach(d=>d.addEventListener("click",e=>{
  if(e.target!==d)return;
  const r=d.getBoundingClientRect();
  if(e.clientY<r.top||e.clientY>r.bottom||e.clientX<r.left||e.clientX>r.right)d.close();
}));
