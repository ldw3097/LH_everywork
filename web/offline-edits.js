function localTreeKind(type){
 return ['용어','외부기관','기타'].includes(type)?'자료':type
}
function offlineTree(base,changes) {
 const titles=new Map(base.titles.map(row=>[row[0],row]))
 const rows=new Map(base.tree.map(row=>[row[0],row.slice()]))
 const positions=new Map()
 const removed=new Map()
 const changedPaths=new Set()
 const pathError=(message,change)=>Object.assign(Error(message),{journalId:change?.journalId})
 for(const [pos,,id] of rows.values())if(id){
  if(!positions.has(id))positions.set(id,[])
  positions.get(id).push(pos)
 }
 function locations(tree,documents){
  const keys=new Map(), byKey=new Map(), visiting=new Set()
  function key(pos){
   if(keys.has(pos))return keys.get(pos)
   const row=tree.get(pos)
   if(!row||visiting.has(pos)){
    const involved=[...visiting].map(key=>changes.get(tree.get(key)?.[2])).filter(Boolean)
    throw pathError('문서 경로를 확인해 주세요.',removed.get(pos)??involved.at(-1))
   }
   visiting.add(pos)
   const [,parent,id,folder]=row
   const kind=localKinds.indexOf(localTreeKind(documents.get(id)?.[1]))
   const parentKey=parent===null?null:key(parent)
   const result=folder??(parentKey===null?'kind:'+kind:kind===2?id+'@'+parentKey:id)
   if(byKey.has(result))throw pathError('이미 같은 경로에 문서가 있습니다.',changes.get(id))
   visiting.delete(pos)
   keys.set(pos,result)
   byKey.set(result,pos)
   return result
  }
  for(const pos of tree.keys())key(pos)
  return {keys,byKey}
 }
 const baseLocations=locations(rows,titles)
 for(const change of changes.values()){
  const {id,page,placement,action}=change
  const copies=positions.get(id)||[]
  if(action==='delete'){
   if(copies.some(pos=>rows.get(pos)[1]===null))throw pathError('구분 문서는 삭제할 수 없습니다.',change)
   for(const pos of copies){removed.set(pos,change);rows.delete(pos)}
   titles.delete(id)
   continue
  }
  if(titles.get(id)?.[2]!==page.title){
   for(const pos of copies)if(rows.get(pos)[1]!==null){
    rows.get(pos)[4]=null
    changedPaths.add(pos)
   }
  }
  titles.set(id,[id,page.kind,page.title])
  if(placement!==undefined){
   if(copies.length>1||copies.some(pos=>rows.get(pos)[1]===null))throw pathError('이 문서의 경로는 고정되어 있습니다.',change)
   const pos=copies[0]??id
   // Resolve parents after all files have contributed their nodes.
   if(placement==null)throw pathError('상위 노드를 찾을 수 없습니다.',change)
   if(rows.has(pos)&&rows.get(pos)[1]!==placement)changedPaths.add(pos)
   rows.set(pos,[pos,placement,id,null,null])
  }
 }
 const final=locations(rows,titles)
 for(const item of changes.values()){
  if(item.action==='delete'||item.placement===undefined)continue
  const parent=rows.get(item.placement)
  if(!parent||final.keys.get(item.placement)!==item.page.parent)
   throw pathError('저장한 문서의 상위 경로가 일치하지 않습니다.',item)
  let root=parent
  while(root[1]!==null)root=rows.get(root[1])
  if(titles.get(root[2])[1]!==localTreeKind(item.page.kind))
   throw pathError('상위 경로의 트리가 다릅니다.',item)
 }
 const pathOrder=Object.fromEntries(Object.entries(base.pathOrder)
  .filter(([id])=>titles.has(id)).map(([id,keys])=>[
   id,keys.map(key=>final.keys.get(baseLocations.byKey.get(key))).filter(Boolean),
  ]))
 const children=new Map()
 for(const [,parentPos,id] of rows.values()){
  const parent=rows.get(parentPos)
  if(id&&parent?.[2]){
   if(!children.has(parent[2]))children.set(parent[2],new Set())
   children.get(parent[2]).add(id)
  }
 }
 function pathFor(id){
  const copies=[...positions.get(id)||[]]
  if(rows.has(id))copies.push(id)
  return copies.filter(pos=>rows.has(pos)).map(pos=>{
   const names=[]
   while(pos!==null){
    const row=rows.get(pos)
    names.unshift(row[4]??titles.get(row[2])?.[2]??'')
    pos=row[1]
   }
   return names.join('>')
  }).join('·')
 }
 // A descendant can have several placements. Rebuild its entire search
 // path if any ancestor changed, even when it has no revision of its own.
 const paths=new Map()
 if(changedPaths.size)for(const [,parent,id] of rows.values()){
  if(!id||changes.has(id)||paths.has(id))continue
  for(let pos=parent;pos!==null;pos=rows.get(pos)[1]){
   if(!changedPaths.has(pos))continue
   paths.set(id,localSearchNormalize(titles.get(id)[1]+pathFor(id)))
   break
  }
 }
 return {
  value:{...base,titles:[...titles.values()],tree:[...rows.values()],pathOrder},
  titles, rows, children, paths, pathFor, byKey:final.byKey,
 }
}

