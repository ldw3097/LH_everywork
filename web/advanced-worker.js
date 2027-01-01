// Optional offline search columns. Shared loads are independent of the
// quick-search cache and are released after two minutes of inactivity.
let advancedTitles,advancedEdits=new Map(),advancedSerial=0,advancedIdle
const advancedColumns=new Map()
function plainSearchText(raw){
 return raw.replace(/\x60{3}mermaid[^]*?\x60{3}/g,chart=>
   [...chart.matchAll(/^\s*acc(?:Title|Descr):[ \t]*(.+)$|"([^"\n]+)"/gm)].map(m=>m[1]||m[2]).join('\n'))
  .replace(/\[([^\]\n]+)\]\(doc:[\w-]+\)/g,'$1').replace(/\[\^[^\]\n]+\]/g,'')
  .replace(/<\/?(?:table|thead|tbody|tr|th|td)\b[^>]*>/gi,' ')
  .replace(/^[ \t]*(?:## |- )/gm,'').replaceAll('**','').replace(/\|/g,' ')
  .replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&amp;/g,'&').trim()
}
function advancedColumn(key){
 clearTimeout(advancedIdle)
 advancedIdle=setTimeout(()=>advancedColumns.clear(),120000)
 if(advancedColumns.has(key))return advancedColumns.get(key)
 const promise=(async()=>{
  const column=new Map(),manifest=await offlineManifest
  for(let i=0;i<manifest.advanced[key];i++){
   const rows=JSON.parse(await unpack('advanced-'+key+'-'+i))
   for(const [id,value] of rows)column.set(id,key==='body'?plainSearchText(value):value)
  }
  return column
 })().catch(error=>{advancedColumns.delete(key);throw error})
 advancedColumns.set(key,promise)
 return promise
}
async function advancedNeighbors(anchors){
 const links=await advancedColumn('links')
 const roots=new Set(anchors),connected=new Set()
 // Replace outgoing edges only. The opposite direction can remain even when
 // the edited document removes its own side of a relationship.
 function add(id,targets){
  for(const other of targets){
   if(roots.has(id)&&advancedEdits.get(other)!==null)connected.add(other)
   if(roots.has(other))connected.add(id)
  }
 }
 for(const [id,targets] of links)if(!advancedEdits.has(id))add(id,targets)
 for(const [id,page] of advancedEdits)if(page)add(id,page.links)
 connected.delete(anchors[0])
 return connected
}
async function searchAdvanced({text,scope,kinds,path,anchors,exclude,order,offset=0,countOnly=false}){
 const serial=++advancedSerial
 const lower=text.trim().toLowerCase()
 const terms=lower?lower.split(/\s+/):[]
 const omissions=exclude.trim().toLowerCase().split(/\s+/).filter(Boolean)
 const needText=terms.length||omissions.length
 const [body,source,connected]=await Promise.all([
  (omissions.length||terms.length&&(scope==='전체'||scope==='본문'))&&advancedColumn('body'),
  (omissions.length||terms.length&&(scope==='전체'||scope==='출처'))&&advancedColumn('source'),
  anchors&&advancedNeighbors(anchors)
 ])
 if(serial!==advancedSerial)return null
 const allowed=path&&new Set(path)
 let hits=[]
 function field(id,key,column){
  const page=advancedEdits.get(id)
  if(page)return key==='body'?plainSearchText(page.body):page.source
  return column.get(id)||''
 }
 function consider(id,kind,title){
  if(allowed&&!allowed.has(id)||connected&&!connected.has(id)||kinds.length&&!kinds.includes(kind))return
  let score=0,match='body'
  if(needText){
   const name=title.toLowerCase()
   const parts=[]
   if(omissions.length||scope==='전체'||scope==='제목')parts.push(['title',name,'제목'])
   if(body)parts.push(['body',field(id,'body',body).toLowerCase(),'본문'])
   if(source)parts.push(['source',field(id,'source',source).toLowerCase(),'출처'])
   for(const part of parts){
    part[1]=part[1].replace(/[^\S\n]+/g,'')
    if(omissions.some(t=>part[1].includes(t)))return
   }
   for(const term of terms){
    const part=parts.find(([,v,k])=>(scope==='전체'||scope===k)&&v.includes(term))
    if(!part)return
    score+=part[0]==='title'?10:part[0]==='body'?2:1
    if(part[0]!=='title')match=part[0]
   }
   if(terms.length&&(scope==='전체'||scope==='제목'))score+=name===lower?100:name.startsWith(lower)?5:0
  }
  hits.push({id,kind,title,score,match})
 }
 for(const [id,kind,title] of advancedTitles)if(!advancedEdits.has(id))consider(id,kind,title)
 for(const [id,page] of advancedEdits)if(page)consider(id,page.kind,page.title)
 if(countOnly)return {total:hits.length}
 const collate=new Intl.Collator('ko',{numeric:true})
 const types=['조직','업무','사업','규정','자료','용어','외부기관','기타']
 hits.sort((a,b)=>(order==='관련도순'?b.score-a.score:order==='구분순'?types.indexOf(a.kind)-types.indexOf(b.kind):0)||
  collate.compare(a.title,b.title))
 if(order==='관련도순'&&kinds.length>1&&hits.length){
  const first=new Set([hits[0],...kinds.map(k=>hits.find(h=>h.kind===k)).filter(Boolean)])
  hits=[...first,...hits.filter(h=>!first.has(h))]
 }
 const items=await Promise.all(hits.slice(offset,offset+20).map(async({id,match})=>{
  // For title and filter-only searches fetch just the visible introductions.
  const value=match==='body'&&!body&&!advancedEdits.has(id)?
   plainSearchText((await readOffline('archive-document',id)).offlinePage.body.split('\n')[0]):
   field(id,match,match==='source'?source:body)
  const lines=value.split(/\n+/)
  const line=lines.find(s=>terms.some(t=>s.replace(/\s/g,'').toLowerCase().includes(t)))||lines[0]||''
  const start=Math.max(0,Math.max(...terms.map(t=>line.toLowerCase().indexOf(t)))-48)
  return {id,source:match==='source',snippet:(start?'…':'')+line.slice(start,start+200)+(line.length>start+200?'…':'')}
 }))
 if(serial!==advancedSerial)return null
 return {total:hits.length,items}
}
