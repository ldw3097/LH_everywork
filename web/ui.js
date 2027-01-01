import {setupWiki,esc,renderStrong,strongSpan} from './editor.js'
// Central reader. One navigation snapshot per tab. Load the article only when visible.
const failure=document.querySelector('#connection-error')
const offline=globalThis.lhOffline
let errorTimer,previousError
function notifyError(message,box){
 clearTimeout(errorTimer)
 const alert=box||failure
 if(previousError)previousError.hidden=true
 previousError=alert
 const content=box||failure.querySelector('span')
 content.textContent=message.replace(/^Error: /,'')
 alert.hidden=false
 errorTimer=setTimeout(()=>{alert.hidden=true;previousError=null},4200)
}
function report(error){
 if(error?.name==='AbortError')return
 console.error(error)
 notifyError(error?.message==='409'?'변경된 문서가 있습니다.':error?.message==='404'?'문서를 찾을 수 없습니다.':offline?'내장 자료를 읽을 수 없습니다.':'자료를 불러올 수 없습니다. 사내망 연결을 확인하세요.')
}
failure.querySelector('button').onclick=async()=>{
 if(studio&&!await studio.leave())return
 if(role&&active&&mode==='wiki')location.assign('/?doc='+encodeURIComponent(active))
 else location.reload()
}
window.addEventListener('unhandledrejection',e=>{e.preventDefault();report(e.reason)})
const worker=offline?offline.createWorker():new Worker('./worker.js',{type:'module'})
let job=0,broken=false
const pending=new Map()
worker.onerror=e=>{
 broken=true
 for(const p of pending.values())p.reject(e)
 pending.clear()
 report(e)
}
worker.onmessage=({data:{id,result,error}})=>{
 if(!pending.has(id))return
 const p=pending.get(id)
 pending.delete(id)
 if(error)p.reject(new Error(error))
 else p.resolve(result)
}
function run(op,input){
 return new Promise((resolve,reject)=>{
  if(broken)return reject(new Error('WASM'))
  pending.set(++job,{resolve,reject})
  worker.postMessage({id:job,op,input})
 })
}
let snapshotId='',role='',studio
async function api(path,signal){
 if(offline)return offline.request(run,path,signal)
 const headers=snapshotId?{'x-lh-snapshot':snapshotId}:{}
 const r=await fetch('/api/v1/'+path,{signal,headers})
 if(r.ok&&path==='index'){snapshotId=r.headers.get('x-lh-snapshot');role=r.headers.get('x-lh-role')||''}
 if(!r.ok)throw new Error(String(r.status))
 return r.json()
}
const boot=await api('index').catch(e=>{report(e);throw e})
if(boot.api!==2||boot.release.schemaVersion!==6){
 report(new Error('schema'))
 throw new Error('Unsupported release')
}
const release=boot.release
if(!offline)document.addEventListener('visibilitychange',()=>{
 if(!document.hidden&&document.querySelector('#workbench').hidden)api('changes?since='+snapshotId).catch(report)
})
const documents=Object.create(null),areas=Object.create(null)
const nodes=Object.create(null)
const treeByKey=new Map(),rootKeys=new Map()
let sources={},links=[],caseRedirects={},details={},currentDoc=null
const resolveDocumentId=id=>Object.hasOwn(caseRedirects,id)?caseRedirects[id]:id
const childrenByParent=new Map(),relationIndex=new Map(),projectChildren=new Map(),recordIndex=new Map()
let navSerial=0,drawSerial=0
let corpus=0
const cache=new Map(),pendingArticles=new Map()
function fetchArticle(id){
 if(cache.has(id))return Promise.resolve(cache.get(id))
 if(!pendingArticles.has(id)){
  const generation=corpus
  const request=api('documents/'+encodeURIComponent(id)).then(model=>{
   if(generation===corpus){
    cache.set(model.id,model)
    if(cache.size>24)cache.delete(cache.keys().next().value)
   }
   return model
  }).finally(()=>{if(pendingArticles.get(id)===request)pendingArticles.delete(id)})
  pendingArticles.set(id,request)
 }
 return pendingArticles.get(id)
}
function useArticle(m){
 const {id}=m
 currentDoc=m.doc
 details=m.details
 caseRedirects=m.redirects
 sources=m.notes
 links=m.edges
 for(const [map,rows] of [[childrenByParent,m.units],[relationIndex,m.refs],[projectChildren,m.projects],[recordIndex,m.records]]){
  map.clear()
  map.set(id,rows)
 }
}
const kinds=[
 ['업무','#08795C','#e5f6ef'],
 ['조직',getComputedStyle(document.documentElement).getPropertyValue('--lh-blue').trim(),'#e8f0fe'],
 ['사업','#AE500B','#fff0dc'],
 ['규정','#7342AD','#f2eafd'],
 ['자료','#55585e','#eeeeef'],
]
// 유형 ID는 그대로 두고 모든 화면에서 동일한 표시 순서를 사용한다.
const relatedKindOrder=[1,2,0,3,4] // 조직, 사업, 업무, 규정, 자료
const relatedRank=id=>nodes[id]?relatedKindOrder.indexOf(nodes[id][0]):relatedKindOrder.length

const kindByName=new Map(kinds.map(([name],index)=>[name,index]))
const resourceKind=kindByName.get('자료')
for(const type of ['용어','외부기관','기타'])kindByName.set(type,resourceKind)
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
const title=id=>documents[id].title
const type=id=>documents[id].type
const areaPaths=id=>areas[id]||[]


