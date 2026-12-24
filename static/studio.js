'use strict';
const $ = id => document.getElementById(id);
const editor=$('editor'), form=$('generate'), fields=form.elements;
let state, category='All', asset, versions=[], preview, timer, poll;
function node(tag,text,cls=''){
  const el=document.createElement(tag);
  el.className=cls;
  if(text!=null)el.textContent=text;
  return el;
}
function toast(text){
  const el=$('message');
  (document.querySelector('dialog[open]')||document.body).append(el);
  el.textContent=text;
  clearTimeout(timer);
  timer=setTimeout(()=>el.textContent='',5000);
}
async function api(path,body){
  const response=await fetch(path,body?{method:'POST',headers:{'X-Studio':'1'},body}:{});
  if(!response.ok)throw Error((await response.json()).error||'Request failed');
  return response.json();
}
window.addEventListener('unhandledrejection',e=>toast(e.reason.message));
function art(v,small=true){
  const img=node('img');
  img.alt='';
  img.loading=small?'lazy':'eager';
  img.src='/image/'+v+(small?'?small':'');
  return img;
}
function render(){
  const query=$('query').value.toLowerCase().trim(), status=$('status').value;
  const list=state.assets.filter(a=>(category==='All'||a.category===category)
    && (!$('race').value||a.race===$('race').value)
    && (!status||a.status===status||(status==='Has alternatives'&&a.total>Number(!!a.current)))
    && [a.name,a.tag,a.race,a.id].join(' ').toLowerCase().includes(query));
  if(category==='All')list.sort((a,b)=>Number(!!b.current)-Number(!!a.current));
  $('count').textContent=list.length+' results';
  $('gallery').replaceChildren(...list.map(a=>{
    const card=node('button',null,'card');
    const img=node('div',null,'art');
    if(a.current)img.append(art(a.current));
    else{img.classList.add('empty');img.textContent='◇'}
    card.append(img,node('b',a.name),node('span',[a.race||a.category,a.status,a.total>1?a.total+' versions':''].filter(Boolean).join(' · ')));
    card.onclick=()=>openAsset(a);
    return card;
  }));
  if(!list.length)$('gallery').append(node('p','No matches. Try clearing a filter.'));
}
const isGoogle=model=>Object.hasOwn(state.googleModels,model);
let clockOffset=0;
function tick(){
  const now=Date.now()/1000+clockOffset;
  for(const el of document.querySelectorAll('[data-start]')){
    el.textContent=' · '+Math.max(0,Math.floor(now-Number(el.dataset.start)))+'s elapsed';
  }
  for(const el of document.querySelectorAll('[data-retry]')){
    const left=Math.ceil(Number(el.dataset.retry)-now);
    el.textContent=left>0?'Retry in '+left+'s':'Suggested wait has ended. Reuse settings to retry.';
  }
}
setInterval(tick,1000);
function elapsed(job){
  const span=node('span');
  span.dataset.start=Date.parse(job.created.replace(' ','T')+'Z')/1000;
  return span;
}
function log(container,jobs){
  container.replaceChildren();
  for(const job of jobs){
    const params=JSON.parse(job.params), entry=node('article'), target=state.assets.find(a=>a.id===job.asset);
    const title=node('b',target.name+' · '+job.status);
    if(job.status==='Running')title.append(elapsed(job));
    const retry=JSON.parse(job.usage||'{}')?.retryAt;
    if(retry){
      const countdown=node('p');
      countdown.dataset.retry=retry;
      title.append(countdown);
    }
    const reuse=node('button','Reuse settings');
    reuse.onclick=async()=>{
      $('log').close();
      if(!editor.open||asset.id!==target.id)await openAsset(target);
      fields.model.value=params.model;updateProvider();
      for(const k of ['prompt','model','n','quality','background','size'])fields[k].value=params[k];
      fields.ref.value=job.ref||'';updateProvider();
    };
    entry.append(title,node('p',job.created+' UTC · '+params.model+' · '+params.n+' × '+(isGoogle(params.model)?({'1024x1024':'1:1','1536x1024':'3:2','1024x1536':'2:3'}[params.size]+' · 1K'):params.size)+' · '+params.quality+' · '+params.background+(job.ref?' · reference #'+job.ref:'')+(job.cost==null?'':' · ~$'+job.cost.toFixed(4))),node('p',params.prompt),reuse);
    container.append(entry);
  }
  tick();
  if(!jobs.length)container.append(node('p','No generations yet.'));
}
function providerName(){
  if(isGoogle(fields.model.value))return 'Google AI Studio';
  return state.alternate && fields.model.value===state.alternateModel?state.alternate:'OpenAI';
}
function updateProvider(){
  const provider=$('credentials').elements.provider.value;
  const configured=provider==='google'?state.googleKey:provider==='alternate'?state.alternateKey:state.key;
  const google=isGoogle(fields.model.value);
  if(google && !fields.quality.querySelector('[value="auto"]'))fields.quality.add(new Option('auto','auto'));
  if(!google && fields.quality.value==='auto')fields.quality.value='low';
  if(!google)fields.quality.querySelector('[value="auto"]')?.remove();
  if(google){
    fields.quality.value='auto';
    fields.background.value='opaque';
    fields.n.value='1';
  }
  for(const select of [fields.quality,fields.background,fields.n]){
    for(const option of select.options)option.disabled=google&&!option.selected;
  }
  for(const option of fields.size.options){
    option.label=google?['1:1 · 1K','3:2 · 1K','2:3 · 1K'][option.index]:option.value;
  }
  $('keyStatus').textContent=configured?'Key saved. Enter another key to replace it.':'No key configured.';
  $('testGoogle').hidden=provider!=='google'||!configured;
  $('remove').hidden=!configured;
  $('settings').textContent=state.key||state.googleKey||state.alternateKey?'Settings':'Set API key';
  const ready=google?state.googleKey:providerName()==='OpenAI'?state.key:state.alternateKey;
  const busy=state.jobs.some(j=>j.status==='Running');
  $('notice').textContent=!ready?'Add a key for '+providerName()+' in provider settings.':busy?'Generation running. You can continue browsing.':'Uses your paid account at '+providerName()+'. Results appear in Versions.';
  $('running').hidden=!busy;
  if(busy)$('notice').append(elapsed(state.jobs.find(j=>j.status==='Running')));
  tick();
  form.querySelector('.primary').disabled=busy||!ready;
}
fields.model.onchange=updateProvider;
$('testGoogle').onclick=async()=>{
  const output=$('testResult');
  $('testGoogle').disabled=true;
  output.textContent='Checking saved key…';
  try{
    const result=await api('/key/google/test',new FormData());
    output.textContent='Key accepted. Models listed by Google: '+(result.models.join(', ')||'none')+'. This check does not verify billing or quota.';
  }catch(error){output.textContent=error.message}
  finally{$('testGoogle').disabled=false}
};
$('credentials').elements.provider.onchange=()=>{$('testResult').textContent='';$('credentials').elements.key.value='';updateProvider()};
async function refresh(){
  state=await api('/api');
  clockOffset=state.serverTime-Date.now()/1000;
  const n=state.assets.filter(a=>!a.current).length;
  $('summary').textContent=state.assets.length+' assets  ·  '+(state.assets.length-n)+' illustrated  ·  '+n+' missing';
  updateProvider();
  const busy=state.jobs.some(j=>j.status==='Running');
  $('spend').textContent='Estimated total $'+state.jobs.reduce((sum,j)=>sum+(j.cost||0),0).toFixed(4)+' · '+state.jobs.filter(j=>j.cost==null).length+' without price estimates. Estimates exclude cache discounts.';
  log($('entries'),state.jobs);
  if(editor.open)log($('recent'),state.jobs.filter(j=>j.asset===asset.id));
  render();
  clearTimeout(poll);
  if(busy)poll=setTimeout(async()=>{
    await refresh();
    if(editor.open)await loadVersions();
  },3500);
}
function show(v){
  preview=v;
  $('preview').replaceChildren(v?art(v.id,false):node('p','No illustration yet'));
  $('caption').textContent=v?'#'+v.id+' · '+v.kind+' · '+v.w+' × '+v.h+' · '+v.created+' UTC'+(v.id===asset.current?' · Current':''):'';
  $('use').hidden=!v||v.id===asset.current||v.kind==='Reference';
  $('download').hidden=$('edit').hidden=!v;
  if(v){
    $('download').href='/image/'+v.id;
    $('download').download=asset.id+'-'+v.id+'.png';
  }
  $('versions').replaceChildren(...versions.map(item=>{
    const button=node('button','#'+item.id+' '+item.kind,item===v?'active':'');
    button.prepend(art(item.id));
    button.onclick=()=>show(item);
    return button;
  }));
}
async function loadVersions(mode){
  const id=asset.id, result=await api('/asset/'+id);
  if(id!==asset.id)return;
  versions=result;
  asset=state.assets.find(a=>a.id===id);
  const ref=fields.ref.value;
  fields.ref.replaceChildren(new Option('None · create from text',''),...versions.map(v=>new Option('#'+v.id+' '+v.kind,v.id)));
  fields.ref.value=mode==='reference'?versions[0].id:ref;
  show(versions.find(v=>v.id===(mode==='current'?asset.current:preview?.id))||versions[0]);
}
async function openAsset(a){
  asset=a;
  form.reset();updateProvider();
  fields.ref.replaceChildren();
  fields.prompt.value=a.prompt||[a.name,...[a.race,a.tag].filter(t=>t&&!a.name.toLowerCase().includes(t.toLowerCase())),'Hand-painted fantasy strategy artwork, upper-left lighting, no lettering.',
    a.category==='Terrain'?'Seamless top-down terrain texture.':a.category==='Creatures'?'Full body facing right, clear silhouette.':'Isolated, centered composition.'].filter(Boolean).join(' ');
  fields.background.value=a.category==='Terrain'?'opaque':'transparent';
  $('title').textContent=a.name;
  $('meta').textContent=[a.category,a.race,a.tag].filter(Boolean).join(' / ');
  log($('recent'),state.jobs.filter(j=>j.asset===a.id));
  versions=[];show(null);
  editor.showModal();editor.scrollTop=0;
  await loadVersions('current');
}
async function mutate(op,values={}){
  const id=asset.id, body=new FormData(form);
  body.set('op',op);
  for(const [key,value] of Object.entries(values))body.set(key,value);
  await api('/asset/'+id,body);
  await refresh();
  if(editor.open&&id===asset.id)await loadVersions(['upload','select'].includes(op)?'current':op);
  toast(op==='generate'?'Generation submitted':'Saved in Studio');
}
for(const op of ['upload','reference'])$(op).onchange=async e=>{
  const file=e.target.files[0];e.target.value='';
  if(file)await mutate(op,{file});
};
$('edit').onclick=()=>{fields.ref.value=preview.id;fields.prompt.focus();fields.prompt.select()};
$('save').onclick=()=>mutate('save');
$('use').onclick=()=>mutate('select',{v:preview.id});
form.onsubmit=async e=>{
  e.preventDefault();
  if(confirm('Send prompt'+(fields.ref.value?' and image #'+fields.ref.value:'')+' to '+providerName()+' for '+fields.n.value+' paid image(s)?'))await mutate('generate');
};
$('history').onclick=()=>$('log').showModal();
$('settings').onclick=()=>{$('testResult').textContent='';$('config').showModal()};
$('credentials').onsubmit=async e=>{
  e.preventDefault();await api('/key',new FormData(e.target));e.target.reset();await refresh();$('config').close();
};
$('remove').onclick=async()=>{if(confirm('Remove the stored API key?')){const body=new FormData();body.set('provider',$('credentials').elements.provider.value);await api('/key',body);$('testResult').textContent='';await refresh()}};
document.querySelectorAll('.close').forEach(b=>b.onclick=()=>b.parentNode.close());
for(const id of ['query','race','status'])$(id).oninput=render;
async function boot(){
  await refresh();
  if(state.revision){
    const link=node('a','Commit '+state.revision.slice(0,7));
    link.href='https://github.com/gemascolo/art_studio/commit/'+state.revision;
    link.title=state.revision;
    link.target='_blank';
    link.rel='noopener noreferrer';
    $('revision').replaceChildren(link);
  }
  for(const race of [...new Set(state.assets.map(a=>a.race).filter(Boolean))].sort())$('race').add(new Option(race,race));
  if(state.alternate)$('credentials').elements.provider.add(new Option(state.alternate,'alternate'));
  for(const model of state.models)fields.model.add(new Option(isGoogle(model)?'Google · '+state.googleModels[model]:model===state.alternateModel?model:'OpenAI · '+model.split('-').pop(),model));
  for(const name of ['All',...new Set(state.assets.map(a=>a.category))]){
    const b=node('button',name,name===category?'active':'');
    b.onclick=()=>{document.querySelector('nav .active').classList.remove('active');b.classList.add('active');category=name;render()};
    document.querySelector('nav').append(b);
  }
}
boot();
