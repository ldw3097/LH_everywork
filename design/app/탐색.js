// 자료 배포본의 스키마 버전이다. 자료 버전과는 별도로 관리한다.
const supportedSchemaVersions=[1,2,3,4,5,6]
const commonData=globalThis.LH_COMMON_DATA
if(!supportedSchemaVersions.includes(commonData?.release?.schemaVersion)||
   !/^\d{4}-\d{2}-\d{2}$/.test(commonData.release.asOf)||
   !Object.keys(commonData.documents||{}).length){
 document.querySelector('#reader-panel').hidden=false
 document.querySelector('#load-error').hidden=false
 document.querySelector('#query').disabled=true
 document.querySelector('#home').disabled=true
 document.querySelector('#explore').disabled=true
 document.querySelector('#wiki').disabled=true
 throw new Error('공통 배포본 파일이 없거나 지원하는 자료 형식이 아니다.')
}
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

const kinds=[
 ['업무','#08795C','#e5f6ef'],
 ['조직',getComputedStyle(document.documentElement).getPropertyValue('--lh-blue').trim(),'#e8f0fe'],
 ['사업','#AE500B','#fff0dc'],
 ['규정','#7342AD','#f2eafd'],
]
// 유형 ID는 그대로 두고 모든 화면에서 동일한 표시 순서를 사용한다.
const kindOrder=[1,0,2,3]
if(release.schemaVersion>=6){
 kinds.push(['자료','#55585e','#eeeeef'])
 kindOrder.push(4)
}
const byKind=(a,b)=>kindOrder.indexOf(nodes[a][0])-kindOrder.indexOf(nodes[b][0])
const relatedKindOrder=[1,2,0,3,4] // 조직, 사업, 업무, 규정, 자료
const relatedRank=id=>nodes[id]?relatedKindOrder.indexOf(nodes[id][0]):relatedKindOrder.length

