// 运行设置单独提交，只发送用户本次改过的字段，保留所有群的规则草稿。
const modes={
 stop:['全局急停','暂停处理群消息','pause','red'],
 simulate:['模拟运行','记录判断，不做处罚','test','amber'],
 live:['正式运行','按授权执行群规','play','green']
}
const permissions={
 auto:['自动操作','入群处理、自动处罚、审核通知和榜单推送仍按各自开关执行。'],
 semantic:['模型判断','仅在硬规则未判定、场景允许且额度充足时发送脱敏片段。'],
 messages:['撤回与精华','允许管理引用的消息。违规撤回还需授权自动操作并开启本群「撤回违规消息」。']
}
const names={mode:'运行模式',provider:'文本模型',commands:'群管理指令',limit:'每群每日模型上限',triggers:'消息预筛词'}
const preset=['兼职','返利','刷单','扫码','私聊','低价代充','引流','加群','推广','优惠券']
const riskTerms=['赌博','网赌','博彩','下注','带单','翻本','跑分日结','洗钱','代收款','租卡','实名号','灰产','偏门','赚快钱','躺赚','日入','垫资','追损','荐股','套现','开盒','违禁品','假证','加我','看主页','私信']
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const termsOf=text=>[...new Set(text.split(/\n/).map(x=>x.trim()).filter(Boolean))]
const riskyCommands=[
 ['移出成员',[
  ['risk_kick','踢人','允许重新申请加入。开启后，本群内的 AstrBot 管理员也可移出普通成员。'],
  ['risk_blacklist','拉黑','移出群聊并请求 QQ 拒绝再次入群。'],
  ['risk_cleanup','清理不活跃成员','至少 30 天未活跃，每次最多 3 人。']
 ]],
 ['群内管理',[
  ['whole_ban','全群禁言与解除','允许管理员开启和解除全群禁言。'],
  ['risk_recall','批量撤回','从最近 50 条中撤回指定成员最多 5 条消息。'],
  ['risk_promote','设管理员','任命 QQ 群管理员，要求机器人是群主。'],
  ['risk_demote','取消管理员','撤销 QQ 群管理员，要求机器人是群主。'],
  ['risk_title','设置头衔','机器人必须是群主，仍按头衔内容规则检查。'],
  ['risk_ask_title','成员申请头衔','成员可提出申请，仍由管理员审核。']
 ]],
 ['资料与公告',[
  ['risk_rename','改群名'],['risk_notice','发公告'],['risk_everyone','提醒全体'],
  ['risk_portrait','改群头像'],['risk_photo_notice','发图片公告'],
  ['risk_upload','上传群文件'],['risk_remove_file','删除群文件']
 ]]
]

