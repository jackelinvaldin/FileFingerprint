// The sheet of water behind every page and the large fingerprint it runs through.
// The print is a set of nested rounded ridges cut to the shape of a fingertip. Light
// pours over the crown of every ridge and down both sides, like water over stone.
// The pointer drags both along, a click sends out rings.
export const vertex=`attribute vec2 p;void main(){gl_Position=vec4(p,0.,1.);}`
export const fragment=`
precision highp float;
uniform vec2 size;      // css pixels
uniform float ratio;    // bitmap pixels per css pixel
uniform float crest;    // where the curtain ends, from the top
uniform float hang;     // how far single strands reach below that
uniform float calm;     // 1 open water, lower behind text
uniform float front;    // how far the water has come down, 0 .. 1
uniform float rush;     // a folder is held above the window
uniform float time;
uniform vec3 rock;      // pointer x, y, strength
uniform vec2 drag;      // where the pointer is heading, css pixels
uniform vec3 drops[3];  // clicks: x, y, seconds since
uniform vec4 mark;      // fingerprint: center x, y, half height, strength
uniform vec2 birth;     // opening: how much of the print is drawn, 1 while it shines by itself
uniform vec3 deep,flow,foam;
float hash(float n){return fract(sin(n*127.1)*43758.5453);}
float hash2(vec2 p){p=fract(p*vec2(123.34,456.21));p+=dot(p,p+45.32);return fract(p.x*p.y);}
float noise(vec2 p){
  vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);
  return mix(mix(hash2(i),hash2(i+vec2(1,0)),f.x),mix(hash2(i+vec2(0,1)),hash2(i+vec2(1,1)),f.x),f.y);
}
const float seed=3.;    // which print
// Distance field of the ridges: x ring number, y angle from the crown.
vec2 ridge(vec2 q){
  q.x/=mix(1.,.84,smoothstep(-.1,1.,q.y));              // legs draw together downwards
  float lean=(hash(seed+1.)-.5)*.30;
  q.x-=lean*(q.y+.1)*exp(-dot(q,q)*3.2);                // the core leans one way
  q.x+=.012*sin(q.y*5.+hash(seed)*6.3);
  float top=-.16,low=.10+.12*hash(seed+2.);
  float y=q.y<top?q.y-top:q.y>low?(q.y-low)*.52:0.;
  return vec2(length(vec2(q.x,y)),atan(q.x,-(q.y+.02)));
}
// Returns ridge coverage and the light running along it.
vec2 print(vec2 p){
  float H=mark.z,count=11.5;
  vec2 q=(p-mark.xy)/H;
  float oval=length(q/vec2(.765,1.));
  if(oval>1.08)return vec2(0.);
  vec2 k=ridge(q);
  float e=1.5/H,slope=max(.4,length(vec2(ridge(q+vec2(e,0.)).x-k.x,ridge(q+vec2(0.,e)).x-k.x))/e);
  float ring=k.x*count,id=floor(ring),wide=.29*H/count;
  float across=(fract(ring)-.5)*H/count/slope;
  // Each ridge ends in a round cap: at the fingertip outline and at a break or two.
  float rim=(1.-.075*hash(id+seed*3.)-oval)*H*.8;
  float g1=(hash(id*1.7+seed)-.5)*5.2,g2=(hash(id*2.9+seed+7.)-.5)*5.2;
  float arc=max(k.x,.05)*H;
  // Two breaks close together would leave a crumb between them.
  if(abs(g1-g2)*(id+.5)/count*H<wide*9.)g2=g1;
  float cut=min(abs(k.y-g1),id>3.?abs(k.y-g2):9.)*arc-wide*1.75;
  float end=min(rim,id<1.?99.:cut);
  // While it is being drawn every ridge runs from the crown down both sides, the inner
  // ones first, and carries a bright drop at its tip.
  float lead=99.;
  if(birth.x<1.){
    float part=clamp(birth.x*1.62-id*.052,0.,1.);
    lead=(part*part*(3.-2.*part)*3.5-.12-abs(k.y))*arc;
    end=min(end,lead);
  }
  float dist=length(vec2(across,min(0.,end-wide)))-wide;
  float ink=(1.-smoothstep(-.6,.6,dist*max(1.,ratio)))*step(0.,end);
  // Light travels from the crown down both sides at the same pace on every ridge.
  float run=abs(k.y)*arc,side=sin(k.y)*1.6;   // no seam at the crown or below
  float glow=noise(vec2(id*5.3+side,run*.0085-time*.62))*.68+noise(vec2(id*9.1+side,run*.027-time*1.25))*.32;
  float round=1.-.35*smoothstep(0.,1.,abs(across)/wide);  // ridges are slightly domed
  float tip=birth.x<1.?exp(-max(0.,lead)/(H*.11)):0.;
  return vec2(ink,max(smoothstep(.30,.72,glow),tip)*round);
}
void main(){
  vec2 p=vec2(gl_FragCoord.x,size.y*ratio-gl_FragCoord.y)/ratio;
  // Below the crest the sheet thins out into fine threads that fade like spray.
  float strand=floor(p.x/4.),tip=hash(strand+3.);
  float reach=(.25+.75*noise(vec2(p.x*.013,4.)))*(.18+.82*tip*tip);
  float under=max(0.,p.y-crest)/(hang*reach+1.);
  float body=under<=0.?1.:(1.-smoothstep(1.,1.8,abs(p.x-(strand+.5)*4.)))*pow(max(0.,1.-under),1.4);
  body=max(body,1.-smoothstep(0.,1.,p.y-crest));
  if(body<=0.){gl_FragColor=vec4(0.);return;}

  // Everything below is sampled from bent space, so water and print yield together.
  vec2 d=p-rock.xy,w=p;
  float near=exp(-dot(d,d)/11000.)*rock.z;
  w-=d*near*.34+drag*near;
  float ringing=0.;
  for(int i=0;i<3;i++){
    vec2 o=p-drops[i].xy;float age=drops[i].z,len=length(o)+.01;
    float wave=sin((len-age*430.)/19.)*exp(-pow((len-age*430.)/62.,2.))*exp(-age*2.1)*step(age,2.5);
    w-=o/len*wave*13.;ringing+=wave;
  }
  float s=w.x;

  float y=w.y,span=p.x/size.x;
  float open=mix(smoothstep(.30,.80,span),1.,rush*.7);
  s+=26.*sin(y*.0021+s*.004);
  float n1=noise(vec2(s*.0105,y*.0013-time*.17));
  float n2=noise(vec2(s*.043+n1*1.6,y*.0030-time*.46));
  float n3=noise(vec2(s*.17,y*.0062-time*.92));
  float n4=noise(vec2(s*.52,y*.0110-time*1.55));
  float silk=n1*.44+n2*.30+n3*.16+n4*.10;

  float fall=y/size.y;
  float shown=1.-smoothstep(front-.16,front+.03,fall+(n2-.5)*.22);
  float water=open*shown;
  float lift=mix(.10,1.,water)*mix(.55,1.,calm);
  vec3 c=mix(deep*.80,deep,smoothstep(.2,.7,silk));
  c=mix(c,flow,smoothstep(.36,.66,silk)*lift);
  c=mix(c,foam,pow(smoothstep(.46,.80,silk),1.6)*water*calm);
  // Fine threads catch the light.
  c=mix(c,foam,smoothstep(.72,.97,n4)*smoothstep(.45,.75,n2)*.55*water*calm);

  float cell=floor(s/7.),h=hash(mod(cell,41.));
  float at=fract(y/(420.+300.*h)-time*(.34+.3*h)+fract(h*57.3));
  float dash=smoothstep(0.,.045,at)*(1.-smoothstep(.045,.052,at))*step(.62,h)*(1.-smoothstep(1.1,1.9,abs(fract(s/7.)*7.-3.5)));
  c=mix(c,foam,dash*.9*mix(.16,1.,water)*mix(.35,1.,calm));

  // Spray where the water lands or where it is still arriving.
  float spray=exp(-abs(fall-front)*13.)*step(front,.999)*open;
  spray+=smoothstep(.72,1.05,fall)*open*calm*step(crest,size.y*4.)*step(size.y,crest)*.5;
  c=mix(c,foam,clamp(spray*(.25+.6*noise(vec2(s*.045,y*.009-time*.8))),0.,.75));

  c=mix(c,foam,clamp(ringing,0.,1.)*.22*mix(.3,1.,open));
  // The first frame is the plain color of the window, the water shows up out of it.
  c=mix(deep,c,smoothstep(0.,.8,birth.x));

  if(mark.w>.002){
    vec2 k=print(w);
    vec2 q=(w-mark.xy)/mark.z;
    float tip=1.-smoothstep(.80,1.12,length(q/vec2(.80,1.03)));
    // The fingertip shades the water behind it, the ridges carry the light instead.
    c=mix(c,deep*.92,tip*.80*mark.w*smoothstep(0.,.8,birth.x));
    float lit=max(birth.y,1.-smoothstep(front-.05,front+.05,fall+(n2-.5)*.08));
    vec3 line=mix(mix(deep,flow,.42),mix(flow,foam,.18+.82*k.y),lit);
    c=mix(c,line,k.x*mark.w);
  }
  c=mix(c,flow,min(1.,under*1.5));
  c+=(hash2(p+fract(time))-.5)*.012;   // breaks up banding
  gl_FragColor=vec4(c,1.)*body;
}`