const kindByName=new Map(kinds.map(([name],index)=>[name,index]))
if(release.schemaVersion>=6)for(const kind of ['용어','외부기관','기타'])kindByName.set(kind,4)
const nodes=Object.create(null)
const pages=Object.create(null)
const areas=Object.create(null)
const categoryRoots=new Map()
for(const [id,doc] of Object.entries(documents)){
 const kind=kindByName.get(doc.type)
 if(kind===undefined){
  pages[id]=doc
 }else{
  nodes[id]=[kind,doc.title,doc.parent]
  if(doc.root)categoryRoots.set(kind,id)
  if(doc.regions)areas[id]=doc.regions
 }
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
const color=k=>'style="--c:'+kinds[k][1]+';--bg:'+kinds[k][2]+'"'
const documentColor=id=>nodes[id]?' '+color(nodes[id][0]):''

const get=selector=>document.querySelector(selector)
const reader=get('#reader'),article=get('article'),nav=get('#branches')
const readerPanel=get('#reader-panel'),readerToggle=get('#reader-toggle')
const readerToolbar=get('#reader-toolbar')
const search=get('#search'),query=get('#query'),options=get('#options'),toc=get('#toc')
const tocToggle=get('#toc-toggle')
const wikiHistory=get('#wiki-history'),wikiBack=get('#wiki-back'),wikiForward=get('#wiki-forward')
const treeHistory=get('#tree-history'),treeBack=get('#tree-back'),treeForward=get('#tree-forward')
const wikiIds=[...ids,...Object.keys(pages)]

const title=id=>documents[id].title
const type=id=>documents[id].type
const areaPaths=id=>areas[id]||[]
const content=id=>documents[id]

let active=null
let mode='tree',route='',open=new Set()
let selectedTreeKey=null
const backHistory=[],forwardHistory=[]
let readerState='waiting'
const esc=x=>String(x).replaceAll('&','&amp;').replaceAll('"','&quot;').replaceAll('<','&lt;').replaceAll('>','&gt;')
const strongSpan=/(?<![\\*])\*\*(?![\s*])((?:\\.|\*(?!\*)|[^\\*])+?)(?<![\s\\*])\*\*(?!\*)/g
const renderStrong=html=>html.replace(strongSpan,'<strong>$1</strong>').replace(/\\\*/g,'*')
const plainMarkdown=text=>text.replace(strongSpan,'$1').replace(/\\\*/g,'*')
const viewport=get('#viewport'),scene=get('#scene'),wires=get('#wires')
const overflowList=get('#tree-overflow')
const zoomOut=get('#zoom-out'),zoomIn=get('#zoom-in')
const minZoom=.1,maxZoom=2,buttonZoomFactor=1.35
const rowStep=132,nodeHeight=54,minNodeWidth=88,siblingGap=16
const rootKey=k=>'kind:'+k
const nodeKey=(id,place)=>documents[id]?.root?rootKey(nodes[id][0]):place?id+'@'+place:id
const clamp=(v,min,max)=>Math.max(min,Math.min(v,max))
let camera={x:0,y:0,z:1,auto:true},bounds,visible=new Map()
let layoutWidth=0,overflowButton=null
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
const compareTreeNames=new Intl.Collator('ko').compare
function compareSiblings(a,b){
 return b.documentCount-a.documentCount||a.name.length-b.name.length||compareTreeNames(a.name,b.name)
}
function indexBranch(node,parent){
 node.parent=parent
 if(node.k===2&&node.id&&!node.root)node.region=parent.region??node.place.slice(0,node.place.lastIndexOf('/'))
 node.w=clamp(22+node.name.length*14,minNodeWidth,196)
 treeByKey.set(node.key,node)
 node.children=childNodes(node).map(child=>indexBranch(child,node)).sort(compareSiblings)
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
 if(pages[id])return []
 const places=areas[id]||['']
 return places.map(place=>treePath(nodeKey(id,place)))
}
const pathSeparator=' > '
const pathSeparatorHtml=' &gt; '
const wikiPath=id=>['위키',type(id)].join(pathSeparator)
const docPath=id=>documentPaths(id).map(path=>path.map(node=>node.name).join(pathSeparator)).join(' · ')
function displayedChildren(node,budget,limit,selectedChildren){
 if(!open.has(node.key)||!node.children.length)return []
 const kids=node.children
 const totalWidth=kids.reduce((width,child)=>width+child.w+siblingGap,-siblingGap)
 if(kids.length<=limit&&totalWidth<=budget)return kids

 const chosen=new Set()
 const preferred=selectedChildren.get(node.key)
 const priority=[preferred,...kids.filter(child=>open.has(child.key)),...kids]
 let remainingWidth=budget-minNodeWidth
 for(const child of priority){
  if(!child||chosen.has(child))continue
  const width=child.w+siblingGap
  if(chosen.size&&(chosen.size>=limit||width>remainingWidth))break
  chosen.add(child)
  remainingWidth-=width
 }
 const shown=kids.filter(child=>chosen.has(child))
 const hidden=kids.filter(child=>!chosen.has(child))
 if(hidden.length)shown.push({key:'overflow:'+node.key,w:minNodeWidth,parent:node,hiddenChildren:hidden})
 return shown
}
// 깊이별로 가지의 좌우 끝을 구해 인접한 두 가지가 겹치지 않을 만큼만 띄운다.
function arrange(siblings,budget,limit,selectedChildren){
 const edges=[]
 for(const n of siblings){
  n.kids=n.hiddenChildren?[]:displayedChildren(n,budget,limit,selectedChildren)
  const outline=[[-n.w/2,n.w/2],...arrange(n.kids,budget,limit,selectedChildren)]
  n.dx=0
  outline.forEach(([left],d)=>{
   if(edges[d])n.dx=Math.max(n.dx,edges[d][1]+(n.root?32:siblingGap)-left)
  })
  outline.forEach(([left,right],d)=>{
   if(!edges[d])edges[d]=[left+n.dx,right+n.dx]
   else edges[d][1]=right+n.dx
  })
 }
 const center=siblings.length?siblings.at(-1).dx/2:0
 for(const n of siblings)n.dx-=center
 return edges.map(([l,r])=>[l-center,r-center])
}
function drawTree(target,{restore=false,showFirstChild=false,centerTarget=false,focus=null}={}){
 if(mode!=='tree')return
 closeTreeOverflow()
 layoutWidth=viewport.clientWidth
 // 확대·축소와 관계없이 기본 읽기 배율을 기준으로 한 줄의 너비를 정한다.
 const budget=(layoutWidth-36)/.78,limit=layoutWidth<=680?3:6
 const selectedChildren=new Map(treePath(selectedTreeKey).slice(1).map(node=>[node.parent.key,node]))
 const rows=arrange(treeRoots,budget,limit,selectedChildren)
 visible.clear()
 const buttons=[],lines=kinds.map(()=>[]),selectedLines=kinds.map(()=>[])
 function place(n,x,y){
  n.x=x+n.dx
  n.y=y
  visible.set(n.key,n)
  const pos='left:'+(n.x-n.w/2)+'px;top:'+y+'px;width:'+n.w+'px'
  if(n.hiddenChildren){
   const text='외 '+n.hiddenChildren.length+'개'
   const label=n.parent.name+' '+text+' 하위 노드 보기'
   buttons.push('<div class="node-box" style="'+pos+'"><button type="button" class="overflow-node" data-overflow="'+esc(n.key)+
    '" aria-controls="tree-overflow" aria-expanded="false" aria-label="'+esc(label)+'">'+text+'</button></div>')
   return false
  }
  // 폴더에는 문서 ID가 없고 한 사업이 여러 경로에 있을 수 있다.
  const selected=n.key===selectedTreeKey
  const hasChildren=n.children.length>0
  const attr=n.root?'data-kind="'+n.k+'"':n.id?'data-id="'+n.id+'" data-route="'+esc(n.place)+'"':'data-region="'+esc(n.key)+'"'
  const current=' aria-current="'+selected+'"'
  const action=hasChildren?'aria-expanded="'+!!n.kids.length+'"':''
  const childSummary='하위 문서 '+n.documentCount+'개'
  const text=n.name+(hasChildren?' · '+childSummary+' '+(n.kids.length?'펼쳐짐':'펼치기'):'')
  const classes='tree-node'+(n.root?' root':'')+(n.id||n.root?'':' folder-name')+(selected?' picked':'')
  const label=n.name+' '+childSummary+' '+(n.kids.length?'접기':'펼치기')
  const count=hasChildren?'<button class="branch-count" data-branch="'+esc(n.key)+'" '+action+' aria-label="'+esc(label)+'">'+n.documentCount+'</button>':''
  const empty=n.zone&&!hasChildren?' disabled':''
  buttons.push('<div class="node-box" style="'+pos+';--c:'+kinds[n.k][1]+';--bg:'+kinds[n.k][2]+'">'+
   '<button class="'+classes+'" data-key="'+esc(n.key)+'" '+attr+current+' '+action+empty+' aria-label="'+esc(text)+'" title="'+esc(n.name)+'">'+
   '<span class="tree-node-title">'+esc(n.name)+'</span></button>'+count+'</div>')
  let onPath=selected
  for(const child of n.kids){
   const marked=place(child,n.x,y+rowStep)
   const mid=y+(nodeHeight+rowStep)/2+5
   const d='M'+n.x+' '+(y+nodeHeight)+' V'+mid+' H'+child.x+' V'+child.y
   const layer=marked?selectedLines:lines
   layer[n.k].push(d)
   onPath||=marked
  }
  return onPath
 }
 treeRoots.forEach(n=>place(n,0,0))
 bounds={left:Math.min(...rows.map(r=>r[0])),right:Math.max(...rows.map(r=>r[1])),height:(rows.length-1)*rowStep+nodeHeight+14}
 // 배치 갱신으로 기존 버튼이 사라지기 전에 키보드 위치를 기억한다.
 const previous=nav.contains(document.activeElement)?document.activeElement.dataset:null
 nav.innerHTML=buttons.join('')
 // 같은 색의 연결을 한 경로로 칠해 공유 구간의 투명도가 누적되지 않게 한다.
 const renderLines=(layer,style)=>layer.map((segments,k)=>{
  if(!segments.length)return ''
  return '<path d="'+segments.join(' ')+'" stroke="'+kinds[k][1]+'" class="'+style+'"/>'
 }).join('')
 wires.innerHTML=renderLines(lines,'')+renderLines(selectedLines,'selected')
 if(!restore&&camera.auto)fitTree()
 if(!restore&&target){
  const node=visible.get(target)
  if(node&&centerTarget){
   camera.x=viewport.clientWidth/2-node.x*camera.z
   camera.y=viewport.clientHeight/2-(node.y+nodeHeight/2)*camera.z
  }else{
   bringIntoView(node,showFirstChild)
  }
 }
 applyCamera()
 // 본문 응답이 늦게 와도 이후에 누른 노드에서 포커스를 빼앗지 않는다.
 if(focus&&target)focusTreeNode(target,focus==='branch')
 else if(previous?.key||previous?.branch)focusTreeNode(previous.key??previous.branch,!!previous.branch)
}
function applyCamera(){
 const {x,y,z}=camera
 scene.style.transform='translate('+x+'px,'+y+'px) scale('+z+')'
 zoomOut.disabled=z<=minZoom
 zoomIn.disabled=z>=maxZoom
}
function fitTree(){
 const w=viewport.clientWidth,h=viewport.clientHeight
 if(!bounds||!w||!h)return
 // 좁은 화면에서 가지를 펼치면 읽을 수 있는 배율을 유지하고 선택한 노드로 이동한다.
 const floor=open.size?clamp((w-28)/640,.65,.78):minZoom
 const z=Math.max(floor,Math.min(1,(w-36)/(bounds.right-bounds.left),Math.max(48,h-104)/bounds.height))
 camera={x:(w-(bounds.left+bounds.right)*z)/2,y:Math.max(18,(h-64-bounds.height*z)*(open.size ? .48 : .44)),z,auto:true}
}
// 펼친 가지가 화면보다 넓어도 맨 왼쪽 자식은 보이도록 이동한다.
function bringIntoView(n,showFirstChild=false){
 if(!n)return
 const w=viewport.clientWidth,h=viewport.clientHeight-64,z=camera.z
 let l=n.x-n.w/2,r=n.x+n.w/2,t=n.y,b=n.y+nodeHeight+14
 const first=showFirstChild?n.kids[0]:null
 if(first){
  const left=first.x-first.w/2,right=first.x+first.w/2
  const bothLeft=Math.min(l,left),bothRight=Math.max(r,right)
  if((bothRight-bothLeft)*z<=w-36){
   l=bothLeft
   r=bothRight
  }else{
   l=left
   r=right
  }
  b=first.y+nodeHeight+14
  if((b-t)*z>h-36)t=first.y
 }
 camera.x=clamp(camera.x,18-l*z,w-18-r*z)
 camera.y=clamp(camera.y,18-t*z,h-18-b*z)
}
function reveal(id,expand=false){
 const key=nodeKey(id,route)
 selectedTreeKey=key
 for(const ancestor of treePath(key).slice(0,-1))open.add(ancestor.key)
 const showFirstChild=expand&&!open.has(key)
 if(expand)open.add(key)
 drawTree(key,{showFirstChild,focus:'node'})
}
let restoringTreeFocus=false
function focusTreeNode(key,branchButton=false){
 const attr=branchButton?'data-branch':'data-key'
 restoringTreeFocus=true
 nav.querySelector('['+attr+'="'+CSS.escape(key)+'"]')?.focus({preventScroll:true})
 restoringTreeFocus=false
}
function closeTreeOverflow(restoreFocus=false){
 if(!overflowButton)return
 const trigger=overflowButton
 overflowButton=null
 trigger.setAttribute('aria-expanded','false')
 overflowList.hidden=true
 if(restoreFocus)trigger.focus({preventScroll:true})
}
function toggleTreeOverflow(node,trigger){
 if(trigger===overflowButton){
  closeTreeOverflow(true)
  return
 }
 closeTreeOverflow()
 overflowButton=trigger
 trigger.setAttribute('aria-expanded','true')
 overflowList.setAttribute('aria-label',node.parent.name+'의 다른 하위 노드')
 overflowList.innerHTML=node.hiddenChildren.map(child=>
  '<button type="button" data-overflow-child="'+esc(child.key)+'"'+documentColor(child.id)+
  (child.zone&&!child.children.length?' disabled':'')+
  ' class="'+(child.id?'document-name':'folder-name')+'">'+esc(child.name)+'</button>'
 ).join('')
 overflowList.hidden=false
 overflowList.scrollTop=0

 const frame=viewport.getBoundingClientRect()
 const anchor=trigger.getBoundingClientRect()
 const edge=8,gap=6,width=Math.min(300,frame.width-edge*2)
 const below=frame.bottom-anchor.bottom-edge-gap
 const above=anchor.top-frame.top-edge-gap
 const placeBelow=below>=160||below>=above
 overflowList.style.width=width+'px'
 overflowList.style.maxHeight=Math.min(284,frame.height-edge*2,Math.max(96,below,above))+'px'
 const height=overflowList.offsetHeight
 const left=(anchor.left+anchor.right)/2-frame.left-width/2
 const top=placeBelow?anchor.bottom-frame.top+gap:anchor.top-frame.top-gap-height
 overflowList.style.left=clamp(left,edge,frame.width-width-edge)+'px'
 overflowList.style.top=clamp(top,edge,frame.height-height-edge)+'px'
 overflowList.querySelector('button:enabled')?.focus({preventScroll:true})
}
function selectTreeNode(n,fromOverflow=false){
 if(n.id)navigate(n.id,'tree',n.place,n.children.length>0)
 else{
  selectedTreeKey=n.key
  const showFirstChild=n.children.length>0&&!open.has(n.key)
  if(showFirstChild)open.add(n.key)
  drawTree(n.key,{showFirstChild,focus:'node'})
 }
 if(fromOverflow&&selectedTreeKey===n.key){
  bringIntoView(visible.get(n.key))
  applyCamera()
 }
}
nav.onclick=e=>{
 const btn=e.target.closest('button')
 if(!btn)return
 const {branch,key,overflow}=btn.dataset
 if(overflow){
  toggleTreeOverflow(visible.get(overflow),btn)
  return
 }
 if(branch){
  const showFirstChild=!open.has(branch)
  if(showFirstChild)open.add(branch)
  else{
   open.delete(branch)
   // 접혀서 보이지 않는 선택만 접힌 가지로 옮긴다. 문서 카드는 유지한다.
   if(treePath(selectedTreeKey).some(n=>n.key===branch))selectedTreeKey=branch
  }
  drawTree(branch,{showFirstChild,centerTarget:!showFirstChild,focus:'branch'})
 }else selectTreeNode(visible.get(key))
}
nav.onfocusin=e=>{
 if(restoringTreeFocus||!e.target.matches(':focus-visible'))return
 const {branch,key,overflow}=e.target.dataset
 bringIntoView(visible.get(branch??key??overflow))
 applyCamera()
}
overflowList.onclick=e=>{
 const button=e.target.closest('[data-overflow-child]')
 if(button)selectTreeNode(treeByKey.get(button.dataset.overflowChild),true)
}
overflowList.onkeydown=e=>{
 if(!['ArrowUp','ArrowDown','Home','End'].includes(e.key))return
 const items=[...overflowList.querySelectorAll('button:enabled')]
 const index=items.indexOf(document.activeElement)
 const target=e.key==='Home'?0:e.key==='End'?items.length-1:clamp(index+(e.key==='ArrowDown'?1:-1),0,items.length-1)
 e.preventDefault()
 items[target]?.focus()
}
overflowList.onfocusout=e=>{
 if(e.relatedTarget&&e.relatedTarget!==overflowButton&&!overflowList.contains(e.relatedTarget))closeTreeOverflow()
}
document.addEventListener('pointerdown',e=>{
 if(overflowButton&&!overflowButton.contains(e.target)&&!overflowList.contains(e.target))closeTreeOverflow()
})
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&overflowButton){
  e.preventDefault()
  closeTreeOverflow(true)
 }
})
function zoom(factor,x=viewport.clientWidth/2,y=viewport.clientHeight/2){
 closeTreeOverflow()
 const z=clamp(camera.z*factor,minZoom,maxZoom),ratio=z/camera.z
 camera={x:x+(camera.x-x)*ratio,y:y+(camera.y-y)*ratio,z,auto:false}
 applyCamera()
}
zoomOut.onclick=()=>zoom(1/buttonZoomFactor)
zoomIn.onclick=()=>zoom(buttonZoomFactor)
function resetTree(){
 mode='tree'
 open.clear()
 backHistory.length=0
 forwardHistory.length=0
 active=null
 selectedTreeKey=null
 route=''
 drag=null
 viewport.classList.remove('dragging')
 hideOptions()
 query.value=''
 options.replaceChildren()
 reader.scrollTop=0
 readerState='waiting'
 camera={x:0,y:0,z:1,auto:true}
 toolbar()
 drawTree()
 renderArticle(active)
 drawToc()
}
viewport.addEventListener('wheel',e=>{
 if(e.ctrlKey||e.metaKey)return
 e.preventDefault()
 const rect=viewport.getBoundingClientRect()
 zoom(Math.exp(-clamp(e.deltaY,-120,120)*.0018),e.clientX-rect.left,e.clientY-rect.top)
},{passive:false})
let drag=null
viewport.onpointerdown=e=>{
 if(e.button!==0||!e.isPrimary||e.target.closest('button'))return
 viewport.setPointerCapture(e.pointerId)
 drag={x:e.clientX-camera.x,y:e.clientY-camera.y}
 viewport.classList.add('dragging')
}
viewport.onpointermove=e=>{
 if(!drag||!e.isPrimary)return
 camera.x=e.clientX-drag.x
 camera.y=e.clientY-drag.y
 camera.auto=false
 applyCamera()
}
viewport.onlostpointercapture=()=>{drag=null;viewport.classList.remove('dragging')}
let lastSize=''
new ResizeObserver(()=>{
 if(mode!=='tree'||!viewport.clientWidth)return
 const size=viewport.clientWidth+'x'+viewport.clientHeight
 if(lastSize===size)return
 lastSize=size
 if(viewport.clientWidth!==layoutWidth){
  drawTree(selectedTreeKey)
  return
 }
 closeTreeOverflow()
 if(camera.auto)fitTree()
 bringIntoView(visible.get(selectedTreeKey))
 applyCamera()
}).observe(viewport)
function citations(){
 const numbers=new Map()
 function cite(keys){
  return [keys].flat().map(key=>{
   if(!numbers.has(key))numbers.set(key,numbers.size+1)
   const n=numbers.get(key)
   return '<a class="cite" data-cite="'+esc(key)+'" href="#fn-'+n+'" title="'+esc(plainMarkdown(sources[key].text))+'" aria-label="각주 '+n+'로 이동">['+n+']</a>'
  }).join('')
 }
 function footnotes(){
  if(!numbers.size)return ''
  return '<section class="footnotes"><h2 id="notes">각주</h2>'+[...numbers].map(([key,n])=>{
   const note=sources[key]
   return '<div class="footnote" tabindex="-1" id="fn-'+n+'" data-note="'+esc(key)+'"><b>['+n+']</b><span><em>'+(note.type==='source'?'출처':'설명')+'</em>'+renderStrong(esc(note.text))+'</span></div>'
  }).join('')+'</section>'
 }
 return {cite,footnotes}
}

