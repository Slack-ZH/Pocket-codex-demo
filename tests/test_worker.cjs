'use strict'
const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict')
const handlers={},notifications=[],opened=[],messaged=[]
let clients=[]
const self={
  addEventListener:(k,f)=>handlers[k]=f,
  registration:{scope:'https://example.github.io/app/',showNotification:(title,opts)=>notifications.push({title,...opts})},
  clients:{matchAll:async()=>clients,openWindow:u=>opened.push(u)}
}
vm.runInNewContext(fs.readFileSync(require.resolve('../pages/notify.js'),'utf8'),{self})
;(async()=>{
  let pending
  const e={waitUntil:v=>pending=v}
  const target='a'.repeat(32)
  for(const info of [
    {status:'completed',layout:2,title:'Pocket Codex',body:'流量实验\n1',target},
    {status:'completed',title:'传热学课程复习'.repeat(8),body:'回复开头\n'+'回复正文'.repeat(9),target},
    {status:'completed',layout:2,title:'Pocket Codex',body:'A'.repeat(35)+'\n'+'🧑‍💻'.repeat(18),target},
    {status:'approval'}]){
    handlers.push({...e,data:{json:()=>info}});await pending
  }
  assert(notifications.every(n=>n.title!=='Pocket Codex'))
  assert.equal(notifications[0].title,'流量实验')
  assert.equal(notifications[0].body,'1')
  assert(notifications[1].title.startsWith('传热学课程复习'))
  assert(notifications[1].body.startsWith('回复开头 '))
  for(const n of notifications.slice(1,3)){
    const lines=[n.title,n.body]
    assert.equal(lines.length,2)
    assert(lines.every(line=>line.endsWith('…')))
  }
  assert(notifications[3].body.includes('审批'))
  handlers.push({...e,data:{json:()=>({web_push:8030,notification:{body:'课程复习\n1',data:{target}}})}})
  await pending
  assert.equal(notifications[4].title,'课程复习')
  assert.equal(notifications[4].body,'1')
  assert.equal(notifications[4].data.target,target)
  const click=()=>handlers.notificationclick({...e,notification:{...notifications[0],close(){}}})
  click();await pending
  assert.equal(opened[0],self.registration.scope+'#notice='+target)
  clients=[{url:self.registration.scope,focus(){},postMessage:m=>messaged.push(m)}]
  click();await pending
  assert.equal(messaged[0].target,target)
  console.log('PASS conversation title, separate preview, old/new payloads, Unicode, notification click')
})()
