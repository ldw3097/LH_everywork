// This code shares the bundled worker with the tree layout and Markdown renderer.
const offlineDecoder = new TextDecoder()
function base64Bytes(text) {
 return Uint8Array.from(atob(text), char => char.charCodeAt(0))
}
function initOfflineWasm() {
 return wasm_bindgen({module_or_path: base64Bytes(wasmBytes)})
}

const blockRequests = new Map()
const unpacking = new Map()
const blockCaches = new Map()
const cacheLimits = {article: 6, fields: 32, terms: 12}
function readBlock(key) {
 return new Promise((resolve, reject) => {
  blockRequests.set(key, {resolve, reject})
  self.postMessage({block: key})
 })
}
self.addEventListener('message', ({data}) => {
 if (!data.archiveBlock) return
 const {archiveBlock: key, text, size} = data
 const request = blockRequests.get(key)
 if (!request) return
 blockRequests.delete(key)
 if (text) request.resolve({text, size})
 else request.reject(new Error('자료 묶음을 찾을 수 없습니다.'))
})

let offlineManifest
async function unpack(key) {
 const {text, size} = await readBlock(key)
 return offlineDecoder.decode(wasm_bindgen.decompress_block(base64Bytes(text), size))
}
function mapBlock(key, family) {
 let cache = blockCaches.get(family)
 if (!cache) {
  cache = new Map()
  blockCaches.set(family, cache)
 }
 if (cache.has(key)) {
  const block = cache.get(key)
  cache.delete(key)
  cache.set(key, block)
  return block
 }
 if (unpacking.has(key)) return unpacking.get(key)
 const block = unpack(key).then(text => {
  const rows = JSON.parse(text)
  if (family === 'article') return new Map(rows.map(row => [row.id, row]))
  if (family === 'fields') return new Map(rows.map(([seq, id, fields]) => [seq, [id, fields]]))
  return new Map(rows)
 }).then(rows => {
  cache.set(key, rows)
  while (cache.size > cacheLimits[family]) {
   cache.delete(cache.keys().next().value)
  }
  return rows
 }).finally(() => unpacking.delete(key))
 unpacking.set(key, block)
 return block
}

function blockNumber(boundaries, key) {
 let lo = 0, hi = boundaries.length
 while (lo < hi) {
  const pivot = (lo + hi) >>> 1
  if (key < boundaries[pivot]) hi = pivot
  else lo = pivot + 1
 }
 return lo - 1
}
function unpackSequence(text) {
 const rows = []
 let offset = 0, delta = 0, shift = 0
 for (const byte of base64Bytes(text)) {
  delta += (byte & 127) << shift
  if (byte < 128) {
   offset += delta
   rows.push(offset)
   delta = shift = 0
  } else {
   shift += 7
  }
 }
 return rows
}
const dashPattern = /[-‐‑‒–—−－]/g
const whitespace = /[\t-\r\u0085\p{Z}]+/gu
const caseKey = value => value.replace(dashPattern, '')
const trimKey = value => value.replace(/^[\t-\r\u0085\p{Z}]+|[\t-\r\u0085\p{Z}]+$/gu, '')
function searchGrams(input) {
 const grams = new Set()
 const terms = input.split(whitespace)
 const parts = caseKey(input).replace(whitespace, '') ? terms.flatMap(term => term.split(dashPattern)) : terms
 for (const part of parts) {
  const codes = Array.from(part, char => char.codePointAt(0).toString(16))
  if (codes.length === 1) grams.add('u' + codes[0])
  for (let i = 1; i < codes.length; i++) grams.add('b' + codes[i - 1] + 'z' + codes[i])
 }
 return [...grams].sort().slice(0, 32)
}

function rankFields(fields, terms, normalized, caseQuery) {
 const [names, cases, path, body, near] = fields.split('\x1f')
 const caseRank = caseQuery && cases.includes(caseQuery) ? cases.split('\0').includes(caseQuery) ? 2 : 1 : 0
 let titleTerms = 0, fieldRank = 0
 for (const [term, alternate] of terms) {
  let rank
  if (names.includes(term)) { titleTerms++; rank = 0 }
  else if (caseRank || alternate && cases.includes(alternate)) rank = 1
  else if (path.includes(term)) rank = 2
  else if (body.includes(term)) rank = 3
  else if (near.includes(term)) rank = 4
  else return null
  fieldRank = Math.max(fieldRank, rank)
 }
 const [name, ...aliases] = names.split('\0')
 const rank = name === normalized ? 3 : name.startsWith(normalized) || aliases.includes(normalized) ? 2 : names.includes(normalized) ? 1 : 0
 return [rank, titleTerms, caseRank, fieldRank]
}

