'use strict';
const $=id=>document.getElementById(id), encoder=new TextEncoder(),decoder=new TextDecoder()
let paired=false, ws=null, current='', activeView='gate', snapshot=null, busy=false, reading=false, retryTimer, delay=1200,toastTimer, lastHash='', userClosed=false, tick=0
const paletteNames={white:'云白',blue:'蓝白',green:'原版墨绿'}
let drawerOpen=false,drawerTimer=0,drawerTouch=null,lastListSync=0,multiDevice=false,companion=false,previewEnabled=false
function syncDrawer(){
  const dot=$('drawerDot'),state=$('drawerStatus'),detail=$('drawerSyncText')
  if(!dot||!state||!detail)return
  dot.classList.toggle('online',paired&&!!ws&&ws.readyState===1)
  state.textContent=paired?'已连接':(navigator.onLine===false?'网络离线':'未连接')
  detail.textContent=paired?(lastListSync?'上次同步 '+new Date(lastListSync).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}):'已连接，等待同步'):'等待连接电脑'
  $('drawerThreadCount').textContent=sidebarData?.threads?.length?sidebarData.threads.length+' 条':'暂无'
  $('drawerNotificationState').textContent=$('pushToggle')?.classList.contains('on')?'已开启':'未开启'
  $('drawerPaletteState').textContent=paletteNames[document.documentElement.dataset.palette]||'云白'
  $('drawerShare').hidden=!canShare||homeSlot
  $('drawerDevices').hidden=!isPages
  $('drawerDeviceHint').textContent=companion?'已关联':'添加平板'
  $('drawerNotifications').hidden=companion
  $('drawerPreview').hidden=companion||!paired||!isPages||!pushAvailable||!$('pushToggle').classList.contains('on')
  $('drawerPreview').setAttribute('aria-pressed',String(previewEnabled))
  $('previewState').textContent=previewEnabled?'已开启':'已关闭'
  $('drawerNotificationCheck').hidden=$('pushCheck')?.hidden!==false
  $('drawerNotifications').disabled=$('pushToggle').hidden||$('pushToggle').disabled
}
function openDrawer(){
  if(activeView!=='home')return
  clearTimeout(drawerTimer);drawerOpen=true
  $('brand').setAttribute('aria-expanded','true')
  $('sideDrawer').hidden=false;$('drawerScrim').hidden=false
  $('sideDrawer').classList.remove('closing');$('drawerScrim').classList.remove('closing')
  $('sideDrawer').classList.add('open');$('drawerScrim').classList.add('open')
  $('sideDrawer').setAttribute('aria-hidden','false');$('home').inert=true
  syncDrawer()
}
function closeDrawer(){
  if(!drawerOpen&&$('sideDrawer').hidden)return
  $('brand').setAttribute('aria-expanded','false')
  clearTimeout(drawerTimer);drawerOpen=false;$('sideDrawer').classList.remove('open');$('drawerScrim').classList.remove('open')
  $('sideDrawer').classList.add('closing');$('drawerScrim').classList.add('closing')
  $('sideDrawer').setAttribute('aria-hidden','true');$('home').inert=false
  drawerTimer=setTimeout(()=>{if(!drawerOpen){$('sideDrawer').hidden=true;$('drawerScrim').hidden=true;$('sideDrawer').classList.remove('closing');$('drawerScrim').classList.remove('closing')}},230)
}
function openDrawerDiagnostics(){
  const body=sheet('同步诊断'),list=el('div','drawerDiagnostics','')
  const rows=[['连接状态',paired?'已连接':'未连接'],['网络状态',navigator.onLine===false?'离线':'在线'],['对话数量',String(sidebarData?.threads?.length||0)],['当前页面',activeView==='home'?'对话列表':activeView==='chat'?'对话':'连接页'],['通知状态',$('pushToggle')?.classList.contains('on')?'已开启':'未开启']]
  for(const [label,value] of rows){const row=el('div','drawerDiagnosticRow','');row.append(el('span','',label),el('b','',value));list.append(row)}
  body.append(list,el('p','modelNote','这里只显示当前手机的连接和同步状态，不会显示配对密钥。'))
}
function drawerGestureStart(e){
  drawerTouch=null
  if(activeView!=='home'||$('sheet').open||e.touches.length!==1)return
  const p=e.touches[0]
  if(drawerOpen){
    if(!e.target.closest('#sideDrawer,#drawerScrim'))return
    drawerTouch={id:p.identifier,x:p.clientX,y:p.clientY,locked:false,mode:'close'}
    return
  }
  const thread=e.target.closest('.thread')
  if(e.target.closest('button,input,textarea,select,a,dialog,[contenteditable],header')&&!thread)return
  drawerTouch={id:p.identifier,x:p.clientX,y:p.clientY,locked:false,mode:'open'}
}
function drawerGestureMove(e){
  const g=drawerTouch,p=e.touches[0]
  if(!g||e.touches.length!==1||!p||p.identifier!==g.id)return
  const dx=p.clientX-g.x,dy=Math.abs(p.clientY-g.y)
  if(!g.locked){
    if(Math.max(Math.abs(dx),dy)<8)return
    if((g.mode==='open'&&dx<=0)||(g.mode==='close'&&dx>=0)||Math.abs(dx)<dy*1.2){drawerTouch=null;return}
    g.locked=true
  }
  if(e.cancelable)e.preventDefault()
}
function drawerGestureEnd(e){
  const g=drawerTouch,p=e.changedTouches[0];drawerTouch=null
  if(!g||!p||p.identifier!==g.id)return
  const dx=p.clientX-g.x,dy=Math.abs(p.clientY-g.y)
  if(!g.locked||Math.abs(dx)<=Math.max(48,innerWidth*.12)||Math.abs(dx)<=dy*1.2)return
  if(e.cancelable)e.preventDefault();g.mode==='open'?openDrawer():closeDrawer()
}
document.addEventListener('touchstart',drawerGestureStart,{passive:true,capture:true})
document.addEventListener('touchmove',drawerGestureMove,{passive:false,capture:true})
document.addEventListener('touchend',drawerGestureEnd,{passive:false,capture:true})
document.addEventListener('touchcancel',()=>{drawerTouch=null},{passive:true,capture:true})
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&drawerOpen&&!$('sheet').open){e.preventDefault();closeDrawer()}})
$('drawerScrim').onclick=closeDrawer
$('drawerRefresh').onclick=()=>{if(!paired){resumeConnection();return}refresh(true)}
$('drawerReconnect').onclick=()=>{if(paired){wakePhone();refresh(true)}else retryConnection()}
$('drawerNotifications').onclick=()=>$('pushToggle').click()
$('drawerNotificationCheck').onclick=()=>{$('pushCheck').click();syncDrawer()}
$('brand').onclick=openDrawer
$('drawerShare').onclick=()=>{$('shareHome').click()}
$('drawerDevices').onclick=openDevices
async function openDevices(){
  const body=sheet('设备管理'),panel=el('div','devicePanel','')
  body.append(panel)
  if(!paired||!multiDevice||companion){
    panel.append(el('p','modelNote',!paired?'请先连接电脑。':companion?
      '本机 · '+record.deviceId.slice(-4).toUpperCase()+'，已关联同一台电脑。请在主设备上管理连接和任务通知。':
      '电脑端尚未加载多设备功能。请更新并重新启动 Pocket Codex 后再试。'))
    return
  }
  const note=el('p','modelNote','已关联的设备可以查看对话、发送指令和处理审批。任务通知仍由主设备接收。')
  const list=el('div','',''),add=el('button','solid','添加平板或其他设备')
  const area=el('div','inviteArea',''),hint=el('p','modelNote','正在读取设备…')
  panel.append(note,list,add,area,hint)
  let timer,code='',pending=false,previous=new Set()
  function clearInvite(){
    clearInterval(timer);code='';area.replaceChildren();add.hidden=false
  }
  $('sheet').addEventListener('close',clearInvite,{once:true})
  function render({devices,limit}){
    if(!panel.isConnected)return
    if(code&&devices.some(d=>!previous.has(d.id))){
      clearInvite();toast('新设备已连接')
    }
    previous=new Set(devices.map(d=>d.id))
    list.replaceChildren()
    for(const d of devices){
      const row=el('div','deviceRow',''),label=el('div','','')
      const when=new Date(d.added*1000).toLocaleString('zh-CN',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'})
      label.append(el('b','','设备 · '+d.id.slice(-4).toUpperCase()),el('small','',(d.online?'在线':'离线')+' · '+when+' 添加'))
      const remove=el('button','','移除')
      remove.onclick=async()=>{
        if(!confirm('移除「'+label.firstChild.textContent+'」？它将立即断开，再次连接需要重新扫码。'))return
        remove.disabled=true
        try{render(await ask({op:'deviceRemove',id:d.id}))}
        catch(e){remove.disabled=false;toast(e.message)}
      }
      row.append(label,remove);list.append(row)
    }
    add.disabled=devices.length>=limit
    if(!code)hint.textContent=add.disabled?'已达设备上限，请先移除旧设备。':'已关联 '+devices.length+' / '+limit+' 台设备'
  }
  add.disabled=true
  try{render(await ask({op:'devices'}))}catch(e){hint.textContent=e.message;return}
  add.onclick=async()=>{
    add.disabled=true
    try{
      const result=await ask({op:'deviceInvite'})
      if(!panel.isConnected||!$('sheet').open)return
      code=result.code
      const canvas=el('canvas','deviceQR',''),matrix=result.matrix
      canvas.setAttribute('aria-label','一次性设备配对二维码')
      canvas.width=canvas.height=matrix.length*8
      const ctx=canvas.getContext('2d')
      ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.fillStyle='#000'
      matrix.forEach((row,y)=>[...row].forEach((bit,x)=>{if(bit==='1')ctx.fillRect(x*8,y*8,8,8)}))
      const copy=el('button','solid','复制一次性连接码')
      copy.onclick=async()=>{
        if(!code)return
        try{await navigator.clipboard.writeText(code);copy.textContent='已复制，在平板网页粘贴即可'}
        catch{prompt('请复制连接码，只在自己的平板上使用。',code)}
      }
      area.append(el('p','modelNote','用自己的平板相机扫码，再点「连接此设备」。请勿转发或截图。'),canvas,copy)
      add.hidden=true;hint.textContent='仅限使用一次，2 分钟内有效。'
      const deadline=Date.now()+120000
      timer=setInterval(async()=>{
        if(!panel.isConnected||Date.now()>=deadline){clearInvite();hint.textContent='连接码已过期，请重新生成。';return}
        if(pending||document.hidden)return
        pending=true
        try{render(await ask({op:'devices'}))}catch{}finally{pending=false}
      },2500)
    }catch(e){hint.textContent=e.message}finally{add.disabled=false}
  }
}
$('drawerDiagnostics').onclick=openDrawerDiagnostics
$('drawerGuide').onclick=()=>{
  const body=sheet('使用说明'),list=el('div','drawerDiagnostics','')
  for(const [label,value] of [['打开侧边栏','在对话列表页面向右滑动'],['收起侧边栏','向左滑动，或点外面的遮罩'],['对话操作','长按对话可置顶、归档、删除等'],['任务通知','先添加到主屏幕，再开启任务通知']]){const row=el('div','drawerDiagnosticRow','');row.append(el('span','',label),el('b','',value));list.append(row)}
  body.append(list)
}
$('drawerReload').onclick=()=>{closeDrawer();setTimeout(()=>location.reload(),230)}
$('drawerAbout').onclick=()=>{const body=sheet('关于 Pocket Codex');body.append(el('p','modelNote','网页版 72'),el('p','modelNote','用于查看 Codex 对话、发送消息、接收任务状态和通知。'))}
function setPalette(choice){
  savedPalette=choice
  const name=paintPalette(choice)
  $('drawerAppearance').setAttribute('aria-label','外观配色，当前为'+paletteNames[name])
  for(const b of document.querySelectorAll('.paletteOption'))b.setAttribute('aria-pressed',String(b.dataset.choice===name))
}
setPalette(savedPalette)
// This preference affects presentation only. Keep the previous color choice and pairing.
function applyUIStyle(mode){
  uiStyle=mode==='classic'?'classic':'glass'
  setPalette(savedPalette)
  for(const b of document.querySelectorAll('.uiStyleChoice'))b.setAttribute('aria-pressed',String(b.dataset.ui===uiStyle))
  syncDrawer()
  if(activeView==='chat')resize()
  scheduleLayout()
}
window.addEventListener('storage',e=>{
  if(e.key===paletteKey){setPalette(e.newValue);syncDrawer()}
  if(e.key===uiStyleKey)applyUIStyle(e.newValue)
})
$('drawerAppearance').onclick=()=>{
  const body=sheet('配色设置')
  const group=el('div','paletteChoices','')
  const note=el('p','','云白始终保持浅色，其他配色跟随系统。')
  note.setAttribute('role','status')
  for(const [name,label] of Object.entries(paletteNames)){
    const option=el('button','paletteOption','')
    option.type='button';option.dataset.choice=name
    option.setAttribute('aria-pressed',String(document.documentElement.dataset.palette===name))
    const sample=el('span','paletteSample','')
    sample.setAttribute('aria-hidden','true')
    sample.append(el('i','',''),el('i','',''),el('i','',''))
    option.append(sample,el('b','',label),glyph('M5 12l4.5 4.5L19 7'))
    option.onclick=()=>{
      setPalette(name)
      try{localStorage.setItem(paletteKey,name);syncDrawer();dismissSheet()}
      catch{note.textContent='已切换配色。浏览器限制了存储，刷新后可能恢复默认。'}
    }
    group.append(option)
  }
  const styles=el('div','uiStyleSwitch','')
  styles.setAttribute('role','group');styles.setAttribute('aria-label','界面样式')
  for(const [mode,title] of [['glass','液态玻璃'],['classic','经典界面']]){
    const button=el('button','uiStyleChoice',title)
    button.type='button';button.dataset.ui=mode
    button.setAttribute('aria-pressed',String(mode===uiStyle))
    button.onclick=()=>{
      applyUIStyle(mode)
      try{localStorage.setItem(uiStyleKey,mode)}
      catch{note.textContent='已切换界面。当前浏览器未允许保存外观偏好。'}
    }
    styles.append(button)
  }
  body.append(styles,group,note)
}
const drafts=new Map()
const reduced=()=>matchMedia('(prefers-reduced-motion: reduce)').matches
let homeTop=0
function enter(node,dx=0,dy=0,ms=218){
  if(!node.animate||reduced())return
  node.getAnimations().filter(a=>a.id==='pc-enter').forEach(a=>a.cancel())
  node.animate([{opacity:.84,transform:'translate3d('+dx+'px,'+dy+'px,0)'},{opacity:1,transform:'translate3d(0,0,0)'}],
    {id:'pc-enter',duration:ms,easing:'cubic-bezier(.18,.78,.25,1)'})
}
function show(name,fromSwipe=false){
  const prev=activeView
  if(name!=='home'&&drawerOpen)closeDrawer()
  if(name!=='chat'){
    stopThinkingClock()
    if(prev==='chat'){clearReplyMedia();lastHash=''}
  }
  resetEdge()
  if(prev!=='chat'&&name==='chat')rememberChat()
  if(prev==='chat'&&name!=='chat')leaveChatEntry()
  if(name!=='chat'&&document.activeElement===$('input'))$('input').blur()
  activeView=name
  for(const id of ['gate','home','chat'])$(id).hidden=name!==id
  $('shell').dataset.view=name
  $('brand').hidden=name==='chat'
  $('brand').disabled=name!=='home'
  $('back').hidden=$('title').hidden=name!=='chat'
  expandTools(false)
  if(name==='chat'){
    if(prev==='home')enter($('chat'),28,0,245)
    else if(prev!=='chat')enter($('chat'),0,6)
    else enter($('log'),15)
    enter($('title'),10,0,190)
  }else if(name!==prev){
    if(name==='home'&&prev==='chat')$('home').scrollTop=homeTop
    if(!fromSwipe)enter($(name),prev==='chat'?-16:0,prev==='gate'?7:0,215)
  }
  drawInbox(inboxItems);scheduleLayout()
}
// Use the visible viewport exactly once. Safari can pan it over the layout
// viewport, while Android may already have resized the layout viewport.
const vv=window.visualViewport, shell=$('shell'), composer=$('input'), messages=$('log')
let layoutFrame=0,atBottom=true,baseline=0,baseWidth=0,keyboard=false
function expandTools(open){
  const tray=$('tools'),toggle=$('moreTools')
  const changed=shell.classList.contains('expanded')!==open
  shell.classList.toggle('expanded',open)
  tray.hidden=!open
  toggle.setAttribute('aria-expanded',String(open))
  toggle.setAttribute('aria-label',open?'收起工具栏':'展开工具栏')
  if(changed&&composer.value&&activeView==='chat')resize()
  if(open){
    tray.scrollLeft=0
    layoutTools()
  }
}
function layoutTools(){
  const buttons=Array.from($('tools').children).filter(b=>!b.hidden)
  buttons.forEach((b,i)=>b.style.setProperty('--order',buttons.length-1-i))
  $('tools').classList.toggle('full',buttons.length===4)
}
$('moreTools').onpointerdown=e=>e.preventDefault()
$('moreTools').onclick=()=>expandTools(!shell.classList.contains('expanded'))
// An open tray reuses the composer row. Typing or tapping away restores the draft.
document.addEventListener('pointerdown',e=>{
  if(!shell.classList.contains('expanded')||e.target.closest('#moreTools,#tools'))return
  expandTools(false)
},true)
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&shell.classList.contains('expanded')){
    e.preventDefault();expandTools(false);$('moreTools').focus({preventScroll:true})
  }
})
$('tools').addEventListener('pointerdown',e=>{
  if(document.activeElement===composer)e.preventDefault()
})
$('tools').addEventListener('click',()=>expandTools(false),true)
composer.addEventListener('beforeinput',()=>expandTools(false))
composer.addEventListener('compositionstart',()=>expandTools(false))
function scheduleLayout(){
  if(!layoutFrame)layoutFrame=requestAnimationFrame(layout)
}
function layout(){
  layoutFrame=0
  const zoomed=vv&&Math.abs(vv.scale-1)>.03
  if(zoomed)return
  const height=Math.round(vv?.height||innerHeight), width=Math.round(vv?.width||innerWidth)
  if(!height||!width)return
  const focused=document.activeElement===composer||document.activeElement?.classList.contains('choiceText')
  if(Math.abs(width-baseWidth)>48){baseline=0;baseWidth=width}
  if(!focused&&!keyboard)baseline=height
  baseline=Math.max(baseline,height,innerHeight)
  const lost=baseline-height
  const up=activeView==='chat'&&(focused||keyboard)&&lost>Math.min(110,baseline*.19)
  // Some keyboards shrink innerHeight before Safari finishes panning.
  // Bound the pan by the pre-keyboard height, not the already resized one.
  const panLimit=Math.max(0,(up?baseline:innerHeight)-height)
  const offset=Math.max(0,Math.min(Math.round(vv?.offsetTop||0),panLimit))
  const keepReading=activeView==='chat'&&!atBottom&&openingId===null
  const top=keepReading?messages.scrollTop:0
  shell.style.setProperty('--visible',height+'px')
  shell.style.setProperty('--pan',offset+'px')
  if(up!==keyboard){
    keyboard=up;shell.classList.toggle('typing',up);expandTools(false)
  }
  shell.classList.toggle('short',up&&height<325)
  if(keepReading)messages.scrollTop=top
  if(activeView==='chat'&&atBottom)messages.scrollTop=messages.scrollHeight
}
messages.addEventListener('scroll',()=>{
  if(activeView==='chat'&&openingId===null){
    const distance=messages.scrollHeight-messages.scrollTop-messages.clientHeight
    atBottom=distance<=24;$('jumpEnd').hidden=distance<110
  }
},{passive:true})
for(const event of ['resize','scroll'])vv?.addEventListener(event,scheduleLayout,{passive:true})
window.addEventListener('resize',scheduleLayout)
window.addEventListener('scroll',scheduleLayout,{passive:true})
window.addEventListener('pageshow',scheduleLayout)
vv?.addEventListener('scrollend',scheduleLayout,{passive:true})
// During keyboard animation the visual viewport can settle without a final
// resize event. Only remeasure while focus is changing, never scroll the log.
let settleFrame=0
function settleComposer(){
  cancelAnimationFrame(settleFrame)
  const until=performance.now()+800
  let last=''
  function check(){
    const size=[vv?.height,vv?.offsetTop,innerHeight,innerWidth].join('/')
    if(size!==last){last=size;scheduleLayout()}
    if(performance.now()<until&&activeView==='chat')settleFrame=requestAnimationFrame(check)
  }
  check()
}
for(const event of ['focus','blur'])composer.addEventListener(event,()=>{
  settleComposer()
  if(event==='blur')flushDraft()
})
document.addEventListener('visibilitychange',()=>{if(!document.hidden)settleComposer()})
// Focus an empty field from the tap itself. Let native editing handle existing
// drafts, selection, long presses, drags and multi-touch without interception.
let inputTap=null
composer.addEventListener('touchstart',e=>{
  inputTap=e.touches.length===1&&!composer.value&&document.activeElement!==composer?
    {point:e.touches[0],start:performance.now()}:null
},{passive:true})
composer.addEventListener('touchcancel',()=>{inputTap=null},{passive:true})
composer.addEventListener('touchend',e=>{
  const tap=inputTap,p=e.changedTouches[0]
  inputTap=null
  if(!tap||!p||e.touches.length||p.identifier!==tap.point.identifier||performance.now()-tap.start>350||
     Math.hypot(p.clientX-tap.point.clientX,p.clientY-tap.point.clientY)>8||composer.value||composer.disabled||
     document.activeElement===composer||activeView!=='chat'||!e.cancelable)return
  composer.focus({preventScroll:true})
  if(document.activeElement===composer)e.preventDefault()
},{passive:false})
if(window.ResizeObserver)new ResizeObserver(entries=>{
  const height=Math.round(entries[0].target.getBoundingClientRect().height)
  if(height>0)$('chat').style.setProperty('--composer-height',height+'px')
}).observe($('bottom'))
if(window.ResizeObserver)new ResizeObserver(()=>{
  if(atBottom&&activeView==='chat')messages.scrollTop=messages.scrollHeight
}).observe(messages)
scheduleLayout()
for(const [id,path] of [['pushToggle','M6 10a6 6 0 1 1 12 0c0 4 2 5 2 6H4c0-1 2-2 2-6M10 19a2 2 0 0 0 4 0'],['shareHome','M7 3h10a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2M10 18h4M9 10h6M12 7v6']]){
  const label=el('span','',$(id).textContent)
  $(id).replaceChildren(glyph(path),label)
}
function status(text,online=false){
  $('status').classList.toggle('online',online);$('status').lastElementChild.textContent=text
  syncDrawer()
}
function toast(text){clearTimeout(toastTimer);$('toast').textContent=text;$('toast').hidden=false;toastTimer=setTimeout(()=>$('toast').hidden=true,4200)}
function gate(title,text,retry=false){
  show('gate');$('gate').querySelector('h1').textContent=title;$('gate').querySelector('p').textContent=text;$('retry').hidden=!retry
}
function el(name,cls,text){const a=document.createElement(name);a.className=cls;a.textContent=text;return a}
function ago(ts){
  let seconds=Date.now()/1000-ts
  if(seconds<60)return '刚刚'
  if(seconds<3600)return Math.floor(seconds/60)+' 分钟前'
  if(seconds<86400)return Math.floor(seconds/3600)+' 小时前'
  let d=new Date(ts*1000);return (d.getMonth()+1)+' 月 '+d.getDate()+' 日'
}
const labels={desktop:'电脑原对话',mobile:'手机新建',cli:'命令行',exec:'命令行任务',fork:'分叉',other:'其他会话'}
// Preserve the target under a finger, including across a server reorder.
let rowsData=[], delayedList=null, releaseTimer=0, holding=false
let sidebarData={threads:[]},selectedThread=''
const groupNodes=new Map(),folded=new Set(),expanded=new Set(),searchFolded=new Set()
const rowNodes=new Map()
const receiptKey='pc-seen-v1:'+location.pathname
let seenReplies=new Map()
try{seenReplies=new Map(JSON.parse(localStorage.getItem(receiptKey)||'[]'))}catch{}
// Before v54 only explicitly viewed threads were stored, with a "version"
// field. Their absence cannot tell us when the other threads last changed.
let listEstablished=[...seenReplies.values()].some(r=>r&&!Object.hasOwn(r,'version'))
function saveReceipts(){
  while(seenReplies.size>500)seenReplies.delete(seenReplies.keys().next().value)
  try{localStorage.setItem(receiptKey,JSON.stringify([...seenReplies]))}catch{}
}
// Remember the last publication seen on this phone. Desktop read receipts
// can disappear on restart, or change while the phone is suspended.
function trackReplies(threads){
  let changed=false
  for(const t of threads){
    if(!t.target||!Object.hasOwn(t,'published'))continue
    const old=seenReplies.get(t.target)
    if(old&&(!t.published||old.turn===t.published)){
      if(old.baseline&&t.unread&&!old.pending){old.pending=true;changed=true}
      continue
    }
    seenReplies.delete(t.target)
    seenReplies.set(t.target,{turn:t.published,baseline:true,
      pending:!!t.unread||!!(t.published&&(old||listEstablished))})
    changed=true
  }
  if(changed){listEstablished=true;saveReceipts()}
}
function unreadReply(t){
  const read=seenReplies.get(t.target)
  if(!read)return !!t.unread
  if(!t.published)return !!(read.pending||t.unread)
  return read.turn!==t.published||!!read.pending
}
function markVisibleReply(t){
  if(!t?.shownTurn||t.id!==current||activeView!=='chat'||document.hidden||!atBottom)return
  const row=rowsData.find(x=>x.id===t.id)
  const target=t.target||row?.target
  if(!target)return
  const prev=seenReplies.get(target)
  if(prev?.turn===t.shownTurn&&!prev.baseline&&!prev.pending)return
  seenReplies.delete(target)
  seenReplies.set(target,{turn:t.shownTurn})
  saveReceipts()
  if(row?.published===t.shownTurn){
    const node=rowNodes.get(t.id)
    node?.classList.remove('unread')
    node?.setAttribute('aria-label',row.title||'新对话')
  }
}
function updateBackDot(){
  const other=rowsData.some(row=>row.id!==current&&unreadReply(row))
  $('back').classList.toggle('hasReplies',other)
  $('back').setAttribute('aria-label',other?'返回对话列表，有未读回复':'返回对话列表')
}
const list=$('list'),home=$('home')
const none=el('p','empty','')
function subtitle(t){
  return [labels[t.kind],t.folder,t.id?.slice(-6)].filter(Boolean).join(' · ')
}
function writeText(node,value){
  if(node.textContent!==value)node.textContent=value
}
const rowIcons={
  desktop:'M4 4.5h16a1.5 1.5 0 0 1 1.5 1.5v10A1.5 1.5 0 0 1 20 17.5H4A1.5 1.5 0 0 1 2.5 16V6A1.5 1.5 0 0 1 4 4.5ZM9 21h6M12 18v3M7 9l2.5 2.5L7 14M12 14h4',
  mobile:'M7.5 2.5h9a2 2 0 0 1 2 2v15a2 2 0 0 1-2 2h-9a2 2 0 0 1-2-2v-15a2 2 0 0 1 2-2ZM10 18.5h4',
  fork:'M5 5a2 2 0 1 0 4 0a2 2 0 1 0-4 0M7 7v10m0-3c0-5 10-1 10-7m-2-2a2 2 0 1 0 4 0a2 2 0 1 0-4 0M5 19a2 2 0 1 0 4 0a2 2 0 1 0-4 0',
  cli:'M4 6l6 6-6 6m9 0h7',chevron:'M9 6l6 6-6 6'
}
function glyph(path){
  const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),line=document.createElementNS(ns,'path')
  svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true')
  line.setAttribute('d',path);svg.append(line);return svg
}
function threadRow(t,indent=false){
  let b=rowNodes.get(t.id)
  if(!b){
    b=el('button','thread','')
    b.type='button';b.dataset.id=t.id
    const dot=el('span','replyDot','')
    dot.setAttribute('aria-hidden','true')
    b.append(el('span','threadName',''),dot)
    b.onclick=()=>openChat(b.dataset.id)
    rowNodes.set(t.id,b)
  }
  b.dataset.kind=t.kind
  b.classList.toggle('nested',indent)
  b.classList.toggle('waiting',pendingRead===t.id)
  b.classList.toggle('unread',unreadReply(t))
  b.setAttribute('aria-label',(t.title||'新对话')+(unreadReply(t)?'，有未读回复':''))
  b.setAttribute('aria-current',String(selectedThread===t.id))
  b.title=[t.title,subtitle(t),ago(t.time)].join(' · ')
  writeText(b.firstElementChild,t.title||'新对话')
  return b
}
// Only move existing rows whose order actually changed. Never detach an unchanged button.
function patchRows(parent,nodes,start=0){
  let i=start
  for(const node of nodes){
    if(parent.children[i]!==node)parent.insertBefore(node,parent.children[i]||null)
    i++
  }
  while(parent.children.length>i)parent.lastElementChild.remove()
}
function groupNode(key,type,label,click=null,open=true){
  let node=groupNodes.get(key)
  if(!node){
    node=el(click?'button':type==='groupTitle'?'h2':'p',type,'')
    if(click)node.type='button'
    if(type==='groupTitle')node.dataset.group=key.startsWith('section:')?'section':key
    if(type==='projectRow')node.append(glyph('M3 16V6a2 2 0 0 1 2-2h4l2.5 2.5H19a2 2 0 0 1 2 2V10M3 18l2.2-7.1a1 1 0 0 1 1-.7h15a.8.8 0 0 1 .8 1l-2.1 7.1a2 2 0 0 1-2 1.5H5a2 2 0 0 1-2-1.8Z'))
    node.append(el('span','groupName',''))
    if(click&&type!=='moreRows')node.append(glyph(rowIcons.chevron))
    groupNodes.set(key,node)
  }
  writeText(node.querySelector('.groupName'),label)
  if(click){
    node.onclick=click
    node.setAttribute('aria-expanded',String(open))
  }
  return node
}
function renderList(data){
  if(holding){delayedList=data;return}
  delayedList=null
  const query=$('find').value.trim().toLowerCase(),top=home.scrollTop
  const freshList=data!==sidebarData
  sidebarData=Array.isArray(data)?{threads:data}:data
  const {threads,projects=[],sections=[]}=sidebarData
  if(freshList)trackReplies(threads)
  rowsData=threads
  const all=new Map(threads.filter(t=>t.id).map(t=>[t.id,t])),rest=new Map(all),primary=[]
  const matches=(t,group='')=>!query||[group,t.title,t.folder,t.id,labels[t.kind]].join(' ').toLowerCase().includes(query)
  const redraw=()=>{holding=false;renderList(delayedList||sidebarData)}
  function group(key,name,items,project=false){
    const visible=items.filter(t=>matches(t,name))
    if(query&&!visible.length&&!name.toLowerCase().includes(query))return
    if(!project&&!visible.length)return
    const closed=query?searchFolded:folded,open=!closed.has(key)
    const head=groupNode(key,project?'projectRow':'groupTitle',name,()=>{
      if(closed.has(key))closed.delete(key);else closed.add(key)
      redraw()
    },open)
    head.classList.toggle('unread',!open&&visible.some(unreadReply))
    primary.push(head)
    if(!open)return
    if(!visible.length)primary.push(groupNode('empty:'+key,'projectEmpty','暂无聊天'))
    const limit=project?5:10,full=query||expanded.has(key)||key.startsWith('section:')
    for(const t of full?visible:visible.slice(0,limit))primary.push(threadRow(t,project))
    if(!query&&!key.startsWith('section:')&&visible.length>limit){
      const more=groupNode('more:'+key,'moreRows',full?'收起':'显示更多（'+(visible.length-limit)+'）',()=>{
        if(expanded.has(key))expanded.delete(key);else expanded.add(key)
        redraw()
      },!!full)
      more.classList.toggle('unread',!full&&visible.slice(limit).some(unreadReply))
      primary.push(more)
    }
  }
  for(const s of [...sections].sort((a,b)=>Number(b.pinned)-Number(a.pinned))){
    const items=[]
    for(const id of s.ids||[])if(rest.has(id)){items.push(rest.get(id));rest.delete(id)}
    group('section:'+s.id,s.pinned?'置顶':s.name,items)
  }
  const byProject=new Map(projects.map(p=>[p.id,[]])),loose=[],tools=[]
  for(const t of rest.values()){
    if(t.kind==='exec'||t.kind==='cli')tools.push(t)
    else (byProject.get(t.projectId)||loose).push(t)
  }
  const folders=projects.filter(p=>!query||p.name.toLowerCase().includes(query)||byProject.get(p.id).some(t=>matches(t,p.name)))
  if(folders.length)primary.push(groupNode('projects','groupTitle','项目'))
  for(const p of folders)group('project:'+p.id,p.name,byProject.get(p.id),true)
  group('chats','聊天',loose)
  group('tools','命令行任务',tools)
  for(const key of rowNodes.keys())if(!all.has(key))rowNodes.delete(key)
  if(!primary.length){
    writeText(none,query?'没有匹配的对话，试试项目名或编号。':'还没有对话，点右上角开始吧。');primary.push(none)
  }
  patchRows(list,primary)
  if(home.scrollTop!==top)home.scrollTop=top
  $('list').removeAttribute('aria-busy')
}
let pressed=null,touchRow=null,clickGuard=null,holdTimer=0,holdTriggered=false
// A compatibility click after a long press may land on the new backdrop, an
// action, or the original row. A fresh input must work immediately, even if
// the previous finger stayed down for several seconds.
let guardHoldClick=false
for(const type of ['pointerdown','touchstart','keydown']){
  document.addEventListener(type,()=>{guardHoldClick=false},{capture:true,passive:true})
}
document.addEventListener('click',e=>{
  if(!guardHoldClick||!e.detail||!e.target.closest('#sheet,#list'))return
  e.preventDefault();e.stopImmediatePropagation()
},true)
list.addEventListener('contextmenu',e=>{
  if(e.target.closest('.thread')&&(touchRow||guardHoldClick))e.preventDefault()
})
// A tap that stops inertial scrolling may never synthesize "click" on mobile.
list.addEventListener('touchstart',e=>{
  clickGuard=null
  clearTimeout(holdTimer);holdTimer=0;holdTriggered=false
  const row=e.target.closest('.thread'),p=e.touches[0]
  if(row&&e.touches.length===1){
    clearTimeout(releaseTimer);holding=true
    holdTimer=setTimeout(()=>{
      if(!touchRow||moved(touchRow,p)||activeView!=='home'||busy||!paired||drawerOpen||$('sheet').open)return
      holdTriggered=true;guardHoldClick=true;drawerTouch=null
      if(navigator.vibrate)navigator.vibrate(18)
      openThreadMenu(touchRow.row.dataset.id,{x:touchRow.x,y:touchRow.y})
    },520)
  }
  touchRow=row&&e.touches.length===1?{row,x:p.clientX,y:p.clientY,top:home.scrollTop,id:p.identifier,time:performance.now()}:null
},{passive:true})
function moved(t,p){
  return !p||t.id!==p.identifier||Math.hypot(t.x-p.clientX,t.y-p.clientY)>10||Math.abs(t.top-home.scrollTop)>6
}
list.addEventListener('touchmove',e=>{
  if(touchRow&&(e.touches.length!==1||moved(touchRow,e.touches[0]))){touchRow=null;clearTimeout(holdTimer);holdTimer=0}
},{passive:true})
list.addEventListener('touchcancel',()=>{touchRow=null;clearTimeout(holdTimer);holdTimer=0;finishPress()},{passive:true})
list.addEventListener('touchend',e=>{
  const t=touchRow,p=e.changedTouches[0];touchRow=null
  clearTimeout(holdTimer);holdTimer=0
  finishPress()
  if(holdTriggered){
    holdTriggered=false
    if(e.cancelable)e.preventDefault()
    return
  }
  if(!t||e.touches.length||moved(t,p)||performance.now()-t.time>580){
    const row=e.target.closest('.thread')
    if(row)clickGuard={row,until:performance.now()+410}
    return
  }
  if(activeView!=='home'||busy)return
  if(document.elementFromPoint(p.clientX,p.clientY)?.closest('.thread')!==t.row)return
  if(e.cancelable)e.preventDefault()
  clickGuard={row:t.row,until:performance.now()+410}
  openChat(t.row.dataset.id)
},{passive:false})
list.addEventListener('click',e=>{
  if(e.detail>0&&clickGuard&&performance.now()<clickGuard.until&&
      e.target.closest('.thread')===clickGuard.row&&e.pointerType!=='mouse'){
    clickGuard=null
    e.preventDefault();e.stopImmediatePropagation()
  }
},true)
function finishPress(){
  if(pressed){pressed.classList.remove('pressed');pressed=null}
  clearTimeout(releaseTimer)
  releaseTimer=setTimeout(()=>{
    if(touchRow)return
    holding=false
    if(delayedList&&activeView==='home'&&!busy)renderList(delayedList)
    delayedList=null
  },180)
}
home.addEventListener('pointerdown',e=>{
  if(!e.isPrimary)return
  clearTimeout(releaseTimer);holding=true
  pressed=e.target.closest('.thread')
  if(pressed)pressed.classList.add('pressed')
},{passive:true})
for(const k of ['pointerup','pointercancel'])window.addEventListener(k,e=>{
  if(e.isPrimary&&holding)finishPress()
},{passive:true})
window.addEventListener('blur',()=>{touchRow=null;finishPress()})
home.addEventListener('scroll',()=>{
  if(activeView!=='home'||pressed)return
  holding=true;finishPress()
},{passive:true})
$('find').oninput=()=>{
  searchFolded.clear()
  if(!pressed)holding=false
  $('clearFind').hidden=!$('find').value
  home.scrollTop=0
  renderList(delayedList||sidebarData)
}
$('find').onkeydown=e=>{
  if(e.isComposing)return
  if(e.key==='Enter')e.target.blur()
  if(e.key==='Escape')$('clearFind').click()
}
$('clearFind').onpointerdown=e=>e.preventDefault()
$('clearFind').onclick=()=>{$('find').value='';$('find').oninput();$('find').focus({preventScroll:true})}
const original=el('button','original','回到原对话')
original.hidden=true
$('chat').prepend(original)
original.onclick=()=>{
  const target=snapshot?.originalId
  if(!target||busy||!paired)return
  flushDraft()
  drafts.set(current,$('input').value)
  openChat(target)
}
// All transfers and draft edits use the authenticated, encrypted request channel.
const picks=new Map(),prefs=new Map(),versions=new Map(),dirty=new Set(),conflicts=new Map()
let enabled=false,draftTimer,draftWrites=Promise.resolve(),downloadURL='',pushAvailable=false
const syncOn=id=>enabled&&!!id
let composing=false, draftPoll=false, draftEpoch=0
const saving=new Set()
const chosen=()=>picks.get(current)||[]
const sizeLabel=n=>n>=1048576?(n/1048576).toFixed(1)+' MB':Math.ceil(n/1024)+' KB'
function progress(text){$('progress').hidden=!text;$('progress').textContent=text}
function drawFiles(){
  const bar=$('attachments');bar.replaceChildren();bar.hidden=!chosen().length
  for(const f of chosen()){
    const b=el('button','','');b.type='button';b.disabled=busy
    b.dataset.icon=f.type.startsWith('image/')?'photo':'file'
    b.append(el('span','',f.name),document.createTextNode('  '+sizeLabel(f.size)+'  ×'))
    b.setAttribute('aria-label','移除 '+f.name)
    b.onclick=()=>{if(!busy){picks.set(current,chosen().filter(x=>x!==f));drawFiles();updateInput()}}
    bar.append(b)
  }
}
$('pick').onclick=()=>$('picker').click()
$('picker').onchange=()=>{
  const files=chosen().concat(Array.from($('picker').files));$('picker').value=''
  if(files.length>4||files.some(f=>!f.size||f.size>12582912)||files.reduce((n,f)=>n+f.size,0)>25165824){toast('最多 4 个附件，每个 1 字节至 12 MB，合计不超过 24 MB。');return}
  picks.set(current,files);drawFiles();updateInput()
}
function encodeFile(b){
  let s=''
  for(let i=0;i<b.length;i+=8192)s+=String.fromCharCode(...b.subarray(i,i+8192))
  return btoa(s)
}
// ask() serializes encryption and WebSocket writes. Reserve each offset and
// enqueue its request synchronously, without waiting a full RTT per chunk.
async function transferWindow(size,step,width,send){
  let next=0,failure
  async function worker(){
    while(!failure&&next<size){
      const offset=next;next+=step
      try{await send(offset)}catch(e){failure??=e}
    }
  }
  await Promise.all(Array.from({length:Math.min(width,Math.ceil(size/step))},worker))
  if(failure)throw failure
}
async function transfer(id,files,keys){
  const total=files.reduce((a,b)=>a+b.size,0)
  const session=ws
  let sent=0
  for(const f of files){
    progress('正在上传 '+f.name)
    const bytes=new Uint8Array(await f.arrayBuffer())
    if(session!==ws||!paired)throw Error('连接已变化，请重新发送。')
    const {key}=await ask({op:'uploadStart',id,name:f.name,size:f.size})
    if(!key)throw Error('电脑端需要升级后才能发送附件。')
    keys.push(key)
    await transferWindow(f.size,49152,10,async i=>{
      if(session!==ws||!paired)throw Error('连接已变化，请重新发送。')
      const part=bytes.subarray(i,i+49152)
      const r=await ask({op:'uploadChunk',id,key,offset:i,data:encodeFile(part)})
      if(r.offset!==i+part.length)throw Error('传输中断，请重新发送。')
      sent+=part.length;progress('上传中 · '+Math.round(sent/total*100)+'%')
    })
  }
}
function sheet(title){
  resetSheetDrag()
  expandTools(false)
  $('sheet').classList.remove('modelSheet','threadMenuSheet')
  $('sheet').style.left='';$('sheet').style.top=''
  $('sheet').scrollTop=0
  if(downloadURL){URL.revokeObjectURL(downloadURL);downloadURL=''}
  $('sheetTitle').textContent=title
  const body=$('sheetBody');body.replaceChildren()
  if(!$('sheet').open)$('sheet').showModal()
  enter(body,0,6)
  return body
}
function dismissSheet(){
  if($('sheet').open)$('sheet').close()
}
function threadActionButton(label,action,options={}){
  const b=el('button','threadAction '+(options.danger?'danger':''),label)
  b.type='button';b.dataset.action=action
  if(options.hint)b.append(el('small','',options.hint))
  b.onclick=()=>runThreadAction(action,options,b)
  return b
}
function placeThreadMenu(point={}){
  const panel=$('sheet')
  if(!panel.open||!panel.classList.contains('threadMenuSheet'))return
  const r={width:panel.offsetWidth,height:panel.offsetHeight},gap=10
  const x=Number.isFinite(point.x)?point.x:innerWidth/2
  const y=Number.isFinite(point.y)?point.y:innerHeight/2
  const left=Math.max(12,Math.min(innerWidth-r.width-12,x-r.width/2))
  const top=y+r.height+gap<=innerHeight-12?y+gap:Math.max(12,y-r.height-gap)
  panel.style.left=Math.round(left)+'px'
  panel.style.top=Math.round(top)+'px'
}
function openThreadMenu(id,point={}){
  if(!paired||busy)return
  const t=rowsData.find(row=>row.id===id)
  if(!t)return
  const body=sheet(t.title||'新对话')
  $('sheet').classList.add('threadMenuSheet')
  body.append(threadActionButton(t.pinned?'取消置顶':'置顶',t.pinned?'unpin':'pin'))
  body.append(threadActionButton('重命名','rename'))
  body.append(threadActionButton('移至项目','moveProject'))
  body.append(threadActionButton('标记为未读','markUnread',{readVersion:t.readVersion}))
  body.append(threadActionButton('分叉','fork'))
  body.append(threadActionButton('归档','archive'))
  body.append(threadActionButton('删除','delete',{danger:true}))
  body.querySelectorAll('.threadAction').forEach(button=>button.dataset.threadId=id)
  requestAnimationFrame(()=>placeThreadMenu(point))
}
function openProjectMenu(id){
  const t=rowsData.find(row=>row.id===id),body=sheet('移至项目')
  if(!t)return
  const note=el('p','threadMenuNote',t.title||'新对话'),list=el('div','threadProjectList','')
  body.append(note)
  list.append(threadActionButton('不归入项目','moveProject',{projectId:null}))
  for(const p of sidebarData.projects||[])list.append(threadActionButton(p.name,'moveProject',{projectId:p.id}))
  body.append(list)
  for(const button of list.children)button.dataset.threadId=id
}
async function runThreadAction(action,options,button){
  const id=button.dataset.threadId
  if(!id)return
  if(action==='moveProject'&&!Object.hasOwn(options,'projectId')){openProjectMenu(id);return}
  if(action==='rename'){
    const t=rowsData.find(row=>row.id===id),name=window.prompt('新的对话名称',t?.title||'')
    if(name===null)return
    options={...options,name}
  }
  if(action==='delete'&&!window.confirm('删除后电脑端和手机端都会移除这条对话，确定继续吗？'))return
  const controls=$('sheetBody').querySelectorAll('.threadAction')
  for(const control of controls)control.disabled=true
  try{
    const result=await ask({op:'threadAction',id,action,confirm:action==='delete',name:options.name,projectId:options.projectId,readVersion:options.readVersion})
    if(action==='markUnread'){
      const row=rowsData.find(t=>t.id===id)
      if(row?.target){
        seenReplies.set(row.target,{turn:row.published,pending:true})
        saveReceipts()
      }
    }
    if(result?.threads)renderList(result)
    if(!button.isConnected||!$('sheet').open)return
    dismissSheet()
    if(action==='fork'&&result?.forkedId){toast('已创建分叉对话');openChat(result.forkedId)}
    else if(action==='delete')toast('对话已删除')
    else if(action==='archive')toast('对话已归档')
    else if(action==='pin'||action==='unpin')toast(action==='pin'?'已置顶':'已取消置顶')
    else if(action==='rename')toast('名称已更新')
    else if(action==='moveProject')toast('项目已更新')
    else if(action==='markUnread')toast('已标记为未读')
  }catch(e){toast(e.message);for(const control of controls)control.disabled=false}
}
const panel=$('sheet')
let sheetDrag=null,sheetTimer=0
function resetSheetDrag(){
  clearTimeout(sheetTimer);sheetTimer=0;sheetDrag=null
  panel.classList.remove('dragging')
  panel.style.transform=''
}
panel.addEventListener('touchstart',e=>{
  if(sheetTimer)return
  resetSheetDrag()
  if(!panel.classList.contains('modelSheet')||e.touches.length!==1)return
  const p=e.touches[0],r=panel.getBoundingClientRect()
  if(p.clientY<r.top||p.clientY>r.bottom||p.clientX<r.left||p.clientX>r.right)return
  if(panel.scrollTop>0||e.target.closest('.modelList')?.scrollTop>0)return
  sheetDrag={id:p.identifier,x:p.clientX,y:p.clientY,dy:0,moved:false}
},{passive:true})
panel.addEventListener('touchmove',e=>{
  const g=sheetDrag,p=e.touches[0]
  if(!g)return
  if(e.touches.length!==1||p.identifier!==g.id){resetSheetDrag();return}
  const dy=p.clientY-g.y,dx=Math.abs(p.clientX-g.x)
  if(!g.moved){
    if(Math.max(dx,Math.abs(dy))<8)return
    if(dy<=dx*1.2){sheetDrag=null;return}
    g.moved=true
    panel.classList.add('dragging')
  }
  if(e.cancelable)e.preventDefault()
  g.dy=Math.max(0,dy)
  if(!reduced())panel.style.transform='translate3d(0,'+g.dy+'px,0)'
},{passive:false})
panel.addEventListener('touchend',e=>{
  const g=sheetDrag;sheetDrag=null
  if(!g?.moved)return
  if(e.cancelable)e.preventDefault()
  const p=e.changedTouches[0]
  if(!p||p.identifier!==g.id||p.clientY-g.y<Math.min(90,panel.offsetHeight*.22)){
    resetSheetDrag();return
  }
  panel.classList.remove('dragging')
  if(reduced()){dismissSheet();return}
  panel.style.transform='translate3d(0,'+(innerHeight-panel.offsetTop)+'px,0)'
  sheetTimer=setTimeout(()=>{dismissSheet();resetSheetDrag()},180)
},{passive:false})
panel.addEventListener('touchcancel',resetSheetDrag,{passive:true})
panel.addEventListener('close',()=>{if(!panel.open)resetSheetDrag()})
$('dismiss').onclick=dismissSheet
$('sheet').addEventListener('click',e=>{
  if(e.target!==$('sheet'))return
  const r=e.target.getBoundingClientRect()
  const backdrop=document.documentElement.dataset.ui==='glass'&&!panel.classList.contains('threadMenuSheet')
  if(backdrop||e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dismissSheet()
})
$('sheet').addEventListener('cancel',e=>{e.preventDefault();dismissSheet()})
$('sheet').onclose=()=>{if($('sheet').open)return;$('sheet').classList.remove('modelSheet','threadMenuSheet');$('sheet').style.left='';$('sheet').style.top='';if(downloadURL)URL.revokeObjectURL(downloadURL);downloadURL='';$('sheetBody').replaceChildren()}
const effortLabels={none:'关闭',minimal:'最少',low:'低',medium:'中',high:'高',xhigh:'很高',max:'最大',ultra:'超高',persistent:'持续'}
function drawTools(t){
  const p=prefs.get(current),badge=$('modelBadge')
  const name=p?.model?(p.modelName||p.model):(t.model||'跟随对话')
  const effort=p?.model?p.effort:t.effort
  const detail=[name,effortLabels[effort]||effort,!p?.model&&t.model?'跟随对话':''].filter(Boolean).join(' · ')
  const changed=badge.firstElementChild.textContent!==name
  writeText(badge.firstElementChild,name)
  badge.title=detail;badge.setAttribute('aria-label','切换模型，当前'+detail)
  badge.hidden=$('moreTools').hidden=!enabled
  if(changed&&composer.value)resize()
  if(!enabled)expandTools(false)
  $('chooseModel').classList.toggle('on',!!p?.model)
  $('outputs').hidden=!t.files?.length
  $('outputs').setAttribute('aria-label','查看对话文件，共'+(t.files?.length||0)+'个')
  $('stopPC').hidden=!t.sharedTurn
  if(!$('tools').hidden)layoutTools()
  $('conflict').hidden=!conflicts.has(current)
}
$('modelBadge').onclick=()=>$('chooseModel').click()
let sheetRequest=0
$('chooseModel').onclick=async()=>{
  const body=sheet('选择模型'),id=current,request=++sheetRequest
  const wait=el('p','','正在获取可用模型…')
  body.append(wait);$('sheet').classList.add('modelSheet')
  const active=()=>id===current&&request===sheetRequest&&$('sheet').open&&body.contains(wait)
  const old=prefs.get(id)||{}
  const rows=el('div','modelList',''),options=el('div','efforts','')
  rows.setAttribute('role','group');rows.setAttribute('aria-label','模型')
  options.setAttribute('role','group');options.setAttribute('aria-label','推理强度')
  const label=el('b','effortTitle','推理强度')
  const note=el('p','modelNote',''),apply=el('button','solid','应用到此对话')
  const follow={id:'',name:snapshot?.model?'跟随对话 · '+snapshot.model:'跟随对话',efforts:[]}
  let selected=follow,effort=''
  function syncButtons(){
    for(const row of rows.children)row.setAttribute('aria-pressed',String(row.dataset.model===selected.id))
    for(const chip of options.children)chip.setAttribute('aria-pressed',String(chip.dataset.effort===effort))
  }
  function choose(m){
    selected=m
    const values=[...new Set(m.efforts||[])]
    effort=m.id===old.model&&values.includes(old.effort)?old.effort:''
    options.replaceChildren()
    label.hidden=options.hidden=!values.length
    if(values.length)for(const v of ['',...values]){
      const chip=el('button','effortChip',v?(effortLabels[v]||v):'默认')
      chip.dataset.effort=v
      chip.onclick=()=>{effort=v;syncButtons()}
      options.append(chip)
    }
    note.textContent=!m.id?'沿用这条对话的模型和推理强度。':
      snapshot?.canQueue?'当前电脑任务正在执行，排队时需选择「跟随对话」。':'手机直接发起时生效，排队请选「跟随对话」。'
    syncButtons()
  }
  function add(m){
    const row=el('button','modelRow','')
    row.dataset.model=m.id
    const name=el('span','modelName',m.name||m.id)
    const mark=el('span','modelMark','')
    mark.setAttribute('aria-hidden','true')
    row.append(name)
    if(m.id&&m.image===false)row.append(el('small','','仅文本'))
    row.append(mark);row.onclick=()=>choose(m)
    rows.append(row)
  }
  apply.onclick=()=>{
    if(id!==current||!$('sheet').open)return
    prefs.set(id,{...prefs.get(id),model:selected.id,modelName:selected.name||selected.id,effort})
    drawTools(snapshot);$('sheet').close()
  }
  try{
    const {models}=await ask({op:'models'})
    if(!active())return
    add(follow)
    for(const m of models||[])add(m)
    choose(models?.find(m=>m.id===old.model)||follow)
    if(!models?.length)note.textContent='电脑暂未返回模型，可以继续跟随原对话。'
    body.replaceChildren(rows,label,options,note,apply)
    requestAnimationFrame(()=>{
      const row=rows.querySelector('[aria-pressed="true"]')
      if(row&&row.offsetTop+row.offsetHeight>rows.clientHeight)rows.scrollTop=Math.max(0,row.offsetTop-(rows.clientHeight-row.offsetHeight)/2)
    })
  }catch(e){
    if(!active())return
    add(follow);choose(follow);note.textContent=e.message+' 仍可选择跟随对话。'
    body.replaceChildren(rows,note,apply)
  }
}
$('outputs').onclick=()=>{
  const body=sheet('对话文件')
  for(const f of snapshot.files||[]){
    const b=el('button','resultFile','')
    b.dataset.icon=/\.(png|jpe?g|webp|gif)$/i.test(f.name)?'photo':'file'
    b.append(el('span','fileName',f.name),el('small','',sizeLabel(f.size)))
    b.onclick=()=>preview(f,current);body.append(b)
  }
}
const imageKinds=new Set(['image/jpeg','image/png','image/webp','image/gif'])
const fileKinds={pdf:'application/pdf',zip:'application/zip',docx:'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  xlsx:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',pptx:'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  heic:'image/heic',heif:'image/heif',mp3:'audio/mpeg',wav:'audio/wav',m4a:'audio/mp4'}
const inlineImages=new Map()
let imageQueue=[],imageJobs=0
function clearReplyMedia(keep=new Set(),disconnect=true){
  for(const [key,entry] of inlineImages)if(!keep.has(key)){
    if(entry.url)URL.revokeObjectURL(entry.url)
    inlineImages.delete(key)
  }
  imageQueue=imageQueue.filter(card=>card.isConnected&&keep.has(card.file.key))
  if(disconnect&&!keep.size)imageObserver?.disconnect()
}
async function readOutput(file,id,active,progress=()=>{}){
  const session=ws,step=262144,size=file.size
  if(!Number.isSafeInteger(size)||size<0||size>64*1024*1024)throw Error('文件过大，请在电脑端打开。')
  let received=0,kind=''
  const parts=[]
  await transferWindow(Math.max(1,size),step,3,async offset=>{
    if(!active()||current!==id||!paired||session!==ws)throw Error('连接已变化，点按重试。')
    const r=await ask({op:'download',key:file.key,id,offset})
    if(!active()||current!==id||session!==ws)throw Error('已停止读取。')
    if(r.offset!==offset||r.size!==size)throw Error('文件已变更，请刷新。')
    if(!offset)kind=r.kind
    const binary=atob(r.data)
    if(binary.length!==Math.min(step,size-offset))throw Error('文件传输中断。')
    const bytes=new Uint8Array(binary.length)
    for(let j=0;j<binary.length;j++)bytes[j]=binary.charCodeAt(j)
    parts[offset/step]=bytes
    received+=bytes.length;progress(Math.round(received/Math.max(1,size)*100))
  })
  const type=imageKinds.has(kind)||kind==='text/plain'||kind==='application/pdf'?kind:
    fileKinds[file.name.split('.').pop().toLowerCase()]||'application/octet-stream'
  return new File(parts,file.name,{type})
}
function inlineSource(file,id){
  let entry=inlineImages.get(file.key)
  if(!entry){
    entry={};inlineImages.set(file.key,entry)
    const active=()=>inlineImages.get(file.key)===entry&&current===id&&activeView==='chat'
    entry.ready=readOutput(file,id,active).then(data=>{
      if(!active())throw Error('已停止预览。')
      if(imageKinds.has(data.type))entry.url=URL.createObjectURL(data)
      return data
    }).catch(e=>{if(active())inlineImages.delete(file.key);throw e})
  }
  return entry
}
function pumpImages(){
  while(imageJobs<2&&imageQueue.length){
    const card=imageQueue.shift()
    if(!card.nearby||!card.isConnected||card.thread!==current||activeView!=='chat')continue
    const info=card.querySelector('small:last-child'),img=card.querySelector('img')
    info.textContent='加载中…';imageJobs++
    const entry=inlineSource(card.file,current)
    entry.ready.then(()=>{
      if(!card.nearby||!card.isConnected||card.thread!==current)return
      if(!entry.url)throw Error()
      img.onerror=()=>{img.hidden=true;info.textContent='点按下载'}
      img.src=entry.url;img.hidden=false;info.textContent='查看原图'
    }).catch(()=>{info.textContent='点按查看'}).finally(()=>{imageJobs--;pumpImages()})
  }
}
const imageObserver=window.IntersectionObserver?new IntersectionObserver(entries=>{
  for(const e of entries){
    const card=e.target
    card.nearby=e.isIntersecting
    if(e.isIntersecting){
      if(!imageQueue.includes(card))imageQueue.push(card)
    }else{
      const img=card.querySelector('img')
      img.hidden=true;img.removeAttribute('src')
    }
  }
  // Release offscreen originals and decoded pixels on long, image-heavy threads.
  const visible=new Set(Array.from($('entries').querySelectorAll('.replyFile')).filter(c=>c.nearby).map(c=>c.file.key))
  if(inlineImages.size>5)clearReplyMedia(visible,false)
  pumpImages()
},{root:messages,rootMargin:'100px 0px'}):null
function outputCard(file,id){
  const card=el('button','replyFile',''),image=/\.(png|jpe?g|webp|gif)$/i.test(file.name)
  card.type='button';card.file=file;card.thread=id
  card.setAttribute('aria-label','预览和保存 '+file.name)
  if(image&&file.size<=8*1024*1024&&imageObserver){
    const img=el('img','','');img.alt=file.name;img.hidden=true;img.decoding='async'
    const frame=el('span','replyFrame','')
    frame.append(img);card.append(frame);imageObserver.observe(card)
  }
  const meta=el('span','replyMeta','')
  meta.append(glyph(image?'M3 4h18v16H3zM3 16l6-6 5 5 3-3 4 4M15 8h1':'M5 3h9l5 5v13H5zM14 3v6h5M8 13h8M8 17h6'),
    el('span','',file.name),el('small','',sizeLabel(file.size)),el('small','',image?'查看原图':'预览 / 保存'))
  card.append(meta);card.onclick=()=>preview(file,id)
  return card
}
function appendReply(part,text,m,t){
  if(m.role!=='bot'||!t.files?.length){part.append(text);return}
  const refs=new Map((m.fileRefs||[]).map(r=>[r.link,r.key]))
  let pos=0
  for(const match of text.matchAll(/!?\[[^\]\n]{0,250}\]\((<[^>\n]{1,700}>|(?:[^()\n]|\([^()\n]{0,200}\)){1,700})\)/g)){
    let file=t.files.find(f=>f.key===refs.get(match[0]))
    // Legacy relays only return names. Never guess between duplicate names.
    if(!file&&t.legacyFiles&&!match[1].includes('://')){
      try{
        const name=decodeURIComponent(match[1].replace(/^<|>$/g,'')).split(/[\\/]/).pop()
        const matches=t.files.filter(f=>f.name===name)
        if(matches.length===1)file=matches[0]
      }catch{}
    }
    if(!file)continue
    part.append(text.slice(pos,match.index),outputCard(file,t.id))
    pos=match.index+match[0].length
  }
  part.append(text.slice(pos))
}
function saveControls(body,data,heading){
  const image=imageKinds.has(data.type),payload={files:[data]}
  let share=false
  try{share=!!navigator.share&&navigator.canShare?.(payload)}catch{}
  const actions=el('div','saveActions','')
  if(share){
    const button=el('button','solid',image?'保存图片 / 分享':'存储到文件 / 分享')
    button.type='button'
    button.onclick=async()=>{
      try{await navigator.share(payload)}
      catch(e){if(e.name!=='AbortError')heading.textContent='系统分享不可用，请点下载。'}
    }
    actions.append(button)
  }
  const save=el('a',share?'saveDirect':'solid',image?'下载原图':'下载文件')
  save.href=downloadURL;save.download=data.name
  actions.append(save);body.append(actions)
  if(image)body.append(el('p','modelNote',share?'在分享菜单中选择「存储图像」，也可以长按图片保存。':'长按图片可打开系统菜单，或下载原图。'))
}
async function preview(file,id){
  const body=sheet(file.name),heading=el('p','','正在读取…')
  const active=()=>heading.isConnected&&$('sheet').open&&id===current
  body.append(heading)
  try{
    const data=await (inlineImages.get(file.key)?.ready||readOutput(file,id,active,n=>heading.textContent='读取中 '+n+'%'))
    if(!active())return
    downloadURL=URL.createObjectURL(data)
    heading.textContent=sizeLabel(file.size)
    if(imageKinds.has(data.type)){
      const img=el('img','originalImage','');img.alt=file.name;img.src=downloadURL;body.append(img)
      img.onerror=()=>{img.remove();heading.textContent='无法预览，可以下载原图。'}
    }else if(data.type==='text/plain'){
      const text=await data.slice(0,200000).text()
      if(!active())return
      body.append(el('pre','',text+(file.size>200000?'\n…仅预览前 200 KB':'')))
    }else if(data.type==='application/pdf'){
      const open=el('a','solid','打开 PDF 预览');open.href=downloadURL;open.target='_blank';open.rel='noopener noreferrer';body.append(open)
    }
    saveControls(body,data,heading)
  }catch(e){
    if(!active())return
    heading.textContent=e.message
    const retry=el('button','solid','重新读取');retry.onclick=()=>preview(file,id);body.append(retry)
  }
}
$('stopPC').onclick=()=>{if(snapshot?.sharedTurn&&confirm('确定停止电脑端正在执行的这轮任务？'))act('stopDesktop',{turn:snapshot.sharedTurn})}

function syncView(t){
  const id=t.id,d=t.draft
  if(!d||!syncOn(id)||id!==current||saving.has(id)||composing)return
  if(versions.get(id)===d.rev)return
  // A fresh desktop process has no copy yet. Keep a nonempty phone draft.
  if(!d.rev&&composer.value&&versions.get(id)){
    versions.set(id,0);dirty.add(id);saveDraft(id,composer.value);return
  }
  if(dirty.has(id)&&d.text!==composer.value){
    conflicts.set(id,d);$('conflict').hidden=false;return
  }
  conflicts.delete(id);dirty.delete(id);versions.set(id,d.rev)
  if(composer.value!==d.text){composer.value=d.text;resize()}
  drafts.set(id,d.text)
}
function saveDraft(id,value){
  if(!syncOn(id)||conflicts.has(id))return draftWrites
  dirty.add(id)
  draftWrites=draftWrites.then(async()=>{
    if(!paired||conflicts.has(id)||!syncOn(id)||!dirty.has(id)||(id===current&&composing))return
    if(drafts.get(id)!==value)return
    saving.add(id);draftEpoch++
    try{
      const res=await ask({op:'draft',id,text:value,rev:versions.get(id)??0})
      if(!syncOn(id))return
      if(res.conflict&&res.text!==value){
        conflicts.set(id,res);if(current===id)$('conflict').hidden=false;return
      }
      versions.set(id,res.rev)
      if(drafts.get(id)===value)dirty.delete(id)
    }finally{saving.delete(id);draftEpoch++}
  }).catch(()=>{if(paired)toast('草稿暂未同步，已保留手机文字。')})
  return draftWrites
}
function flushDraft(){
  clearTimeout(draftTimer);draftTimer=null
  if(current&&!composing&&dirty.has(current))return saveDraft(current,composer.value)
  return draftWrites
}
function textChanged(){
  resize();updateInput()
  const id=current,v=composer.value
  if(!id)return
  drafts.set(id,v)
  if(!syncOn(id))return
  dirty.add(id);clearTimeout(draftTimer)
  if(!composing)draftTimer=setTimeout(()=>{draftTimer=null;saveDraft(id,v)},300)
}
composer.addEventListener('compositionstart',()=>{composing=true;clearTimeout(draftTimer)})
composer.addEventListener('compositionend',()=>{composing=false;textChanged()})
document.addEventListener('visibilitychange',()=>{if(document.hidden)flushDraft()})
window.addEventListener('pagehide',flushDraft)
async function checkDraft(){
  const id=current,epoch=draftEpoch
  if(!syncOn(id)||!paired||busy||document.hidden||foregroundProbe||composing||reading||draftPoll||saving.has(id))return
  if(dirty.has(id)){if(!conflicts.has(id)&&!draftTimer)await flushDraft();return}
  draftPoll=true
  try{
    const d=await ask({op:'draft',id})
    if(current===id&&!busy&&epoch===draftEpoch&&versions.get(id)!==d.rev){syncView({id,draft:d});updateInput()}
  }catch{}finally{draftPoll=false}
}
setInterval(checkDraft,1100)
$('keepLocal').onclick=()=>{
  versions.set(current,conflicts.get(current).rev);conflicts.delete(current);drawTools(snapshot);saveDraft(current,$('input').value)
}
$('useRemote').onclick=()=>{
  const draft=conflicts.get(current);dirty.delete(current);conflicts.delete(current);versions.delete(current)
  syncView({id:current,draft});drawTools(snapshot);updateInput()
}

function updateInput(){
  let state=snapshot?.state,running=state==='running'
  const queue=state==='desktop'&&snapshot?.canQueue
  const writable=queue||['idle','unknown','changed'].includes(state)
  $('input').disabled=busy||(!paired&&!(current&&snapshot&&record&&!userClosed))||(!writable&&!running&&state!=='queued')
  $('send').setAttribute('aria-label',queue?'排队发送':'发送')
  $('send').hidden=running;$('stop').hidden=!running
  $('stop').disabled=busy||!paired
  $('send').disabled=busy||!paired||!writable||(!$('input').value.trim()&&!chosen().length)
  for(const k of ['pick','chooseModel','modelBadge','moreTools','stopPC','outputs'])$(k).disabled=busy||!paired
  if(!$('choiceCard').hidden)$('choiceCard').sync?.()
  $('inbox').disabled=busy
  $('back').disabled=busy&&openingId===null
  original.disabled=busy||!paired
  $('new').disabled=busy||!paired
  $('deny').disabled=$('allow').disabled=busy||!paired
  $('input').placeholder=queue?'发送后排队…':state==='queued'||running?'写下一条消息…':state==='desktop'?'等待任务完成…':'给 Codex 发消息…'
}
$('jumpEnd').onclick=()=>{
  messages.scrollTo({top:messages.scrollHeight,behavior:reduced()?'instant':'smooth'})
}
function resize(){$('input').style.height='auto';$('input').style.height=Math.min(130,$('input').scrollHeight)+'px'}
function queueDetails(t){
  const note=t.notice||'已排队，等待电脑端接收。'
  const label=note.includes('暂时无法确认')?'待确认':note.includes('离开队列')?'核对中':note.includes('仍在排队')?'等待接收':'排队中'
  return {note,label,text:t.queuePreview||'等待电脑接收'}
}
$('pendingBar').onclick=()=>{
  if(snapshot?.state!=='queued')return
  const {note,text}=queueDetails(snapshot)
  const body=sheet('排队消息')
  const detail=el('p','',text),status=el('p','',note)
  status.id='pendingNote';detail.id='pendingBody'
  body.append(status,detail)
}
let thinkingClock=null,thinkingTimer=0
function thinkingText(seconds){
  const h=Math.floor(seconds/3600),m=Math.floor(seconds/60)%60,s=seconds%60
  return '已思考 '+(h?h+' 小时 ':'')+(h||m?m+' 分 ':'')+s+' 秒'
}
function stopThinkingClock(){
  clearTimeout(thinkingTimer);thinkingTimer=0;thinkingClock=null
  $('activity').hidden=true
}
function tickThinking(){
  clearTimeout(thinkingTimer)
  if(!thinkingClock||activeView!=='chat'||document.hidden||!paired)return
  const elapsed=Math.max(0,Date.now()-thinkingClock.origin)
  writeText($('thinkingTime'),thinkingText(Math.floor(elapsed/1000)))
  thinkingTimer=setTimeout(tickThinking,Math.max(50,1000-elapsed%1000))
}
function syncThinking(t,working){
  if(!working){stopThinkingClock();return}
  $('activity').hidden=false
  const valid=Number.isFinite(t.elapsedMs)&&t.elapsedMs>=0&&t.startedAt>0
  if(valid){
    // Use the computer's elapsed interval so a phone with a different clock
    // still shows the same duration after reconnecting or switching chats.
    const origin=Date.now()-t.elapsedMs
    const same=thinkingClock?.id===t.id&&thinkingClock.start===t.startedAt
    if(!same||Math.abs(thinkingClock.origin-origin)>1500)
      thinkingClock={id:t.id,start:t.startedAt,origin}
  }else if(t.localStartedAt){
    thinkingClock={id:t.id,start:null,origin:t.localStartedAt}
  }else if(thinkingClock?.id!==t.id){
    thinkingClock=null
  }
  if(thinkingClock)tickThinking()
  else writeText($('thinkingTime'),'思考中…')
}
document.addEventListener('visibilitychange',tickThinking)
// Answers stay separate from the conversation composer and never auto-submit.
const choiceDrafts=new Map()
function choiceDraft(t){
  const key=t.id+':'+t.choice.key
  if(!choiceDrafts.has(key)){
    choiceDrafts.set(key,{page:0,values:t.choice.questions.map(()=>({index:null,text:''})),fold:false})
    if(choiceDrafts.size>24)choiceDrafts.delete(choiceDrafts.keys().next().value)
  }
  return choiceDrafts.get(key)
}
function drawChoice(t){
  const card=$('choiceCard'),g=t.choice
  if(!g?.questions?.length){
    if(card.dataset.thread===t.id)choiceDrafts.delete(card.dataset.token)
    card.hidden=true;card.replaceChildren();card.dataset.stamp='';card.sync=null
    return
  }
  const state=choiceDraft(t),token=t.id+':'+g.key
  const stamp=JSON.stringify([token,g.mode,state.page,!!g.canQueue,state.fold])
  if(card.dataset.stamp===stamp)return
  card.dataset.stamp=stamp;card.dataset.token=token;card.dataset.thread=t.id
  card.replaceChildren();card.hidden=false
  if(!state.fold)$('bottom').scrollTop=0
  card.onpointerdown=e=>{if(e.target.closest('button')&&document.activeElement?.classList.contains('choiceText'))e.preventDefault()}
  const n=state.page,q=g.questions[n],value=state.values[n],last=n===g.questions.length-1
  const top=el('button','choiceTop','')
  top.type='button';top.setAttribute('aria-expanded',String(!state.fold))
  top.append(el('span','',state.fold?q.title:'等待你回答'),el('small','',(g.questions.length>1?(n+1)+' / '+g.questions.length+'   ':'')+(state.fold?'展开':'收起')))
  top.onclick=()=>{state.fold=!state.fold;drawChoice(snapshot)}
  card.append(top)
  if(state.fold)return
  const area=el('div','choiceBody',''),question=el('div','choiceTitle',q.title)
  question.id='choiceTitle';area.append(question)
  const options=el('div','choiceOptions','')
  options.setAttribute('role','group');options.setAttribute('aria-labelledby',question.id)
  area.append(options)
  const controls=el('div','choiceActions','')
  const send=el('button','choiceSend solid',!last?'下一题':g.mode==='queue'?'排队发送':g.mode==='followup'?'发送到原对话':'提交回答')
  send.type='button'
  let field
  function markChoice(){
    Array.from(options.children).forEach((b,i)=>b.setAttribute('aria-pressed',String(value.index===i)))
    send.disabled=busy||!paired||state.sending||(!Number.isInteger(value.index)&&!value.text.trim())||
      (last&&g.mode==='queue'&&!g.canQueue)
  }
  for(const [i,opt] of q.options.entries()){
    const btn=el('button','choiceOption','');btn.type='button'
    const copy=el('span','',opt.label)
    if(opt.description)copy.append(el('small','',opt.description))
    btn.append(el('i','',''),copy)
    btn.onclick=()=>{value.index=i;value.text='';if(field){field.value='';field.blur()}markChoice()}
    options.append(btn)
  }
  if(q.custom){
    field=el('textarea','choiceText','')
    field.rows=1;field.maxLength=3000;field.autocomplete='off'
    field.placeholder=q.options.length?'或输入其他回答':'输入你的回答'
    field.setAttribute('aria-label',field.placeholder);field.value=value.text
    field.addEventListener('focus',settleComposer);field.addEventListener('blur',settleComposer)
    field.onfocus=field.oninput=()=>{value.index=null;value.text=field.value;markChoice()}
    area.append(field)
  }
  if(n){
    const prev=el('button','choicePrev','上一题');prev.type='button'
    prev.onclick=()=>{state.page--;drawChoice(snapshot)}
    controls.append(prev)
  }
  const note=el('small','choiceNote',g.mode==='queue'?(g.canQueue?'电脑正占用对话，回答将排队':'暂时无法排队，请在电脑查看'):g.mode==='followup'?'本轮已结束，回答将继续原对话':'')
  note.setAttribute('role','status')
  controls.append(note,send);card.append(area,controls)
  send.onclick=async()=>{
    if(send.disabled||state.sending||busy||!paired||current!==t.id||snapshot?.choice?.key!==g.key)return
    if(!last){state.page++;drawChoice(snapshot);return}
    const answers=state.values.map(v=>Number.isInteger(v.index)?{index:v.index}:{text:v.text.trim()})
    const session=ws
    state.sending=true;busy=true;updateInput();note.textContent='正在提交…'
    try{
      const result=await ask({op:'answer',id:t.id,key:g.key,mode:g.mode,queue:g.mode==='queue',answers})
      if(!result?.ok)throw Error('未确认提交，请刷新核对。')
      choiceDrafts.delete(token)
      if(session===ws&&current===t.id&&snapshot?.choice?.key===g.key){
        renderChat({...snapshot,choice:null,draft:undefined,...(result.queued?{state:'queued',queuePreview:result.queuePreview||'已提交回答'}:{})})
        toast(result.queued?'回答已排队，等待电脑接收':'已提交回答')
      }
    }catch(e){if(session===ws&&current===t.id){note.textContent=e.message;toast(e.message)}}
    finally{
      state.sending=false
      if(session===ws||!ws){busy=false;updateInput();refresh();pollInbox()}
    }
  }
  card.sync=()=>{for(const el of card.querySelectorAll('button,textarea'))el.disabled=busy||!paired;markChoice()}
  markChoice()
}
function taskUI(t){
  const pending=t.state==='queued'&&t.queuePreview!==null
  const working=paired&&!t.approval&&!t.choice&&(t.working??['desktop','running','queued'].includes(t.state))
  syncThinking(t,working)
  $('emptyChat').hidden=!!t.items.length||working||pending||!!t.approval||!!t.choice
  const bar=$('pendingBar')
  bar.hidden=!pending
  if(pending){
    const {label,text,note}=queueDetails(t)
    writeText($('pendingLabel'),label);writeText($('pendingText'),text)
    bar.classList.toggle('attention',label!=='排队中')
    if($('pendingNote')){writeText($('pendingNote'),note);writeText($('pendingBody'),text)}
  }else{
    writeText($('pendingText'),'')
    if($('pendingBody')&&$('sheet').open)dismissSheet()
  }
  const hint=pending?'':t.notice||(t.kind==='fork'?'当前是分叉，消息只发往这条分叉。':'')
  $('hint').hidden=!hint||!!t.approval;writeText($('hint'),hint)
}
function renderChat(t,first=false){
  // Older hosts add a temporary bubble to these specific queued responses.
  if(t.state==='queued'&&t.queuePreview===undefined&&t.items.at(-1)?.role==='me'&&
      /^(已排队，|消息仍在排队，|消息已离开队列，)/.test(t.notice||'')){
    t={...t,queuePreview:t.items.at(-1).text,items:t.items.slice(0,-1)}
  }
  const prevState=snapshot?.state
  snapshot=t;syncView(t);drawTools(t);if(first)drawFiles();const log=$('entries')
  $('title').firstElementChild.textContent=t.title;$('title').lastElementChild.textContent=subtitle(t)
  original.hidden=!t.originalId
  if(first){atBottom=true;$('jumpEnd').hidden=true;$('bottom').scrollTop=0;$('tools').scrollLeft=0}
  const previousHash=lastHash,hash=JSON.stringify([t.items,t.files])
  const fileHash=JSON.stringify(t.files||[])
  t.legacyFiles=!t.items.some(m=>m.fileRefs!==undefined)
  if(first||hash!==lastHash){
    lastHash=hash
    const prior=first?[]:Array.from(log.children)
    clearReplyMedia(first?new Set():new Set((t.files||[]).map(f=>f.key)))
    if(first)log.replaceChildren()
    for(let i=0;i<t.items.length;i++){
      const m=t.items[i],old=prior[i],cls='msg '+m.role
      const refs=m.role==='bot'?(t.legacyFiles?fileHash:JSON.stringify(m.fileRefs)):''
      if(old&&old.className===cls&&old.messageText===m.text&&old.refs===refs)continue
      if(old)old.querySelectorAll('.replyFile').forEach(c=>imageObserver?.unobserve(c))
      const part=el('div',cls,'');part.messageText=m.text;part.refs=refs
      m.text.split(/\x60\x60\x60/).forEach((s,k)=>{
        if(k%2)part.append(el('pre','',s.replace(/^[\w+-]*\n/,'').trimEnd()))
        else appendReply(part,s,m,t)
      })
      if(old)old.replaceWith(part);else log.append(part)
    }
    while(log.children.length>t.items.length){
      log.lastElementChild.querySelectorAll('.replyFile').forEach(c=>imageObserver?.unobserve(c))
      log.lastElementChild.remove()
    }
  }
  const a=t.approval
  $('permission').hidden=!a
  if(a){
    if($('permission').dataset.key!==a.key){$('permission').dataset.key=a.key;$('toast').hidden=true}
    $('permission').querySelector('b').textContent='待审批 · '+a.kind
    const pre=$('permission').querySelector('pre')
    if(pre.textContent!==a.detail){pre.textContent=a.detail;pre.scrollTop=0}
    $('allow').hidden=a.canAccept===false;$('deny').hidden=a.canDecline===false
    $('allow').textContent=a.kind==='本轮权限'?'允许本轮':'允许这次'
  }
  drawInbox(inboxItems)
  drawChoice(t)
  taskUI(t)
  updateInput()
  if(atBottom&&(first||hash!==previousHash||prevState!==t.state)){messages.scrollTop=messages.scrollHeight;$('jumpEnd').hidden=true}
  markVisibleReply(t)
}
messages.addEventListener('scroll',()=>{if(messages.scrollHeight-messages.scrollTop-messages.clientHeight<30)markVisibleReply(snapshot)},{passive:true})
let ask=async()=>{throw Error('尚未连接')}
let retryRead=false
async function refresh(manual=false){
  if(busy||!paired||document.hidden)return
  if(reading){retryRead=true;return}
  reading=true
  const id=current,viewVersion=route,session=ws
  if(manual)$('refreshList').classList.add('syncing')
  try{
    if(id){
      const epoch=draftEpoch,t=await ask({op:'read',id})
      if(epoch!==draftEpoch)delete t.draft
      if(viewVersion===route&&session===ws&&id===current&&!busy&&t.id===id)renderChat(t)
    }else{
      const r=await ask({op:'list'})
      if(viewVersion===route&&session===ws&&!current&&!busy){
        renderList(r)
        lastListSync=Date.now();syncDrawer()
        if(manual)toast('对话已刷新')
      }
    }
  }catch(e){if(paired&&session===ws&&viewVersion===route)toast(e.message)}finally{
    reading=false;$('refreshList').classList.remove('syncing')
    if(retryRead){retryRead=false;queueMicrotask(()=>refresh())}
  }
}
$('refreshList').onclick=()=>{if(!paired){resumeConnection();return}refresh(true)}
let route=0,openingId=null,pendingRead='',openTimer=0
function selectAfterSync(id=''){
  rowNodes.get(pendingRead)?.classList.remove('waiting')
  pendingRead=id
  if(id)rowNodes.get(id)?.classList.add('waiting')
}
function openSelection(){
  if(!pendingRead||!paired||busy||document.hidden||activeView!=='home'||noticeId)return false
  const id=pendingRead
  selectAfterSync()
  if(!rowsData.some(t=>t.id===id)){toast('这条对话不在当前账号的最近列表中。');return false}
  openChat(id)
  return true
}
function stopOpening(){
  clearTimeout(openTimer);openingId=null
  $('opening').hidden=true;$('chat').classList.remove('loadingThread');$('chat').removeAttribute('aria-busy')
}
async function openChat(id){
  if(busy)return
  if(id&&activeView==='home'&&!userClosed&&(!paired||foregroundProbe)){
    // Keep the list interactive while iOS checks a resumed connection.
    // Only a read is deferred, and the most recent tap wins.
    selectAfterSync(pendingRead===id?'':id)
    if(!paired)resumeConnection()
    return
  }
  if(!paired){
    if(id&&!userClosed){
      pendingRead=id;status('正在重连');toast('连接恢复后将打开这条对话。');connect()
    }else toast('暂未连接，请稍后重试。')
    return
  }
  const turn=++route,fromList=activeView==='home',old=current,session=ws
  selectAfterSync();busy=true;openingId=id
  const t0=rowsData.find(t=>t.id===id)||inboxItems.find(t=>t.id===id)
  if(fromList){
    $('title').firstElementChild.textContent=t0?.title||(id?'打开对话':'新对话')
    $('title').lastElementChild.textContent=t0?subtitle(t0):''
    $('opening').hidden=false;$('chat').classList.add('loadingThread')
    $('openingText').textContent=id?'正在读取消息…':'正在创建对话…'
    $('chat').setAttribute('aria-busy','true')
    homeTop=home.scrollTop
    $('find').blur()
    show('chat')
  }else $('chat').setAttribute('aria-busy','true')
  updateInput()
  openTimer=setTimeout(()=>{if(turn===route)$('openingText').textContent='仍在等待电脑响应，可以先返回列表。'},3800)
  try{
    const t=await ask(id?{op:'read',id}:{op:'new'})
    if(turn!==route||session!==ws||!paired)return
    if(!t?.id||id&&id!==t.id)throw Error('会话编号不匹配，请回到列表重试。')
    stopOpening();current=t.id;selectedThread=t.id;draftEpoch++;composing=false
    updateBackDot()
    try{if(t.target)sessionStorage.setItem('pc-open:'+pageURL,t.target)}catch{}
    if(!fromList)show('chat')
    composer.value=drafts.get(current)||'';resize();renderChat(t,true)
    if(fromList){enter(messages,0,5,145);edgeTip()}
    if(syncOn(current)&&!t.draft?.rev&&!conflicts.has(current)){
      versions.set(current,0);drafts.set(current,composer.value);saveDraft(current,composer.value)
    }
  }catch(e){
    if(turn!==route)return
    if(fromList&&activeView==='chat'){current='';snapshot=null;show('home')}
    else current=old
    toast(e.message)
  }finally{if(turn===route){stopOpening();busy=false;updateInput()}}
}
function goBack(fromSwipe=false){
  if(!canReturn())return
  if(openingId!==null){busy=false;stopOpening()}
  else if(current){flushDraft();drafts.set(current,composer.value)}
  route++;draftEpoch++;composing=false;current='';snapshot=null;pendingRead=''
  try{sessionStorage.removeItem('pc-open:'+pageURL)}catch{}
  show('home',fromSwipe);updateInput();refresh()
}
$('back').onclick=()=>goBack()
$('new').onclick=()=>openChat('')
$('input').oninput=textChanged
async function act(op,extra={}){
  if(busy||!current||!paired)return
  expandTools(false);busy=true;updateInput();const id=current,keys=[],files=chosen(),pref=prefs.get(id)||{}
  try{
    if(op==='send'){
      draftEpoch++;clearTimeout(draftTimer)
      if(syncOn(id)){
        if(dirty.has(id))await saveDraft(id,$('input').value)
        await draftWrites
        if(conflicts.has(id))throw Error('请先选择要保留的草稿。')
        if(dirty.has(id))throw Error('草稿暂未同步，请稍后重试。')
        extra.draftRev=versions.get(id)??0
      }
      if(files.length){await transfer(id,files,keys);extra.attachments=keys}
      if(pref.model){extra.model=pref.model;extra.effort=pref.effort}
    }
    const result=await ask({op,id,...extra})
    if(op==='send'){
      picks.delete(id);drawFiles()
      if(result.draft&&!result.draft.conflict)versions.set(id,result.draft.rev)
      draftEpoch++;if(!result.queued)atBottom=true
    }
    if(op==='send'&&$('input').value.trim()===extra.text){$('input').value='';drafts.delete(id);resize()}
    if(op==='send'&&result.draft?.conflict){syncView({id,draft:result.draft});toast('消息已发送。电脑同时修改了草稿，新内容已保留。')}
    if(op==='send'){
      const text=[extra.text,...files.map(f=>f.name)].filter(Boolean).join('\n')
      const next={...snapshot,canQueue:false,working:true,draft:undefined,notice:''}
      if(result.queued)renderChat({...next,state:'queued',queuePreview:result.queuePreview||text})
      else renderChat({...next,state:'running',localStartedAt:Date.now(),startedAt:null,elapsedMs:null,queuePreview:null,items:[...snapshot.items,{role:'me',text}]})
    }
  }catch(e){
    toast(e.message)
    if(paired)for(const key of keys)ask({op:'uploadCancel',id,key}).catch(()=>{})
  }
  finally{busy=false;progress('');drawFiles();updateInput();refresh()}
}
$('compose').onsubmit=e=>{e.preventDefault();if(!composing&&!$('send').disabled)act('send',{text:$('input').value.trim(),queue:snapshot?.canQueue===true})}
$('input').onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)&&!e.isComposing){e.preventDefault();$('compose').requestSubmit()}}
$('stop').onclick=()=>act('stop')
function decide(decision){
  const item=snapshot?.approval
  if(!item||busy||!paired)return
  if(decision==='accept'&&!confirm((item.kind==='本轮权限'?'仅为当前这轮授予所列权限？':'仅允许这一次操作？')+'\n'+snapshot.title))return
  act('decide',{key:item.key,decision}).finally(pollInbox)
}
$('allow').onclick=()=>decide('accept')
$('deny').onclick=()=>decide('decline')
const pageURL=new URL('./',location.href).href
const isPages=/^[a-z0-9-]+\.github\.io$/i.test(location.hostname)
const isTunnel=/^[a-z0-9-]+\.trycloudflare\.com$/i.test(location.hostname)
const fragment=location.hash.slice(1)
if(fragment)history.replaceState(null,'',location.pathname)
let noticeId=/^notice=([a-f0-9]{32})$/.exec(fragment)?.[1]||'',openingNotice=false
async function followNotice(){
  if(!noticeId||openingNotice||!paired||busy||document.hidden)return
  const target=noticeId,session=ws
  openingNotice=true
  try{
    const data=await ask({op:'list'})
    if(session!==ws||!paired||busy||target!==noticeId||document.hidden)return
    const found=data.threads.find(t=>t.target===target)
    noticeId=''
    if(!found){toast('当前账号找不到这条对话。');return}
    if(current===found.id){refresh();return}
    if(current){flushDraft();drafts.set(current,composer.value)}
    if(activeView==='home')renderList(data)
    await openChat(found.id)
  }catch{toast('连接恢复后将重试打开通知。')}
  finally{openingNotice=false}
}
const workerURL=new URL('notify.js?v=53',pageURL).href
async function latestWorker(){
  const reg=await navigator.serviceWorker.register(workerURL,{scope:'./',updateViaCache:'none'})
  if(reg.scope!==pageURL)throw Error('通知地址不匹配。')
  // Registration may resolve while an older worker is still active.
  for(let i=0;i<80;i++){
    if(reg.active?.scriptURL===workerURL&&reg.active.state==='activated')return reg
    await new Promise(resolve=>setTimeout(resolve,100))
  }
  throw Error('通知组件正在更新，请稍后再试。')
}
function checkWorker(reg,test=false){
  return new Promise((resolve,reject)=>{
    const {port1,port2}=new MessageChannel()
    const timeout=setTimeout(()=>{port1.close();reject(Error('通知组件未响应，请重新打开应用。'))},5000)
    port1.onmessage=({data})=>{
      clearTimeout(timeout);port1.close()
      if(data?.version===53&&data.ok)resolve(true)
      else reject(Error('未能显示预览，请检查通知权限。'))
    }
    reg.active.postMessage({type:'pocket-worker-check',test},[port2])
  })
}
if(isPages&&'serviceWorker' in navigator){
  navigator.serviceWorker.addEventListener('message',e=>{
    if(e.data?.type==='pocket-notice-shown'&&/^[a-f0-9]{24}$/.test(e.data.receipt)){
      shownReceipt=e.data.receipt;return
    }
    if(e.data?.type!=='pocket-notice'||!/^[a-f0-9]{32}$/.test(e.data.target))return
    noticeId=e.data.target;followNotice()
  })
  navigator.serviceWorker.getRegistration(pageURL).then(reg=>{
    if(reg?.scope===pageURL)return latestWorker()
  }).catch(()=>{})
}
window.addEventListener('hashchange',()=>{
  const id=/^#notice=([a-f0-9]{32})$/.exec(location.hash)?.[1]
  if(id){noticeId=id;history.replaceState(history.state,'',location.pathname);followNotice()}
})
const scan=isPages && /^pc3=([a-f0-9]{20,64})\.([\w-]{43})$/.exec(fragment)
let raw=scan?scan[2]:isTunnel?fragment:'',gist=scan?scan[1]:'',record=null,connecting=false
let lastURL='',candidate='',nextRead=0,latest=0,fetchError='',refreshAddress=false
const validRelay=url=>typeof url==='string'&&/^https:\/\/[a-z0-9-]{1,63}\.trycloudflare\.com$/.test(url)
function resetAddress(){
  lastURL=candidate=fetchError='';refreshAddress=false
  latest=nextRead=blockedUntil=limitedAttempts=lookupFailures=0
  clearTimeout(retryTimer)
}
const standalone=!!navigator.standalone||matchMedia('(display-mode: standalone)').matches
// A Safari system swipe may consume the touch stream before the page sees it.
// Keep one same-URL entry above the list. Never store pairing data or thread IDs.
let poppingList=false,edge=null
const chatPage=$('chat')
shell.classList.toggle('installed',standalone)
let edgeTipShown=false
function edgeTip(){
  if(!standalone||edgeTipShown||!$('toast').hidden||snapshot?.approval||snapshot?.choice||$('sheet').open)return
  edgeTipShown=true
  try{
    if(localStorage.getItem('pocket-edge-tip-37'))return
    localStorage.setItem('pocket-edge-tip-37','1')
  }catch{}
  toast('从屏幕左侧或右侧边缘向内滑，返回对话列表')
}
function safariHistory(){
  return !standalone&&(navigator.standalone===false||/iPhone|iPad|iPod/.test(navigator.userAgent)||
    navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1)
}
function rememberChat(){
  if(!safariHistory()||poppingList||history.state?.pocketChat)return
  try{history.pushState({pocketChat:true},'')}catch{}
}
function leaveChatEntry(){
  if(!safariHistory()||poppingList||!history.state?.pocketChat)return
  poppingList=true
  try{history.back()}catch{poppingList=false}
}
window.addEventListener('popstate',()=>{
  if(!safariHistory())return
  if(poppingList){
    poppingList=false
    if(activeView==='chat')rememberChat()
    return
  }
  if(activeView!=='chat'||history.state?.pocketChat)return
  resetEdge()
  if($('sheet').open){$('sheet').close();rememberChat();return}
  if(!canReturn()){rememberChat();return}
  goBack()
})
function canReturn(){
  return activeView==='chat'&&(!busy||openingId!==null)
}
function resetEdge(){
  const g=edge
  if(!g)return
  edge=null
  cancelAnimationFrame(g.frame)
  for(const a of g.animations)a.cancel()
  if(!g.preview)return
  home.hidden=true;home.inert=false;home.classList.remove('edgePreview')
  for(const key of ['top','left','width','transform'])home.style[key]=''
  chatPage.classList.remove('edgeDrag','edgeFromRight');chatPage.style.transform=''
}
function startPreview(g){
  if(reduced())return
  g.preview=true
  for(const a of chatPage.getAnimations())if(a.id==='pc-enter')a.cancel()
  home.inert=true;home.classList.add('edgePreview')
  home.style.top=chatPage.offsetTop+'px';home.style.left=chatPage.offsetLeft+'px'
  home.style.width=g.width+'px'
  home.hidden=false;home.scrollTop=homeTop
  chatPage.classList.toggle('edgeFromRight',g.dir<0)
  chatPage.classList.add('edgeDrag')
}
function paintEdge(g){
  g.frame=0
  if(g!==edge||!g.preview)return
  chatPage.style.transform='translate3d('+(g.dir*g.dx)+'px,0,0)'
  home.style.transform='translate3d('+(g.dir*(g.dx-g.width)*.18)+'px,0,0)'
}
function settleEdge(commit){
  const g=edge
  if(!g||g.finishing)return
  g.finishing=true
  const done=()=>{
    if(g!==edge)return
    const back=commit&&g.route===route&&canReturn()&&!$('sheet').open
    resetEdge()
    if(back)goBack(true)
  }
  if(!g.preview||reduced()||!chatPage.animate){done();return}
  cancelAnimationFrame(g.frame);paintEdge(g)
  const settings={duration:commit?Math.round(125+85*(1-g.dx/g.width)):155,
    easing:'cubic-bezier(.2,.75,.26,1)',fill:'forwards'}
  for(const [node,to] of [[chatPage,commit?g.dir*g.width:0],[home,commit?0:-g.dir*g.width*.18]]){
    g.animations.push(node.animate([{transform:node.style.transform},
      {transform:'translate3d('+to+'px,0,0)'}],settings))
  }
  g.animations[0].onfinish=done
}
function edgeAllowed(){
  return canReturn()&&!$('sheet').open&&!composing&&(!vv||Math.abs(vv.scale-1)<.03)
}
document.addEventListener('touchstart',e=>{
  if(edge)resetEdge()
  if(e.touches.length!==1||!edgeAllowed())return
  const p=e.touches[0]
  const width=window.innerWidth,band=Math.min(44,width*.125)
  const rect=chatPage.getBoundingClientRect()
  const dir=p.clientX<=band||Math.abs(p.clientX-rect.left)<=band?1:
    p.clientX>=width-band||Math.abs(p.clientX-rect.right)<=band?-1:0
  if(!dir||p.clientX<0||p.clientX>width)return
  const selection=window.getSelection()
  if(selection&&selection.rangeCount&&!selection.isCollapsed)return
  if(e.target.closest('button,textarea,input,select,a,pre,code,dialog,[contenteditable],#bottom,#inbox,header'))return
  if(p.clientY<rect.top||p.clientY>rect.bottom)return
  if(!chatPage.contains(e.target)&&e.target!==shell&&e.target!==document.body&&e.target!==document.documentElement)return
  edge={id:p.identifier,dir,x:p.clientX,y:p.clientY,start:performance.now(),route,width:chatPage.offsetWidth,
    dx:0,locked:false,frame:0,animations:[]}
},{passive:true,capture:true})
// Register before the touch sequence starts. WebKit can deliver non-cancelable
// moves, or coalesce a short flick into start/end. Neither implies a scroll.
document.addEventListener('touchmove',moveEdge,{passive:false,capture:true})
document.addEventListener('touchend',endEdge,{passive:false,capture:true})
function moveEdge(e){
  const g=edge
  if(!g||g.finishing)return
  const p=e.touches[0]
  if(e.touches.length!==1||p.identifier!==g.id||!edgeAllowed()||g.route!==route){resetEdge();return}
  const dx=g.dir*(p.clientX-g.x),dy=Math.abs(p.clientY-g.y)
  if(!g.locked){
    if(Math.max(Math.abs(dx),dy)<7)return
    if(dx<dy*1.25||dx<=0){resetEdge();return}
    g.locked=true;startPreview(g)
  }
  if(e.cancelable)e.preventDefault()
  g.dx=Math.max(0,Math.min(g.width,dx))
  if(g.preview&&!g.frame)g.frame=requestAnimationFrame(()=>paintEdge(g))
}
function endEdge(e){
  const g=edge
  if(!g||g.finishing)return
  const p=e.changedTouches[0]
  if(e.touches.length||!p||p.identifier!==g.id||!edgeAllowed()||g.route!==route){resetEdge();return}
  const dx=Math.min(g.width,g.dir*(p.clientX-g.x)),dy=Math.abs(p.clientY-g.y)
  const elapsed=performance.now()-g.start
  const fast=dx>=26&&dx/Math.max(1,elapsed)>=.23
  const commit=dx>dy*1.25&&(fast||dx>=Math.min(48,g.width*.12))
  if(!g.locked){
    if(!commit||elapsed>450){resetEdge();return}
    startPreview(g)
  }
  if(e.cancelable)e.preventDefault()
  g.dx=Math.max(0,dx)
  settleEdge(commit)
}
for(const event of ['touchcancel','pagehide','blur','resize'])window.addEventListener(event,resetEdge,{passive:true})
document.addEventListener('visibilitychange',()=>{if(document.hidden)resetEdge()})
let ticket=null,homeSlot=standalone,canShare=false,hasInbox=false,inboxBusy=false,inboxItems=[]
function showJoin(message=''){
  if(!isPages)return
  resetAddress();userClosed=true;ticket=null;raw='';gist=''
  $('joinHome').hidden=false;$('joinNow').disabled=false
  status('未配对')
  gate(message?'连接码不可用':'连接你的电脑',message||(standalone?'此主屏幕应用里没有配对记录。如果 Safari 还能连接，请在它的侧边栏点「连接本机主屏幕」。':'这个浏览器里没有配对记录。已配对过请先从原来的主屏幕图标或浏览器打开。首次使用请扫描电脑配对码。'))
}
$('joinNow').onpointerdown=e=>e.preventDefault()
$('joinHome').onsubmit=e=>{
  e.preventDefault()
  if(paired||connecting||record||!isPages||ws&&ws.readyState<=1)return
  const source=$('homeCode').value.trim()
  $('homeCode').value=''
  const m=/^PC3([45])\.([a-z0-9-]{1,63})\.([a-zA-Z0-9_-]{43})$/.exec(source)
  if(!m){showJoin('请粘贴主设备生成的完整连接码。');return}
  ticket={target:'https://'+m[2]+'.trycloudflare.com',secret:m[3],device:m[1]==='5'}
  $('homeCode').blur();$('joinNow').disabled=true;$('joinHome').hidden=true
  userClosed=false;connect()
}
$('shareHome').onclick=async()=>{
  if(!canShare||!paired)return
  const body=sheet('连接主屏幕')
  const explanation=el('p','','只在你自己的主屏幕应用里粘贴。拿到此码的人可以控制电脑，请勿转发或截图。两分钟内有效，只能用一次。')
  const create=el('button','solid','生成一次性连接码')
  const help=el('p','','复制后，从主屏幕打开 Pocket Codex，粘贴并点「连接此设备」。')
  body.append(explanation,create,help)
  create.onclick=async()=>{
    create.disabled=true
    try{
      let {code}=await ask({op:'handoff'})
      if(!$('sheet').open||!create.isConnected)return
      const copy=el('button','solid','复制连接码')
      const expire=setTimeout(()=>{code='';if(copy.isConnected){copy.disabled=true;copy.textContent='已过期，请关闭后重新生成'}},120000)
      $('sheet').addEventListener('close',()=>{clearTimeout(expire);code=''}, {once:true})
      copy.onclick=async()=>{
        if(!code)return
        try{
          if(!navigator.clipboard?.writeText)throw Error()
          await navigator.clipboard.writeText(code)
        }catch{
          const field=el('textarea','copyFallback','')
          field.readOnly=true;field.value=code;body.append(field);field.select()
          let ok=false
          try{ok=document.execCommand('copy')}catch{}
          field.remove()
          if(!ok){help.textContent='复制失败，请允许 Safari 使用剪贴板，再点复制。';return}
        }
        code='';copy.disabled=true;copy.textContent='已复制，请切回主屏幕应用'
      }
      create.replaceWith(copy)
    }catch(e){create.disabled=false;help.textContent=e.message}
  }
}
function drawInbox(rows){
  inboxItems=rows
  const other=rows.filter(r=>r.id!==(openingId||current))
  const btn=$('inbox')
  btn.hidden=!paired||activeView==='gate'||!other.length
  btn.textContent=other.length?(other[0].kind==='question'?'待回答 ':'待审批 ')+other.length+' · '+other[0].title+' ›':''
  btn.disabled=busy
}
$('inbox').onclick=()=>{
  const row=inboxItems.find(r=>r.id!==current)
  if(!row||busy||!paired)return
  if(current){flushDraft();drafts.set(current,composer.value)}
  openChat(row.id)
}
let shownReceipt='',lastBanner='',bannerTimer=0,phonePush={registered:false,worker:false}
function replyBanner(notice){
  if(!notice||!paired||document.hidden||activeView==='gate'||!$('pushToggle').classList.contains('on'))return
  if(!/^[a-f0-9]{24}$/.test(notice.key)||lastBanner===notice.key||!/^[a-f0-9]{32}$/.test(notice.target))return
  if(sessionStorageSafe('pc-last-banner')===notice.key)return
  if(current&&notice.target!==snapshot?.target)refreshOtherReplies(true)
  const [title,body]=String(notice.body||'').split('\n')
  if(!title||!body)return
  lastBanner=notice.key
  try{sessionStorage.setItem('pc-last-banner',lastBanner)}catch{}
  const btn=$('replyBanner')
  writeText(btn.querySelector('strong'),title);writeText(btn.querySelector('span'),body)
  btn.onclick=()=>{btn.hidden=true;noticeId=notice.target;followNotice()}
  btn.hidden=false;clearTimeout(bannerTimer)
  bannerTimer=setTimeout(()=>{btn.hidden=true},6000)
}
function sessionStorageSafe(key){try{return sessionStorage.getItem(key)}catch{return null}}
async function verifyPhoneSubscription(session){
  if(!isPages||!homeSlot||!('serviceWorker' in navigator)||!('Notification' in window))return
  const enabled=()=>session===ws&&paired&&$('pushToggle').classList.contains('on')
  if(!enabled())return
  try{
    if(Notification.permission!=='granted'){
      $('pushToggle').lastElementChild.textContent='通知权限未开启'
      toast('请在系统设置中允许 Pocket Codex 发送通知。');return
    }
    const reg=await latestWorker()
    if(reg.scope!==pageURL||!enabled())return
    phonePush.worker=await checkWorker(reg)
    let sub=await reg.pushManager.getSubscription()
    if(!enabled())return
    const {key}=await ask({op:'pushKey'})
    if(!enabled())return
    if(sub&&sub.options.applicationServerKey&&encodeFile(new Uint8Array(sub.options.applicationServerKey)).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'')!==key)
      throw Error('订阅密钥已变化，请关闭任务通知后重新开启。')
    if(!sub)sub=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:bytes(key)})
    if(!enabled())return
    const result=await ask({op:'pushOn',subscription:sub.toJSON()})
    if(!enabled())return
    previewEnabled=result.preview===true;syncDrawer()
    phonePush.registered=!!sub
    $('pushToggle').lastElementChild.textContent='任务通知已开启'
    if(typeof reg.getNotifications==='function'){
      const last=(await reg.getNotifications()).filter(n=>/^[a-f0-9]{24}$/.test(n.data?.receipt)).at(-1)
      if(last&&!shownReceipt)shownReceipt=last.data.receipt
    }
  }catch(e){
    if(enabled()&&!phonePush.registered){
      $('pushToggle').lastElementChild.textContent='通知需要重新开启'
      toast('没有核实这台手机的推送订阅，请关闭任务通知后重新开启。')
    }
  }
}
async function pollInbox(){
  if(!paired||!hasInbox||inboxBusy||document.hidden||busy)return
  inboxBusy=true
  const session=ws
  try{
    const {pending,notice,questions=[]}=await ask({op:'approvals',pushVersion:51,surface:homeSlot?'home':'browser',
      permission:window.Notification?.permission||'unknown',shown:shownReceipt,...phonePush})
    if(session!==ws||!paired||!Array.isArray(pending))return
    drawInbox([...pending,...questions])
    if(current&&(questions.find(q=>q.id===current)?.key||'')!==(snapshot?.choice?.key||''))refresh()
    replyBanner(notice)
    if(current&&(pending.find(r=>r.id===current)?.key||'')!==(snapshot?.approval?.key||''))refresh()
  }catch{}finally{inboxBusy=false}
}
setInterval(pollInbox,2400)

