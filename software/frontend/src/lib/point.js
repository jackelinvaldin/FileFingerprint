// Where the user last pressed. Dialogs grow from this point and a new theme spreads from it.
const at={x:innerWidth/2,y:innerHeight/2}
document.addEventListener('pointerdown',e=>{at.x=e.clientX;at.y=e.clientY},{capture:true,passive:true})
document.addEventListener('keydown',e=>{
  if(e.key!=='Enter'&&e.key!==' ')return
  const box=e.target.getBoundingClientRect?.()
  if(box?.width){at.x=box.x+box.width/2;at.y=box.y+box.height/2}
},{capture:true,passive:true})
export function mark(el){
  el.style.setProperty('--px',at.x+'px')
  el.style.setProperty('--py',at.y+'px')
}
