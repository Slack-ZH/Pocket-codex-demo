'use strict';
const $=id=>document.getElementById(id), encoder=new TextEncoder(),decoder=new TextDecoder()
let paired=false, ws=null, current='', activeView='gate', snapshot=null, busy=false, reading=false, retryTimer, delay=1200,toastTimer, lastHash='', userClosed=false, tick=0
const paletteKey='pocket-codex-palette-v46'
const paletteNames={white:'云白',blue:'蓝白',green:'原版墨绿'}
function setPalette(choice){
  const name=choice==='green'||choice==='blue'?choice:'white'
  document.documentElement.dataset.palette=name
  document.querySelector('meta[name="theme-color"][media*="dark"]').content=name==='white'?'#ffffff':name==='green'?'#121b18':'#101c30'
  $('palette').setAttribute('aria-label','配色设置，当前为'+paletteNames[name])
  for(const b of document.querySelectorAll('.paletteOption'))b.setAttribute('aria-pressed',String(b.dataset.choice===name))
}
let savedPalette
try{
  savedPalette=localStorage.getItem(paletteKey)
  if(!savedPalette&&localStorage.getItem('pocket-codex-palette')==='green')savedPalette='green'
}catch{}
setPalette(savedPalette)
window.addEventListener('storage',e=>{if(e.key===paletteKey)setPalette(e.newValue)})
$('palette').onclick=()=>{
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
      try{localStorage.setItem(paletteKey,name);dismissSheet()}
      catch{note.textContent='已切换配色。浏览器限制了存储，刷新后可能恢复默认。'}
    }
    group.append(option)
  }
  body.append(group,note)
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
  resetEdge()
  if(prev!=='chat'&&name==='chat')rememberChat()
  if(prev==='chat'&&name!=='chat')leaveChatEntry()
  if(name!=='chat'&&document.activeElement===$('input'))$('input').blur()
  activeView=name
  for(const id of ['gate','home','chat'])$(id).hidden=name!==id
  $('shell').dataset.view=name
  $('brand').hidden=name==='chat'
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
  const focused=document.activeElement===composer
  if(Math.abs(width-baseWidth)>48){baseline=0;baseWidth=width}
  if(!focused&&!keyboard)baseline=height
  baseline=Math.max(baseline,height,innerHeight)
  const lost=baseline-height
  const up=activeView==='chat'&&(focused||keyboard)&&lost>Math.min(110,baseline*.19)
  // Safari can report transient overshoot as the keyboard slides in.
  const offset=Math.max(0,Math.min(Math.round(vv?.offsetTop||0),Math.max(0,innerHeight-height)))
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
window.addEventListener('pageshow',scheduleLayout)
for(const event of ['focus','blur'])composer.addEventListener(event,()=>{
  scheduleLayout();setTimeout(scheduleLayout,100);setTimeout(scheduleLayout,360)
  if(event==='blur')flushDraft()
})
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
let historyOpen=false, rowsData=[], delayedList=null, releaseTimer=0, holding=false
const rowNodes=new Map()
const list=$('list'),home=$('home')
const secondary=document.createElement('details'),moreSummary=el('summary','','')
secondary.append(moreSummary)
secondary.ontoggle=()=>{if(secondary.isConnected&&!$('find').value)historyOpen=secondary.open}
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
function threadRow(t){
  let b=rowNodes.get(t.id)
  if(!b){
    b=el('button','thread','')
    b.type='button';b.dataset.id=t.id
    const icon=el('span','typeIcon',''),text=el('span','summary',''),tail=el('span','tail','')
    text.append(el('b','',''),el('small','',''))
    tail.append(el('time','',''),glyph(rowIcons.chevron));b.append(icon,text,tail)
    b.onclick=()=>openChat(b.dataset.id)
    rowNodes.set(t.id,b)
  }
  const [icon,summary,tail]=b.children
  if(b.dataset.kind!==t.kind){
    b.dataset.kind=t.kind;icon.replaceChildren(glyph(rowIcons[t.kind]||rowIcons.cli))
    icon.setAttribute('aria-label',labels[t.kind]||labels.other)
  }
  writeText(summary.firstElementChild,t.title||'新对话')
  writeText(summary.lastElementChild,[t.folder||labels[t.kind],t.id.slice(-6)].join('  ·  '))
  writeText(tail.firstElementChild,ago(t.time))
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
function renderList(threads){
  if(holding){delayedList=threads;return}
  delayedList=null
  const query=$('find').value.trim().toLowerCase(),top=home.scrollTop
  rowsData=threads
  const primary=[],extra=[],ids=new Set()
  for(const t of threads){
    if(!t.id||ids.has(t.id))continue
    ids.add(t.id)
    if(query&&![t.title,t.folder,t.id,labels[t.kind]].join(' ').toLowerCase().includes(query))continue
    const row=threadRow(t)
    if(['exec','fork','cli'].includes(t.kind))extra.push(row)
    else primary.push(row)
  }
  for(const key of rowNodes.keys())if(!ids.has(key))rowNodes.delete(key)
  if(extra.length){
    writeText(moreSummary,'分叉与命令行（'+extra.length+'）')
    patchRows(secondary,extra,1)
    secondary.open=!!query||historyOpen;primary.push(secondary)
  }
  if(!primary.length){
    writeText(none,query?'没有匹配的对话，试试项目名或编号。':'还没有对话，点右上角开始吧。');primary.push(none)
  }
  patchRows(list,primary)
  if(home.scrollTop!==top)home.scrollTop=top
  $('list').removeAttribute('aria-busy')
}
let pressed=null,touchRow=null,clickGuard=null
// A tap that stops inertial scrolling may never synthesize "click" on mobile.
list.addEventListener('touchstart',e=>{
  clickGuard=null
  const row=e.target.closest('.thread'),p=e.touches[0]
  if(row){clearTimeout(releaseTimer);holding=true}
  touchRow=row&&e.touches.length===1?{row,x:p.clientX,y:p.clientY,top:home.scrollTop,id:p.identifier,time:performance.now()}:null
},{passive:true})
function moved(t,p){
  return !p||t.id!==p.identifier||Math.hypot(t.x-p.clientX,t.y-p.clientY)>10||Math.abs(t.top-home.scrollTop)>6
}
list.addEventListener('touchmove',e=>{
  if(touchRow&&(e.touches.length!==1||moved(touchRow,e.touches[0])))touchRow=null
},{passive:true})
list.addEventListener('touchcancel',()=>{touchRow=null;finishPress()},{passive:true})
list.addEventListener('touchend',e=>{
  const t=touchRow,p=e.changedTouches[0];touchRow=null
  finishPress()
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
  if(!pressed)holding=false
  $('clearFind').hidden=!$('find').value
  home.scrollTop=0
  renderList(delayedList||rowsData)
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
async function transfer(id,files,keys){
  const total=files.reduce((a,b)=>a+b.size,0)
  let sent=0
  for(const f of files){
    progress('正在上传 '+f.name)
    const {key}=await ask({op:'uploadStart',id,name:f.name,size:f.size})
    if(!key)throw Error('电脑端需要升级后才能发送附件。')
    keys.push(key)
    for(let i=0;i<f.size;i+=49152){
      const part=new Uint8Array(await f.slice(i,i+49152).arrayBuffer())
      const r=await ask({op:'uploadChunk',id,key,offset:i,data:encodeFile(part)})
      if(r.offset!==i+part.length)throw Error('传输中断，请重新发送。')
      sent+=part.length;progress('上传中 · '+Math.round(sent/total*100)+'%')
    }
  }
}
function sheet(title){
  resetSheetDrag()
  expandTools(false)
  $('sheet').classList.remove('modelSheet')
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
  if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dismissSheet()
})
$('sheet').addEventListener('cancel',e=>{e.preventDefault();dismissSheet()})
$('sheet').onclose=()=>{if($('sheet').open)return;$('sheet').classList.remove('modelSheet');if(downloadURL)URL.revokeObjectURL(downloadURL);downloadURL='';$('sheetBody').replaceChildren()}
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
    b.append(el('span','fileName',f.name),el('small','',sizeLabel(f.size)))
    b.onclick=()=>preview(f,current);body.append(b)
  }
}
async function preview(file,id){
  const body=sheet(file.name),heading=el('p','','正在读取…')
  body.append(heading)
  try{
    let offset=0,kind,parts=[]
    do{
      const r=await ask({op:'download',key:file.key,id,offset})
      if(!heading.isConnected||!$('sheet').open)return
      if(r.offset!==offset||r.size!==file.size||r.size>12582912)throw Error('文件已变更，请刷新。')
      if(!offset)kind=r.kind
      const bytes=Uint8Array.from(atob(r.data),c=>c.charCodeAt(0))
      if(!bytes.length&&file.size)throw Error('文件传输中断。')
      parts.push(bytes);offset+=bytes.length;heading.textContent='读取中 '+Math.round(offset/Math.max(file.size,1)*100)+'%'
    }while(offset<file.size)
    const blob=new Blob(parts,{type:kind})
    downloadURL=URL.createObjectURL(blob)
    heading.textContent=sizeLabel(file.size)
    if(['image/jpeg','image/png','image/webp','image/gif'].includes(kind)){
      const img=el('img','','');img.alt=file.name;img.src=downloadURL;body.append(img)
    }else if(kind==='text/plain'){
      const text=await blob.slice(0,200000).text()
      if(!heading.isConnected)return
      body.append(el('pre','',text+(file.size>200000?'\n…仅预览前 200 KB':'')))
    }else if(kind==='application/pdf'){
      const open=el('a','solid','打开 PDF 预览');open.href=downloadURL;open.target='_blank';open.rel='noopener noreferrer';body.append(open)
    }else heading.textContent+=' · 请下载后用本机应用打开'
    const save=el('a','solid','下载到本机');save.href=downloadURL;save.download=file.name;body.append(save)
  }catch(e){heading.textContent=e.message}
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
  if(!syncOn(id)||!paired||busy||document.hidden||composing||reading||draftPoll||saving.has(id))return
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
  $('input').disabled=busy||!paired||(!writable&&!running&&state!=='queued')
  $('send').setAttribute('aria-label',queue?'排队发送':'发送')
  $('send').hidden=running;$('stop').hidden=!running
  $('stop').disabled=busy||!paired
  $('send').disabled=busy||!paired||!writable||(!$('input').value.trim()&&!chosen().length)
  for(const k of ['pick','chooseModel','modelBadge','moreTools','stopPC','outputs'])$(k).disabled=busy||!paired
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
function taskUI(t){
  const pending=t.state==='queued'&&t.queuePreview!==null
  const working=paired&&!t.approval&&(t.working??['desktop','running','queued'].includes(t.state))
  $('activity').hidden=!working
  $('emptyChat').hidden=!!t.items.length||working||pending||!!t.approval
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
  const previousHash=lastHash,hash=JSON.stringify(t.items)
  if(first||hash!==lastHash){
    lastHash=hash
    const prior=first?[]:Array.from(log.children)
    if(first)log.replaceChildren()
    for(let i=0;i<t.items.length;i++){
      const m=t.items[i],old=prior[i],cls='msg '+m.role
      if(old&&old.className===cls&&old.messageText===m.text)continue
      const part=el('div',cls,'');part.messageText=m.text
      m.text.split(/\x60\x60\x60/).forEach((s,k)=>{
        if(k%2)part.append(el('pre','',s.replace(/^[\w+-]*\n/,'').trimEnd()))
        else part.append(document.createTextNode(s))
      })
      if(old)old.replaceWith(part);else log.append(part)
    }
    while(log.children.length>t.items.length)log.lastElementChild.remove()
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
  taskUI(t)
  updateInput()
  if(atBottom&&(first||hash!==previousHash||prevState!==t.state)){messages.scrollTop=messages.scrollHeight;$('jumpEnd').hidden=true}
}
let ask=async()=>{throw Error('尚未连接')}
async function refresh(){
  if(reading||busy||!paired||document.hidden)return
  reading=true
  const id=current,viewVersion=route,session=ws
  try{
    if(id){
      const epoch=draftEpoch,t=await ask({op:'read',id})
      if(epoch!==draftEpoch)delete t.draft
      if(viewVersion===route&&session===ws&&id===current&&!busy&&t.id===id)renderChat(t)
    }else{
      const r=await ask({op:'list'})
      if(viewVersion===route&&session===ws&&!current&&!busy)renderList(r.threads)
    }
  }catch(e){if(paired&&viewVersion===route)toast(e.message)}finally{reading=false}
}
let route=0,openingId=null,pendingRead='',openTimer=0
function stopOpening(){
  clearTimeout(openTimer);openingId=null
  $('opening').hidden=true;$('chat').classList.remove('loadingThread');$('chat').removeAttribute('aria-busy')
}
async function openChat(id){
  if(busy)return
  if(!paired){
    if(id&&!userClosed){
      pendingRead=id;status('正在重连');toast('连接恢复后将打开这条对话。');connect()
    }else toast('暂未连接，请稍后重试。')
    return
  }
  const turn=++route,fromList=activeView==='home',old=current,session=ws
  pendingRead='';busy=true;openingId=id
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
    stopOpening();current=t.id;draftEpoch++;composing=false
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
      else renderChat({...next,state:'running',queuePreview:null,items:[...snapshot.items,{role:'me',text}]})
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
const scan=isPages && /^pc3=([a-f0-9]{20,64})\.([\w-]{43})$/.exec(fragment)
let raw=scan?scan[2]:isTunnel?fragment:'',gist=scan?scan[1]:'',record=null,connecting=false
let lastURL='',candidate='',nextRead=0,latest=0,fetchError='',refreshAddress=false
const validRelay=url=>typeof url==='string'&&/^https:\/\/[a-z0-9-]{1,63}\.trycloudflare\.com$/.test(url)
function resetAddress(){
  lastURL=candidate=fetchError='';refreshAddress=false
  latest=nextRead=blockedUntil=limitedAttempts=0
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
  if(!standalone||edgeTipShown||!$('toast').hidden||snapshot?.approval||$('sheet').open)return
  edgeTipShown=true
  try{
    if(localStorage.getItem('pocket-edge-tip-37'))return
    localStorage.setItem('pocket-edge-tip-37','1')
  }catch{}
  toast('从屏幕左侧或右侧边缘向内滑，返回最近对话')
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
  gate(message?'连接码不可用':'连接你的电脑',message||(standalone?'主屏幕首次使用需要授权，Safari 会保持配对。':'首次使用请扫描电脑上的配对二维码。'))
}
$('joinNow').onpointerdown=e=>e.preventDefault()
$('joinHome').onsubmit=e=>{
  e.preventDefault()
  if(paired||connecting||record||!isPages||ws&&ws.readyState<=1)return
  const source=$('homeCode').value.trim()
  $('homeCode').value=''
  const m=/^PC34\.([a-z0-9-]{1,63})\.([a-zA-Z0-9_-]{43})$/.exec(source)
  if(!m){showJoin('请粘贴从 Safari 复制的完整连接码。');return}
  ticket={target:'https://'+m[1]+'.trycloudflare.com',secret:m[2]}
  $('homeCode').blur();$('joinNow').disabled=true;$('joinHome').hidden=true
  userClosed=false;connect()
}
$('shareHome').onclick=async()=>{
  if(!canShare||!paired)return
  const body=sheet('连接主屏幕')
  const explanation=el('p','','只在你自己的主屏幕应用里粘贴。拿到此码的人可以控制电脑，请勿转发或截图。两分钟内有效，只能用一次。')
  const create=el('button','solid','生成一次性连接码')
  const help=el('p','','复制后，从主屏幕打开 Pocket Codex，粘贴并点「连接主屏幕」。')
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
  btn.textContent=other.length?'待审批 '+other.length+' · '+other[0].title+' ›':''
  btn.disabled=busy
}
$('inbox').onclick=()=>{
  const row=inboxItems.find(r=>r.id!==current)
  if(!row||busy||!paired)return
  if(current){flushDraft();drafts.set(current,composer.value)}
  openChat(row.id)
}
async function pollInbox(){
  if(!paired||!hasInbox||inboxBusy||document.hidden||busy)return
  inboxBusy=true
  const session=ws
  try{
    const {pending}=await ask({op:'approvals'})
    if(session!==ws||!paired||!Array.isArray(pending))return
    drawInbox(pending)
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
    opening.onupgradeneeded=()=>opening.result.createObjectStore('pair')
    opening.onerror=()=>reject(opening.error)
    opening.onsuccess=()=>{
      const db=opening.result,tx=db.transaction('pair',action==='get'?'readonly':'readwrite'),s=tx.objectStore('pair')
      let r
      try{
        if(action==='update'){
          // A delayed write must never restore a removed or replaced pairing.
          r=s.get('device')
          r.onsuccess=()=>{
            const saved=r.result
            if(saved&&saved.gist===value.gist&&saved.until===value.until&&(saved.latest||0)<=value.latest){
              s.put({...saved,latest:value.latest,relay:value.relay},'device')
            }
          }
        }else r=action==='get'?s.get('device'):action==='del'?s.delete('device'):s.put(value,'device')
      }catch(e){db.close();reject(e);return}
      tx.oncomplete=()=>{db.close();resolve(r.result)}
      tx.onabort=()=>{db.close();reject(tx.error)}
    }
  })
}
// Separate local cache key. Never put a tunnel address in localStorage or a URL fragment.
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
  record={key:await aes(b,['encrypt','decrypt']),box:await boxKey(b),gist,until:info.until,latest:0,homeSlot}
  raw='';resetAddress()
  let saved=false
  try{
    await dbOp('set',record);saved=true
    toast(info.joinGist?'主屏幕已连接，沿用原配对有效期。':'已配对 30 天。下次直接打开这个固定网址。')
    if(navigator.storage?.persist)navigator.storage.persist().catch(()=>{})
  }catch{$('saveTip').textContent=info.joinGist?'主屏幕无法保存配对。请检查存储空间，重开后从 Safari 重新授权。':'浏览器未保存凭据。请使用普通浏览模式，在电脑上撤销后重新配对。'}
  if(info.joinGist&&saved)$('saveTip').textContent='主屏幕已连接，原配对有效期内可直接打开。'
  $('saveTip').hidden=false
}
let blockedUntil=0,limitedAttempts=0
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
  candidate='';nextRead=Date.now()+70000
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
    if(record&&(record.latest||0)<latest){
      record.latest=latest;delete record.relay
      if(lastURL!==candidate)lastURL=''
      try{await dbOp('update',record)}catch{}
    }
    return doc.url
  }catch(e){
    fetchError=e.name==='Error'?e.message:'GitHub 暂时不可达，请检查网络。'
    throw Error(fetchError)
  }finally{clearTimeout(to)}
}
async function prepare(){
  if(window.top!==window.self){gate('请直接打开网页','此页面不能嵌入其他网站。');return}
  if(isPages&&!scan){
    try{record=await dbOp('get')}catch{}
    if(record){
      gist=record.gist;latest=record.latest||0;homeSlot=standalone||!!record.homeSlot
      lastURL=await restoreRelay(record)
    }
  }
  await connect()
}

