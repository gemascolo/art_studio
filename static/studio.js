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
const projectId=new URLSearchParams(location.search).get('project')||'master-of-battles';
function scoped(path){
  return path+(path.includes('?')?'&':'?')+'project='+encodeURIComponent(projectId);
}
function switchProject(id){
  location.assign(id==='master-of-battles'?'/':'/?project='+encodeURIComponent(id));
}
$('project').onchange=e=>switchProject(e.target.value);
$('newProject').onclick=()=>$('projectDialog').showModal();
const projectForm=$('projectForm');
projectForm.elements.name.oninput=e=>{
  const slug=projectForm.elements.slug;
  if(!slug.dataset.custom)slug.value=e.target.value.toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'').slice(0,64);
};
projectForm.elements.slug.oninput=e=>e.target.dataset.custom=e.target.value?'yes':'';
projectForm.onsubmit=async e=>{
  e.preventDefault();
  const created=await api('/projects',new FormData(projectForm));
  switchProject(created.id);
};
async function api(path,body){
  const response=await fetch(scoped(path),body?{method:'POST',headers:{'X-Studio':'1'},body}:{});
  if(!response.ok)throw Error((await response.json()).error||'Request failed');
  return response.json();
}
window.addEventListener('unhandledrejection',e=>toast(e.reason.message));
function art(v,small=true){
  const img=node('img');
  img.alt='';
  img.loading=small?'lazy':'eager';
  img.src=scoped('/image/'+v+(small?'?small':''));
  return img;
}
function render(){
  const query=$('query').value.toLowerCase().trim(), status=$('status').value;
  const list=state.assets.filter(a=>!a.archived && (category==='All'||a.category===category)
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
  if(!list.length)$('gallery').append(node('p',state.assets.length?'No matches. Try clearing a filter.':'Choose New resource to add your first artwork.'));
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
      chooseReference(job.ref);updateProvider();
    };
    reuse.hidden=!!target.archived;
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
    fields.n.value='1';
  }
  const opaqueOnly=google && fields.model.value!=='gemini-nano-banana-3';
  fields.background.options[0].disabled=opaqueOnly;
  if(opaqueOnly)fields.background.value='opaque';
  $('opaqueHint').hidden=projectId!=='master-of-battles' || !opaqueOnly || asset?.category!=='Creatures';
  for(const select of [fields.quality,fields.n]){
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
fields.model.onchange=()=>{
  if(projectId==='master-of-battles' && asset?.category==='Creatures' && fields.background.options[0].disabled)fields.background.value='transparent';
  updateProvider();
  syncSpritePrompt();
};
fields.background.onchange=syncSpritePrompt;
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
  $('project').replaceChildren(...Object.entries(state.projects).map(([id,name])=>new Option(name,id)));
  $('project').value=projectId;
  clockOffset=state.serverTime-Date.now()/1000;
  const active=state.assets.filter(a=>!a.archived);
  const n=active.filter(a=>!a.current).length;
  filters();
  $('summary').textContent=active.length+' assets  ·  '+(active.length-n)+' illustrated  ·  '+n+' missing · '+(state.assets.length-active.length)+' deleted';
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
    $('download').href=scoped('/image/'+v.id);
    $('download').download=asset.id+'-'+v.id+'.png';
  }
  $('versions').replaceChildren(...versions.map(item=>{
    const button=node('button','#'+item.id+' '+item.kind,item===v?'active':'');
    button.prepend(art(item.id));
    button.onclick=()=>show(item);
    return button;
  }));
}
function chooseReference(id){
  const select=fields.ref;
  const value=id?String(id):'';
  if(value && !Array.from(select.options).some(o=>o.value===value)){
    const v=state.library.find(v=>String(v.id)===value);
    const source=v && state.assets.find(a=>a.id===v.asset);
    if(!source)throw Error('Reference unavailable. Choose another image.');
    select.add(new Option(source.name+' · #'+v.id+' '+v.kind,value));
  }
  select.value=value;
  const box=$('chosenArt');
  box.hidden=!value;
  if(value){
    box.querySelector('img').src=scoped('/image/'+value+'?small');
    box.querySelector('span').textContent=select.selectedOptions[0].text;
  }
}
function renderReferences(){
  const results=$('artResults'), query=$('artQuery').value.trim().toLowerCase();
  const sources=new Map(state.assets.map(a=>[a.id,a]));
  results.replaceChildren();
  for(const v of state.library){
    const a=sources.get(v.asset);
    if(!a || a.archived || a.id===asset.id || ($('artScope').value==='current' && a.current!==v.id))continue;
    if(![a.name,a.category,a.race,a.tag,a.id,'#'+v.id].join(' ').toLowerCase().includes(query))continue;
    const button=node('button',null,'card'), thumb=node('div',null,'art');
    thumb.append(art(v.id));
    button.append(thumb,node('b',a.name),node('span',a.category+' · #'+v.id+' · '+(a.current===v.id?'Current':v.kind)));
    button.onclick=()=>{chooseReference(v.id);$('artPicker').close()};
    results.append(button);
  }
  if(!results.childElementCount)results.append(node('p','No matches. Try All versions or clear the search.'));
}
$('browseArt').onclick=async()=>{
  const target=asset.id;
  await refresh();
  if(!editor.open || asset.id!==target)return;
  $('artQuery').value='';
  $('artScope').value='current';
  renderReferences();
  $('artPicker').showModal();
  $('artQuery').focus();
};
$('artQuery').oninput=$('artScope').onchange=renderReferences;
fields.ref.onchange=()=>chooseReference(fields.ref.value);
$('clearArt').onclick=()=>chooseReference('');
async function loadVersions(mode){
  const id=asset.id, result=await api('/asset/'+id);
  if(id!==asset.id)return;
  versions=result;
  asset=state.assets.find(a=>a.id===id);
  const ref=fields.ref.value;
  fields.ref.replaceChildren(new Option('None · create from text',''),...versions.map(v=>new Option('#'+v.id+' '+v.kind,v.id)));
  chooseReference(mode==='reference'?versions[0].id:ref);
  show(versions.find(v=>v.id===(mode==='current'?asset.current:preview?.id))||versions[0]);
}
function originalPrompt(a){
  if(projectId!=='master-of-battles')return [a.name,a.race,a.tag,state.project.style].filter(Boolean).join('. ');
  return [a.name,...[a.race,a.tag].filter(t=>t&&!a.name.toLowerCase().includes(t.toLowerCase())),'Hand-painted fantasy strategy artwork, upper-left lighting, no lettering.',
    a.category==='Terrain'?'Seamless top-down terrain texture.':a.category==='Creatures'?'Full body facing right, clear silhouette.':'Isolated, centered composition.'].filter(Boolean).join(' ');
}
function spritePrompt(a,background){
  const gear=[
    [/minotaur|berserker|axe/i,'Broad axe held clear of the torso.'],
    [/spear|skirmisher|pike/i,'Long polearm angled forward, tip fully visible.'],
    [/crossbow/i,'Compact crossbow aimed right.'],
    [/bowman|archer/i,'Curved bow and a small quiver.'],
    [/sling/i,'A sling raised in one hand.'],
    [/warrior|paladin|swordsman|lord|skeleton/i,'Short steel sword and a round shield with a plain blue face.'],
    [/shaman|mage|wizard|priest|druid|warlock/i,'Simple robe and a tall wooden staff.'],
  ].find(([pattern])=>pattern.test(a.name));
  return [
    'Draw one pixel art battle sprite of '+a.name+'.',
    a.race && !a.name.toLowerCase().includes(a.race.toLowerCase())?'Race: '+a.race+'.':'',
    a.tag?'Magic school: '+a.tag+'.':'',
    gear?.[1],
    'Full body facing right, slight three-quarter view, ready stance. Center the complete silhouette with a small clear margin on every side.',
    'Match a tiny fantasy strategy unit readable at 32 pixels wide. Use a consistent square pixel grid, crisp stair-step edges, dark brown one-pixel outline, chunky shapes and 2–3 flat shades per material. Light from upper left. Cool steel, warm leather and small blue team accents where appropriate.',
    'No antialiasing, gradients, painterly texture, glow, text, UI, frame, ground, base, cast shadow or sprite sheet.',
    background==='transparent'?'Transparent PNG with true alpha around the figure and in all gaps. Never draw a checkerboard or colored backdrop.':'Plain solid background without scenery.'
  ].filter(Boolean).join(' ');
}
function syncSpritePrompt(){
  if(projectId==='master-of-battles' && asset?.category==='Creatures' && ['opaque','transparent'].some(bg=>fields.prompt.value===spritePrompt(asset,bg))){
    fields.prompt.value=spritePrompt(asset,fields.background.value);
  }
}
$('sprite').onclick=()=>{
  if(fields.background.options[0].disabled)fields.model.value='gemini-nano-banana-3';
  fields.background.value='transparent';
  fields.prompt.value=spritePrompt(asset,'transparent');
  updateProvider();
};
async function openAsset(a){
  asset=a;
  const creature=projectId==='master-of-battles' && a.category==='Creatures';
  form.reset();
  if(creature && state.googleKey && !state.key)fields.model.value='gemini-nano-banana-3';
  fields.background.value=a.category==='Terrain'?'opaque':'transparent';
  updateProvider();
  $('sprite').hidden=!creature;
  $('preview').classList.toggle('sprite',creature);
  fields.ref.replaceChildren();
  chooseReference('');
  const original=originalPrompt(a);
  fields.prompt.value=creature && (!a.prompt || a.prompt===original)?spritePrompt(a,'transparent'):a.prompt||original;
  syncSpritePrompt();
  setHeading(a);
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
$('edit').onclick=()=>{chooseReference(preview.id);fields.prompt.focus();fields.prompt.select()};
$('save').onclick=()=>mutate('save');
$('use').onclick=()=>mutate('select',{v:preview.id});
form.onsubmit=async e=>{
  e.preventDefault();
  if(confirm('Send prompt'+(fields.ref.value?' and reference '+fields.ref.selectedOptions[0].text:'')+' to '+providerName()+' for '+fields.n.value+' paid image(s)?'))await mutate('generate');
};
async function localFile(dir,name){
  try{return await (await dir.getFileHandle(name)).getFile()}
  catch(error){if(error.name==='NotFoundError')return null;throw error}
}
async function digest(bytes){
  const hash=await crypto.subtle.digest('SHA-256',bytes);
  return Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,'0')).join('');
}
async function writeLocal(dir,name,data){
  const handle=await dir.getFileHandle(name,{create:true});
  const stream=await handle.createWritable();
  try{await stream.write(data);await stream.close()}
  catch(error){await stream.abort().catch(()=>{});throw error}
}
async function downloadArtwork(root,status){
  if(!await localFile(root,'project.godot'))throw Error('Choose the game root containing project.godot.');
  const manifest=await api('/export.json');
  if(manifest.project!==projectId)throw Error('Wrong project in export.');
  const scripts=await root.getDirectoryHandle('scripts',{create:true});
  const folder=await scripts.getDirectoryHandle('studio_art',{create:true});
  const old=await localFile(folder,'manifest.json');
  const prior=old?JSON.parse(await old.text()):{assets:[]};
  if(prior.project && prior.project!==projectId)throw Error('This folder contains artwork for another project.');
  const known=new Map(prior.assets.map(a=>[a.path,a.sha256]));
  const changes=[];
  for(const item of manifest.assets){
    const match=/^scripts\/studio_art\/([a-z]+)\/([a-zA-Z0-9_-]+\.png)$/.exec(item.path);
    if(!match)throw Error('Invalid asset path.');
    const dir=await folder.getDirectoryHandle(match[1],{create:true}), name=match[2];
    const file=await localFile(dir,name);
    const previous=file?await digest(await file.arrayBuffer()):null;
    if(previous===item.sha256)continue;
    if(file && previous!==known.get(item.path))throw Error('Local changes detected in '+item.path+'. No artwork was overwritten.');
    changes.push({item,dir,name,previous});
  }
  if(!changes.length && old && prior.project===manifest.project && JSON.stringify(prior.assets)===JSON.stringify(manifest.assets)){status.textContent='All '+manifest.assets.length+' images are up to date.';return}
  if(!confirm('Save '+changes.length+' new or updated images and the manifest in '+root.name+'/scripts/studio_art/? Other files stay in place.')){
    status.textContent='Download canceled.';return;
  }
  for(const [i,{item,dir,name,previous}] of changes.entries()){
    status.textContent='Saving '+(i+1)+' of '+changes.length+' · '+name;
    const response=await fetch(scoped('/image/'+item.version));
    if(!response.ok)throw Error('Download failed for '+name+'. Retry to resume.');
    const bytes=await response.arrayBuffer();
    if(await digest(bytes)!==item.sha256)throw Error('Checksum mismatch for '+name);
    const current=await localFile(dir,name);
    if((current?await digest(await current.arrayBuffer()):null)!==previous)throw Error('File changed during download: '+name);
    await writeLocal(dir,name,bytes);
  }
  await writeLocal(folder,'manifest.json',JSON.stringify(manifest,null,2));
  status.textContent='Saved '+changes.length+' images in '+root.name+'/scripts/studio_art/. Open Godot to import them.';
}
$('folderZip').href=scoped('/export.zip');
if(!window.showDirectoryPicker || !window.crypto?.subtle){
  $('saveFolder').hidden=true;
  $('folderStatus').textContent='For direct folder access, use a browser with folder writing enabled. Alternatively, download the ZIP and run python3 import_art.py ~/Downloads/master-of-battles-art.zip ../masterofbattles from the Art Studio repository.';
}
$('saveFolder').onclick=async()=>{
  const status=$('folderStatus');
  $('saveFolder').disabled=true;
  try{
    const root=await window.showDirectoryPicker({id:'master-of-battles',mode:'readwrite'});
    status.textContent='Checking local artwork…';
    await downloadArtwork(root,status);
  }catch(error){status.textContent=error.name==='AbortError'?'Download canceled.':error.message}
  finally{$('saveFolder').disabled=false}
};
const publishDialog=$('publishDialog');
let publicationTimer;
async function reviewPublication(){
  clearTimeout(publicationTimer);
  const start=$('startPublication');
  start.disabled=true;
  try{
    const result=await api('/publish');
    if(!publishDialog.open)return;
    $('publishProgress').hidden=!result.running;
    $('publishState').textContent=result.status.message?
      result.status.message+(result.status.time?' · '+new Date(result.status.time*1000).toLocaleString():''):'';
    $('publishSummary').textContent=result.total+' battle sprites · '+result.changed.length+' new or updated · '+result.removed.length+' returning to procedural figures';
    const items=$('publishItems');
    items.replaceChildren();
    for(const entry of result.changed){
      const row=node('div',null,'row');
      row.append(art(entry.version),node('b',entry.name),node('span','Version #'+entry.version));
      items.append(row);
    }
    for(const id of result.removed)items.append(node('p',id+' → procedural figure'));
    if(result.excluded.length)items.append(node('p','Outside the server roster and skipped: '+result.excluded.join(', ')));
    start.disabled=result.running||!result.total||!(result.changed.length||result.removed.length);
    start.textContent=result.running?'Publishing…':!result.total?'No sprites selected':start.disabled?'Already up to date':'Back up and publish';
    start.onclick=async()=>{
      start.disabled=true;
      try{
        await api('/publish',new URLSearchParams({token:result.token}));
        await reviewPublication();
      }catch(error){$('publishState').textContent=error.message}
    };
    if(result.running)publicationTimer=setTimeout(reviewPublication,2500);
  }catch(error){
    $('publishState').textContent=error.message;
    $('publishProgress').hidden=true;
  }
}
$('publish').onclick=()=>{
  $('publishState').textContent='Checking the live game…';
  $('publishSummary').textContent='';
  $('publishItems').replaceChildren();
  publishDialog.showModal();
  reviewPublication();
};
publishDialog.onclose=()=>clearTimeout(publicationTimer);
$('export').onclick=async()=>{
  await refresh();
  const items=state.assets.filter(a=>!a.archived&&['Generated','Upload'].includes(a.status));
  $('packageCount').textContent=items.length?items.length+' current PNGs and a version manifest.':'Choose Set current on a generated version or upload artwork first.';
  $('zip').hidden=!items.length;
  $('packageList').replaceChildren(...items.map(a=>{
    const item=node('div',null,'row');
    item.append(art(a.current),node('b',a.name),node('span',a.category+' · #'+a.current));
    return item;
  }));
  $('package').showModal();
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
  const primary=projectId==='master-of-battles';
  document.title='Art Studio · '+state.project.name;
  $('publish').hidden=$('play').hidden=$('syncCatalog').hidden=!primary;
  $('zip').href=scoped('/export.zip');
  if(!primary){
    $('export').textContent='Export ZIP';
    $('package').querySelector('h2').textContent='Export '+state.project.name;
    $('exportHelp').textContent='The ZIP contains current artwork grouped by category under scripts/studio_art and a manifest with the project ID and versions.';
  }
  if(state.revision){
    const link=node('a','Commit '+state.revision.slice(0,7));
    link.href='https://github.com/gemascolo/art_studio/commit/'+state.revision;
    link.title=state.revision;
    link.target='_blank';
    link.rel='noopener noreferrer';
    $('revision').replaceChildren(link);
  }
  for(const group of state.groups)resource.category.add(new Option(group,group));
  if(state.alternate)$('credentials').elements.provider.add(new Option(state.alternate,'alternate'));
  for(const model of state.models)fields.model.add(new Option(isGoogle(model)?'Google · '+state.googleModels[model]:model===state.alternateModel?model:'OpenAI · '+model.split('-').pop(),model));
}
function filters(){
  const active=state.assets.filter(a=>!a.archived);
  const race=$('race').value;
  $('race').replaceChildren(new Option('All races',''));
  for(const r of [...new Set(active.map(a=>a.race).filter(Boolean))].sort())$('race').add(new Option(r,r));
  $('race').value=race;
  const nav=document.querySelector('nav');
  nav.replaceChildren();
  for(const name of ['All',...state.groups]){
    const count=name==='All'?active.length:active.filter(a=>a.category===name).length;
    const b=node('button',name+' ('+count+')',name===category?'active':'');
    b.onclick=()=>{category=name;filters();render()};
    nav.append(b);
  }
}
const resource=$('resourceForm').elements;
function editResource(a){
  $('resourceForm').reset();
  $('resourceTitle').textContent=a?'Edit resource':'New resource';
  resource.assetId.value=a?.id||'';
  resource.category.value=a?.category||(category==='All'?state.groups[0]:category);
  resource.slug.value=a?a.id.slice(a.category.length+1):'';
  resource.slug.disabled=resource.category.disabled=!!a;
  for(const k of ['name','race','tag'])resource[k].value=a?.[k]||'';
  $('resourceDialog').showModal();
}
$('addResource').onclick=()=>editResource(null);
$('editResource').onclick=()=>editResource(asset);
$('resourceForm').onsubmit=async e=>{
  e.preventDefault();
  const body=new FormData(e.target), id=resource.assetId.value;
  body.set('op',id?'update':'create');
  body.set('id',id);
  const result=await api('/resources',body);
  $('resourceDialog').close();
  if(!id){
    category=resource.category.value;
    for(const key of ['query','status','race'])$(key).value='';
  }
  await refresh();
  const a=state.assets.find(x=>x.id===result.id);
  if(id){
    asset=a;
    setHeading(a);
  }else await openAsset(a);
};
function setHeading(a){
  $('title').textContent=a.name;
  $('meta').textContent=[a.id,a.race,a.tag,a.absent?'Removed from Godot':a.origin].filter(Boolean).join(' / ');
  $('editor').classList.toggle('deleted',!!a.archived);
  $('restoreResource').hidden=!a.archived;
  $('editResource').hidden=$('deleteResource').hidden=!!a.archived;
}
async function archiveResource(op){
  if(op==='delete'&&!confirm('Delete '+asset.name+' from the active library and exports? You can restore its versions and history later.'))return;
  const body=new FormData();
  body.set('op',op);body.set('id',asset.id);
  await api('/resources',body);
  editor.close();
  await refresh();
  toast(op==='delete'?'Moved to Deleted':'Resource restored');
}
$('deleteResource').onclick=()=>archiveResource('delete');
$('restoreResource').onclick=()=>archiveResource('restore');
$('records').onclick=async()=>{
  await refresh();
  const changes=await api('/changes');
  const deleted=state.assets.filter(a=>a.archived);
  $('deletedList').replaceChildren(...deleted.map(a=>{
    const b=node('button',a.name+' · '+a.category+' · '+a.archived);
    b.onclick=()=>{$('recordsDialog').close();openAsset(a)};
    return b;
  }));
  if(!deleted.length)$('deletedList').textContent='No deleted resources.';
  $('changeList').replaceChildren(...changes.map(c=>{
    const entry=node('article');
    entry.append(node('b',c.asset+' · '+c.action),node('p',c.created+' UTC'),node('p',c.details));
    return entry;
  }));
  $('recordsDialog').showModal();
};
let catalogText='';
$('syncCatalog').onclick=()=>{
  $('catalogFile').value='';
  $('catalogReview').textContent='';
  $('applyCatalog').disabled=true;
  $('catalogDialog').showModal();
};
async function submitCatalog(apply){
  const response=await fetch(scoped('/catalog'+(apply?'?apply=1':'')),{method:'POST',body:catalogText,
    headers:{'Content-Type':'application/json','X-Studio':'1'}});
  const data=await response.json();
  if(!response.ok)throw Error(data.error||'Invalid catalog');
  $('catalogReview').replaceChildren(node('p',Object.entries(data.counts).map(([k,n])=>k+' '+n).join(' · ')),
    node('b',data.changes.length+' changes'),...data.changes.map(([id,action,details])=>node('p',action+' · '+id+' · '+details)));
  $('applyCatalog').disabled=apply;
  if(apply){await refresh();toast('Godot catalog synced')}
}
$('catalogFile').onchange=async e=>{
  $('applyCatalog').disabled=true;
  $('catalogReview').textContent='';
  const file=e.target.files[0];
  if(!file)return;
  catalogText=await file.text();
  await submitCatalog(false);
};
$('applyCatalog').onclick=()=>submitCatalog(true);
boot();
