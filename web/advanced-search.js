// Standalone edition: filters and results sit above the current tree, wiki or
// editor. Only explicit navigation can cause the editor to ask about leaving.
function installAdvancedSearch(){
 const categories=['조직','업무','사업','규정','자료','용어','외부기관','기타']
 const scopes=['전체','제목','본문','출처']
 const blank=()=>({scope:'전체',kinds:[],path:'',anchor:'',sub:false,exclude:'',order:'관련도순'})
 const icon=key=>'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+({
  search:'M20 20l-4.8-4.8M17 10a7 7 0 1 1-14 0a7 7 0 1 1 14 0',close:'M6 6l12 12M6 18L18 6',
  filter:'M3 7h5m4 0h9M3 17h10m4 0h4M12 7a2 2 0 1 1-4 0a2 2 0 1 1 4 0M17 17a2 2 0 1 1-4 0a2 2 0 1 1 4 0',
  down:'M5 9l7 7 7-7',right:'M9 5l7 7-7 7',reset:'M4 4v6h6M4 10a8.3 8.3 0 1 1 1 7',
  open:'M13 4h7v7M20 4L10 14M10 5H4v15h15v-6'
 })[key]+'"/></svg>'
 const x=(label,key)=>'<button type="button" class="as-icon" aria-label="'+label+'" data-do="'+key+'">'+icon('close')+'</button>'
 const button=(label,key,cls='')=>'<button type="button" class="'+cls+'" data-do="'+key+'">'+label+'</button>'
 const heading=t=>'<div class="as-between"><h2>'+t+'</h2>'+x('닫기','close')+'</div>'
 const tone=k=>kindByName.has(k)?' '+color(kindByName.get(k)):''
 const count=n=>n.toLocaleString('ko-KR')+'건'
 const pathName=k=>treePath(k).map(n=>n.name).join(' > ')
 const name=id=>'<span class="document-name"'+documentColor(id)+'>'+esc(title(id))+'</span>'
 const panel=get('header.top')
 search.classList.add('as-search')
 search.insertAdjacentHTML('beforeend','<span class="as-glass">'+icon('search')+'</span>'+
  '<button id="advanced-toggle" type="button" class="as-icon" title="고급검색" aria-label="고급검색" aria-expanded="false" aria-controls="advanced-panel">'+icon('filter')+'</button>')
 document.body.insertAdjacentHTML('beforeend',
  '<section class="as" id="advanced-results" aria-label="고급검색 결과" hidden><div class="as-paper">'+
  '<div class="as-between"><h1 aria-live="polite">검색 결과 <strong></strong></h1><div class="as-flex">'+
  button(icon('filter')+'조건 수정','edit','as-button')+'<select aria-label="검색 결과 정렬"><option>관련도순</option><option>제목순</option><option>구분순</option></select>'+x('검색 결과 닫기','close')+'</div></div>'+
  '<div class="as-tags"></div><div class="as-hits"></div></div></section>'+
  '<div id="advanced-shade" hidden></div><section class="as" id="advanced-panel" aria-label="고급검색" hidden></section>'+
  '<dialog class="as" id="advanced-pick">'+heading('')+'<input type="search" aria-label="이름 또는 경로 검색" placeholder="이름 또는 경로 검색" autocomplete="off"><div class="as-choices"></div></dialog>'+
  '<dialog class="as" id="advanced-preview"><div class="as-between"><b>문서 미리보기</b>'+x('미리보기 닫기','close')+'</div><article></article></dialog>')
 const toggle=get('#advanced-toggle'),pop=get('#advanced-panel'),shade=get('#advanced-shade')
 const results=get('#advanced-results'),hits=results.querySelector('.as-hits'),sort=results.querySelector('select')
 const picker=get('#advanced-pick'),find=picker.querySelector('input'),choices=picker.querySelector('.as-choices')
 const preview=get('#advanced-preview'),sample=preview.querySelector('article')
 let state=blank(),draft=null,previous='',timer,serial=0,previewSerial=0,choiceKey,entries
 const activeSearch=()=>!!draft||!results.hidden
 function position(){
  const rect=search.getBoundingClientRect(),top=panel.getBoundingClientRect().bottom
  for(const el of [shade,results])el.style.top=top+'px'
  pop.style.top=(rect.bottom+8)+'px'
  pop.style.maxHeight=Math.max(120,window.innerHeight-rect.bottom-20)+'px'
  const half=Math.min(290,innerWidth*.47)
  pop.style.left=(innerWidth<=650?innerWidth/2:clamp(rect.left+rect.width/2,half+6,innerWidth-half-6))+'px'
 }
 new ResizeObserver(position).observe(panel)
 window.addEventListener('resize',position)
 function sync(){
  pop.hidden=shade.hidden=!draft
  toggle.setAttribute('aria-expanded',String(!!draft))
  toggle.classList.toggle('as-active',activeSearch())
  for(const el of [get('main'),get('#workbench')])el.inert=activeSearch()
  results.inert=!!draft
  if(activeSearch())position()
 }
 function invalidate(){clearTimeout(timer);serial++}
 function cancel(){
  invalidate()
  if(draft)query.value=previous
  draft=null
  sync()
  if(!results.hidden)update()
  toggle.focus({preventScroll:true})
 }
 function close(clear=false){
  invalidate();previewSerial++
  if(preview.open)preview.close()
  if(picker.open)picker.close()
  results.hidden=true
  draft=null
  state=blank()
  if(clear)query.value=''
  sync()
 }
 function openFilters(){
  if(!activeSearch()&&(get('#workbench').inert||get('main').inert))return
  hideOptions()
  previous=query.value
  draft=structuredClone(state)
  sync();draw();pop.scrollTop=0
  query.focus({preventScroll:true})
 }
 const check=(field,text)=>'<label class="as-check"><input type="checkbox" data-check="'+field+'"'+(draft[field]?' checked':'')+'>'+text+'</label>'
 function tones(field,options){
  const values=field==='scope'?[draft.scope]:draft.kinds.length?draft.kinds:['전체']
  return '<div class="as-tones">'+options.map(v=>'<button type="button" data-'+field+'="'+v+'" aria-pressed="'+values.includes(v)+'"'+tone(v)+'>'+v+'</button>').join('')+'</div>'
 }
 function pick(field){
  const value=draft[field],isPath=field==='path'
  const label=value?(isPath?esc(pathName(value)):name(value)):(isPath?'전체 경로':'문서 선택')
  return '<div class="as-flex"><button type="button" data-pick="'+field+'" aria-label="'+(isPath?'상위 경로':'연결 문서')+' 선택" class="as-pick"><span>'+label+'</span>'+icon('down')+'</button>'+
   (value?x((isPath?'경로':'연결 문서')+' 해제',field):'')+'</div>'
 }
 function draw(){
  const row=(label,content)=>'<div class="as-row"><b>'+label+'</b><div>'+content+'</div></div>'
  pop.innerHTML=heading('고급검색')+
   row('검색 범위',tones('scope',scopes))+
   row('문서 구분',tones('kinds',['전체',...categories]))+
   row('상위 경로',pick('path'))+
   row('연결 문서',pick('anchor')+(draft.anchor?check('sub','하위 문서 포함'):''))+
   row('제외 단어','<input id="advanced-exclude" aria-label="제외 단어" maxlength="160" placeholder="공백으로 구분" value="'+esc(draft.exclude)+'">')+
   '<footer class="as-between">'+button(icon('reset')+'조건 초기화','reset','as-text')+button('검색 중…','apply','as-button as-primary')+'</footer>'
  update()
 }
 function apply(){
  state=draft;draft=null
  results.hidden=false;sort.value=state.order;sync();update()
 }
 function choose(key){
  choiceKey=key
  picker.querySelector('h2').textContent=key==='path'?'상위 경로 선택':'연결 문서 선택'
  entries=key==='path'?[...treeByKey.values()].filter(n=>n.children.length).map(n=>[n.key,n.name,pathName(n.key),n.k]):
   Object.entries(documents).map(([id,d])=>[id,d.title,pathText(id,true),kindByName.get(d.type)])
  find.value=''
  drawChoices()
  picker.showModal()
  find.focus()
 }
 function drawChoices(){
  const term=normalize(find.value)
  const list=term?entries.filter(([,t,p])=>normalize(t+' '+p).includes(term)):entries
  if(term){
   const rank=t=>normalize(t)===term?0:normalize(t).startsWith(term)?1:2
   list.sort((a,b)=>rank(a[1])-rank(b[1]))
  }
  let end=0
  choices.replaceChildren();choices.scrollTop=0
  function more(){
   const rows=list.slice(end,end+70)
   end+=rows.length
   choices.insertAdjacentHTML('beforeend',rows.map(([key,t,p,k])=>
    '<button data-value="'+esc(key)+'">'+(choiceKey==='path'?esc(p):
    '<small>'+esc(p)+'</small><span class="document-name"'+(k===undefined?'':' '+color(k))+'>'+esc(t)+'</span>')+'</button>').join(''))
  }
  if(!list.length)choices.innerHTML='<p class="empty">일치하는 항목이 없습니다.</p>'
  more()
  choices.onscroll=()=>{if(end<list.length&&choices.scrollTop+choices.clientHeight>=choices.scrollHeight-80)more()}
 }
 find.oninput=drawChoices
 find.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)choices.querySelector('button')?.click()}
 picker.onclose=()=>{choices.onscroll=null;entries=null;choices.replaceChildren()}
 picker.onclick=e=>{
  const b=e.target.closest('button')
  if(!b)return
  picker.close()
  if(!b.dataset.value||!draft)return
  draft[choiceKey]=b.dataset.value
  if(choiceKey==='anchor')draft.sub=false
  draw()
  pop.querySelector('[data-pick="'+choiceKey+'"]').focus()
 }
 function descendants(roots){
  const ids=new Set()
  function visit(n){
   for(const child of n.children){
    if(child.id)ids.add(child.id)
    visit(child)
   }
  }
  for(const n of roots)visit(n)
  return [...ids]
 }
 function params(s){
  const path=s.path?descendants([treeByKey.get(s.path)]):null
  let anchors=null
  if(s.anchor){
   anchors=[s.anchor]
   if(s.sub)anchors.push(...descendants([...treeByKey.values()].filter(n=>n.id===s.anchor)))
  }
  return {...s,text:query.value,path,anchors}
 }
 function tags(){
  const s=state
  const tag=(field,text,k='')=>'<button data-del="'+field+'" aria-label="'+esc(text)+' 해제"'+tone(k)+'>'+esc(text)+icon('close')+'</button>'
  results.querySelector('.as-tags').innerHTML=s.kinds.map(k=>tag(k,k,k)).join('')+
   (s.scope==='전체'?'':tag('scope',s.scope))+
   (s.path?tag('path',pathName(s.path)):'')+(s.anchor?tag('anchor',title(s.anchor)+(s.sub?' 및 하위 문서':'')):'')+
   (s.exclude?tag('exclude',s.exclude+' 제외'):'')
 }
 function snippet(value){
  const t=query.value.trim()
  if(!t)return esc(value)
  const words=t.split(/\s+/).map(w=>w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'))
  return value.split(new RegExp('('+words.join('|')+')','gi')).map((x,i)=>i%2?'<mark>'+esc(x)+'</mark>':esc(x)).join('')
 }
 function routeFor(id){
  if(!state.path||!areas[id])return
  return areas[id].find(p=>treePath(nodeKey(id,p)).some(n=>n.key===state.path))
 }
 function crumbs(id){
  const route=routeFor(id)
  const p=treePath(nodeKey(id,route??areaPaths(id)[0]??'')).slice(0,-1).map(n=>n.name).join(' > ')
  return '<small>'+esc(p)+'</small>'
 }
 function update(offset=0,delay=0){
  invalidate()
  const rev=serial,submit=pop.querySelector('[data-do=apply]')
  if(draft)submit.textContent='검색 중…'
  else if(!offset){
   tags()
   results.scrollTop=0
   results.querySelector('strong').textContent='검색 중…'
   hits.replaceChildren()
  }
  timer=setTimeout(async()=>{
   try{
    const response=await run('archive-advanced',{...params(draft||state),countOnly:!!draft,offset})
    if(rev!==serial||!response)return
    const {total,items}=response
    if(draft){submit.innerHTML=count(total)+' 보기'+icon('right');return}
    results.querySelector('strong').textContent=count(total)
    hits.querySelector('.as-more')?.remove()
    if(!total){
     hits.innerHTML='<div class="as-empty">조건에 맞는 문서가 없습니다.'+button('검색 초기화','reset','as-button')+'</div>'
     return
    }
    hits.insertAdjacentHTML('beforeend',items.map(r=>'<button class="as-hit" data-hit="'+esc(r.id)+'">'+crumbs(r.id)+name(r.id)+
     '<span class="as-snippet">'+(r.source?'출처 · ':'')+snippet(r.snippet)+'</span></button>').join(''))
    if(offset+items.length<total)hits.insertAdjacentHTML('beforeend',button('더 보기'+icon('down'),'more','as-button as-more'))
   }catch(e){
    if(rev!==serial)return
    if(draft)submit.textContent='다시 검색'
    else results.querySelector('strong').textContent='검색 실패'
    notifyError('검색 조건을 확인하고 다시 시도하세요.')
    console.error(e)
   }
  },delay)
 }
 async function showPreview(id){
  const rev=++previewSerial
  const model=await fetchArticle(id)
  const connected=await run('archive-neighbors',model.id)
  if(rev!==previewSerial||results.hidden||draft)return
  id=model.id
  const related=connected.filter(target=>Object.hasOwn(documents,target))
   .sort((a,b)=>relatedRank(a)-relatedRank(b)).slice(0,6)
  const links=related.map(target=>'<button class="token" data-document="'+esc(target)+'"'+documentColor(target)+'>'+esc(title(target))+'</button>').join('')
  const {cite,footnotes}=citations(model.notes)
  sample.innerHTML=crumbs(id)+'<h1>'+name(id)+'</h1><div class="as-actions">'+
   (links?button(icon('filter')+'연결 문서 찾기','related','as-button'):'')+
   button('위키에서 열기'+icon('open'),'wiki','as-button')+'</div>'+
   articleBody(model.doc,cite)+(links?'<h2>연결 문서</h2><div class="as-actions">'+links+'</div>':'')+footnotes()
  // The underlying wiki and the preview can show the same document.
  for(const n of sample.querySelectorAll('[id]'))n.id='as-'+n.id
  for(const a of sample.querySelectorAll('a[data-cite]'))a.hash='#as-'+a.hash.slice(1)
  for(const a of sample.querySelectorAll('a[data-document]')){
   const target=a.dataset.document
   if(Object.hasOwn(model.redirects,target))a.dataset.document=model.redirects[target]
  }
  preview.dataset.id=id
  if(!preview.open)preview.showModal()
  preview.scrollTop=0
  await renderDiagrams(sample)
 }
 async function visit(id){
  const place=routeFor(id),value=query.value
  preview.close()
  if(studio&&!await studio.leave())return
  close(true)
  if(await navigate(id,'wiki',place))jumpToCase(null,value)
 }
 preview.onclick=e=>{
  const b=e.target.closest('button,a')
  if(!b)return
  e.preventDefault();e.stopPropagation()
  const id=preview.dataset.id
  if(b.dataset.do==='close')preview.close()
  if(b.dataset.do==='wiki')visit(id)
  if(b.dataset.do==='related'){
   preview.close();state={...blank(),anchor:id};query.value='';sort.value=state.order;update()
  }
  if(b.dataset.document)showPreview(b.dataset.document)
  if(b.dataset.cite)sample.querySelector(b.hash)?.scrollIntoView({block:'center'})
 }
 preview.onclose=()=>{previewSerial++;sample.replaceChildren()}
 for(const dialog of [preview,picker])dialog.addEventListener('click',e=>{
  if(e.target!==dialog)return
  const box=dialog.getBoundingClientRect()
  if(e.clientX<box.left||e.clientX>box.right||e.clientY<box.top||e.clientY>box.bottom)dialog.close()
 })
 function clearField(s,key){
  if(categories.includes(key))s.kinds=s.kinds.filter(k=>k!==key)
  else s[key]=blank()[key]
  if(key==='anchor')s.sub=false
 }
 pop.onclick=e=>{
  const b=e.target.closest('button')
  if(!b)return
  const v=b.dataset
  if(v.do==='apply')return apply()
  if(v.do==='close')return cancel()
  if(v.pick)return choose(v.pick)
  if(v.do==='reset')draft=blank()
  if(v.do==='path'||v.do==='anchor')clearField(draft,v.do)
  if(v.scope)draft.scope=v.scope
  if(v.kinds){
   if(v.kinds==='전체')draft.kinds=[]
   else if(draft.kinds.includes(v.kinds))clearField(draft,v.kinds)
   else draft.kinds.push(v.kinds)
  }
  draw()
  if(v.scope||v.kinds)pop.querySelector(v.scope?'[data-scope="'+v.scope+'"]':'[data-kinds="'+v.kinds+'"]').focus({preventScroll:true})
 }
 pop.onchange=e=>{if(e.target.dataset.check){draft[e.target.dataset.check]=e.target.checked;update()}}
 pop.oninput=e=>{
  if(e.target.id!=='advanced-exclude')return
  draft.exclude=e.target.value.trim();update(0,130)
 }
 pop.onkeydown=e=>{if(e.key==='Enter'&&e.target.id==='advanced-exclude'&&!e.isComposing)apply()}
 results.onclick=e=>{
  const b=e.target.closest('button')
  if(!b)return
  const v=b.dataset
  if(v.do==='close'){close(true);toggle.focus();return}
  if(v.do==='edit')return openFilters()
  if(v.do==='more'){b.disabled=true;update(hits.querySelectorAll('[data-hit]').length);return}
  if(v.hit)return showPreview(v.hit)
  if(v.do==='reset'){state=blank();query.value='';sort.value=state.order}
  if(v.del)clearField(state,v.del)
  update()
 }
 sort.onchange=()=>{state.order=sort.value;update()}
 toggle.onclick=()=>draft?cancel():openFilters()
 shade.onclick=cancel
 document.addEventListener('keydown',e=>{
  if(e.key!=='Escape'||e.isComposing||!activeSearch()||document.querySelector('dialog[open]'))return
  e.preventDefault();e.stopPropagation()
  if(draft)cancel()
  else {close(true);toggle.focus()}
 },true)
 panel.addEventListener('click',e=>{
  if(activeSearch()&&!search.contains(e.target)&&e.target.closest('button'))close(true)
 },true)
 return {active:activeSearch,close,input:()=>update(0,120),submit:()=>draft?apply():update()}
}
