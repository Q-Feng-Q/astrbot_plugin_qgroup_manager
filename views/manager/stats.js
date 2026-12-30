// 统计页读取服务器已保存的分群配置；切换周期和群聊不修改规则草稿。
const nf = new Intl.NumberFormat('zh-CN')
const colors = ['#138db9','#139b90','#d88b11','#dc558b','#666bd7','#3278dc','#925cca','#348764']
const periods = ['总','日','周','月','年']
const pageSize = 15
const amount = n => nf.format(n)
const dateText = v => v.replaceAll('-', '.')
const svgNS = 'http://www.w3.org/2000/svg'
function svg(tag, attrs){
 const el=document.createElementNS(svgNS, tag)
 for(const [key,value] of Object.entries(attrs))el.setAttribute(key,value)
 return el
}

function curve(values, small=false){
 const width=small?115:1000, height=small?40:86
 const peak=Math.max(1,...values)
 const points=values.map((n,i)=>[i*width/Math.max(1,values.length-1),height-4-n/peak*(height-12)])
 const chart=svg('svg',{viewBox:'0 0 '+width+' '+height,preserveAspectRatio:'none','aria-hidden':true})
 const line=points.reduce((d,[x,y],i)=>{
  if(!i)return 'M0 '+y
  const mid=(points[i-1][0]+x)/2
  return d+' C'+mid+' '+points[i-1][1]+' '+mid+' '+y+' '+x+' '+y
 },'')
 const attrs={d:line+' V'+height+' H0 Z',fill:'currentColor',opacity:'.12'}
 if(!small){
  const gradient=svg('linearGradient',{id:'speechFill',x1:0,y1:0,x2:0,y2:1})
  gradient.append(svg('stop',{offset:'0%','stop-color':'currentColor','stop-opacity':'.22'}),
   svg('stop',{offset:'100%','stop-color':'currentColor','stop-opacity':'.045'}))
  chart.append(gradient)
  attrs.fill='url(#speechFill)';attrs.opacity=1
 }
 chart.append(svg('path',attrs),svg('path',{d:line,fill:'none',stroke:'currentColor','stroke-width':small?1.4:2,'vector-effect':'non-scaling-stroke'}))
 return chart
}

