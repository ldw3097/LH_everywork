// Public editing fields only. The server owns private metadata and revision IDs.
const uid=()=>crypto.randomUUID().replaceAll('-','')
const copy=x=>structuredClone(x)
const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const date=value=>value?new Date(value).toLocaleString('ko-KR',{dateStyle:'medium',timeStyle:'medium'}):'최초 반입'
const names={title:'제목',kind:'구분',parent:'상위 경로',body:'본문',relations:'관계',related:'관련 문서'}
const actions={create:'생성',delete:'삭제',edit:'편집',undo:'취소',restore:'복원'}
const serverRequest=async(path,data)=>{
 const response=await fetch('/api/v1/'+path,data?{method:'POST',headers:{'Content-Type':'application/json','X-LH-Write':'wiki-v1'},body:JSON.stringify(data)}:{})
 const result=await response.json().catch(()=>null)
 if(!response.ok)throw Object.assign(new Error(result?.error||({401:'다시 로그인하세요.',403:'편집 권한이 없습니다.',413:'내용이 너무 큽니다.'}[response.status]||'서버에 요청하지 못했습니다. 다시 시도하세요.')),{latest:result?.latest})
 return result
}
const serverDocumentUrl=id=>'/?doc='+encodeURIComponent(id)

// Edits refer to base lines. Adjacent edits are independent. Competing
// insertions at the same boundary require an explicit choice.
export async function reconcile(run,base,mine,latest){
 const merged=copy(latest),conflicts=[],choices={}
 for(const key of Object.keys(names)){
  if(equal(mine[key],base[key])||equal(mine[key],latest[key]))continue
  if(equal(base[key],latest[key])){merged[key]=mine[key];continue}
  if(key!=='body'){conflicts.push(key);continue}
  const [left,right]=await Promise.all([mine,latest].map(p=>run('edits',[base.body,p.body])))
  const overlap=([a,b],[c,d])=>a===c||a<d&&c<b
  const apply=(primary,other)=>{
   const out=base.body.split('\n')
   const changes=primary.concat(other.filter(change=>!primary.some(r=>overlap(change,r))))
   for(const [a,b,lines] of changes.sort((a,b)=>b[0]-a[0]))out.splice(a,b-a,...lines)
   return out.join('\n')
  }
  // Preserve all independent edits even when another paragraph overlaps.
  const preferLatest=apply(right,left),preferMine=apply(left,right)
  merged.body=preferLatest
  if(preferLatest!==preferMine){
   conflicts.push('body')
   choices.body={mine:preferMine,latest:preferLatest}
  }
 }
 return {merged,conflicts,choices}
}

