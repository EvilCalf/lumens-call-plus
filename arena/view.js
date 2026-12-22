'use strict'
const $=id=>document.getElementById(id)
function el(tag,cls='',text=''){
  const e=document.createElement(tag)
  e.className=cls
  e.textContent=text
  return e
}
const players=['A','B'], cards={}, names=new Map(), uploads=[null,null]
let frames=[], games=[], index=0, game=0, playing=false, running=false, generation=0, busy=false
let session=0, teams=[], maxLP=4000, last=0
const phases={draw:'抽卡阶段',standby:'准备阶段',main1:'主要阶段 1',battle:'战斗阶段',main2:'主要阶段 2',end:'结束阶段'}
const actions=[["Don't activate anything",'不连锁'],['End the turn','结束回合'],['Enter the Battle Phase','进入战斗阶段'],['Go to Main Phase 2','进入主要阶段 2'],['Face-up Defense Position','表侧守备表示'],['Face-up Attack Position','表侧攻击表示'],['Normal Summon ','通常召唤 '],['Special Summon ','特殊召唤 '],['Flip Summon ','反转召唤 '],['Activate ','发动 '],['Attack with ','攻击 · '],['Set ','盖放 '],['a face-down card','里侧卡片'],['(can attack directly)','（可直接攻击）'],['Negate that effect','无效该效果']]
function translate(text){
  if(text==='Yes'||text==='No')return text==='Yes'?'是':'否'
  for(const [en,zh] of names)text=text.replaceAll(en,zh)
  for(const [en,zh] of actions)text=text.replaceAll(en,zh)
  return text.replaceAll('Special Summon','特殊召唤').replaceAll(': Equip',' · 装备').replaceAll(': Destroy',' · 破坏')
}
async function api(path,data){
  const r=await fetch(path,data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{})
  const value=await r.json()
  if(!r.ok)throw Error(value.error||'请求失败')
  return value
}
function parseDeck(text){
  const deck={main:[],extra:[]}
  let zone='main'
  for(let line of text.split(/\r?\n/)){
    line=line.trim()
    if(line==='!side')break
    if(line==='#extra')zone='extra'
    if(!line||line.startsWith('#'))continue
    if(!/^\d{1,10}$/.test(line))throw Error('YDK 中含有无效卡号')
    deck[zone].push(Number(line))
  }
  return deck
}
function setup(i,catalog){
  const box=el('div','setup '+players[i])
  const row=el('div'),deck=el('select'),ai=el('select'),file=el('input'),upload=el('label','upload','导入 YDK')
  deck.id='deck'+i;ai.id='ai'+i
  deck.setAttribute('aria-label',players[i]+' 卡组')
  ai.setAttribute('aria-label',players[i]+' 版本')
  file.type='file';file.accept='.ydk';file.hidden=true
  upload.append(file)
  for(const [id,name,n,x] of catalog)deck.add(new Option(name+' · '+n+' / '+x,id))
  deck.value=i?'blue_eyes':'red_eyes_beatdown'
  if(!deck.value)deck.selectedIndex=i
   ai.add(new Option('原版扩展搜索','plus'));ai.add(new Option('原版 CPU','original'))
  ai.selectedIndex=i
  file.onchange=async()=>{
    try{
      if(!file.files.length)return
      const f=file.files[0]
      if(f.size>32768)throw Error('文件过大')
      uploads[i]=parseDeck(await f.text())
      deck.querySelector('option[value=custom]')?.remove()
      deck.add(new Option(f.name,'custom'));deck.value='custom'
      $('error').textContent=''
    }catch(e){$('error').textContent=e.message}
    file.value=''
  }
  row.append(el('b','sideCode',players[i]),ai,upload)
  box.append(row,deck);$('teams').append(box)
  deck.onchange=ai.onchange=()=>{if(!frames.length&&!running){readTeams();render()}}
}
function readTeams(){
  teams=players.map((_,i)=>[$('deck'+i).selectedOptions[0].text.split(' · ')[0],$('ai'+i).selectedOptions[0].text])
  maxLP=+$('lp').value
}
const pending=new Set(), loading=new Set(), retry=new Map()
function insertArt(box,code){
  if(box.querySelector('img'))return
  const img=el('img')
  img.alt=cards[code]?.[0]||''
  img.src='art/'+code
  img.onerror=()=>img.remove()
  box.prepend(img)
}
function requestArt(box,code){
  if(!code||!cards[code])return
  box.dataset.card=code
  if(cards[code][2])return insertArt(box,code)
  if(!$('art').checked||loading.has(code)||Date.now()<(retry.get(code)||0))return
  pending.add(code)
  pump()
}
async function pump(){
  if(loading.size>=2||!pending.size||!$('art').checked)return
  const code=pending.values().next().value
  pending.delete(code);loading.add(code)
  $('artStatus').textContent='下载中'
  let status='retry'
  try{status=(await api('art',{code})).status}catch{}
  if(status==='ready'){
    cards[code][2]=true
    for(const box of document.querySelectorAll('[data-card="'+code+'"]'))insertArt(box,code)
  }else{
    retry.set(code,status==='retry'?Date.now()+31000:Infinity)
    if(status==='retry')setTimeout(()=>{
      const visible=document.querySelector('[data-card="'+code+'"]')
      if(visible)requestArt(visible,code)
    },32000)
  }
  loading.delete(code)
  if(!loading.size)$('artStatus').textContent=status==='retry'?'稍后重试':''
  pump()
}
$('art').onchange=()=>{
  if(!$('art').checked){pending.clear();$('artStatus').textContent='';return}
  for(const box of document.querySelectorAll('[data-card]'))requestArt(box,+box.dataset.card)
}
function showCard(c){
  const [name,desc]=cards[c[0]]||[]
  const p=$('info');p.replaceChildren()
  delete p.dataset.card
  requestArt(p,c[0])
  p.append(el('h2','',name||c[1]),el('p','',c[1]+' · '+c[0]),el('div','',desc||'暂无卡片说明'))
  if(!$('detail').open)$('detail').showModal()
}
function tile(c,small=false){
  const name=cards[c[0]]?.[0]||c[1]||'未知卡'
  const b=el('button','card'+(!small&&c[4]?.includes('defense')?' def':''),name)
  b.title=name;b.onclick=()=>showCard(c)
  requestArt(b,c[0])
  if(!small&&c[2]!=null)b.append(el('em','',c[2]+' / '+(c[3]??'–')))
  const flags=[c[5]?'盖放':'',c[6]?'×'+c[6]:'',c[7]?'无效':''].filter(Boolean)
  if(flags.length)b.append(el('i','',flags.join(' ')))
  return b
}
function slot(c,t){
  const box=el('div','slot',c?'':t)
  if(c)box.append(tile(c))
  return box
}
function pile(title,n,list){
  const box=el(list?.length?'button':'div','pile',title)
  box.append(el('b','',n))
  if(list?.length)box.onclick=()=>{
    const p=$('info');delete p.dataset.card;p.replaceChildren(el('h2','',title))
    for(const c of list.filter(Boolean))p.append(tile(c))
    $('detail').showModal()
  }
  return box
}
function side(i,s){
  const box=el('div','side '+players[i]),badge=el('div','badge'),life=el('div','life')
  const bar=el('i');bar.style.width=Math.min(100,100*s.lp/maxLP)+'%';life.append(bar)
  badge.append(el('b','',players[i]),el('div','',teams[i]?.[0]||''),el('span','',teams[i]?.[1]||''),el('strong','','LP  '+s.lp),life)
  const hand=el('div','hand')
  if(!s.hand.length)hand.append(el('small','','手牌  0'))
  for(const c of s.hand.filter(Boolean))hand.append(tile(c,true))
  const mz=el('div','row'),sz=el('div','row')
  function build(row,cells){if(i)cells.reverse();row.append(...cells)}
  const zones=(arr,symbol)=>Array.from({length:5},(_,k)=>slot(arr[k],symbol))
  const extra=s.monsters.slice(5).filter(Boolean)
  build(mz,[s.field?slot(s.field):pile('除外',s.banished.length,s.banished),...zones(s.monsters,'◇'),pile('墓地',s.grave.length,s.grave)])
  build(sz,[pile('额外',s.extra,s.extraCards),...zones(s.spells,'✧'),pile('卡组',s.deck)])
  if(s.field)badge.append(pile('除外',s.banished.length,s.banished))
  if(extra.length)for(const c of extra)badge.append(tile(c,true))
  box.append(...(i?[badge,hand,sz,mz]:[mz,sz,hand,badge]))
  return box
}
function jump(n,auto=false){
  index=Math.max(0,Math.min(frames.length-1,n));playing=auto;last=Date.now();render()
}
function render(){
  const f=frames[index]
  const blank={lp:maxLP,hand:[],monsters:[],spells:[],grave:[],banished:[],deck:'–',extra:'–'}
  const mid=el('div','mid',f?'第 '+f.turn+' 回合   ·   '+players[f.active]+'   /   '+(phases[f.phase]||f.phase):'◇   等待开局   ◇')
  $('field').replaceChildren(side(1,f?.sides[1]||blank),mid,side(0,f?.sides[0]||blank))
  $('seek').max=Math.max(0,frames.length-1);$('seek').value=index
  $('counter').textContent=(f?index+1:0)+' / '+frames.length
  $('play').textContent=playing?'暂停':'播放'
  $('action').textContent=f?(f.team<0?result(games[game]):players[f.team]+'  ›  '+translate(f.label)):(running?'等待 AI 决策…':'选择卡组，开始第一场 AI 对战')
  $('chain').textContent=f?.chain.length?'连锁  '+f.chain.map((x,i)=>(i+1)+' '+translate(x)).join(' → '):''
  $('cost').textContent=f?f.ms+' ms':''
  const score=$('scores');score.replaceChildren()
  for(const [label,v] of [...(f?.scores||[])].sort((a,b)=>b[1]-a[1])){
    const row=el('div','result'+(label===f.label?' selected':''),translate(label))
    row.append(el('b','',v.toLocaleString('zh-CN')));score.append(row)
  }
  const sources={new_line:'采用新路线',cached_line:'沿用已有路线',scored:'已比较候选',fallback:'无搜索分数 / 回退'}
  if(f?.source)score.prepend(el('p','',sources[f.source]||f.source))
  if(f?.ai?.tier){
    const bot=f.ai
    score.prepend(el('p','','难度 '+bot.tier+' · '+(bot.profile||'通用 Bot')+
      (bot.script?' · 专属脚本 '+bot.script.split('.').pop():'')))
  }
  if(!score.children.length)score.append(el('p','',!f?'等待决策':f.team<0?'本局结束':'本步没有候选评分'))
  const issues={passed_open_battle:'空场跳过战斗',own_field_emptied_extra_return:'己方清场并返回额外',
    decision_over_30s:'决策超过 30 秒',retry_canceled_summon:'取消后重试同一召唤',
    ended_with_summon:'仍有特召候选时结束',unused_new_card:'新入手的卡可用却结束'}
  const marks=new Map((games[game]?.flags||[]).filter(n=>n.frame<frames.length).map(n=>[n.frame,n.tags.map(t=>issues[t]||t).join('、')]))
  const next=$('nextFlag')
  next.hidden=!marks.size
  next.textContent='下一处待复查（'+marks.size+'）'
  next.onclick=()=>jump([...marks.keys()].find(i=>i>index)??marks.keys().next().value)
  const h=$('history');h.replaceChildren()
  frames.forEach((step,i)=>{
    const x=el('button','entry '+players[step.team]+(index===i?' selected':''))
    x.append(el('b','','T'+step.turn+' · '+(players[step.team]||'终')),translate(step.label))
    if(marks.has(i))x.append(el('strong','flag',' ⚑ '+marks.get(i)))
    x.onclick=()=>jump(i);h.append(x)
  })
  h.scrollTop=Math.max(0,(h.children[index]?.offsetTop||0)-h.clientHeight/2)
}
function result(g){return ['A 胜','B 胜','平局','达到决策上限'][g?.winner]||(running?'模拟中':'未完成')}
function review(on){
  $('config').hidden=on;$('review').hidden=!on;$('settings').textContent=on?'对战设置':'返回观战'
  if(on)render()
}
function refresh(){
  const g=games[game], completed=games.filter(x=>x.winner!=null)
  const wins=i=>completed.filter(x=>x.winner===i).length
  const mean=completed.reduce((s,x)=>s+x.turn,0)/(completed.length||1)
  const pct=i=>completed.length?' ('+Math.round(wins(i)*100/completed.length)+'%)':''
  $('stats').textContent='A 胜 '+wins(0)+pct(0)+'　B 胜 '+wins(1)+pct(1)+'　平局 '+wins(2)+'　上限 '+wins(3)+'　平均 '+mean.toFixed(1)+' 回合'
    +(g?' ｜ 种子 '+g.seed+' · '+players[g.first]+' 先手':'')+(g?.searched?' ｜ 搜索 '+g.searched.join(' / ')+' 次':'')
  const select=$('games')
  while(select.length>games.length)select.remove(select.length-1)
  games.forEach((x,i)=>{
    if(!select[i])select.add(new Option('',i))
    select[i].text='第 '+(i+1)+' 局 · '+result(x)+' · '+x.turn+' 回合'+(x.flags?.length?' · ⚑ '+x.flags.length:'')
  })
  select.value=game
  $('start').disabled=!teams.length||running
  $('stop').disabled=!running
  $('export').disabled=!games[game]
}
async function poll(){
  if(busy)return
  busy=true
  const token=generation
  try{
    const data=await api('poll?game='+game+'&from='+frames.length)
    if(token!==generation)return
    if(data.id!==session){
      session=data.id;game=0;frames=[];index=0
      if(data.match){teams=data.match.teams;maxLP=data.match.lp}
      if(data.id)review(true)
      return
    }
    games=data.games;running=data.running
    $('status').textContent=data.message
    $('error').textContent=data.message.startsWith('模拟中断')?data.message:''
    refresh()
    if(data.frames.length){
      Object.assign(cards,data.cards)
      for(const f of data.frames)for(const s of f.sides){
        for(const c of [...s.hand,...s.monsters,...s.spells,...s.grave,...s.banished,s.field]){
          if(c?.[1]&&cards[c[0]]?.[0])names.set(c[1],cards[c[0]][0])
        }
      }
      frames.push(...data.frames);render()
    }
  }catch(e){$('status').textContent='连接中断，请检查观战器窗口'}
  finally{busy=false}
}
$('start').onclick=async()=>{
  $('start').disabled=true
  try{
    const data=await api('start',{decks:players.map((_,i)=>$('deck'+i).value==='custom'?uploads[i]:$('deck'+i).value),
      versions:players.map((_,i)=>$('ai'+i).value),count:+$('count').value,lp:+$('lp').value,seed:+$('seed').value})
    readTeams();generation++;session=data.id;game=0;games=[];frames=[];running=true;index=0;playing=true
    review(true);refresh();poll()
  }catch(e){$('error').textContent=e.message;$('start').disabled=false}
}
$('stop').onclick=()=>api('stop',{}).catch(e=>$('status').textContent=e.message)
$('export').onclick=()=>{location.href='export?game='+game}
$('settings').onclick=()=>review(!$('config').hidden)
$('games').onchange=()=>{generation++;game=+$('games').value;frames=[];jump(0,true);poll()}
$('seek').oninput=()=>jump(+$('seek').value)
$('restart').onclick=()=>jump(0)
$('prev').onclick=()=>jump(index-1)
$('next').onclick=()=>jump(index+1)
$('live').onclick=()=>jump(frames.length-1,true)
$('play').onclick=()=>jump(!playing&&index===frames.length-1&&!running?0:index,!playing)
$('lp').onchange=()=>{if(!frames.length&&!running){readTeams();render()}}
setInterval(()=>{
  if(!playing||$('detail').open||Date.now()-last<1550/parseFloat($('speed').value))return
  if(index+1<frames.length)jump(index+1,true)
  else if((!running||games[game]?.winner!=null)&&frames.length>=(games[game]?.length||0))jump(index)
},80)
$('start').disabled=true
api('catalog').then(catalog=>{
  players.forEach((_,i)=>setup(i,catalog));readTeams();render();poll();setInterval(poll,650)
}).catch(e=>$('status').textContent=e.message)