export function createDashboard({$,node,icon,button,keys,groupName,note,dialog,showDialog,post,current,groups,active,setBusy,select,settings,directory}){
 let period='总', date=null, selection='', data=null, request=0, previews=0, page=1, index=null, limit=10
 let expanded='',duplicates=new Set()
 const board=$('statsBoard'), members=$('statsMembers'), groupList=$('statsGroups')
 const query=$('statsGroupQuery'), find=$('statsMemberQuery'), pick=$('statsSelect')
 const blank=$('statsEmpty'), foot=$('statsFoot'), tabs=$('statsTabs')
 const exportBtn=button('下载图片',()=>exportImage(false),'stats-download')
 const sendBtn=button('',()=>exportImage(true),'primary stats-send')
 const sendText=node('span','发送到本群')
 sendBtn.append(sendText)
 const settingsBtn=button('统计设置',()=>settings(current()),'stats-config')
 settingsBtn.prepend(icon('settings'));exportBtn.prepend(icon('download'));sendBtn.prepend(icon('send'))
 for(const label of document.querySelectorAll('#dashboard .stats-find'))label.prepend(icon('search'))
 $('statsDateLabel').prepend(icon('calendar'))
 $('statsPrev').append(icon('right'));$('statsNext').append(icon('right'))
 $('statsPrev').onclick=()=>move(data?.previous)
 $('statsNext').onclick=()=>move(data?.following)
 $('statsNow').onclick=()=>move(null)
 $('statsDate').onchange=e=>{if(e.target.value)move(e.target.value)}
 $('statsRolling').onchange=e=>switchPeriod(e.target.value)
 query.oninput=groupChoices
 pick.onchange=()=>select(pick.value)
 find.oninput=()=>{page=1;rankings()}
 for(const key of periods){
  const b=button(key,()=>switchPeriod(key))
  b.title=key+'榜';b.dataset.period=key
  tabs.append(b)
 }

 function leave(){
  request++;previews++;selection='';query.value='';find.value=''
  data=null;index=null;expanded='';duplicates.clear()
  members.replaceChildren();groupList.replaceChildren();pick.replaceChildren()
  board.hidden=true
 }
 function move(anchor){
  if(anchor==='')return
  date=anchor;page=1;expanded='';draw()
 }
 function switchPeriod(key){
  if(key===period&&date===null)return
  period=key
  move(null)
 }
 function tabsState(){
  for(const b of tabs.children)b.setAttribute('aria-pressed',String(b.dataset.period===period))
  $('statsRolling').value=periods.includes(period)?'':period
  $('statsRolling').classList.toggle('chosen',period.endsWith('天'))
 }
 function groupChoices(){
  const word=query.value.trim().toLowerCase()
  groupList.replaceChildren();pick.replaceChildren()
  const selectors=keys().sort((a,b)=>(index?.[b]?.total??-1)-(index?.[a]?.total??-1))
  let selected
  $('statsGroupCount').textContent=selectors.length+' 个群'
  for(const k of selectors){
   const [bot,gid]=k.split(':'), g=groups()[k], text=groupName(k), info=index?.[k]
   const enabled=index?!!info:g.effective.stats
   const caption=info?amount(info.total)+' 条 · '+amount(info.active)+' 人':enabled?'正在读取':'未开启统计'
   const name=(g.name?text+' · '+gid:text)
   pick.add(new Option(name+(enabled?'':'（未开启）'),k))
   if(word&&!(name+' '+bot).toLowerCase().includes(word))continue
   const item=button('',()=>{if(k!==current())select(k)},'stats-group')
   item.dataset.group=k
   item.setAttribute('aria-pressed',String(k===current()))
   item.title=name+' · 机器人 '+bot+' · '+caption+(info?' · 曲线为截至期末的近 7 天发言量':'')
   const main=node('div'), title=node('b',text)
   main.append(title,node('small',g.name?'群号 '+gid:'机器人 '+bot),node('span',caption))
   item.append(main)
   if(info?.spark?.some(Boolean))item.append(curve(info.spark,true))
   else if(!enabled)item.classList.add('stats-off')
   if(k===current())selected=item
   groupList.append(item)
  }
  pick.value=current()
  if(!groupList.children.length)groupList.append(node('p',keys().length?'没有匹配的群聊':'暂无管理群','stats-nothing'))
  if(selected&&!word){
   const top=selected.offsetTop
   if(top<groupList.scrollTop||top+selected.offsetHeight>groupList.scrollTop+groupList.clientHeight)
    groupList.scrollTop=Math.max(0,top-8)
  }
 }

 function empty(title,tip,action){
  board.hidden=true;blank.hidden=false
  const badge=node('div','','stats-empty-icon');badge.append(icon('dashboard'))
  blank.replaceChildren(badge,node('h2',title),node('p',tip))
  if(action)blank.append(action)
 }
 function heading(){
  const tools=$('groupTools')
  tools.replaceChildren(settingsBtn,exportBtn,sendBtn)
  tools.hidden=current()==='*'
  exportBtn.hidden=sendBtn.hidden=!groups()[current()]?.effective.stats
  exportBtn.disabled=sendBtn.disabled=true
 }
 function trend(){
  const el=$('statsTrend')
  const {labels,values,unit,complete}=data.trend
  el.replaceChildren()
  el.removeAttribute('aria-label')
  el.classList.toggle('no-curve',values.length<2)
  if(values.length<2){
   if(!complete)el.append(node('small','此日仅有完整的日汇总，无完整小时记录。'))
   return
  }
  const top=Math.max(...values),at=values.indexOf(top)
  const describe=i=>labels[i]+' · '+amount(values[i])+' 条'
  const chart=curve(values), tag=node('div','','stats-float'),marker=node('i')
  const legend=node('div','','stats-legend')
  const start=node('span',labels[0]),end=node('span',labels.at(-1))
  legend.append(start,node('span','每'+unit+'发言 · 峰值 '+amount(top)+' 条'),end)
  tag.hidden=marker.hidden=true
  el.setAttribute('aria-label','每'+unit+'发言趋势，最高 '+describe(at))
  let point=at
  function show(i){
   point=i
   graph.setAttribute('aria-valuenow',i)
   graph.setAttribute('aria-valuetext',describe(i))
   const x=i/(values.length-1)
   tag.textContent=describe(i)
   marker.style.left=x*100+'%';marker.style.top=(82-values[i]/top*74)/86*100+'%'
   tag.style.left='clamp(78px,'+x*100+'%,calc(100% - 78px))'
   tag.hidden=marker.hidden=false
  }
  function inspect(e){
   const rect=chart.getBoundingClientRect()
   const x=Math.max(0,Math.min(1,(e.clientX-rect.left)/rect.width))
   show(Math.round(x*(values.length-1)))
  }
  chart.onpointermove=chart.onpointerdown=inspect
  const hide=()=>{marker.hidden=tag.hidden=true}
  chart.onpointerleave=e=>{if(e.pointerType!=='touch')hide()}
  const graph=node('div','','stats-plot')
  graph.tabIndex=0
  graph.setAttribute('role','slider')
  graph.setAttribute('aria-label','查看每'+unit+'发言数量')
  graph.setAttribute('aria-valuemin',0)
  graph.setAttribute('aria-valuemax',values.length-1)
  graph.setAttribute('aria-valuenow',at)
  graph.setAttribute('aria-valuetext',describe(at))
  graph.onfocus=()=>show(point)
  graph.onblur=hide
  graph.onkeydown=e=>{
   const next={ArrowLeft:point-1,ArrowDown:point-1,ArrowRight:point+1,ArrowUp:point+1,Home:0,End:values.length-1}
   if(e.key==='Escape')return hide()
   if(!Object.hasOwn(next,e.key))return
   e.preventDefault();show(Math.max(0,Math.min(values.length-1,next[e.key])))
  }
  graph.append(chart,marker,tag)
  el.append(graph,legend)
 }

 function hero(){
  const title=data.group_name||groupName(current())
  $('statsName').textContent=title
  $('statsName').title=title+' · 机器人 '+data.bot
  $('statsId').textContent=(data.group_name||groups()[current()].name?'群号 '+data.group+' · ':'')+'机器人 '+data.bot
  $('statsTotal').textContent=amount(data.total)
  $('statsPeople').replaceChildren(node('span','发言总数'),node('span',amount(data.active)+' 人参与'))
  const all=period==='总'
  $('statsPrev').hidden=$('statsNext').hidden=all
  $('statsPrev').disabled=!data.previous;$('statsNext').disabled=!data.following
  $('statsNow').hidden=data.current
  $('statsDate').disabled=all
  $('statsDate').value=data.end;$('statsDate').max=data.today
  $('statsDateLabel').classList.toggle('fixed',all)
  const from=dateText(data.start),to=dateText(data.end)
  const dates=all&&!data.total?'全部记录':from===to?to:from+' – '+to
  $('statsDates').textContent=dates
  $('statsDateLabel').title=all?'已记录的全部日期':'选择一天，查看该日期所在的统计周期'
  trend()
 }

 function memberInfo(row){
  const details=node('dl','','stats-details')
  details.id='stats-detail-'+row.uid
  const fields=[['QQ 号',row.uid],['活跃天数',amount(row.days)+' 天'],['单日最高',amount(row.peak)+' 条'],['本期首次发言',row.first]]
  for(const [k,v] of fields){
   const field=node('div')
   field.append(node('dt',k),node('dd',v));details.append(field)
  }
  return details
 }
 function rankings(){
  if(!data)return
  const value=find.value.trim().toLowerCase()
  const rows=data.members.filter(r=>!value||r.name.toLowerCase().includes(value)||r.uid.includes(value))
  const pages=Math.max(1,Math.ceil(rows.length/pageSize))
  page=Math.min(page,pages)
  members.replaceChildren()
  for(const row of rows.slice((page-1)*pageSize,page*pageSize)){
   const li=node('li','','stats-member')
   li.value=row.rank;li.dataset.rank=row.rank
   const medal=node('span',row.rank,'stats-number')
   const first=row.name?Array.from(row.name)[0].toUpperCase():row.uid.slice(-2)
   const avatar=node('span',first,'stats-avatar')
   avatar.style.backgroundColor=colors[(Number(row.uid)+3)%colors.length]
   avatar.setAttribute('aria-hidden','true')
   const who=button('',()=>{
    expanded=expanded===row.uid?'':row.uid
    rankings()
    members.querySelector('[data-rank="'+row.rank+'"] .stats-who')?.focus({preventScroll:true})
   },'stats-who')
   const title=node('b',row.name||'QQ '+row.uid)
   who.title=(row.name?row.name+' · ':'')+'QQ '+row.uid
   who.setAttribute('aria-label','查看成员详情 · '+who.title)
   who.setAttribute('aria-expanded',String(expanded===row.uid))
   const hint=duplicates.has(row.name)?'QQ '+row.uid:'最近发言 '+row.last
   who.append(title,node('small',hint),icon('right'))
   const track=node('div','','stats-track'),fill=node('i')
   fill.style.width=row.n/data.total*100+'%'
   track.append(fill);track.setAttribute('aria-hidden','true')
   const numbers=node('div','','stats-numbers')
   numbers.append(node('b',amount(row.n)),node('span',row.percent))
   li.append(medal,avatar,who,track,numbers)
   if(expanded===row.uid){
    const details=memberInfo(row)
    if(duplicates.has(row.name))details.querySelector('div:last-child').replaceChildren(node('dt','最近发言'),node('dd',row.last))
    who.setAttribute('aria-controls',details.id)
    li.append(details)
   }
   members.append(li)
  }
  if(!rows.length)members.append(node('li',value?'没有找到匹配的成员':'这个周期还没有发言记录','stats-nothing'))
  const pager=$('statsPager')
  pager.replaceChildren()
  pager.hidden=!rows.length
  pager.append(node('span',value?'匹配 '+rows.length+' 人 · 保留原排名':'共 '+amount(data.active)+' 人'))
  const shift=step=>{page+=step;rankings();$('statsMembers').parentElement.scrollIntoView({block:'start'})}
  if(pages>1){
   const prev=button('上一页',()=>shift(-1)),next=button('下一页',()=>shift(1))
   prev.disabled=page===1;next.disabled=page===pages
   pager.append(prev,node('b',page+' / '+pages),next)
  }
 }

 async function draw(){
  const id=++request, k=current()
  if(!active())return
  if(k!==selection){
   selection=k
   find.value='';page=1;data=null;expanded=''
  }
  const valid=()=>id===request&&active()&&k===current()
  previews++
  heading();tabsState();groupChoices()
  foot.replaceChildren()
  const setup=button('前往发言统计设置',()=>settings(k),'primary')
  if(k==='*'){
   empty('暂无可查看的群聊','开启群管理后，在该群的「群管理」中打开发言统计。',button('前往群聊管理',directory,'primary'))
   return
  }
  board.setAttribute('aria-busy','true')
   if(!groups()[k].effective.stats)empty('本群未开启发言统计','群主或管理员可在群里发送「@机器人 开启群聊统计」，也可在本群设置中开启。',setup)
  else if(!data)empty('正在读取发言记录','正在汇总本群数据…')
  try{
   const result=await post({action:'stats_view',scope:k,period,date})
   if(!valid())return
   if(result.error)throw Error(result.error)
   index=result.groups
   data=result.data
   limit=result.limit||10
   groupChoices()
   if(!data){
     exportBtn.hidden=sendBtn.hidden=true
     empty('本群未开启发言统计','群主或管理员可在群里发送「@机器人 开启群聊统计」。只统计开启期间的发言。',setup)
    return
   }
    const seen=new Set()
    duplicates.clear()
    for(const row of data.members){
     if(row.name&&seen.has(row.name))duplicates.add(row.name)
     seen.add(row.name)
    }
   board.hidden=false;blank.hidden=true;blank.replaceChildren()
   hero();rankings()
   exportBtn.disabled=false;exportBtn.hidden=sendBtn.hidden=false
   sendBtn.disabled=!data.total
   sendText.textContent=result.blocked?'预览图片':'发送到本群'
   sendBtn.replaceChildren(icon(result.blocked?'dashboard':'send'),sendText)
   sendBtn.title=data.total?(result.blocked||'先预览，再确认发送。'):'本期暂无发言记录'
   exportBtn.title='保存本期前 '+limit+' 名的图片'
   const note=node('span','北京时间 '+data.stamp+' 更新')
   note.prepend(icon('clock'))
   foot.append(note,node('span','统计仅覆盖开启期间 · 图片展示前 '+limit+' 名'))
  }catch{
   if(valid()){
    data=null;index=null;groupChoices()
    empty('未能读取群聊统计','请核对本群是否仍在管理范围，或刷新后重试。',button('重新读取',()=>draw()))
   }
  }finally{if(valid())board.removeAttribute('aria-busy')}
 }

 function download(png,name){
  const link=node('a')
  link.href='data:image/png;base64,'+png
  link.download=name+'.png'
  document.body.append(link);link.click();link.remove()
 }

 async function exportImage(share){
  if(!active()||!data||board.hidden||board.getAttribute('aria-busy')==='true')return
  const k=current(), seq=++previews, chosen=period
  const valid=()=>seq===previews&&k===current()&&active()
  const [bot,gid]=k.split(':')
  const filename='群聊统计-'+gid+'-'+chosen+'榜-'+data.end
  const body=node('div','','stats-preview'),actions=node('div','','dialog-actions')
  const close=button('取消',()=>dialog.close())
  const target=node('div','','stats-target')
  target.append(node('b',data.group_name||groupName(k)),node('small','群号 '+gid+' · 机器人 '+bot))
  const dest=()=>dialog.open&&body.isConnected
  if(share){
   body.append(target,node('p','正在生成统计图…'));actions.append(close)
   showDialog(sendText.textContent,body,actions)
  }
  exportBtn.disabled=sendBtn.disabled=true
  try{
   const out=await post({action:share?'stats_preview':'dashboard',scope:k,period:chosen,
                        date:chosen==='总'?null:data.end})
   if(!valid()||(share&&!dest()))return
   if(!out.png){
    body.replaceChildren(target,node('p',out.error||'暂时无法生成图片。'),node('pre',out.text||''))
    if(!share)showDialog('统计摘要',body,actions)
    if(!actions.children.length)actions.append(close)
    return
   }
   if(!share){download(out.png,filename);return}
   const image=new Image()
   image.src='data:image/png;base64,'+out.png
   image.alt=out.text
   const state=node('p',out.blocked||'确认后会把这张图片发送到本群，群内所有成员均可见。','stats-send-info')
   state.setAttribute('role','status')
   body.replaceChildren(target,image,state)
   const save=button('下载图片',()=>download(out.png,filename))
   actions.replaceChildren(save,close)
   if(out.preview&&!out.blocked){
    const confirm=button('确认发送',async()=>{
     if(!valid()||!dest()||confirm.disabled)return
     confirm.disabled=true;confirm.textContent='正在发送…'
     dialog.inert=true;setBusy(true)
     try{
      const result=await post({action:'stats_send',scope:k,preview:out.preview})
      if(result.sent){
       dialog.close()
       note('统计图已发送至 '+groupName(k))
      }else{
       state.textContent=result.error||'未能确认发送结果，请在 QQ 核实。'
      }
     }catch{
      state.textContent='发送结果未知，请先在 QQ 核实。系统不会自动重发。'
     }finally{
      dialog.inert=false;setBusy(false)
      confirm.remove()
      if(dest())state.scrollIntoView({block:'center'})
     }
    },'primary')
    confirm.prepend(icon('send'));actions.append(confirm)
   }
   close.textContent='关闭'
  }catch{
   if(!valid())return
   if(share&&dest())body.replaceChildren(target,node('p','无法生成统计图，请检查群设置并重新预览。'))
   else if(!share)note('无法生成统计图，请稍后再试。')
  }finally{
   if(valid()){exportBtn.disabled=false;sendBtn.disabled=!data?.total}
  }
 }
 function today(){period='日';date=null;selection='';page=1}
 return {draw,leave,today}
}
