// The mark of a file: nested arches whose legs run down like water. Leg lengths and
// drops come from the text, usually a SHA-256 digest, so equal files share one mark.
function generator(text){
  let h=1779033703^text.length
  for(let i=0;i<text.length;i++){
    h=Math.imul(h^text.charCodeAt(i),3432918353)
    h=h<<13|h>>>19
  }
  return ()=>{
    h=h+0x6D2B79F5|0
    let t=Math.imul(h^h>>>15,1|h)
    t=t+Math.imul(t^t>>>7,61|t)^t
    return ((t^t>>>14)>>>0)/4294967296
  }
}
const cache=new Map()
export function arches(text){
  const known=cache.get(text)
  if(known)return known
  const next=generator(text||'file fingerprint'),top=24.5,lines=[]
  const step=(from,to,n)=>from+(to-from)*Math.floor(next()*n)/(n-1)
  // A leg either runs through or breaks off and lets one drop go.
  const leg=(x,end)=>{
    if(next()<.42&&end>36){const cut=step(top+3,end-9,4);lines.push(`M${x} ${(cut+6.6).toFixed(1)}V${end.toFixed(1)}`);return cut.toFixed(1)}
    return end.toFixed(1)
  }
  for(const r of [19,11.4]){
    const left=leg(24-r,step(29,45,6)),right=leg(24+r,step(29,45,6))
    lines.push(`M${24-r} ${left}V${top}A${r} ${r} 0 0 1 ${24+r} ${top}V${right}`)
  }
  const start=step(21,26,3),end=step(31,45,6)
  lines.push(`M24 ${start}V${leg(24,end)}`)
  const path=lines.join('')
  if(cache.size>900)cache.delete(cache.keys().next().value)
  cache.set(text,path)
  return path
}