let active=null,viewRevision=0
let mode='tree',route='',open=new Set()
let selectedTreeKey=null
const backHistory=[],forwardHistory=[]
let readerState='waiting'
const plainMarkdown=text=>text.replace(strongSpan,'$1').replace(/\\\*/g,'*')
const viewport=get('#viewport'),scene=get('#scene'),wires=get('#wires')
const overflowList=get('#tree-overflow')
const zoomOut=get('#zoom-out'),zoomIn=get('#zoom-in')
const minZoom=.1,maxZoom=2,buttonZoomFactor=1.35
const rowStep=132,nodeHeight=54,minNodeWidth=88,siblingGap=16
const canEditDocuments=()=>!!offline||['editor','reviewer'].includes(role)
const forkOffset=(nodeHeight+rowStep)/2+5
const nodeExtent=nodeHeight+14
const rootKey=k=>'kind:'+k
const nodeKey=(id,place)=>rootKeys.get(id)??(place?id+'@'+place:id)
const compareTreeNames=new Intl.Collator('ko').compare
function compareSiblings(a,b){
 return b.documentCount-a.documentCount||a.name.length-b.name.length||compareTreeNames(a.name,b.name)
}
const clamp=(v,min,max)=>Math.max(min,Math.min(v,max))
let camera={x:0,y:0,z:1,auto:true},bounds,visible=new Map()
let layoutWidth=0,overflowButton=null

// Only folders need explicit keys. A project occurrence is identified
// by the parent placement, including all ancestor projects in that region.
function buildNavigation({tree,titles,pathOrder}){
 for(const [id,type,title] of titles){
  documents[id]={type,title}
  nodes[id]=[kindByName.get(type),title]
 }
 const roots=[],positions=new Map(),placed=new Set()
 for(const [position,,id,folderKey,shortName] of tree){
  const name=shortName??title(id)
  if(id)placed.add(id)
  positions.set(position,{key:folderKey,id,name,children:[],w:clamp(22+name.length*14,minNodeWidth,196)})
 }
 for(const [position,parentPosition] of tree){
  const n=positions.get(position)
  if(parentPosition===null){
   n.root=true
   n.k=nodes[n.id][0]
   rootKeys.set(n.id,rootKey(n.k))
   roots.push(n)
  }else{
   n.parent=positions.get(parentPosition)
   n.parent.children.push(n)
  }
 }
 function visit(n){
  if(n.parent)n.k=n.parent.k
  n.place=n.id&&n.k===2&&!n.root?n.parent.key:''
  if(n.id){
   n.key=nodeKey(n.id,n.place)
   if(n.place)(areas[n.id]??=[]).push(n.place)
  }else if(n.k===2&&n.parent.root)n.zone=n.name
  if(treeByKey.has(n.key))throw new Error('Duplicate tree position')
  treeByKey.set(n.key,n)
  n.childCount=n.children.length
  n.documentCount=n.children.reduce((count,c)=>count+visit(c),0)
  // A local edit can change the order of siblings in the distribution.
  n.children.sort(compareSiblings)
  return n.documentCount+(n.id?1:0)
 }
 roots.forEach(visit)
 if(roots.length!==kinds.length||treeByKey.size!==tree.length||titles.some(([id])=>!placed.has(id))){
  throw new Error('Incomplete navigation index')
 }
 // The default location in the source can differ from the order of the displayed branches.
 for(const [id,keys] of Object.entries(pathOrder)){
  areas[id]=keys.map(key=>treeByKey.get(key).place)
 }
 return roots
}
let treeRoots=buildNavigation(boot)
let titleIds=boot.titles.map(row=>row[0])
const titlesReady=run('titles',boot.titles.map(row=>row[2].replace(/[\r\n]/g,' ')).join('\n'))
if(!offline)boot.titles=boot.tree=boot.pathOrder=null
function localChildren(node){
 const items=projectChildren.get(node.id)||[]
 return items.filter(([child])=>treeByKey.has(nodeKey(child,node.key)))
}
function treePath(key){
 const path=[]
 for(let node=treeByKey.get(key);node;node=node.parent)path.push(node)
 return path.reverse()
}

const pathSeparatorHtml=' &gt; '
const pathText=(id,parentsOnly=false)=>(areas[id]||['']).map(place=>{
 const path=treePath(nodeKey(id,place))
 return (parentsOnly?path.slice(1,-1):path).map(n=>n.name).join(' > ')
}).filter(Boolean).join(' · ')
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

