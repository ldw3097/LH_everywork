const assert = require('node:assert/strict')
const fs = require('node:fs/promises')
const {tmpdir} = require('node:os')
const {join,resolve} = require('node:path')
const {pathToFileURL} = require('node:url')
const {randomUUID} = require('node:crypto')
const {chromium} = require('playwright')

async function test() {
 const [html,initial,sample] = process.argv.slice(2).map(file => resolve(file))
 const address = process.env.LH_OFFLINE_HTTP_FIXTURE || pathToFileURL(html).href
 const template = JSON.parse(await fs.readFile(initial,'utf8'))
 const scratch = await fs.mkdtemp(join(tmpdir(),'lh-folder-test-'))
 const folder = '편집내역'
 const empty = '빈 편집내역'
 const alpha = '첫 편집내역.json', beta = '둘째 편집내역.json'
 const fresh = () => ({...template,id:randomUUID(),revisions:[]})
 await fs.mkdir(join(scratch,folder))
 await fs.mkdir(join(scratch,empty))
 const json = (dir,name) => fs.readFile(join(scratch,dir,name),'utf8').then(JSON.parse)
 const write = (dir,name,value) => fs.writeFile(join(scratch,dir,name),JSON.stringify(value)+'\n')
 await write(folder,alpha,fresh())
 await write(folder,beta,fresh())
 await write(folder,'다른 자료판.json',{...fresh(),dataset:{...template.dataset,fingerprint:'bad'}})
 await fs.writeFile(join(scratch,folder,'설명.txt'),'편집내역이 아닌 파일')
 let folderToSelect = folder
 let pickerCalls = 0, savePickerCalls = 0, permissionRequests = 0
 let readGranted = true, writeGranted = true
 let denyRequest=false, holdCheck=false, releaseCheck, holdRequest=false, releaseRequest
 const browser = await chromium.launch({headless:true,executablePath:process.env.CHROME,args:['--disable-background-networking']})
 try {
  const context = await browser.newContext({offline:true,viewport:{width:1440,height:900}})
  if(process.env.LH_OFFLINE_HTTP_FIXTURE){
   await context.route(address,route=>route.fulfill({path:html,contentType:'text/html; charset=utf-8'}))
  }
  const page = await context.newPage()
  page.setDefaultTimeout(12000)
  const errors = []
  const requests = []
  page.on('pageerror',error => {console.error(error.message);errors.push(error.message)})
  page.on('request',request => {
   if(request.url()!==address&&/^https?:/.test(request.url()))requests.push(request.url())
  })
  await page.exposeFunction('testSelectDirectory',mode => {
   assert.ok(['read','readwrite'].includes(mode))
   pickerCalls++
   if(denyRequest)return false
   if(folderToSelect===null)return null
   readGranted=true
   if(mode==='readwrite')writeGranted=true
   return folderToSelect
  })
  await page.exposeFunction('testSavePicker',() => {savePickerCalls++})
  await page.exposeFunction('testFolderEntries',async dir => (
   await fs.readdir(join(scratch,dir),{withFileTypes:true})
  ).map(item => ({name:item.name,kind:item.isFile()?'file':'directory'})))
  await page.exposeFunction('testFolderPermission',(mode,request) => {
   if(!request&&holdCheck)return new Promise(resolve=>{releaseCheck=resolve})
   if(request){
    permissionRequests++
    if(holdRequest)return new Promise(resolve=>{releaseRequest=resolve})
    if(denyRequest)return 'denied'
    readGranted=true;writeGranted=true
   }
   return (mode==='readwrite'?writeGranted:readGranted)?'granted':'prompt'
  })
  await page.exposeFunction('testFolderFile',async (dir,name,create) => {
   const path=join(scratch,dir,name)
   try{await fs.access(path);return true}
   catch(error){if(error.code!=='ENOENT')throw error}
   if(!create)return false
   await fs.writeFile(path,'',{flag:'wx'})
   return true
  })
  await page.exposeFunction('testFolderRead',(dir,name) => fs.readFile(join(scratch,dir,name),'utf8'))
  await page.exposeFunction('testFolderWrite',(dir,name,text) => fs.writeFile(join(scratch,dir,name),text))
  await page.exposeFunction('testDeactivationFolder',async (dir,name)=>{
   assert.equal(name,'비활성')
   await fs.mkdir(join(scratch,dir,name),{recursive:true})
   return join(dir,name)
  })
  await page.exposeFunction('testRemoveJournal',async(dir,name)=>{
   assert.equal(dir,folder)
   assert.equal(name,beta)
   const original=await fs.readFile(join(scratch,dir,name))
   assert.deepEqual(await fs.readFile(join(scratch,dir,'비활성',name)),original)
   await fs.unlink(join(scratch,dir,name))
  })
  await page.addInitScript(() => {
   const permission=(options,request=false)=>window.testFolderPermission(options.mode,request)
   function file(dir,name){
    return {kind:'file',name,fixtureDir:dir,
     queryPermission:permission,requestPermission:options=>permission(options,true),
     async getFile(){return new File([await window.testFolderRead(dir,name)],name)},
     async createWritable({mode}){
      if(mode!=='exclusive')throw Error('expected an exclusive write')
      let contents
      return {async write(text){contents=text instanceof Blob?await text.text():text},async close(){await window.testFolderWrite(dir,name,contents)},async abort(){}}
     },
    }
   }
   function directory(dir){
    return {name:dir,kind:'directory',fixtureDir:dir,
     async getDirectoryHandle(name){return directory(await window.testDeactivationFolder(dir,name))},
     removeEntry:name=>window.testRemoveJournal(dir,name),
     async isSameEntry(other){return other.fixtureDir===dir},
     queryPermission:permission,requestPermission:options=>permission(options,true),
     async *values(){
      for(const item of await window.testFolderEntries(dir))yield item.kind==='file'?file(dir,item.name):directory(item.name)
     },
     async getFileHandle(name,options){
      if(!await window.testFolderFile(dir,name,options?.create))throw new DOMException('missing','NotFoundError')
      return file(dir,name)
     },
    }
   }
   window.showDirectoryPicker=async({mode,startIn})=>{
    if(mode==='read'&&(!startIn||!navigator.userActivation.isActive))throw Error('reselection requires the original folder and a click')
    const picked=await window.testSelectDirectory(mode)
    if(picked===false)throw new DOMException('Denied','NotAllowedError')
    if(picked===null)throw new DOMException('Cancelled','AbortError')
    return directory(picked)
   }
   window.showSaveFilePicker=async()=>{
    await window.testSavePicker()
    throw Error('a connected folder should bypass the save picker')
   }
   window.showOpenFilePicker=async()=>{throw Error('expected directory loading')}
   // Run real IndexedDB transactions while substituting handles for the headless picker.
   const put=IDBObjectStore.prototype.put
   IDBObjectStore.prototype.put=function(value,key){
    if(value?.fixtureDir)value={testDirectory:value.fixtureDir}
    else if(value?.handle?.kind==='directory')value={testDirectory:value.handle.fixtureDir,path:value.path}
    else if(value?.handle?.fixtureDir)value={testFile:[value.handle.fixtureDir,value.handle.name],id:value.id}
    return put.call(this,value,key)
   }
   const descriptor=Object.getOwnPropertyDescriptor(IDBRequest.prototype,'result')
   Object.defineProperty(IDBRequest.prototype,'result',{...descriptor,get(){
    const value=descriptor.get.call(this)
    if(value?.testDirectory){
     const handle=directory(value.testDirectory)
     return Object.hasOwn(value,'path')?{handle,path:value.path}:handle
    }
    if(value?.testFile)return {id:value.id,handle:file(...value.testFile)}
    return value
   }})
  })
  async function versions(){
   await page.click('#versions')
   await page.waitForSelector('#journal-folder')
  }
  async function folderStatus(expected){
   await page.waitForFunction(text=>document.querySelector('#journal-folder-status')?.textContent.includes(text),expected)
  }
  async function checkFolder(){
   await page.waitForSelector('#journal-panel[data-setup=false] #journal-folder-refresh:enabled')
   assert.equal(await page.locator('#journal-folder-path,#journal-path-dialog').count(),0)
   assert.deepEqual(await page.locator('.journal-folder button:visible').allInnerTexts(),['편집내역 폴더 변경','다시 읽기'])
  }
  async function listed(count){
   await page.waitForFunction(n=>document.querySelectorAll('#journal-files li:not(#journal-status)[data-journal-id]').length===n,count)
  }
  async function primary(name){
   await page.waitForFunction(text=>document.querySelector('#journal-status span')?.title===text,name)
  }
  async function noPrimary(){
   await page.waitForFunction(()=>document.querySelector('#journal-files [data-journal-id]')&&!document.querySelector('#journal-status'))
   assert.equal(await page.locator('#journal-files ~ small').count(),0)
  }
  async function publish() {
   await page.click('#publish')
   await page.waitForSelector('#workbench',{state:'hidden'})
  }
  const search=async(text,id)=>{
   await page.fill('#query',text)
   await page.click('[data-result="'+id+'"]')
   await page.waitForSelector('#document h1')
  }
  await page.goto(address)
  await page.waitForFunction(()=>document.querySelectorAll('.tree-node').length===5)
  await page.setViewportSize({width:730,height:977})
  await versions()
  assert.equal(await page.innerText('#journal-setup-title'),'편집내역 파일을 저장할 폴더를 선택해주세요')
  assert.equal(await page.innerText('#journal-folder'),'폴더 선택')
  assert.equal(await page.isVisible('#journal-folder-status'),false)
  assert.equal(await page.locator('#workbench h2:text-is("버전")').count(),0)
  assert.equal(await page.isVisible('#version-history'),false)
  assert.equal(await page.innerText('#journal-create'),'새 편집내역')
  const centered=await page.locator('.journal-folder .row').evaluate(row=>{
   const box=row.getBoundingClientRect()
   return Math.abs(box.left+box.width/2-innerWidth/2)<12
  })
  assert.ok(centered)
  const gap=await page.locator('#workbench .sheet').evaluate(sheet=>
   sheet.getBoundingClientRect().top-sheet.parentElement.getBoundingClientRect().top)
  assert.ok(gap>=0&&gap<=36,'the sheet starts directly below the menu')
  assert.equal(await page.locator('#journal-open,#journal-import,#journal-input').count(),0)
  assert.equal(await page.isVisible('#journal-new'),false)
  await page.click('#journal-folder')
  await checkFolder()
  await page.reload()
  await versions()
  await listed(2)
  await checkFolder()
  const rowText=await page.locator('.journal-folder').innerText()
  assert.doesNotMatch(rowText,/불러옴|제외|연결된 편집내역/)
  assert.equal(await page.innerText('#journal-folder-refresh'),'다시 읽기')
  await listed(2)
  if(sample){
   await fs.copyFile(sample,join(scratch,folder,'위례 예시.json'))
   await page.click('#journal-folder-refresh')
   await listed(3)
   await noPrimary()
   await page.click('#journal-files [title="위례 예시.json"]')
   await page.waitForSelector('#changes .change')
   assert.match(await page.innerText('#changes'),/위례 택지개발지구/)
   await page.fill('#version-filter','위례')
   await page.click('#changes .title')
   await page.waitForSelector('#changes [data-origin="0"]')
   assert.equal(await page.locator('#changes tr').count(),2)
   assert.equal(await page.innerText('#changes .is-current'),'현재')
   await page.click('#changes [data-origin="0"]')
   assert.equal(await page.innerText('.version-heading h2'),'위례 예시')
   assert.equal(await page.locator('#version-back').count(),0)
   await page.click('[data-tab="doc"]')
   await page.waitForSelector('#changes [data-origin="0"]')
   await page.click('[data-tab="files"]')
   assert.equal(await page.inputValue('#version-filter'),'위례')
   assert.equal(await page.locator('#journal-files li').count(),1)
   await page.fill('#version-filter','')
   await page.click('#wiki')
   await search('위례 택지개발지구','wirye')
   assert.match(await page.innerText('#document'),/시군구별 위치/)
   assert.equal(await page.locator('#doc-links li').count(),7)
   assert.equal(await page.innerText('#page-versions'),'버전')
   await page.click('#page-versions')
   await page.waitForSelector('#versions[aria-pressed=true]')
   await page.waitForSelector('#version-docs [data-item="wirye"][aria-current=true]')
   const choices=page.locator('.doc-table [data-view]')
   await choices.nth(1).waitFor()
   assert.equal(await choices.count(),2)
   assert.match(await choices.first().innerText(),/현재/)
   assert.match(await choices.last().innerText(),/최초 배포본/)
   await choices.last().click()
   await page.click('#view-in-wiki')
   await page.waitForSelector('#document h2:text-is("위치와 규모")')
   assert.equal(await page.locator('#doc-links [data-cite]').count(),7)
   assert.match(await page.innerText('#toc'),/위치와 규모/)
   assert.ok(await page.isVisible('#past-revision'))
   assert.equal(await page.locator('#latest-page').count(),0)
   assert.equal(await page.innerText('#apply-version'),'이 버전 적용')
   const apply=await page.locator('#apply-version').boundingBox()
   const versionsButton=await page.locator('#page-versions').boundingBox()
   assert.ok(apply.x>versionsButton.x+versionsButton.width&&Math.abs(apply.y-versionsButton.y)<1)
   assert.equal(await page.locator('#apply-version').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(0, 85, 162)')
   assert.ok(!await page.isVisible('#edit-page'))
   await page.waitForSelector('#document svg')
   assert.ok(await page.locator('#document .footnote').count())
   await page.click('#page-versions')
   await page.waitForSelector('#version-docs [data-item="wirye"][aria-current=true]')
   await choices.first().click()
   await page.click('#view-in-wiki')
   await page.waitForSelector('#document h2:text-is("시군구별 위치")')
   assert.ok(!await page.isVisible('#apply-version'))
   assert.ok(await page.isVisible('#edit-page'))
   await page.click('#wiki-back')
   await page.waitForSelector('#document h2:text-is("위치와 규모")')
   await page.click('#switch')
   await page.waitForSelector('#document h2:text-is("시군구별 위치")')
   assert.ok(!await page.isVisible('#page-versions'))
   await versions()
   await fs.rename(join(scratch,folder,'위례 예시.json'),join(scratch,'위례 예시.json'))
   await page.click('#journal-folder-refresh')
   await listed(2)
  }
  assert.equal(await page.locator('#journal-folder-open').count(),0)
  const aligned=await page.locator('.journal-folder').evaluate(row=>{
   const [change,read]=[...row.querySelectorAll('button:not([hidden])')].map(b=>b.getBoundingClientRect())
   return change.left-row.getBoundingClientRect().left<12&&
    Math.abs(change.top-read.top)<4&&change.right<=read.left
  })
  assert.ok(aligned,'folder buttons share a left-aligned row')
  await page.setViewportSize({width:1440,height:900})
  await page.click('#journal-files [title="'+alpha+'"]')
  await page.click('[data-journal-action="primary"]')
  await primary(alpha)
  await page.click('#version-sort-toggle')
  await page.click('#version-sort [value="name"]')
  await page.click('#version-sort [value="asc"]')
  await page.keyboard.press('Escape')
  assert.equal(await page.isVisible('#version-sort'),false)
  assert.equal(await page.getAttribute('#journal-files li:first-child span','title'),alpha)
  await page.click('[data-journal-action="clear-primary"]')
  await noPrimary()
  await listed(2)
  const order=()=>page.locator('#journal-files li span').evaluateAll(items=>items.map(item=>item.title))
  const names=[alpha,beta].sort((a,b)=>a.localeCompare(b,'ko'))
  assert.deepEqual(await order(),names)
  await page.click('#version-sort-toggle')
  await page.click('#version-sort [value="desc"]')
  assert.deepEqual(await order(),names.reverse())
  await page.click('#version-sort [value="date"]')
  await page.click('#version-sort-toggle')
  await page.click('[data-journal-action="primary"]')
  await primary(alpha)
  await page.click('#journal-files [title="'+beta+'"]')
  const beforeDeactivation=await json(folder,beta)
  await page.click('[data-journal-action="deactivate"]')
  assert.equal(await page.innerText('#deactivate-file'),beta)
  assert.match(await page.innerText('#deactivate-info'),/비활성/)
  await page.click('#journal-deactivate [value="cancel"]')
  assert.deepEqual(await json(folder,beta),beforeDeactivation)
  await page.click('[data-journal-action="deactivate"]')
  await page.click('#journal-deactivate [value="deactivate"]')
  await listed(0)
  await primary(alpha)
  assert.deepEqual(await json(join(folder,'비활성'),beta),beforeDeactivation)
  await fs.rename(join(scratch,folder,'비활성',beta),join(scratch,folder,beta))
  await page.click('#journal-folder-refresh')
  await listed(1)
  await page.waitForSelector('#version-history')
  await page.click('#wiki')
  await search('위례 택지개발지구','wirye')
  await page.setViewportSize({width:730,height:977})
  await page.click('#edit-page')
  await page.waitForSelector('#markdown-body')
  assert.equal(await page.locator('#page-kind,#expand-links').count(),0)
  assert.equal(await page.innerText('#parent-row'),await page.innerText('#pick-parent'))
  const pathBox=await page.locator('#pick-parent').boundingBox()
  const titleBox=await page.locator('#page-title').boundingBox()
  assert.ok(pathBox.y+pathBox.height<=titleBox.y&&Math.abs(pathBox.x-titleBox.x)<2)
  assert.equal(await page.isVisible('#relation-rows'),false)
  assert.equal(await page.isVisible('#add-edge'),false)
  await page.click('#toggle-links')
  assert.ok(await page.isVisible('#add-edge'))
  await page.click('#toggle-links')
  assert.equal(await page.isVisible('#add-edge'),false)
  await page.click('#toggle-links')
  assert.equal(await page.locator('#relation-rows .edge [data-label]').count(),7)
  const claim=page.locator('[data-from="wiryeTeam"] [data-label]').last()
  assert.equal(await claim.inputValue(),'에 공개 분장 업무가 있음')
  await claim.fill('에 문서별로 관리하는 관계가 있음')
  await page.click('[data-from="org_0037267"] [data-remove]')
  const before=await page.inputValue('#markdown-body')
  await page.fill('#markdown-body','폴더자동연결 검증 문장이다.\n\n'+before)
  await publish()
  await page.setViewportSize({width:1440,height:900})
  const firstPage=(await json(folder,alpha)).revisions[0].page
  assert.equal(firstPage.relations.length,6)
  assert.ok(firstPage.relations.every(r=>!r.reverse))
  assert.equal(await page.locator('#doc-links li').count(),6)
  assert.match(await page.locator('#doc-links').textContent(),/문서별로 관리하는 관계/)
  await search('위례사업팀','wiryeTeam')
  assert.match(await page.locator('#doc-links').textContent(),/에서 아래 분장 업무를 맡음/)
  assert.doesNotMatch(await page.locator('#doc-links').textContent(),/문서별로 관리하는 관계/)
  await search('위례 택지개발지구','wirye')
  assert.equal((await json(folder,alpha)).revisions.length,1)
  assert.equal((await json(folder,beta)).revisions.length,0)

  // Another editor starts at the same archive revision, in a separate file.
  const imported=fresh()
  const latest=structuredClone((await json(folder,alpha)).revisions[0])
  latest.stamp=new Date(Date.parse(latest.stamp)+1000).toISOString()
  latest.summary='별도 파일의 위례 수정'
  latest.token=randomUUID()
  latest.page.body=latest.page.body.replace('폴더자동연결','외부편집반영')
  imported.revisions.push(latest)
  await write(folder,'실행 중 추가된 내역.json',imported)
  await versions()
  await page.click('#journal-folder-refresh')
  await listed(2)
  await primary(alpha)
  await page.click('#journal-files [title="실행 중 추가된 내역.json"]')
  await page.click('#changes .title')
  await page.waitForSelector('#changes .change:nth-child(3)')
  assert.match(await page.innerText('#changes'),/별도 파일의 위례 수정/)
  const boxes=page.locator('.compare')
  const checked=()=>boxes.evaluateAll(items=>items.map(box=>box.checked))
  assert.equal(await page.innerText('#compare'),'선택한 버전 비교')
  assert.deepEqual(await checked(),[true,true,false])
  await boxes.nth(2).click()
  assert.deepEqual(await checked(),[false,true,true])
  await boxes.nth(0).click()
  assert.deepEqual(await checked(),[true,false,true])
  await boxes.nth(1).click()
  assert.deepEqual(await checked(),[true,true,false])
  await boxes.nth(0).click()
  assert.ok(await page.isDisabled('#compare'))
  await page.click('#changes [data-view="0"]')
  await page.waitForSelector('#comparison article p:has-text("외부편집반영")')
  // A file excluded by a previous build must remain recoverable.
  await page.evaluate(key=>localStorage.setItem(key,'1'),'lh-offline-excluded:'+template.dataset.fingerprint+':'+imported.id)
  await page.reload()
  await versions()
  await checkFolder()
  await page.waitForSelector('#journal-files li:has-text("미적용")')
  await page.click('#wiki')
  await search('폴더자동연결','wirye')
  assert.doesNotMatch(await page.innerText('#document'),/외부편집반영/)
  await page.click('#page-versions')
  await page.waitForSelector('.doc-table [data-view]')
  assert.equal(await page.locator('.doc-table [data-view]').count(),3)
  await page.click('.doc-table [data-view="0"]')
  assert.match(await page.innerText('#changes'),/미적용/)
  assert.equal(await page.isVisible('#view-in-wiki'),false)
  await versions()
  await page.click('#journal-files [title="실행 중 추가된 내역.json"]')
  await page.click('[data-journal-action="enable"]')
  await page.waitForSelector('[data-journal-action="primary"]')
  assert.deepEqual(await json(folder,'실행 중 추가된 내역.json'),imported)
  await page.click('#wiki')
  await search('외부편집반영','wirye')
  assert.doesNotMatch(await page.innerText('#document'),/폴더자동연결/)
  assert.match(await page.locator('#doc-links').textContent(),/문서별로 관리하는 관계/)
  await page.reload()
  await versions()
  await checkFolder()
  await primary(alpha)
  await listed(2)
  assert.equal(pickerCalls,1)
  await page.click('#wiki')
  await search('외부편집반영','wirye')
  assert.match(await page.innerText('#document'),/외부편집반영/)
  await versions()
  await fs.rename(join(scratch,folder,'실행 중 추가된 내역.json'),join(scratch,'외부.json'))
  await page.click('#journal-folder-refresh')
  await listed(1)
  await page.click('#wiki')
  await search('폴더자동연결','wirye')
  assert.match(await page.innerText('#document'),/폴더자동연결/)
  await write(folder,'실행 중 추가된 내역.json',imported)
  await versions()
  await page.click('#journal-folder-refresh')
  await listed(2)
  await versions()
  await page.click('#journal-new')
  await listed(3)
  const added=(await fs.readdir(join(scratch,folder))).find(name=>/^\d{6}_편집내역_[A-Z0-9]{5}\.json$/.test(name))
  assert.ok(added)
  assert.deepEqual((await json(folder,added)).revisions,[])
  assert.doesNotMatch(await page.innerText('#journal-files'),/저장 전/)
  await primary(alpha)

  readGranted=false
  writeGranted=false
  await page.reload()
  await versions()
  await folderStatus('읽기 권한을 허용하세요')
  assert.equal(await page.isVisible('#version-history'),false)
  assert.equal(await page.innerText('#journal-setup-title'),'편집내역 폴더의 권한을 확인하세요')
  for(const selector of ['#journal-folder','#journal-folder-refresh']){
   assert.ok(await page.isVisible(selector)&&await page.isEnabled(selector))
  }
  await page.click('#journal-folder-refresh')
  await checkFolder()
  await listed(3)
  await primary(alpha)
  assert.equal(permissionRequests,1)
  assert.equal(pickerCalls,1)

  // A denied request can be retried with a fresh handle for the same folder.
  readGranted=false
  denyRequest=true
  await page.reload()
  await versions()
  await folderStatus('읽기 권한을 허용하세요')
  await page.click('#journal-folder-refresh')
  await page.waitForSelector('#journal-error:has-text("폴더를 읽을 수 없습니다")')
  assert.equal(permissionRequests,2)
  denyRequest=false
  folderToSelect=null
  await page.click('#journal-folder-refresh')
  await page.waitForSelector('#journal-error:has-text("취소되었습니다")')
  folderToSelect=empty
  await page.click('#journal-folder-refresh')
  await page.waitForSelector('#journal-error:has-text("다른 폴더")')
  assert.ok(await page.isEnabled('#journal-folder'))
  assert.ok(await page.isEnabled('#journal-folder-refresh'))
  assert.equal(pickerCalls,3)
  assert.equal(await page.isVisible('#version-history'),false)
  folderToSelect=folder
  await page.click('#journal-folder-refresh')
  await checkFolder()
  await listed(3)
  await primary(alpha)
  assert.equal(pickerCalls,4)

  // A stalled permission prompt must release all buttons. A late grant may
  // not resume the abandoned folder read. The next click uses the picker.
  readGranted=false
  holdRequest=true
  await page.reload()
  await versions()
  await folderStatus('읽기 권한을 허용하세요')
  await page.evaluate(()=>{
   const schedule=window.setTimeout
   window.setTimeout=(fn,ms,...args)=>schedule(fn,ms===12000?850:ms,...args)
  })
  await page.click('#journal-folder-refresh')
  await page.waitForSelector('#journal-cancel:visible')
  await page.waitForSelector('#journal-error:has-text("응답이 없습니다")')
  for(const selector of ['#journal-folder','#journal-folder-refresh','#journal-create']){
   assert.ok(await page.isEnabled(selector))
  }
  assert.equal(await page.innerText('#journal-folder-refresh'),'다시 읽기')
  holdRequest=false
  releaseRequest('granted')
  await page.click('#journal-folder-refresh')
  await checkFolder()
  await listed(3)
  assert.equal(pickerCalls,5)
  assert.equal(permissionRequests,3)

  // A picker can also remain pending indefinitely in embedded browsers.
  await page.evaluate(()=>{
   const original=window.showDirectoryPicker
   window.showDirectoryPicker=()=>new Promise(resolve=>{
    window.finishLatePicker=resolve
    window.showDirectoryPicker=original
   })
  })
  await page.click('#journal-folder')
  await page.click('#journal-cancel')
  await page.waitForSelector('#journal-error:has-text("취소되었습니다")')
  await page.evaluate(()=>window.finishLatePicker({name:'취소한 폴더',async *values(){}}))
  await checkFolder()
  await listed(3)
  await primary(alpha)

  // Timing out partway through a scan must leave the previous list intact.
  await page.evaluate(()=>{
   const read=File.prototype.text
   File.prototype.text=function(){
    File.prototype.text=read
    return new Promise(resolve=>{window.finishLateRead=()=>resolve(read.call(this))})
   }
  })
  await page.click('#journal-folder-refresh')
  await page.waitForSelector('#journal-error:has-text("파일을 읽는 중")')
  await checkFolder()
  await listed(3)
  await primary(alpha)
  await page.evaluate(()=>window.finishLateRead())
  await page.click('#journal-folder-refresh')
  await checkFolder()
  await listed(3)
  assert.equal(pickerCalls,6)

  // A delayed startup permission check must not lock the folder switch or
  // replace the new directory if the old check subsequently succeeds.
  holdCheck=true
  readGranted=false
  await page.reload()
  await versions()
  await folderStatus('다시 선택하세요')
  assert.equal(typeof releaseCheck,'function')
  holdCheck=false
  denyRequest=false
  folderToSelect=empty
  await page.click('#journal-folder')
  await checkFolder()
  assert.equal(pickerCalls,7)
  assert.equal(permissionRequests,3)
  releaseCheck('granted')
  await page.waitForSelector('#journal-new')
  await page.click('#wiki')
  await search('위례 택지개발지구','wirye')
  assert.doesNotMatch(await page.innerText('#document'),/폴더자동연결|외부편집반영/)
  await page.click('#home')
  await page.locator('[data-kind="0"]').click({button:'right'})
  await page.click('#create-child')
  await page.fill('#page-title','연결 폴더 새 문서')
  await page.fill('#markdown-body','빈 폴더에 편집내역을 만들었다.')
  await publish()
  const [created] = await fs.readdir(join(scratch,empty))
  assert.match(created,/^\d{6}_편집내역_[A-Z0-9]{5}\.json$/)
  assert.equal((await json(empty,created)).revisions[0].page.title,'연결 폴더 새 문서')
  await page.click('#home')
  await page.locator('[data-kind="4"]').click({button:'right'})
  await page.click('#create-child')
  assert.equal(await page.innerText('#pick-parent'),'자료')
  await page.fill('#page-title','자료 하위 문서 검증')
  await page.fill('#markdown-body','새 자료입니다.')
  await publish()
  const resource=(await json(empty,created)).revisions.at(-1)
  assert.equal(resource.page.kind,'자료')
  assert.equal(resource.page.parent,'kind:4')
  await page.click('#wiki')
  await page.click('#edit-page')
  await page.click('#pick-parent')
  await page.fill('.wiki-picker[open] input','folder:4:서식')
  await page.click('.choices [data-value="folder:4:서식"]')
  await publish()
  assert.match(await page.innerText('#crumb'),/자료.*서식/)
  assert.equal((await json(empty,created)).revisions.at(-1).page.parent,'folder:4:서식')
  // A new subproject has no source citation. Both parent and child must
  // remain navigable after the file is saved.
  await page.click('#home')
  await search('위례 택지개발지구','wirye')
  await page.click('.tree-node.picked',{button:'right'})
  await page.click('#create-child')
  await page.fill('#page-title','위례 하위 과업 검증')
  await page.fill('#markdown-body','임시 폴더의 과업이다.')
  await publish()
  const child=(await json(empty,created)).revisions.at(-1).id
  await page.click('#crumb [data-ancestor="wirye"]')
  const subproject=page.locator('#document [data-related="'+child+'"]')
  await subproject.waitFor()
  assert.equal(await subproject.locator('small').innerText(),'과업')
  await subproject.click()
  await page.waitForSelector('#document h1:text-is("위례 하위 과업 검증")')
  await page.click('#wiki')
  await page.click('#edit-page')
  await page.click('#pick-parent')
  await page.fill('.wiki-picker[open] input','wirye')
  await page.click('.choices [data-value="wirye@경기도/하남시/택지조성"]')
  await publish()
  assert.match(await page.innerText('#crumb'),/하남시.*위례 택지개발지구/)
  await search('주택품질안전처','org_0037224')
  await page.click('#edit-page')
  await page.click('#pick-parent')
  await page.fill('.wiki-picker[open] input','org_team_eb3629c09613')
  assert.equal(await page.locator('.choices [data-value="org_team_eb3629c09613"]').count(),0)
  await page.click('.wiki-picker[open] form button')
  await page.fill('#page-title','새이름가상조직')
  await publish()
  await search('새이름가상조직','org_team_eb3629c09613')
  assert.match(await page.innerText('#crumb'),/새이름가상조직/)
  // Copies of a file share an ID. Detect a strict extension even with
  // the old primary present, without writing to a backup by surprise.
  const full=await json(empty,created)
  const shorter={...full,revisions:full.revisions.slice(0,-1)}
  const newer='새 편집내역.json'
  await write(empty,created,shorter)
  await write(empty,newer,full)
  await versions()
  await page.click('#journal-folder-refresh')
  await page.waitForSelector('#journal-error:has-text("메인 편집내역을 다시 지정")')
  await noPrimary()
  await page.reload()
  await versions()
  await checkFolder()
  await noPrimary()
  await page.click('#wiki')
  await search('새이름가상조직','org_team_eb3629c09613')
  await search('위례 하위 과업 검증',child)
  assert.match(await page.innerText('#crumb'),/하남시.*위례 택지개발지구/)
  await versions()
  await page.click('#journal-files [title="'+newer+'"]')
  await page.click('[data-journal-action="primary"]')
  await primary(newer)
  const fork=structuredClone(full)
  fork.revisions.at(-1).page.title='별도 수정'
  await write(empty,created,fork)
  await page.click('#journal-folder-refresh')
  await page.waitForSelector('#journal-error:has-text("식별자가 같고 내용이 달라")')
  await primary(newer)
  assert.deepEqual(await json(empty,created),fork)
  assert.deepEqual(await json(empty,newer),full)
  const broken={...full,revisions:[...full.revisions,{}]}
  await write(empty,created,broken)
  await page.click('#journal-folder-refresh')
  await page.waitForSelector('#journal-error:has-text("판 정보")')
  await primary(newer)
  await page.click('#wiki')
  await search('새이름가상조직','org_team_eb3629c09613')
  assert.equal(savePickerCalls,0)
  assert.deepEqual(errors,[])
  assert.deepEqual(requests,[])
  console.log('Offline journal folders: remembered folder, reload, permission recovery, primary and both creation paths verified')
 } finally {
  await browser.close()
  await fs.rm(scratch,{recursive:true})
 }
}

test().catch(error=>{console.error(error);process.exitCode=1})
