import init,{arrange,Titles,preview,edits} from './pkg/lh_wasm.js'
const ready=typeof initOfflineWasm==='function'?initOfflineWasm():init()
let titles
self.onmessage=async ({data:{id,op,input}})=>{
 if(!op)return
 try{
  await ready
  let result
  if(op==="preview")result=JSON.parse(preview(input))
  if(op==="edits")result=JSON.parse(edits(...input))
  if(op==='layout')result=arrange(input)
  if(op==='titles'){
   titles?.free()
   titles=new Titles(input)
  }
  if(op==='find')result=titles.find(input)
  if(op.startsWith('archive-')&&typeof readOffline==='function')result=await readOffline(op,input)
  self.postMessage({id,result})
 }catch(error){
  self.postMessage({id,error:String(error)})
 }
}
