function dismiss(){dialog.close();dialog.className='';$('#toast').hidden=true;drag=null}
function show(title,message,actions,extra=''){
 $('#toast').hidden=true;
 $('#content').innerHTML='<h2>'+title+'</h2>'+extra+'<p>'+message+'</p><div class="actions"></div>';
 for(const [label,fn,style] of actions){
  const b=document.createElement('button');b.innerHTML=label;b.className=style||'';b.onclick=fn;$('.actions').append(b)
 }
 if(!dialog.open)dialog.showModal();dialog.scrollTop=0;$('.actions button')?.focus({preventScroll:true});
}
function pause(){
 if(state!=='playing')return;
 clock();if(state!=='playing')return;state='paused';clearTimeout(tickId);drag=null;combo=0;marker=null;draw();menu();
}
function menu(){
 if(state==='playing')return pause();
 if(!['paused','ready'].includes(state))return;
 const paused=state==='paused';
 const shots=scenes.map((a,i)=>'<button class="'+(level===i?'selected':'')+'"><img alt="" src="'+paths[i]+'">'+pad(i+1)+' '+a.name+'</button>').join('');
 show(paused?'일시 정지':'장면 선택',paused?'장면이나 게임을 바꾸면 새 판이 시작돼요.':'마음에 드는 장면부터 시작할 수 있어요.',[
 [paused?'계속하기':'돌아가기',paused?start:dismiss,'primary'],
 [mode?'틀린그림찾기 시작':'숨은그림찾기 시작',()=>setup(1-mode,0)],
 ['조작법 · 소리 · 전체 화면',options],
 ['다른 게임 여섯 편',links],['놀이터 홈으로',()=>location.href='../index.html']],'<div class="shots">'+shots+'</div>');
 all('.shots button').forEach((button,i)=>button.onclick=()=>setup(mode,i));
}
function options(){
 const actions=[[sound?'소리 끄기':'소리 켜기',()=>{toggleSound();options()}]];
 if(document.fullscreenEnabled)actions.push([document.fullscreenElement?'전체 화면 해제':'전체 화면',async()=>{
  try{if(document.fullscreenElement)await document.exitFullscreen();else await document.documentElement.requestFullscreen()}catch{}options()
 }]);
 actions.push(['돌아가기',menu,'gold']);
 show('조작법','그림을 눌러 시작하세요. 오답은 3초를 잃고, 4초 안에 연속으로 찾으면 점수가 더 올라요.<br><br>돋보기로 확대한 뒤 그림을 끌어 보세요. 힌트는 정답 가까이에 노란 원을 그려요.<br><br>방향키 이동 · Enter 선택 · H 힌트<br>Z 확대 · Esc 메뉴 · 5 동전 넣기<br>게임패드 스틱 이동 · A 선택 · X 힌트<br>Y 확대 · Start 일시 정지 · Select 동전<br><br>동전은 무료예요. 시간이 끝난 판을 이어 할 때 한 닢씩 써요.',actions);
}
function links(){
 const games=[['apex-drive','에이펙스 드라이브'],['codex-aether-bastion','에테르 바스티온'],['jangyoon-starlight-rpg','별빛 도토리 숲'],['apex-line-3d-drift','에이펙스 라인'],['ballast-foundry','밸러스트 파운드리'],['jangyoon-cloud-island-3d','무지개 구름섬 공방']];
 show('함께 즐기는 게임','인터넷 연결 시 새 창에서 열려요.',[['돌아가기',menu,'gold']],'<div class="links">'+games.map(([url,name])=>'<a target="_blank" rel="noopener" href="https://shinjaehyun20.github.io/jangyoon-s-game/'+url+'/index.html">'+name+' ↗</a>').join('')+'</div>')
}
function switchTo(m){
 if(mode===m)return;
 if(state==='playing')pause();
 if(state==='paused'){
  show('새 게임을 시작할까요?','현재 판의 점수와 찾은 표시가 초기화돼요.',[['새 게임',()=>setup(m),'gold'],['계속하기',start]]);return
 }
 setup(m);
}
function record(){if(score>read('best'+mode,0))save('best'+mode,score)}
function clearStage(){
 clearTimeout(tickId);state='cleared';const bonus=Math.ceil(left/1000)*5;
 score+=bonus;record();play('win');update();const v=version;
 setTimeout(()=>{
  if(v!==version||state!=='cleared')return;
  const last=level===scenes.length-1;
  show(last?'마지막 장면 성공!':'모두 찾았어요!',scenes[level].name+' · '+found.size+'개 발견<br>남은 시간 보너스 +'+bonus+'점<br>총점 '+score+'점',[
   [last?'첫 장면부터 다시':'다음 장면  ▶',()=>setup(mode,last?0:level+1,!last),'primary'],
   [mode?'틀린그림찾기':'숨은그림찾기',()=>setup(1-mode)],['장면 선택으로',async()=>{await setup(mode,level);menu()}]
  ],'<svg style="width:95px;height:86px"><use href="#cat"/></svg>')
 },700);
}
function explode(){
 clearTimeout(tickId);state='blast';play('boom');record();update();drag=null;$('#toast').hidden=true;
 dialog.className='explode';$('#content').innerHTML='<div id="blast">BOOM!</div>';dialog.showModal();
 setTimeout(()=>{if(state==='blast'){state='over';play('over');gameOver()}},1050)
}
function gameOver(){
 dialog.className='';
 const actions=[];
 if(coins)actions.push([icon('coin')+'1개로 이어하기',()=>{
  if(state!=='over'||coins<1)return;
  coins--;save('coins',coins);left=limit;hints=3;combo=0;marker=miss=flash=null;warning=-1;start();
 },'primary']);
 actions.push(['동전 넣기  +1',addCoin,'gold'],['이 장면 다시 도전',()=>setup(mode,level,false,true)],['처음으로',()=>setup(mode)]);
 show('GAME OVER','시간이 다 됐어요! &nbsp; '+found.size+' / '+targets.length+'개 발견<br>찾은 표시와 점수는 그대로 두고<br>시간과 힌트를 다시 채워 드려요.<br><br>남은 크레딧 '+coins+'개 · 동전은 무료예요.',actions)
}
$('#credit').onclick=addCoin;$('#sound').onclick=toggleSound;
$('#difference').onclick=()=>switchTo(0);$('#hidden').onclick=()=>switchTo(1);
$('#hintBtn').onclick=hint;$('#zoomBtn').onclick=zoom;$('#menuBtn').onclick=menu;
$('#start').onclick=()=>state==='playing'?pause():start();
function back(){if(dialog.open){if(state==='paused')start();else if(state==='ready')dismiss()}else menu()}
dialog.oncancel=e=>{e.preventDefault();back()};
document.addEventListener('visibilitychange',()=>{if(document.hidden)pause()});
window.addEventListener('resize',()=>{if(sceneBase)draw()});
function move(dx,dy){
 if(!['ready','playing'].includes(state))return;
 reticle??={x:768,y:512};
 reticle.x=clamp(reticle.x+dx/scale,1536);reticle.y=clamp(reticle.y+dy/scale,1024);
 if(scale>1)center(reticle.x,reticle.y);draw();
}
function select(){
 if(dialog.open){if(dialog.contains(document.activeElement))document.activeElement.click();return}
 if(reticle)hit(reticle.x,reticle.y);else if(state==='ready')start();else move(0,0)
}
document.addEventListener('keydown',e=>{
 const k=e.key.toLowerCase();
 if(k==='5'&&!e.repeat){addCoin();return}
 if(dialog.open||e.altKey||e.metaKey||e.ctrlKey)return;
 if(k==='escape'||k==='p'){e.preventDefault();if(!e.repeat)back();return}
 const d={arrowleft:[-1,0],arrowright:[1,0],arrowup:[0,-1],arrowdown:[0,1]}[k];
 if(d){e.preventDefault();document.activeElement.blur();move(...d.map(i=>i*(e.shiftKey?7:22)));return}
 if(e.repeat)return;
 if(k==='h')hint();if(k==='z')zoom();
 if((k==='enter'||k===' ')&&document.activeElement.tagName!=='BUTTON'){e.preventDefault();select()}
});
let keys=[],lastFrame=0;
function padLoop(t){
 requestAnimationFrame(padLoop);const gp=navigator.getGamepads?.()?.find(Boolean);
 if(!gp){keys=[];return}
 const down=gp.buttons.map(b=>b.pressed),edge=i=>down[i]&&!keys[i];
 const dt=Math.min(40,t-lastFrame);lastFrame=t;
 if(edge(8))addCoin();else if(edge(9)||edge(1)){if(state==='ready'&&edge(9)&&!dialog.open)start();else back()}
 else if(dialog.open){
  const buttons=all('dialog button,dialog a');let i=buttons.indexOf(document.activeElement);
  const dir=edge(12)||edge(14)?-1:edge(13)||edge(15)?1:0;
  if(dir&&buttons.length)buttons[(i+dir+buttons.length)%buttons.length].focus();
  if(edge(0))select()
 }else{
  const axis=i=>Math.abs(gp.axes[i])>.14?gp.axes[i]:0;
  const x=(+!!down[15])-(+!!down[14])||axis(0),y=(+!!down[13])-(+!!down[12])||axis(1);
  if(x||y)move(x*dt*.62,y*dt*.62);
  if(edge(0))select();if(edge(2))hint();if(edge(3))zoom();
 }
 keys=down;
}
document.getElementById('mini').onclick=menu;refreshSound();setup();if(navigator.getGamepads)requestAnimationFrame(padLoop);