const validKey=s=>/^[\w-]{43}$/.test(s)
const bytes=s=>Uint8Array.from(atob(s.replace(/-/g,'+').replace(/_/g,'/')+'='.repeat((4-s.length%4)%4)),c=>c.charCodeAt(0))
const aes=(buf,modes)=>crypto.subtle.importKey('raw',buf,'AES-GCM',false,modes)
async function boxKey(b){
  const a=encoder.encode('pocket/gist/key/3/'),all=new Uint8Array(a.length+b.length)
  all.set(a);all.set(b,a.length)
  return aes(await crypto.subtle.digest('SHA-256',all),['decrypt'])
}
function dbOp(action,value){
  return new Promise((resolve,reject)=>{
    const opening=indexedDB.open('pocket-codex-v3:'+pageURL,1)
    let abandoned=false
    const timer=action==='get'?setTimeout(()=>{
      abandoned=true;reject(Error('读取配对超时'))
    },3500):0
    function fail(error){clearTimeout(timer);reject(error)}
    opening.onupgradeneeded=()=>opening.result.createObjectStore('pair')
    opening.onerror=()=>fail(opening.error)
    opening.onsuccess=()=>{
      const db=opening.result
      if(abandoned){db.close();return}
      db.onversionchange=()=>db.close()
      let tx,r
      try{
        tx=db.transaction('pair',action==='get'?'readonly':'readwrite')
        const s=tx.objectStore('pair')
        if(action==='update'){
          // A delayed write must never restore a removed or replaced pairing.
          r=s.get('device')
          r.onsuccess=()=>{
            const saved=r.result
            if(saved&&(saved.deviceId||'')===(value.deviceId||'')&&saved.gist===value.gist&&saved.until===value.until&&(saved.latest||0)<=value.latest){
              s.put({...saved,latest:value.latest,relay:value.relay},'device')
            }
          }
        }else r=action==='get'?s.get('device'):action==='del'?s.delete('device'):s.put(value,'device')
      }catch(e){db.close();fail(e);return}
      tx.oncomplete=()=>{db.close();clearTimeout(timer);resolve(r.result)}
      tx.onabort=()=>{db.close();fail(tx.error)}
    }
  })
}
// Persist the relay only as encrypted data. One-time scan fragments are stripped at startup.
function relayParams(pair,iv){
  return {name:'AES-GCM',iv,additionalData:encoder.encode(['relay-v1',pageURL,pair.gist,pair.until,pair.latest].join('|'))}
}
async function restoreRelay(pair){
  const cache=pair.relay
  if(!cache||pair.until*1000<=Date.now())return ''
  try{
    const data=await crypto.subtle.decrypt(relayParams(pair,cache.iv),cache.key,cache.data)
    const url=decoder.decode(data)
    return validRelay(url)?url:''
  }catch{return ''}
}
async function saveRelay(pair,url){
  if(!pair||!validRelay(url)||pair.until*1000<=Date.now())return
  const version=pair.latest
  try{
    const key=await crypto.subtle.generateKey({name:'AES-GCM',length:256},false,['encrypt','decrypt'])
    const iv=crypto.getRandomValues(new Uint8Array(12))
    const data=await crypto.subtle.encrypt(relayParams(pair,iv),key,encoder.encode(url))
    if(record!==pair||pair.latest!==version||lastURL!==url)return
    pair.relay={key,iv,data}
    await dbOp('update',pair)
  }catch{} // Storage restrictions must not interrupt a working session.
}
async function remember(info){
  if(!isPages||!gist||!validKey(info.issued)||!Number.isSafeInteger(info.until))throw Error('无效配对')
  const b=bytes(info.issued)
  if(info.deviceId&&!validKey(info.discoveryKey))throw Error('设备地址无效')
  const box=info.deviceId?await aes(bytes(info.discoveryKey),['decrypt']):await boxKey(b)
  record={key:await aes(b,['encrypt','decrypt']),box,gist,until:info.until,latest:0,homeSlot,deviceId:info.deviceId||''}
  raw='';resetAddress()
  let saved=false
  try{
    await dbOp('set',record);saved=true
    toast(info.deviceId?'设备已连接，下次直接打开这个网址即可。':info.joinGist?'主屏幕已连接，沿用原配对有效期。':'已配对 30 天。下次直接打开这个固定网址。')
    if(navigator.storage?.persist)navigator.storage.persist().catch(()=>{})
  }catch{$('saveTip').textContent=info.joinGist?'主屏幕无法保存配对。请检查存储空间，重开后从 Safari 重新授权。':'浏览器未保存凭据。请使用普通浏览模式，在电脑上撤销后重新配对。'}
  if(info.joinGist&&saved)$('saveTip').textContent='主屏幕已连接，原配对有效期内可直接打开。'
  if(info.deviceId)$('saveTip').textContent=saved?'设备已关联，配对有效期与主设备相同。':'配对未保存，请使用普通浏览模式重新连接。'
  $('saveTip').hidden=false
}
let blockedUntil=0,limitedAttempts=0,lookupFailures=0
function addressError(r){
  const now=Date.now(),remaining=r.headers.get('x-ratelimit-remaining')
  const reset=Number(r.headers.get('x-ratelimit-reset'))*1000
  const retry=r.headers.get('retry-after')?.trim()
  const after=retry?(/^\d+$/.test(retry)?now+Number(retry)*1000:Date.parse(retry)):0
  const empty=remaining==='0'
  const wait=Math.min(900000,60000*2**Math.min(limitedAttempts++,4))
  const deadline=Math.max(empty&&Number.isFinite(reset)?reset:0,Number.isFinite(after)?after:0)
  blockedUntil=nextRead=deadline>now?deadline:now+wait
  const when=new Date(nextRead).toLocaleTimeString('zh-CN',{hour12:false})
  const reason=empty?'GitHub 匿名查询额度已用完':r.status===429?'GitHub 暂时限制查询频率':'GitHub 拒绝了地址查询'
  return reason+'（HTTP '+r.status+'）。将在 '+when+' 自动重试。'
}
async function discover(box){
  if(!isPages||!/^[a-f0-9]{20,64}$/.test(gist))throw Error('请扫描电脑上的配对二维码。')
  if(Date.now()<nextRead){
    if(candidate)return candidate
    if(lastURL)return lastURL
    throw Error(fetchError||'等待重试，请稍后再试。')
  }
  candidate=''
  const abort=new AbortController(),to=setTimeout(()=>abort.abort(),12000)
  try{
    const r=await fetch('https://api.github.com/gists/'+gist+'?pc='+Date.now(),{signal:abort.signal,credentials:'omit',referrerPolicy:'no-referrer',redirect:'error',cache:'no-store'})
    if(!r.ok){
      if(r.status===403||r.status===429){
        throw Error(addressError(r))
      }
      throw Error('无法读取 Secret Gist，请检查电脑端的配置和网络。')
    }
    blockedUntil=limitedAttempts=0
    const m=await r.json(),f=m.files?.['pocket-codex.json']
    if(m.public!==false||m.id!==gist||!f||f.truncated||typeof f.content!=='string'||f.content.length>4096)throw Error('Gist 文件无效，请检查电脑端。')
    let doc
    try{
      const content=JSON.parse(f.content)
      if(content.v!==3)throw Error()
      const b=bytes(content.box)
      const clear=await crypto.subtle.decrypt({name:'AES-GCM',iv:b.slice(0,12),additionalData:encoder.encode('pc3|'+pageURL+'|'+gist)},box,b.slice(12))
      doc=JSON.parse(decoder.decode(clear))
    }catch{throw Error('无法验证地址，可能已撤销配对。请确认电脑显示地址已更新。')}
    if(!validRelay(doc.url)||doc.until!==(record?.until||0)||!Number.isSafeInteger(doc.at)||doc.at<Date.now()-31*86400000||doc.at>Date.now()+300000||doc.at<latest)throw Error('地址已过期或不匹配，请检查设备时间和配对。')
    latest=doc.at;candidate=doc.url;fetchError=''
    // A relay may still be starting when its old address is returned.
    // Only a completed WebSocket handshake confirms a working route.
    nextRead=Date.now()+Math.min(70000,5000*2**Math.min(lookupFailures++,4))
    if(record&&(record.latest||0)<latest){
      record.latest=latest;delete record.relay
      if(lastURL!==candidate)lastURL=''
      try{await dbOp('update',record)}catch{}
    }
    return doc.url
  }catch(e){
    if(Date.now()>=blockedUntil){
      nextRead=Date.now()+Math.min(70000,3000*2**Math.min(lookupFailures++,5))
    }
    fetchError=e.name==='Error'?e.message:'GitHub 暂时不可达，请检查网络。'
    throw Error(fetchError)
  }finally{clearTimeout(to)}
}
let readingPair=false,retryPairRead=false
async function prepare(){
  if(window.top!==window.self){gate('请直接打开网页','此页面不能嵌入其他网站。');return}
  if(isPages&&!scan){
    if(readingPair)return
    readingPair=true;retryPairRead=false;userClosed=true
    $('joinHome').hidden=true
    gate('正在读取配对','正在检查这台设备上的配对记录。')
    try{
      try{record=await dbOp('get')}
      catch{
        await new Promise(resolve=>setTimeout(resolve,350))
        record=await dbOp('get')
      }
    }catch{
      retryPairRead=true
      status('读取失败')
      gate('暂时无法读取配对','请在原来的浏览器或主屏幕应用中重试。如果仍然失败，请检查是否使用了无痕浏览。无需解除电脑配对。',true)
      $('retry').textContent='重新读取配对'
      return
    }finally{readingPair=false}
    $('retry').textContent='重新连接'
    if(/^device=PC35\.[a-z0-9-]{1,63}\.[\w-]{43}$/.test(fragment)){
      if(!record||record.until*1000<=Date.now()||(record.deviceId&&confirm('此浏览器已关联设备。要更换连接吗？'))){
        record=null;showJoin();$('homeCode').value=fragment.slice(7)
        gate('关联这台设备','请确认二维码来自你自己的 Pocket Codex。连接后可查看对话并控制电脑上的 Codex。')
        return
      }
      toast('此浏览器已有配对，保留原连接。')
    }
    if(record){
      gist=record.gist;latest=record.latest||0;homeSlot=standalone||!!record.homeSlot
      lastURL=await restoreRelay(record)
      if(!noticeId&&homeSlot){
        const target=sessionStorageSafe('pc-open:'+pageURL)
        if(/^[a-f0-9]{32}$/.test(target))noticeId=target
      }
    }
  }
  userClosed=false
  await connect()
}