$('pushToggle').onclick=async()=>{
  const btn=$('pushToggle')
  if(!paired||!isPages||!pushAvailable)return
  btn.disabled=true
  try{
    if(btn.classList.contains('on')){
      await ask({op:'pushOff'})
      btn.classList.remove('on');btn.lastElementChild.textContent='开启任务通知'
      const reg=await navigator.serviceWorker?.getRegistration(pageURL)
      if(reg?.scope===pageURL)await (await reg.pushManager.getSubscription())?.unsubscribe()
      toast('已关闭任务通知。');return
    }
    if(!('serviceWorker' in navigator)||!('Notification' in window)||!('PushManager' in window))throw Error('此浏览器不支持推送。iPhone 请先添加到主屏幕，再从图标打开。')
    if(await Notification.requestPermission()!=='granted')throw Error('请在浏览器设置中允许通知。')
    const reg=await navigator.serviceWorker.register('./notify.js',{scope:'./'})
    await navigator.serviceWorker.ready
    const {key}=await ask({op:'pushKey'})
    let sub=await reg.pushManager.getSubscription()
    if(sub&&encodeFile(new Uint8Array(sub.options.applicationServerKey)).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'')!==key){
      await sub.unsubscribe();sub=null
    }
    if(!sub)sub=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:bytes(key)})
    await ask({op:'pushOn',subscription:sub.toJSON()})
    btn.classList.add('on');btn.lastElementChild.textContent='任务通知已开启'
    toast('有待审批操作或手机任务结束时会提醒你，通知不含聊天和命令。')
  }catch(e){toast(e.name==='Error'?e.message:'订阅失败，请检查浏览器通知权限和网络。')}
  finally{btn.disabled=false}
}

