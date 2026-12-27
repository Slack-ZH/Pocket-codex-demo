'use strict'
// iOS adds its own app attribution. Use the title for the conversation.
function compactLine(value,budget){
  const text=typeof value==='string'?value.replace(/\s+/gu,' ').trim():''
  const chars=typeof Intl.Segmenter==='function'?
    Array.from(new Intl.Segmenter('zh',{granularity:'grapheme'}).segment(text),x=>x.segment):Array.from(text)
  let width=0,cut=0
  for(let i=0;i<chars.length;i++){
    width+=/^[\x20-\x7e]$/.test(chars[i])?1:2
    if(width<=budget-2)cut=i+1
    if(width>budget)return chars.slice(0,cut).join('').trimEnd()+'…'
  }
  return text
}
self.addEventListener('install',event=>event.waitUntil(self.skipWaiting()))
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()))
async function showReply(info){
  const state=info.status
  const fallback={approval:'有操作等待审批，点此查看。',completed:'任务已完成，点此查看回复。',failed:'任务未完成，点此查看详情。',interrupted:'任务已停止。'}[state]||'任务状态已更新。'
  const native=info.web_push===8030?info.notification:null
  const text=info.body??native?.body
  const title=info.title??native?.title
  const legacy=info.layout===2||(!info.layout&&native&&(!title||title==='Pocket Codex'))
  const lines=legacy&&typeof text==='string'?text.split('\n'):[]
  const name=compactLine(lines.length>1?lines[0]:title,30)
  const body=compactLine(lines.length>1?lines[1]:text,32)||fallback
  const heading=name||({approval:'等待审批',failed:'任务未完成',interrupted:'任务已停止'}[state]||'任务更新')
  const dest=info.target||native?.data?.target,key=info.receipt||native?.data?.receipt
  const target=/^[a-f0-9]{32}$/.test(dest)?dest:''
  const receipt=/^[a-f0-9]{24}$/.test(key)?key:''
  await self.registration.showNotification(heading,{body,data:{target,receipt}})
  if(!receipt)return
  const pages=await self.clients.matchAll({type:'window',includeUncontrolled:true})
  for(const page of pages)if(page.url.startsWith(self.registration.scope))
    page.postMessage({type:'pocket-notice-shown',receipt})
}
self.addEventListener('push',event=>{
  let info={}
  try{info=event.data.json()||{}}catch{}
  event.waitUntil(showReply(info))
})
self.addEventListener('message',event=>{
  const port=event.ports[0]
  if(!port||!event.source?.url?.startsWith(self.registration.scope)||event.data?.type!=='pocket-worker-check')return
  event.waitUntil((async()=>{
    try{
      if(event.data.test===true)await showReply({layout:3,status:'completed',title:'通知检查 53',body:'这是回复预览。'})
      port.postMessage({version:53,ok:true})
    }catch{port.postMessage({version:53,ok:false})}
  })())
})
self.addEventListener('notificationclick',event=>{
  event.notification.close()
  event.waitUntil((async()=>{
    const scope=self.registration.scope
    const target=event.notification.data?.target
    const valid=/^[a-f0-9]{32}$/.test(target)
    const windows=await self.clients.matchAll({type:'window',includeUncontrolled:true})
    const existing=windows.find(c=>c.url.startsWith(scope))
    if(existing){
      if(valid)existing.postMessage({type:'pocket-notice',target})
      return existing.focus()
    }
    return self.clients.openWindow(valid?scope+'#notice='+target:scope)
  })())
})