export function createRuntime({$,node,icon,button,dialog,showDialog,decisionDialog,toggleInput,note,
 post,busy,lock,current,keys,group,adopt}){
 function selected(){
  const active=current()
  return active!=='*'?active:keys().length===1?keys()[0]:'*'
 }
 function paint(state){
  const mode=state.stop?'stop':state.simulate?'simulate':'live'
  const [name,,,tone]=modes[mode],entry=$('mode')
  entry.className=tone;entry.disabled=false
  entry.replaceChildren(node('span',name,'runtime-now'),icon('settings'),node('b','运行设置'))
  entry.title='运行设置 · '+name
  entry.setAttribute('aria-label','运行设置，当前'+name)
  entry.onclick=()=>open(selected())
 }
 function banner(state){
  const wrap=node('div','','runtime-banner '+(state.stop?'red':'amber'))
  const copy=node('div')
  copy.append(node('b',state.stop?'全局急停中':'当前为模拟运行'),
   node('small',state.stop?'群指令、自动审核与发言统计已暂停。可先检查授权，再恢复运行。':'不会自动处罚或审批入群。已授权的模型判断仍可能计费。'))
  wrap.append(icon(state.stop?'pause':'test'),copy,button(state.stop?'解除急停':'运行设置',()=>open(selected())))
  return wrap
 }
 async function open(scope=selected(),focus=''){
  if(busy()||dialog.open)return
  lock(true)
  try{
   const data=await post({action:'runtime_options',scope})
   if(data.error)throw Error(data.error)
   if(data.scope!==scope||!data.values)throw Error('运行设置不可用，请更新插件后重新打开面板')
   if(focus==='risk'&&scope!=='*')drawRisk(data)
   else draw(data,focus)
  }catch(e){note(e.message||'运行设置加载失败，请刷新面板')}
  finally{lock(false)}
 }
 function drawRisk({scope,values,revision,kick_status:quota,writable}){
  if(!quota)throw Error('请更新插件后重新打开高危指令授权')
  const body=node('div','','runtime-body risk-body'),fields=new Map(),counts=[]
  const target=(group(scope).name||'本群')+' · 群号 '+scope.split(':')[1]+' · 机器人 '+scope.split(':')[0]
  const summary=node('div','','risk-summary '+(quota.remaining?'amber':'green'))
  const statusLabel=node('b',quota.remaining?'踢人已暂停 · 还剩约 '+Math.ceil(quota.remaining/60)+' 分钟':
   '近 '+quota.window+' 分钟已用 '+quota.used+' / '+quota.limit+' 人')
  const policy=node('small','踢人、拉黑和清理共用限额。超额时拦截本次操作，暂停 '+quota.cooldown+' 分钟，并在本群 @群主。')
  const restore=node('small','仅群主可发送 ')
  restore.append(node('strong','@机器人 恢复踢人'),' 提前解除暂停。')
  summary.append(statusLabel,policy,restore)
  body.append(node('p',target,'risk-target'),summary)
  const info=!values.commands?'群管理指令已关闭。':values.mode==='live'?'':modes[values.mode][0]+'中。'
  body.append(node('p',info+'正式运行时，有权限的管理员可直接执行已开启的指令。踢人等指令可省略理由。','runtime-hint'))
  const actions=node('div','','dialog-actions runtime-actions'),error=node('div','','runtime-error')
  error.setAttribute('role','alert')
  const status=node('small'),submit=button('保存本群授权',save,'primary')
  for(const [name,items] of riskyCommands){
   const box=node('details','','risk-options'),heading=node('summary'),count=node('span')
   box.open=!counts.length
   heading.append(node('b',name),count);box.append(heading)
   for(const [key,label,desc] of items){
    const row=node('label','','runtime-permission'),copy=node('div')
    const control=toggleInput(label,values[key],update)
    control.id='runtime-'+key;control.disabled=!writable
    fields.set(key,{control,label})
    copy.append(node('b',label))
    if(desc)copy.append(node('small',desc))
    row.append(copy,control);box.append(row)
   }
   counts.push(()=>{count.textContent=items.filter(([key])=>fields.get(key).control.checked).length+' / '+items.length+' 已开启'})
   body.append(box)
  }
  function changes(){
   const patch={}
   for(const [key,{control}] of fields)if(control.checked!==values[key])patch[key]=control.checked
   return patch
  }
  function update(){
   for(const paint of counts)paint()
   const count=Object.keys(changes()).length
   status.textContent=!writable?'配置只读':count?'已更改 '+count+' 项':'仅本群生效'
   submit.disabled=!writable||!count
  }
  async function save(){
   if(busy()||submit.disabled)return
   const patch=changes(),lines=[target]
   for(const [key,on] of Object.entries(patch))lines.push((on?'开启':'关闭')+'「'+fields.get(key).label+'」')
   if(patch.risk_kick)lines.push('本群内的 AstrBot 管理员也可踢出普通成员，共用本群踢人限额。')
   if(Object.values(patch).includes(true))lines.push('授权后，有权限的管理员可直接执行相关指令。成员申请头衔仍需审核。')
   if(!await decisionDialog('确认本群授权',lines,'确认保存')||!body.isConnected)return
   lock(true);dialog.inert=true;error.textContent=''
   let result
   try{
    result=await post({action:'runtime_save',scope,revision,confirmed:true,patch})
    if(result.error||!result.state)throw Error(result.error||'请刷新面板核对授权')
   }catch(e){error.textContent=e.message||'授权保存失败，请刷新后重试';return}
   finally{dialog.inert=false;lock(false)}
   dialog.close();adopt(result.state);note(result.warning||'本群高危指令授权已保存')
  }
  actions.append(error,status,button('取消',()=>dialog.close()),submit)
  update();showDialog('高危指令授权',body,actions)
 }
 function draw(data,focus){
  const {scope,values:base}=data,local=scope!=='*'
  const body=node('div','','runtime-body'),actions=node('div','','dialog-actions runtime-actions')
  const error=node('div','','runtime-error');error.setAttribute('role','alert')
  const status=node('small'),fields={},modeInputs={}
  const target=local?(group(scope).name||'')+'  群号 '+scope.split(':')[1]+' · 机器人 '+scope.split(':')[0]:''
  function heading(title,symbol){
   const h=node('div','','runtime-heading')
   h.append(icon(symbol),node('h3',title))
   return h
  }
  function switchFor(key,label){
   const field=toggleInput(label,base[key],update)
   field.id='runtime-'+key;fields[key]=field
   return field
  }
  const global=heading('全局运行模式','settings')
  global.append(node('small','已管理 '+data.groups+' 个群'))
  const commands=node('label','','runtime-command')
  commands.append('群管理指令',switchFor('commands',names.commands));global.append(commands)
  const choices=node('div','','runtime-modes')
  choices.setAttribute('role','radiogroup');choices.setAttribute('aria-label','全局运行模式')
  for(const [key,[title,desc,symbol,tone]] of Object.entries(modes)){
   const option=node('label','',tone),input=node('input'),name=node('b')
   input.type='radio';input.name='runtime-mode';input.value=key;input.checked=base.mode===key
   input.id='runtime-'+key;input.onchange=update;input.setAttribute('aria-label',title)
   modeInputs[key]=input
   name.append(icon(symbol),title)
   option.append(input,name,node('small',desc));choices.append(option)
  }
  const modeHint=node('p','','runtime-hint')
  body.append(global,choices,modeHint)

  const model=heading('默认文本模型','spark')
  const reload=button('刷新列表',refreshModels,'link')
  reload.id='runtime-reload';reload.prepend(icon('refresh'));model.append(reload)
  const inputs=node('div','','runtime-inputs'),provider=node('select'),limit=node('input')
  provider.id='runtime-provider';provider.setAttribute('aria-label','默认文本模型');provider.onchange=update
  const custom=node('select'),customHint=node('small','','runtime-model-status')
  custom.id='runtime-group-provider';custom.setAttribute('aria-label','本群规则模型');custom.onchange=update
  limit.id='runtime-limit';limit.type='number';limit.min=0;limit.max=100000;limit.value=base.limit
  limit.setAttribute('aria-label',names.limit);limit.oninput=update
  const cap=node('label','','runtime-limit')
  cap.append('每群每天',limit,'次')
  inputs.append(provider,cap)
  const modelHint=node('p','','runtime-hint')
  function populate(select,original,selection){
   select.replaceChildren(new Option(select===custom?'跟随默认模型':'不设置默认模型',''))
   if(original&&!data.models.some(m=>m.value===original)){
    const stale=new Option('原模型未加载，保留当前设置',original)
    stale.disabled=true;select.add(stale)
   }
   for(const m of data.models)select.add(new Option(m.label,m.value))
   select.value=selection
   if(select.selectedIndex<0)select.value=original
  }
  populate(provider,base.provider,base.provider)
  if(local)populate(custom,base.group_provider,base.group_provider)
  async function refreshModels(){
   if(busy())return
   reload.disabled=true;lock(true);error.textContent=''
   try{
    const next=await post({action:'runtime_options',scope})
    if(!body.isConnected)return
    if(next.error)throw Error(next.error)
    if(next.revision!==data.revision)throw Error('运行设置已变化，请重新打开窗口核对')
    const selection=provider.value,groupSelection=custom.value
    data.models=next.models;data.catalog_available=next.catalog_available
    const reloadSelect=(control,key,chosen)=>{
     const untouched=chosen===base[key]
     base[key]=next.values[key]
     populate(control,base[key],untouched?base[key]:chosen)
     return !untouched&&chosen!==control.value
    }
    const lostDefault=reloadSelect(provider,'provider',selection)
    const lostCustom=local&&reloadSelect(custom,'group_provider',groupSelection)
    update()
    if(lostDefault||lostCustom)error.textContent='所选模型已下线，请重新选择。'
   }catch(e){error.textContent=e.message||'模型列表刷新失败'}
   finally{reload.disabled=false;lock(false)}
  }
  const screening=node('details','','runtime-terms'),summary=node('summary')
  const terms=node('textarea');terms.id='runtime-triggers';terms.rows=4;terms.value=base.triggers.join('\n')
  terms.setAttribute('aria-label',names.triggers);terms.placeholder='每行一个词，例如 兼职';terms.oninput=update
  const termTitle=node('b','群消息预筛词'),termCount=node('span')
  summary.append(termTitle,termCount)
  const addTerms=(title,items)=>button(title,()=>{
   terms.value=[...new Set([...termsOf(terms.value),...items])].join('\n');update();terms.focus()
  },'link')
  const add=addTerms('添加常用词',preset),risk=addTerms('添加反引流词',riskTerms)
  add.id='runtime-preset'
  const details=node('div','','runtime-term-tools')
  details.append(node('small','全局生效。硬规则未判定时，这些词决定哪些消息可能交给模型。已开启「检查全部文本」的群例外。'),add,risk)
  terms.disabled=add.disabled=risk.disabled=data.hidden_terms
  screening.append(summary,details,terms)
  if(data.hidden_terms)screening.append(node('small','部分预筛词已隐藏，请在 AstrBot 插件配置中编辑。'))
  body.append(model,inputs,modelHint,screening)
  if(local){
   const h=heading('本群授权','shield')
   const identity=node('small',target.trim(),'runtime-target');h.append(identity)
   body.append(h)
   for(const [key,[name,desc]] of Object.entries(permissions)){
    const row=node('label','','runtime-permission'),copy=node('div')
    copy.append(node('b',name),node('small',desc))
    row.append(copy,switchFor(key,name));body.append(row)
     if(key==='semantic'){
      const line=node('div','','runtime-group-model')
      const label=node('label','本群规则模型');label.htmlFor=custom.id
      line.append(label,custom,customHint);body.append(line)
     }
   }
  }else{
   body.append(node('p',data.groups?'在左侧选中具体群聊后，可分别授权自动操作、模型判断和撤回与精华。':'请到「群聊管理」开启需要管理的群聊。','runtime-empty'))
  }
  function read(){
   const mode=Object.keys(modeInputs).find(k=>modeInputs[k].checked)
   const values={mode,provider:provider.value,limit:limit.valueAsNumber,triggers:termsOf(terms.value)}
   if(local)values.group_provider=custom.value
   for(const [key,control] of Object.entries(fields))values[key]=control.checked
   return values
  }
  function changed(values){
   return Object.fromEntries(Object.entries(values).filter(([key,v])=>!same(v,base[key])&&
    (key!=='triggers'||!same(v,termsOf(base.triggers.join('\n'))))))
  }
  const submit=button('保存运行设置',save,'primary');submit.id='runtime-save'
  function update(){
   const v=read(),patch=changed(v),count=Object.keys(patch).length
   modeHint.textContent={
    stop:'所有群暂停处理。保留已保存的规则和授权，可以随时恢复。',
    simulate:'解除急停，开启统计和规则判断。模型可能计费，自动处罚与入群审批暂停。',
    live:'解除急停，按各群已保存的权限和规则执行。单独设置的模拟限制仍然优先。'
   }[v.mode]
   let hint='供跟随默认的群、指令建议和好友申请使用。每日上限为 0 时暂停全部模型调用。'
   if(!data.catalog_available)hint='无法读取模型目录，请检查 AstrBot 版本或稍后刷新列表。'
   else if(!data.models.length)hint='暂无可选模型。请先到 AstrBot「模型提供商」启用文本模型，再刷新列表。'
   else if(v.provider&&!data.models.some(m=>m.value===v.provider))hint='原模型不可用，请切换到已加载的文本模型。'
   else if(!v.limit)hint='每日上限为 0，已暂停模型调用。'
   else if(!v.provider)hint=local?'未设默认模型。仍可在下方为单个群选择规则模型，硬规则不受影响。':'未设默认模型。可在具体群聊内单独选择规则模型，硬规则不受影响。'
   else if(v.mode==='stop')hint='可以在急停期间选择模型，恢复运行后才会调用。'
   modelHint.textContent=hint
   if(local){
    const current=v.group_provider||v.provider
    const available=data.models.some(m=>m.value===current)
    custom.options[0].text='跟随默认模型'+(v.provider?' · '+provider.selectedOptions[0].text:'（未设置）')
    customHint.classList.toggle('attention',!!current&&!available)
    customHint.textContent=!current?'尚未选择模型。也可以只给本群选一个。':
     !available?'指定模型不可用，请重新选择。不会自动换用其他模型。':
     !v.semantic?'本群还未授权模型判断，保存选项不会自动授权。':
     v.group_provider?'本群规则使用独立模型，不影响其他群。':'本群规则会跟随默认模型的变化。'
   }
   termCount.textContent=v.triggers.length?v.triggers.length+' 个':'未设置 · 点击添加常用词'
   status.textContent=!data.writable?'配置只读，请在 AstrBot 插件配置中修改':count?'已更改 '+count+' 项':'保存后立即生效'
   submit.disabled=!data.writable||!count
  }
  function confirmation(v,patch){
   const lines=[]
   if(Object.keys(patch).some(k=>k in names)){
    const scopeText='全局设置将影响所有已管理群聊（'+data.groups+' 个群）。'
    lines.push(scopeText)
   }
   if(patch.mode){
    lines.push('运行模式由「'+modes[base.mode][0]+'」切换为「'+modes[v.mode][0]+'」。')
    if(v.mode==='live'){
     const autoCount=data.counts.auto+Number(v.auto===true)-Number(base.auto===true)
     lines.push('保存后将有 '+autoCount+' 个群授权自动操作。正式运行后，已开启的入群处理、自动处罚和通知将按各群规则实际执行。')
    }
    if(v.mode==='simulate')lines.push('模拟运行仍可能调用模型并产生费用。')
   }
   if('commands' in patch)lines.push((v.commands?'开启':'关闭')+'所有群的群管理指令入口。')
   if('provider' in patch){
    const customCount=data.counts.custom+Number(!!v.group_provider)-Number(!!base.group_provider)
    const change=v.provider?'默认模型改为「'+provider.selectedOptions[0].text+'」。':'清空默认模型。'
    lines.push(change+(customCount?'保存后有 '+customCount+' 个群单独指定规则模型，不跟随默认模型。':'所有群的规则都跟随默认模型。'))
   }
   if('limit' in patch)lines.push('每群每日模型上限改为 '+v.limit+' 次。')
   if('triggers' in patch)lines.push('将群消息预筛词更新为 '+v.triggers.length+' 个。')
   const grants=Object.keys(permissions).filter(key=>key in patch)
   if(grants.length||'group_provider' in patch){
    lines.push('以下修改只影响 '+target.trim()+'。')
    if('group_provider' in patch)lines.push(v.group_provider?'本群规则指定使用「'+custom.selectedOptions[0].text+'」。':'本群规则恢复跟随默认模型。')
    for(const key of grants)lines.push((v[key]?'开启':'关闭')+'「'+permissions[key][0]+'」。'+(v[key]?permissions[key][1]:''))
   }
   if(local&&v.auto&&v.mode==='live'&&(patch.auto||patch.mode||patch.messages)){
    const cfg=group(scope).effective
    if(cfg.punish)lines.push('本群已保存自动处罚，命中规则可能触发禁言（基础时长 '+cfg.seconds+' 秒）'+(cfg.recall&&v.messages?'并尝试撤回消息。':'。'))
   }
   if(local&&v.semantic&&(v.group_provider||v.provider)&&v.mode!=='stop'&&(patch.provider||'group_provider' in patch||patch.semantic||patch.mode)){
    lines.push('本群规则判断可能发送脱敏片段并产生模型费用。')
    if(group(scope).effective.llm_all)lines.push('本群已开启「检查全部文本」，未命中硬规则的群消息可能进入模型判断。')
    else if(!v.triggers.length)lines.push('当前没有群消息预筛词。普通群消息不会进入模型判断，入群规则不受此限制。')
   }
   return lines
  }
  async function save(){
   if(busy()||submit.disabled)return
   const v=read(),patch=changed(v)
   error.textContent=''
   if('limit' in patch&&(!Number.isInteger(v.limit)||!limit.validity.valid)){
    error.textContent='每日模型上限请填写 0 至 100000 的整数。';limit.focus();return
   }
   if(!await decisionDialog('确认运行设置',confirmation(v,patch),'确认保存'))return
   if(!body.isConnected)return
   lock(true);dialog.inert=true;submit.textContent='正在保存…'
   let result
   try{
    result=await post({action:'runtime_save',scope,revision:data.revision,confirmed:true,patch})
    if(result.error)throw Error(result.error)
    if(!result.state)throw Error('请刷新面板核对保存结果')
   }catch(e){error.textContent=e.message||'保存失败，请刷新后重试';return}
   finally{lock(false);dialog.inert=false;submit.textContent='保存运行设置'}
   // 重新绘制群规则前必须先解除保存锁，以免留下禁用的草稿操作按钮。
   dialog.close();adopt(result.state)
   note(result.warning||'运行设置已保存 · '+modes[v.mode][0])
  }
  actions.append(error,status,button('取消',()=>dialog.close()),submit)
  update();showDialog('运行设置',body,actions)
  if(focus==='provider')(local?custom:provider).focus()
  if(focus==='triggers'){screening.open=true;terms.focus()}
  if(focus==='access'&&local)fields.auto.focus()
 }
 return {open,paint,banner}
}
