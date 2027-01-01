// Included only in the standalone HTML. A worker asks for individual archive blocks.
async function loadOfflineEditor() {
 const source = document.querySelector('#lh-editor').textContent
 const url = URL.createObjectURL(new Blob([source], {type: 'text/javascript'}))
 try {
  return await import(url)
 } finally {
  URL.revokeObjectURL(url)
 }
}
globalThis.lhOffline = {
 createWorker() {
  const source = document.querySelector('#lh-worker').textContent
  const url = URL.createObjectURL(new Blob([source], {type: 'text/javascript'}))
  const worker = new Worker(url)
  worker.addEventListener('message', ({data}) => {
   if (!data.block) return
   const element = document.getElementById('lh-' + data.block)
   worker.postMessage({
    archiveBlock: data.block,
    text: element?.textContent,
    size: Number(element?.dataset.size),
   })
  })
  return worker
 },
 async request(run, path, signal) {
  signal?.throwIfAborted()
  let result
  if (path === 'index') result = await run('archive-index')
  else if (path.startsWith('documents/')) {
   const id=decodeURIComponent(path.slice('documents/'.length))
   result = this.edits ? await this.edits.article(id) : await run('archive-document',id)
  } else if (path.startsWith('search?')) {
   const params = new URLSearchParams(path.slice('search?'.length))
   result = await run('archive-search', {value: params.get('q') || '', offset: Number(params.get('offset') || 0)})
  } else {
   throw new Error('404')
  }
  signal?.throwIfAborted()
  return result
 },
}