function connections(id,cite,ancestors){
 const target=([a,b])=>a===id?b:a
 const edges=links.filter(edge=>(edge[0]===id||edge[1]===id)&&!ancestors.has(target(edge)))
  .sort((x,y)=>relatedRank(target(x))-relatedRank(target(y)))
 if(!edges.length)return ''
 const rows=edges.map(edge=>{
  const [a,,forward,reverse,source]=edge
  const other=target(edge),[kind,name]=nodes[other]
  const link='<button class="token" '+color(kind)+' data-id="'+other+'" title="'+esc(docPath(other))+'">'+esc(name)+'</button>'
  return '<li><span>'+link+esc(a===id?forward:reverse)+'</span>'+cite(source)+'</li>'
 })
 return '<section class="connections"><ul id="doc-links" aria-label="문서 간 관계">'+rows.join('')+'</ul>'+
  '<button hidden class="fold" aria-controls="doc-links" aria-expanded="false">펼치기</button></section>'
}
function fitConnections(article){
 const box=article.querySelector('.connections')
 if(!box||!box.offsetWidth)return
 const button=box.querySelector('.fold'),rows=box.querySelectorAll('li')
 const expanded=button.getAttribute('aria-expanded')==='true'
 const limit=5, maxHeight=150
 // 줄바꿈을 포함해 앞 다섯 항목을 측정한다. 첫 항목은 항상 온전히 표시한다.
 for(let i=0;i<Math.min(limit,rows.length);i++)rows[i].hidden=false
 let count=0,height=0
 for(const row of rows){
  if(count===limit)break
  height+=row.getBoundingClientRect().height
  if(count&&height>maxHeight)break
  count++
 }
 const extra=rows.length-count
 rows.forEach((row,i)=>row.hidden=!expanded&&i>=count)
 button.hidden=!extra
 button.textContent=expanded?'접기':'펼치기 ('+extra+'개 더)'
}
function configureConnections(article,expanded=false){
 const button=article.querySelector('.fold')
 if(!button)return
 button.setAttribute('aria-expanded',String(expanded))
 button.onclick=()=>{
  button.setAttribute('aria-expanded',String(button.getAttribute('aria-expanded')!=='true'))
  fitConnections(article)
 }
 fitConnections(article)
}
const listExpanded=article=>article.querySelector('.fold')?.getAttribute('aria-expanded')==='true'

