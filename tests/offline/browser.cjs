const assert = require('node:assert/strict')
const {resolve} = require('node:path')
const {pathToFileURL} = require('node:url')
const {chromium} = require('playwright')

async function test() {
 const browser = await chromium.launch({
  executablePath: process.env.CHROME,
  headless: true,
  args: ['--disable-background-networking', '--disable-extensions'],
 })
 try {
  const context = await browser.newContext({offline: true, viewport: {width: 1440, height: 900}})
  const html = resolve(process.argv[2] || 'dist/LH-업무백과.html')
  const fixture = process.env.LH_OFFLINE_HTTP_FIXTURE
  if (fixture) await context.route(fixture + '**', route =>
   route.fulfill({path:html,contentType:'text/html; charset=utf-8'}))
  const page = await context.newPage()
  const errors = []
  const externalRequests = []
  page.setDefaultTimeout(10000)
  page.on('pageerror', error => { errors.push(error.message); console.error(error.message) })
  page.on('console', memo => { if (memo.type() === 'error') console.error(memo.text().slice(0, 500)) })
  page.on('request', request => {
   if (/^https?:/i.test(request.url()) && !(fixture && request.isNavigationRequest() && request.url().startsWith(fixture))) externalRequests.push(request.url())
  })
  await page.addInitScript(() => {
   window.archiveRequests = []
   window.archiveSearch = {}
   const post = Worker.prototype.postMessage
   Worker.prototype.postMessage = function (message, ...args) {
    if (message.archiveBlock) window.archiveRequests.push(message.archiveBlock)
    if (message.op === 'archive-search') {
     const record = ({data}) => {
      if (data.id !== message.id) return
      this.removeEventListener('message', record)
      window.archiveSearch[message.input.value] = data.result
     }
     this.addEventListener('message', record)
    }
    return post.call(this, message, ...args)
   }
  })
  const file = fixture ? new URL(fixture) : pathToFileURL(html)
  const started = performance.now()
  await page.goto(file.href)
  await page.waitForFunction(() => document.querySelectorAll('.tree-node').length === 5)
  console.log('Offline tree ready in', Math.round(performance.now() - started), 'ms')
  assert.equal(await page.locator('.menu button').getByText('AI', {exact: true}).count(), 0)
  const blocks = () => page.evaluate(() => window.archiveRequests)
  assert.deepEqual((await blocks()).sort(), ['index', 'manifest'])
  assert.equal(await page.innerText('[data-kind="4"]'), '자료')
  assert.equal(await page.innerText('[data-branch="kind:4"]'), '10902')
  await page.click('[data-branch="kind:4"]')
  await page.waitForSelector('[data-key="folder:4:주택단지"]')
  assert.equal(await page.innerText('[data-branch="folder:4:주택단지"]'), '6251')
  assert.deepEqual((await blocks()).sort(), ['index', 'manifest'])
  await page.click('#home')
  await page.waitForFunction(() => document.querySelectorAll('.tree-node').length === 5)
  await page.locator('[data-kind="1"]').click()
  await page.waitForSelector('#document h1')
  assert.equal(await page.locator('#document h1').textContent(), '조직')
  assert.equal((await blocks()).filter(key => key.startsWith('article-')).length, 1)
  assert.equal((await blocks()).some(key => key.startsWith('fields-')), false)

  // Selecting a search result follows the existing tree/wiki navigation.
  await page.click('#wiki')
  await page.fill('#query', '위례 택지개발지구')
  await page.locator('[data-result="wirye"]').first().click()
  await page.waitForSelector('#document h1:text-is("위례 택지개발지구")')
  await page.waitForSelector('#document svg')
  assert.ok(await page.locator('#document a[data-cite]').count())
  assert.ok(await page.locator('#doc-links li').count())
  const processed = await blocks()
  assert.equal(processed.filter(key => key.startsWith('article-')).length, 2)
  assert.ok(processed.includes('mermaid'))

  // Confirm a body-only lookup uses the inverted index instead of opening articles.
  await page.click('#home')
  await page.fill('#query', '공직기강감찰을수행하는')
  await page.waitForSelector('[data-result="org_0030005"]')
  const searched = await blocks()
  assert.equal(searched.filter(key => key.startsWith('article-')).length, 2)
  assert.ok(searched.some(key => key.startsWith('terms-')))
  assert.ok(searched.some(key => key.startsWith('fields-')))

  await page.click('[data-kind="4"]')
  await page.waitForSelector('#document h1:text-is("자료")')
  await page.click('#switch')
  await page.waitForSelector('body.wiki')
  await page.click('#switch')
  await page.waitForSelector('.picked[data-kind="4"]')
  for (const [id,query,folder] of [
   ['complex_000045','긴급주거전세임대(울산북구)','주택단지'],
   ['ministry','국토교통부','외부기관'],
   ['milestones','매입임대 사업 주요 연혁','기타'],
   ['term','매입임대주택','용어'],
  ]) {
   await page.fill('#query',query)
   await page.click('[data-result="'+id+'"]')
   await page.waitForSelector('.picked[data-id="'+id+'"]')
   await page.waitForSelector('#document h1:text-is("'+query+'")')
   const path = await page.innerText('#crumb')
   assert.ok(path.startsWith('자료') && path.includes(folder),path)
   await page.click('#switch')
   await page.waitForSelector('body.wiki')
   await page.click('#switch')
   await page.waitForSelector('.picked[data-id="'+id+'"]')
  }

  const reference = process.env.LH_SEARCH_REFERENCE
  if (reference) {
   for (const query of ['임대', '보상', '매입 임대', '주택품질처', '가로주택', '공공주택', '1', '공', 'LH', '주택 매입', '2024-12', '2020두', '-', 'qqq없음', '주택품질안전처', '서울특별시/송파구']) {
    await page.fill('#query', query)
    await page.waitForFunction(query => Object.hasOwn(window.archiveSearch, query), query)
    const actual = await page.evaluate(query => window.archiveSearch[query], query)
    const params = new URLSearchParams({q:query, ids_only:'true'})
    const expected = await (await fetch(reference + '/api/v1/search?' + params)).json()
    assert.deepEqual(actual, expected, query)
   }
   console.log('16 offline searches match the SQLite reference')
  }

  file.searchParams.set('doc', 'int26_444252')
  await page.goto(file.href)
  await page.waitForSelector('#document h1')
  assert.equal((await blocks()).filter(key => key.startsWith('article-')).length, 1)
  assert.deepEqual(externalRequests, [])
  assert.deepEqual(errors, [])
  console.log('Offline search, lazy article blocks, deep links, citations and Mermaid verified')
 } finally {
  await browser.close()
 }
}

test().catch(error => {console.error(error);process.exitCode = 1})
