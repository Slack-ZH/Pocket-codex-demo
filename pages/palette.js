'use strict'
// Apply the saved palette before the first frame, including a Home Screen launch.
const paletteKey='pocket-codex-palette-v46'
const uiStyleKey='pocket-codex-appearance-v1'
let savedPalette,uiStyle='glass'
try{
  uiStyle=localStorage.getItem(uiStyleKey)==='classic'?'classic':'glass'
  savedPalette=localStorage.getItem(paletteKey)
  if(!savedPalette&&localStorage.getItem('pocket-codex-palette')==='green')savedPalette='green'
}catch{}
const systemDark=matchMedia('(prefers-color-scheme: dark)')
function paintPalette(choice){
  const glass=uiStyle==='glass'
  document.documentElement.dataset.ui=uiStyle
  const name=choice==='green'||choice==='blue'||choice==='white'?choice:glass?'blue':'white'
  document.documentElement.dataset.palette=name
  const dark=name!=='white'&&systemDark.matches
  document.querySelector('meta[name=color-scheme]').content=dark?'dark':'light'
  const theme=document.querySelector('meta[name=theme-color]')
  const glassTone=name==='white'?'#fafbfd':name==='green'?(dark?'#12332b':'#dff8ef'):(dark?'#1c2b45':'#e1ebfd')
  theme.content=glass?glassTone:dark?(name==='green'?'#121b18':'#101c30'):'#ffffff'
  return name
}
paintPalette(savedPalette)
function refreshChrome(){paintPalette(document.documentElement.dataset.palette)}
systemDark.addEventListener('change',refreshChrome)
window.addEventListener('pageshow',refreshChrome)
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshChrome()})