function localRevisionRecord(record,previous){
 const {page,id,revision,action,author,summary,stamp}=record
 const deleted=action==='delete'
 const size=value=>value?new Blob([value.title,value.body]).size:0
 return {id,revision,previous:record.previous,title:page.title,kind:page.kind,action,author,summary,stamp,
  current:revision,deleted,delta:(deleted?0:size(page))-size(previous)}
}
function checkLocalPage(page){
 if(!page||!localKinds.includes(page.kind)||typeof page.title!=='string'||!page.title.trim()||
    page.title.trim()!==page.title||new Blob([page.title]).size>900||/[\u0000-\u001f\u007f]/.test(page.title)||
    typeof page.parent!=='string'||typeof page.body!=='string'||
    new Blob([page.body]).size>256*1024||!Array.isArray(page.relations)||!Array.isArray(page.related)||
    page.relations.length+page.related.length>1000){
  throw Error('문서 제목, 본문 또는 연결 정보를 확인하세요.')
 }
 const seen=new Set()
 for(const relation of page.relations){
  const {target,label,ref,reverse,citation}=relation
  if(typeof target!=='string'||!localDocId.test(target)||typeof label!=='string'||!label.trim()||
     /[\u0000-\u001f\u007f]/.test(label)||label.length>800||
     (citation!==undefined&&typeof citation!=='string')||(ref!==undefined&&typeof ref!=='string')||(reverse!==undefined&&typeof reverse!=='string')){
   throw Error('연결할 문서와 관계를 확인하세요.')
  }
  const key=target+'\0'+label.trim()
  if(seen.has(key))throw Error('중복된 문서 관계를 확인하세요.')
  seen.add(key)
 }
 if(page.related.some(id=>typeof id!=='string'||!localDocId.test(id))||
    new Set(page.related).size!==page.related.length)throw Error('관련 문서 목록을 확인하세요.')
}
function rewriteOfflineReferences(value,prefix,targets){
 if(Array.isArray(value))return value.map(item=>rewriteOfflineReferences(item,prefix,targets))
 if(!value||typeof value!=='object')return value
 return Object.fromEntries(Object.entries(value).map(([key,entry])=>{
  if(key==='ref'||key==='note')return [key,Array.isArray(entry)?entry.map(ref=>prefix+ref):prefix+entry]
  if(key==='target')return [key,targets[entry]||entry]
  return [key,rewriteOfflineReferences(entry,prefix,targets)]
 }))
}
function outgoingTargets(value,result=new Set()){
 if(Array.isArray(value)){for(const item of value)outgoingTargets(item,result)}
 else if(value&&typeof value==='object'){
  if(typeof value.target==='string')result.add(value.target)
  for(const item of Object.values(value))outgoingTargets(item,result)
 }
 return result
}
const localSearchNormalize = value=>String(value||'').toLowerCase().replace(/[\t-\r\u0085\p{Z}]+/gu,'')
function offlineBodyText(value){
 if(Array.isArray(value))return value.map(offlineBodyText).join('')
 if(!value||typeof value!=='object')return ''
 return [value.text,value.title,value.intro,...['lead','sections','blocks','items','rows'].map(key=>offlineBodyText(value[key]))].join('')
}
function emptyOfflineArticle(id){
 return {id,doc:{sections:[]},notes:{},refs:[],edges:[],records:[],projects:[],units:[],details:{},redirects:{},
  offlineIncoming:[],offlineMentions:[]}
}
function offlineAdd(map,key,item){
 if(!map.has(key))map.set(key,[])
 map.get(key).push(item)
}
function offlineDrafts(record){
 if(!record)return []
 try{return JSON.parse(localStorage.getItem('lh-offline-drafts:'+record.id)||'[]')}
 catch{return []}
}
// Older releases stored drafts locally. Keep them readable until the user
// applies or discards one, without creating storage entries for new edits.
function removeOfflineDraft(record,slot){
 const drafts=offlineDrafts(record)
 const remaining=drafts.filter(item=>item.slot!==slot)
 if(remaining.length===drafts.length)return
 const key='lh-offline-drafts:'+record.id
 try{
  if(remaining.length)localStorage.setItem(key,JSON.stringify(remaining))
  else localStorage.removeItem(key)
 }catch{throw Error('이전 임시 저장 문서를 지울 수 없습니다.')}
}

