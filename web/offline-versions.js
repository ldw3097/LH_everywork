// Align both compared versions and the current document by their common
// lines. A later edit that crosses a boundary must be reviewed as one block.
async function versionChoices(run,field,names,older,newer,current){
 const pages=[older,newer,current],choices=[]
 const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
 function add(label,values,display,apply){
  if(same(values[0],values[1]))return
  choices.push({label,text:values.map(display),live:values.findIndex(v=>same(v,values[2])),
   apply:(page,side)=>apply(page,values[side])})
 }
 for(const key of ['title','parent']){
  add(names[key],pages.map(p=>p[key]),v=>field(key,{[key]:v}),(p,v)=>{p[key]=v})
 }
 if(older.body!==newer.body){
  const base=older.body.split('\n')
  const changes=await run('edits',[older.body,newer.body])
  const live=current.body===newer.body?changes:current.body===older.body?[]:
   await run('edits',[older.body,current.body])
  const events=[changes,live].flatMap((edits,side)=>edits.map(([start,end,lines])=>({side,start,end,lines})))
  events.sort((a,b)=>a.start-b.start||a.end-b.end)
  const groups=[]
  for(const edit of events){
   let group=groups.at(-1)
   if(!group||edit.start>group.end||edit.start===group.end&&
      !(edit.start===edit.end&&group.start===group.end)){
    group={start:edit.start,end:edit.end,bySide:[[],[]]}
    groups.push(group)
   }
   group.end=Math.max(group.end,edit.end)
   group.bySide[edit.side].push(edit)
  }
  let shift=0
  for(const {start,end,bySide} of groups){
   const original=base.slice(start,end)
   const [after,now]=bySide.map(edits=>{
    const lines=original.slice()
    for(const e of edits.reverse())lines.splice(e.start-start,e.end-e.start,...e.lines)
    return lines
   })
   const offset=start+shift
   shift+=now.length-original.length
   if(!bySide[0].length)continue
   const range=end-start>1?(start+1)+'–'+end:String(start+1)
   add('본문 · '+range+'행',[original,after,now],lines=>lines.length?lines.join('\n')||'빈 줄':'내용 없음',
    (p,v)=>p.body.splice(offset,now.length,...v))
  }
 }
 for(const key of ['relations','related']){
  const target=row=>key==='relations'?row.target:row
  const ids=new Set([older,newer].flatMap(p=>p[key].map(target)))
  for(const id of ids){
   const values=pages.map(p=>p[key].filter(row=>target(row)===id))
   const render=rows=>rows.length?field(key,{[key]:rows})+(key==='relations'?
    rows.map(r=>r.ref||r.citation).filter(Boolean).map(ref=>' [^'+ref+']').join(''):''):'연결 없음'
   add(names[key],values,render,(p,v)=>{
    const index=p[key].findIndex(row=>target(row)===id)
    p[key]=p[key].filter(row=>target(row)!==id)
    p[key].splice(index<0?p[key].length:index,0,...v)
   })
  }
 }
 return choices
}

