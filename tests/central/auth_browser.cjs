// Start an isolated authenticated instance and exercise the Worker in a second browser context.
const {chromium}=require('playwright')
const {spawn}=require('node:child_process')
const {createHash,randomBytes}=require('node:crypto')
const fs=require('node:fs'),os=require('node:os'),path=require('node:path')
const assert=require('node:assert/strict')
const {once}=require('node:events')
;(async()=>{
 const tmp=fs.mkdtempSync(path.join(os.tmpdir(),'lh-reader-'))
 const key=randomBytes(32).toString('hex')
 const file=path.join(tmp,'test-user.tsv')
 fs.writeFileSync(file,'test\t'+createHash('sha256').update('test:'+key).digest('hex')+'\n',{mode:0o600})
 const port=18791, url='http://127.0.0.1:'+port
 const p=spawn(process.env.EXE||'./target/release/everywork',['serve','data-server/everywork.db',String(port),file,'127.0.0.1:'+port])
 let browser
 try{
  const [msg]=await once(p.stdout,'data')
  assert.match(String(msg),/authenticated read-only/)
  browser=await chromium.launch({headless:true,executablePath:process.env.CHROME||undefined})
  const ctx=await browser.newContext({httpCredentials:{username:'test',password:key}})
  const tab=await ctx.newPage()
  const errors=[]
  tab.on('pageerror',e=>errors.push(e.message))
  await tab.goto(url)
  await tab.waitForSelector('.tree-node.root',{timeout:5000})
  let releaseBody
  const delayed=new Promise(resolve=>releaseBody=resolve)
  await tab.route('**/api/v1/documents/category_organization',async route=>{
   await delayed
   await route.continue()
  })
  await tab.click('[data-kind="1"]')
  await tab.waitForSelector('[data-key="folder:1:본사"]',{timeout:3000})
  assert.equal(await tab.locator('article h1').count(),0)
  releaseBody()
  await tab.waitForSelector('article h1')
  await tab.route('**/api/v1/documents/org_0037224',async r=>{
   await new Promise(resolve=>setTimeout(resolve,250))
   await r.continue()
  })
  let releaseSearch
  const pendingSearch=new Promise(resolve=>releaseSearch=resolve)
  await tab.route('**/api/v1/search?*',async route=>{
   await pendingSearch
   await route.continue()
  })
  await tab.fill('#query','주택품질안전처')
  const crumb=await tab.locator('[data-result="org_0037224"] small').innerText({timeout:3000})
  assert.match(crumb,/스마트건설안전본부/)
  releaseSearch()
  await tab.click('[data-result="org_0037224"]')
  await tab.click('#home')
  await tab.waitForTimeout(400)
  assert.equal(await tab.locator('article h1').count(),0)
  assert.equal(await tab.locator('.tree-node').count(),5)
  assert.equal(await tab.isVisible('#reader-panel'),false)
  assert.deepEqual(errors,[])
  console.log('Authenticated Chrome, WASM, reset while loading OK')
 }finally{
  await browser?.close()
  p.kill()
  fs.unlinkSync(file)
  fs.rmdirSync(tmp)
 }
})().catch(e=>{console.error(e);process.exitCode=1})
