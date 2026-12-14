'use strict';
const $=s=>document.querySelector(s), all=s=>[...document.querySelectorAll(s)];
const icon=name=>'<svg class="i" aria-hidden="true"><use href="#'+name+'"/></svg>';
for(const el of all('[data-i]'))el.insertAdjacentHTML('afterbegin',icon(el.dataset.i));
const boards=all('.board'), dialog=$('dialog'), counts=[5,6,7,8];
const paths=window.art||Array.from({length:8},(_,i)=>'../picture-difference/shared/assets/'+i+'.webp');
const images=paths.map(()=>new Image());
function loadArt(i){
 const image=images[i];
 if(!image.src || (image.complete && !image.naturalWidth))image.src=paths[i];
 return image.decode();
}
const read=(key,def)=>{try{return Number(localStorage.getItem('pic-v1-'+key)??def)}catch{return def}};
const save=(key,v)=>{try{localStorage.setItem('pic-v1-'+key,v)}catch{}};
let coins=read('coins',3),sound=!!read('sound',1),ctx,toastId;
let mode=location.hash==='#hidden'||(!location.hash&&window.firstHidden)?1:0;
let level=0,state='loading',targets=[],found=new Set(),hints=3,score=0,enterScore=0,combo=0,lastHit=0;
let left=0,limit=0,deadline=0,second=0,warning=0,tickId,version=0,sceneBase,sceneAlt,marker,miss,flash;
let scale=1,ox=0,oy=0,drag,reticle,previous={},activeHint=-1;
const pad=n=>String(n).padStart(2,'0'),scoreStr=n=>String(n).padStart(6,'0');
function toast(s){clearTimeout(toastId);$('#toast').textContent=s;$('#toast').hidden=false;toastId=setTimeout(()=>$('#toast').hidden=true,1550)}
function audioOn(){
 if(!sound)return;
 try{ctx??=new AudioContext();if(ctx.state==='suspended')ctx.resume()}catch{}
}
function play(type){
 if(!sound||!ctx)return;
 const notes={start:[392,523,659,784],coin:[988,1319],good:[659,988,1319],bad:[185,139],hint:[880,659,880],tick:[784],win:[523,659,784,1047,784,1047],over:[392,330,294,196],boom:[135,83,49]};
 (notes[type]||[]).forEach((n,i)=>{
  const t=ctx.currentTime+i*(type==='over'?.18:.08),o=ctx.createOscillator(),g=ctx.createGain();
  o.type=['boom','bad','over'].includes(type)?'sawtooth':'square';o.frequency.value=n;
  const end=t+(type==='boom'?.52:type==='tick'?.065:type==='over'?.28:.15);
  g.gain.setValueAtTime(.0001,t);g.gain.exponentialRampToValueAtTime(.045,t+.007);g.gain.exponentialRampToValueAtTime(.0001,end);
  o.connect(g).connect(ctx.destination);o.start(t);o.stop(end+.01);
 });
}
function refreshSound(){$('#sound').innerHTML=icon(sound?'audio':'mute');$('#sound').title=sound?'소리 끄기':'소리 켜기'}
function toggleSound(){sound=!sound;save('sound',+sound);audioOn();refreshSound();play('coin')}
function addCoin(){audioOn();if(coins<99){coins++;play('coin');save('coins',coins);$('#coins').textContent=coins;if(state==='over')gameOver();else toast('동전 한 닢!  크레딧 '+coins)}else toast('크레딧이 가득 찼어요')}
function shuffle(list){
 let a=[...list];for(let i=a.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[a[i],a[j]]=[a[j],a[i]]}return a
}
// Each feathered patch is composited once. Both boards use the very same pixels elsewhere.
function makeVariant(base,alt,areas){
 const out=document.createElement('canvas');out.width=1536;out.height=1024;
 const c=out.getContext('2d');c.drawImage(base,0,0);
 for(const {x,y,w,h} of areas){
  const patch=document.createElement('canvas');patch.width=w*2;patch.height=h*2;
  const p=patch.getContext('2d');p.drawImage(alt,w-x,h-y);p.globalCompositeOperation='destination-in';
  for(const horizontal of [true,false]){
   let g=p.createLinearGradient(0,0,horizontal?2*w:0,horizontal?0:2*h);
   g.addColorStop(0,'transparent');g.addColorStop(.075,'black');g.addColorStop(.925,'black');g.addColorStop(1,'transparent');
   p.fillStyle=g;p.fillRect(0,0,2*w,2*h);
  }
  c.save();
  // The napkin meets the apple along a curved edge. Keep each puzzle independent.
  if(base===images[2]&&(x===557||x===527)){
   c.beginPath();c.moveTo(460,462);c.lineTo(493,440);
   c.bezierCurveTo(513,429,560,426,573,463);c.lineTo(605,492);
   const edge=x===557?300:540;
   c.lineTo(605,edge);c.lineTo(460,edge);c.closePath();c.clip();
  }
  c.drawImage(patch,x-w,y-h);c.restore();
 }
 return out;
}
function buildClues(){
 const items=$('#items');items.replaceChildren();if(!mode)return;
 for(const a of targets){
  const item=document.createElement('div'),cv=document.createElement('canvas'),size=Math.max(a.w,a.h)*2.4;
  cv.width=cv.height=160;const c=cv.getContext('2d');
  c.drawImage(sceneBase,Math.max(0,Math.min(1536-size,a.x-size/2)),Math.max(0,Math.min(1024-size,a.y-size/2)),size,size,0,0,160,160);
  item.className='clue';item.append(cv,document.createTextNode(a.name));items.append(item);
 }
}
async function setup(m=mode,l=0,carry=false,retry=false){
 const v=++version;clearTimeout(tickId);dismiss();state='loading';mode=m;level=l;reticle=marker=miss=flash=drag=null;scale=1;ox=oy=0;
 activeHint=-1;hints=3;combo=lastHit=0;found.clear();score=carry?score:retry?enterScore:0;enterScore=score;
 const scene=scenes[l],id=m+'-'+l,values=m?scene.clues:scene.changes;
 const n=counts[l]+m;
 if(!previous[id]){
  const mask=read('last-'+id,0);
  if(mask)previous[id]=values.filter((_,i)=>mask&(1<<i));
 }
 let chosen=previous[id]?shuffle(values).slice(0,n):values.slice(0,n);
 if(previous[id]&&chosen.every(a=>previous[id].includes(a)))chosen[0]=values.find(a=>!chosen.includes(a));
 previous[id]=chosen;
 save('last-'+id,chosen.reduce((mask,v)=>mask|(1<<values.indexOf(v)),0));
 targets=chosen.map(a=>m?{name:a[0],x:a[1],y:a[2],w:a[3]/2,h:a[4]/2}:{x:a[0],y:a[1],w:a[2],h:a[3]});
 limit=left=(90+l*10+m*5)*1000;second=warning=-1;
 document.body.classList.toggle('seek',!!m);
 $('#difference').setAttribute('aria-pressed',!m);$('#hidden').setAttribute('aria-pressed',!!m);
 $('#stageName').textContent=scene.name;$('#stageNum').textContent='STAGE '+pad(l+1);
 $('#pips').innerHTML='<span></span>'.repeat(n);$('#items').replaceChildren();
 $('#guide').textContent='그림을 펼치는 중…';$('#start').disabled=true;$('#hintBtn').disabled=true;
 $('#zoomBtn').classList.remove('active');$('#zoomBtn').disabled=true;$('#zoomBtn').title='그림 확대 (Z)';
 try{await Promise.all((m?[l]:[l,l+4]).map(loadArt))}catch{
  if(v===version)show('그림을 불러오지 못했어요','파일을 다시 열어 주세요.',[['다시 시도',()=>setup(m,l),'gold']]);return
 }
 if(v!==version)return;
 sceneBase=images[l];sceneAlt=m?null:makeVariant(sceneBase,images[l+4],targets);
 buildClues();state='ready';$('#start').disabled=false;$('#zoomBtn').disabled=false;update();draw();clock();
}
function update(){document.body.classList.toggle("zooming",scale>1);
 $('#score').textContent=scoreStr(score);$('#best').textContent=scoreStr(read('best'+mode,0));
 $('#coins').textContent=coins;$('#hints').textContent=hints;$('#hintBtn').disabled=!hints||!['ready','playing'].includes(state);
 $('#found').textContent=found.size+'/'+targets.length;
 all('#pips span').forEach((p,i)=>p.classList.toggle('ok',i<found.size));
 all('.clue').forEach((p,i)=>p.classList.toggle('ok',found.has(i)));
 $('#guide').textContent=scale>1?'그림을 끌어 이동하고 돋보기로 돌아가세요.':mode?'목록에 있는 물건 '+targets.length+'개를 그림에서 찾아보세요.':'다른 곳 '+targets.length+'개를 찾으세요. 어느 쪽을 눌러도 돼요!';
 $('#start').innerHTML=state==='ready'?icon('play')+'게임 시작':icon('pause')+'일시 정지';
}
function draw(){
 if(state==='loading')return;
 const now=performance.now();
 boards.forEach((b,j)=>{
  if(mode&&j)return;
  const cv=b.firstElementChild,c=cv.getContext('2d'),unit=1536/Math.max(280,b.clientWidth)/scale;
  c.setTransform(scale,0,0,scale,-ox*scale,-oy*scale);c.drawImage(j?sceneAlt:sceneBase,0,0);
  function ring(x,y,r,color,dashes=[]){
   c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.setLineDash(dashes);c.strokeStyle='#252035';c.lineWidth=5.8*unit;c.stroke();
   c.strokeStyle=color;c.lineWidth=3.3*unit;c.stroke();c.setLineDash([]);
  }
  for(const i of found){
   const a=targets[i];ring(a.x,a.y,Math.max(11*unit,Math.max(a.w,a.h)*1.05+3*unit),'#55ffcc');
  }
  if(marker&&now<marker.end){
   const a=targets[marker.i],radius=Math.max(20*unit,Math.max(a.w,a.h)+6*unit);
   ring(a.x,a.y,radius+unit*(9+7*Math.sin(now*.008)),'#ffdf37',[9*unit,4*unit]);
  }
  if(miss&&now<miss.end){
   c.strokeStyle='#fff';c.lineCap='round';c.beginPath();
   for(let k of [-1,1]){c.moveTo(miss.x-7*unit,miss.y+7*k*unit);c.lineTo(miss.x+7*unit,miss.y-7*k*unit)}
   c.lineWidth=7*unit;c.stroke();c.strokeStyle='#e8423d';c.lineWidth=4*unit;c.stroke();
  }
  if(flash&&now<flash.end){
   let a=targets[flash.i],t=(flash.end-now)/700;
   c.save();c.globalAlpha=Math.min(1,t*3);c.textAlign='center';c.lineWidth=4*unit;c.font='bold '+(19*unit)+'px Arial';c.strokeStyle='#242034';c.fillStyle='#fff38b';
   const y=a.y+(a.y-oy<55*unit?1:-1)*(41-22*t)*unit;c.strokeText(flash.text,a.x,y);c.fillText(flash.text,a.x,y);c.restore();
  }
  if(reticle){ring(reticle.x,reticle.y,10*unit,'white');ring(reticle.x,reticle.y,1*unit,'#ff7656')}
 });
}
let animating=false;
function animate(){
 if(animating)return;animating=true;
 function frame(){draw();if([miss,flash,marker].some(a=>a&&a.end>performance.now()))requestAnimationFrame(frame);else animating=false}
 frame()
}
function clock(){
 if(state==='playing')left=Math.max(0,deadline-performance.now());
 const s=Math.ceil(left/1000);if(second!==s){
  second=s;$('time').textContent=pad(Math.floor(s/60))+':'+pad(s%60);
  document.body.classList.toggle('danger',s<=10);
  if(state==='playing'&&s>0&&s<=10&&s!==warning){warning=s;play('tick')}
 }
 $('#gauge').style.width=(100*left/limit)+'%';
 if(state==='playing'&&!left)explode();
}
function loop(){clearTimeout(tickId);clock();if(state==='playing')tickId=setTimeout(loop,70)}
function start(){
 if(!['ready','paused','over'].includes(state))return;
 audioOn();dismiss();state='playing';deadline=performance.now()+left;play('start');update();loop();
}
function hint(){
 if(state==='ready')start();if(state!=='playing'||!hints)return;clock();if(state!=='playing')return;
 const remaining=targets.map((a,i)=>i).filter(i=>!found.has(i));let i=remaining.find(i=>i>activeHint)??remaining[0];
 activeHint=i;marker={i,end:performance.now()+3400};hints--;combo=0;play('hint');
 if(scale>1)center(targets[i].x,targets[i].y);animate();update();
}
function hit(x,y){
 if(state==='ready')start();if(state!=='playing')return;clock();if(state!=='playing')return;
 const unit=1536/boards[0].clientWidth/scale;
 const distance=a=>Math.max(Math.abs(x-a.x)/Math.max(a.w+6*unit,14*unit),Math.abs(y-a.y)/Math.max(a.h+6*unit,14*unit));
 let index=-1,nearest=1;
 targets.forEach((a,i)=>{
  const d=distance(a);if(d<=nearest){index=i;nearest=d}
  if(mode&&level===2&&a.name==='솔방울'&&!found.has(i)){
   const other={...a,x:1110,y:900};
   const alt=distance(other);if(alt<nearest){index=i;nearest=alt;targets[i]=other}
  }
 });
 if(found.has(index))return;
 const now=performance.now();
 if(index===-1){combo=0;miss={x,y,end:now+480};play('bad');deadline-=3000;toast('아쉬워요!  −3초');clock();animate();return}
 found.add(index);if(marker?.i===index)marker=null;
 combo=now-lastHit<4200?Math.min(5,combo+1):1;lastHit=now;
 const gain=100+25*(combo-1);score+=gain;flash={i:index,text:'+'+gain,end:now+700};play('good');animate();update();
 if(found.size===targets.length)clearStage();
}
const clamp=(v,hi)=>Math.min(hi,Math.max(0,v));
function center(x,y){ox=clamp(x-768/scale,1536-1536/scale);oy=clamp(y-512/scale,1024-1024/scale)}
function zoom(){
 if(!['playing','ready'].includes(state))return;
 scale=scale===1?2.3:1;const at=reticle||{x:768,y:512};center(at.x,at.y);
 $('#zoomBtn').classList.toggle('active',scale>1);$('#zoomBtn').title=scale>1?'전체 그림 보기 (Z)':'그림 확대 (Z)';draw();update()
}
for(const b of boards){
 function coords(e){const r=b.firstElementChild.getBoundingClientRect();return [(e.clientX-r.left)*1536/r.width/scale,(e.clientY-r.top)*1024/r.height/scale]}
 b.onpointerdown=e=>{
  if(e.button||drag||!['ready','playing'].includes(state))return;
  audioOn();reticle=null;b.setPointerCapture(e.pointerId);const [x,y]=coords(e);
  drag={x,y,ox,oy,id:e.pointerId,move:false};
 };
 b.onpointermove=e=>{
  if(!drag||e.pointerId!==drag.id)return;
  const [x,y]=coords(e);
  if(Math.hypot(x-drag.x,y-drag.y)*scale*b.clientWidth/1536>7)drag.move=true;
  if(drag.move&&scale>1){ox=clamp(drag.ox+drag.x-x,1536-1536/scale);oy=clamp(drag.oy+drag.y-y,1024-1024/scale);draw()}
 };
 b.onpointerup=e=>{
  if(drag?.id!==e.pointerId)return;
  const d=drag;drag=null;if(!d.move)hit(d.ox+d.x,d.oy+d.y)
 };
 b.onpointercancel=b.onlostpointercapture=e=>{if(drag?.id===e.pointerId)drag=null};
}