function expired(){
  resetAddress()
  route++;pendingRead='';stopOpening();busy=false;rowsData=[];delayedList=null;rowNodes.clear();$('find').value='';$('clearFind').hidden=true
  userClosed=true;paired=false;raw='';record=null;current='';snapshot=null;drafts.clear();picks.clear();prefs.clear();dirty.clear();conflicts.clear();versions.clear();clearTimeout(draftTimer);$('sheet').close();$('attachments').replaceChildren()
  $('entries').replaceChildren();$('activity').hidden=$('pendingBar').hidden=true;$('pendingText').textContent='';$('list').replaceChildren();$('input').value=''
  $('permission').querySelector('pre').textContent=''
  if(isPages){dbOp('del').catch(()=>{});$('joinHome').hidden=false;$('joinNow').disabled=false}status('未配对');gate('需要重新配对','配对已到期或被撤销。请扫描电脑上的新二维码。')
}
function resumeConnection(){
  if(!document.hidden&&!userClosed&&!paired&&!connecting&&(!ws||ws.readyState===3))connect()
}
window.addEventListener('online',resumeConnection)
window.addEventListener('pageshow',e=>{if(e.persisted)resumeConnection()})
async function connect(){
  clearTimeout(retryTimer)
  if(window.top!==window.self||connecting||ws&&ws.readyState<=1)return
  if(record&&record.until*1000<=Date.now()){expired();return}
  if(!record&&!ticket&&!validKey(raw)){if(isPages){showJoin();return}status('未配对');gate('连接你的电脑','请用手机相机扫描电脑上的配对二维码。');return}
  if(!window.crypto?.subtle){status('无法连接');gate('请使用系统浏览器','请在 Safari 或 Chrome 中打开完整的扫码链接。');return}
  userClosed=false
  if(navigator.onLine===false){
    status('网络离线')
    if(activeView==='gate')gate('手机网络已断开','网络恢复后会自动重新连接。',true)
    return
  }
  status('连接中')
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
    retryTimer=setTimeout(resumeConnection,lastURL?Math.min(15000,Math.max(1000,nextRead-Date.now())):Math.max(5000,nextRead-Date.now()))
    return
  }finally{connecting=false}
  let challenge='',seq=0,recv=0,chain=Promise.resolve(),reads=Promise.resolve(),pending=new Map()
  const socket=new WebSocket('wss://'+new URL(target).host+'/ws');ws=socket;socket.binaryType='arraybuffer'
  let authenticated=false
  const timer=setTimeout(()=>{if(!authenticated)socket.close()},cached?8000:17000)
  ask=(msg)=>new Promise((resolve,reject)=>{
    if(socket.readyState!==1){reject(Error('连接已断开'));return}
    const n=seq++
    const timeout=setTimeout(()=>{socket.close();reject(Error('响应超时，请先确认执行状态。'))},55000)
    pending.set(n,{resolve,reject,timeout})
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
      ask({op:'hello',surface:homeSlot?'home':'browser',join:ticket?pageURL:undefined}).then(async info=>{
        if(socket!==ws||socket.readyState!==1)return
        if(ticket){
          if(!info.issued||!/^[a-f0-9]{20,64}$/.test(info.joinGist||''))throw Error('连接码无效')
          gist=info.joinGist;homeSlot=true;ticket=null
        }
        if(info.ok!==true)throw Error('电脑未确认连接')
        if(info.issued)await remember(info)
        if(socket!==ws||socket.readyState!==1||userClosed)return
        authenticated=true
        if(isPages&&record){
          const changed=lastURL!==target||!record.relay
          lastURL=target;candidate='';refreshAddress=false;fetchError=''
          if(changed)saveRelay(record,target)
        }
        $('joinHome').hidden=true
        canShare=isPages&&!!info.handoff;hasInbox=!!info.approvalInbox
        $('shareHome').hidden=!canShare||homeSlot
        if(socket!==ws||socket.readyState!==1)return
        if(info.pushError)toast('上次任务通知发送失败，请检查网络或重新订阅。');enabled=info.features>=32;pushAvailable=!!info.push
        $('pushToggle').hidden=!pushAvailable
        $('pushToggle').classList.toggle('on',!!info.subscribed)
        $('pushToggle').lastElementChild.textContent=info.subscribed?'任务通知已开启':'开启任务通知'
        paired=true;delay=1200;clearTimeout(timer);status('已连接',true);updateInput()
        if(current){try{const list=await ask({op:'list'});if(!list.threads.some(t=>t.id===current))current=''}catch{current=''}}
        if(ws!==socket||!paired)return
        if(activeView!==(current?'chat':'home'))show(current?'chat':'home')
        await refresh();pollInbox()
        if(pendingRead&&activeView==='home'&&!busy&&paired){
          const desired=pendingRead;pendingRead=''
          if(rowsData.some(t=>t.id===desired))openChat(desired)
          else toast('这条对话不在当前账号的最近列表中。')
        }
      }).catch(()=>socket.close())
      return
    }
    reads=reads.then(async()=>{
      const buf=new Uint8Array(e.data)
      const dec=await crypto.subtle.decrypt({name:'AES-GCM',iv:buf.slice(0,12),additionalData:encoder.encode(challenge+'|out|'+recv++)},key,buf.slice(12))
      const d=JSON.parse(decoder.decode(dec)),p=pending.get(d.seq)
      if(p){clearTimeout(p.timeout);pending.delete(d.seq);if(d.result.error)p.reject(Error(d.result.error));else p.resolve(d.result)}
    }).catch(()=>socket.close())
  }
  socket.onclose=e=>{
    clearTimeout(timer)
    for(const p of pending.values()){clearTimeout(p.timeout);p.reject(Error('连接已断开，请在重连后确认任务状态。'))}
    pending.clear();if(ws!==socket)return
    if(userClosed)return
    if(openingId!==null){
      if(openingId&&activeView==='chat'&&!current)pendingRead=openingId
      route++;stopOpening();busy=false
      if(!current)show('home')
    }
    expandTools(false);paired=false;$('activity').hidden=true;updateInput();status('已断开');drawInbox([]);hasInbox=false
    if($('sheet').open)$('sheet').close()
    if(ticket){showJoin('连接码已使用、过期或电脑暂时离线。请在 Safari 重新生成。');return}
    if(e.code===4001){expired();return}
    if(e.code===4002){userClosed=true;gate('另一页面已连接','同一入口已有页面连接。点下方按钮切回此页面。',true);return}
    if(e.code===4004){userClosed=true;gate('保存失败','请检查 Windows 本地应用数据目录的写入权限。');return}
    const offline=navigator.onLine===false
    if(!authenticated&&!offline&&isPages&&record)refreshAddress=true
    const lookup=refreshAddress&&Date.now()>=nextRead
    if(activeView==='gate'){
      if(offline)gate('手机网络已断开','网络恢复后会自动重新连接。',true)
      else if(blockedUntil>Date.now()&&fetchError)gate('地址查询受限',fetchError,true)
      else if(lookup)gate('上次的地址连接失败','正在向 GitHub 查询电脑的最新地址。')
      else if(challenge)gate('电脑未确认连接','已接通隧道，请检查电脑端服务和配对状态。将自动重试。',true)
      else gate('暂时无法接通隧道','电脑可能离线，或隧道暂时不可用。将自动重试。',true)
    }
    if(!document.hidden&&!offline){
      retryTimer=setTimeout(resumeConnection,lookup?250:delay);delay=Math.min(20000,delay*1.6)
    }
  }
}
$('retry').onclick=()=>{
  if(Date.now()<blockedUntil){
    if(lastURL)connect() // Only retry the saved relay during GitHub's cooldown.
    return
  }
  nextRead=0;connect()
}
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!userClosed){if(!paired)resumeConnection();else{refresh();pollInbox()}}})
setInterval(()=>{tick++;if(record&&record.until*1000<=Date.now()){if(ws)ws.close();expired();return}if(!paired||document.hidden||busy)return
  if(current&&(['desktop','running','unknown','queued'].includes(snapshot?.state)||tick%2===0)||tick%6===0)refresh()
},1800)
prepare().catch(()=>gate('连接失败','请重新扫码或使用系统浏览器打开。',true))