// The two lists share the same ordered revisions. Never page through a
// truncated activity feed to calculate file counts or document history.
function createOfflineVersions(edits){
 let point,previousRoot
 const views=new Map()
 const sorting={files:{key:'date',order:'desc'},doc:{key:'date',order:'desc'}}
 const sortKeys={date:'날짜순',count:'개수순',name:'이름순'}
 const sortOrders={desc:'내림차순',asc:'오름차순'}
 function closeOutsideSort(event){
  const toggle=previousRoot?.querySelector('#version-sort-toggle[aria-expanded=true]')
  if(toggle&&!event.target.closest('.version-sort'))toggle.click()
 }
 document.addEventListener('pointerdown',closeOutsideSort)
 document.addEventListener('focusin',closeOutsideSort)
 const collator=new Intl.Collator('ko',{numeric:true})
 const count=n=>n.toLocaleString('ko-KR')
 const clean=name=>name.replace(/\.json$/i,'')
 const normalize=text=>text.normalize('NFC').toLowerCase().replace(/\s+/g,'')
 const stamp=value=>{
  const t=new Date(value),pad=v=>String(v).padStart(2,'0')
  return [pad(t.getFullYear()%100),pad(t.getMonth()+1),pad(t.getDate())].join('.')+' '+pad(t.getHours())+':'+pad(t.getMinutes())
 }
 const blank=(mode,id)=>({mode,id,filter:'',left:0,right:0,checked:null})
 function remember(){
  const list=previousRoot?.querySelector('.version-items'),detail=previousRoot?.querySelector('.version-detail')
  if(list&&detail){
   point.left=list.scrollTop
   point.right=detail.scrollTop
  }
 }
 return function render({root,doc,tab,focus,active,documents,safe,openDocument,color,actions,preview,run,startPick,field,names,
  restoreVersion,remove,undo,drafts,resume,discard,bindComparison,confirmAction}){
  if(!root.isConnected)return
  const {files,history,latest,hasOriginal}=edits.catalog()
  const byFile=new Map(files.map(file=>[file.id,{...file,docs:new Map()}]))
  const byDoc=new Map()
  for(let i=history.length-1;i>=0;i--){
   const r=history[i],file=byFile.get(r.journalId)
   if(!file)continue
   file.last??=r.stamp
   if(!file.docs.has(r.id))file.docs.set(r.id,{last:r,count:0})
   file.docs.get(r.id).count++
   if(!byDoc.has(r.id))byDoc.set(r.id,{id:r.id,rows:[],page:latest.get(r.id)?.page||r.page})
   byDoc.get(r.id).rows.push(r)
  }
  const journals=[...byFile.values()]
  views.clear()
  if(tab==='refresh'&&point){
   remember()
   if(focus||point.mode==='files'&&!byFile.has(point.id))point=blank('files',focus)
   if(doc&&point.mode==='doc')point.right=0
   point.checked=null
  }else{
   point=blank(tab==='doc'?'doc':'files',tab==='doc'?doc:null)
  }
  // 위키에서 바로 연 문서는 편집 이력이 없어도 최초 배포본을 표시한다.
  if(point.mode==='doc'&&point.id&&!byDoc.has(point.id)&&hasOriginal(point.id)){
   const {title,type}=documents[point.id]
   byDoc.set(point.id,{id:point.id,rows:[],page:{title,kind:type}})
  }
  previousRoot=root
  root.hidden=false
  root.className='version-browser'
  const $=selector=>root.querySelector(selector)
  const fileTitle=f=>'<span title="'+esc(f.name)+'">'+esc(clean(f.name))+'</span>'
  const revisionLabel=row=>{
   const file=byFile.get(row.journalId)
   return '<span class="revision-source">'+(file?fileTitle(file):'최초 배포본')+
    ' <b>#'+row.revision+'</b></span>'
  }
  const docTitle=p=>'<span style="color:'+color(p.kind)+'">'+esc(p.title)+'</span>'
  const empty=text=>'<p class="empty">'+text+'</p>'
  let generation=0,rows=[]
  function go(mode,id){
   if(point.mode===mode&&point.id===id)return
   remember()
   views.set(point.mode,point)
   const saved=views.get(mode)
   point=saved&&(!id||saved.id===id)?saved:blank(mode,id)
   draw()
  }
  function fileItem(f){
   const status=f.primary?' · <b class="is-current">메인</b>':f.disabled?' · 미적용':''
   return '<li data-journal-id="'+f.id+'"><button data-item="'+f.id+'" aria-current="'+(point.id===f.id)+'">'+
    fileTitle(f)+'<small>'+count(f.docs.size)+'개 문서'+status+'</small></button></li>'
  }
  function documentItem(d){
   const current=latest.get(d.id)
   return '<li><button data-item="'+esc(d.id)+'" aria-current="'+(point.id===d.id)+'">'+docTitle(d.page)+
    '<small>'+count(d.rows.length)+'회 편집'+(current?.action==='delete'?' · 삭제됨':!current&&d.rows.length?' · 미적용':'')+'</small></button></li>'
  }
  function showFile(f){
   const buttons=f.primary?'<button data-journal-action="clear-primary">메인 편집내역 해제</button>':
    f.disabled?'<button data-journal-action="enable">적용</button>':
    '<button data-journal-action="primary">여기에 변경사항 저장</button>'
   const docs=[...f.docs.values()]
   rows=docs.map(d=>d.last)
   return '<div class="line version-heading"><h2>'+fileTitle(f)+'</h2><div class="row">'+buttons+
    '<button data-journal-action="deactivate" aria-haspopup="dialog" aria-controls="journal-deactivate">비활성</button></div></div>'+
    (docs.length?'<table class="version-table file-table"><thead><tr><th>문서명</th><th>최근 변경</th><th>편집</th></tr></thead><tbody id="changes">'+
    docs.map(({last:r,count:n},i)=>'<tr class="change"><td><button class="title" data-docrow="'+i+'">'+docTitle(r.page)+'</button>'+
     '<small>'+esc(r.summary)+'</small></td><td><button data-view="'+i+'" title="마지막 편집 내용 보기">'+actions[r.action]+
     '<small>'+stamp(r.stamp)+'</small></button></td><td><button data-docrow="'+i+'">'+count(n)+'회</button></td></tr>').join('')+
     '</tbody></table>':empty('이 편집내역에 변경된 문서가 없습니다.'))
  }
  async function showDocument(d,token){
   const current=latest.get(d.id),deleted=current?.action==='delete'
   const revisions=d.rows.slice()
   if(hasOriginal(d.id)){
    const base=await edits.original(d.id)
    if(token!==generation)return
    revisions.push({...base,key:'base'})
   }
   rows=revisions
   const applied=current?.revision??revisions.find(r=>!r.journalId)?.revision
   const allowEdit=applied&&!deleted
   const controls=(allowEdit?'<button id="read-doc">문서 보기</button>':'')+
    (allowEdit&&!d.id.startsWith('category_')?'<button id="delete-doc" class="danger">삭제</button>':'')
   const enabled=revisions.filter(r=>!r.disabled)
   point.checked??=(enabled.length>1?enabled:revisions).slice(0,2).map(r=>r.key)
   const selected=new Set(point.checked)
   return '<div class="line version-heading"><h2>'+docTitle(d.page)+(deleted?' <small>삭제됨</small>':'')+'</h2>'+
    '<div class="row">'+controls+'</div></div>'+
    (rows.length>1?'<button id="compare">선택한 버전 비교</button>':'')+
    '<table class="version-table doc-table"><thead><tr><th aria-label="비교"></th><th>변경 일시</th><th>편집내역</th><th></th></tr></thead><tbody id="changes">'+
    revisions.map((r,i)=>{
     const file=byFile.get(r.journalId),live=r.revision===applied
     const label=live?'<b class="is-current">현재</b>':r.disabled?'미적용':''
     const fileLink=file?'<button data-origin="'+i+'">'+fileTitle(file)+'</button>':''
     const restore=applied&&!r.disabled&&!live&&r.action!=='delete'?'<button data-restore="'+i+'">복원</button>':''
     const cancel=allowEdit&&r.previous&&!r.disabled&&r.action!=='delete'?'<button data-undo="'+i+'">편집 취소</button>':''
     return '<tr class="change"><td>'+(rows.length>1?'<input type="checkbox" class="compare" data-key="'+esc(r.key)+'" aria-label="'+r.revision+'판 비교" '+(selected.has(r.key)?'checked':'')+'>':'')+'</td>'+
      '<td><button data-view="'+i+'">'+(file?stamp(r.stamp):'최초 배포본')+'<small>#'+r.revision+' '+label+'</small></button></td>'+
      '<td>'+ fileLink+'<small>'+esc([r.author,r.summary].filter(Boolean).join(' · '))+'</small></td><td>'+restore+cancel+'</td></tr>'
    }).join('')+'</tbody></table>'
  }
  function draw(){
   const token=++generation
   const isFile=point.mode==='files'
   const map=isFile?byFile:byDoc
   const items=[...map.values()],sort=sorting[point.mode]
   const nameOf=item=>isFile?clean(item.name):item.page.title
   const dateOf=item=>isFile?item.last||item.created:item.rows[0]?.stamp??''
   const countOf=item=>isFile?item.docs.size:item.rows.length
   function compareItems(a,b){
    if(isFile&&a.primary!==b.primary)return a.primary?-1:1
    const byName=collator.compare(nameOf(a),nameOf(b))
    const delta=sort.key==='count'?countOf(a)-countOf(b):
     sort.key==='date'?dateOf(a).localeCompare(dateOf(b)):byName
    return (sort.order==='desc'?-delta:delta)||byName
   }
   items.sort(compareItems)
   if(!map.has(point.id))point.id=(!isFile&&map.has(active)?active:items[0]?.id)??null
   const selected=map.get(point.id)
   const primary=journals.find(f=>f.primary)
   const legacy=drafts.length?'<details class="old-drafts"><summary>이전 임시 저장 · '+drafts.length+'</summary>'+
    drafts.map((d,i)=>'<div class="line"><span>'+esc(d.title)+'</span><div class="row"><button data-draft="'+i+'">이어 쓰기</button><button data-discard="'+i+'">버리기</button></div></div>').join('')+'</details>':''
   const choices=(group,options)=>Object.entries(options).map(([value,label])=>
    '<button type="button" data-sort="'+group+'" value="'+value+'">'+label+'</button>').join('')
   root.innerHTML='<div class="line version-bar"><nav class="row version-tabs" aria-label="버전 보기">'+
    '<button data-tab="files" aria-pressed="'+isFile+'">편집내역별</button><button data-tab="doc" aria-pressed="'+!isFile+'">문서별</button></nav>'+
    (isFile&&edits.canShowHistory()?'<button id="journal-new">새 편집내역</button>':'')+'</div>'+
    '<div class="version-columns"><aside class="version-index"><div class="version-search">'+
    '<input type="search" id="version-filter" placeholder="'+(isFile?'편집내역 검색':'문서 검색')+'" aria-label="'+(isFile?'편집내역 검색':'문서 검색')+'">'+
    '<div class="version-sort"><button type="button" id="version-sort-toggle" aria-label="정렬" aria-controls="version-sort" aria-expanded="false">'+
    '<svg aria-hidden="true" viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">'+
    '<path d="M3 5h10M3 11h7M3 17h4"/><path class="sort-arrow" d="M17 4v16m-4-4 4 4 4-4"/></svg></button>'+
    '<div id="version-sort" hidden><div role="group" aria-label="정렬 기준">'+choices('key',sortKeys)+'</div>'+
    '<div role="group" aria-label="정렬 방향">'+choices('order',sortOrders)+'</div></div></div></div>'+
    '<ul class="version-items" id="'+(isFile?'journal-files':'version-docs')+'"></ul></aside>'+
    '<section class="version-detail"><div class="version-content"></div></section></div>'+legacy
   const list=$('.version-items'),filter=$('#version-filter'),detail=$('.version-detail')
   function filterList(){
    const q=normalize(filter.value)
    point.filter=filter.value
    const matches=items.filter(item=>!q||normalize(isFile?item.name:item.page.title).includes(q))
    list.innerHTML=matches.map(isFile?fileItem:documentItem).join('')||
     '<li class="empty">'+(q?'검색 결과가 없습니다.':isFile?'편집내역이 없습니다.':'편집한 문서가 없습니다.')+'</li>'
    if(isFile&&primary){
     const li=list.querySelector('[data-journal-id="'+primary.id+'"]')
     if(li)li.id='journal-status'
    }
   }
   filter.value=point.filter
   filter.oninput=filterList
   const toggle=$('#version-sort-toggle'),panel=$('#version-sort')
   function updateSort(){
    toggle.title='정렬 · '+sortKeys[sort.key]+' · '+sortOrders[sort.order]
    toggle.dataset.order=sort.order
    for(const option of panel.querySelectorAll('button')){
     option.setAttribute('aria-pressed',String(sort[option.dataset.sort]===option.value))
    }
   }
   updateSort()
   toggle.onclick=()=>{
    panel.hidden=!panel.hidden
    toggle.setAttribute('aria-expanded',String(!panel.hidden))
    if(!panel.hidden)panel.scrollIntoView({block:'nearest'})
   }
   $('.version-sort').onkeydown=e=>{
    if(e.key==='Escape'&&!panel.hidden){
     e.preventDefault()
     toggle.click()
     toggle.focus({preventScroll:true})
    }
   }
   panel.onclick=e=>{
    const option=e.target.closest('button[data-sort]')
    if(!option)return
    sort[option.dataset.sort]=option.value
    updateSort()
    items.sort(compareItems)
    filterList()
    list.scrollTop=0
   }
   filterList()
   list.onscroll=()=>{if(token===generation)point.left=list.scrollTop}
   list.scrollTop=point.left
   if(!point.left)list.querySelector('[aria-current=true]')?.scrollIntoView({block:'nearest'})
   const content=$('.version-content')
   const display=safe(async()=>{
    rows=[]
    const html=!selected?empty(isFile?'새 편집내역을 만들어 시작하세요.':'편집한 문서가 없습니다.'):
     isFile?showFile(selected):await showDocument(selected,token)
    if(token!==generation||!root.isConnected)return
    content.innerHTML=html
    const heading=content.querySelector('.version-heading')
    if(heading)heading.insertAdjacentHTML('afterend','<div id="comparison"></div>')
    if(!isFile)bindComparison(root,point.checked)
    detail.scrollTop=point.right
   })
   display()
  }
  async function inspect(row){
   const panel=document.createElement('div'),page=row.page
   const live=latest.get(row.id)
   const canOpen=!row.disabled&&live?.action!=='delete'
   panel.innerHTML='<div class="line"><strong>'+revisionLabel(row)+(row.action==='delete'?' · 삭제 당시 내용':'')+
    '</strong><div class="row">'+(canOpen?'<button id="view-in-wiki">위키에서 보기</button>':'')+
    '<button id="close-diff">닫기</button></div></div>'+
    '<article></article><details><summary>Markdown 및 연결</summary><pre>'+
    esc(Object.keys(names).map(key=>names[key]+'\n'+field(key,page)).join('\n\n'))+'</pre></details>'
   if(canOpen)panel.querySelector('#view-in-wiki').onclick=safe(()=>
    openDocument(row.id,live&&live.revision!==row.revision?row.revision:0))
   $('#comparison').replaceChildren(panel)
   $('.version-detail').scrollTop=0
   await preview(page,panel.querySelector('article'))
  }
  async function compare(older,newer){
   const host=$('#comparison')
   const live=latest.get(older.id)||rows.find(r=>!r.journalId)
   const writable=live&&live.action!=='delete'
   const choices=await versionChoices(run,field,names,older.page,newer.page,live?.page||newer.page)
   if(!host.isConnected||host.querySelector('dialog[open]'))return
   const dialog=document.createElement('dialog')
   dialog.id='version-compare'
   dialog.setAttribute('aria-labelledby','compare-heading')
   const selected=new Map()
   const side=(choice,index,n)=>{
    const rev=n?newer:older
    const isLive=writable&&choice.live===n
    const pick=writable&&!isLive?'<button type="button" data-pick-change="'+index+'" data-side="'+n+
     '" aria-pressed="false" aria-label="'+esc(choice.label)+' #'+rev.revision+' 선택">선택</button>':''
    return '<div class="pick-side"><div class="line"><b>#'+rev.revision+
     (rev.action==='delete'?' · 삭제 당시 내용':'')+(isLive?' · 현재와 같음':'')+'</b>'+pick+'</div>'+
     '<pre class="'+(n?'plus':'minus')+'">'+esc(choice.text[n])+'</pre></div>'
   }
   const blocks=choices.map((c,i)=>'<section class="pick-block"><h3>'+esc(c.label)+'</h3>'+
    (writable&&c.live===2?'<div class="pick-current"><b>현재 #'+live.revision+'</b><pre>'+esc(c.text[2])+'</pre></div>':'')+
    '<div class="pick-pair">'+side(c,i,0)+side(c,i,1)+'</div></section>').join('')
   const hint=!writable?'현재 적용된 문서가 없어 비교만 가능합니다.':
    '선택한 부분만 현재 판 #'+live.revision+'에 반영합니다. 나머지는 그대로 유지됩니다.'
   dialog.innerHTML='<header><div class="line"><h2 id="compare-heading">'+docTitle((live||newer).page)+
    '</h2><button id="close-diff" autofocus>닫기</button></div>'+
    '<div class="compare-sources">'+revisionLabel(older)+'<span aria-hidden="true">→</span>'+revisionLabel(newer)+'</div>'+
    (choices.length?'<small>'+hint+'</small>':'')+'</header>'+
    '<div class="pick-scroll">'+(blocks||empty('두 버전의 내용이 같습니다.'))+'</div>'+
    (writable&&choices.length?'<footer class="line"><span aria-live="polite">0개 선택</span>'+
     '<button class="primary" id="pick-edit" disabled>선택한 변경으로 편집</button></footer>':'')
   dialog.onclose=()=>dialog.remove()
   dialog.onclick=e=>{
    e.stopPropagation()
    const btn=e.target.closest('button')
    if(!btn)return
    if(btn.id==='close-diff'){dialog.close();return}
    if(btn.id==='pick-edit'){
     const page=structuredClone(live.page)
     page.body=page.body.split('\n')
     // Apply from bottom to top so insertions never shift earlier offsets.
     for(const [index,n] of [...selected].sort(([a],[b])=>b-a))choices[index].apply(page,n)
     page.body=page.body.join('\n')
     const summary='두 버전 비교에서 '+selected.size+'개 변경 선택'
     dialog.close()
     return startPick(live,page,summary)
    }
    const index=Number(btn.dataset.pickChange),n=Number(btn.dataset.side)
    if(selected.get(index)===n)selected.delete(index)
    else selected.set(index,n)
    for(const button of btn.closest('.pick-pair').querySelectorAll('button')){
     const on=selected.get(index)===Number(button.dataset.side)
     button.setAttribute('aria-pressed',String(on))
     button.textContent=on?'선택됨':'선택'
    }
    dialog.querySelector('footer span').textContent=selected.size+'개 선택'
    dialog.querySelector('#pick-edit').disabled=!selected.size
   }
   host.replaceChildren(dialog)
   dialog.showModal()
  }
  root.onclick=safe(async e=>{
   const btn=e.target.closest('button')
   if(!btn)return
   const b=btn.dataset
   if(b.tab)return b.tab===point.mode?undefined:go(b.tab,null)
   if(b.item){
    if(point.id===b.item)return
    point.id=b.item;point.right=0;point.checked=null;point.left=$('.version-items').scrollTop
    return draw()
   }
   if(b.docrow!==undefined)return go('doc',rows[b.docrow].id)
   if(b.origin!==undefined)return go('files',rows[b.origin].journalId)
   if(btn.id==='journal-new')return edits.manage('new')
   if(b.journalAction==='deactivate'){
    const file=byFile.get(point.id),dialog=document.querySelector('#journal-deactivate')
    dialog.querySelector('#deactivate-file').textContent=file.name
    dialog.querySelector('#deactivate-primary').hidden=!file.primary
    if(await confirmAction(dialog,'deactivate')&&btn.isConnected)return edits.manage('deactivate',file.id)
    return
   }
   if(b.journalAction)return edits.manage(b.journalAction,point.id)
   if(btn.id==='read-doc')return openDocument(point.id)
   if(btn.id==='delete-doc')return remove(point.id)
   if(btn.id==='close-diff')return $('#comparison').replaceChildren()
   if(btn.id==='compare'){
    const ids=Array.from(root.querySelectorAll('.compare')).flatMap((box,i)=>box.checked?[i]:[])
    if(ids.length!==2)throw Error('비교할 판 두 개를 선택하세요.')
    return compare(rows[ids[1]],rows[ids[0]])
   }
   if(b.view!==undefined)return inspect(rows[b.view])
   if(b.restore!==undefined)return restoreVersion(point.id,rows[b.restore].revision)
   if(b.undo!==undefined)return undo(rows[b.undo])
   if(b.draft!==undefined)return resume(drafts[b.draft])
   if(b.discard!==undefined){
    if(btn.textContent==='버리기'){btn.textContent='삭제 확정';return}
    return discard(drafts[b.discard])
   }
  })
  draw()
 }
}
