// All connected files contribute revisions. Only the primary receives writes.
const journalFormat = 'lh-everywork-edits'
const journalVersion = 1
const localKinds = ['업무','조직','사업','규정','자료','용어','외부기관','기타']
const localUuid = () => crypto.randomUUID()
const localDocId = /^[a-zA-Z0-9_-]{1,128}$/
const localEmployee = /^[a-zA-Z0-9._-]{1,64}$/
const localDate = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(value) && Number.isFinite(Date.parse(value))
const localIdentifier = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/
function journalFilename(stamp){
 const alphabet='0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
 let code
 do{
  const bytes=crypto.getRandomValues(new Uint8Array(8))
  code=Array.from(bytes.filter(byte=>byte<252).slice(0,5),byte=>alphabet[byte%36]).join('')
 }while(code.length!==5||!/[0-9]/.test(code)||!/[A-Z]/.test(code))
 return stamp.slice(2,10).replaceAll('-','')+'_편집내역_'+code+'.json'
}

function newJournal(dataset) {
 return {format:journalFormat, version:journalVersion, dataset, id:localUuid(),
  createdAt:new Date().toISOString(), revisions:[]}
}
function journalText(record) {
 return JSON.stringify(record,null,2)+'\n'
}
function validateJournal(text,dataset,previousDatasets) {
 let data
 try{data=JSON.parse(text)}catch{throw Error('편집내역을 읽을 수 없습니다.')}
 if(data?.format!==journalFormat||data.version!==journalVersion||!localIdentifier.test(data.id)||
    !localDate(data.createdAt)||!Array.isArray(data.revisions))throw Error('LH 편집내역 파일 형식을 확인하세요.')
 // Convert only in memory. The normal conflict-checked save upgrades the file.
 const previous=previousDatasets.find(entry=>
  data.dataset?.release===entry.release&&data.dataset.fingerprint===entry.fingerprint)
 if(previous){
  if(previous.revisionOffset){
   for(const row of data.revisions){
    for(const key of ['revision','previous','target']){
     if(Number.isSafeInteger(row?.[key])&&row[key]>previous.maxRevision)row[key]+=previous.revisionOffset
    }
   }
  }
  data.dataset=dataset
 }
 if(data.dataset?.release!==dataset.release||data.dataset.fingerprint!==dataset.fingerprint){
  throw Error('이 기록은 다른 자료판에서 만든 파일입니다. 해당 자료판의 HTML을 여세요.')
 }
 return data
}

async function replaceJournalFile(handle,expected,text){
 // Keep the old file intact if validation, the write, or the commit fails.
 const stream=await handle.createWritable({mode:'exclusive'})
 try{
  const disk=await handle.getFile()
  if(await disk.text()!==expected){
   throw Error('편집내역이 다른 곳에서 수정되었습니다. 버전에서 폴더를 다시 읽으세요.')
  }
  await stream.write(text)
  await stream.close()
 }catch(error){
  await stream.abort().catch(()=>{})
  throw error
 }
}
function localizedSaveError(error){
 if(error.name==='AbortError')return '폴더 선택이 취소되었습니다.'
 if(error.name==='NotAllowedError'||error.name==='SecurityError')return '파일 쓰기가 허용되지 않았습니다. 파일 권한을 확인하세요.'
 if(error.name==='NoModificationAllowedError')return '다른 창에서 이 편집내역을 쓰고 있습니다. 잠시 뒤 다시 시도하세요.'
 return error.message||'편집내역을 저장하지 못했습니다.'
}