async function arrange(siblings,budget,limit,selectedChildren,serial){
 const packed=[siblings.length],ordered=[]
 function visit(n){
  ordered.push(n)
  n.kids=n.hiddenChildren?[]:displayedChildren(n,budget,limit,selectedChildren)
  packed.push(n.w,n.kids.length)
  n.kids.forEach(visit)
 }
 siblings.forEach(visit)
 const dx=await run('layout',new Uint32Array(packed))
 if(serial!==drawSerial)return null
 ordered.forEach((n,i)=>n.dx=dx[i])
 const rows=[]
 for(let i=ordered.length;i<dx.length;i+=2)rows.push([dx[i],dx[i+1]])
 return rows
}
async function drawTree(target,{restore=false,showFirstChild=false,centerTarget=false,focus=null}={}){
 if(mode!=='tree')return
 const serial=++drawSerial
 closeTreeOverflow()
 layoutWidth=viewport.clientWidth
 // 확대·축소와 관계없이 기본 읽기 배율을 기준으로 한 줄의 너비를 정한다.
 const budget=(layoutWidth-36)/.78,limit=layoutWidth<=680?3:6
 const selectedChildren=new Map(treePath(selectedTreeKey).slice(1).map(node=>[node.parent.key,node]))
 const rows=await arrange(treeRoots,budget,limit,selectedChildren,serial)
 if(!rows||mode!=='tree')return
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
  const hasChildren=n.childCount>0
  const attr=n.root?'data-kind="'+n.k+'"':n.id?'data-id="'+n.id+'" data-route="'+esc(n.place)+'"':'data-region="'+esc(n.key)+'"'
  const current=' aria-current="'+selected+'"'
  const action=hasChildren?'aria-expanded="'+!!n.kids.length+'"':''
  const childSummary='하위 문서 '+n.documentCount+'개'
  const text=n.name+(hasChildren?' · '+childSummary+' '+(n.kids.length?'펼쳐짐':'펼치기'):'')
  const classes='tree-node'+(n.root?' root':'')+(n.id||n.root||n.k===resourceKind?'':' folder-name')+(selected?' picked':'')
  const label=n.name+' '+childSummary+' '+(n.kids.length?'접기':'펼치기')
  const count=hasChildren?'<button class="branch-count" data-branch="'+esc(n.key)+'" '+action+' aria-label="'+esc(label)+'">'+n.documentCount+'</button>':''
  const empty=n.zone&&!hasChildren?' disabled':''
  const mid=y+forkOffset
  buttons.push('<div class="node-box" style="'+pos+';--c:'+kinds[n.k][1]+';--bg:'+kinds[n.k][2]+'">'+
   '<button class="'+classes+'" data-key="'+esc(n.key)+'" '+attr+current+' '+action+empty+' aria-label="'+esc(text)+'" title="'+esc(n.name)+'">'+
   '<span class="tree-node-title">'+esc(n.name)+'</span></button>'+count+'</div>')
  let onPath=selected
  for(const child of n.kids){
   const marked=place(child,n.x,y+rowStep)
   const d='M'+n.x+' '+(y+nodeHeight)+' V'+mid+' H'+child.x+' V'+child.y
   const layer=marked?selectedLines:lines
   layer[n.k].push(d)
   onPath||=marked
  }
  return onPath
 }
 treeRoots.forEach(n=>place(n,0,0))
 bounds={left:Math.min(...rows.map(r=>r[0])),right:Math.max(...rows.map(r=>r[1])),height:(rows.length-1)*rowStep+nodeExtent}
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
 let l=n.x-n.w/2,r=n.x+n.w/2,t=n.y,b=n.y+nodeExtent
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
  b=first.y+nodeExtent
  if((b-t)*z>h-36)t=first.y
 }
 camera.x=clamp(camera.x,18-l*z,w-18-r*z)
 camera.y=clamp(camera.y,18-t*z,h-18-b*z)
}
function reveal(id,activated=false){
 const key=nodeKey(id,route)
 selectedTreeKey=key
 const expand=activated&&treeByKey.get(key)?.childCount>0
 for(const ancestor of treePath(key).slice(0,-1))open.add(ancestor.key)
 const showFirstChild=expand&&!open.has(key)
 if(expand)open.add(key)
 return drawTree(key,{showFirstChild,focus:'node'})
}
let restoringTreeFocus=false
function focusTreeNode(key,branchButton=false){
 const attr=branchButton?'data-branch':'data-key'
 restoringTreeFocus=true
 nav.querySelector('['+attr+'="'+CSS.escape(key)+'"]')?.focus({preventScroll:true})
 restoringTreeFocus=false
}
// Keep the menu outside the transformed scene. Its target is the exact tree
// occurrence that was right-clicked, independent of the open document.
const treeMenu=get('#tree-menu'),createChild=get('#create-child'),viewWiki=get('#tree-view-wiki')
createChild.hidden=!canEditDocuments()
let contextTarget=null
function closeTreeMenu(restoreFocus=false){
 if(!contextTarget)return
 const {trigger}=contextTarget
 contextTarget=null
 treeMenu.hidden=true
 if(restoreFocus&&trigger.isConnected){
  restoringTreeFocus=true
  trigger.focus({preventScroll:true})
  restoringTreeFocus=false
 }
}
function showTreeMenu(event,keyboard=false){
 const trigger=event.target.closest('button[data-key],button[data-branch],button[data-overflow-child]')
 if(!trigger||trigger.disabled)return
 const key=trigger.dataset.key??trigger.dataset.branch??trigger.dataset.overflowChild
 const node=treeByKey.get(key)
 if(!node||(!node.id&&createChild.hidden))return
 viewWiki.hidden=!node.id
 event.preventDefault()
 if(!overflowList.contains(trigger))closeTreeOverflow()
 contextTarget={trigger,key}
 treeMenu.hidden=false
 const frame=viewport.getBoundingClientRect(),anchor=trigger.getBoundingClientRect()
 const byKey=keyboard||(!event.clientX&&!event.clientY)
 const x=(byKey?anchor.left+anchor.width/2:event.clientX)-frame.left
 const y=(byKey?anchor.top+anchor.height/2:event.clientY)-frame.top
 const gap=6,width=treeMenu.offsetWidth,height=treeMenu.offsetHeight
 const left=x+gap+width<=frame.width-gap?x+gap:x-gap-width
 const top=y-gap-height>=gap?y-gap-height:y+gap
 treeMenu.style.left=clamp(left,gap,frame.width-width-gap)+'px'
 treeMenu.style.top=clamp(top,gap,frame.height-height-gap)+'px'
 treeMenu.querySelector('button:not([hidden])').focus({preventScroll:true})
}
{
 const tree=get('#tree')
 tree.addEventListener('contextmenu',e=>showTreeMenu(e))
 tree.addEventListener('keydown',e=>{
  if(e.key==='ContextMenu'||(e.shiftKey&&e.key==='F10'))showTreeMenu(e,true)
 })
 createChild.onclick=()=>{
  if(!contextTarget||!canEditDocuments())return
  const {key}=contextTarget
  closeTreeMenu(true)
  closeTreeOverflow()
  studio.addChild(key)
 }
 viewWiki.onclick=()=>{
  const node=treeByKey.get(contextTarget?.key)
  if(!node?.id)return
  closeTreeOverflow()
  navigate(node.id,'wiki',node.place)
 }
 treeMenu.addEventListener('keydown',event=>{
  if(!['ArrowUp','ArrowDown','Home','End'].includes(event.key))return
  event.preventDefault()
  const items=[...treeMenu.querySelectorAll('button:not([hidden])')]
  const index=items.indexOf(document.activeElement)
  const step=event.key==='ArrowUp'?-1:1
  const next=event.key==='Home'?0:event.key==='End'?items.length-1:(index+step+items.length)%items.length
  items[next].focus({preventScroll:true})
 })
 treeMenu.addEventListener('focusout',e=>{
  if(!treeMenu.contains(e.relatedTarget))closeTreeMenu()
 })
 window.addEventListener('blur',()=>closeTreeMenu())
 window.addEventListener('resize',()=>closeTreeMenu())
 tree.addEventListener('wheel',()=>closeTreeMenu(),{passive:true})
}
function closeTreeOverflow(restoreFocus=false){
 closeTreeMenu()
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
  '<button type="button" data-overflow-child="'+esc(child.key)+'"'+(child.k===resourceKind?' '+color(resourceKind):documentColor(child.id))+
  (child.zone&&!child.childCount?' disabled':'')+
  ' class="'+(child.id||child.k===resourceKind?'document-name':'folder-name')+'">'+esc(child.name)+'</button>'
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
async function selectTreeNode(n,fromOverflow=false){
 if(n.id){
  if(!await navigate(n.id,'tree',n.place,true))return
 }else{
  ++navSerial
  selectedTreeKey=n.key
  const showFirstChild=n.childCount>0&&!open.has(n.key)
  if(showFirstChild)open.add(n.key)
  await drawTree(n.key,{showFirstChild,focus:'node'})
 }
 if(fromOverflow&&selectedTreeKey===n.key){
  bringIntoView(visible.get(n.key))
  applyCamera()
 }
}
nav.onclick=async e=>{
 const btn=e.target.closest('button')
 if(!btn)return
 const {branch,key,overflow}=btn.dataset
 if(overflow){
  toggleTreeOverflow(visible.get(overflow),btn)
  return
 }
 if(branch){
  ++navSerial
  const showFirstChild=!open.has(branch)
  if(showFirstChild)open.add(branch)
  else{
   open.delete(branch)
   // 접혀서 보이지 않는 선택만 접힌 가지로 옮긴다. 문서 카드는 유지한다.
   if(treePath(selectedTreeKey).some(n=>n.key===branch)){
    selectedTreeKey=branch
   }
  }
  await drawTree(branch,{showFirstChild,centerTarget:!showFirstChild,focus:'branch'})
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
 if(e.relatedTarget&&e.relatedTarget!==overflowButton&&!overflowList.contains(e.relatedTarget)&&!treeMenu.contains(e.relatedTarget))closeTreeOverflow()
}
document.addEventListener('pointerdown',e=>{
 if(treeMenu.contains(e.target))return
 closeTreeMenu()
 if(overflowButton&&!overflowButton.contains(e.target)&&!overflowList.contains(e.target))closeTreeOverflow()
})
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&contextTarget){
  e.preventDefault()
  closeTreeMenu(true)
  return
 }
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
 viewRevision=0
 ++navSerial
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
 ++articleSerial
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
function citations(sourcesForPage=sources){
 const numbers=new Map()
 function cite(keys){
  return [keys].flat().map(key=>{
   // User-created child projects do not carry a source footnote.
   if(key==null)return ''
   if(!numbers.has(key))numbers.set(key,numbers.size+1)
   const n=numbers.get(key)
   return '<a class="cite" data-cite="'+esc(key)+'" href="#fn-'+n+'" title="'+esc(plainMarkdown(sourcesForPage[key].text))+'" aria-label="각주 '+n+'로 이동">['+n+']</a>'
  }).join('')
 }
 function footnotes(){
  if(!numbers.size)return ''
  return '<section class="footnotes"><h2 id="notes">각주</h2>'+[...numbers].map(([key,n])=>{
   const note=sourcesForPage[key]
   return '<div class="footnote" tabindex="-1" id="fn-'+n+'" data-note="'+esc(key)+'"><b>['+n+']</b><span><em>'+(note.type==='source'?'출처':'설명')+'</em>'+renderStrong(esc(note.text))+'</span></div>'
  }).join('')+'</section>'
 }
 return {cite,footnotes}
}

function parentKey(id){
 const place=active===id?route:(areaPaths(id)[0]??'')
 return treeByKey.get(nodeKey(id,place))?.parent?.key
}
function relationAncestors(id){
 return new Set(treePath(parentKey(id)).map(node=>node.id).filter(Boolean))
}
function connections(id,cite,ancestors,relations=links){
 const target=([a,b])=>a===id?b:a
 const edges=relations.filter(edge=>(edge[0]===id||edge[1]===id&&edge[3]!=null)&&!ancestors.has(target(edge)))
  .sort((x,y)=>relatedRank(target(x))-relatedRank(target(y)))
 if(!edges.length)return ''
 const rows=edges.map(edge=>{
  const [a,,forward,reverse,source]=edge
  const other=target(edge)
  const link='<button class="token"'+documentColor(other)+' data-id="'+esc(other)+'" title="'+esc(pathText(other))+'">'+esc(title(other))+'</button>'
  return '<li><span>'+link+esc(a===id?forward:reverse)+'</span>'+(source?cite(source):'')+'</li>'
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
 if(block.kind==='table'){
  return '<div class="wiki-table"><table>'+block.rows.map(row=>'<tr>'+row.map(cell=>{
   const tag=cell.tag==='th'?'th':'td'
   return '<'+tag+' rowspan="'+Number(cell.rowspan||1)+'" colspan="'+Number(cell.colspan||1)+'">'+renderStrong(esc(cell.text))+'</'+tag+'>'
  }).join('')+'</tr>').join('')+'</table></div>'
 }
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
async function mermaidSource(){
 if(!offline)return '/mermaid.js'
 return URL.createObjectURL(new Blob([await run('archive-mermaid')],{type:'text/javascript'}))
}
function loadMermaid(){
 if(!mermaidLoader){
  mermaidLoader=mermaidSource().then(src=>new Promise((resolve,reject)=>{
   const script=document.createElement('script')
   script.src=src
   script.onload=()=>{if(offline)URL.revokeObjectURL(src);resolve()}
   script.onerror=()=>{if(offline)URL.revokeObjectURL(src);reject(new Error('Mermaid 렌더러 파일을 읽을 수 없다.'))}
   document.head.append(script)
  })).then(()=>{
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
async function renderDiagrams(root=article){
 if(root===article&&readerPanel.hidden)return
 const pending=root.querySelectorAll('.article-diagram[data-mermaid]:not([aria-busy])')
 for(const figure of pending){
  if(!figure.isConnected||(root===article&&readerPanel.hidden))break
  if(figure.hasAttribute('aria-busy')||!figure.hasAttribute('data-mermaid'))continue
  figure.setAttribute('aria-busy','true')
  try{
   const renderer=await loadMermaid()
   if(!figure.isConnected||(root===article&&readerPanel.hidden))continue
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
 for(const [a,b,,reverse] of links){
  if(!groups.has(a)&&reverse==null)continue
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
  const code=details[id]?.code||''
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
function articleBody(doc,cite){
 const intro=renderBlock({...doc,text:doc.intro,inline:doc.inline,ref:doc.ref,note:doc.note},cite)+(doc.lead||[]).map(b=>renderBlock(b,cite,'개요')).join('')
 const sections=doc.sections.map((section,i)=>{
  const blocks=sectionBlocks(section).map(block=>renderBlock(block,cite,section.title)).join('')
  return '<section><h2 id="part-'+i+'">'+renderStrong(esc(section.title))+'</h2>'+blocks+'</section>'
 }).join('')
 return '<section id="summary">'+intro+'</section>'+sections
}
async function pastArticle(id,number,serial,expanded){
 const {page,deleted}=await studio.revision(id,number)
 const [doc,notes]=await run('preview',page.body)
 // A migrated relation can cite a different document's archived footnote.
 // Only import the keys actually used in this revision.
 const imported=page.relations.filter(r=>r.citation)
 if(imported.length){
  const model=await fetchArticle(id)
  for(const {citation} of imported){
   if(model.notes[citation])notes[citation]=model.notes[citation]
  }
 }
 if(serial!==articleSerial||active!==id||viewRevision!==number)return
 const {cite,footnotes}=citations(notes)
 const ancestors=relationAncestors(id)
 const relations=page.relations.filter(r=>Object.hasOwn(documents,r.target))
  .map(r=>[id,r.target,r.label.startsWith('업무')?' '+r.label:r.label,null,
   r.ref&&notes[r.ref]?r.ref:r.citation&&notes[r.citation]?r.citation:null])
 const related=page.related.filter(target=>Object.hasOwn(documents,target))
 const seeAlso=related.length?'<section><h2 id="related">관련 문서</h2><div class="related">'+related.map(target=>
  '<button class="document-name" data-related="'+esc(target)+'"'+documentColor(target)+'>'+esc(title(target))+'</button>').join('')+'</div></section>':''
 article.innerHTML='<h1 id="start" class="document-name"'+documentColor(id)+'>'+esc(page.title)+'</h1>'+
  connections(id,cite,ancestors,relations)+articleBody(doc,cite)+seeAlso+footnotes()
 get('#apply-version').disabled=deleted
 if(deleted)get('#past-revision').textContent='삭제 당시 내용 #'+number
 configureConnections(article,expanded)
 document.title=page.title+' · #'+number+' · LH 지식백과'
 drawToc()
 return {rendered:renderDiagrams()}
}
function renderArticle(id,expanded=false){
 if(id===null){
  article.replaceChildren()
  document.title='LH 지식백과'
  reader.scrollTop=0
  return
 }
 const {cite,footnotes}=citations()
 const doc=currentDoc
 const ancestors=relationAncestors(id)
 const related=(relationIndex.get(id)||[])
  .filter(id=>!ancestors.has(id))
  .sort((a,b)=>relatedRank(a)-relatedRank(b))
 const items=connections(id,cite,ancestors)
 const body=articleBody(doc,cite)
 const branches=localChildren(treeByKey.get(nodeKey(id,route))||{id}).map(([child,ref])=>[child,details[child]?.projectRole??'과업',ref,nodeKey(id,route)])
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
  (nodes[id][0]===resourceKind
   ?listing('records','연결된 대상과 사업',records.filter(([target])=>type(target)==='사업'))+
    listing('record-offices','관련 조직',records.filter(([target])=>type(target)==='조직'))
   :type(id)==='조직'
    ?unitDuties(id)+officeRegister(records)+
     listing('record-offices','발주·계약 및 청약 자료',records.filter(([,kind])=>kind!=='등록본부'))
    :listing('records','등록 자료와 공고',records))
 const seeAlso=related.length?'<section><h2 id="related">관련 문서</h2><div class="related">'+related.map(x=>'<button class="document-name" data-related="'+x+'"'+documentColor(x)+'><small>'+esc(type(x))+'</small>'+esc(title(x))+'</button>').join('')+'</div></section>':''
 article.innerHTML='<h1 id="start" class="document-name"'+documentColor(id)+'>'+esc(title(id))+'</h1>'+items+body+linked+seeAlso+footnotes()
 attachRegister(article,records)
 configureConnections(article,expanded)
 document.title=title(id)+' · LH 지식백과'
 reader.scrollTop=0
 return renderDiagrams()
}
function toolbar(){
 const wiki=mode==='wiki'
 if(wiki)closeTreeOverflow()
 document.body.classList.toggle('wiki',wiki)
 get('#tree').hidden=wiki
 get('#contents').hidden=!wiki||active===null
 setTocExpanded(false)
 get('#explore').setAttribute('aria-pressed',!wiki)
 get('#wiki').setAttribute('aria-pressed',wiki)
 get('#switch').textContent=wiki?'트리에서 보기':'위키에서 보기'
 get('#switch').hidden=active===null
 get('#page-versions').hidden=!wiki||!studio||!active
 get('#apply-version').hidden=!wiki||!viewRevision||!(offline||role==='reviewer')
 get('#past-revision').hidden=!viewRevision
 get('#past-revision').textContent=viewRevision?'이전 판 #'+viewRevision:''
 get('#edit-page').hidden=!wiki||!canEditDocuments()||!active||!!viewRevision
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
// Keep navigation independent of a slow body request. Only the latest
// visible selection may publish a response, even after reset or history jumps.
let articleSerial=0
async function showArticle(expanded=false){
 const serial=++articleSerial
 const id=active
 renderArticle(null)
 drawToc()
 if(!id||readerPanel.hidden)return
 if(viewRevision){
  get('#apply-version').disabled=true
  return pastArticle(id,viewRevision,serial,expanded)
 }
 const model=await fetchArticle(id).catch(e=>{
  if(serial===articleSerial)throw e
 })
 if(serial!==articleSerial||readerPanel.hidden||!model)return
 useArticle(model)
 const rendered=renderArticle(id,expanded)
 drawToc()
 return {rendered}
}
readerToggle.onclick=()=>{
 readerState=readerState==='open'?'closed':'open'
 syncReaderPanel()
 if(readerState==='open'){
  if(active&&!article.firstElementChild)showArticle()
  else fitConnections(article)
 }
}
function renderPath(){
 const crumb=get('#crumb')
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
 return {mode,active,route,viewRevision,selectedTreeKey,camera:{...camera},open:new Set(open),top:reader.scrollTop,expanded:listExpanded(article)}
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
async function restoreLocation(entry){
 const serial=++navSerial
 const sameArticle=mode===entry.mode&&active===entry.active&&route===entry.route&&viewRevision===entry.viewRevision&&article.firstElementChild
 hideOptions();query.value=''
 ;({mode,active,route,viewRevision,selectedTreeKey}=entry)
 camera={...entry.camera}
 open=new Set(entry.open)
 toolbar()
 if(mode==='tree')drawTree(selectedTreeKey,{restore:true,focus:'node'})
 if(sameArticle)configureConnections(article,entry.expanded)
 const rendering=sameArticle?null:(await showArticle(entry.expanded))?.rendered
 if(serial!==navSerial)return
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
async function navigate(id,next=mode,place,activated=false,revision=0){
 const serial=++navSerial
 // A legacy case URL is the only navigation target missing from the title table.
 if(id!==null&&!Object.hasOwn(documents,id)){
  id=(await fetchArticle(id)).id
  if(serial!==navSerial)return false
 }
 if(id!==null&&next==='tree'&&readerState==='waiting')readerState='open'
 const same=active===id
 const nextRoute=place??(same?route:areaPaths(id)[0]??'')
 const changed=!same||nextRoute!==route||viewRevision!==revision
 if(!changed&&mode===next){
  if(mode==='tree'&&id!==null)await reveal(id,activated)
  reader.scrollTop=0
  return serial===navSerial
 }
 recordLocation()
 hideOptions();query.value=''
 route=nextRoute
 active=id;mode=next;viewRevision=revision
 toolbar()
 let drawing
 if(mode==='tree'){
  if(id===null){
   selectedTreeKey=null
   drawing=drawTree()
  }else drawing=reveal(id,activated)
 }
 if(changed||!article.firstElementChild)await showArticle()
 else{
  fitConnections(article)
  drawToc()
 }
 await drawing
 return serial===navSerial
}
wikiBack.onclick=()=>stepHistory(backHistory,forwardHistory,historyIndex(backHistory,'wiki'))
wikiForward.onclick=()=>stepHistory(forwardHistory,backHistory,historyIndex(forwardHistory,'wiki'))
treeBack.onclick=()=>stepHistory(backHistory,forwardHistory,historyIndex(backHistory,'tree'))
treeForward.onclick=()=>stepHistory(forwardHistory,backHistory,historyIndex(forwardHistory,'tree'))
function showTree(){
 if(mode==='tree'){++navSerial;return}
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
get('#crumb').onclick=async e=>{
 const button=e.target.closest('button')
 if(!button)return
 const {ancestor,treeKey}=button.dataset
 if(ancestor){
  await navigate(ancestor,'tree',button.dataset.via)
  return
 }
 ++navSerial
 recordLocation()
 mode='tree'
 const wasHistorical=!!viewRevision
 viewRevision=0
 selectedTreeKey=treeKey
 for(const node of treePath(treeKey))open.add(node.key)
 toolbar()
 if(wasHistorical)await showArticle()
 await drawTree(treeKey,{centerTarget:true,focus:'node'})
 fitConnections(article)
 drawToc()
}
article.onclick=async e=>{
 const link=e.target.closest('a[data-document]')
 if(link){
  if(e.button||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey)return
  e.preventDefault()
  if(!await navigate(link.dataset.document))return
  if(mode==='tree')return
  const heading=article.querySelector('h1')
  if(!heading)return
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
 const dest=a.closest('#workbench')?.querySelector(a.hash)??get(a.hash)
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

const normalize=s=>s.toLowerCase().replace(/\s+/g,'')
const normalizeCaseAlias=s=>normalize(s).replace(/[-‐‑‒–—−－]/g,'')
let cursor=-1
function hideOptions(){
 ++searchSerial
 controller?.abort()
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

let searchSerial=0,controller,loadingMore=false,totalHits=0,firstPage
function option(id,i,divider){
 const {title,type}=documents[id]
 const hierarchy=pathText(id,true)
 const context=hierarchy?'<small>'+esc(hierarchy)+'</small>':''
 const kind=kindByName.get(type)
 return (i>0&&i===divider?'<div class="search-divider" aria-hidden="true"></div>':'')+
  '<button type="button" role="option" id="result-'+i+'" tabindex="-1" data-result="'+esc(id)+'">'+context+
  '<span class="document-name"'+(kind===undefined?'':' '+color(kind))+'>'+esc(title)+'</span></button>'
}
function suggest(more=false){
 if(!more)firstPage=searchPage(false)
 else if(!loadingMore)return searchPage(true)
 return firstPage
}
async function searchPage(more){
 const value=query.value
 const start=more?options.querySelectorAll('button').length:0
 if(more&&start>=totalHits)return
 const serial=++searchSerial
 controller?.abort()
 controller=new AbortController()
 const {signal}=controller
 loadingMore=more
 if(!more){
  cursor=-1
  totalHits=0
  options.hidden=true
  options.replaceChildren()
  query.removeAttribute('aria-activedescendant')
  // Local title matches include the same breadcrumbs as the full text results.
  if(value.trim())run('find',value).then(indices=>{
   if(serial!==searchSerial||signal.aborted||!indices.length||totalHits||!options.hidden)return
   options.innerHTML=Array.from(indices,(idx,i)=>option(titleIds[idx],i,-1)).join('')
   options.hidden=false
   query.setAttribute('aria-expanded','true')
   highlight(0)
  })
  await new Promise(resolve=>setTimeout(resolve,45))
  if(signal.aborted)return
 }
 try{
  const result=await api('search?'+new URLSearchParams({q:value,offset:start,ids_only:true}),signal)
  if(serial!==searchSerial)return
  totalHits=result.total
  const html=result.items.map((item,i)=>option(item,i+start,result.divider)).join('')
  if(more){options.insertAdjacentHTML('beforeend',html);return}
  const previousTop=options.hidden?0:options.scrollTop
  const reachedEnd=previousTop>0&&previousTop+options.clientHeight>=options.scrollHeight-80
  options.innerHTML=html||'<p class="empty">일치하는 문서가 없습니다.</p>'
  options.hidden=false
  query.setAttribute('aria-expanded','true')
  if(value.trim())highlight(Math.max(0,Math.min(cursor,result.items.length-1)))
  options.scrollTop=previousTop
  if(reachedEnd&&totalHits>result.items.length)await searchPage(true)
 }catch(error){report(error)}
 finally{if(serial===searchSerial)loadingMore=false}
}
options.onscroll=()=>{if(!options.hidden&&options.scrollTop+options.clientHeight>=options.scrollHeight-80)suggest(true)}
function jumpToCase(ref,value=''){
 const key=normalizeCaseAlias(value)
 if(!ref&&(!currentDoc?.case_aliases||!/[0-9]/.test(key)))return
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
async function selectResult(id){
 if(studio&&!await studio.leave())return
 const value=query.value
 hideOptions()
 query.value=''
 if(!await navigate(id))return
 const row=jumpToCase(null,value)
 if(mode==='tree'&&!row)return
 const target=row||get('#start')
 if(!target)return
 target.tabIndex=-1
 target.classList.add('jump')
 target.focus({preventScroll:true})
}
const advanced=offline?installAdvancedSearch():null
query.oninput=()=>advanced?.active()?advanced.input():query.value.trim()?suggest():hideOptions()
query.onfocus=()=>{if(!advanced?.active()&&query.value.trim())suggest()}
query.onclick=()=>{if(!advanced?.active()&&options.hidden&&query.value.trim())suggest()}
query.onkeydown=e=>{
 if(advanced?.active()||e.isComposing||e.keyCode===229)return
 if(e.key==='Escape'){e.preventDefault();hideOptions();return}
 if(e.key!=='ArrowDown'&&e.key!=='ArrowUp')return
 e.preventDefault()
 if(options.hidden){
  suggest().then(()=>highlight(e.key==='ArrowDown'?0:-1))
  return
 }
 highlight(e.key==='ArrowDown'?cursor+1:cursor<=0?-1:cursor-1)
}
search.onsubmit=async e=>{
 e.preventDefault()
 if(advanced?.active())return advanced.submit()
 const serial=searchSerial
 if(query.value.trim()&&firstPage)await firstPage
 if(serial!==searchSerial)return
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
// The editor and version panel recreate their toolbars on navigation.
document.addEventListener('click',event=>{
 const trigger=event.target.closest('button.help-button')
 if(!trigger)return
 const dialog=document.getElementById(trigger.getAttribute('aria-controls'))
 dialog.showModal()
 dialog.scrollTop=0
})
const legalNotice=get('#legal-notice')
get('#open-legal-notice').onclick=()=>{
 closeTreeOverflow()
 legalNotice.showModal()
 legalNotice.scrollTop=0
}
legalNotice.onclick=e=>{
 if(e.target===legalNotice)legalNotice.close()
}
if(offline)offline.edits=createOfflineEdits({
 base:boot,run,
 onManage:focus=>studio.history('','refresh',focus),
 async changed(next){
  if(advanced?.active())advanced.close(true)
  corpus++;navSerial++;articleSerial++
  viewRevision=0
  hideOptions()
  closeTreeMenu()
  closeTreeOverflow()
  cache.clear();pendingArticles.clear()
  for(const table of [documents,areas,nodes])for(const id of Object.keys(table))delete table[id]
  rootKeys.clear();treeByKey.clear()
  treeRoots=buildNavigation(next)
  titleIds=next.titles.map(row=>row[0])
  await run('titles',next.titles.map(row=>row[2].replace(/[\r\n]/g,' ')).join('\n'))
  if(active&&!Object.hasOwn(documents,active))active=null
  if(active&&areas[active]&&!areas[active].includes(route))route=areas[active][0]
  if(selectedTreeKey&&!treeByKey.has(selectedTreeKey))selectedTreeKey=null
  backHistory.length=forwardHistory.length=0
  toolbar()
  if(mode==='tree')await drawTree()
  renderArticle(null)
  if(active)await showArticle()
 },
})
if(role||offline)studio=setupWiki({role:offline?'reviewer':role,get,run,esc,documents,treeByKey,treePath,kinds,kindByName,
 active:()=>active,toolbar,hideOptions,notifyError,parentKey,
 viewedVersion:()=>viewRevision,
 openDocument:async(id,number=0)=>{if(await studio.leave())await navigate(id,'wiki',undefined,false,number)},
 ...(offline&&{
  offline:true,
  request:offline.edits.editorRequest,
  canShowHistory:offline.edits.canShowHistory,
  mountJournal:offline.edits.mountJournal,
  versionBrowser:createOfflineVersions(offline.edits),
  beforePublish:offline.edits.permitWrite,
  onPublished:async(id,{action,fresh})=>{
   if(action==='delete')return studio.history(id)
   if(active===id)await showArticle()
   else await navigate(id,fresh?'tree':'wiki')
  },
 }),
 async preview(page,container,{showTitle=true}={}){
  const [doc,notes]=await run('preview',page.body)
  const {cite,footnotes}=citations(notes)
  const intro=renderBlock({...doc,text:doc.intro},cite,'개요')
  const heading=showTitle?'<h1 class="document-name"'+(kindByName.has(page.kind)?' '+color(kindByName.get(page.kind)):'')+'>'+esc(page.title)+'</h1>':''
  container.innerHTML=heading+intro+
   (doc.lead||[]).map(b=>renderBlock(b,cite,'개요')).join('')+
   doc.sections.map(s=>'<section><h2>'+renderStrong(esc(s.title))+'</h2>'+s.blocks.map(b=>renderBlock(b,cite,s.title)).join('')+'</section>').join('')+footnotes()
  await renderDiagrams(container)
 }})
toolbar()
await drawTree()
await titlesReady
if(offline)await offline.edits.restoreWorkspace()
const params=new URLSearchParams(location.search),linkedDocument=params.get('doc')
if(linkedDocument){
 await navigate(linkedDocument,params.get('view')==='tree'?'tree':'wiki').catch(report)
 jumpToCase(params.get('ref')||(active!==linkedDocument?linkedDocument:null))
}

if(studio&&params.has('versions'))studio.history(params.get('versions'))