export function setupWiki({role,get,run,esc,documents,treeByKey,treePath,kinds,kindByName,active,toolbar,hideOptions,preview,notifyError,
 request=serverRequest,documentUrl=serverDocumentUrl,beforePublish,onPublished,offline=false,openDocument,
 canShowHistory,mountJournal,versionBrowser,viewedVersion,parentKey}){
 const area=get('#workbench'),versions=get('#versions'),reviewer=role==='reviewer'
 function dismissEditMenu(){
  const menu=get('#link-menu')
  if(menu&&!menu.hidden)menu.hidden=true
 }
 area.addEventListener('scroll',dismissEditMenu,true)
 window.addEventListener('resize',dismissEditMenu)
 window.addEventListener('blur',dismissEditMenu)
 const api=request
 const revision=(id,rev=0)=>api('revisions/'+encodeURIComponent(id)+'?rev='+rev)
 const send=(id,op,payload)=>api('documents/'+encodeURIComponent(id)+'/'+op,payload)
 const editable=role!=='reader'
 const color=kind=>kinds[kindByName.get(kind)]?.[1]||'var(--ink)'
 const docTitle=id=>documents[id]?.title||id
 const pathName=key=>key==='@fixed'?'복수 지역 또는 상위 사업 경로 유지':treePath(key).map(n=>n.name).join(' > ')||key
 const field=(key,p)=>key==='parent'?pathName(p[key]):key==='relations'?(p[key]||[]).map(r=>[docTitle(r.target),r.label].join(' · ')).join('\n'):key==='related'?p.related.map(docTitle).join('\n'):p[key]
 const button=(id,label,cls='')=>'<button type="button" id="'+id+'" class="'+cls+'">'+label+'</button>'
 let current=null,serial=0,session,historyDoc='',busy=false
 versions.disabled=false;versions.removeAttribute('title')
 const error=e=>notifyError(e.message||String(e),get('#work-error'))
 const safe=fn=>async(...args)=>{try{await fn(...args)}catch(e){error(e)}}
 const click=(id,fn)=>{const el=get('#'+id);if(el)el.onclick=safe(fn)}
 function open(view,html){
  get('#connection-error').hidden=true
  hideOptions()
  get('main').hidden=true;area.hidden=false
  for(const id of ['wiki','explore','versions'])get('#'+id).setAttribute('aria-pressed',id===view)
  area.innerHTML='<div class="sheet"><p id="work-error" role="alert" hidden></p>'+html+'</div>'
  area.scrollTop=0
 }
 async function confirmAction(dialog,action){
  if(dialog.open)return false
  dialog.returnValue=''
  const answer=new Promise(resolve=>dialog.addEventListener('close',()=>resolve(dialog.returnValue),{once:true}))
  dialog.showModal()
  return (await answer)===action
 }
 async function leave(){
  if(busy)return false
  if(area.hidden){serial++;return true}
  const leaving=current
  if(leaving?.dirty()&&!await confirmAction(get('#discard-dialog'),'discard'))return false
  if(current!==leaving||busy)return false
  current=null
  area.oninput=null
  serial++;area.hidden=true;area.replaceChildren();get('main').hidden=false
  versions.setAttribute('aria-pressed','false')
  toolbar()
  return true
 }
 for(const id of ['wiki','explore','home']){
  const b=get('#'+id),previous=b.onclick
  b.onclick=safe(async()=>{if(await leave())previous()})
 }
 window.addEventListener('beforeunload',event=>{
  if(busy||current?.dirty()){event.preventDefault();event.returnValue=''}
 })
 function picker(label,entries,chosen,callback){
  const dialog=document.createElement('dialog')
  dialog.className='wiki-picker'
  dialog.innerHTML='<form method="dialog"><div class="line"><b>'+esc(label)+'</b><button>닫기</button></div></form><input type="search" aria-label="찾기" placeholder="이름 또는 ID 검색" autofocus><div class="choices"></div>'
  document.body.append(dialog)
  const input=dialog.querySelector('input'),list=dialog.querySelector('.choices')
  function draw(){
   const term=input.value.toLowerCase().replace(/\s/g,'')
   const found=entries.filter(([id,name])=>(id+name).toLowerCase().replace(/\s/g,'').includes(term))
   found.sort((a,b)=>Number(b[1]===input.value)-Number(a[1]===input.value))
   list.innerHTML=found.slice(0,80).map(([id,name,kind])=>'<button data-value="'+esc(id)+'" style="color:'+color(kind)+'">'+esc(name)+'<small>'+esc(id===chosen?'선택됨':id)+'</small></button>').join('')||'<p>검색 결과가 없습니다.</p>'
  }
  input.oninput=draw;draw()
  list.onclick=e=>{const b=e.target.closest('button');if(b){dialog.close();callback(b.dataset.value)}}
  dialog.onclose=()=>dialog.remove()
  dialog.showModal()
 }
 const chooseDoc=callback=>picker('문서 선택',Object.entries(documents).map(([id,d])=>[id,d.title,d.type]),'',callback)

 const projectType=n=>!n.id&&['택지조성','공공주택','도시정비','산업단지','주거복지'].includes(n.name)
 function blank(kind,parent){
  return {kind,title:'',body:'',parent,relations:[],related:[]}
 }
 async function addChild(key){
  const parent=treeByKey.get(key)
  if(!editable||!parent||!area.hidden)return
  const branch=treePath(key)[1]
  const kind=parent.k===kindByName.get('자료')&&branch
   ?(branch.id?documents[branch.id].type:kindByName.get(branch.name)===parent.k?branch.name:'자료')
   :kinds[parent.k][0]
  const create=target=>begin({id:'wiki_'+uid(),revision:0,page:blank(kind,target)})
  // 사업은 권역이나 시군구에서 시작해도 그 아래의 지역·유형 순서를 유지한다.
  if(parent.k===2&&(parent.root||!parent.id)&&!projectType(parent)){
   const entries=[]
   function collect(node){
    if(projectType(node))entries.push([node.key,pathName(node.key),kind])
    else if(node.root||!node.id)node.children.forEach(collect)
   }
   collect(parent)
   picker('사업 지역 및 유형 선택',entries,'',safe(create))
   return
  }
  return create(key)
 }
 async function begin(data,options={}){
  if(current&&!await leave())return
  const view=++serial
  const {id,revision:base}=data,p=copy(options.initialPage??data.page),slot=options.slot||uid()
  const action=options.action||(base?'edit':'create'),locked=action==='delete'
  const fresh=!base,root=base&&!p.parent
  const parentPath=()=>p.parent==='@fixed'?parentKey(id):p.parent
  const parentIds=()=>new Set(treePath(parentPath()).map(n=>n.id).filter(Boolean))
  let ancestors=parentIds()
  if(view!==serial)return
  let token=options.token||uid()
  open('wiki','<div class="preview-dock">'+button('preview','미리보기')+'</div>'+
   '<div class="line heading-bar"><div><small>'+esc(base?'기준 판 #'+base:'위키')+'</small><h2>'+esc(({create:'새 문서',edit:'문서 편집',undo:'선택한 편집 취소',delete:'문서 삭제'})[action])+'</h2></div><div class="row"><button type="button" id="edit-help" class="help-button" aria-label="도움말" title="도움말" aria-haspopup="dialog" aria-controls="markdown-help">?</button>'+button('edit-close','닫기')+'</div></div>'+
   '<fieldset id="page-fields"><div class="row" id="parent-row">'+button('pick-parent','')+'</div>'+
   '<input id="page-title" aria-label="제목" placeholder="문서 제목" value="'+esc(p.title)+'" '+(root||locked?'readonly':'')+'>'+
   '<section id="connections"><div class="line"><button id="toggle-links" type="button" aria-expanded="false" aria-controls="relation-rows"></button>'+
   (locked?'':button('add-edge','관계 추가'))+'</div><div id="relation-rows" hidden></div></section>'+
   (locked?'':'<div id="link-menu" role="menu" aria-label="본문 편집" hidden>'+
    '<button type="button" role="menuitem">문서 링크 삽입</button>'+
    '<button type="button" role="menuitem" aria-haspopup="dialog">표 만들기</button></div>')+
   '<textarea id="markdown-body" aria-label="Markdown 원문" spellcheck="false" placeholder="개요부터 Markdown으로 작성하세요." '+(locked?'readonly':'')+'></textarea><article id="preview-body" hidden></article></fieldset>'+
   '<div id="merge-info"></div><div class="publish row publish-actions">'+
   button('publish',locked?'삭제 확정':'적용',locked?'danger':'primary')+'</div>')
  const raw=get('#markdown-body'),sample=get('#preview-body')
  const title=get('#page-title')
  const rows=get('#relation-rows'),toggle=get('#toggle-links')
  title.style.color=color(p.kind)
  raw.value=p.body
  get('#parent-row').hidden=root
  const parent=get('#pick-parent')
  parent.textContent=pathName(parentPath())||'경로 선택'
  parent.disabled=locked||fresh||p.parent==='@fixed'
  click('pick-parent',()=>{
   const k=kindByName.get(p.kind)
   const list=Array.from(treeByKey.values()).filter(n=>n.k===k&&(k!==2||projectType(n)||n.id&&!n.root)&&
    !treePath(n.key).some(node=>node.id===id))
   picker('상위 경로 선택',list.map(n=>[n.key,pathName(n.key),p.kind]),p.parent,v=>{
    p.parent=v;parent.textContent=pathName(v);ancestors=parentIds();renderRows();changed()
   })
  })
  function changed(){
   if(locked||busy)return
   token=uid()
  }
  const owned=p.relations.map(original=>({target:original.target,label:original.label,original}))
  function sync(){
   p.body=raw.value;p.title=title.value
   // A changed claim must not inherit the previous wording's citation.
   p.relations=owned.map(({target,label,original})=>
    original?.target===target&&original.label===label?original:{target,label})
   return p
  }
  function payload(){
   const page=sync()
   const fields=Object.keys(names).filter(key=>!equal(data.page[key],page[key])).map(key=>names[key])
   const summary=options.summary||(action==='edit'&&fields.length?fields.join('·')+' 수정':'문서 '+actions[action])
   return {slot,token,page,base,action,target:options.target??null,summary}
  }
  // Compare only when leaving, so reverting every change needs no prompt.
  const editor={dirty:()=>!locked&&(options.changed||!equal(sync(),data.page))}
  current=editor
  click('edit-close',leave)

  const rank=target=>['조직','사업','업무','규정','자료','용어','외부기관','기타'].indexOf(documents[target]?.type)
  const titleStyle=target=>'style="color:'+color(documents[target]?.type)+'" title="'+esc(docTitle(target)+' · '+target)+'"'
  const readLink=target=>offline?
   '<button type="button" data-open-doc="'+esc(target)+'" '+titleStyle(target)+'>'+esc(docTitle(target))+'</button>':
   '<a href="'+esc(documentUrl(target))+'" target="_blank" rel="noopener" '+titleStyle(target)+'>'+esc(docTitle(target))+'</a>'
  function showLinks(show){
   rows.hidden=!show;toggle.setAttribute('aria-expanded',show)
  }
  click('toggle-links',()=>showLinks(rows.hidden))
  function renderRows(){
   const scroll=rows.scrollTop
   const entries=owned.map((r,i)=>({...r,i})).filter(r=>!ancestors.has(r.target))
    .sort((a,b)=>rank(a.target)-rank(b.target))
   toggle.textContent='문서 연결 · '+entries.length
   rows.innerHTML=entries.map(({target,label,i})=>{
    const name=locked?readLink(target):'<button type="button" data-target '+titleStyle(target)+'>'+esc(docTitle(target))+'</button>'
    const relation=locked?'<span>'+esc(label)+'</span>':'<input aria-label="관계" placeholder="관계" data-label maxlength="800" value="'+esc(label)+'">'
    const remove=locked?'':'<button type="button" data-remove aria-label="'+esc(docTitle(target))+' 관계 삭제">삭제</button>'
    return '<div class="edge" data-from="'+esc(target)+'" data-i="'+i+'">'+name+relation+remove+'</div>'
   }).join('')
   rows.scrollTop=scroll
  }
  renderRows()
  const pickTarget=callback=>picker('문서 선택',Object.entries(documents).filter(([key])=>key!==id&&!ancestors.has(key)).map(([key,d])=>[key,d.title,d.type]),'',callback)
  click('add-edge',()=>pickTarget(target=>{
   owned.push({target,label:''})
   showLinks(true);renderRows();changed()
   const input=rows.querySelector('[data-i="'+(owned.length-1)+'"] input')
   input.focus();input.scrollIntoView({block:'nearest'})
  }))
  rows.oninput=e=>{
   if(!e.target.matches('[data-label]'))return
   const row=e.target.parentNode
   owned[row.dataset.i].label=e.target.value
  }
  rows.onclick=e=>{
   const b=e.target.closest('button')
   if(b?.dataset.openDoc)return safe(()=>openDocument(b.dataset.openDoc))()
   if(!b||locked)return
   const i=Number(b.parentNode.dataset.i)
   if(b.hasAttribute('data-remove')){owned.splice(i,1);renderRows();changed()}
   else pickTarget(t=>{owned[i].target=t;renderRows();changed()})
  }
  area.oninput=changed
  area.onchange=null
  function mode(previewing){
   raw.hidden=previewing;sample.hidden=!previewing
   get('#preview').setAttribute('aria-pressed',previewing)
  }
  async function displayPreview(){
   const savedToken=token
   get('#work-error').hidden=true
   await preview(sync(),sample,{showTitle:false})
   if(view===serial&&savedToken===token)mode(true)
  }
  click('preview',()=>{
   if(sample.hidden)return displayPreview()
   mode(false)
   raw.focus({preventScroll:true})
  })
  if(!locked){
   const menu=get('#link-menu'),[linkItem,tableItem]=menu.querySelectorAll('button')
   function insertLink(){
    const a=raw.selectionStart,b=raw.selectionEnd
    menu.hidden=true
    raw.focus({preventScroll:true})
    chooseDoc(target=>{
     const name=(raw.value.slice(a,b)||docTitle(target)).replace(/[\[\]\n]/g,' ')
     raw.setRangeText('['+name+'](doc:'+target+')',a,b,'end')
     raw.focus();changed()
    })
   }
   async function insertTable(){
    const pos=raw.selectionEnd,before=raw.value.slice(0,pos),after=raw.value.slice(pos)
    menu.hidden=true
    raw.focus({preventScroll:true})
    const dialog=get('#table-dialog'),form=dialog.querySelector('form')
    form.reset()
    // The first block must be a paragraph, even when inserting into an empty document.
    const intro=before.trim()?'':'개요'
    get('#table-intro').hidden=!intro
    if(!await confirmAction(dialog,'insert')||current!==editor)return
    const height=form.elements.rows.valueAsNumber,width=form.elements.columns.valueAsNumber
    const headers=Array.from({length:width},(_,i)=>'열 '+(i+1))
    const header='| '+headers.join(' | ')+' |'
    const divider='|'+' --- |'.repeat(width)
    const emptyRow='|'+'   |'.repeat(width)
    const table=[header,divider,...Array(height-1).fill(emptyRow)].join('\n')
    const prefix=intro?intro+'\n\n':before.endsWith('\n\n')?'':before.endsWith('\n')?'\n':'\n\n'
    const suffix=after.startsWith('\n\n')?'':after.startsWith('\n')?'\n':'\n\n'
    raw.setRangeText(prefix+table+suffix,pos,pos,'end')
    const start=intro?pos:pos+prefix.length+2
    raw.setSelectionRange(start,start+(intro||headers[0]).length)
    raw.focus({preventScroll:true})
    changed()
   }
   function showEditMenu(e,keyboard=false){
    e.preventDefault()
    const box=raw.getBoundingClientRect()
    const x=keyboard?box.left+16:e.clientX,y=keyboard?Math.max(0,box.top)+40:e.clientY
    menu.hidden=false
    const gap=6,w=menu.offsetWidth,h=menu.offsetHeight
    menu.style.left=Math.max(gap,x+w+2*gap<=innerWidth?x+gap:x-w-gap)+'px'
    menu.style.top=Math.max(gap,Math.min(innerHeight-h-gap,y>=h+2*gap?y-h-gap:y+gap))+'px'
    linkItem.focus({preventScroll:true})
   }
   raw.oncontextmenu=e=>{if(!e.shiftKey)showEditMenu(e)}
   raw.onkeydown=e=>{
    if(e.key==='ContextMenu'||(e.shiftKey&&e.key==='F10'))showEditMenu(e,true)
    if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();insertLink()}
   }
   linkItem.onclick=insertLink
   tableItem.onclick=safe(insertTable)
   click('table-cancel',()=>get('#table-dialog').close())
   menu.addEventListener('focusout',e=>{if(!menu.contains(e.relatedTarget))menu.hidden=true})
   menu.onkeydown=e=>{
    if(e.key==='ArrowDown'||e.key==='ArrowUp'){
     e.preventDefault()
     const next=e.target===linkItem?tableItem:linkItem
     next.focus({preventScroll:true})
    }
    if(e.key==='Escape'){e.preventDefault();raw.focus({preventScroll:true})}
   }
  }
  mode(false)
  if(locked)await displayPreview()
  click('publish',async()=>{
   if(busy)return
   const input=copy(payload())
   if(!input.page.title.trim())throw Error('제목을 입력하세요.')
   if(action==='edit'&&!options.changed&&equal(data.page,input.page))throw Error('변경된 내용이 없습니다.')
   const empty=[...rows.querySelectorAll('[data-label]')].find(input=>!input.value.trim())
   if(empty){showLinks(true);empty.focus();throw Error('관계 문구를 입력하세요.')}
   if(action==='undo'&&input.page.kind==='규정'){
    if(!window.confirm('규정의 현행 효력을 확인했습니까?'))return
    input.confirmed=true
   }
   if(input.token!==token||current!==editor)return
   busy=true;area.inert=true;get('#work-error').hidden=true
   try{
    if(action!=='delete'){
     const [,notes]=await run('preview',input.page.body)
     for(const {target,ref} of input.page.relations){
      if(ref&&notes[ref]?.type!=='source')throw Error(docTitle(target)+' 관계에 필요한 출처 각주 [^'+ref+']를 확인하세요.')
     }
    }
    if(beforePublish)await beforePublish()
    await send(id,'revisions',{...input,directPublish:true})
   }catch(e){
    busy=false;area.inert=false
    if(!e.latest)throw e
    if(!base||e.latest.deleted||locked)throw Error('기준 판이 바뀌었습니다. 문서 역사를 다시 확인하세요.')
    const old=await revision(id,base)
    if(current!==editor||input.token!==token)return
    await resolve(id,old.page,input.page,e.latest,{...input,token:uid()})
    return
   }
   current=null;busy=false;area.inert=false
   if(onPublished){
    await leave()
    await onPublished(id,{action,fresh})
   }else{
    const url=new URL('/',location.origin)
    url.searchParams.set(action==='delete'?'versions':'doc',id)
    if(fresh)url.searchParams.set('view','tree')
    location.assign(url)
   }
  })
  if(options.message)get('#merge-info').textContent=options.message
  if(fresh)title.focus()
 }

 async function diff(a,b){
  let html=''
  for(const [key,name] of Object.entries(names)){
   if(equal(a[key],b[key]))continue
   const before=field(key,a),after=field(key,b)
   const changes=await run('edits',[before,after])
   const lines=before.split('\n')
   html+='<h3>'+name+'</h3>'
   for(const [i,j,added] of changes){
    html+='<div class="diff"><small>'+(i+1)+'행</small>'+
     (i?'<pre>'+esc(lines[i-1])+'</pre>':'')+
     lines.slice(i,j).map(s=>'<pre class="minus">− '+esc(s)+'</pre>').join('')+
     added.map(s=>'<pre class="plus">+ '+esc(s)+'</pre>').join('')+
     (j<lines.length?'<pre>'+esc(lines[j])+'</pre>':'')+'</div>'
   }
  }
  return html||'<p>내용이 같습니다.</p>'
 }
 async function resolve(id,base,mine,latest,options){
  const view=serial
  const {merged,conflicts,choices}=await reconcile(run,base,mine,latest.page)
  const changes=await diff(latest.page,merged)
  if(view!==serial)return
  const undo=options.action==='undo'
  open('wiki','<h2>'+(undo?'선택한 편집 취소':'동시 편집 확인')+'</h2><p>현재 판 #'+latest.revision+' · '+esc(latest.page.title)+'</p>'+
   (conflicts.length?'<p>겹치는 부분의 기준을 선택한 뒤 편집기에서 다듬어 주세요.</p>':'<p>겹치지 않는 변경을 합쳤습니다. 적용 전에 확인하세요.</p>')+
   conflicts.map(k=>'<h3>'+names[k]+'</h3><div class="conflict">'+[base,latest.page,mine].map((p,i)=>'<div><b>'+['기준 판','현재 판',undo?'취소할 때 적용할 값':'내 수정본'][i]+'</b><pre>'+esc(field(k,p))+'</pre></div>').join('')+'</div>'+
    '<select aria-label="'+names[k]+' 선택" id="pick-'+k+'"><option value="">선택</option><option value="mine">'+(undo?'취소 반영':'내 수정본')+'</option><option value="latest">현재 판 유지</option></select>').join('')+
   changes+'<div class="publish row">'+button('return-edit','돌아가기')+button('merge','편집기에서 확인','primary')+'</div>')
  area.oninput=area.onchange=null
  current=undo?null:{dirty:()=>true}
  click('return-edit',()=>{
   current=null
   return undo?history(id):begin({id,page:mine,revision:options.base},{...options,changed:true})
  })
  click('merge',()=>{
   for(const k of conflicts){
    const v=get('#pick-'+k).value
    if(!v)throw Error('겹치는 부분을 선택하세요.')
    if(choices[k])merged[k]=choices[k][v]
    else if(v==='mine')merged[k]=mine[k]
   }
   current=null
   return begin({...latest,page:merged},{...options,changed:true,message:'현재 판과 합친 내용입니다. 변경 내용을 확인한 뒤 적용하세요.'})
  })
 }
 function bindComparison(panel,order){
  const button=panel.querySelector('#compare')
  if(!button)return
  const boxes=[...panel.querySelectorAll('.compare')]
  const key=box=>box.dataset.key??box.value
  order??=boxes.filter(box=>box.checked).map(key)
  button.disabled=order.length!==2
  for(const box of boxes)box.onchange=()=>{
   const index=order.indexOf(key(box))
   if(index!==-1)order.splice(index,1)
   if(box.checked)order.push(key(box))
   if(order.length>2){
    const first=order.shift()
    boxes.find(item=>key(item)===first).checked=false
   }
   button.disabled=order.length!==2
   panel.querySelector('#comparison').replaceChildren()
  }
 }
 async function history(doc='',tab=doc?'doc':'recent',author='',before=0,previous=[]){
  if(!await leave())return
  const view=++serial
  historyDoc=doc||historyDoc||active()||''
  const sectionHeader=offline?'<div id="version-journal"></div>':
   '<div class="line"><h2>버전</h2><div class="row"><small id="version-user"></small><button type="button" id="version-help" class="help-button" aria-label="버전 도움말" title="버전 도움말" aria-haspopup="dialog" aria-controls="server-version-guide">?</button></div></div>'
  open('versions',sectionHeader+'<div id="version-history" hidden></div>')
  area.oninput=area.onchange=null
  if(offline){
   mountJournal(get('#version-journal'))
   if(!canShowHistory()&&tab!=='doc')return
   return versionBrowser({
    root:get('#version-history'),doc,tab,focus:author,active:active(),documents,safe,openDocument,
    color,actions,preview,run,field,names,restoreVersion,bindComparison,confirmAction,
    startPick:safe(async (live,page,summary)=>{
     const data=await revision(live.id)
     if(view!==serial)return
     if(data.deleted||data.revision!==live.revision)throw Error('현재 판이 바뀌었습니다. 다시 비교하세요.')
     return begin(data,{initialPage:page,summary,message:summary+' · 적용하면 새 버전으로 저장됩니다.'})
    }),
    remove:async id=>{
     const data=await revision(id)
     if(view===serial)return begin(data,{action:'delete',summary:'문서 삭제'})
    },
    undo:async r=>{
     const [latest,old]=await Promise.all([revision(r.id),revision(r.id,r.previous)])
     if(view===serial)return resolve(r.id,r.page,old.page,latest,{action:'undo',target:r.revision,summary:'#'+r.revision+' 편집 취소'})
    },
    drafts:(await api('session')).drafts,
    resume:async d=>{
     const draft=await api('drafts/'+d.slot)
     if(view===serial)return begin({id:d.id,revision:draft.base,page:draft.page},draft)
    },
    discard:async d=>{
     await send(d.id,'draft',{slot:d.slot,discard:true})
     if(view===serial)return history('','refresh')
    },
   })
  }
  const viewer=await api('session')
  if(view!==serial)return
  session=viewer
  if(tab==='drafts'&&!session.drafts.length)tab='recent'
  const q=new URLSearchParams()
  if(tab==='doc')q.set('doc',doc)
  if(before)q.set('before',before)
  if(tab==='batch')q.set('batch','initial')
  if(tab==='mine'||tab==='author')q.set('author',author||session.user)
  const {items}=tab==='drafts'?{items:[]}:await api('history?'+q)
  if(view!==serial)return
  const more=items.length>50,rows=previous.concat(items.slice(0,50)),first=rows[0]
  const tabs=[['recent','최근 변경'],['doc','문서 역사']]
  if(!offline)tabs.push(['mine','내 기여'],['batch','일괄 변경'])
  if(editable&&session.drafts.length)tabs.push(['drafts','임시 저장 '+session.drafts.length])
  const tabBar='<nav class="row version-tabs">'+tabs.map(([k,name])=>'<button data-tab="'+k+'" aria-pressed="'+(tab===k)+'">'+name+'</button>').join('')+'</nav>'
  const heading=tab==='doc'&&first?'<div class="line"><h2 style="color:'+color(first.kind)+'">'+esc(first.title)+'</h2><div class="row">'+(!first.deleted?button('read-doc','문서 보기')+(reviewer&&!doc.startsWith('category_')?button('delete-doc','삭제','danger'):''):'삭제됨')+'</div></div>':tab==='author'?'<h3>'+esc(author)+'의 기여</h3>':tab==='batch'?'<h3>최초 반입 · '+esc(first?.release||'')+'</h3>':''
  const body=tab==='drafts'?session.drafts.map((d,i)=>'<div class="change line"><div><b>'+esc(d.title||'제목 없음')+'</b><small>'+date(d.stamp)+'</small></div><div class="row"><button data-draft="'+i+'">이어 쓰기</button><button data-discard="'+i+'">버리기</button></div></div>').join(''):
   rows.map((r,i)=>'<div class="change line"><div><div class="row">'+
    (tab==='doc'?'<input type="checkbox" class="compare" value="'+r.revision+'" aria-label="'+r.revision+'판 선택" '+(i<2?'checked':'')+'>':'<button class="title" data-docrow="'+i+'" style="color:'+color(r.kind)+'">'+esc(r.title)+'</button>')+
    '<button data-view="'+i+'">#'+r.revision+'</button><small>'+date(r.stamp)+'</small>'+
    (r.author?'<button data-user="'+i+'">'+esc(r.author)+'</button>':'')+(r.action?'<small>'+actions[r.action]+' · '+(r.delta>0?'+':'')+r.delta+' B</small>':'')+(r.journalName?'<small>'+esc(r.journalName)+'</small>':'')+'</div><p>'+esc(r.summary||r.release)+'</p></div>'+
    '<div class="row">'+(r.previous?'<button data-diff="'+i+'">비교</button>':'')+
    (reviewer&&tab==='doc'?(r.previous&&r.action!=='delete'&&!r.deleted?'<button data-undo="'+i+'">편집 취소</button>':'')+
    (r.revision!==r.current&&r.action!=='delete'?'<button data-restore="'+i+'">복원</button>':''):'')+'</div></div>').join('')
  if(!offline)get('#version-user').textContent=session.user
  const historyPanel=get('#version-history')
  historyPanel.innerHTML=tabBar+heading+(tab==='doc'&&rows.length>=2?button('compare','선택한 버전 비교'):'')+'<div id="comparison"></div><div id="changes">'+(body||'<p class="empty">표시할 기록이 없습니다.</p>')+'</div>'+(more?button('more','더 보기'):'')
  bindComparison(historyPanel)
  historyPanel.hidden=false
  async function compare(id,a,b){
   const [old,now]=await Promise.all([revision(id,a),revision(id,b)])
   if(view!==serial)return
   const panel=get('#comparison')
   panel.innerHTML='<div class="line"><h3>'+esc(now.page.title)+' · #'+a+' → #'+b+(now.deleted?' (삭제)':old.deleted?' (복원)':'')+'</h3>'+button('close-diff','닫기')+'</div>'+await diff(old.page,now.page)
   click('close-diff',()=>panel.replaceChildren());panel.scrollIntoView({block:'nearest'})
  }
  click('compare',()=>{
   const ids=[...area.querySelectorAll('.compare:checked')].map(n=>Number(n.value))
   if(ids.length!==2)throw Error('비교할 판 두 개를 선택하세요.')
   return compare(doc,ids[1],ids[0])
  })
  click('more',()=>history(doc,tab,author,rows.at(-1).revision,rows))
  click('read-doc',()=>offline?openDocument(doc):location.assign(documentUrl(doc)))
  click('delete-doc',async()=>begin(await revision(doc),{action:'delete',summary:'문서 삭제'}))
  get('.version-tabs').onclick=safe(e=>{
   const tab=e.target.dataset.tab
   if(!tab)return
   if(tab==='doc'&&!historyDoc){chooseDoc(id=>history(id).catch(error));return}
   return history(tab==='doc'?historyDoc:'',tab)
  })
  get('#changes').onclick=safe(async e=>{
   const btn=e.target.closest('button')
   if(!btn)return
   const [op,i]=Object.entries(btn.dataset)[0],r=rows[i],d=session.drafts[i]
   if(op==='docrow')return history(r.id)
   if(op==='user')return history('','author',r.author)
   if(op==='diff')return compare(r.id,r.previous,r.revision)
   if(op==='view'){
    const state=await revision(r.id,r.revision)
    if(view!==serial)return
    const panel=get('#comparison')
    panel.innerHTML='<div class="line"><h3>#'+r.revision+(state.deleted?' · 삭제 당시 내용':'')+'</h3><div class="row">'+
     (!r.deleted?button('view-in-wiki','위키에서 보기'):'')+button('close-diff','닫기')+'</div></div><article></article><details><summary>Markdown 및 연결</summary><pre>'+esc(Object.keys(names).map(k=>names[k]+'\n'+field(k,state.page)).join('\n\n'))+'</pre></details>'
    click('close-diff',()=>panel.replaceChildren())
    click('view-in-wiki',()=>openDocument(r.id,r.revision===r.current?0:r.revision))
    await preview(state.page,panel.querySelector('article'));panel.scrollIntoView({block:'start'})
   }
   if(op==='draft'){
    const draft=await api('drafts/'+d.slot)
    return begin({id:d.id,revision:draft.base,page:draft.page},draft)
   }
   if(op==='discard'){
    if(btn.textContent==='버리기'){btn.textContent='삭제 확정';return}
    await send(d.id,'draft',{slot:d.slot,discard:true});return history('','drafts')
   }
   if(op==='restore')return restoreVersion(doc,r.revision)
   if(op==='undo'){
    const [current,chosen]=await Promise.all([revision(doc),revision(doc,r.revision)])
    if(view!==serial)return
    const old=await revision(doc,r.previous)
    return resolve(doc,chosen.page,old.page,current,{action:'undo',target:r.revision,summary:'#'+r.revision+' 편집 취소'})
   }
  })
 }
 async function restoreVersion(id,number,fromReader=false){
  const dialog=get('#restore-dialog')
  if(!reviewer||!id||!number||busy||dialog.open)return
  const view=serial
  const [latest,chosen]=await Promise.all([revision(id),revision(id,number)])
  if(view!==serial||fromReader&&(active()!==id||viewedVersion()!==number||!area.hidden))return
  if(chosen.deleted||number===latest.revision||busy||dialog.open)return
  if(!await confirmAction(dialog,'restore')||view!==serial||busy)return
  busy=true
  area.inert=get('main').inert=true
  try{
   if(beforePublish)await beforePublish()
   await send(id,'revisions',{base:latest.revision,page:chosen.page,action:'restore',target:number,
    restoreConfirmed:true,summary:'#'+number+'판 복원',slot:uid(),token:uid()})
  }finally{
   busy=false
   area.inert=get('main').inert=false
  }
  if(!fromReader){
   if(offline)return history(id,'refresh')
   return location.assign('/?versions='+encodeURIComponent(id))
  }
  if(onPublished){
   await leave()
   await onPublished(id,{action:'restore',fresh:false})
  }else location.assign(documentUrl(id))
 }
 click('versions',()=>history(active()||'',offline?'files':undefined))
 click('page-versions',()=>history(active(),'doc'))
 click('apply-version',()=>restoreVersion(active(),viewedVersion(),true))
 async function editPage(id){
  if(!id||id!==active()||!area.hidden)return
  const view=++serial,data=await revision(id)
  if(id!==active()||view!==serial||!area.hidden)return
  if(data.deleted)throw Error('삭제된 문서입니다.')
  await begin(data)
 }
 click('edit-page',()=>editPage(active()))
 return {leave,history:safe(history),revision,
  addChild:safe(addChild)}
}

export const esc=x=>String(x).replaceAll('&','&amp;').replaceAll('"','&quot;').replaceAll('<','&lt;').replaceAll('>','&gt;')
export const strongSpan=/(?<![\\*])\*\*(?![\s*])((?:\\.|\*(?!\*)|[^\\*])+?)(?<![\s\\*])\*\*(?!\*)/g
export const renderStrong=html=>html.replace(strongSpan,'<strong>$1</strong>').replace(/\\\*/g,'*')