let searchGeneration = 0
let lastResults
let searchEdits=new Map()
async function searchOffline({value, offset}) {
 const generation = ++searchGeneration
 const manifest = await offlineManifest
 const input = trimKey(value).toLowerCase()
 if (!input) return {items: [], total: 0, divider: null}
 if (lastResults?.input === input) return searchResults(lastResults.hits, offset)
 const grams = searchGrams(input)
 const lists = await Promise.all(grams.map(async gram => {
  const number = blockNumber(manifest.terms, gram)
  if (number < 0) return []
  const block = await mapBlock('terms-' + number, 'terms')
  return block.has(gram) ? unpackSequence(block.get(gram)) : []
 }))
 lists.sort((a, b) => a.length - b.length)
 let candidates = lists.shift() || []
 for (const list of lists) {
  const possible = new Set(list)
  candidates = candidates.filter(seq => possible.has(seq))
  if (!candidates.length) break
 }
 const terms = input.split(whitespace).map(term => [term, caseKey(term)])
 const normalized = input.replace(whitespace, '')
 const caseQuery = caseKey(normalized)
 const hits = []
 let block, previous = -1
 // Sequences are sorted, so a block is opened at most once per query.
 for (const seq of candidates) {
  if (generation !== searchGeneration) return {items: [], total: 0, divider: null}
  const number = blockNumber(manifest.fields, seq)
  if (number !== previous) {
   block = await mapBlock('fields-' + number, 'fields')
   previous = number
  }
  const row = block.get(seq)
  if (!row || searchEdits.has(row[0])) continue
  const rank = rankFields(row[1], terms, normalized, caseQuery)
  if (rank) hits.push({id: row[0], seq, rank})
 }
 let sequence=Number.MAX_SAFE_INTEGER-searchEdits.size
 for(const [id,fields] of searchEdits){
  if(fields===null)continue
  const rank=rankFields(fields,terms,normalized,caseQuery)
  if(rank)hits.push({id,seq:manifest.sequences[id]??sequence++,rank})
 }
 hits.sort((a, b) => (
  b.rank[0] - a.rank[0] || b.rank[1] - a.rank[1] || b.rank[2] - a.rank[2] ||
  a.rank[3] - b.rank[3] || a.seq - b.seq
 ))
 if (generation === searchGeneration) lastResults = {input, hits}
 return searchResults(hits, offset)
}
function searchResults(hits, offset) {
 const divider = hits.findIndex(hit => !hit.rank[1])
 return {items: hits.slice(offset, offset + 80).map(hit => hit.id), total: hits.length, divider: divider < 0 ? null : divider}
}

async function readOffline(operation, input) {
 if (operation === 'archive-index') {
  offlineManifest ||= unpack('manifest').then(JSON.parse)
  await offlineManifest
  const index=JSON.parse(await unpack('index'))
  advancedTitles=index.titles
  return index
 }
 if (operation === 'archive-mermaid') return unpack('mermaid')
 if (operation === 'archive-search') return searchOffline(input)
 if (operation === 'archive-neighbors') return [...await advancedNeighbors([input])]
 if (operation === 'archive-advanced') return searchAdvanced(input)
 if(operation==='archive-search-edits'){
  const edits=new Map(input.fields)
  const paths=new Map(input.paths),near=new Map(input.near)
  const manifest=await offlineManifest
  const ids=[...new Set([...paths.keys(),...near.keys()])]
  // Patch only affected fields. Cached archive rows must stay intact for
  // folder changes and restores. Read each compressed block in order.
  ids.sort((a,b)=>manifest.sequences[a]-manifest.sequences[b])
  for(const id of ids){
   const fields=(await readOffline('archive-fields',id)).split('\x1f')
   if(paths.has(id))fields[2]=paths.get(id)
   if(near.has(id))fields[4]=near.get(id)
   edits.set(id,fields.join('\x1f'))
  }
  searchEdits=edits
  advancedEdits=new Map(input.advanced)
  advancedSerial++
  searchGeneration++
  lastResults=null
  return true
 }
 if(operation==='archive-resolve'){
  const {redirects}=await offlineManifest
  return Object.fromEntries(input.map(id=>[id,Object.hasOwn(redirects,id)?redirects[id]:id]))
 }
 if(operation==='archive-fields'){
  const manifest=await offlineManifest
  const seq=manifest.sequences[input]
  const number=blockNumber(manifest.fields,seq)
  const block=await mapBlock('fields-'+number,'fields')
  return block.get(seq)[1]
 }
 if (operation === 'archive-document') {
  const manifest = await offlineManifest
  const id = Object.hasOwn(manifest.redirects, input) ? manifest.redirects[input] : input
  if (!Object.hasOwn(manifest.articles, id)) throw new Error('404')
  const block = await mapBlock('article-' + manifest.articles[id], 'article')
  return {...block.get(id),offlineMentions:manifest.mentions?.[id]||[]}
 }
 throw new Error('지원하지 않는 오프라인 작업입니다.')
}