$('drawerPreview').onclick=async()=>{
  const button=$('drawerPreview'),session=ws,enable=!previewEnabled
  if(button.disabled||button.hidden||!paired||companion||!isPages||!pushAvailable)return
  if(enable&&!confirm('开启后，手机锁屏可能显示对话名和回复开头。确定开启吗？'))return
  button.disabled=true
  try{
    const sub=await (await latestWorker()).pushManager.getSubscription()
    if(!sub||session!==ws||!paired)throw Error('请在已订阅的主设备上操作。')
    const result=await ask({op:'pushPreview',enabled:enable,subscription:sub.toJSON()})
    if(session!==ws||!paired)return
    if(result?.preview!==enable)throw Error('电脑端未确认设置，请稍后重试。')
    previewEnabled=enable
    toast(enable?'已开启回复预览。':'已关闭回复预览。')
  }catch(e){toast(e.message||'未能更改回复预览。')}
  finally{button.disabled=false;syncDrawer()}
}
$('pushCheck').onclick=async()=>{
  const button=$('pushCheck'),session=ws
  if(!paired||!isPages||!$('pushToggle').classList.contains('on'))return
  button.disabled=true;button.textContent='检查中…'
  try{
    if(window.Notification?.permission!=='granted')throw Error('请先允许主屏幕应用发送通知。')
    const reg=await latestWorker()
    if(!await reg.pushManager.getSubscription())throw Error('这台设备还没有订阅，请重新开启任务通知。')
    if(!paired||session!==ws||!$('pushToggle').classList.contains('on'))return
    await checkWorker(reg,true)
    phonePush.worker=true
    toast('已请求显示「通知检查 53」，请查看通知中心。')
    pollInbox()
  }catch(e){toast(e.name==='Error'?e.message:'检查失败，请确认网络连接后重试。')}
  finally{button.disabled=false;button.textContent='检查通知'}
}
$('pushToggle').onclick=async()=>{
  const btn=$('pushToggle')
  if(!paired||!isPages||!pushAvailable)return
  btn.disabled=true;syncDrawer()
  try{
    if(btn.classList.contains('on')){
      await ask({op:'pushOff'});previewEnabled=false
      phonePush={registered:false,worker:false};$('replyBanner').hidden=true
      btn.classList.remove('on');btn.lastElementChild.textContent='开启任务通知'
      $('pushCheck').hidden=true
      const reg=await navigator.serviceWorker?.getRegistration(pageURL)
      if(reg?.scope===pageURL)await (await reg.pushManager.getSubscription())?.unsubscribe()
      toast('已关闭任务通知。');return
    }
    if(!('serviceWorker' in navigator)||!('Notification' in window)||!('PushManager' in window))throw Error('此浏览器不支持推送。iPhone 请先添加到主屏幕，再从图标打开。')
    if(await Notification.requestPermission()!=='granted')throw Error('请在浏览器设置中允许通知。')
    const reg=await latestWorker()
    await checkWorker(reg)
    const {key}=await ask({op:'pushKey'})
    let sub=await reg.pushManager.getSubscription()
    if(sub&&encodeFile(new Uint8Array(sub.options.applicationServerKey)).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'')!==key){
      await sub.unsubscribe();sub=null
    }
    if(!sub)sub=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:bytes(key)})
    const result=await ask({op:'pushOn',subscription:sub.toJSON()})
    previewEnabled=result.preview===true
    phonePush={registered:true,worker:!!reg.active}
    btn.classList.add('on');btn.lastElementChild.textContent='任务通知已开启'
    $('pushCheck').hidden=false
    toast(previewEnabled?'已开启任务通知和回复预览。':'已开启任务通知。可在侧边栏开启回复预览。')
  }catch(e){toast(e.name==='Error'?e.message:'订阅失败，请检查浏览器通知权限和网络。')}
  finally{btn.disabled=false;syncDrawer()}
}

