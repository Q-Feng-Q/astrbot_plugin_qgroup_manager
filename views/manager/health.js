// 按已管理群检查入口。界面切换群或关闭弹窗后，旧请求不得覆盖新结果。
const connections={
 connected:['已发现','ok'], offline:['未发现','bad'], missing:['未找到本群','bad'],
 unavailable:['查询失败','warn'], ambiguous:['多个连接','warn'], changed:['连接已变化','warn']
}
const roles={owner:['群主','ok'],admin:['管理员','ok'],member:['普通成员','warn']}
const access={allowed:['已允许','ok'],disabled:['已禁用','bad'],excluded:['未启用','bad'],per_sender:['按成员','warn']}
const whitelist={off:['未限制','ok'],included:['已包含','ok'],restricted:['未包含','bad'],admin_only:['仅管理豁免','warn'],per_sender:['按成员','warn']}
const unknown=['待核实','unknown']

function explain(info){
 const lines=[]
 const connectionIssues={
  offline:'未发现这个 QQ 的在线连接。请检查 AstrBot 平台适配器和 NapCat 连接。',
  missing:'机器人已连接，但群列表中没有本群。请确认机器人仍在群内。',
  unavailable:'未能读取机器人群列表，请检查连接后重新检查。',
  ambiguous:'有多个适配器连接了同一机器人和群，无法确定实际使用的配置。',
  changed:'查询期间连接已变化，请重新检查。'
 }
 if(info.connection!=='connected')return [connectionIssues[info.connection]||'暂时无法核实连接，请稍后重试。']
 if(info.isolated)lines.push('已开启独立会话，AstrBot 会按发送人重新匹配配置。请核对具体成员会话的插件范围和白名单。')
 else{
  if(info.plugin==='disabled')lines.push('AstrBot 已在该群的生效配置中禁用本插件，请检查「禁用插件」。')
  if(info.plugin==='excluded')lines.push('该群使用的 AstrBot 配置未选择「Q群管理工具」，请在对应配置的插件列表中启用。')
  if(info.whitelist==='restricted'||info.whitelist==='admin_only'){
   lines.push('AstrBot 白名单未包含本群，普通成员的消息可能被拦截。'+(info.whitelist==='admin_only'?'AstrBot 管理员可豁免。':'')+'请核对「访问控制」中的群号。')
  }
  if(info.plugin==='unknown'||info.whitelist==='unknown')lines.push('无法读取群的生效配置，请在 AstrBot 核对本机器人使用的插件列表和白名单。')
 }
 if(info.role==='member')lines.push('机器人是普通成员。可以统计发言，但无法执行管理员专属的禁言、撤回或入群审批。')
 else if(!roles[info.role])lines.push('暂未核实群内身份。请检查协议端的群成员查询权限。')
 return lines
}

export function createHealth({node,icon,button,post,dialog,onRole,readSaved,adoptSaved}){
 const box=node('div','','health-box'),head=node('div','','health-head')
 const grid=node('div','','health-grid'),advice=node('div','','health-advice')
 const usage=node('div','','health-usage')
 const reload=button('重新检查',()=>run(active,true),'link')
 const heading=node('b','消息接收与权限')
 heading.prepend(icon('shield'));reload.prepend(icon('refresh'))
 head.append(heading,reload);box.append(head,grid,advice,usage)
 advice.setAttribute('aria-live','polite')
 let active,revision=0
 function display(info){
  const fields=[
   ['机器人连接',connections[info?.connection]],['群内身份',roles[info?.role]],
   ['插件范围',access[info?.plugin]],['访问白名单',whitelist[info?.whitelist]]
  ]
  grid.replaceChildren()
  for(const [name,field] of fields){
   const [value,tone]=field||(info?unknown:['检查中','unknown'])
   const cell=node('div','','health-cell '+tone)
   cell.append(node('span',name),node('b',value));grid.append(cell)
  }
  const issues=info?.error?[info.error]:info?explain(info):[]
  advice.replaceChildren(...issues.map(msg=>node('p',msg)))
  const calls=info?.model_calls
  const parts=calls?['今日规则模型请求 '+calls.total+' 次（含试跑）']:[]
  if(calls?.failed)parts.push('调用失败 '+calls.failed+' 次')
  if(calls?.invalid)parts.push('结果无效 '+calls.invalid+' 次')
  if(calls?.stale)parts.push('设置变更后已忽略 '+calls.stale+' 次')
  if(calls?.pending)parts.push('等待返回 '+calls.pending+' 次')
  usage.classList.toggle('attention',!!(calls?.failed||calls?.invalid))
  usage.textContent=parts.join(' · ')
 }
 async function run(scope,force=false){
  active=scope
  const id=++revision
  reload.disabled=true;box.setAttribute('aria-busy','true')
  display(null)
  const current=()=>id===revision&&dialog.open&&box.isConnected
  try{
   const [info,saved]=await Promise.all([
    post({action:'group_health',scope,force}),force?readSaved():null
   ])
   if(!current())return
   if(!info||(!info.connection&&!info.error))throw Error()
   if(saved)adoptSaved(saved,scope)
   display(info)
   if(!info.error)onRole(scope,roles[info.role]?info.role:'unknown')
  }catch{
   if(current())display({error:'暂时无法完成检查。请确认插件已更新且正在加载，再点「重新检查」。'})
  }finally{
   if(id===revision){reload.disabled=false;box.setAttribute('aria-busy','false')}
  }
 }
 return {box,run}
}
