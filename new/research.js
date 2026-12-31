/* The assistant of the demo, which has no server: it answers from the saved Palestinian database, and looks up what that does
   not have in open medical references (US labels on openFDA, and Wikipedia). It follows backend/app/services/research.py and
   assistant.py, and takes its patterns from them (rules in k/psdb.json). Only the name of a medicine or topic is sent. */
window.PAResearch=(()=>{
const ARABIC=/[\u0600-\u06FF]/,iso=s=>'\u2068'+s+'\u2069';
let R=null;
const rx=(p,f='i')=>new RegExp(p,f);
function prepare(r){if(R)return;R={...r,aspects:Object.entries(r.aspects).map(([k,[a,h]])=>[k,rx(a),rx(h)]),explain:rx(r.explain),medical:rx(r.medical),food:rx(r.food),notHealth:rx(r.notHealth),against:rx(r.against),amount:rx(r.amount),stop:new Set(r.stop),stopAr:new Set(r.stopAr),
 urgent:rx(r.urgent),recalled:rx(r.recalled),recalledStop:new Set(r.recalledStop),available:rx(r.available),compare:rx(r.compare),availableStop:new Set(r.availableStop),groups:Object.entries(r.groups).map(([k,p])=>[k,rx(p)]),intents:Object.entries(r.intents).map(([k,p])=>[k,rx(p)]),
 terms:r.terms.map(([kind,term,p,en,ar])=>({kind,term,p:rx(p),en,ar})),label:Object.fromEntries(Object.entries(r.label).map(([k,p])=>[k,rx(p,k==='EXCEPT'||k==='PATIENTS'?'gi':k==='WARNING_TITLE'?'g':'i')]))}}
const norm=s=>s.toLowerCase().replace(/[\u064b-\u0652\u0640]/g,'').replace(/[أإآٱ]/g,'ا').replace(/ى/g,'ي').replace(/ة/g,'ه').replace(/ؤ/g,'و').replace(/ئ/g,'ي').replace(/\s+/g,' ').trim();
const ratio=(a,b)=>{const t=Array(b.length+1).fill(0);for(const x of a){let d=0;for(let j=1;j<=b.length;j++){const u=t[j];t[j]=x===b[j-1]?d+1:Math.max(t[j],t[j-1]);d=u}}return a.length+b.length?2*t[b.length]/(a.length+b.length):0};
const words=s=>s.match(/[\p{L}]{3,}/gu)||[],bareAl=w=>w.startsWith('ال')&&w.length>5?w.slice(2):w;
const aspectsOf=q=>R.aspects.filter(([,a])=>a.test(q)).map(([k])=>k),headed=k=>R.aspects.find(x=>x[0]===k)[2];

/* Reading pages */
/* What was read is kept for a day, and a site that says it has had too many requests is left alone for as long as it asks */
const DAY=864e5,STORE='pa.refs',rest={};let kept=new Map();try{kept=new Map(JSON.parse(localStorage.getItem(STORE)||'[]').filter(([,[t]])=>Date.now()-t<DAY))}catch(e){}
const keep=(url,j)=>{kept.set(url,[Date.now(),j]);while(kept.size>24)kept.delete(kept.keys().next().value);try{localStorage.setItem(STORE,JSON.stringify([...kept].filter(([,[,v]])=>JSON.stringify(v).length<60000)))}catch(e){}};
const resting=()=>Object.values(rest).some(t=>t>Date.now());let away=0;/* when a reference last could not be reached at all */
async function get(url){if(kept.has(url))return kept.get(url)[1];const host=new URL(url).host.replace(/^\w+\.(?=wikipedia)/,'');if(rest[host]>Date.now())return null;
 const stop=new AbortController(),t=setTimeout(()=>stop.abort(),9000);
 try{for(let i=0;i<2;i++){const r=await fetch(url,{signal:stop.signal,referrerPolicy:'strict-origin-when-cross-origin'});if(r.status===404){keep(url,null);return null}
   if(r.status===429){rest[host]=Date.now()+Math.min(120,+r.headers.get('retry-after')||30)*1000;return null}
   const j=r.ok?await r.json():null;if(j&&!(j.error&&j.error.code)){keep(url,j);return j}if(!i)await new Promise(z=>setTimeout(z,1100))}/* Wikipedia's search is sometimes too busy */
  return null}catch(e){away=Date.now();return null}finally{clearTimeout(t)}}
const at=(base,o)=>base+'?'+new URLSearchParams(o).toString();
async function usLabel(name,sure=true){name=name.replace(/[^A-Za-z0-9 \-]/g,' ').trim();if(name.length<4)return null;
 const search=['generic_name','brand_name','substance_name'].map(f=>`openfda.${f}:"${name}"`).join(' ');
 const d=await get(at('https://api.fda.gov/drug/label.json',{search,limit:'8'}));if(!d||!d.results)return null;
 const alone=name.split(/\s+(?:and|with)\s+|\+|\//).length===1,low=name.toLowerCase();
 const rank=r=>{const o=r.openfda||{},n=[...(o.brand_name||[]),...(o.generic_name||[])].map(x=>x.toLowerCase());return (n.some(x=>x.includes(low))?0:100)+(alone&&(o.substance_name||[]).length!==1?10:0)-['indications_and_usage','adverse_reactions','drug_interactions','contraindications','warnings_and_cautions'].filter(k=>r[k]).length};
 const fit=r=>{const o=r.openfda||{},is=k=>(o[k]||[]).some(x=>x.toLowerCase().startsWith(low));if(/homeopath|\bHPUS\b|\[hp_/i.test(JSON.stringify([r.purpose,r.indications_and_usage,r.active_ingredient,r.spl_unclassified_section,r.warnings,r.dosage_and_administration])))return false;
  return sure||(o.substance_name||[]).length<3&&(is('generic_name')||is('substance_name')||(o.brand_name||[]).some(x=>x.toLowerCase()===low))};/* "migraine" is no medicine, though a brand is called Migraine Relief */
 const r=d.results.filter(fit).sort((a,b)=>rank(a)-rank(b))[0];if(!r||!/^[0-9a-f-]{36}$/i.test(r.set_id||''))return null;
 const o=r.openfda||{},brand=(o.brand_name||[])[0],gen=(o.generic_name||[name])[0],title=brand&&brand.toLowerCase()!==gen.toLowerCase()?`${brand} (${gen.toLowerCase()})`:gen[0].toUpperCase()+gen.slice(1).toLowerCase();
 return{site:'openFDA',title,url:'https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid='+r.set_id,text:'',language:'en',sections:r}}
async function wikipedia(term,lang,aspects,sure){const api=`https://${lang}.wikipedia.org/w/api.php`,q={action:'query',format:'json',formatversion:'2',origin:'*',prop:'extracts|langlinks|info|pageprops',ppprop:'disambiguation',explaintext:'1',exsectionformat:'wiki',lllang:lang==='ar'?'en':'ar',inprop:'url'};
 const read=async o=>{const d=await get(at(api,{...q,...o}));return((d&&d.query&&d.query.pages)||[]).filter(p=>p.extract&&p.extract.length>=40&&!(p.pageprops&&'disambiguation'in p.pageprops)&&!R.notHealth.test(p.extract.slice(0,160))&&(R.medical.test(p.extract.slice(0,R.lead))||(aspects.length||sure)&&R.food.test(p.extract.slice(0,R.lead)))).sort((a,b)=>(a.index||99)-(b.index||99))};
 /* the article of that name comes whole in one request; otherwise a search, and the page it finds */
 let page=(await read({titles:term,redirects:'1'}))[0];
 if(!page&&lang==='ar'&&term.startsWith('ال')&&!term.includes(' '))page=(await read({titles:term.slice(2),redirects:'1'}))[0];
 if(!page){const asked=words(term).map(w=>bareAl(norm(w))),fits=p=>{const t=norm(p.title),ws=words(t).map(bareAl),start=norm(p.extract.slice(0,260));return asked.some(a=>t.includes(a)||start.includes(a)||ws.some(w=>ratio(a,w)>=.75))},few={exintro:'1',exlimit:'4'};
  const some=await read({generator:'search',gsrsearch:term,gsrlimit:'4',...few});page=(some.length?some:await read({generator:'prefixsearch',gpssearch:term,gpslimit:'4',...few})).find(p=>sure||fits(p));
  if(page&&aspects.length)page=(await read({pageids:String(page.pageid)}))[0]||page}
 if(!page)return[null,null];
 const cut=page.extract.split(/^(={2,4})\s*(.+?)\s*\1\s*$/m),other=((page.langlinks||[]).find(l=>l.title)||{}).title||null,more=parts(cut,aspects);
 return[{site:'Wikipedia',title:page.title,url:page.fullurl||`https://${lang}.wikipedia.org/?curid=${page.pageid}`,lead:tidy(cut[0]),text:tidy(cut[0])+(more?'\n'+tidy(more):''),language:lang},lang==='ar'?other:page.title]}
/* names in other languages and how they are said */
const tidy=t=>t.replace(/\s*\([^()]*(الإنجليزية|الإنكليزية|الانجليزية|باللاتينية|اليونانية|pronounced|\/[^()/]+\/|Latin:|Greek:)[^()]*\)/g,'').replace(/ {2,}/g,' ');
function parts(cut,aspects){const out=[];
 for(const k of aspects){const heads=[];for(let i=1;i+2<cut.length;i+=3)if(headed(k).test(cut[i+1]))heads.push(cut[i].length);const top=Math.min(...heads);let taking=false;/* the main part, not a smaller one that mentions the word earlier */
  for(let i=1;i+2<cut.length;i+=3){const level=cut[i].length,head=cut[i+1],body=cut[i+2].split(/\s+/).join(' ').trim();if(taking&&level>top){out[out.length-1]+=' '+body;continue}taking=level===top&&headed(k).test(head);if(taking)out.push(head+': '+body)}}
 return[...new Set(out.map(x=>x.slice(0,1500)).filter(x=>x.length>40))].join('\n')}

/* What a question is about, when the question words are taken away */
function guess(q){if(ARABIC.test(q)){const latin=(q.match(/[A-Za-z][A-Za-z\-]{2,}/g)||[]).filter(w=>!R.stop.has(w.toLowerCase())),out=[];
  for(const w of q.match(/[\u0621-\u064a]+/g)||[]){const plain=norm(w),pre=['لل','بال','وال','ال'].find(p=>plain.startsWith(p)&&plain.length>p.length+2),bare=pre?plain.slice(pre.length):plain,stem=bare.replace(/(ها|هم|ه|ك)$/,'');
   if(plain.length<2&&!(out.length&&norm(out[out.length-1])==='فيتامين'))continue;if([plain,bare,stem].some(x=>R.stopAr.has(x)))continue;out.push(w.startsWith('لل')?w.slice(1):w)}
  if(latin.length)return{medicine:latin.slice(0,3).join(' '),topic:latin.slice(0,3).join(' ')};return{arabic:out.slice(0,4).join(' ')||null}}
 const ws=(q.match(/[A-Za-z][A-Za-z0-9\-]*/g)||[]).filter(w=>!R.stop.has(w.toLowerCase())&&w.length>2),phrase=ws.slice(0,4).join(' ')||null;return{medicine:ws.length<=2?phrase:null,topic:phrase}}
async function gather(plan,lang,aspects,sure){let english=plan.medicine||plan.topic,arabic=null;
 if(plan.arabic&&(lang==='ar'||!english)){arabic=wikipedia(plan.arabic,'ar',aspects,sure);if(!english)english=(await arabic)[1]}
 const here=arabic&&(await arabic)[0];/* one article is enough, in the language of the question */
 const[label,first,second]=await Promise.all([english&&(plan.medicine||!plan.topic)?usLabel(plan.medicine||english,sure):null,arabic,english&&!here?wikipedia(english,'en',aspects,sure):null]);
 return[label,first&&first[0],second&&second[0]].filter(Boolean)}

/* Facts of a label, by the vocabulary of the Palestinian database */
const GROUP={use:'use',avoid:'state',caution:'state',side_effect:'side',interaction:'interacts'};
function facts(s,name){const L=R.label,found={use:new Map(),avoid:new Map(),caution:new Map(),side_effect:new Map(),interaction:new Map()},of=(...n)=>n.flatMap(k=>Array.isArray(s[k])?s[k]:[]);
 const split=ts=>ts.flatMap(t=>t.replace(/\s+/g,' ').replace(/\[\s*see [^\]]*\]|\(\s*see [^)]*\)|\(\s*\d+(\.\d+)?(\s*,\s*\d+(\.\d+)?)*\s*\)/gi,'').split(/(?<=[a-z)\]])[.;:]\s+|\s[•●▪]\s?/)).filter(x=>x.trim());
 const match=(k,x)=>{for(const t of R.terms)if(t.kind===GROUP[k]&&t.p.test(x)&&!(k==='interaction'&&t.p.test(name)))found[k].set(t.term,t)};
 const otc=s.do_not_use||s.purpose;
 for(const x of split(of('indications_and_usage',...(otc?['purpose']:[])))){if(L.TRIAL.test(x)||L.ABOUT_PRESSURE.test(x)||/limitations? of use|usage guideline|drug of choice/i.test(x))continue;const m=L.NOT_A_USE.exec(x);match('use',(m?x.slice(0,m.index):x).replace(L.EXCEPT,''))}
 for(const x of split(of('contraindications','do_not_use')))if(!L.NOT_A_CONDITION.test(x)&&!L.ALLOWED.test(x))match('avoid',x);
 for(const x of split(of('ask_doctor','pregnancy_or_breast_feeding')))match('caution',x);
 if(!otc){for(const t of of('warnings_and_cautions'))for(const m of t.replace(/\s+/g,' ').matchAll(L.WARNING_TITLE))match('caution',m[1]);
  for(const x of split(of('boxed_warning')))if(/\b(pregnan|fetal|embryo|breast|driv|alcohol)/i.test(x)&&!L.NOT_A_CONDITION.test(x))match('caution',x)}
 const ef=split(of('adverse_reactions'));ef.forEach((x,i)=>{if((L.COMMON.test(x)||i&&L.COMMON.test(ef[i-1])&&!L.TRIAL.test(x))&&!L.NOT_AN_EFFECT.test(x)&&!L.OVERDOSE.test(x))match('side_effect',x.replace(L.PATIENTS,''))});
 for(const x of split(of('drug_interactions','ask_doctor_or_pharmacist')))if(!L.NOT_AN_INTERACTION.test(x)&&!/\bno (dose|dosage) adjust|not expected|did not/i.test(x))match('interaction',x);
 for(const k of found.avoid.keys())found.caution.delete(k);const order=R.terms;return Object.fromEntries(Object.entries(found).map(([k,m])=>[k,order.filter(t=>t.kind===GROUP[k]&&m.has(t.term))]))}