function createOfflineEdits({base,run,changed,onManage}){
 const dataset={release:base.release.id,fingerprint:base.offlineFingerprint}
 const baseIds=new Set(base.titles.map(row=>row[0]))
 let state={...offlineTree(base,new Map()), latest:new Map(), history:[], byRevision:new Map(),
  projections:new Map(), incoming:new Map(), edges:new Map()}
 const readBase=id=>run('archive-document',id)
 async function source(id){
  return baseIds.has(id)?readBase(id):emptyOfflineArticle(id)
 }
 // Legacy archives store two labels per edge. Split them on demand, using
 // the immutable archive so a revision of A can never rewrite B's links.
 function localPage(page,model){
  if(page.localRelations===true)return page
  const relations=page.relations.map(({reverse,...r})=>r)
  for(const [target,dest,,label,citation] of model.edges){
   if(dest!==model.id||!label||relations.some(r=>r.target===target&&r.label.trim()===label.trim()))continue
   relations.push({target,label:label.trim(),...(citation?{citation}:{})})
  }
  return {...page,relations,localRelations:true}
 }
 async function compile(change,tree){
  const {id,page}=change
  if(change.action==='delete')return null
  const [archived,originalFields]=await Promise.all([source(id),
   baseIds.has(id)?run('archive-fields',id):null,
  ])
  const [doc,notes]=await run('preview',page.body)
  const targets=await run('archive-resolve',[
   ...outgoingTargets(doc),...page.related,...page.relations.map(relation=>relation.target),
  ])
  for(const [original,target] of Object.entries(targets)){
   if(!tree.titles.has(target))throw Error('연결 대상 문서를 찾을 수 없습니다. '+original)
  }
  const prefix='offline:'+id+':'
  const edges=page.relations.map(({target,label,citation,ref})=>{
   if(citation&&!archived.edges.some(([a,b,,text,key])=>a===target&&b===id&&key===citation&&text.trim()===label.trim()))
    throw Error('관계에 사용한 기존 출처를 확인하세요.')
   if(ref&&notes[ref]?.type!=='source')throw Error('관계에 사용한 출처 각주를 확인하세요.')
   return [id,targets[target],label.startsWith('업무')?' '+label:label,null,ref?prefix+ref:citation||null]
  })
  const related=page.related.map(id=>targets[id])
  const patchedDoc={...archived.doc}
  for(const key of ['intro','inline','note','ref','lead','sections'])delete patchedDoc[key]
  Object.assign(patchedDoc,rewriteOfflineReferences(doc,prefix,targets),{title:page.title,type:page.kind})
  const citations=Object.fromEntries(Object.entries(notes).map(([key,note])=>[prefix+key,note]))
  const [names='',cases='']=(originalFields||'').split('\x1f')
  const aliases=names.split('\0').slice(1)
  const fields=[[localSearchNormalize(page.title),...aliases].join('\0'),cases,'',
   localSearchNormalize(offlineBodyText(patchedDoc).replaceAll('**','')),'']
  return {doc:patchedDoc,citations,edges,related,fields,mentions:[...outgoingTargets(doc)].map(key=>targets[key])}
 }

 // A revision number in JSON is local to its file. Keep that identity for
 // links and drafts, assigning display numbers only after the folder is sorted.
 const revisionKey=(journalId,number)=>journalId+'/'+number
 async function prepare(files,recheck=false){
  const history=[], latest=new Map(), byRevision=new Map(), byKey=new Map()
  const max=base.offlineMaxRevision
  for(const {record,name,disabled=false} of files.values()){
   let number=max
   for(const item of record.revisions){
    try{
     if(!item||typeof item.id!=='string'||!localDocId.test(item.id)||!['create','edit','delete','restore','undo'].includes(item.action)||
        item.revision!==++number||!Number.isSafeInteger(item.previous)||item.previous<0||
        !localDate(item.stamp)||
        typeof item.summary!=='string'||!item.summary.trim()||item.summary.length>180){
      throw Error('편집내역의 판 정보가 올바르지 않습니다.')
     }
     const directRestore=item.action==='restore'&&item.restoreConfirmed===true&&item.author===null
     const directPublish=item.action!=='restore'&&item.directPublish===true&&item.author===null
     if(!directRestore&&!directPublish&&(typeof item.author!=='string'||!localEmployee.test(item.author)||item.consent!==true))
      throw Error('편집내역의 작성자 정보를 확인하세요.')
     checkLocalPage(item.page)
     history.push({...item,disabled,journalId:record.id,journalName:name,localNumber:number,key:revisionKey(record.id,number)})
    }catch(error){throw Object.assign(error,{journalId:record.id})}
   }
  }
  history.sort((a,b)=>a.stamp<b.stamp?-1:a.stamp>b.stamp?1:
   a.journalId===b.journalId?a.localNumber-b.localNumber:a.journalId<b.journalId?-1:1)
  const originals=new Map()
  for(const item of history){
   try{
    const {id,journalId}=item
    const prior=latest.get(id)
    const original=async()=>{
     if(!originals.has(id))originals.set(id,await source(id))
     return originals.get(id)
    }
    const resolve=async field=>{
     const number=item[field], owner=item[field+'Journal']??journalId
     if(!Number.isSafeInteger(number)||number<=0||!localIdentifier.test(owner))throw Error('판 번호를 확인하세요.')
     if(number<=max){
      if(!baseIds.has(id)||(await original()).revision!==number||(await original()).offlinePage.kind!==item.page.kind)
       throw Error('편집내역이 기준 문서와 일치하지 않습니다.')
      return number
     }
     const linked=byKey.get(revisionKey(owner,number))
     if(linked?.id===id)return linked.revision
     // Snapshots of an existing article remain readable without another file.
     if(!files.has(owner)&&baseIds.has(id)&&(await original()).offlinePage.kind===item.page.kind)
      return field==='target'?null:(prior?.revision??(await original()).revision)
     throw Error('연결된 판을 찾을 수 없습니다. 원래 편집내역 파일을 확인하세요.')
    }
    if(item.action==='create'){
     if(prior||baseIds.has(id)||!id.startsWith('wiki_')||item.previous!==0||
        item.placement===undefined){
      throw Error('새 문서의 기록이 올바르지 않습니다.')
     }
    }else{
     item.previous=await resolve('previous')
     const parent=byRevision.get(item.previous)
     if(parent&&(item.page.kind!==parent.page.kind||parent.action==='delete'&&item.action!=='restore'))
      throw Error('문서의 구분 또는 복원 이력을 확인하세요.')
    }
    // Display numbers change when journals are added, removed or migrated.
    // Refresh generated labels on the projected copy only, preserving custom summaries.
    if(['restore','undo'].includes(item.action)){
     item.target=await resolve('target')
     if(item.action==='restore'&&/^#\d+판 복원$/.test(item.summary))
      item.summary=item.target?'#'+item.target+'판 복원':'이전 판 복원'
     if(item.action==='undo'&&/^#\d+ 편집 취소$/.test(item.summary))
      item.summary=item.target?'#'+item.target+' 편집 취소':'이전 편집 취소'
    }
    item.summary=item.summary.replace(/^#\d+·#\d+ 비교에서 (\d+개 변경 선택)$/,'두 버전 비교에서 $1')
    if(!item.page.parent&&localTreeKind(item.page.kind)==='자료'&&baseIds.has(id)){
     item.page={...item.page,parent:(await original()).offlinePage.parent}
    }
    if(item.page.localRelations!==true)item.page=localPage(item.page,await original())
    item.revision=max+byRevision.size+1
    if(!item.disabled){
     if(!prior&&!baseIds.has(id)&&item.action!=='create')throw Error('이 문서를 생성한 편집내역이 필요합니다.')
     latest.set(id,item)
    }
    byRevision.set(item.revision,item)
    byKey.set(item.key,item)
   }catch(error){throw Object.assign(error,{journalId:item.journalId})}
  }
  const tree=offlineTree(base,latest)
  const projections=new Map(), incoming=new Map(), edges=new Map()
  // Compile changed articles only. The original archive stays demand-loaded.
  for(const change of latest.values()){
   const existing=state.latest.get(change.id)
   let projected
   try{
    projected=!recheck&&existing?.page===change.page&&existing.action===change.action?
     state.projections.get(change.id):await compile(change,tree)
   }catch(error){throw Object.assign(error,{journalId:change.journalId})}
   projections.set(change.id,projected)
   if(!projected)continue
   const id=change.id
   for(const edge of projected.edges){
    offlineAdd(edges,edge[1],{edge,citation:projected.citations[edge[4]]})
    offlineAdd(incoming,edge[1],{target:id,kind:'links',label:edge[2]})
   }
   for(const target of projected.related)offlineAdd(incoming,target,{target:id,kind:'references',label:'관련 문서'})
   for(const target of projected.mentions)if(target!==id)offlineAdd(incoming,target,{target:id,kind:'mention',label:'본문에서 참조함'})
  }
  const next={...tree,latest,history,byRevision,revisionKeys:byKey,projections,incoming,edges}
  next.search=await searchUpdates(next,originals)
  return next
 }
 function neighbors({id,edges,refs,records}){
  const result=new Set(refs)
  for(const [a,b] of edges){
   if(a===id)result.add(b)
   if(b===id)result.add(a)
  }
  for(const [target] of records)result.add(target)
  return result
 }
 async function searchUpdates(next,originals){
  const fields=[],near=new Map(),affected=new Set(),advanced=[]
  const names=ids=>localSearchNormalize([...new Set([...ids].map(id=>next.titles.get(id)?.[2]))].join(' '))
  for(const [id,item] of next.projections){
   const original=originals.get(id)??await source(id)
   const before=neighbors(original)
   const after=item?neighbors(projectArticle(original,next)):new Set()
   for(const target of before)if(!after.has(target)||original.doc.title!==item?.doc.title)affected.add(target)
   for(const target of after)if(!before.has(target))affected.add(target)
   if(!item){fields.push([id,null]);advanced.push([id,null]);continue}
   const page=next.latest.get(id).page
   const sources=Object.values(item.citations).filter(n=>n.type==='source').map(n=>n.text)
   for(const r of page.relations){
    const note=r.citation&&original.notes[r.citation]
    if(note?.type==='source')sources.push(note.text)
   }
   const links=[...item.edges.map(edge=>edge[1]),...item.related,...original.records.map(row=>row[0])]
   advanced.push([id,{title:page.title,kind:page.kind,links:[...new Set(links)],
    body:page.body.split(/^\s*## 각주\s*$/m,1)[0],source:[...new Set(sources)].join('\n')}])
   const row=item.fields.slice()
   row[2]=localSearchNormalize(item.doc.type+next.pathFor(id))
   row[4]=names(after)
   fields.push([id,row.join('\x1f')])
  }
  for(const id of affected)if(!next.latest.has(id)&&baseIds.has(id)){
   near.set(id,names(neighbors(projectArticle(await source(id),next))))
  }
  return {fields,paths:[...next.paths],near:[...near],advanced}
 }
 async function apply(next){
  await run('archive-search-edits',next.search)
  state=next
  await changed(next.value)
 }
 const journal=connectJournal({dataset,previousDatasets:base.previousDatasets??[],prepare,apply,onManage})
 function basePage(model,id){
  if(!model.offlinePage)throw Error('404')
  return {id,revision:model.revision,page:localPage(model.offlinePage,model),deleted:false}
 }
 async function version(id,number=0){
  const entry=number?state.byRevision.get(number):state.latest.get(id)
  if(entry&&entry.id===id)return {id,revision:entry.revision,page:entry.page,deleted:entry.action==='delete'}
  const original=basePage(await source(id),id)
  if(number&&number!==original.revision)throw Error('문서 또는 판을 찾을 수 없습니다.')
  return original
 }
 async function connections(id){
  const model=await source(id)
  const known=[
   ...(model.offlineIncoming||[]).filter(row=>row.kind!=='links'),
   ...model.edges.filter(([a,,,reverse])=>a===id&&reverse).map(([,target,,label])=>({target,kind:'links',label})),
   ...(model.offlineMentions||[]).filter(target=>target!==id).map(target=>({target,kind:'mention',label:'본문에서 참조함'})),
  ].filter(row=>!state.latest.has(row.target))
  return known.concat(state.incoming.get(id)||[],
   (model.records||[]).map(([target,label])=>({target,kind:'recordLinks',label})),
   (model.projects||[]).map(([target])=>({target,kind:'project',label:'하위 사업·과업'})),
   (model.doc.projectParents||[]).map(([target])=>({target,kind:'project',label:'상위 사업'})))
 }
 async function article(id){
  const original=baseIds.has(id)||!state.latest.has(id)?await readBase(id):emptyOfflineArticle(id)
  return projectArticle(original,state)
 }
 function projectArticle(original,state){
  const id=original.id
  const change=state.latest.get(id)
  if(change?.action==='delete')throw Error('404')
  const projected=state.projections.get(id)
  const model={...original}
  delete model.offlinePage
  delete model.offlineIncoming
  delete model.offlineMentions
  if(!state.latest.size)return model
  const refs=new Set()
  const baseOutgoing=new Set(original.offlinePage?.related||[])
  const baseIncoming=new Set((original.offlineIncoming||[]).filter(item=>item.kind==='references')
   .map(item=>item.target))
  for(const related of model.refs){
   if(baseOutgoing.has(related)&&!projected||baseIncoming.has(related)&&!state.latest.has(related)||
      !baseOutgoing.has(related)&&!baseIncoming.has(related)&&state.latest.get(related)?.action!=='delete'){
    refs.add(related)
   }
  }
  const units=(projected?.doc.type??model.doc.type)==='조직'?[...state.children.get(id)||[]]:model.units
  const edges=[]
  for(const [a,b,forward,reverse,key] of model.edges){
   if(!state.latest.has(a))edges.push([a,b,forward,null,key])
   if(reverse&&!state.latest.has(b))edges.push([b,a,reverse,null,key])
  }
  for(const incoming of state.incoming.get(id)||[])if(incoming.kind==='references')refs.add(incoming.target)
  const notes={...model.notes}
  const seenEdges=new Set(edges.map(edge=>JSON.stringify(edge)))
  function addEdge(edge,citation){
   const key=JSON.stringify(edge)
   if(!seenEdges.has(key)){
    edges.push(edge)
    seenEdges.add(key)
   }
   if(citation)notes[edge[4]]=citation
  }
  for(const target of [id,...units]){
   for(const {edge,citation} of state.edges.get(target)||[])addEdge(edge,citation)
   const changed=state.projections.get(target)
   for(const edge of changed?.edges||[])addEdge(edge,changed.citations[edge[4]])
  }
  if(projected){
   projected.related.forEach(item=>refs.add(item))
   Object.assign(notes,projected.citations)
   model.doc=projected.doc
   model.revision=change.revision
  }
  const projects=model.projects.slice()
  if(model.doc.type==='사업'){
   const existing=new Set(projects.map(([target])=>target))
   for(const target of state.children.get(id)||[])if(!existing.has(target))projects.push([target,null])
  }
  return {...model,refs:[...refs],edges,notes,units,projects}
 }
 async function publish(id,input){
  const records=journal.data()
  if(!records)throw Error('메인 편집내역을 먼저 선택하세요.')
  const {action,page,base:starting,summary,token,employee,consent,target,confirmed}=input
  const directRestore=action==='restore'&&input.restoreConfirmed===true
  const directPublish=action!=='restore'&&input.directPublish===true
  if(!directRestore&&!directPublish&&(consent!==true||typeof employee!=='string'||!localEmployee.test(employee))){
   throw Error('변경 요약과 사번, 저장 동의를 확인하세요.')
  }
  if(!summary.trim()||summary.length>180)throw Error('변경 요약을 확인하세요.')
  page.localRelations=true
  checkLocalPage(page)
  if(page.relations.some(relation=>relation.target===id)||page.related.includes(id))throw Error('자기 자신과 연결할 수 없습니다.')
  if(state.history.some(entry=>entry.token===token))throw Error('이미 저장한 편집입니다.')
  const before=action==='create'?null:await version(id)
  if((before?.revision||0)!==starting)throw Error('기준 판이 변경되었습니다. 편집기를 다시 여세요.')
  if(before&&before.page.kind!==page.kind)throw Error('문서 구분을 바꿀 수 없습니다.')
  if(action==='edit'&&JSON.stringify(before.page)===JSON.stringify(page))throw Error('변경된 내용이 없습니다.')
  if(action==='restore'){
   const chosen=await version(id,target)
   if(!target||chosen.deleted||target===starting||JSON.stringify(chosen.page)!==JSON.stringify(page))
    throw Error('복원 대상 판과 내용이 다릅니다.')
  }
  if(!directRestore&&['restore','undo'].includes(action)&&page.kind==='규정'&&!confirmed)throw Error('현행 효력을 확인하세요.')
  if(action==='delete'){
   const model=await article(id)
   if(state.children.get(id)?.size||model.records.length||model.projects.length||model.doc.projectParents?.length||
      (await connections(id)).length||!page.parent){
    throw Error('다른 문서 또는 자료가 연결되어 있습니다. 연결을 먼저 해제하세요.')
   }
  }
  let placement=state.latest.get(id)?.placement
  if(!before||page.parent!==before.page.parent){
   placement=state.byKey.get(page.parent)
   const parent=state.rows.get(placement)
   if(!parent||parent[2]===id||page.parent.startsWith('kind:')&&page.kind==='사업'){
    throw Error('같은 구분의 상위 노드를 선택하세요.')
   }
   let top=parent
   while(top[1]!==null)top=state.rows.get(top[1])
   if(state.titles.get(top[2])[1]!==localTreeKind(page.kind))throw Error('같은 구분의 상위 노드를 선택하세요.')
  }
  const revision=base.offlineMaxRevision+records.revisions.length+1
  const entry={id,revision,previous:starting,action,summary:summary.trim(),
   ...(directRestore?{author:null,restoreConfirmed:true}:directPublish?{author:null,directPublish:true}:{author:employee,consent:true}),
   page,token,target,placement,stamp:new Date().toISOString()}
  for(const field of ['previous','target']){
   const linked=state.byRevision.get(entry[field])
   if(!linked)continue
   entry[field]=linked.localNumber
   if(linked.journalId!==records.id)entry[field+'Journal']=linked.journalId
  }
  const last=state.history.at(-1)
  if(last&&entry.stamp<=last.stamp){
   if(Date.parse(last.stamp)-Date.now()>1000)throw Error('미래 시각의 편집내역이 있습니다. PC 시각과 편집내역의 적용 시각을 확인하세요.')
   entry.stamp=new Date(Date.parse(last.stamp)+1).toISOString()
  }
  await journal.commit(entry)
  try{removeOfflineDraft(records,input.slot)}catch{}
  return {revision:state.latest.get(id).revision}
 }
 async function history(params){
  const doc=params.get('doc'),author=params.get('author')
  const end=Number(params.get('before')||Infinity)
  const rows=state.history.filter(item=>!item.disabled&&item.revision<end&&(!doc||item.id===doc)&&(!author||item.author===author))
  const items=[]
  for(const entry of rows.slice(-51).reverse()){
   const prior=state.byRevision.get(entry.previous)
   const previous=prior?.action==='delete'?null:prior?.page||(entry.previous?(await source(entry.id)).offlinePage:null)
   items.push({...localRevisionRecord(entry,previous),journalName:entry.journalName,current:state.latest.get(entry.id).revision,
    deleted:state.latest.get(entry.id).action==='delete'})
  }
  if(doc&&items.length<51&&baseIds.has(doc)&&!author){
   const original=basePage(await source(doc),doc)
   if(original.revision<end)items.push({id:doc,revision:original.revision,title:original.page.title,kind:original.page.kind,
    release:base.release.id,current:state.latest.get(doc)?.revision||original.revision,
    deleted:state.latest.get(doc)?.action==='delete'})
  }
  return {items}
 }
 async function editorRequest(path,input){
  const record=journal.data()
  const url=new URL(path,'https://offline.invalid/')
  const [resource,escaped,operation]=url.pathname.slice(1).split('/')
  const id=decodeURIComponent(escaped||'')
  if(resource==='session')return {user:record?'오프라인 편집':'',authenticated:false,drafts:offlineDrafts(record)}
  if(resource==='revisions')return version(id,Number(url.searchParams.get('rev')||0))
  if(resource==='connections')return connections(id)
  if(resource==='history')return history(url.searchParams)
  if(!record)throw Error('메인 편집내역을 먼저 선택하세요.')
  if(resource==='drafts'){
   const draft=offlineDrafts(record).find(item=>item.slot===id)
   if(!draft)throw Error('임시 저장 문서를 찾을 수 없습니다.')
   const payload={...draft.payload}
   if(payload.page.localRelations!==true)payload.page=localPage(payload.page,await source(draft.id))
   for(const field of ['base','target']){
    if(!(payload[field]>base.offlineMaxRevision))continue
    const key=payload[field+'Key']??revisionKey(record.id,payload[field])
    const linked=state.revisionKeys?.get(key)
    if(linked?.id!==draft.id)throw Error('임시 저장의 기준 판이 있는 편집내역을 연결하세요.')
    payload[field]=linked.revision
   }
   return payload
  }
  if(resource==='documents'&&operation==='draft'&&input.discard){
   removeOfflineDraft(record,input.slot)
   return {discarded:true}
  }
  if(resource==='documents'&&operation==='revisions')return publish(id,input)
  throw Error('404')
 }
 function catalog(){
  return {files:journal.catalog(),history:state.history,latest:state.latest,hasOriginal:id=>baseIds.has(id)}
 }
 return {article,editorRequest,catalog,original:async id=>basePage(await source(id),id),manage:journal.manage,canShowHistory:journal.canShowHistory,permitWrite:journal.permitWrite,
  mountJournal:journal.mount,
  restoreWorkspace:journal.restoreWorkspace}
}
