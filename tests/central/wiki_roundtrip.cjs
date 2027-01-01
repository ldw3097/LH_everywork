// Exercise the Markdown textarea in an isolated page without opening any network connection.
const {chromium}=require('playwright')
const {DatabaseSync}=require('node:sqlite')
;(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME,headless:true})
 try{
  const p=await browser.newPage()
  const db=new DatabaseSync('data-server/everywork.db',{readOnly:true})
  await p.setContent('<textarea id="markdown-body"></textarea>')
  let count=0
  const query=db.prepare('SELECT document_id,markdown FROM revisions ORDER BY id LIMIT 250 OFFSET ?')
  while(true){
   const rows=query.all(count)
   if(!rows.length)break
   const batch=rows.map(r=>[r.document_id,r.markdown.slice(r.markdown.indexOf('\n\n',r.markdown.indexOf('\n---\n\n# ')+8)+2)])
   await p.evaluate(batch=>{
    const el=document.querySelector('#markdown-body')
    for(const [id,body] of batch){
     el.value=body
     if(el.value!==body)throw Error('body changed in '+id)
    }
   },batch)
   count+=batch.length
  }
  db.close()
  console.log('Markdown → textarea unchanged:',count)
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
