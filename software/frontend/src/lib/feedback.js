import {watch} from 'vue'

// Each burst repaints a small transparent tile, even on a 4K monitor.
// Manual popovers render above modal dialogs without taking keyboard focus.
function createFireworks(){
  const radius=112
  const layers=[]
  let frame=0,lastClick=-Infinity
  function createLayer(){
    const canvas=document.createElement('canvas')
    canvas.className='clickFireworks'
    canvas.setAttribute('aria-hidden','true')
    if(canvas.showPopover)canvas.popover='manual'
    const ctx=canvas.getContext('2d')
    if(!ctx)return
    const tile={canvas,ctx,active:false}
    layers.push(tile)
    return tile
  }
  function hide(tile){
    tile.active=false
    tile.canvas.remove()
  }
  function stop(){
    cancelAnimationFrame(frame)
    frame=0
    for(const tile of layers)hide(tile)
  }
  function burst(x,y,source){
    const now=performance.now()
    if(document.hidden||now-lastClick<54)return
    lastClick=now
    const tile=layers.find(t=>!t.active)||(layers.length<4?createLayer():layers.reduce((a,b)=>a.start<b.start?a:b))
    if(!tile)return
    const {canvas,ctx}=tile
    const ratio=Math.min(2,window.devicePixelRatio||1)
    const size=2*radius
    const pixels=Math.round(size*ratio)
    if(canvas.width!==pixels){
      canvas.width=canvas.height=pixels
      canvas.style.width=canvas.style.height=size+'px'
      ctx.setTransform(pixels/size,0,0,pixels/size,pixels/2,pixels/2)
      ctx.lineCap='round'
    }
    const style=getComputedStyle(source)
    const colors=[style.getPropertyValue('--a').trim(),style.getPropertyValue('--b').trim()]
    const offset=Math.random()*Math.PI
    // Broken rings open like a splash, then loose drops fly off along the same circle.
    tile.ridges=Array.from({length:4},(_,i)=>({
      reach:15+i*13,start:offset+Math.random()*6.28,color:colors[i%2],
      parts:Array.from({length:2+i%2},()=>[Math.random()*6.28,.7+Math.random()*1.3]),delay:i*34}))
    tile.sparks=Array.from({length:14},(_,i)=>{
      const angle=offset+(i+Math.random()*.7)*Math.PI/7
      const speed=(i%2?46:72)+Math.random()*18
      return {dx:Math.cos(angle)*speed,dy:Math.sin(angle)*speed,
        color:colors[i%2],life:380+Math.random()*230,width:1.5+Math.random()*1.4}
    })
    canvas.style.left=(x-radius)+'px'
    canvas.style.top=(y-radius)+'px'
    tile.active=true
    tile.start=now
    // Wait until Vue has opened or dismissed a dialog for this click.
    if(!frame)frame=requestAnimationFrame(draw)
  }
  function draw(now){
    frame=0
    let painting=false
    for(const tile of layers){
      if(!tile.active)continue
      const {canvas,ctx,sparks,ridges,start}=tile
      const elapsed=Math.max(0,now-start)
      if(elapsed>=630){hide(tile);continue}
      if(!canvas.isConnected){
        if(canvas.showPopover){
          document.body.append(canvas)
          try{canvas.showPopover()}catch{hide(tile);continue}
        }else (document.querySelector('dialog[open]')||document.body).append(canvas)
      }
      painting=true
      ctx.clearRect(-radius,-radius,radius*2,radius*2)
      // Radial velocity falls with air resistance, while gravity bends the trails.
      const t=elapsed/1000,previous=Math.max(0,t-.046)
      const travel=1-Math.exp(-6*t),tail=1-Math.exp(-6*previous)
      const drop=100*t*t-25*t,trailDrop=100*previous*previous-25*previous
      for(const ring of ridges){
        const age=(elapsed-ring.delay)/500
        if(age<=0||age>=1)continue
        ctx.strokeStyle=ring.color
        ctx.globalAlpha=(1-age)**1.4*.85
        ctx.lineWidth=2.6*(1-.6*age)
        const r=ring.reach*(.35+.65*(1-(1-age)**3))
        for(const [at,length] of ring.parts){
          ctx.beginPath()
          ctx.arc(0,0,r,ring.start+at+age*.35,ring.start+at+age*.35+length*(1-.35*age))
          ctx.stroke()
        }
      }
      for(const spark of sparks){
        const age=elapsed/spark.life
        if(age>=1)continue
        const {dx,dy,width,color}=spark
        const x=dx*travel,y=dy*travel+drop
        ctx.strokeStyle=ctx.fillStyle=color
        ctx.globalAlpha=Math.min(1,age*12,(1-age)*1.6)
        ctx.lineWidth=width*(1-.45*age)
        ctx.beginPath()
        ctx.moveTo(dx*tail,dy*tail+trailDrop)
        ctx.lineTo(x,y)
        ctx.stroke()
        ctx.beginPath()
        ctx.arc(x,y,width*.73,0,Math.PI*2)
        ctx.fill()
      }
    }
    if(painting)frame=requestAnimationFrame(draw)
  }
  return {burst,stop}
}