const layoutObserver=new ResizeObserver(()=>fitConnections(article))
layoutObserver.observe(article)
function citedText({text,inline,ref,note},cite){
 const prose=inline?inline.map(part=>{
  if(typeof part==='string')return esc(part)
  // 링크 안의 별표가 링크 밖의 강조 구분자와 짝을 이루지 않게 한다.
  const label=renderStrong(esc(part.label)).replaceAll('*','&#42;'),target=resolveDocumentId(part.target)
  if(!Object.hasOwn(documents,target))return label
  return '<a class="article-link" href="?doc='+encodeURIComponent(target)+'" data-document="'+esc(target)+'">'+label+'</a>'
 }).join(''):esc(text)
 return renderStrong(prose)+(ref?cite(ref):'')+(note?cite(note):'')
}
const sectionBlocks=section=>section.blocks??section.paragraphs
function renderBlock(block,cite,sectionTitle){
 if(block.kind==='list'){
  const rows=[]
  for(const item of block.items){
   if(item.nested&&rows.length)rows[rows.length-1].children.push(citedText(item,cite))
   else rows.push({text:citedText(item,cite),children:[]})
  }
  return '<ul class="article-list">'+rows.map(({text,children})=>
   '<li>'+text+(children.length?'<ul><li>'+children.join('</li><li>')+'</li></ul>':'')+'</li>'
  ).join('')+'</ul>'
 }
 if(block.kind==='mermaid'){
  return '<div class="article-diagram" role="group" tabindex="0" aria-label="'+esc(sectionTitle)+' 차트" data-mermaid="'+esc(block.text)+'"></div>'
 }
 return '<p>'+citedText(block,cite)+'</p>'
}