/* The references' own first sentences, without amounts */
function sentences(text,count,limit){const out=[];let size=0;for(const line of text.split('\n'))for(let x of line.trim().split(/(?<=[.!?؟])\s+(?=[A-Z\u0600-\u06FF"(])/)){x=x.trim();if(x.length<15||R.amount.test(x))continue;if(out.length&&(out.length>=count||size+x.length>limit))return out.join(' ');out.push(x.length<=limit?x:x.slice(0,limit).replace(/\s\S*$/,'')+'…');size+=x.length}return out.join(' ')}
const part=(f,k)=>{for(const line of f.text.split('\n')){const i=line.indexOf(': ');if(i>0&&i<80&&headed(k).test(line.slice(0,i))&&line.length-i>27)return line.slice(i+2)}return null};
const LINES=[['use','Used for','يُستعمل في'],['avoid','Do not use with','موانع الاستعمال'],['caution','Take care with','احتياطات','warnings'],['side_effect','Possible side effects','آثاره الجانبية المحتملة'],['interaction','May interact with','قد يتداخل مع','interactions']];
function write(found,q,groups,intents,ar,start=1){const n=ar?1:0,comma=ar?'، ':', ',aspects=aspectsOf(q).filter(a=>a!=='uses'||!found.some(f=>f.sections)),arts=found.filter(f=>!f.sections).sort((a,b)=>(a.language!==(ar?'ar':'en'))-(b.language!==(ar?'ar':'en'))),lines=[],sources=[];
 const cite=(f,text)=>{let s=sources.find(x=>x.source_url===f.url);if(!s)sources.push(s={n:start+sources.length,section:f.sections?'label':'reference',title:(f.sections?'US label':f.site)+': '+f.title,text:text.slice(0,600),source_url:f.url,site:f.site});return` [${s.n}]`};
 const f0=arts[0];if(f0){const t=sentences(f0.lead||f0.text,3,520);if(t)lines.push((t.startsWith(f0.title.slice(0,12))?'':f0.title+': ')+t+cite(f0,t)+(ar&&f0.language==='en'?' (بالإنجليزية)':''))}
 for(const a of aspects)for(const f of arts){if(f.language!==f0.language)continue;const b=part(f,a),t=b?sentences(b,3,520):'';if(t){lines.push(`${R.titles[a][n]}: ${t}${cite(f,t)}`);break}}
 const label=found.find(f=>f.sections);if(label){const F=facts(label.sections,label.title),rows=[];
  for(const[k,en,arT,only]of LINES)if(F[k].length&&(!only||aspects.includes(only)||intents.includes(only)||only==='warnings'&&groups.length))rows.push(`• ${ar?arT:en}: ${F[k].slice(0,10).map(t=>ar?t.ar:t.en).join(comma)}`);
  if(groups.includes('pregnancy')&&[...F.avoid,...F.caution].some(t=>t.en==='Pregnancy'))rows.push(ar?'• الحمل: النشرة تذكره ضمن التحذيرات':'• Pregnancy: the label names it among its warnings');
  if(rows.length)lines.push([(ar?`من نشرته الأمريكية (${iso(label.title)})`:`From its US label (${label.title})`)+cite(label,rows.join('; '))+':',...rows].join('\n'))}
 if(intents.includes('dose')&&lines.length)lines.push(ar?'لا نعرض الجرعات. اتبع ما كتبه الطبيب أو الصيدلي لك.':'We do not show doses. Follow what your doctor or pharmacist wrote for you.');
 return{text:lines.join('\n\n'),sources}}

/* The Palestinian database */
const SOUND={};for(const[a,b]of[['بپ','b'],['تطث','t'],['جغقكگخ','k'],['سصزش','s'],['دضذظ','d'],['فڤ','f'],['ل','l'],['م','m'],['ن','n'],['ر','r'],['ح','h']])for(const c of a)SOUND[c]=b;
const sound=s=>[...s].map(c=>SOUND[c]||'').join('').replace(/(.)\1+/g,'$1');
const proper=s=>s===s.toLowerCase()?s.replace(/\b[a-z]/g,c=>c.toUpperCase()):s;
function medicineIn(q,db,find,ordinary,starts){let read=null;/* the name a misspelled one was read as */const ws=q.match(/[\p{L}\d]+(?:[-'][\p{L}\d]+)*/gu)||[];
 const look=(p,slips)=>{const n=norm(p);if(!slips){for(const x of[n,...['لل','بال','وال','ال','ل','ب','و'].filter(z=>p.length>=4&&n.startsWith(z)&&n.length>z.length+3).map(z=>n.slice(z.length))])if(db.names[x]!==undefined)return db.k[db.names[x]];return null}
  if(ARABIC.test(n)&&n.length>=6&&!ordinary(n)){const near=new Map();for(const[k,v]of Object.entries(db.names))if(ARABIC.test(k)&&Math.abs(k.length-n.length)<=2&&sound(k)===sound(n)&&ratio(k,n)>=.8)near.set(v,k);if(near.size===1){read=[...near.values()][0];return db.k[[...near.keys()][0]]}}return null};
 let left=ws.filter(w=>!R.stopAr.has(norm(w))&&!R.stop.has(w.toLowerCase()));const named=left.filter(w=>!R.forms.includes(w.toLowerCase()));if(named.length)left=named;
 /* an ordinary word that is a trade name by itself (Foster 100/6), not the start of one (Sleep Aid) */
 const alone=(d,w)=>d.products.slice(0,d.named).some(p=>{const x=p.name.toLowerCase().match(/[a-z]+|\d+/g)||[];return x[0]===w.toLowerCase()&&(x.length<2||/^\d/.test(x[1])||R.forms.includes(x[1]))});
 for(const slips of[false,true])/* a name written right anywhere in it comes before a likely slip */
  for(let size=Math.min(5,ws.length);size;size--)for(let i=0;i+size<=ws.length;i++){const p=ws.slice(i,i+size).join(' ');if(p.length<(slips||!ARABIC.test(p)?4:3)||size===1&&(R.stopAr.has(norm(p))||R.stop.has(p.toLowerCase())))continue;read=null;if(left.length>1&&!ARABIC.test(p)&&ordinary(p))continue;const k=look(p,slips);if(k)return{key:k,name:p,brand:null,read,typed:p}}
 if(left.length<=4)for(const[i,w]of left.entries())if(w.length>=4){if(ordinary(w)&&(ARABIC.test(w)||left.length>1)){const both=left.slice(i,i+2).join(' '),r=both.includes(' ')&&!ARABIC.test(both)&&starts(both);if(r)return{key:db.k[r.p[2]],name:both,brand:proper(both)};continue}const d=find(w);if(d&&d.key&&d.named&&(!ordinary(w)||alone(d,w))){const brand=d.products[0].name.split(/[\s\d]/)[0];return{key:d.key,name:w,brand:ARABIC.test(w)?brand[0].toUpperCase()+brand.slice(1).toLowerCase():proper(w)}}}
 return null}
function noticeLine(n,ar){const s=iso(ar?n.subject_ar:n.subject),what={recall:ar?'سحبت وزارة الصحة '+(n.every_batch?'كل تشغيلات':'تشغيلة من'):'The ministry recalled '+(n.every_batch?'every batch of':'a batch of'),safety:ar?'أرسلت وزارة الصحة تعميم سلامة عن':'The ministry sent a safety letter about',fake:ar?'حذّرت وزارة الصحة من عبوات مزيفة من':'The ministry warned about fake packs of',unsafe:ar?'حذّرت وزارة الصحة من منتج غير مسجل اسمه':'The ministry warned against an unregistered product,'}[n.kind];
 let b=n.batches.map(iso).join(ar?'، ':', ');if(n.kind==='recall'&&!n.every_batch)b=b?(ar?'رقم التشغيلة ':'batch number ')+b:ar?'أرقام التشغيلات في الكتاب':'the batch numbers are in the letter';return`• ${what} ${s} (${n.published}${b?(ar?'، ':', ')+b:''}): ${n.url}`}
function recallAnswer(d,name,ar){const own=d.notices.filter(n=>n.about==='name'),others=d.notices.filter(n=>n.about!=='name'&&n.kind==='recall');const out=own.slice(0,5).map(n=>noticeLine(n,ar));
 if(!own.length)out.push(ar?`لم نجد سحبًا أو تحذيرًا باسم «${name}» في تعاميم وزارة الصحة التي قرأناها (من 2017 إلى أيار 2025).`:`We found no recall or warning named “${name}” in the ministry's letters we read (2017 to May 2025).`);
 if(others.length)out.push(ar?'منتجات أخرى فيها المادة نفسها:':'Other products with the same ingredient:',...others.slice(0,3).map(n=>noticeLine(n,ar)));
 out.push(own.some(n=>n.kind==='unsafe')?(ar?'هذا المنتج غير مسجل كدواء عندنا. لا تتناوله، وأخبر طبيبك إذا كنت تناولته.':'It is not registered as a medicine here. Do not take it, and tell your doctor if you did.'):(ar?'قارن رقم التشغيلة برقم علبتك، واسأل الصيدلي عن أي تعميم أحدث.':'Compare the batch number with your box, and ask your pharmacist about newer letters.'));return out.join('\n')}
const onlyAway=d=>d.named>0&&d.products.slice(0,d.named).every(p=>p.origin==='israel');/* on the Israeli list and on no Palestinian one */
function ownAnswer(m,d,q,groups,intents,ar){const info=d.medicine,comma=ar?'، ':', ',nm=f=>ar?f.name_ar:f.name;if(!info){if(!d.ingredient||!d.total)return null;const t=ar?`${d.ingredient.name_ar} (${iso(d.ingredient.name)})`:d.ingredient.name[0].toUpperCase()+d.ingredient.name.slice(1);
  const from=!m.brand||!onlyAway(d)?'.':ar?'، من قائمة أدوية الوصفات في وزارة الصحة الإسرائيلية.':", from the Israeli Ministry of Health's list of prescription medicines.";
  return(m.brand?(ar?`${iso(m.brand)}، ومادته الفعالة ${t}`:`${m.brand}, with the active ingredient ${d.ingredient.name}`):t)+from+'\n'+(ar?'لا توجد عندنا نشرة لهذه المادة. اسأل الصيدلي أو اقرأ النشرة داخل العلبة.':'We have no leaflet for this ingredient. Ask a pharmacist, or read the leaflet in the box.')}
 const line=(a,e,fs,max=8)=>{if(!fs.length)return null;const pg=[...new Set(fs.slice(0,max).flatMap(f=>f.pages||[]))].sort((x,y)=>x-y);return`• ${ar?a:e}: ${fs.slice(0,max).map(nm).join(comma)}${pg.length?ar?` (ص ${pg.join('، ')})`:` (p. ${pg.join(', ')})`:''}`};
 const uses=line('يُستعمل في','Used for',info.uses),avoid=line('موانع الاستعمال','Do not use with',info.avoid),care=line('احتياطات','Take care with',info.cautions);let parts=[];
 if(groups.includes('pregnancy')){const w=[...info.avoid,...info.cautions].find(f=>f.name==='Pregnancy');if(w)parts.push(ar?'• الحمل: مذكور ضمن التحذيرات':'• Pregnancy: named among its warnings');if(info.breastfeeding)parts.push(`• ${ar?'الرضاعة':'Breastfeeding'}: ${nm(info.breastfeeding)}`);if(info.on_label&&info.on_label[ar?1:0])parts.push(`• ${ar?'النشرة الأمريكية للمادة نفسها':'The US label of the same ingredient'}: ${info.on_label[ar?1:0]}`);parts.push(ar?'لا تأخذي أي دواء أثناء الحمل أو الرضاعة قبل سؤال الطبيب.':'Ask your doctor before taking any medicine while pregnant or breastfeeding.')}
 if(intents.includes('side_effects'))parts.push(line('آثاره الجانبية المحتملة','Possible side effects',info.side_effects,12));
 if(intents.includes('interactions'))parts.push(line('قد يتداخل مع','May interact with',info.interactions,14));
 if(intents.includes('warnings')&&!groups.includes('pregnancy')||groups.some(g=>g!=='pregnancy'))parts.push(avoid,care);
 parts=parts.filter(Boolean);if(!parts.length)parts=[uses,avoid,line('آثاره الجانبية المحتملة','Possible side effects',info.side_effects,6)];
 if(intents.includes('dose'))parts.push(ar?'لا نعرض الجرعات. اتبع ما كتبه الطبيب أو الصيدلي لك.':'We do not show doses. Follow what your doctor or pharmacist wrote for you.');
 const en=info.name[0].toUpperCase()+info.name.slice(1);let title=ar?`${info.name_ar} (${iso(info.name)})`:en;if(m.brand)title=ar?`${iso(m.brand)}، ومادته الفعالة ${title}`:`${m.brand}, with the active ingredient ${info.name}`;
 title+=info.basis==='register'?(ar?'، من سجل الأدوية في وزارة الصحة الفلسطينية:':', from the Palestinian Ministry of Health register:'):info.basis==='leaflet'?(ar?'، من نشرات منتجات فلسطينية فيها المادة نفسها:':', from the leaflets of products here with the same ingredient:'):info.basis==='us_label'?(ar?'، من النشرة الأمريكية للمادة نفسها لأننا لم نجدها في مصدر فلسطيني:':', from the US label of the same ingredient, as no Palestinian source here covers it:'):(ar?'، من دليل الأدوية الوطني الفلسطيني:':', from the Palestinian national formulary:');
 if(info.basis==='register')parts=[uses,...parts.filter(p=>p!==uses)];
 if(info.basis==='us_label')parts.push((ar?'النشرة الأمريكية: ':'The US label: ')+info.us_label_url);
 if(info.basis==='leaflet'&&d.leaflets[0])parts.push(ar?`نشرة ${iso(d.leaflets[0].name)} على موقع الشركة: ${d.leaflets[0].url}`:`The leaflet of ${d.leaflets[0].name} on the company's site: ${d.leaflets[0].url}`);
 if(d.controlled)parts.push(ar?`• دواء ${d.controlled.level==='narcotic'?'خطر':'مراقب'}: لا يُصرف إلا بالوصفة الطبية الموحدة من وزارة الصحة.`:"• A controlled medicine: it is given only with the ministry's unified prescription.");
 parts.push(...d.notices.filter(n=>n.now&&(n.about==='name'||n.kind==='safety')).slice(0,2).map(n=>noticeLine(n,ar)));return[title,...parts.filter(Boolean)].join('\n')}
function makers(d,name,ar){let rows=d.named?d.products.slice(0,d.named):d.products;if(!rows.length)return null;const here=rows.filter(r=>r.origin!=='israel'),away=!here.length;if(!away)rows=here;const by=new Map();for(const r of rows){const k=r.name.split(/[\s\d]/)[0].toUpperCase()||r.name,x=by.get(k)||{f:new Set()};if(ar?r.form_ar:r.form)x.f.add(ar?r.form_ar:r.form);x.c=x.c||(ar&&r.company_ar)||r.company;x.a=x.a||r.agent;by.set(k,x)}
 return(away?ar?`لم نجد «${name}» في قوائم وزارة الصحة الفلسطينية. وجدناه في قائمة أدوية الوصفات في وزارة الصحة الإسرائيلية:\n`:`We did not find “${name}” on the lists of the Palestinian Ministry of Health. It is on the Israeli ministry's list of prescription medicines:\n`:ar?`منتجات «${name}» في قوائم وزارة الصحة الفلسطينية:\n`:`Products for “${name}” on the Palestinian Ministry of Health lists:\n`)+[...by].slice(0,8).map(([k,x])=>{const c=x.c||x.a&&(ar?'وكيله هنا ':'sold here by ')+x.a,f=[...x.f].join(ar?'، ':', ');return`• ${iso(k)}${f?': '+f:''}${c?` (${iso(c)})`:''}`}).join('\n')+(away?ar?'\nاسأل الصيدلي إن كان متوفرًا عندنا.':'\nAsk a pharmacist whether it is available here.':ar?'\nوجود الدواء في القائمة لا يعني أنه موجود في كل صيدلية.':'\nA listed medicine is not always in stock at every pharmacy.')}

const TALK=[[/^\s*(hi|hello|hey|how are you|good (morning|evening))\b.{0,25}$|^\s*(كيف حالك|كيفك|كيف الحال|شلونك|مرحبا|مرحبًا|أهلا|اهلا|أهلًا|هلا|هاي|السلام عليكم|صباح الخير|مساء الخير)(?![\u0621-\u064a]).{0,25}$/i,"Hello! Ask me about a medicine by its name, or about a health topic, and I'll tell you what I found and where.",'أهلًا! اسألني عن دواء باسمه أو عن موضوع صحي، وسأخبرك بما وجدته ومن أين.'],
 [/^\s*(thanks?|thank you|thx)\b.{0,25}$|^\s*(شكرا|شكرًا|يسلمو|يعطيك العافية|مشكور)/i,"You're welcome. Ask me whenever you need to.",'العفو. اسألني متى احتجت.'],
 [/^\s*(who|what) are you|^\s*(مين انت|مين أنت|من أنت|من انت|شو بتعمل|شو بتقدر تعمل)/i,"I'm PharmaAssistant, a graduation project. I explain medicines from their labels and from Palestinian sources, and I look in medical references for what we do not have. I do not diagnose or give doses.",'أنا فارما أسيستنت، مشروع تخرج. أشرح الأدوية من نشراتها ومن مصادر فلسطينية، وأبحث في مراجع طبية عمّا ليس عندنا. لا أشخّص ولا أعطي جرعات.']];

async function answer(q,{db,find,near=()=>[],surely=()=>null,ordinary=()=>false,starts=()=>null,lang,before=null,searching=()=>{},note='',lang2=null}){prepare(db.rules);const ar=lang2?lang2==='ar':ARABIC.test(q)||lang==='ar'&&!(q.toLowerCase().match(/[a-z]+/g)||[]).some(w=>R.stop.has(w)),L=ar?'ar':'en';
 const groups=R.groups.filter(([,p])=>p.test(q)).map(([k])=>k),intents=R.intents.filter(([,p])=>p.test(q)).map(([k])=>k);
 const base={status:'answered',confidence:'medium',medicine:null,sources:[],candidates:[],warnings:[],follow_up:[],detected:{groups:[],intents}};
 if(R.urgent.test(q))return{...base,status:'urgent',mode:'safety',text:ar?'قد تكون هذه حالة طارئة. اتصل برقم الطوارئ المحلي الآن أو توجّه إلى أقرب قسم طوارئ. إذا كنت تفكر في إيذاء نفسك، اطلب المساعدة فورًا من شخص قريب منك أو من خدمات الطوارئ.':'This may be an emergency. Call your local emergency number now or go to the nearest emergency department. If you are thinking about harming yourself, please reach out right now to someone near you or to emergency services.'};
 for(const[p,en,arT]of TALK)if(p.test(q))return{...base,mode:'general',confidence:'high',text:ar?arT:en,disclaimer:' '};
 const without=set=>(q.match(/[A-Za-z][A-Za-z0-9\-]*|[\u0621-\u064a]+|\d+/g)||[]).filter(w=>!set.has(w.toLowerCase())&&!R.stopAr.has(norm(w))).join(' ');
 const own={...base,mode:'palestine',disclaimer:R.disclaimer.palestine[L]},away={list_of:'israel',disclaimer:R.disclaimer.israel[L]};
 if(R.recalled.test(q)){const name=without(R.recalledStop);if(name.length>2){const d=find(name);if(d&&(d.notices.length||d.matched))return{...own,confidence:'high',text:recallAnswer(d,name,ar),disclaimer:ar?'من تعاميم الإدارة العامة للصيدلة في وزارة الصحة الفلسطينية كما قُرئت في 2026-12-30. وليست نصيحة طبية.':"From the letters of the Palestinian Ministry of Health's pharmacy department, read on 2026-12-30. Not medical advice."}}}
 if(R.available.test(q)){const name=without(R.availableStop);if(name.length>2){const d=find(name),t=d&&makers(d,name,ar);if(t)return{...own,confidence:'high',text:t,...(onlyAway(d)?away:{})}}}
 if(R.compare.test(q)){const two=[];for(const x of q.replace(/(^|\s)و(?=[\u0621-\u064a]{3})/g,' | ').split(/\||\s(?:and|vs\.?|versus|or|أو|او|بين|عن|و)\s|،|,/i)){const y=x&&medicineIn(x,db,find,ordinary,starts);if(y&&!two.some(z=>z.key===y.key))two.push(y)}
  if(two.length>1){const text=two.slice(0,3).map(y=>{const d=find(y.name)||{};return d.medicine?ownAnswer(y,d,'',[],[],ar):null}).filter(Boolean);if(text.length>1)return{...own,text:text.join('\n\n')+'\n\n'+(ar?'المقارنة من نص المصادر فقط، ولا تعني أن أحدهما يحل محل الآخر. اسأل الصيدلي أيهما يناسبك.':'This compares what the sources say. It does not mean one can replace the other. Ask your pharmacist which suits you.')}}}
 let m=medicineIn(q,db,find,ordinary,starts),plan=guess(q);const empty=!plan.medicine&&!plan.topic&&!plan.arabic,again=empty||/\b(it|its|this|that)\b/i.test(q)&&plan.topic===null;
 if(!m&&again&&before){m=before.m;plan=before.plan}
 const aspects=aspectsOf(q),left=(plan.arabic||plan.topic||'').split(' ').filter(Boolean),close=!m&&!again&&left.length&&left.length<=3?near(left.join(' ')):[],meant=surely(close);
 if(meant&&!note){const typed=left.join(' '),r=await answer(meant.name+' '+q.split(/\s+/).filter(w=>!left.includes(w.replace(/[؟?.,،!]+$/,''))).join(' '),{db,find,lang:L,searching,lang2:L,note:ar?`فهمت «${typed}» على أنه ${iso(meant.name)}. إن كان غيره فاكتب الاسم كما هو على العلبة.`:`I read “${typed}” as ${meant.name}. If it is another medicine, type the name as it is on the pack.`});if(r)return r}
 if(m){const known=find(m.name),d=(known&&known.medicine||!m.read?known:find(m.read))||{},info=d.medicine||d.ingredient&&{basis:'none',name:d.ingredient.name,name_ar:d.ingredient.name_ar,uses:[],avoid:[],cautions:[],side_effects:[],interactions:[],storage:[]};let text=ownAnswer(m,d,q,groups,intents,ar);const told=note||m.read&&(ar?`فهمت «${m.typed}» على أنه «${m.read}». إن كان غيره فاكتب الاسم كما هو على العلبة.`:'');if(text&&told)text=told+'\n\n'+text;
  if(text){const has={uses:info.uses.length,side_effects:info.side_effects.length,warnings:info.avoid.length+info.cautions.length,interactions:info.interactions.length,storage:info.storage.length,pregnancy:info.pregnancy_category||info.breastfeeding||[...info.avoid,...info.cautions].some(f=>f.name==='Pregnancy')};
   let missing=aspects.filter(a=>!has[a]);if(!missing.length&&!aspects.length&&/register|none/.test(info.basis))missing=[...(info.basis==='none'?['uses']:[]),'side_effects','warnings'];
   const p={medicine:m.key.replace(/\+/g,' and '),topic:info.name,arabic:info.name_ar.replace(/\s*\(.*?\)/g,'')},res={...own,text,disclaimer:(info.basis==='us_label'?R.disclaimer.us:R.disclaimer.palestine)[L],...(info.basis==='none'&&m.brand&&onlyAway(d)?away:{}),before:{m,plan:p}};
   if(!missing.length)return res;searching();const w=write(await gather(p,L,missing,true),q,groups,intents,ar);
   return w.text?{...res,mode:'web',text:`${text}\n\n${ar?'من خارج بياناتنا:':'From outside our own data:'}\n${w.text}`,sources:w.sources,disclaimer:R.disclaimer.web[L]}:res}
  plan={...plan,medicine:m.key.replace(/\+/g,' and ')}}
 const name=(q.match(/[A-Za-z][A-Za-z0-9\-]*|[\u0621-\u064a]+/g)||[]).filter(w=>!R.stopAr.has(norm(w))&&!R.stop.has(w.toLowerCase())).join(' ');
 if(name.length>=4){const d=find(name);if(d&&d.notices.some(n=>n.about==='name'&&n.kind==='unsafe'))return{...own,confidence:'high',text:recallAnswer(d,name,ar)}}
 /* a product known by name only: its active ingredient has no source yet, so nothing is said about it */
 for(const w of(q.match(/[A-Za-z][A-Za-z0-9\-]*|[\u0621-\u064a]+/g)||[]).filter(w=>w.length>=4&&!R.stopAr.has(norm(w))&&!R.stop.has(w.toLowerCase())).slice(0,3)){const d=find(w);if(d&&!d.key&&!ordinary(w)&&onlyAway(d)&&d.products.slice(0,d.named).every(p=>!p.known)&&d.matched!=='similar'){const p=d.products[0],n=p.name.split(/[\s\d]/)[0],name=n[0].toUpperCase()+n.slice(1).toLowerCase();
  return{...own,...away,confidence:'low',text:ar?`${iso(name)} موجود في قائمة أدوية الوصفات في وزارة الصحة الإسرائيلية (${iso(p.company_ar||p.company)}). لم نتأكد من مادته الفعالة من مصدر موثوق، لذلك لا نذكر عنه معلومات.\nاقرأ المادة الفعالة على العلبة واكتبها لي، أو اسأل الصيدلي قبل أن تتناوله.`:`${name} is on the Israeli Ministry of Health's list of prescription medicines (${p.company}). We have not confirmed its active ingredient from a source, so we say nothing about it.\nRead the active ingredient on the box and type it here, or ask your pharmacist before you take it.`}}}
 if(!plan.medicine&&!plan.topic&&!plan.arabic)return null;
 searching();const w=write(await gather(plan,L,aspects,false),q,groups,intents,ar);
 if(w.text)return{...base,mode:'web',text:w.text,sources:w.sources,disclaimer:R.disclaimer.web[L],before:{m:null,plan}};
 const said=close.length||left.length!==1||!ARABIC.test(left[0])||new RegExp('(^|\\s)[وب]?ال'+left[0].replace(/^ال/,'')).test(q)||R.against.test(q)?close:near(left[0],true);/* فوستر is a surname, and a trade name too */
 if(said.length)return{...own,confidence:'low',follow_up:said.slice(0,4).map(n=>n.name),text:ar?'لم أجد هذا الاسم بالضبط. هذه أقرب الأسماء إليه، فاختر الموجود على علبتك:':'I did not find exactly that name. These are the nearest ones. Pick the one on your pack:'};
 if(resting())return{...base,status:'no_match',mode:'clarification',confidence:'low',title:ar?'المراجع مشغولة الآن.':'The references are busy.',text:ar?'سألناها أسئلة كثيرة في وقت قصير. أعد السؤال بعد نصف دقيقة.':'They had many questions in a short time. Ask again in half a minute.'};
 if(Date.now()-away<15000)return{...base,status:'no_match',mode:'clarification',confidence:'low',title:ar?'لم أصل إلى المراجع الطبية.':'I could not reach the medical references.',text:ar?'تأكد من اتصالك بالإنترنت ثم أعد السؤال. الأدوية التي في بياناتنا تعمل بدونه.':'Check your internet connection and ask again. The medicines in our own data work without it.'};
 return{...base,status:'no_match',mode:'clarification',confidence:'low',title:ar?'لم أجد جوابًا طبيًا لهذا.':'No medical answer for this.',text:ar?'أجاوب على الأسئلة الطبية والدوائية فقط. اسألني عن دواء باسمه كما هو على العلبة، أو عن مرض أو عرض.':'I answer medical questions only. Ask about a medicine by its name on the pack, or about an illness or a symptom.'}}
return{answer,guess:q=>guess(q),prepare}})();