// Button sounds are short local Web Audio envelopes. No files or audio inputs are used.
export function installFeedback(display){
  const reduced=window.matchMedia('(prefers-reduced-motion: reduce)')
  const pulses=new Set()
  const fireworks=createFireworks()
  let audio

  function tick(control){
    if(!window.AudioContext)return
    try{
      audio ??= new AudioContext({latencyHint:'interactive'})
      if(audio.state==='suspended')audio.resume().catch(()=>{})
      const start=audio.currentTime
      const tone=control.matches('[role=switch]')?control.getAttribute('aria-checked')==='true'?570:950
        :control.closest('nav,.colorChoices')?820:control.matches('.primary')?690:control.matches('.destructive')?430:600
      const oscillator=audio.createOscillator()
      const level=audio.createGain()
      oscillator.type='sine'
      oscillator.frequency.setValueAtTime(tone*1.32,start)
      oscillator.frequency.exponentialRampToValueAtTime(tone,start+.026)
      level.gain.setValueAtTime(0,start)
      level.gain.linearRampToValueAtTime(.048,start+.002)
      level.gain.exponentialRampToValueAtTime(.0001,start+.065)
      oscillator.connect(level).connect(audio.destination)
      oscillator.onended=()=>{oscillator.disconnect();level.disconnect()}
      oscillator.start(start)
      oscillator.stop(start+.07)
    }catch{
      // An unavailable playback device must never interfere with an action.
    }
  }

  function ripple(control,event){
    if(!control.animate||!control.matches('button:is(.primary,.outline,.destructive)'))return
    const box=control.getBoundingClientRect()
    const x=event.detail?event.clientX-box.left:box.width/2
    const y=event.detail?event.clientY-box.top:box.height/2
    const radius=Math.hypot(Math.max(x,box.width-x),Math.max(y,box.height-y))
    control.style.setProperty('--wave-x',x+'px')
    control.style.setProperty('--wave-y',y+'px')
    try{
      const pulse=control.animate([
        {'--wave-size':'2px',opacity:.9},
        {'--wave-size':radius*1.2+'px',opacity:0}
      ],{duration:560,easing:'cubic-bezier(.2,.67,.24,1)',pseudoElement:'::after'})
      pulses.add(pulse)
      pulse.oncancel=pulse.onfinish=()=>pulses.delete(pulse)
    }catch{
      // Older WebView2 versions still provide the normal CSS pressed state.
    }
  }
  function stopPulses(){
    for(const pulse of pulses)pulse.cancel()
    pulses.clear()
    fireworks.stop()
  }
  function click(event){
    if(!event.isTrusted)return
    const control=event.target.closest?.('button,summary,input[type=checkbox],input[type=radio]')
    if(control?.matches(':disabled,[aria-disabled=true]'))return
    if(control){
      const audible=control.hasAttribute('data-audio-toggle')?!display.sound:display.sound
      if(audible)tick(control)
    }
    if(!display.motion||reduced.matches||control?.hasAttribute('data-motion-toggle'))return
    if(control)ripple(control,event)
    if(control?.hasAttribute('data-fireworks-toggle')?display.fireworks:display.fireworks===false)return
    if(!control&&(!event.detail||event.target.closest?.('label,input,select,textarea,[contenteditable],.photo-stage,.wipe')))return
    const box=!event.detail&&control?.getBoundingClientRect()
    const x=box?box.left+box.width/2:event.clientX
    const y=box?box.top+box.height/2:event.clientY
    fireworks.burst(x,y,control?.closest('[data-color]')||document.documentElement)
  }
  const clearWatch=watch([()=>display.motion,()=>display.fireworks],([motion,enabled])=>{
    if(!motion)stopPulses()
    else if(!enabled)fireworks.stop()
  })
  // Opening the audio device takes about 0.1 s, so do it before the first click needs it.
  const warm=setTimeout(()=>{if(display.sound&&window.AudioContext)try{audio ??= new AudioContext({latencyHint:'interactive'})}catch{}},900)
  // Capture before the application replaces a view or disables the clicked control.
  document.addEventListener('click',click,true)
  document.addEventListener('visibilitychange',stopPulses)
  reduced.addEventListener('change',stopPulses)
  return ()=>{
    document.removeEventListener('click',click,true)
    document.removeEventListener('visibilitychange',stopPulses)
    reduced.removeEventListener('change',stopPulses)
    clearWatch()
    clearTimeout(warm)
    stopPulses()
    audio?.close().catch(()=>{})
  }
}
