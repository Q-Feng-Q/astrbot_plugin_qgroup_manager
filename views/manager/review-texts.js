// 全局文案和每个群的规则草稿分开。预览只使用服务端内置的样例。
export function createReviewTexts({$,node,button,icon,note,post,active,busy,lock,confirm}){
 const root=$('reviewTexts'),drafts=new Map()
 const icons={join:'add',message:'chat',appeal:'review',card:'users',risk:'shield',command:'rules',friend:'add',join_result:'check',reminder:'clock',role_watch:'users',alert:'pause',actions:'settings',response:'chat'}
 const tips={
  join:'昵称、QQ 等级和性别来自申请人的 QQ 资料。性别仅用于展示，可删除 {性别} 和对应标签。等级隐藏或无法核实时，不会自动通过有等级限制的申请。',
  message:'本群会真实 @ 发言人。管理员确认违规后才按群设置尝试撤回，正常或忽略会保留原消息。',
  friend:'好友申请只推送到已配置的审核 QQ，不会发到群里。',
  actions:'「回复方式」会按协议能力切换。请保留有效期、选项和指令。仅支持编号时，写死的引用提示会改用编号示例。',
  reminder:'提醒沿用原来的编号和截止时间，可带编号处理。能取得消息号时也可以引用提醒回复。',
  appeal:'在原群隐藏申诉理由，审核群和私聊里可以查看脱敏后的摘要。',
  risk:'用于成员头衔申请、头衔内容复核和升级前的待办。在原群隐藏操作参数。',
  response:'只回复发起审核操作的人所在的会话。保留「处理结果」可以显示成功状态或未执行的具体原因。',
  join_result:'在「入群规则」开启审核结果回执后发送。{审核结论} 会说明命中的硬规则，模型判定只显示群助手的结论。发到本群时，全群都能看到申请资料和摘要。',
 }
 const hasActions=id=>['join','message','appeal','card','command','risk'].includes(id)
 const value=id=>drafts.get(id)?.text??items.get(id)?.text
 const layout=()=>drafts.get('message')?.layout??items.get('message')?.layout
 const matches=(item,draft)=>item?.text===draft.text.trim()&&item?.layout===draft.layout
 const standard=item=>item.text===item.default&&item.layout!=='text'
 const layoutNames={card:'彩色卡片',text:'简洁文字'}
 const dirty=()=>drafts.size>0
 const request=(action,body={})=>post({action,scope:'*',...body})
 let items=new Map(),selected='join',target='current',debug=false,numbered=false,limit=420
 let serial=0,previewId=0,timer
 function mark(){
  document.querySelector('#tabs .text-templates-nav')?.classList.toggle('has-changes',dirty())
 }
 function adopt(data){
  items=new Map(data.items.map(it=>[it.kind,it]))
  limit=data.limit
  for(const [id,draft] of drafts)if(matches(items.get(id),draft))drafts.delete(id)
 }
 function conflict(id){return drafts.has(id)&&drafts.get(id).rev!==items.get(id).rev}
 function leave(){serial++;previewId++;clearTimeout(timer)}
 async function draw(){
  leave()
  const id=serial
  root.replaceChildren(node('p','正在读取全局文案…','empty'))
  try{
   const data=await request('review_templates')
   if(id!==serial||!active())return
   if(data.error)throw Error(data.error)
   adopt(data)
   paint()
  }catch(e){
   if(id!==serial||!active())return
   const msg=node('div','','review-error')
   msg.append(node('span',e.message||'加载失败'),button('重新加载',draw))
   root.replaceChildren(msg)
  }
 }
 function pick(kind){
  if(busy()||kind===selected)return
  selected=kind;paint()
 }
 function paint(){
  clearTimeout(timer);previewId++
  const item=items.get(selected)
  if(!item)return
  const menu=node('div','','copy-scenes'),select=node('select','','copy-choose')
  select.setAttribute('aria-label','选择审核文案')
  const entries=new Map()
  let group=''
  for(const scene of items.values()){
   if(scene.category!==group){group=scene.category;menu.append(node('div',group,'copy-caption'))}
   const b=button(scene.title,()=>pick(scene.kind))
   b.prepend(icon(icons[scene.kind]))
   b.setAttribute('aria-pressed',String(selected===scene.kind))
   b.setAttribute('aria-label',scene.title)
   menu.append(b)
   const opt=new Option(scene.title,scene.kind)
   select.add(opt);entries.set(scene.kind,{b,opt})
  }
  select.value=selected;select.onchange=()=>pick(select.value)
  const box=node('div','','copy-main'),top=node('div','','copy-top')
  const title=node('h2',item.title),badge=node('span','','pill')
  const titleWrap=node('div','','copy-heading')
  titleWrap.append(title,badge)
  const headingTip=node('p',tips[selected]||'修改文案只影响接下来发出的通知，原有的审核权限和操作规则不变。','copy-hint')
  top.append(titleWrap,headingTip)
  const wrap=node('div','','copy-columns')
  const edit=node('div','','copy-edit'),display=node('div','','copy-display')
  const isMessage=selected==='message'&&!!item.layout
  let mode=isMessage?layout():null
  const switches=node('div','','segments copy-layout'),help=node('p','','copy-hint')
  if(isMessage){
   switches.setAttribute('role','group')
   switches.setAttribute('aria-label','群消息复核展示方式')
   for(const [key,name] of Object.entries(layoutNames)){
    const b=button(name,()=>{if(mode!==key){mode=key;sync()}})
    b.dataset.mode=key;b.prepend(icon(key==='card'?'rules':'chat'));switches.append(b)
   }
   const style=node('div','','copy-edit copy-style')
   style.append(switches,help)
   wrap.classList.add('with-layout')
   wrap.append(style)
  }
  const heading=node('div','','copy-row')
  const label=node('label','通知正文');label.htmlFor='reviewText'
  const reset=button('恢复默认',()=>{if(isMessage)mode='card';replace(item.default)},'link');reset.prepend(icon('refresh'))
  const input=node('textarea');input.id='reviewText';input.spellcheck=false;input.value=value(selected)
  input.setAttribute('aria-describedby','copyCount copyInvalid')
  const count=node('small','','copy-count');count.id='copyCount'
  const invalid=node('div','','copy-invalid');invalid.id='copyInvalid';invalid.setAttribute('role','alert')
  const counter=node('div','','copy-counter');counter.append(invalid,count)
  heading.append(label,reset)
  edit.append(heading,input,counter)
  const tokens=node('div','','copy-tokens')
  for(const name of item.variables){
   const token=button('{'+name+'}',()=>{
    if(name==='提及'&&input.value.includes('{提及}')){
     const start=input.value.indexOf('{提及}');input.focus();input.setSelectionRange(start,start+4)
     return
    }
    input.setRangeText('{'+name+'}',input.selectionStart,input.selectionEnd,'end')
    input.focus();sync()
   })
   token.title='插入'+name;tokens.append(token)
  }
  edit.append(node('div','点击插入变量','copy-token-title'),tokens)
  if(hasActions(selected)){
   const link=button('编辑通用回复提示',()=>pick('actions'),'link copy-actions-link')
   link.append(icon('right'));edit.append(link)
  }
  const audience=node('div','','copy-audience')
  const previewTitle=node('div','','copy-row')
  previewTitle.append(node('strong','QQ 消息预览'))
  const modes=node('select');modes.setAttribute('aria-label','预览接收位置')
  for(const [key,name] of [['current','本群'],['custom','审核群'],['private','管理员私聊']])modes.add(new Option(name,key))
  const friend=selected==='friend'
  modes.value=friend?'private':target;modes.disabled=friend
  modes.onchange=()=>{target=modes.value;preview()}
  previewTitle.append(modes)
  const stage=node('div','','copy-chat')
  const example=node('select','','copy-example')
  if(selected==='join_result'){
   example.setAttribute('aria-label','预览入群判定')
   for(const [key,title] of [['fixed','硬规则 · 通过回答'],['template','硬规则 · 模板拒绝'],['assistant','群助手 · 通过'],['denied','群助手 · 拒绝'],['human','人工复核 · 通过'],['default','默认处理 · 拒绝']])example.add(new Option(title,key))
   example.onchange=()=>preview()
   display.append(previewTitle,example)
  }else display.append(previewTitle)
  const brand=node('img');brand.src='./logo.png';brand.alt=''
  const bot=node('div','','copy-bot')
  bot.append(brand,node('b','小七'),node('span','机器人'))
  const bubble=node('div','','copy-bubble');bubble.id='copyBubble'
  bubble.setAttribute('aria-live','polite')
  stage.append(bot,bubble)
  const debugLabel=node('label','','copy-debug'),toggle=node('input');toggle.type='checkbox';toggle.checked=debug
  toggle.onchange=()=>{debug=toggle.checked;preview()}
  debugLabel.append(toggle,node('span','预览调试标记'));debugLabel.hidden=friend
  const numberLabel=node('label','','copy-debug'),numberOnly=node('input')
  numberOnly.type='checkbox';numberOnly.checked=numbered
  numberOnly.onchange=()=>{numbered=numberOnly.checked;preview()}
  numberLabel.append(numberOnly,node('span','仅支持编号'));numberLabel.hidden=!(hasActions(selected)||selected==='actions'||selected==='reminder')
  audience.append(debugLabel,numberLabel,node('span','示例数据，不会发送'))
  const fallback=node('p','当前环境无法绘制卡片，已显示备用文字。请检查 Pillow 和中文字体。','copy-hint')
  fallback.hidden=true
  display.append(stage,fallback,audience)
  const tools=node('div','','copy-tools'),status=node('span','','copy-status')
  const discard=button('撤销本项',()=>{drafts.delete(selected);paint()})
  const save=button('保存全局文案',commit,'primary');save.id='saveReviewTexts'
  tools.append(status,discard,save)
  const diff=node('div','','copy-conflict')
  if(conflict(selected)){
   const latest=(isMessage?layoutNames[item.layout]+'\n':'')+item.text
   diff.append(node('strong','其他页面已更新此文案，请核对最新内容。'),node('pre',latest),
    button('使用最新文案',()=>{drafts.delete(selected);paint()}),
     button('保留我的修改',()=>{drafts.set(selected,{...drafts.get(selected),rev:item.rev});paint()}))
  }
  diff.hidden=!conflict(selected)
  wrap.append(edit,display);box.append(top,diff,wrap,tools)
  root.replaceChildren(select,menu,box)
  function replace(text){input.value=text;sync();input.focus()}
  input.oninput=()=>sync(150)
  function sync(delay=0){
   const draft={text:input.value,rev:drafts.get(selected)?.rev??item.rev}
   if(isMessage){
    draft.layout=mode
    for(const b of switches.children)b.setAttribute('aria-pressed',String(b.dataset.mode===mode))
    label.textContent=mode==='card'?'备用文字':'通知正文'
    help.textContent='发到本群时引用原发言。'+(mode==='card'?'卡片展示摘要、原因和处理方式，无法生成时改发备用文字。':'直接发送文字，审核编号可复制。')
   }
   if(matches(item,draft))drafts.delete(selected)
   else drafts.set(selected,draft)
   diff.hidden=!conflict(selected)
   mark()
   for(const [id,{b,opt}] of entries){
    const state=conflict(id)?'冲突':drafts.has(id)?'未保存':!standard(items.get(id))?'已修改':''
    b.dataset.state=state
    b.title=items.get(id).title+(state?' · '+state:'')
    opt.text=b.title
   }
   badge.textContent=drafts.has(selected)?'未保存':standard(item)?'默认':'已自定义'
   badge.className='pill '+(drafts.has(selected)?'amber':standard(item)?'gray':'green')
   reset.disabled=input.value===item.default&&mode!=='text'
   discard.disabled=!drafts.has(selected)
   count.textContent=Array.from(input.value).length+' / '+limit
   status.textContent=dirty()?drafts.size+' 项待保存，应用于所有群':'全局生效 · 所有机器人共用'
   invalid.hidden=true;input.removeAttribute('aria-invalid')
   preview(delay)
  }
  function preview(delay=0){
   const ticket=++previewId
   clearTimeout(timer)
   save.disabled=true
   bubble.setAttribute('aria-busy','true')
   timer=setTimeout(async()=>{
    const related=selected==='actions'
    try{
     const data=await request('review_template_preview',{
      kind:selected,text:input.value,actions:related?input.value:value('actions'),
       ...(selected==='join_result'?{example:example.value}:{}),
       ...(related||isMessage?{layout:layout(),message:value('message')}:{}),
      target:modes.value,debug:!friend&&debug,numbered:!numberLabel.hidden&&numbered
     })
     if(ticket!==previewId||!active())return
     if(data.error)throw Error(data.error)
     invalid.hidden=true;input.removeAttribute('aria-invalid')
      fallback.hidden=!data.fallback
      bubble.classList.toggle('has-card',data.parts.some(p=>p.image))
      bubble.replaceChildren(...data.parts.map(p=>{
       if(!p.image)return node('span',p.text,p.mention?'copy-mention':'')
       const img=node('img','','copy-card')
       img.alt=p.text;img.src='data:image/png;base64,'+p.image
       return img
      }))
     save.disabled=!dirty()
    }catch(e){
     if(ticket!==previewId||!active())return
     invalid.hidden=false;invalid.textContent=e.message||'预览失败，请重新尝试'
      fallback.hidden=true;bubble.classList.remove('has-card')
     input.setAttribute('aria-invalid','true')
     bubble.replaceChildren(node('span','请先检查文案内容。','copy-hint'))
    }finally{if(ticket===previewId)bubble.removeAttribute('aria-busy')}
   },delay)
  }
  async function commit(){
   if(!dirty()||busy())return
   const blocked=[...drafts.keys()].find(conflict)
   if(blocked){pick(blocked);note('请先核对发生冲突的文案。');return}
   const names=[...drafts.keys()].map(k=>items.get(k).title)
   const confirmed=await confirm('保存全局审核文案',['本次修改「'+names.join('」「')+'」。','保存后，所有机器人的新通知将使用更新后的文案。不会修改各群规则或发送消息。'],'确认保存')
   if(!confirmed||!active()||busy())return
   lock(true);root.inert=true
   try{
    const data=await request('review_templates_save',{changes:Object.fromEntries(drafts)})
    if(data.error){
     if(data.latest)adopt(data.latest)
     if(items.has(data.kind))selected=data.kind
     paint();note(data.error);return
    }
    drafts.clear();adopt(data);paint()
    note('全局审核文案已保存，下一条通知生效。')
   }finally{root.inert=false;lock(false)}
  }
  sync()
 }
 return {draw,leave,dirty}
}
