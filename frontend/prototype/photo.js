/* Reads a photo of a medicine box in the browser: the photo never leaves the phone.
   1. PP-OCRv6 small finds the lines of print and reads them (photo/det.onnx, photo/rec.onnx, run by onnxruntime-web).
   2. PAPhoto.match says which medicine those lines name. It is the same as backend/app/services/box_text.py and takes
      its names from photo/names.json, which database/palestine/build_demo.py writes; keep the two alike. */
(function(){
'use strict';
const HERE=new URL('photo/',document.currentScript.src).href,STORE='pharma-photo-1';
const FILES=[['ort-wasm.wasm.gz',3799585],['det.onnx',4972782],['rec.onnx',6108717]];
const SIDE=736,LONG=1280,MOST=26;
let ready=null,vocab=null;

/* ---------- the networks, fetched once and kept ---------- */
async function bytes(name,seen){
 const url=HERE+name;let keep=null;
 try{keep=await caches.open(STORE);const hit=await keep.match(url);if(hit){const b=await hit.arrayBuffer();seen(b.byteLength);return b}}catch(e){}
 const r=await fetch(url);if(!r.ok)throw new Error(name+' '+r.status);
 const parts=[];let got=0;
 if(r.body&&r.body.getReader){const rd=r.body.getReader();for(;;){const {done,value}=await rd.read();if(done)break;parts.push(value);got+=value.length;seen(got)}}
 else{const b=await r.arrayBuffer();parts.push(new Uint8Array(b));seen(b.byteLength)}
 const blob=new Blob(parts);try{if(keep)await keep.put(url,new Response(blob,{headers:{'Content-Type':'application/octet-stream'}}))}catch(e){}
 return blob.arrayBuffer()}
const script=src=>new Promise((ok,no)=>{const s=document.createElement('script');s.src=src;s.onload=ok;s.onerror=()=>no(new Error('script '+src));document.head.append(s)});
function start(progress){
 if(ready)return ready;
 const all=FILES.reduce((n,f)=>n+f[1],0),have=FILES.map(()=>0);
 const say=i=>n=>{have[i]=Math.min(n,FILES[i][1]);progress&&progress(have.reduce((a,b)=>a+b,0)/all)};
 ready=(async()=>{
  const [wasm,det,rec,chars]=await Promise.all([...FILES.map((f,i)=>bytes(f[0],say(i))),fetch(HERE+'chars.json').then(r=>r.json())]);
  const open=new Response(new Blob([wasm]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
  if(!window.ort)await script(HERE+'ort.wasm.min.js');
  const w=window.ort.env.wasm;w.wasmPaths=HERE;w.wasmBinary=await open;w.numThreads=1;w.proxy=true;window.ort.env.logLevel='error';
  const o={executionProviders:['wasm'],graphOptimizationLevel:'all'};
  const d=await window.ort.InferenceSession.create(new Uint8Array(det),o),r=await window.ort.InferenceSession.create(new Uint8Array(rec),o);
  return {det:d,rec:r,chars}})();
 ready.catch(()=>{ready=null});return ready}

/* ---------- finding the lines ---------- */
const canvas=(w,h)=>{const c=document.createElement('canvas');c.width=w;c.height=h;return c};
const pen=c=>{const x=c.getContext('2d',{willReadFrequently:true});x.imageSmoothingEnabled=true;x.imageSmoothingQuality='high';return x};
function tensor(c){                                        /* blue, green, red in -1..1, as the networks were taught */
 const {width:w,height:h}=c,p=pen(c).getImageData(0,0,w,h).data,n=w*h,t=new Float32Array(3*n);
 for(let i=0,j=0;i<n;i++,j+=4){t[i]=p[j+2]/127.5-1;t[n+i]=p[j+1]/127.5-1;t[2*n+i]=p[j]/127.5-1}
 return new window.ort.Tensor('float32',t,[1,3,h,w])}
function hull(pts){pts.sort((a,b)=>a[0]-b[0]||a[1]-b[1]);const cross=(o,a,b)=>(a[0]-o[0])*(b[1]-o[1])-(a[1]-o[1])*(b[0]-o[0]),half=ps=>{const s=[];for(const p of ps){while(s.length>1&&cross(s[s.length-2],s[s.length-1],p)<=0)s.pop();s.push(p)}s.pop();return s};
 return pts.length<3?pts:[...half(pts),...half(pts.slice().reverse())]}
function tight(pts){                                       /* the smallest rectangle round the points: centre, width, height, angle */
 const h=hull(pts);let best=null;
 for(let i=0;i<h.length;i++){const a=h[i],b=h[(i+1)%h.length],an=Math.atan2(b[1]-a[1],b[0]-a[0]),c=Math.cos(an),s=Math.sin(an);let x0=1e9,x1=-1e9,y0=1e9,y1=-1e9;
  for(const p of h){const x=p[0]*c+p[1]*s,y=p[1]*c-p[0]*s;if(x<x0)x0=x;if(x>x1)x1=x;if(y<y0)y0=y;if(y>y1)y1=y}
  const area=(x1-x0)*(y1-y0);if(!best||area<best.area){const mx=(x0+x1)/2,my=(y0+y1)/2;best={area,x:mx*c-my*s,y:mx*s+my*c,w:x1-x0,h:y1-y0,a:an}}}
 if(!best)return null;
 while(best.a>Math.PI/4){best.a-=Math.PI/2;[best.w,best.h]=[best.h,best.w]}while(best.a<-Math.PI/4){best.a+=Math.PI/2;[best.w,best.h]=[best.h,best.w]}
 return best}
async function lines(net,src){
 const {width:W,height:H}=src;let k=Math.min(W,H)<SIDE?SIDE/Math.min(W,H):1;if(Math.max(W,H)*k>LONG)k=LONG/Math.max(W,H);
 const w=Math.max(32,Math.round(W*k/32)*32),h=Math.max(32,Math.round(H*k/32)*32),c=canvas(w,h);pen(c).drawImage(src,0,0,w,h);
 const out=await net.det.run({[net.det.inputNames[0]]:tensor(c)}),p=out[net.det.outputNames[0]].data,on=new Uint8Array(w*h);
 for(let y=0;y<h;y++)for(let x=0;x<w;x++)if(p[y*w+x]>.3){on[y*w+x]=1;if(x)on[y*w+x-1]|=1;if(y){on[y*w+x-w]|=1;if(x)on[y*w+x-w-1]|=1}}
 const found=[],stack=[];
 for(let s=0;s<on.length;s++)if(on[s]===1){
  let n=0,sum=0;const lo={},hi={};stack.push(s);on[s]=2;
  while(stack.length){const i=stack.pop(),x=i%w,y=(i-x)/w;n++;sum+=p[i];if(!(y in lo)||x<lo[y])lo[y]=x;if(!(y in hi)||x>hi[y])hi[y]=x;
   for(let dy=-1;dy<2;dy++)for(let dx=-1;dx<2;dx++){const X=x+dx,Y=y+dy;if(X>=0&&Y>=0&&X<w&&Y<h&&on[Y*w+X]===1){on[Y*w+X]=2;stack.push(Y*w+X)}}}
  if(n<12)continue;const pts=[];for(const y in lo){pts.push([lo[y],+y],[hi[y]+1,+y],[lo[y],+y+1],[hi[y]+1,+y+1])}
  const r=tight(pts);if(!r||Math.min(r.w,r.h)<3||sum/n<.5)continue;
  const grow=r.w*r.h*1.6/(2*(r.w+r.h));r.w+=2*grow;r.h+=2*grow;if(Math.min(r.w,r.h)<5)continue;
  found.push({x:r.x*W/w,y:r.y*H/h,w:r.w*W/w,h:r.h*H/h,a:r.a})}
 return found}

/* ---------- reading one line ---------- */
function pyramid(src){const out=[src];while(Math.min(out[out.length-1].width,out[out.length-1].height)>220&&out.length<5){const a=out[out.length-1],b=canvas(a.width>>1,a.height>>1);pen(b).drawImage(a,0,0,b.width,b.height);out.push(b)}return out}
async function readLine(net,levels,box,turn){              /* turn: quarter turns of the letters */
 const [w,h]=turn%2?[box.h,box.w]:[box.w,box.h],a=box.a+turn*Math.PI/2;let l=0;while(l<levels.length-1&&h/2**(l+1)>=52)l++;
 const tall=48,wide=Math.min(960,Math.max(16,Math.round(tall*w/h))),c=canvas(Math.max(320,Math.ceil(wide/32)*32),tall),x=pen(c);x.fillStyle='rgb(127,127,127)';x.fillRect(0,0,c.width,tall);
 x.save();x.beginPath();x.rect(0,0,wide,tall);x.clip();x.scale(wide/w,tall/h);x.translate(w/2,h/2);x.rotate(-a);x.translate(-box.x,-box.y);x.scale(2**l,2**l);x.drawImage(levels[l],0,0);x.restore();
 const out=await net.rec.run({[net.rec.inputNames[0]]:tensor(c)}),t=out[net.rec.outputNames[0]],[,steps,n]=t.dims,d=t.data;let text='',last=0,sum=0,count=0;
 for(let i=0;i<steps;i++){let best=0,at=0;for(let j=0;j<n;j++){const v=d[i*n+j];if(v>best){best=v;at=j}}if(at&&at!==last){text+=at===n-1?' ':net.chars[at-1];sum+=best;count++}last=at}
 return {text:text.trim(),sure:count?sum/count:0}}

async function pass(net,src,done){
 const levels=pyramid(src),boxes=await lines(net,src);pass.box=null;if(!boxes.length)return [];
 const X=boxes.map(b=>Math.max(b.w,b.h)/2),x0=Math.max(0,Math.min(...boxes.map((b,i)=>b.x-X[i]))-20),y0=Math.max(0,Math.min(...boxes.map((b,i)=>b.y-X[i]))-20);
 pass.box={x:x0,y:y0,w:Math.min(src.width,Math.max(...boxes.map((b,i)=>b.x+X[i]))+20)-x0,h:Math.min(src.height,Math.max(...boxes.map((b,i)=>b.y+X[i]))+20)-y0};
 const up=b=>b.h>=1.5*b.w,big=boxes.slice().sort((a,b)=>b.w*b.h-a.w*a.h).slice(0,MOST);
 const tall=big.reduce((n,b)=>n+(up(b)?b.w*b.h:-b.w*b.h),0)>0;       /* the print runs up or down the photo */
 const test=big.filter(b=>up(b)===tall&&Math.max(b.w,b.h)>1.6*Math.min(b.w,b.h)).slice(0,3),turns=tall?[1,3]:[0,2],score=[0,0];
 for(let i=0;i<2&&test.length;i++){let sure=0;for(const b of test){const r=await readLine(net,levels,b,turns[i]);score[i]+=r.sure*Math.min(12,r.text.length);sure+=r.text.length>1?r.sure:0}if(sure/test.length>.88)break}
 const turn=score[1]>score[0]?turns[1]:turns[0],other=tall?0:1,out=[];
 const height=b=>up(b)?b.w:b.h;big.sort((a,b)=>height(b)-height(a));
 for(const b of big){const r=await readLine(net,levels,b,up(b)===tall?turn:other);if(r.text&&r.sure>=.5)out.push({text:r.text,height:height(b),sure:r.sure});if(done&&out.length%4===0&&done(out))break}
 return out}

const open=file=>new Promise((ok,no)=>{const url=URL.createObjectURL(file),im=new Image();im.onload=()=>{const k=Math.min(1,2000/Math.max(im.naturalWidth,im.naturalHeight)),c=canvas(Math.max(1,Math.round(im.naturalWidth*k)),Math.max(1,Math.round(im.naturalHeight*k))),x=pen(c);x.fillStyle='#fff';x.fillRect(0,0,c.width,c.height);x.drawImage(im,0,0,c.width,c.height);URL.revokeObjectURL(url);ok(c)};im.onerror=()=>{URL.revokeObjectURL(url);no(new Error('not a picture'))};im.src=url});

/* The lines of print on the photo, the biggest first: [{text,height,sure}] */
async function read(file,{progress,done}={}){const net=await start(progress);progress&&progress(1);const src=await open(file);return pass(net,src,done)}

/* ---------- which medicine the lines name: the same steps as box_text.py ---------- */
const SHAPES=[['0','o'],['1','l'],['5','s'],['8','b'],['rn','m'],['vv','w'],['cl','d'],['i','l'],['|','l'],['ii','ll']],WORD=/[A-Za-z0-9|]*[A-Za-z][A-Za-z0-9|]*|[ء-ي]+/g,AR=/[ء-ي]/;
const norm=s=>s.toLowerCase().replace(/[\u064b-\u0652\u0640]/g,'').replace(/[أإآٱ]/g,'ا').replace(/ى/g,'ي').replace(/ة/g,'ه').replace(/ؤ/g,'و').replace(/ئ/g,'ي').replace(/\s+/g,' ').trim();
const shape=s=>{s=s.toLowerCase();for(const [a,b] of SHAPES)s=s.split(a).join(b);return s};
const grams=s=>{const t=' '+s+' ',o=new Set();for(let i=0;i<t.length-2;i++)o.add(t.slice(i,i+3));return o};
const bare=w=>['وال','بال','فال','كال','ال','لل','و','ب','ل','ف'].filter(p=>w.startsWith(p)&&w.length-p.length>=3).map(p=>w.slice(p.length));
function same(a,b){                                       /* Python's SequenceMatcher: twice the letters in shared runs */
 const run=(a0,a1,b0,b1)=>{let best=0,x=a0,y=b0,row={};for(let i=a0;i<a1;i++){const next={};for(let j=b0;j<b1;j++)if(a[i]===b[j]){const n=next[j]=(row[j-1]||0)+1;if(n>best){best=n;x=i-n+1;y=j-n+1}}row=next}return best?best+run(a0,x,b0,y)+run(x+best,a1,y+best,b1):0};
 return a.length+b.length?2*run(0,a.length,0,b.length)/(a.length+b.length):1}
async function names(){if(vocab)return vocab;const v=await fetch(HERE+'names.json?2').then(r=>{if(!r.ok)throw new Error('names '+r.status);return r.json()});
 v.packaging=new Set(v.packaging);v.never=new Set(v.never);v.rarely=new Set(v.rarely);v.ordinary=new Set(v.ordinary.split(' '));v.brands=new Map(Object.entries(v.brands));v.ingredients=new Map(Object.entries(v.ingredients));
 const ends={};for(const n of v.ingredients.keys())if(!n.includes(' ')&&n.length>=8)ends[n.slice(-5)]=(ends[n.slice(-5)]||0)+1;v.family=new Set(Object.keys(ends).filter(e=>ends[e]>=3));
 v.gram=new Map();for(const w of new Set([...v.brands.keys(),...v.ingredients.keys(),...v.packaging]))if(w.length>=5&&!AR.test(w))for(const g of grams(shape(w))){let l=v.gram.get(g);if(!l)v.gram.set(g,l=new Set());l.add(w)}
 return vocab=v}
function near(v,word){const code=shape(word),gs=grams(code),seen=new Map();for(const g of gs)for(const n of v.gram.get(g)||[])seen.set(n,(seen.get(n)||0)+1);const out=[];
 for(const [n,shared] of seen)if(shared*5>=gs.size*2&&Math.abs(n.length-word.length)<=2){const r=same(code,shape(n)),least=v.ingredients.has(n)&&v.family.has(n.slice(-5))?.92:word.length<=6?.88:.84;if(r>=least)out.push([n,r])}
 out.sort((a,b)=>b[1]-a[1]||v.packaging.has(b[0])-v.packaging.has(a[0]));return out.length&&v.packaging.has(out[0][0])?[]:out.filter(n=>!v.packaging.has(n[0])).slice(0,4)}
function match(v,lines,limit=4){
 const usual=t=>{const ws=norm(t).split(' ').filter(Boolean);return ws.length>0&&ws.every(w=>v.ordinary.has(w)||bare(w).some(b=>v.ordinary.has(b)))},pack=w=>v.packaging.has(w);
 lines=lines.filter(l=>l.text.trim()&&l.sure>=.5);if(!lines.length)return[];
 const tallest=Math.max(...lines.map(l=>l.height))||1,brands=new Map(),guessed=new Set(),printed=new Map(),most=(m,k,x)=>m.set(k,Math.max(m.get(k)||0,x));
 for(const line of lines){const words=(line.text.replace(/['’]s\b/g,'').replace(/([A-Za-z]{4})(?=\d+ ?(?:mg|mcg|ml|g|%))/g,'$1 ').match(WORD)||[]).filter(w=>w.length>1).map(norm),size=.45+.55*Math.min(1,line.height/tallest);
  for(const count of [3,2,1])for(let i=0;i+count<=words.length;i++){const span=words.slice(i,i+count);
   for(const [word,joined] of count===1?[[span[0],1]]:[[span.join(' '),1],[span.join(''),.96]]){if(word.length<3)continue;
    const arabic=AR.test(word),options=arabic&&count===1?[word,...bare(word)]:[word];let hit=options.find(w=>v.ingredients.has(w));
    if(hit){most(printed,v.ingredients.get(hit),joined*size);continue}
    hit=options.find(w=>v.brands.has(w));if(hit&&hit.length===3&&(words.length>1||line.height<.8*tallest))continue;
    if(hit&&!(count===1&&(pack(hit)||usual(hit)&&line.height<.6*tallest))){most(brands,hit,joined*size*(usual(hit)?.8:1));guessed.delete(hit)}
    else if(!arabic&&word.length>=5&&(count===1||joined<1)&&!span.every(pack)&&!usual(word))for(const [name,ratio] of near(v,word)){
     if(v.ingredients.has(name))most(printed,v.ingredients.get(name),ratio*joined*size);
     else if(!usual(name)){if(!brands.has(name)&&ratio<1)guessed.add(name);most(brands,name,(ratio-.12)*joined*size)}}}}}
 let have=new Set([...printed].filter(e=>e[1]>=.4).map(e=>e[0]));const real=[...have].filter(k=>!v.never.has(k));have=new Set([...have].filter(k=>!v.never.has(k)&&!v.rarely.has(k)||!real.length));
 const both=p=>p.filter(x=>have.has(x)).length,out=[];
 for(let [word,score] of brands){const [ks,here,shown]=v.brands.get(word),keys=ks.map(i=>v.keys[i]),parts=k=>[...new Set(k.split('+'))],fit=k=>{const p=parts(k);return both(p)/Math.max(1,p.length+have.size-both(p))};
  const key=[...keys].sort().reduce((a,b)=>a===null||fit(b)>fit(a)||fit(b)===fit(a)&&parts(b).length<parts(a).length?b:a,null),p=key?parts(key):[],agrees=both(p)>0;
  if(!agrees&&(guessed.has(word)&&score<.7||word.includes(' ')&&word.split(' ').every(w=>pack(w)||usual(w))))continue;
  if(agrees)score+=.35*both(p)/p.length;else if(have.size&&key||keys.length>=4)score*=.45;
  out.push({name:shown||AR.test(word)&&word||word.replace(/\b[a-z]/g,c=>c.toUpperCase()),key:key&&(keys.length===1||agrees)?key:null,kind:'brand',score,agrees,here:!!here})}
 out.sort((a,b)=>b.score-a.score);
 if(have.size&&!(out.length&&out[0].agrees)){const top=Math.max(...[...have].map(k=>printed.get(k))),w=k=>k.split(' '),inside=(a,b)=>a!==b&&w(a).length<w(b).length&&w(a).every(x=>w(b).includes(x));
  const key=[...have].filter(k=>printed.get(k)>=.6*top&&![...have].some(o=>inside(k,o))).sort().join('+');out.push({name:key.replace(/\+/g,' + '),key,kind:'ingredient',score:.5+.3*Math.max(...printed.values()),agrees:true,here:false});out.sort((a,b)=>b.score-a.score)}
 const best=out.length?out[0].score:0;return out.filter(m=>m.score>=Math.max(.42,.45*best)).slice(0,limit)}

/* A photo to names: {lines, matches}. When the first look finds nothing, the part with print is looked at from nearer. */
async function find(file,{progress}={}){
 const [net,v]=await Promise.all([start(progress),names()]);progress&&progress(1);const src=await open(file);
 const sure=ls=>{const m=match(v,ls);return m.length>0&&m[0].agrees&&m[0].score>=.95};let ls=await pass(net,src,sure),m=match(v,ls);
 if(!m.length){const b=pass.box;if(b&&b.w*b.h<.55*src.width*src.height){const c=canvas(Math.round(b.w),Math.round(b.h));pen(c).drawImage(src,-b.x,-b.y);const more=await pass(net,c),n=match(v,more);if(n.length||more.length>ls.length){ls=more;m=n}}}
 return {lines:ls,matches:m}}

window.PAPhoto={read,find,match,names,start,ready:()=>!!ready,size:FILES.reduce((n,f)=>n+f[1],0)};
})();
