// Offline projection of the schema-6 preview. Preserve tie order and Korean collation.
// Input is validated JSON, never executable release JavaScript.
import fs from 'node:fs'
const commonData=JSON.parse(fs.readFileSync(0,'utf8'))
const kinds=[['업무'],['조직'],['사업'],['규정'],['자료']]
const {release,documents,sources,links,references,recordLinks=[],caseRedirects={}}=commonData
// 기존 사건별 문서 주소와 본문 링크는 해당 사건을 다루는 쟁점으로 연다.
const resolveDocumentId=id=>Object.hasOwn(caseRedirects,id)?caseRedirects[id]:id
const projectChildren=new Map(),recordIndex=new Map(),relationIndex=new Map()
function appendEntry(map,key,value){
 if(!map.has(key))map.set(key,[])
 map.get(key).push(value)
}
for(const [id,doc] of Object.entries(documents)){
 for(const [parent,ref] of doc.projectParents||[])appendEntry(projectChildren,parent,[id,ref])
}
for(const [record,target,kind,ref] of recordLinks){
 appendEntry(recordIndex,record,[target,kind,ref])
 appendEntry(recordIndex,target,[record,kind,ref])
}
for(const pair of references){
 appendEntry(relationIndex,pair[0],pair[1])
 appendEntry(relationIndex,pair[1],pair[0])
}

const kindOrder=[1,0,2,3,4] // 조직, 업무, 사업, 규정, 자료
const byKind=(a,b)=>kindOrder.indexOf(nodes[a][0])-kindOrder.indexOf(nodes[b][0])
const relatedKindOrder=[1,2,0,3,4] // 조직, 사업, 업무, 규정, 자료
const relatedRank=id=>nodes[id]?relatedKindOrder.indexOf(nodes[id][0]):relatedKindOrder.length

const kindByName=new Map(kinds.map(([name],index)=>[name,index]))
for(const kind of ['용어','외부기관','기타'])kindByName.set(kind,4)
const nodes=Object.create(null)
const areas=Object.create(null)
const categoryRoots=new Map()
for(const [id,doc] of Object.entries(documents)){
 const kind=kindByName.get(doc.type)
 if(kind===undefined)throw Error('Unknown document type '+doc.type)
 nodes[id]=[kind,doc.title,doc.parent]
 if(doc.root)categoryRoots.set(kind,id)
 if(doc.regions)areas[id]=doc.regions
}

const businessZones={
 '수도권':['서울특별시','인천광역시','경기도'],
 '강원권':['강원특별자치도','강원도'],
 '충청권':['대전광역시','세종특별자치시','충청북도','충청남도'],
 '호남권':['전남광주통합특별시','광주특별시','광주광역시','전북특별자치도','전라북도','전라남도'],
 '영남권':['부산광역시','대구광역시','울산광역시','경상북도','경상남도'],
 '제주권':['제주특별자치도','제주도']
}
const zoneByProvince=new Map(Object.entries(businessZones).flatMap(([zone,provinces])=>provinces.map(province=>[province,zone])))
const zoneOf=route=>zoneByProvince.get(route.split('/')[0])
const ids=Object.keys(nodes).sort(byKind)
const childrenByParent=new Map()
const topLevelByKind=new Map()
for(const id of ids){
 const [kind,,parent]=nodes[id]
 if(parent){
  if(!childrenByParent.has(parent))childrenByParent.set(parent,[])
  childrenByParent.get(parent).push(id)
 }else if(!documents[id].group&&!documents[id].root){
  if(!topLevelByKind.has(kind))topLevelByKind.set(kind,[])
  topLevelByKind.get(kind).push(id)
 }
}
const rootFolders=new Map()
for(const [id,{group:label}] of Object.entries(documents)){
 if(!label)continue
 const kind=nodes[id][0]
 if(!rootFolders.has(kind))rootFolders.set(kind,new Map())
 let folders=rootFolders.get(kind)
 let path='folder:'+kind+':'
 let folder
 for(const name of label.split('/')){
  const key=path+name
  if(!folders.has(name))folders.set(name,{key,name,k:kind,folder:true,ids:[],folders:new Map()})
  folder=folders.get(name)
  folders=folder.folders
  path=key+'/'
 }
 folder.ids.push(id)
}
const wikiIds=ids

const title=id=>documents[id].title
const type=id=>documents[id].type
const areaPaths=id=>areas[id]||[]
const content=id=>documents[id]

