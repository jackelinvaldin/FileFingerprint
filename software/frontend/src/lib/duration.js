// Use one integer conversion so a rounded millisecond carries into the next second.
export function duration(seconds,live=false){
  if(seconds==null||!Number.isFinite(seconds))return '—'
  const ms=Math.max(0,Math.round(seconds*1000))
  const pair=n=>String(Math.floor(n)).padStart(2,'0')
  const whole=[pair(ms/3600000),pair(ms/60000%60),pair(ms/1000%60)].join(':')
  return whole+'.'+String(ms%1000).padStart(3,'0').slice(0,live?1:3)
}
