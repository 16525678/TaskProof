"use strict";
// Chrome regression and independent Python/JS differential check. No server required.
const {chromium}=require("playwright");
const fs=require("node:fs"),path=require("node:path"),{pathToFileURL}=require("node:url");
const assert=require("node:assert/strict");
const root=path.resolve(__dirname,"..");
const file=pathToFileURL(path.join(root,"DeepSeek-演示.html")).href;
const dir=path.resolve(process.argv[2]||".");
const read=name=>JSON.parse(fs.readFileSync(path.join(root,"experiment09",name+".json"),"utf8"));
const out=name=>path.join(dir,name);
fs.mkdirSync(dir,{recursive:true});
async function ready(p){
  await p.evaluate(async()=>{
    await document.fonts.ready;
    await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
  });
}
async function snap(p,name){
  await p.mouse.move(0,0);await ready(p);
  await p.screenshot({path:out(name+".jpg"),type:"jpeg",quality:94,animations:"disabled"});
}
async function fit(p,width,tag){
  await p.setViewportSize({width,height:width<500?880:990});await ready(p);
  const errors=await p.evaluate(()=>{
    const list=[];
    if(document.documentElement.scrollWidth>innerWidth)list.push("document");
    const h=document.querySelector(".barhead").getBoundingClientRect();
    if(h.height>135)list.push("header");
    const nav=document.querySelector(".navgroup");
    const a=nav.querySelector("[aria-current]");
    if(Math.abs(parseFloat(nav.style.getPropertyValue("--lx"))-a.offsetLeft)>1)list.push("lens offset");
    if(Math.abs(parseFloat(nav.style.getPropertyValue("--lw"))-a.offsetWidth)>1)list.push("lens width");
    for(const node of document.querySelectorAll(".navgroup a,.navtools,.hero h1,.study,.sandbox9,.bRoutes>div,.bPoints button,.bFields label,.bVerdict,.chart9>div,.bounds-grid h3,#bPicker button,.bSource,.bound-note summary,#bHint")){
      const r=node.getBoundingClientRect();
      if(r.right>innerWidth+1||r.left< -1||node.scrollWidth>node.clientWidth+2)
        list.push([node.id||node.tagName,node.textContent.slice(0,12),node.scrollWidth,node.clientWidth]);
    }
    return list;
  });
  assert.deepEqual(errors,[],tag+" "+width+": "+JSON.stringify(errors));
}

async function diff(p){
 const records=[...Object.values(read("history")).flat(),...read("mutations")];
 const jobs=records.map(x=>[x.task,x.expression]);
 const values=await p.evaluate(arr=>{
   const pkg=JSON.parse(document.querySelector("#bundle").textContent).bounds;
   return arr.map(([task,expr])=>{
      const x=analyzeBoundary(pkg.tasks[task],pkg.four.cases[task].probes,expr);
      return [x.single,x.public,x.holdout,x.four,x.witness];
   });
 },jobs);
 for(const [i,r] of records.entries()){
   const d=r.decisions;
   assert.deepEqual(values[i],[d.single.accept,d.public.accept,d.holdout.accept,r.equivalent===true,r.witness],
                    "Python/JS mismatch: "+r.task+" "+r.expression);
 }
 const bad=await p.evaluate(()=>["n <= 0001","n <= -1","n!=",null,"1 <= n > 2","n == 9999999",
  "n > 0\n","n == 0 ","n <\t1","<b>not code</b>","n >= x()","n < ８","0< n <= 3","n < 3\n\n"].filter(x=>parseBoundary(x)));
 assert.deepEqual(bad,[]);
 console.log("Python / embedded JS parity:",values.length,"cases; invalid grammar x14 rejected");
}