function expired(){
  $('changeDevice').hidden=true
  resetAddress()
  route++;pendingRead='';stopOpening();busy=false;rowsData=[];delayedList=null;rowNodes.clear();$('find').value='';$('clearFind').hidden=true
  sidebarData={threads:[]};selectedThread='';groupNodes.clear();folded.clear();expanded.clear();searchFolded.clear()
  noticeId='';seenReplies.clear();listEstablished=false;try{localStorage.removeItem(receiptKey)}catch{}
  try{sessionStorage.removeItem('pc-open:'+pageURL)}catch{}
  $('replyBanner').hidden=true;shownReceipt=lastBanner='';phonePush={registered:false,worker:false}
  userClosed=true;paired=false;raw='';record=null;current='';snapshot=null;drafts.clear();picks.clear();prefs.clear();dirty.clear();conflicts.clear();versions.clear();clearTimeout(draftTimer);$('sheet').close();$('attachments').replaceChildren()
  $('entries').replaceChildren();$('activity').hidden=$('pendingBar').hidden=true;$('pendingText').textContent='';$('list').replaceChildren();$('input').value=''
  choiceDrafts.clear();drawChoice({})
  $('permission').querySelector('pre').textContent=''
  if(isPages){dbOp('del').catch(()=>{});$('joinHome').hidden=false;$('joinNow').disabled=false}status('未配对');gate('需要重新配对','配对已到期或被撤销。请扫描电脑或主设备上的新二维码。')
}
let foregroundProbe=null,probeTimer=0,backgroundAt=0,fastRetry=false,yieldedSlot=false
function clearProbe(){
  clearTimeout(probeTimer);foregroundProbe=null
}
function resumeConnection(){
  if(document.hidden||userClosed||connecting||paired||navigator.onLine===false)return
  if(!ws||ws.readyState>=2)connect()
}
function syncForeground(refreshed=false){
  if(document.hidden||userClosed||!paired)return
  if(noticeId)followNotice()
  else if(!openSelection()&&!refreshed)refresh()
  pollInbox()
  if(current){refreshOtherReplies(true);flushDraft()}
}
function wakePhone(){
  if(document.hidden||navigator.onLine===false)return
  if(yieldedSlot&&backgroundAt&&record){
    yieldedSlot=false;userClosed=false
  }
  if(userClosed)return
  const session=ws
  if(!paired||!session||session.readyState!==1){
    if(session&&session.readyState>=2&&session.pcDisconnect)session.pcDisconnect()
    resumeConnection();return
  }
  if(foregroundProbe===session)return
  foregroundProbe=session
  // A suspended iOS socket may still report OPEN after the relay dropped it.
  // Require a fresh authenticated reply. Never replay a send or an approval.
  const before=session.pcReceived||0
  probeTimer=setTimeout(()=>{
    if(foregroundProbe!==session)return
    clearProbe()
    if(document.hidden||ws!==session||!paired)return
    if((session.pcReceived||0)>before){backgroundAt=0;syncForeground(refreshed);return}
    if((!busy||openingId)&&!session.pcWriting?.()){
      fastRetry=true;session.pcDisconnect?.()
    }else wakePhone()
  },session.pcWriting?.()||busy?3000:1400)
  const refreshed=!busy&&!reading&&!noticeId&&!pendingRead
  ask({op:'ping'}).then(()=>{
    if(foregroundProbe!==session||ws!==session)return
    clearProbe();backgroundAt=0;syncForeground(refreshed)
  }).catch(()=>{if(ws===session&&foregroundProbe===session){clearProbe();resumeConnection()}})
  // Queue the read behind the ping without waiting for another round trip.
  if(refreshed)refresh()
}
function suspendPhone(){
  if(!backgroundAt)backgroundAt=Date.now()
  clearProbe()
}
window.addEventListener('online',wakePhone)
window.addEventListener('pagehide',suspendPhone)
window.addEventListener('pageshow',e=>{if(e.persisted)wakePhone()})
window.addEventListener('focus',()=>{if(backgroundAt)wakePhone()})
document.addEventListener('visibilitychange',()=>document.hidden?suspendPhone():wakePhone())
let checkingOthers=false,checkedOthersAt=0
async function refreshOtherReplies(force=false){
  if(!paired||!current||document.hidden||busy||checkingOthers||(!force&&Date.now()-checkedOthersAt<15000))return
  const session=ws
  checkingOthers=true;checkedOthersAt=Date.now()
  try{
    const data=await ask({op:'list'})
    if(session!==ws||!paired||!current||!Array.isArray(data.threads))return
    renderList(data);updateBackDot()
  }catch{}finally{checkingOthers=false}
}
async function connect(){
  clearTimeout(retryTimer)
  if(window.top!==window.self||connecting||ws&&ws.readyState<=1)return
  if(record&&record.until*1000<=Date.now()){expired();return}
  if(!record&&!ticket&&!validKey(raw)){if(isPages){showJoin();return}status('未配对');gate('连接你的电脑','请用手机相机扫描电脑上的配对二维码。');return}
  if(!window.crypto?.subtle){status('无法连接');gate('请使用系统浏览器','请在 Safari 或 Chrome 中打开完整的扫码链接。');return}
  userClosed=false;yieldedSlot=false
  if(navigator.onLine===false){
    status('网络离线')
    if(activeView==='gate')gate('手机网络已断开','网络恢复后会自动重新连接。',true)
    return
  }
  status(activeView==='gate'?'连接中':'同步中')
  $('retry').disabled=false
  if(activeView==='gate')gate('正在连接电脑','请保持电脑端程序运行。')
  connecting=true
  let key,target
  const cached=isPages&&record&&!ticket&&lastURL&&(!refreshAddress||Date.now()<nextRead)
  const pairing=record
  if(cached&&activeView==='gate')gate('正在连接电脑','正在尝试上次成功连接的地址。')
  try{
    key=record?record.key:await aes(bytes(ticket?.secret||raw),['encrypt','decrypt'])
    target=ticket?ticket.target:cached?lastURL:isPages?await discover(record?record.box:await boxKey(bytes(raw))):location.origin
    if(record!==pairing||userClosed)return
  }catch(e){
    status('暂时离线')
    if(ticket){showJoin('请重新复制连接码。');return}
    if(userClosed||record!==pairing)return
    if(activeView==='gate')gate('地址查询失败',e.message,true)
    else toast(e.message)
    if(!lastURL&&blockedUntil>Date.now()){
      $('retry').disabled=true
      setTimeout(()=>{if(Date.now()>=blockedUntil)$('retry').disabled=false},blockedUntil-Date.now()+10)
    }
    const wait=Math.max(1000,nextRead-Date.now())
    retryTimer=setTimeout(resumeConnection,lastURL?Math.min(15000,wait):wait)
    return
  }finally{connecting=false}
  let challenge='',seq=0,recv=0,chain=Promise.resolve(),reads=Promise.resolve(),pending=new Map()
  const socket=new WebSocket('wss://'+new URL(target).host+'/ws');ws=socket;socket.binaryType='arraybuffer'
  let authenticated=false
  const timer=setTimeout(()=>{if(!authenticated)socket.pcDisconnect()},cached?4500:17000)
  ask=(msg)=>new Promise((resolve,reject)=>{
    if(socket.readyState!==1){reject(Error('连接已断开'));return}
    const n=seq++
    const timeout=setTimeout(()=>{pending.delete(n);reject(Error('响应超时，请先确认执行状态。'));socket.pcDisconnect()},55000)
    // Draft updates carry a revision and are conflict-checked on resync.
    const writing=!['read','list','ping','devices','approvals','pushKey','models','draft'].includes(msg.op)
    pending.set(n,{resolve,reject,timeout,writing})
    chain=chain.then(async()=>{
      const iv=crypto.getRandomValues(new Uint8Array(12))
      const enc=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:encoder.encode(challenge+'|in|'+n)},key,encoder.encode(JSON.stringify({...msg,seq:n})))
      let blob=new Uint8Array(12+enc.byteLength);blob.set(iv);blob.set(new Uint8Array(enc),12);socket.send(blob)
    }).catch(()=>socket.close())
  })
  socket.onmessage=e=>{
    if(ws!==socket)return
    if(typeof e.data==='string'&&!challenge){
      challenge=e.data
      ask({op:'hello',surface:homeSlot?'home':'browser',join:ticket?pageURL:undefined,attach:ticket?.device}).then(async info=>{
        if(socket!==ws||socket.readyState!==1)return
        if(ticket){
          if(!info.issued||!/^[a-f0-9]{20,64}$/.test(info.joinGist||''))throw Error('连接码无效')
          if(ticket.device!==!!info.deviceId)throw Error('连接码类型不匹配')
          gist=info.joinGist;homeSlot=ticket.device?standalone:true;ticket=null
        }
        if(info.ok!==true)throw Error('电脑未确认连接')
        if(info.issued)await remember(info)
        if(socket!==ws||socket.readyState!==1||userClosed)return
        authenticated=true
        if(isPages&&record){
          const changed=lastURL!==target||!record.relay
          lastURL=target;candidate='';refreshAddress=false;fetchError=''
          lookupFailures=0
          if(changed)saveRelay(record,target)
        }
        $('joinHome').hidden=true
        $('changeDevice').hidden=true
        multiDevice=!!info.multiDevice;companion=!!info.deviceId;previewEnabled=!!info.preview
        canShare=isPages&&!!info.handoff;hasInbox=!!info.approvalInbox
        $('shareHome').hidden=!canShare||homeSlot
        if(socket!==ws||socket.readyState!==1)return
        if(info.pushError)toast('上次任务通知发送失败，请检查网络或重新订阅。');enabled=info.features>=32;pushAvailable=!!info.push
        $('pushToggle').hidden=!pushAvailable
        $('pushCheck').hidden=!pushAvailable||!info.subscribed||!isPages
        $('pushToggle').classList.toggle('on',!!info.subscribed)
        $('pushToggle').lastElementChild.textContent=info.subscribed?'任务通知已开启':'开启任务通知'
        paired=true;delay=1200;clearTimeout(timer);status('已连接',true);updateInput()
        if(info.subscribed)verifyPhoneSubscription(socket)
        backgroundAt=0;fastRetry=false
        if(current){
          const prior=current
          try{
            const list=await ask({op:'list'})
            if(ws!==socket||!paired||prior!==current)return
            renderList(list);updateBackDot()
            if(!list.threads.some(t=>t.id===current)){current='';snapshot=null}
          }catch{if(ws!==socket||!paired)return}
        }
        if(ws!==socket||!paired)return
        if(activeView!==(current?'chat':'home'))show(current?'chat':'home')
        if(current)flushDraft()
        await refresh();pollInbox()
        if(noticeId){await followNotice();return}
        if(socket===ws)openSelection()
      }).catch(()=>socket.close())
      return
    }
    reads=reads.then(async()=>{
      const buf=new Uint8Array(e.data)
      const dec=await crypto.subtle.decrypt({name:'AES-GCM',iv:buf.slice(0,12),additionalData:encoder.encode(challenge+'|out|'+recv++)},key,buf.slice(12))
      const d=JSON.parse(decoder.decode(dec)),p=pending.get(d.seq)
      if(p){socket.pcReceived=(socket.pcReceived||0)+1;clearTimeout(p.timeout);pending.delete(d.seq);if(d.result.error)p.reject(Error(d.result.error));else p.resolve(d.result)}
    }).catch(()=>socket.close())
  }
  socket.pcWriting=()=>Array.from(pending.values()).some(p=>p.writing)
  socket.pcDisconnect=()=>{
    if(socket!==ws)return
    try{socket.close()}catch{}
    // Browsers can hold CLOSING for a long time after losing a network.
    closeSession({code:1006})
  }
  const closeSession=socket.onclose=e=>{
    clearTimeout(timer)
    for(const p of pending.values()){clearTimeout(p.timeout);p.reject(Error('连接已断开，请在重连后确认任务状态。'))}
    pending.clear();if(ws!==socket)return
    ws=null;clearProbe()
    if(userClosed)return
    if(openingId!==null){
      if(openingId&&activeView==='chat'&&!current)pendingRead=openingId
      route++;stopOpening();busy=false
      if(!current)show('home')
    }
    expandTools(false);paired=false;stopThinkingClock();updateInput();status('同步中');drawInbox([]);hasInbox=false
    $('replyBanner').hidden=true
    if($('sheet').open)$('sheet').close()
    if(ticket){showJoin('连接码已使用、过期或电脑暂时离线。请在主设备上重新生成。');return}
    if(e.code===4001){expired();return}
    if(e.code===4002){
      yieldedSlot=true;userClosed=true
      if(!document.hidden)gate('另一页面已连接','同一入口已有页面连接。点下方按钮切回此页面。',true)
      return
    }
    if(e.code===4004){userClosed=true;gate('保存失败','请检查 Windows 本地应用数据目录的写入权限。');return}
    const offline=navigator.onLine===false
    if(offline)status('网络离线')
    else if(!authenticated)status('暂时离线')
    if(!authenticated&&!offline&&isPages&&record){
      // A previously working tunnel can disappear on a desktop restart.
      // Bypass only the local cooldown, once per lost connection.
      if(cached&&!refreshAddress&&Date.now()>=blockedUntil)nextRead=0
      refreshAddress=true
      if(record.deviceId&&challenge){
        if(activeView!=='gate')gate('连接尚未确认','正在重试。如果已被移除，请重新扫码。',true)
        $('changeDevice').hidden=false
      }
    }
    const lookup=refreshAddress&&Date.now()>=nextRead
    if(activeView==='gate'){
      if(offline)gate('手机网络已断开','网络恢复后会自动重新连接。',true)
      else if(blockedUntil>Date.now()&&fetchError)gate('地址查询受限',fetchError,true)
      else if(lookup)gate('上次的地址连接失败','正在向 GitHub 查询电脑的最新地址。')
      else if(challenge)gate('电脑未确认连接','已接通隧道，请检查电脑端服务和配对状态。将自动重试。',true)
      else gate('暂时无法接通隧道','电脑可能离线，或隧道暂时不可用。将自动重试。',true)
    }
    if(!document.hidden&&!offline){
      const immediate=authenticated&&(fastRetry||backgroundAt>0)
      fastRetry=false;backgroundAt=0
      retryTimer=setTimeout(resumeConnection,immediate?0:lookup?250:delay);delay=Math.min(20000,delay*1.6)
    }
  }
}
$('changeDevice').onclick=()=>{
  if(!paired&&record?.deviceId&&confirm('清除此浏览器的关联记录？需要用主设备重新配对。')){
    userClosed=true;ws?.close();expired()
  }
}
function retryConnection(){
  if(paired||connecting||ticket||readingPair)return
  if(retryPairRead){startConnection();return}
  userClosed=false
  if(isPages&&Date.now()>=blockedUntil){
    refreshAddress=!!record&&!yieldedSlot;nextRead=0
    if(ws&&ws.readyState<=1)ws.pcDisconnect?.()
  }
  if(Date.now()>=blockedUntil||lastURL)resumeConnection()
}
$('retry').onclick=retryConnection
setInterval(()=>{tick++;if(record&&record.until*1000<=Date.now()){if(ws)ws.close();expired();return}if(!paired||document.hidden||busy)return
  if(foregroundProbe)return
  if(current)refreshOtherReplies()
  if(noticeId){if(tick%3===0)followNotice();return}
  if(tick%2===0||current&&['desktop','running','unknown','queued'].includes(snapshot?.state))refresh()
},1800)
async function startConnection(){
  try{await prepare()}
  catch{gate('连接失败','请在原来的浏览器或主屏幕应用中重试。',true)}
}
startConnection()
