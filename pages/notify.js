'use strict'
self.addEventListener('push',event=>{
  let state=''
  try{state=event.data.json().status}catch{}
  const body={approval:'有操作等待审批，点此查看。',completed:'任务已完成，点此查看回复。',failed:'任务未完成，点此查看详情。',interrupted:'任务已停止。'}[state]||'任务状态已更新。'
  event.waitUntil(self.registration.showNotification('Pocket Codex',{body}))
})
self.addEventListener('notificationclick',event=>{
  event.notification.close()
  event.waitUntil((async()=>{
    const scope=self.registration.scope
    const windows=await self.clients.matchAll({type:'window',includeUncontrolled:true})
    const existing=windows.find(c=>c.url.startsWith(scope))
    if(existing)return existing.focus()
    return self.clients.openWindow(scope)
  })())
})