let mermaidLoader
let diagramSerial=0
function loadMermaid(){
 if(!mermaidLoader){
  mermaidLoader=new Promise((resolve,reject)=>{
   const script=document.createElement('script')
   script.src='./app/vendor/mermaid-tiny/mermaid.tiny.js'
   script.onload=resolve
   script.onerror=()=>reject(new Error('Mermaid 렌더러 파일을 읽을 수 없다.'))
   document.head.append(script)
  }).then(()=>{
   const renderer=globalThis.mermaid
   if(!renderer)throw new Error('Mermaid 렌더러를 열 수 없다.')
   renderer.initialize({
    startOnLoad:false,securityLevel:'strict',suppressErrorRendering:true,htmlLabels:false,
    fontFamily:'Malgun Gothic, Apple SD Gothic Neo, sans-serif',
    theme:'base',
    themeVariables:{primaryColor:'#edf4fb',primaryBorderColor:'#a4bfd7',primaryTextColor:'#173c60',lineColor:'#71879d'},
    flowchart:{useMaxWidth:false,nodeSpacing:24,rankSpacing:36,curve:'linear'}
   })
   return renderer
  })
 }
 return mermaidLoader
}
async function renderDiagrams(){
 if(readerPanel.hidden)return
 const pending=article.querySelectorAll('.article-diagram[data-mermaid]:not([aria-busy])')
 for(const figure of pending){
  if(!figure.isConnected||readerPanel.hidden)break
  if(figure.hasAttribute('aria-busy')||!figure.hasAttribute('data-mermaid'))continue
  figure.setAttribute('aria-busy','true')
  try{
   const renderer=await loadMermaid()
   if(!figure.isConnected||readerPanel.hidden)continue
   const {svg}=await renderer.render('lh-diagram-'+(++diagramSerial),figure.dataset.mermaid)
   if(figure.isConnected){
    figure.innerHTML=svg
    const graphic=figure.querySelector('svg')
    const width=graphic?.viewBox.baseVal.width
    if(width){
     graphic.style.removeProperty('max-width')
     graphic.style.setProperty('--diagram-width',width+'px')
    }
   }
   delete figure.dataset.mermaid
  }catch{
   if(figure.isConnected){
    figure.classList.add('diagram-error')
    figure.textContent='차트를 표시할 수 없습니다.'
   }
   delete figure.dataset.mermaid
  }finally{
   figure.removeAttribute('aria-busy')
  }
 }
}
// 하위 팀의 분장은 상위 조직의 직접 관계와 분리해 원래 관계에서 읽는다.
function unitDuties(id){
 const units=childrenByParent.get(id)
 if(!units?.length)return ''
 const groups=new Map(units.map(unit=>[unit,new Set()]))
 for(const [a,b] of links){
  const unit=groups.has(a)?a:b,other=unit===a?b:a
  if(groups.has(unit)&&['사업','업무'].includes(type(other)))groups.get(unit).add(other)
 }
 const buttons=[]
 for(const [unit,targets] of groups){
  if(!targets.size)continue
  const items=[...targets].sort((a,b)=>relatedRank(a)-relatedRank(b))
  const row=target=>'<button class="document-name" data-related="'+esc(target)+'"'+documentColor(target)+'>'+esc(title(target))+'</button>'
  buttons.push('<details><summary>'+esc(title(unit))+' <small>'+items.length+'</small></summary>'+
   '<div>'+row(unit)+'</div><ul>'+items.map(x=>'<li>'+row(x)+'</li>').join('')+'</ul></details>')
 }
 return buttons.length?'<section class="unit-duties"><h2 id="unit-duties">하위 조직별 사업과 업무</h2>'+buttons.join('')+'</section>':''
}
// A registered office is a field on the complex record, not an assignment to a project.
// Show only the current page. Each record carries the detailed CSV citations.
function officeRegister(records){
 const units=records.filter(([,kind])=>kind==='등록본부')
 if(!units.length)return ''
 return '<section class="office-register"><h2 id="records">등록 단지</h2>'+
  '<div class="unit-controls"><input type="search" placeholder="단지명 또는 단지코드" aria-label="등록 단지 검색">'+
  '<output aria-live="polite"></output></div><ul class="project-list"></ul>'+
  '<div class="unit-pager"><button type="button">이전</button><span></span><button type="button">다음</button></div></section>'
}
function attachRegister(article,records){
 const section=article.querySelector('.office-register')
 if(!section)return
 const input=section.querySelector('input'),list=section.querySelector('ul')
 const pager=section.querySelector('.unit-pager'),[prev,next]=pager.querySelectorAll('button')
 const rows=records.filter(([,kind])=>kind==='등록본부').map(([id])=>{
  const code=documents[id].aliases?.[0]||''
  return {id,code,name:title(id),key:normalize(title(id)+' '+code)}
 }).sort((a,b)=>a.name.localeCompare(b.name,'ko'))
 const size=10
 let page=0
 function draw(){
  const term=normalize(input.value)
  const matches=term?rows.filter(row=>row.key.includes(term)):rows
  const pages=Math.ceil(matches.length/size)
  section.querySelector('output').textContent=matches.length.toLocaleString('ko-KR')+'건'
  list.innerHTML=matches.slice(page*size,(page+1)*size).map(({id,code,name})=>
   '<li><button type="button" class="document-name" data-related="'+esc(id)+'"'+documentColor(id)+'><small>'+esc(code)+'</small>'+esc(name)+'</button></li>'
  ).join('')
  prev.disabled=page===0
  next.disabled=page+1>=pages
  pager.hidden=pages<2
  pager.querySelector('span').textContent=(page+1)+' / '+pages
 }
 input.oninput=()=>{page=0;draw()}
 prev.onclick=()=>{page--;draw()}
 next.onclick=()=>{page++;draw()}
 draw()
}
function renderArticle(id,expanded=false){
 if(id===null){
  article.replaceChildren()
  document.title='LH 지식백과'
  reader.scrollTop=0
  return
 }
 const {cite,footnotes}=citations()
 const doc=content(id)
 const ancestors=new Set(treePath(nodeKey(id,route)).slice(0,-1).filter(node=>node.id).map(node=>node.id))
 const related=(relationIndex.get(id)||[])
  .filter(id=>!ancestors.has(id))
  .sort((a,b)=>relatedRank(a)-relatedRank(b))
 const items=connections(id,cite,ancestors)
 const intro=renderBlock({text:doc.intro,inline:doc.inline,ref:doc.ref,note:doc.note},cite)
 const sections=doc.sections.map((section,i)=>{
  const blocks=sectionBlocks(section).map(block=>renderBlock(block,cite,section.title)).join('')
  return '<section><h2 id="part-'+i+'">'+renderStrong(esc(section.title))+'</h2>'+blocks+'</section>'
 }).join('')
 const branches=localChildren(treeByKey.get(nodeKey(id,route))||{id}).map(([child,ref])=>[child,documents[child].projectRole,ref,nodeKey(id,route)])
 const otherParents=(doc.projectParents||[]).filter(([parent])=>!ancestors.has(parent)).map(([parent,ref])=>[parent,'공동 대상',ref])
 function listing(key,heading,entries){
  if(!entries.length)return ''
  const rows=entries.map(([target,label,ref,place])=>{
   const via=place?' data-via="'+esc(place)+'"':''
   return '<li><button class="document-name" data-related="'+target+'"'+via+documentColor(target)+'><small>'+esc(label)+'</small>'+esc(title(target))+'</button>'+cite(ref)+'</li>'
  })
  return '<section><h2 id="'+key+'">'+heading+'</h2><ul class="project-list">'+rows.join('')+'</ul></section>'
 }
 const records=recordIndex.get(id)||[]
 const linked=listing('subprojects','사업과 과업',branches)+listing('joint','함께 포함된 대상',otherParents)+
  (pages[id]||nodes[id]?.[0]===4
   ?listing('records','연결된 대상과 사업',records.filter(([target])=>type(target)==='사업'))+
    listing('record-offices','관련 조직',records.filter(([target])=>type(target)==='조직'))
   :type(id)==='조직'
    ?unitDuties(id)+officeRegister(records)+
     listing('record-offices','발주·계약 및 청약 자료',records.filter(([,kind])=>kind!=='등록본부'))
    :listing('records','등록 자료와 공고',records))
 const seeAlso=related.length?'<section><h2 id="related">관련 문서</h2><div class="related">'+related.map(x=>'<button class="document-name" data-related="'+x+'"'+documentColor(x)+'><small>'+esc(type(x))+'</small>'+esc(title(x))+'</button>').join('')+'</div></section>':''
 article.innerHTML='<h1 id="start" class="document-name"'+documentColor(id)+'>'+esc(title(id))+'</h1>'+items+'<section id="summary">'+intro+'</section>'+sections+linked+seeAlso+footnotes()
 attachRegister(article,records)
 configureConnections(article,expanded)
 document.title=title(id)+' · LH 지식백과'
 reader.scrollTop=0
 return renderDiagrams()
}
function toolbar(){
 const wiki=mode==='wiki',only=!!pages[active]
 if(wiki)closeTreeOverflow()
 document.body.classList.toggle('wiki',wiki)
 get('#tree').hidden=wiki
 get('#contents').hidden=!wiki||active===null
 setTocExpanded(false)
 get('#explore').setAttribute('aria-pressed',!wiki)
 get('#wiki').setAttribute('aria-pressed',wiki)
 get('#switch').textContent=wiki?'트리에서 보기':'위키에서 보기'
 get('#switch').hidden=active===null
 get('#switch').disabled=only
 get('#reason').textContent=only?'위키 전용 문서':''
 get('#empty-reader').hidden=active!==null
 readerToolbar.hidden=wiki&&active===null
 wikiHistory.hidden=!wiki
 treeHistory.hidden=wiki
 updateHistoryControls()
 syncReaderPanel()
 renderPath()
}
function syncReaderPanel(){
 const tree=mode==='tree'
 const collapsed=tree&&readerState!=='open'
 get('main').classList.toggle('reader-collapsed',collapsed)
 readerPanel.hidden=collapsed
 readerToggle.hidden=!tree
 readerToggle.setAttribute('aria-expanded',String(!collapsed))
 readerToggle.title=collapsed?'문서 패널 펴기':'문서 패널 접기'
 readerToggle.setAttribute('aria-label',readerToggle.title)
 renderDiagrams()
}
readerToggle.onclick=()=>{
 readerState=readerState==='open'?'closed':'open'
 syncReaderPanel()
 if(readerState==='open')fitConnections(article)
}
function renderPath(){
 const crumb=get('#crumb')
 if(pages[active]){
  crumb.textContent=wikiPath(active)
  return
 }
 crumb.innerHTML=treePath(nodeKey(active,route)).slice(0,-1).map(node=>{
  const target=node.id?'data-ancestor="'+node.id+'" data-via="'+esc(node.place)+'"':'data-tree-key="'+esc(node.key)+'"'
  return '<button type="button" '+target+'>'+esc(node.name)+'</button>'
 }).join(pathSeparatorHtml)
}
function drawToc(){
 toc.innerHTML=''
 if(mode!=='wiki'||active===null)return
 const sections=[...article.querySelectorAll('h1, h2, #summary')]
 toc.innerHTML=sections.map(h=>{
  const text=h.id==='start'?'처음':h.id==='summary'?'개요':h.textContent
  return '<a href="#'+h.id+'">'+esc(text)+'</a>'
 }).join('')
 syncToc()
}
function setTocExpanded(expanded){
 toc.hidden=!expanded
 tocToggle.setAttribute('aria-expanded',String(expanded))
}
tocToggle.onclick=()=>setTocExpanded(toc.hidden)
const contents=get('#contents')
function closeOutsideToc(event){
 if(!toc.hidden&&!contents.contains(event.target))setTocExpanded(false)
}
document.addEventListener('pointerdown',closeOutsideToc)
document.addEventListener('focusin',closeOutsideToc)
contents.addEventListener('keydown',event=>{
 if(event.key==='Escape'&&!toc.hidden){
  setTocExpanded(false)
  tocToggle.focus()
 }
})
function syncToc(){
 if(mode!=='wiki')return
 const top=readerToolbar.getBoundingClientRect().bottom+14
 const entries=[...toc.querySelectorAll('a')]
 let activeEntry=entries[0]
 for(const a of entries)if(get(a.hash).getBoundingClientRect().top<=top)activeEntry=a
 if(reader.scrollTop>0&&reader.scrollTop+reader.clientHeight>=reader.scrollHeight-1)activeEntry=entries.at(-1)
 const target=document.activeElement
 if(article.contains(target)&&target.getBoundingClientRect().bottom>top-14&&target.getBoundingClientRect().top<reader.getBoundingClientRect().bottom){
  const id=target.classList.contains('footnote')?'notes':target.id
  activeEntry=entries.find(a=>a.hash==='#'+id)||activeEntry
 }
 for(const a of entries)a.setAttribute('aria-current',a===activeEntry)
}
reader.addEventListener('scroll',syncToc,{passive:true})
function snapshot(){
 return {mode,active,route,selectedTreeKey,camera:{...camera},open:new Set(open),top:reader.scrollTop,expanded:listExpanded(article)}
}
const historyIndex=(entries,view)=>entries.findLastIndex(entry=>entry.mode===view&&(view!=='wiki'||entry.active!==null))
function updateHistoryControls(){
 wikiBack.disabled=historyIndex(backHistory,'wiki')<0
 wikiForward.disabled=historyIndex(forwardHistory,'wiki')<0
 treeBack.disabled=historyIndex(backHistory,'tree')<0
 treeForward.disabled=historyIndex(forwardHistory,'tree')<0
}
function recordLocation(entry=snapshot()){
 backHistory.push(entry)
 forwardHistory.length=0
}
function restoreLocation(entry){
 const sameArticle=mode===entry.mode&&active===entry.active&&route===entry.route
 hideOptions();query.value=''
 ;({mode,active,route,selectedTreeKey}=entry)
 camera={...entry.camera}
 open=new Set(entry.open)
 toolbar()
 if(mode==='tree')drawTree(selectedTreeKey,{restore:true,focus:'node'})
 if(sameArticle)configureConnections(article,entry.expanded)
 const rendering=sameArticle?null:renderArticle(active,entry.expanded)
 drawToc()
 const restoreScroll=()=>{
  reader.scrollTop=entry.top
  syncToc()
 }
 if(!rendering||!entry.top||!article.querySelector('.article-diagram[data-mermaid]')){
  restoreScroll()
  return
 }
 // 차트가 본문의 높이를 확정한 뒤 저장한 위치로 이동한다.
 const heading=article.firstElementChild
 rendering.then(()=>{
  if(mode===entry.mode&&article.firstElementChild===heading&&reader.scrollTop===0)restoreScroll()
 })
}
function stepHistory(from,to,index){
 if(index<0)return
 const [entry,...between]=from.splice(index)
 to.push(snapshot(),...between.reverse())
 restoreLocation(entry)
}
function navigate(id,requested=mode,place,expand=false){
 id=resolveDocumentId(id)
 const next=pages[id]?'wiki':requested
 if(id!==null&&!Object.hasOwn(documents,id))return
 if(id!==null&&next==='tree'&&readerState==='waiting'){
  readerState='open'
  if(mode==='tree')syncReaderPanel()
 }
 const same=active===id
 const nextRoute=place??(same?route:areaPaths(id)[0]??'')
 const changed=!same||nextRoute!==route
 if(!changed&&mode===next){
  if(mode==='tree'&&id!==null)reveal(id,expand)
  reader.scrollTop=0
  return
 }
 recordLocation()
 hideOptions();query.value=''
 route=nextRoute
 active=id;mode=next
 toolbar()
 if(mode==='tree'){
  if(id===null){
   selectedTreeKey=null
   drawTree()
  }
  else reveal(id,expand)
 }
 if(changed)renderArticle(id)
 else fitConnections(article)
 drawToc()
}
wikiBack.onclick=()=>stepHistory(backHistory,forwardHistory,historyIndex(backHistory,'wiki'))
wikiForward.onclick=()=>stepHistory(forwardHistory,backHistory,historyIndex(forwardHistory,'wiki'))
treeBack.onclick=()=>stepHistory(backHistory,forwardHistory,historyIndex(backHistory,'tree'))
treeForward.onclick=()=>stepHistory(forwardHistory,backHistory,historyIndex(forwardHistory,'tree'))
function showTree(){
 if(mode==='tree')return
 const prev=backHistory.findLast(entry=>entry.mode==='tree')
 if(prev){
  recordLocation()
  restoreLocation(prev)
 }else navigate(null,'tree')
}
get('#explore').onclick=showTree
get('#home').onclick=()=>{
 resetTree()
 const url=new URL(location.href)
 url.search=''
 url.hash=''
 if(url.href===location.href)return
 try{
  history.replaceState(history.state,'',url.href)
 }catch(error){
  // 로컬 파일에서 브라우저가 쿼리 변경을 제한하면 기본 주소로 다시 연다.
  if(error.name!=='SecurityError')throw error
  location.replace(url.href)
 }
}
get('#wiki').onclick=()=>{if(mode==='tree')navigate(active,'wiki')}
get('#switch').onclick=()=>navigate(active,mode==='tree'?'wiki':'tree')
get('#crumb').onclick=e=>{
 const button=e.target.closest('button')
 if(!button)return
 const {ancestor,treeKey}=button.dataset
 if(ancestor){
  navigate(ancestor,'tree',button.dataset.via)
  return
 }
 recordLocation()
 mode='tree'
 selectedTreeKey=treeKey
 for(const node of treePath(treeKey))open.add(node.key)
 toolbar()
 drawTree(treeKey,{centerTarget:true,focus:'node'})
 fitConnections(article)
 drawToc()
}
article.onclick=e=>{
 const link=e.target.closest('a[data-document]')
 if(link){
  if(e.button||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return
  e.preventDefault()
  navigate(link.dataset.document)
  if(mode==='tree')return
  const heading=article.querySelector('h1')
  heading.tabIndex=-1
  heading.focus({preventScroll:true})
  return
 }
 const b=e.target.closest('button')
 if(b?.dataset.id)navigate(b.dataset.id)
 if(b?.dataset.related)navigate(b.dataset.related,mode,b.dataset.via)
}
document.addEventListener('click',e=>{
 const a=e.target.closest('a[href^="#"]')
 if(!a)return
 e.preventDefault()
 const dest=get(a.hash)
 if(!dest)return
 const before=snapshot()
 if(toc.contains(a))setTocExpanded(false)
 dest.tabIndex=-1
 if(!dest.classList.contains('footnote'))dest.classList.add('jump')
 dest.focus({preventScroll:true})
 if(a.hash==='#start')reader.scrollTop=0
 else dest.scrollIntoView({block:'start'})
 if(before.top!==reader.scrollTop){
  recordLocation(before)
  updateHistoryControls()
 }
 syncToc()
})

// 소규모 시안의 검색 대상은 현재 포함된 위키 문서 전체이다.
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
function matches(value){
 const terms=value.trim().toLowerCase().split(/\s+/),key=normalize(value)
 const caseTerms=terms.map(normalizeCaseAlias),caseKey=normalizeCaseAlias(value)
 const hits=[]
 for(const {id,names,fields} of index){
  // 사건번호와 이전 제목은 현재 제목 다음, 경로·본문보다 앞에서 찾는다.
  const caseMatch=caseKey!==''&&fields[1].includes(caseKey)
   ?(fields[1].split('\0').includes(caseKey)?2:1):0
  const ranks=terms.map((term,i)=>fields.findIndex((field,position)=>{
   if(position===1)return caseMatch||caseTerms[i]!==''&&field.includes(caseTerms[i])
   return field.includes(term)
  }))
  if(ranks.includes(-1))continue
  const heading=names[0]
  const titleTerms=ranks.filter(rank=>rank===0).length
  const titleRank=heading===key?3:names.includes(key)||heading.startsWith(key)?2:names.some(name=>name.includes(key))?1:0
  hits.push({id,titleTerms,titleRank,caseMatch,fieldRank:Math.max(...ranks)})
 }
 return hits.sort((a,b)=>b.titleRank-a.titleRank||b.titleTerms-a.titleTerms||b.caseMatch-a.caseMatch||a.fieldRank-b.fieldRank)
}
let cursor=-1
function hideOptions(){
 options.hidden=true
 query.setAttribute('aria-expanded','false')
 query.removeAttribute('aria-activedescendant')
 cursor=-1
}
function highlight(i){
 const rows=options.querySelectorAll('button')
 if(!rows.length)return
 cursor=(i+rows.length)%rows.length
 rows.forEach((row,n)=>row.setAttribute('aria-selected',n===cursor))
 query.setAttribute('aria-activedescendant',rows[cursor].id)
 rows[cursor].scrollIntoView({block:'nearest'})
}
let searchHits=[]
function suggest(more=false){
 if(!more)searchHits=matches(query.value)
 const hits=searchHits
 const start=more?options.querySelectorAll('button').length:0
 if(more&&start>=hits.length)return
 const firstContextHit=hits.findIndex(hit=>hit.titleTerms===0)
 const html=hits.slice(start,start+80).map(({id},offset)=>{
  const i=start+offset
  const hierarchy=pages[id]?type(id):documentPaths(id)
   .map(path=>path.slice(1,-1).map(node=>node.name).join(pathSeparator)).filter(Boolean).join(' · ')
  const context=hierarchy?'<small>'+esc(hierarchy)+'</small>':''
  const divider=i>0&&i===firstContextHit?'<div class="search-divider" aria-hidden="true"></div>':''
  return divider+'<button type="button" role="option" id="result-'+i+'" tabindex="-1" data-result="'+id+'">'+context+
   '<span class="document-name"'+documentColor(id)+'>'+esc(title(id))+'</span></button>'
 }).join('')||'<p class="empty">일치하는 문서가 없습니다.</p>'
 if(more){options.insertAdjacentHTML('beforeend',html);return}
 options.innerHTML=html
 options.hidden=false
 options.scrollTop=0
 query.setAttribute('aria-expanded','true')
 query.removeAttribute('aria-activedescendant')
 cursor=-1
 if(query.value.trim())highlight(0)
}
options.onscroll=()=>{if(!options.hidden&&options.scrollTop+options.clientHeight>=options.scrollHeight-80)suggest(true)}
function jumpToCase(ref,value=''){
 const key=normalizeCaseAlias(value)
 if(!ref&&(!documents[active]?.case_aliases||!/[0-9]/.test(key)))return
 // 개요나 각주에도 같은 자료가 인용되므로 본문의 사례 목록에서만 찾는다.
 for(const cite of article.querySelectorAll('.article-list li > a[data-cite]')){
  const row=cite.parentElement
  if(!row.querySelector(':scope > strong')?.textContent.includes(' · '))continue
  if(ref){
   if(cite.dataset.cite!==ref&&cite.dataset.cite!==active+':'+ref)continue
  }else{
   const label=row.querySelector('strong')?.textContent.split('·')[0]||''
   const docket=normalizeCaseAlias(label)
   const pos=docket.indexOf(key)
   if(pos<0||/\d/.test(docket[pos-1])||/\d/.test(docket[pos+key.length]))continue
  }
  row.scrollIntoView({block:'start'})
  return row
 }
}
function selectResult(id){
 const value=query.value
 hideOptions()
 query.value=''
 navigate(id)
 const row=jumpToCase(null,value)
 if(mode==='tree'&&!row)return
 const target=row||get('#start')
 target.tabIndex=-1
 target.classList.add('jump')
 target.focus({preventScroll:true})
}
query.oninput=()=>query.value.trim()?suggest():hideOptions()
query.onfocus=()=>{if(query.value.trim())suggest()}
query.onclick=()=>{if(options.hidden&&query.value.trim())suggest()}
query.onkeydown=e=>{
 if(e.isComposing||e.keyCode===229)return
 if(e.key==='Escape'){e.preventDefault();hideOptions();return}
 if(e.key!=='ArrowDown'&&e.key!=='ArrowUp')return
 e.preventDefault()
 if(options.hidden){
  suggest()
  highlight(e.key==='ArrowDown'?0:-1)
  return
 }
 highlight(e.key==='ArrowDown'?cursor+1:cursor<=0?-1:cursor-1)
}
search.onsubmit=e=>{
 e.preventDefault()
 if(options.hidden||(!query.value.trim()&&cursor<0)){query.focus();suggest();return}
 const result=options.querySelector('[aria-selected="true"]')
 if(result)selectResult(result.dataset.result)
}
options.onclick=e=>{
 const row=e.target.closest('[data-result]')
 if(row)selectResult(row.dataset.result)
}
document.addEventListener('pointerdown',e=>{if(!search.contains(e.target))hideOptions()})
search.onfocusout=e=>{if(!search.contains(e.relatedTarget))hideOptions()}
const snapshotDate=get('#snapshot-date')
snapshotDate.dateTime=release.asOf
snapshotDate.textContent=release.asOf.slice(2).replaceAll('-','.')
get('#snapshot').hidden=false
const legalNotice=get('#legal-notice')
get('#open-legal-notice').onclick=()=>{
 closeTreeOverflow()
 legalNotice.showModal()
 legalNotice.scrollTop=0
}
legalNotice.onclick=e=>{
 if(e.target===legalNotice)legalNotice.close()
}
toolbar()
drawTree()
const params=new URLSearchParams(location.search),linkedDocument=params.get('doc')
if(linkedDocument){
 navigate(linkedDocument,'wiki')
 jumpToCase(params.get('ref')||(Object.hasOwn(caseRedirects,linkedDocument)?linkedDocument:null))
}