(async()=>{
 const browser=await chromium.launch({channel:"chrome",headless:true,args:["--disable-background-networking","--no-first-run"]});
 try{
   const ctx=await browser.newContext({offline:true,acceptDownloads:true,locale:"zh-CN",viewport:{width:1440,height:960}});
   const p=await ctx.newPage(),loc=s=>p.locator(s),click=s=>loc(s).click(),errors=[];
   p.setDefaultTimeout(50000);
   p.on("request",r=>{if(r.url()!==file)errors.push("outside: "+r.url().slice(0,35))});
   p.on("pageerror",e=>errors.push(e.message));
   p.on("console",m=>{if(m.type()==="error")errors.push(m.text().slice(0,95))});
   await p.goto(file);await ready(p);
   assert.equal(await loc("#glassToggle").getAttribute("aria-pressed"),"true");
   assert.match(await loc(".navline").evaluate(n=>getComputedStyle(n).backdropFilter),/blur/);
   assert.equal(await loc("#caseTable").evaluate(n=>getComputedStyle(n).backdropFilter),"none");
   const heroBox=await loc(".hero-art").boundingBox();
   await p.mouse.move(heroBox.x+165,heroBox.y+114);
   await p.waitForFunction(()=>document.querySelector(".hero-art").style.getPropertyValue("--slip")!=="");
   const startBox=await loc("#start").boundingBox();
   await p.mouse.move(startBox.x+20,startBox.y+12);
   await p.waitForFunction(()=>document.querySelector("#start").style.getPropertyValue("--mx")!=="");
   await click("#glassToggle");
   await p.reload();await ready(p);
   assert.equal(await loc("html").getAttribute("data-glass"),"off");
   assert.equal(await loc(".navline").evaluate(n=>getComputedStyle(n).backdropFilter),"none");
   await snap(p,"reduced");
   await click("#glassToggle");await p.reload();await ready(p);
   assert.equal(await loc("html").getAttribute("data-glass"),"on");
   await p.emulateMedia({reducedMotion:"reduce"});
   await p.mouse.move(heroBox.x+202,heroBox.y+125);await ready(p);
   assert.equal(await loc(".hero-art").evaluate(n=>n.style.getPropertyValue("--slip")),"");
   const dev=await ctx.newCDPSession(p);
   await dev.send("Emulation.setEmulatedMedia",{features:[
       {name:"prefers-reduced-transparency",value:"reduce"},{name:"prefers-reduced-motion",value:"reduce"}]});
   await p.waitForFunction(()=>document.documentElement.dataset.glass==="off");
   assert.equal(await loc("#glassToggle").getAttribute("aria-disabled"),"true");
   await dev.send("Emulation.setEmulatedMedia",{features:[{name:"prefers-reduced-motion",value:"reduce"}]});
   await p.waitForFunction(()=>document.documentElement.dataset.glass==="on");
   await p.emulateMedia({reducedMotion:"reduce",forcedColors:"active"});
   await p.waitForFunction(()=>document.documentElement.dataset.glass==="off");
   await p.emulateMedia({reducedMotion:"reduce",forcedColors:"none"});
   await p.waitForFunction(()=>document.documentElement.dataset.glass==="on");
   console.log("Pointer changes, glass on/off after reload, reduced motion/transparency, forced colors OK");
   await diff(p);
   await click('a[href="#bounds"]');await ready(p);
   await p.waitForFunction(()=>document.querySelector('.navgroup [aria-current]').hash==='#bounds');
   assert.match(await loc("#bScore").textContent(),/105.*108.*110/);
   assert.equal(await loc(".bPoints button").count(),4);
   await click("#bOriginal");assert.match(await loc("#payload").textContent(),/04-source-page/);
   await p.keyboard.press("Escape");
   await click("#bPicker button:nth-child(2)");
   assert.match(await loc("#bVerdict").textContent(),/n = 0/);
   await click("#bOriginal");assert.match(await loc("#payload").textContent(),/03-page-cap-0/);
   await p.keyboard.press("Escape");
   await click("#bPicker button:nth-child(3)");
   assert.equal(await loc("#bOriginal").isVisible(),false);
   assert.match(await loc("#bVerdict").textContent(),/50002/);
   assert.equal(await loc(".bPoints button[data-fail=true] code").textContent(),"1000000");
   await snap(p,"bounds");
   await click("#theme");await snap(p,"bounds-light");await click("#theme");
   const widths=[1600,1440,1121,1080,981,980,945,892,866,865,810,768,761,760,630,591,510,490,481,480,419,390,375,361,360,344,320];
   for(const width of widths)await fit(p,width,"bounds");
   await p.setViewportSize({width:390,height:884});await click('a[href="#bounds"]');await ready(p);
   await loc(".sandbox9").evaluate(n=>n.scrollIntoView({block:"start",behavior:"instant"}));await snap(p,"bounds-phone");
   await p.setViewportSize({width:1440,height:960});
   await click("#bPicker button:nth-child(4)");
   assert.match(await loc("#bVerdict").textContent(),/1536/);
   await loc("#bPicker button").last().press("Home");assert.equal(await loc("#bPicker").getAttribute("data-pos"),"0");
   await loc("#bExpr").fill("<invalid>");
   assert.equal(await loc("#bExpr").getAttribute("aria-invalid"),"true");assert.equal(await loc("#bVerdict invalid").count(),0);
   await click("#bRestore");assert.equal(await loc("#bExpr").inputValue(),"0 <= n <= 50");
   const tasks=await loc("#bTask option").evaluateAll(nodes=>nodes.map(n=>n.value));
   assert.equal(tasks.length,14);
   for(const task of tasks){
     await loc("#bTask").selectOption(task);
     assert.equal(await loc("#bVerdict").getAttribute("data-kind"),"pass");
     for(let i=0;i<4;i++){
       await loc(".bPoints button").nth(i).click();
       assert.equal(await loc(".bPoints [data-fail=true]").count(),1);
       assert.equal(await loc(".bPoints button").nth(i).getAttribute("data-fail"),"true");
       assert.equal(await loc("#bVerdict").getAttribute("data-kind"),"miss");
     }
   }
   const [download]=await Promise.all([p.waitForEvent("download"),click("#exportBounds")]);
   const obj=JSON.parse(fs.readFileSync(await download.path(),"utf8"));
   assert.deepEqual(obj.results,read("results"));assert.deepEqual(obj.four,read("fourpoint"));
   assert.deepEqual(errors,[]);
   console.log(widths.length,"widths (320–1600), 14 tasks, 56 leave-one-out examples, export & keyboard & source dialogs OK");
   console.log("offline request exceptions=0 errors=0 Chrome",browser.version());
   await ctx.close();
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