const strongSpan=/(?<![\\*])\*\*(?![\s*])((?:\\.|\*(?!\*)|[^\\*])+?)(?<![\s\\*])\*\*(?!\*)/g
const renderStrong=html=>html.replace(strongSpan,'<strong>$1</strong>').replace(/\\\*/g,'*')
const plainMarkdown=text=>text.replace(strongSpan,'$1').replace(/\\\*/g,'*')
const rowStep=132,nodeHeight=54,minNodeWidth=88,siblingGap=16
const rootKey=k=>'kind:'+k
const nodeKey=(id,place)=>documents[id]?.root?rootKey(nodes[id][0]):place?id+'@'+place:id
const clamp=(v,min,max)=>Math.max(min,Math.min(v,max))
const regionIndex=new Map()
const documentsByRegion=new Map()
for(const [id,routes] of Object.entries(areas)){
 for(const path of routes){
  if(!documentsByRegion.has(path))documentsByRegion.set(path,[])
  documentsByRegion.get(path).push(id)
  let parent=''
  for(const region of path.split('/')){
   if(!regionIndex.has(parent))regionIndex.set(parent,new Set())
   regionIndex.get(parent).add(region)
   parent=parent?parent+'/'+region:region
  }
 }
}
function regionChildren(parent=''){
 const names=[...(regionIndex.get(parent)||[])]
 if(parent)names.sort((a,b)=>a.localeCompare(b,'ko'))
 return names.map(name=>({name,key:parent?parent+'/'+name:name,k:2}))
  .concat((documentsByRegion.get(parent)||[]).map(id=>docNode(id,parent)))
}
function docNode(id,place=''){
 return {key:nodeKey(id,place),id,place,k:nodes[id][0],name:documents[id].treeTitle||title(id)}
}
function localChildren(node){
 const items=projectChildren.get(node.id)||[]
 return items.filter(([child])=>{
  const subset=documents[child].projectRegions
  return !subset||subset.includes(node.region)
 })
}
function childNodes(n){
 if(n.k===2){
  if(n.root)return Object.keys(businessZones).map(name=>({key:'zone:'+name,name,k:2,zone:name}))
  if(n.id)return localChildren(n).map(([id])=>{
   // 같은 과업이 같은 시의 여러 블록에 있을 때도 경로를 구별한다.
   const place=n.key
   ;(areas[id]??=[]).push(place)
   return docNode(id,place)
  })
  if(n.zone)return regionChildren().filter(province=>zoneOf(province.key)===n.zone)
  return regionChildren(n.key)
 }
 if(n.folder)return [...n.folders.values(),...n.ids.map(id=>docNode(id))]
 if(!n.root)return (childrenByParent.get(n.id)||[]).map(id=>docNode(id))
 const folders=[...(rootFolders.get(n.k)?.values()||[])]
 const ungrouped=topLevelByKind.get(n.k)||[]
 return [...folders,...ungrouped.map(id=>docNode(id))]
}
// 문서가 있는 자손의 수와 자식의 순서는 가지의 펼침 상태와 무관하다.
const treeByKey=new Map()
function indexBranch(node,parent){
 node.parent=parent
 if(node.k===2&&node.id&&!node.root)node.region=parent.region??node.place.slice(0,node.place.lastIndexOf('/'))
 node.w=clamp(22+node.name.length*14,minNodeWidth,196)
 treeByKey.set(node.key,node)
 node.children=childNodes(node).map(child=>indexBranch(child,node)).sort((a,b)=>b.documentCount-a.documentCount)
 node.documentCount=node.children.reduce((total,child)=>total+(child.id?1:0)+child.documentCount,0)
 return node
}
const treeRoots=kindOrder.map(k=>indexBranch({
 key:rootKey(k),name:kinds[k][0],k,root:true,id:categoryRoots.get(k),place:''
}))
function treePath(key){
 const path=[]
 for(let node=treeByKey.get(key);node;node=node.parent)path.push(node)
 return path.reverse()
}
function documentPaths(id){
 const places=areas[id]||['']
 return places.map(place=>treePath(nodeKey(id,place)))
}
const pathSeparator=' > '
const pathSeparatorHtml=' &gt; '
const docPath=id=>documentPaths(id).map(path=>path.map(node=>node.name).join(pathSeparator)).join(' · ')
const sectionBlocks=section=>section.blocks??section.paragraphs
const normalize=s=>s.toLowerCase().replace(/\s+/g,'')
const normalizeCaseAlias=s=>normalize(s).replace(/[-‐‑‒–—−－]/g,'')
function searchableBlock(block){
 if(block.kind==='list')return block.items.map(item=>item.text)
 if(block.kind==='mermaid'){
  return [...block.text.matchAll(/^[\t ]*acc(?:Title|Descr):[\t ]*(.+)$/gm)].map(match=>match[1])
 }
 return [block.text]
}
const searchNeighbors=new Map()
for(const [a,b] of [...links,...references,...recordLinks]){
 if(!searchNeighbors.has(a))searchNeighbors.set(a,new Set())
 if(!searchNeighbors.has(b))searchNeighbors.set(b,new Set())
 searchNeighbors.get(a).add(title(b))
 searchNeighbors.get(b).add(title(a))
}
const index=wikiIds.map(id=>{
 const doc=content(id)
 const body=[doc.intro,...doc.sections.flatMap(s=>[s.title,...sectionBlocks(s).flatMap(searchableBlock)])]
 const names=[title(id),...(doc.aliases||[])].map(normalize)
 const caseAliases=doc.case_aliases?.map(normalizeCaseAlias).join('\0')||''
 const neighbors=Array.from(searchNeighbors.get(id)||[]).join(' ')
 const context=[[type(id),docPath(id)].join(' '),body.map(plainMarkdown).join(' '),neighbors]
 const fields=[names.join('\0'),caseAliases,...context.map(normalize)]
 return {id,names,fields}
})
const emit=(...row)=>process.stdout.write(JSON.stringify(row)+'\n')
function walk(siblings){
 siblings.forEach((n,i)=>{
  const {parent,children,ids,folders,...node}=n
  emit('path',n.key,parent?.key??null,n.id??null,i,{...node,childCount:children.length})
  walk(children)
 })
}
walk(treeRoots)
const incident=new Map()
for(const edge of links)for(const key of edge.slice(0,2))appendEntry(incident,key,edge)
function model(id){
 const doc=documents[id], units=doc.type==='조직'?childrenByParent.get(id)||[]:[]
 const edges=[...new Set([id,...units].flatMap(k=>incident.get(k)||[]))]
 const records=recordIndex.get(id)||[], refs=relationIndex.get(id)||[], projects=projectChildren.get(id)||[]
 const needed=new Set([...units,...refs,...edges.flatMap(e=>e.slice(0,2))])
 const notes=new Set(edges.map(e=>e[4]))
 for(const [k,,note] of records){needed.add(k);notes.add(note)}
 for(const [k,note] of [...projects,...(doc.projectParents||[])]){needed.add(k);notes.add(note)}
 const redirects={}
 function collect(obj){
  if(!obj || typeof obj!=='object')return
  for(const [key,v] of Object.entries(obj)){
   if(key==='ref'||key==='note')for(const n of [v].flat())notes.add(n)
   else if(key==='target'){
    const t=resolveDocumentId(v)
    if(t!==v)redirects[v]=t
    needed.add(t)
   }else collect(v)
  }
 }
 collect(doc)
 const paths=documentPaths(id).map(p=>p.map(n=>n.key))
 if(!paths.length||paths.some(p=>!p.length))throw Error(id+" missing tree path")
 const details={}
 for(const k of needed){
  const {type,title,projectRole,projectRegions,aliases,root}=documents[k]
  details[k]={type,title,projectRole,projectRegions,root,code:aliases?.[0]}
 }
 const labels={}
 for(const e of incident.get(id)||[]){
  const other=e[0]===id?e[1]:e[0]
  labels[other]=docPath(other)
 }
 for(const key of notes)if(!sources[key])throw Error(id+' missing note '+key)
 return {id,doc,details,paths,labels,redirects,units,records,refs,projects,edges,notes:[...notes]}
}
for(const [i,{id,fields}] of index.entries()){
 const hierarchy=documentPaths(id).map(path=>path.slice(1,-1).map(n=>n.name).join(pathSeparator)).filter(Boolean).join(' · ')
 if(fields.some(s=>s.includes('\x1f')))throw Error('field delimiter')
 emit('doc',i+1,id,fields,{id,type:type(id),title:title(id),hierarchy},model(id))
}
