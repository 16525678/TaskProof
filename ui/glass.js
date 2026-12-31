/* Off by default when accessibility settings or platform capabilities require it. */
;(() => {
  "use strict";
  const root=document.documentElement, toggle=document.getElementById("glassToggle");
  const reduce=matchMedia("(prefers-reduced-motion: reduce)");
  const opacity=matchMedia("(prefers-reduced-transparency: reduce)");
  const contrast=matchMedia("(forced-colors: active)");
  const supported=CSS.supports("backdrop-filter","blur(1px)")||CSS.supports("-webkit-backdrop-filter","blur(1px)");
  const key="tp.glass";
  let wanted=true, motion=false, last=null, frame=0, point=null;
  try{wanted=localStorage.getItem(key)!=="off"}catch{}
  function leave(){
    if(frame)cancelAnimationFrame(frame);
    if(last)for(const prop of ["--mx","--my","--ax","--ay","--slip"])last.style.removeProperty(prop);
    frame=0;last=null;point=null;
  }
  function apply(){
    const locked=opacity.matches||contrast.matches||!supported;
    const on=wanted&&!locked;
    root.dataset.glass=on?"on":"off";
    toggle.setAttribute("aria-pressed",String(on));
    toggle.setAttribute("aria-disabled",String(locked));
    const title=locked?(supported?"系统已要求降低透明度或使用高对比度":"浏览器不支持背景模糊"):
        on?"关闭液态玻璃":"开启液态玻璃";
    toggle.dataset.tip=title;toggle.setAttribute("aria-label","液态玻璃");
    toggle.setAttribute("aria-description",title);
    motion=on&&!reduce.matches;
    if(!motion)leave();
  }
  toggle.addEventListener("click",()=>{
    if(toggle.getAttribute("aria-disabled")==="true")return;
    wanted=!wanted;
    try{localStorage.setItem(key,wanted?"on":"off")}catch{}
    apply();
  });
  for(const pref of [reduce,opacity,contrast])pref.addEventListener("change",apply);
  window.addEventListener("storage",e=>{
    if(e.key===key||e.key===null){wanted=e.newValue!=="off";apply()}
  });
  apply();

  // Keep the active lens under the actual text width, including zoom and wrapping.
  const nav=document.querySelector(".navgroup");
  let lensFrame=0;
  function measure(){
    lensFrame=0;
    const selected=nav.querySelector("[aria-current]");
    if(!selected){delete nav.dataset.lens;return}
    const x=selected.offsetLeft+"px",w=selected.offsetWidth+"px";
    if(x!==nav.style.getPropertyValue("--lx"))nav.style.setProperty("--lx",x);
    if(w!==nav.style.getPropertyValue("--lw"))nav.style.setProperty("--lw",w);
    nav.dataset.lens="";
  }
  function schedule(){if(!lensFrame)lensFrame=requestAnimationFrame(measure)}
  new MutationObserver(schedule).observe(nav,{subtree:true,attributes:true,attributeFilter:["aria-current"]});
  if("ResizeObserver" in window){
    const ro=new ResizeObserver(schedule);ro.observe(nav);
    for(const child of nav.children)ro.observe(child);
  }
  window.addEventListener("resize",schedule,{passive:true});measure();
  if(document.fonts)document.fonts.ready.then(schedule);

  // One animation frame per pointer sample group. Nothing runs while idle.
  function draw(){
    frame=0;if(!motion||!last||!point)return;
    const r=last.getBoundingClientRect();
    if(!r.width||!r.height)return;
    const scale=(v,start,size)=>Math.min(1,Math.max(0,(v-start)/size));
    const x=scale(point.x,r.left,r.width),y=scale(point.y,r.top,r.height);
    if(last.matches(".hero-art,.visual")){
      last.style.setProperty("--ax",((.5-y)*12).toFixed(2)+"deg");
      last.style.setProperty("--ay",((x-.5)*16).toFixed(2)+"deg");
      last.style.setProperty("--slip",((x-.5)*163).toFixed(1)+"px");
    }else{
      last.style.setProperty("--mx",(x*100).toFixed(1)+"%");
      last.style.setProperty("--my",(y*100).toFixed(1)+"%");
    }
  }
  document.addEventListener("pointermove",e=>{
    if(!motion||e.pointerType==="touch")return;
    const hit=e.target.closest(".navline,.hero-art,.visual,.primary,.main-actions .btn,.smallbtn");
    if(last!==hit){leave();last=hit}
    if(!last)return;
    point={x:e.clientX,y:e.clientY};
    if(!frame)frame=requestAnimationFrame(draw);
  },{passive:true});
  document.documentElement.addEventListener("pointerleave",leave);
  window.addEventListener("blur",leave);
  window.addEventListener("scroll",leave,{passive:true});
  document.addEventListener("visibilitychange",leave);
  document.addEventListener("click",e=>{
    const pressed=e.target.closest(".seg button,.navtools .icon-btn");
    if(!pressed||!motion||typeof pressed.animate!=="function")return;
    pressed.animate([{scale:".95"},{scale:"1.036",offset:.62},{scale:"1"}],
        {duration:330,easing:"cubic-bezier(.16,.76,.32,1)"});
  });
})();