// Verify the inactive copy before removing the active file.
async function moveJournalToInactiveFolder(folder,file){
 const source=async()=>{
  const handle=await folder.getFileHandle(file.name)
  const disk=await handle.getFile()
  if(await disk.text()!==file.text)throw Error('편집내역이 변경되었습니다. 폴더를 다시 읽은 뒤 비활성화하세요.')
  return disk
 }
 const original=await source()
 const inactiveFolder=await folder.getDirectoryHandle('비활성',{create:true})
 let name=file.name
 for(;;){
  try{await inactiveFolder.getFileHandle(name)}
  catch(error){
   if(error.name==='NotFoundError')break
   if(error.name!=='TypeMismatchError')throw error
  }
  name=file.name.replace(/\.json$/i,'')+'_'+localUuid()+'.json'
 }
 const dest=await inactiveFolder.getFileHandle(name,{create:true})
 await replaceJournalFile(dest,'',original)
 const copy=await (await dest.getFile()).text()
 if(copy!==file.text)throw Error('비활성 폴더에 저장한 내용을 확인할 수 없어 원본을 유지했습니다.')
 // Recheck after writing in case another window saved in the meantime.
 await source()
 await folder.removeEntry(file.name)
}

function connectJournal({dataset,previousDatasets,prepare,apply,onManage}) {
 const panel=document.querySelector('#journal-template').content.firstElementChild.cloneNode(true)
 const errorBox=panel.querySelector('#journal-error')
 const folderButton=panel.querySelector('#journal-folder')
 const folderCreate=panel.querySelector('#journal-create')
 const folderRefresh=panel.querySelector('#journal-folder-refresh')
 const cancelRead=panel.querySelector('#journal-cancel')
 const folderStatus=panel.querySelector('#journal-folder-status')
 const setupTitle=panel.querySelector('#journal-setup-title')
 const files=new Map()
 let primaryId=null
 const folderKey='folder:'+dataset.fingerprint
 const folderPicker=window.isSecureContext&&typeof window.showDirectoryPicker==='function'
 let directory=null
 let folderRead=false
 let checkingFolder=null
 let reselectFolder=false
 let rememberedPrimary={}
 let handleDatabase
 let handleWrites=Promise.resolve()
 let busy=false
 // Race only individual, side-effect-free reads. A picker/handle can resolve
 // after cancellation. Its result must never reach loadDirectory or commit.
 async function bounded(task,ms,message,cancellable=false){
  let timer,show
  const limit=new Promise((_,reject)=>{
   timer=setTimeout(()=>reject(new DOMException(message,'TimeoutError')),ms)
   if(cancellable){
    show=setTimeout(()=>{cancelRead.hidden=false},500)
    cancelRead.onclick=()=>reject(new DOMException('불러오기를 취소했습니다.','AbortError'))
   }
  })
  try{return await Promise.race([task,limit])}
  finally{
   clearTimeout(timer)
   if(cancellable){
    clearTimeout(show)
    cancelRead.hidden=true
    cancelRead.onclick=null
   }
  }
 }
 const waitRead=(task,step,ms=12000)=>bounded(task,ms,
  step+' 응답이 없습니다. 다시 시도하거나 편집내역 폴더를 변경하세요.',true)
 const current=()=>files.get(primaryId)
 const canShowHistory=()=>folderRead
 let loadWarning=''
 const data=()=>current()?.record
 const exclusionKey=(id,fingerprint=dataset.fingerprint)=>'lh-offline-excluded:'+fingerprint+':'+id
 function excluded(id){
  try{
   for(const fingerprint of [dataset.fingerprint,...previousDatasets.map(entry=>entry.fingerprint)]){
    const value=localStorage.getItem(exclusionKey(id,fingerprint))
    if(value!==null)return value==='1'
   }
  }catch{}
  return false
 }
 function refresh(){
  const setup=!directory||!folderRead
  panel.dataset.setup=String(setup)
  setupTitle.textContent=!directory?'편집내역 파일을 저장할 폴더를 선택해주세요':
   !folderRead?'편집내역 폴더의 권한을 확인하세요':'연결된 편집내역 폴더'
  setupTitle.hidden=!setup
  folderButton.disabled=!folderPicker||busy
  folderButton.textContent=directory?'편집내역 폴더 변경':'폴더 선택'
  folderButton.classList.toggle('primary',setup&&!directory)
  folderCreate.hidden=!setup
  folderCreate.disabled=!folderPicker||busy
  folderRefresh.hidden=!directory
  folderRefresh.disabled=busy
  folderRefresh.textContent=busy?'불러오는 중…':'다시 읽기'
  folderRefresh.classList.toggle('primary',setup&&!!directory)
  folderStatus.hidden=!setup||folderPicker&&!directory
  folderStatus.textContent=!folderPicker?'편집내역을 연결하려면 폴더 선택을 지원하는 브라우저에서 지식백과를 여세요.':
   !directory?'':'‘다시 읽기’를 눌러 ‘'+directory.name.normalize('NFC')+'’ 폴더'+
   (reselectFolder||checkingFolder?'를 다시 선택하세요.':'의 읽기 권한을 허용하세요.')
 }
 function mount(container){
  errorBox.textContent=loadWarning
  errorBox.hidden=!loadWarning
  refresh()
  container.replaceChildren(panel)
 }
 function handleStore(){
  if(!handleDatabase)handleDatabase=new Promise((resolve,reject)=>{
   const request=indexedDB.open('lh-offline-primary',1)
   request.onupgradeneeded=()=>request.result.createObjectStore('files')
   request.onsuccess=()=>resolve(request.result)
   request.onerror=()=>reject(request.error)
  })
  return handleDatabase
 }
 function storeHandle(key,value){
  handleWrites=handleWrites.then(async()=>{
   const db=await handleStore()
   await new Promise((resolve,reject)=>{
    const tx=db.transaction('files','readwrite')
    const store=tx.objectStore('files')
    tx.oncomplete=resolve
    tx.onabort=()=>reject(tx.error)
    if(value)store.put(value,key)
    else store.delete(key)
   })
   return true
  }).catch(()=>false)
  // Remembering a handle is optional. A blocked IndexedDB transaction
  // must not keep the active folder or the version browser locked.
  return bounded(handleWrites,2000,'폴더 설정 저장 지연').catch(()=>false)
 }
 function rememberHandle(cleared){
  if(!folderPicker)return
  const selected=current()
  rememberedPrimary=selected?.handle?{id:primaryId,name:selected.name}:{cleared}
  return storeHandle(dataset.fingerprint,selected?.handle||cleared?rememberedPrimary:null)
 }
 async function readStoredHandle(key){
  const db=await handleStore()
  return new Promise((resolve,reject)=>{
   const request=db.transaction('files').objectStore('files').get(key)
   request.onsuccess=()=>resolve(request.result)
   request.onerror=()=>reject(request.error)
  })
 }
 async function restoreWorkspace(){
  if(!folderPicker)return
  try{
   const readWorkspace=key=>bounded(Promise.all([
    readStoredHandle(key),readStoredHandle('folder:'+key)
   ]),3000,'폴더 설정 확인 지연')
   let [saved,storedFolder]=await readWorkspace(dataset.fingerprint)
   for(const previous of previousDatasets){
    if(storedFolder)break
    ;[saved,storedFolder]=await readWorkspace(previous.fingerprint)
   }
   if(busy||directory)return
   const folder=storedFolder?.handle??storedFolder
   if(!folder)return
   directory=folder
   rememberedPrimary={id:saved?.id,name:saved?.handle?.name??saved?.name,cleared:saved?.cleared}
   // A pending browser permission check must not block either folder action.
   checkingFolder=folder
   refresh()
   let permission
   try{permission=await bounded(folder.queryPermission({mode:'read'}),3000,'폴더 권한 확인 지연')}
   catch{permission='denied'}
   if(checkingFolder!==folder||busy||directory!==folder||folderRead)return
   checkingFolder=null
   reselectFolder=permission==='denied'
   if(permission==='granted')await exclusive(()=>loadDirectory(folder,rememberedPrimary))
   else refresh()
  }catch(error){
   if(directory&&!folderRead){
    reselectFolder=true
    if(error.name==='TimeoutError'){
     loadWarning=error.message
     errorBox.textContent=loadWarning
     errorBox.hidden=false
    }
   }
   refresh()
  }
 }
 async function selectPrimary(connection,focus,cleared=false){
  primaryId=connection?.record.id??null
  await rememberHandle(cleared)
  refresh()
  if(panel.isConnected)await onManage(focus)
 }
 async function exclusive(action){
  if(busy)throw Error('편집내역 작업이 진행 중입니다.')
  busy=true
  refresh()
  try{return await action()}finally{busy=false;refresh()}
 }
 async function panelAction(action){
  if(busy)return
  errorBox.hidden=true
  try{await exclusive(action)}
  catch(error){
   if(error.name==='AbortError')return
   errorBox.textContent=localizedSaveError(error)
   errorBox.hidden=false
  }
 }
 function button(id,action){
  panel.querySelector('#'+id).onclick=()=>panelAction(action)
 }
 function folderButtonAction(id,action){
  button(id,async()=>{
   if(checkingFolder)reselectFolder=true
   checkingFolder=null
   try{await action()}
   catch(error){
    if(error.name==='AbortError')throw Error('편집내역 불러오기가 취소되었습니다. 다시 시도할 수 있습니다.')
    if(error.name==='TimeoutError'&&directory)reselectFolder=true
    if(id==='journal-folder-refresh'&&
       ['NotAllowedError','SecurityError','NotFoundError'].includes(error.name)){
     reselectFolder=true
     refresh()
     throw Error('폴더를 읽을 수 없습니다. ‘다시 읽기’로 기존 폴더를 선택하거나 ‘편집내역 폴더 변경’을 눌러주세요.')
    }
    if(error.name==='NotAllowedError'||error.name==='SecurityError'){
     throw Error('편집내역 폴더에 접근할 수 없습니다. 폴더 권한을 허용해 주세요.')
    }
    throw error
   }
  })
 }
 async function readConnection(handle){
  const file=await handle.getFile()
  const text=await file.text()
  return {record:validateJournal(text,dataset,previousDatasets),text,name:file.name,handle}
 }
 async function loadDirectory(folder,preferred={},remember=false){
  const former=current()
  const groups=new Map(),scanned=new Map(),warnings=[]
  const preferredName=id=>former?.record.id===id?former.name:preferred.id===id?preferred.name:null
  const entries=folder.values()[Symbol.asyncIterator]()
  for(;;){
   const {done,value:handle}=await waitRead(entries.next(),'폴더 목록을 읽는 중')
   if(done)break
   if(handle.kind!=='file'||!/\.json$/i.test(handle.name))continue
   try{
    const connection=await waitRead(readConnection(handle),handle.name+' 파일을 읽는 중')
    const id=connection.record.id
    connection.disabled=excluded(id)
    if(!groups.has(id))groups.set(id,[])
    groups.get(id).push(connection)
   }catch(error){
    if(['NotAllowedError','SecurityError','TimeoutError','AbortError'].includes(error.name))throw error
    if(handle.name.includes('편집내역')||handle.name.includes('편집기록'))warnings.push(handle.name+' — '+error.message)
   }
  }
  // A copied journal retains its ID and local revision numbers. Only a
  // strict extension of the same history can supersede an existing copy.
  function extendsHistory(longer,shorter){
   if(longer===shorter)return true
   const revisions=longer.record.revisions,prior=shorter.record.revisions
   return revisions.length>=prior.length&&prior.every((r,i)=>JSON.stringify(r)===JSON.stringify(revisions[i]))
  }
  function chooseCopy(id,copies){
   const wanted=copies.find(file=>file.name===preferredName(id))
   scanned.set(id,wanted?copies.find(file=>extendsHistory(file,wanted)):copies[0])
  }
  for(const [id,copies] of groups){
   copies.sort((a,b)=>b.record.revisions.length-a.record.revisions.length||
    Number(b.name===preferredName(id))-Number(a.name===preferredName(id))||a.name.localeCompare(b.name))
   chooseCopy(id,copies)
  }
  // Prepare the whole folder before replacing the active view. A damaged
  // file must not keep unrelated valid journals from loading.
  let prepared
  while(true){
   try{prepared=await waitRead(prepare(scanned),'편집내역을 확인하는 중',30000);break}
   catch(error){
    const bad=scanned.get(error.journalId)
    if(!bad)throw error
    warnings.push(bad.name+' — '+error.message)
    const copies=groups.get(error.journalId)
    copies.splice(copies.indexOf(bad),1)
    if(copies.length)chooseCopy(error.journalId,copies)
    else scanned.delete(error.journalId)
   }
  }
  let next=former&&scanned.get(former.record.id)
  if(!next)next=scanned.get(preferred.id)??[...scanned.values()].find(file=>file.name===preferred.name)
  if(!next&&!former&&!preferred.cleared&&!preferred.id&&!preferred.name&&scanned.size===1){
   const [id,only]=scanned.entries().next().value
   if(groups.get(id).length===1)next=only
  }
  for(const [id,chosen] of scanned){
   const copies=groups.get(id)
   if(copies.length===1)continue
   for(const other of copies)if(other!==chosen&&!extendsHistory(chosen,other)){
    warnings.push(other.name+' — '+chosen.name+' 파일과 식별자가 같고 내용이 달라 제외했습니다.')
   }
   // Reading a newer copy must not redirect future writes to another file.
   if(next===chosen&&copies.some(file=>file.name===preferredName(id)&&file!==chosen)){
    warnings.push(chosen.name+'에 추가된 판을 불러왔습니다. 메인 편집내역을 다시 지정하세요.')
    next=null
   }
  }
  if(next?.disabled)next=null
  loadWarning=warnings.join(' · ')
  files.clear()
  for(const [id,entry] of scanned)files.set(id,entry)
  directory=folder
  folderRead=true
  reselectFolder=false
  if(remember)await storeHandle(folderKey,{handle:folder})
  await apply(prepared)
  await selectPrimary(next,undefined,preferred.cleared)
 }
 async function ensurePermission(handle,mode){
  const options={mode}
  if(await bounded(handle.queryPermission(options),3000,'파일 권한을 확인할 수 없습니다. 다시 시도하세요.')==='granted')return
  if(await bounded(handle.requestPermission(options),12000,'쓰기 권한 요청에 응답이 없습니다. 다시 시도하세요.')!=='granted'){
   throw new DOMException('Permission denied','NotAllowedError')
  }
 }
 async function chooseFolder(){
  if(!folderPicker)throw Error('편집내역을 저장하려면 폴더 선택을 지원하는 브라우저에서 지식백과를 여세요.')
  const folder=await waitRead(window.showDirectoryPicker({id:'lh-everywork-edits',mode:'readwrite'}),'폴더 선택 창에서',45000)
  await loadDirectory(folder,{},true)
 }
 async function reconnectFolder(mode){
  const folder=await waitRead(window.showDirectoryPicker({id:'lh-everywork-edits',startIn:directory,mode}),'폴더 선택 창에서',45000)
  if(!await waitRead(directory.isSameEntry(folder),'기존 폴더를 확인하는 중'))throw Error('다른 폴더를 사용하려면 ‘편집내역 폴더 변경’을 눌러주세요.')
  await loadDirectory(folder,rememberedPrimary,true)
 }
 folderButtonAction('journal-folder',chooseFolder)
 folderButtonAction('journal-create',createJournal)
 folderButtonAction('journal-folder-refresh',async()=>{
  if(!directory)return
  if(reselectFolder||!folderRead&&!directory.requestPermission)return reconnectFolder('read')
  if(!folderRead){
   // Request from the click itself, before transient activation expires.
   // If the stored handle stalls, the next click opens a fresh picker.
   reselectFolder=true
   const permission=await waitRead(directory.requestPermission({mode:'read'}),'폴더 권한 요청에')
   if(permission!=='granted')throw new DOMException('Permission denied','NotAllowedError')
  }
  await loadDirectory(directory,rememberedPrimary)
 })
 async function createJournal(){
  const previous=current()
  checkingFolder=null
  if(!directory)await chooseFolder()
  else if(!folderRead||reselectFolder)await reconnectFolder('readwrite')
  else await ensurePermission(directory,'readwrite')
  // Only expose a journal after its initial JSON has been committed to disk.
  const record=newJournal(dataset),text=journalText(record)
  while(true){
   const name=journalFilename(record.createdAt)
   try{await directory.getFileHandle(name);continue}
   catch(error){
    if(error.name==='TypeMismatchError')continue
    if(error.name!=='NotFoundError')throw error
   }
   const handle=await directory.getFileHandle(name,{create:true})
   if((await handle.getFile()).size)continue
   await replaceJournalFile(handle,'',text)
   const connection={record,text,handle,name}
   files.set(record.id,connection)
   await selectPrimary(previous&&current()||connection,record.id)
   return
  }
 }
 function catalog(){
  return [...files].map(([id,file])=>({id,name:file.name,primary:id===primaryId,
   disabled:!!file.disabled,created:file.record.createdAt}))
 }
 async function deactivateJournal(id,file){
  await ensurePermission(directory,'readwrite')
  const remaining=new Map(files)
  remaining.delete(id)
  let prepared
  try{prepared=await prepare(remaining,true)}
  catch(error){
   const other=remaining.get(error.journalId)
   if(other)throw Error('‘'+other.name+'’에서 이 편집내역을 참조하고 있어 비활성화할 수 없습니다. '+error.message)
   throw error
  }
  try{await moveJournalToInactiveFolder(directory,file)}
  catch(error){
   if(error.name==='NotFoundError')throw Error('파일을 찾지 못했습니다. 폴더를 다시 읽어주세요.')
   if(error.name==='TypeMismatchError')throw Error('편집내역 폴더에 ‘비활성’과 같은 이름의 파일이 있습니다.')
   if(error.name==='AbortError')throw Error('비활성 폴더로 이동하지 못했습니다. 폴더를 다시 읽어주세요.')
   throw error
  }
  files.delete(id)
  const next=current()
  await apply(prepared)
  await selectPrimary(next,next?.record.id,!next)
 }
 function manage(action,id){
  return panelAction(async()=>{
   if(action==='new')return createJournal()
   const file=files.get(id)
   if(!file)throw Error('편집내역 폴더를 다시 읽어주세요.')
   if(action==='deactivate')return deactivateJournal(id,file)
   if(action==='clear-primary'&&id===primaryId)return selectPrimary(null,id,true)
   if(action==='primary'&&!file.disabled)return selectPrimary(file,id)
   if(action!=='enable'||!file.disabled)return
   const proposed=new Map(files)
   const updated={...file,disabled:false}
   proposed.set(id,updated)
   let prepared
   try{prepared=await prepare(proposed,true)}
   catch(e){
    const other=files.get(e.journalId)?.name
    throw Error((other?other+' — ':'')+e.message+' 연결된 편집내역의 적용 상태를 확인하세요.')
   }
   // Keep per-user visibility outside the shared revision files.
   await apply(prepared)
   files.set(id,updated)
   try{
    if(previousDatasets.some(entry=>localStorage.getItem(exclusionKey(id,entry.fingerprint))==='1'))
     localStorage.setItem(exclusionKey(id),'0')
    else localStorage.removeItem(exclusionKey(id))
   }catch{loadWarning='적용 상태를 이 브라우저에 저장할 수 없습니다.'}
   if(panel.isConnected)await onManage()
  })
 }
 async function permitWrite(){
  try{
   if(busy)throw Error('편집내역을 불러오는 중입니다. 잠시 뒤 다시 시도하세요.')
   const selected=current()
   if(!selected)return await exclusive(createJournal)
   await ensurePermission(selected.handle,'readwrite')
  }catch(error){throw Error(localizedSaveError(error))}
 }
 async function commit(revision){
  return exclusive(async()=>{
   const selected=current()
   if(!selected)throw Error('메인 편집내역을 먼저 선택하세요.')
   const record={...selected.record,revisions:[...selected.record.revisions,revision]}
   const proposed=new Map(files)
   proposed.set(record.id,{...selected,record})
   const prepared=await prepare(proposed)
   const text=journalText(record)
   if(!selected.handle)throw Error('편집내역 폴더를 연결하세요.')
   try{await replaceJournalFile(selected.handle,selected.text,text)}
   catch(error){throw Error(localizedSaveError(error))}
   files.set(record.id,{...selected,record,text})
   await apply(prepared)
   refresh()
  })
 }
 return {canShowHistory,catalog,manage,data,permitWrite,commit,mount,restoreWorkspace}
}
