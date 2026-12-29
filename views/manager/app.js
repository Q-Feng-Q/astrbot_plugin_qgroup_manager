const labels={fixed_rules:'固定规则',fuse_limit:'每分钟处罚上限',fuse_minutes:'暂停分钟数',llm_all:'检查全部文本',llm_rules:'群消息 LLM 规则',join_llm_rules:'入群 LLM 规则',review_group:'审核群号',review_users:'审核 QQ',builtin:'内置广告词检查',recall:'处罚时尝试撤回原消息',escalate:'24 小时内重复违规加倍',join_level:'自动通过最低等级',join_attempts:'24 小时申请次数上限（0 关闭）',newcomer:'新人禁言秒数（0 关闭）',join_block:'拒绝入群 QQ（每行一个）',leave_review:'退群后再入需复核',votes:'投票门槛（0 关闭）',report_at:'榜单推送时间 HH:MM',period:'榜单周期（昨日、日周月年总）',stats:'发言统计',milestone:'每日里程碑间隔（0 关闭）',words:'违禁词（每行一个）',exempt:'免检 QQ（每行一个）',flood:'刷屏条数（0 关闭）',window:'统计窗口秒数',night:'宵禁 23:00-06:00',repeat:'一分钟内触发次数',seconds:'禁言秒数',punish:'启用自动处罚',join_mode:'入群审核',join_allow:'通过回答（完全一致）',join_deny:'拒绝词（包含）',welcome:'欢迎语（{qq} 为群员）',farewell:'退群提示'}
const $=id=>document.getElementById(id)
function node(tag,text='',cls=''){
 const e=document.createElement(tag);e.className=cls;e.textContent=text;return e
}
const paths={
 plus:'M12 5v14 M5 12h14',close:'M6 6l12 12M18 6 6 18',
 folder:'M3 6h7l2 3h9v11H3z',arrow:'M5 12h14m-6-6 6 6-6 6',
 rules:'M4 5h16v14H4z M8 9h8M8 13h5',
 link:'M13 6l2-2a5 5 0 0 1 7 7l-4 4a5 5 0 0 1-7 0M11 18l-2 2a5 5 0 0 1-7-7l4-4a5 5 0 0 1 7 0M8 16l8-8',
 check:'M5 12l5 5L20 7',
 dashboard:'M3 3v18h18 M7 16v-5 M12 16V5 M17 16V8',
 home:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
 settings:'M3 6h5m4 0h9M3 18h11m4 0h3M3 12h10m4 0h4M8 4h4v4H8zM13 10h4v4h-4zM14 16h4v4h-4z',
 review:'M8 5H5v16h14V5h-3M9 3h6v4H9zM8 14l3 3 5-6',
 audit:'M5 3h14v18H5z M9 8h6m-6 4h6m-6 4h3',
 test:'M9 3h6m-5 0v7L4 19q-1 2 2 2h12q3 0 2-2l-6-9V3M8 14h8',
 users:'M15 20v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M16 3a4 4 0 0 1 0 8m1 3q4 1 4 6',
 shield:'M12 2 3.5 5v6q0 7 8.5 11 8.5-4 8.5-11V5z M8 12l3 3 5-6',
 clock:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2',
 spark:'M10 4q0 8-8 8 8 0 8 9 0-9 8-9-8 0-8-8M19 2v6m-3-3h6',
 add:'M14 20v-2q0-4-5-4H7q-5 0-5 4v2M12 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M16 11h6m-3-3v6',
 chat:'M4 4h16q1 0 1 2v10q0 2-2 2H9l-6 4V6q0-2 1-2M8 9h8m-8 4h5',
 refresh:'M21 5v6h-6M3 19v-6h6M20 10A8.5 8.5 0 0 0 5 6M4 14a8.5 8.5 0 0 0 15 4',
 right:'M9 5l7 7-7 7',search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6'
}
function icon(name){
 const e=document.createElementNS('http://www.w3.org/2000/svg','svg')
 for(const [k,v] of Object.entries({viewBox:'0 0 24 24',fill:'none',stroke:'currentColor','stroke-width':1.8,'stroke-linecap':'round','stroke-linejoin':'round','aria-hidden':true}))e.setAttribute(k,v)
 const p=document.createElementNS(e.namespaceURI,'path');p.setAttribute('d',paths[name]);e.append(p);return e
}
function glyph(name,tone=''){const e=node('div','','icon '+tone);e.append(icon(name));return e}
let api,state,scope='*',draft={},page='home',section=0,dirty=false,timer,busy=false
function note(text){clearTimeout(timer);$('status').hidden=false;$('status').textContent=text;timer=setTimeout(()=>$('status').hidden=true,3600)}
const run=fn=>async()=>{try{await fn()}catch(e){note(e.message||'操作失败')}}
function button(text,fn,cls=''){const b=node('button',text,cls);b.type='button';b.onclick=run(fn);return b}
paths.directory=paths.users
paths.notices='M18 8a6 6 0 1 0-12 0c0 6-3 7-3 9h18c0-2-3-3-3-9M10 21h4'
const pages={home:'工作台',directory:'群聊管理',dashboard:'群聊统计',settings:'群设置',notices:'群内通知',test:'规则试跑',audit:'操作审计'}
const noticeKinds={
 welcome:['入群欢迎','成员实际加入后发送，审核详情仅供审核人员查看。','add'],
 farewell:['退群提示','离群后无法提及该成员，查不到昵称时使用 QQ 号。','users'],
 newcomer_notice:['新人禁言','新人禁言成功后发送。已开启欢迎语时合为一条。','clock'],
 warning_notice:['违规警告','未达到处罚次数时提醒，也可单独开启警告。仅记录模式不提醒。','chat'],
 penalty_notice:['处罚结果','仅在处罚成功后发送。用「处理结果」显示实际撤回和禁言情况。','shield']
}
for(const [key,[name]] of Object.entries(noticeKinds)){
 labels[key]=name+'文案';labels[key+'_enabled']=name+'开关'
}
Object.assign(labels,{notice_cooldown:'警告合并间隔',join_result_notice:'入群审核结果回执',group_rules:'公开群规'})
let noticeKind='welcome'
const scenes={message:'群消息',join:'入群申请',card:'群名片',title:'头衔',appeal:'申诉',command:'未知管理动词'}
const sceneKeys={}
for(const [key,title] of Object.entries(scenes)){
 sceneKeys[key]=[]
 for(const [suffix,caption] of Object.entries({model:'LLM 匹配',human:'QQ 人工复核',default:'默认方式'})){
  const id=key+'_'+suffix
  sceneKeys[key].push(id)
  labels[id]=title+' · '+caption
 }
 if(['card','title','appeal'].includes(key)){
  for(const [suffix,name] of Object.entries({enabled:'启用内容审核',allow:'允许内容（逐行精确匹配）',deny:'拒绝词（逐行包含匹配）',llm_rules:'LLM 规则'}))labels[key+'_'+suffix]=title+' · '+name
 }
}
Object.assign(labels,{duplicate_limit:'连续相同消息条数（0 关闭）',behavior_action:'行为命中后',failure_policy:'模型失败或返回无效',quota_policy:'额度耗尽或冷却中',sensitive_policy:'含敏感信息',delivery_policy:'QQ 投递失败',timeout_policy:'审核超时'})
const policies={human:'优先人工，无人则忽略',default:'使用场景默认值',ignore:'忽略'}
const logOptions={audit:'保留审计，不执行',ignore:'静默忽略'}
const choices={behavior_action:{enforce:'按处罚设置处理',observe:'仅记录',human:'转 QQ 人工复核'},failure_policy:policies,quota_policy:policies,sensitive_policy:policies,delivery_policy:logOptions,timeout_policy:logOptions}
Object.assign(labels,{
 points_enabled:'使用违规积分',points_hours:'积分有效期（小时）',points_content:'每次内容违规记分',points_behavior:'每次行为违规记分',
 points_mute:'禁言门槛（分）',points_review:'人工复核门槛（分）',
 review_reminder:'到期前提醒（分钟）',review_role_watch:'机器人权限异常提醒'
})
const sections=[
 ['规则模板','group_rules'],
 ['消息风控','builtin words exempt llm_all llm_rules','message'],
 ['固定规则',''],
 ['内容审核','','join'],
 ['行为检测','flood window duplicate_limit night behavior_action fuse_limit fuse_minutes punish recall escalate repeat seconds votes'],
 ['违规积分','points_enabled points_hours points_content points_behavior points_mute points_review'],
 ['操作授权','','command'],
 ['审核通知','review_group review_users review_reminder review_role_watch'],
 ['默认处理策略','failure_policy quota_policy sensitive_policy delivery_policy timeout_policy'],
 ['发言统计','stats period milestone report_at']
]
let contentScene='join'
const hints={fuse_limit:'同群一分钟内最多 1 至 3 次消息处罚。超出后暂停消息撤回和禁言，并通知审核会话。',fuse_minutes:'1 至 60 分钟，到期自动恢复。',card_default:'放行只允许本次名片修改，仍须通过权限校验。',title_default:'放行只通过内容检查，不代替高风险审批。',appeal_default:'放行表示受理后转交管理员，不自动解禁。',command_default:'放行仅提示标准命令，不直接执行。',message_default:'拒绝会按处罚设置处理。',join_default:'放行会尝试同意申请，请谨慎设置。',llm_all:'关闭时仅检查含预筛词的群消息。开启后检查所有未命中硬规则的文本，可能增加模型费用与审核通知。',llm_rules:'每行一条，最多 12 条。允许则放行，拒绝按消息防护设置处理。',join_llm_rules:'仅规则优先模式生效。允许仍需满足等级门槛，拒绝将直接拒绝申请。',review_group:'请输入一个独立的管理群号，机器人需要加入该群。',review_users:'每行一个 QQ 号，最多 20 人。仅向原群群主和管理员私发。',builtin:'识别常见的引流与刷单广告',words:'每行一个，命中任意一项触发',exempt:'每行一个 QQ 号，跳过消息检查',flood:'窗口内达到此数量判定刷屏，0 关闭',window:'刷屏计数的时间范围，单位秒',night:'北京时间，支持跨日。留空关闭',punish:'需同时开放本群自动操作权限',join_mode:'优先匹配拒绝词，再核对通过回答',report_at:'北京时间，留空不推送',recall:'需单独开放消息管理权限'}
const names={paused:'处罚暂停中',tripped:'已触发熔断',repeated:'重复发言',confirmed:'已确认',content:'内容规则',default:'默认方式',selected:'已选择',unmatched:'规则未匹配',allow:'放行',deny:'拒绝',dismissed:'判定正常',notify:'审核通知',review_group:'审核群',review_user:'审核私聊',unconfigured:'未配置接收人',fixed:'硬规则',llm:'模型判断',human:'人工审批',mute:'禁言',release:'解禁',join:'入群审核',member:'查询成员',card:'修改名片',lock:'全群禁言',unlock:'解除全群禁言',kick:'踢出成员',blacklist:'拉黑',promote:'设管理员',demote:'取消管理员',notice:'发公告',everyone:'提醒全体',title:'设置头衔',query:'信息查询',review:'人工复核',authorized:'权限通过',hierarchy:'权限不足',verb:'指令识别',message:'消息分析',join_review:'入群审核',simulation:'模拟运行',waiting:'待审批',success:'已完成',simulated:'模拟通过',pending:'执行中',unconfirmed:'待核实',failed:'失败',ignored:'已忽略',expired:'已过期',skipped:'已跳过',blocked:'已拦截',rejected:'已拒绝',suggested:'已建议',observed:'仅记录',word:'命中违禁词',flood:'触发刷屏限制',clear:'未命中',night:'宵禁时段',builtin:'命中广告词',manual:'转人工审核',pass:'通过',reject:'拒绝',exempt:'免检',ignore:'忽略',limited:'已限流',counting:'累计中',protected:'受保护',semantic:'语义判断',no_match:'未匹配',invalid:'参数无效',disabled:'未启用',emergency:'急停',ambiguous:'成员重名',rename:'修改群名',upload:'上传群文件',cleanup:'清理成员',recall:'批量撤回',like:'点赞',poke:'戳一戳',unknown:'待核实'}
Object.assign(names,{management:'群聊管理',enable:'开启管理',disable:'关闭管理'})
Object.assign(hints,{
 points_enabled:'开启后用积分决定是否处罚，替代一分钟内的触发次数。自动处罚、限流和熔断仍生效。',
 points_hours:'1 至 720 小时，仅累计有效期内未纠正的违规。',
 points_content:'适用于违禁词、违规内容和人工确认的内容。每次 1 至 100 分。',
 points_behavior:'适用于刷屏、重复和宵禁。仅记录的行为不记分。',
 points_mute:'达到此分数且已开启自动处罚时，按「行为检测」中的设置执行。',
 points_review:'必须高于禁言门槛。达到后先交 QQ 确认，无人接收则暂停本次记分和处罚。',
 review_reminder:'填 0 关闭。填 1 至 14，只向原来收到任务的审核会话提醒一次。',
 review_role_watch:'定期核对机器人是否仍在群内并具有管理权限。异常只通知本群的审核会话。'
})
Object.assign(names,{correction:'纠正误判',warning:'记录违规',review:'待人工复核',held:'未配置复核，已暂缓',superseded:'已有新申请',stale:'审核条件已变化',reminder:'审核提醒',role_watch:'权限检查'})
names.warning_cooldown='提醒冷却中'
const tr=v=>Object.hasOwn(names,v)?names[v]:v
const keys=()=>Object.keys(state.groups).filter(k=>k!=='*')
const selected=()=>scope==='*'?keys():[scope]
const groupName=k=>k==='*'?'默认模板':state.groups[k].name||'群 '+k.split(':')[1]
function pair(a,b){const e=node('div');e.append(node('b',a),node('small',b));return e}
function group(k){
 const e=node('div','','pair'), [bot,gid]=k.split(':')
 e.append(node('div',Array.from(groupName(k))[0],'avatar '+['','purple','green','amber'][keys().indexOf(k)%4]),pair(groupName(k),gid));return e
}
let ruleQuery='',ruleScope='all',ruleStatus='all',trialId=0
function openSection(k,title){
 change(k,'settings')
 if(k===scope&&page==='settings'){section=sections.findIndex(s=>s[0]===title);render()}
}
function change(k,where=page){
 if(['dashboard','notices'].includes(where)&&k==='*')k=keys()[0]||'*'
 if(busy)return
 if(k!==scope){
  if(dirty&&!confirm('放弃当前范围的未保存修改？')){$('scope').value=scope;return}
  scope=k;draft={...state.groups[k].values};dirty=false
  if(where!=='settings'||page!=='settings')section=0
  ruleQuery='';ruleScope=ruleStatus='all';$('useModel').checked=false
 }
 page=where;render();window.scrollTo(0,0)
}
function nav(){
 $('tabs').replaceChildren()
 for(const [id,title] of Object.entries(pages)){
  const b=button(title,()=>change(scope,id),page===id?'active':'');b.prepend(icon(id))
  b.setAttribute('aria-label',title)
  if(page===id)b.setAttribute('aria-current','page')
  if(id===(page==='notices'?'notices':'settings')&&dirty)b.append(node('span','未保存','badge'))
  $('tabs').append(b)
 }
 list()
}
function list(){
 $('groups').replaceChildren()
 for(const k of keys()){
  if(!(groupName(k)+k).includes($('search').value.trim()))continue
  const b=button('',()=>change(k,page==='notices'?'notices':'settings'),k===scope?'active':'');b.append(group(k));$('groups').append(b)
 }
 if(!$('groups').children.length)$('groups').append(node('p',keys().length?'没有匹配的群':'尚未添加管理群','empty'))
}
function box(title,link,fn){
 const root=node('div','','box'),head=node('div','','boxhead')
 head.append(node('h2',title))
 if(link){const b=button(link,fn,'link');b.append(icon('right'));head.append(b)}
 root.append(head);return root
}
function table(root,heads,rows){
 if(!rows.length){root.append(node('p','暂无记录','empty'));return}
 const scroll=node('div','','scroll'),t=node('table'),head=t.insertRow()
 for(const name of heads)head.append(node('th',name))
 for(const row of rows){const tr=t.insertRow();for(const [index,v] of row.entries()){const td=tr.insertCell();td.dataset.label=heads[index];td.append(v??'—');if(String(v).length>28)td.className='wrap'}}
 scroll.append(t);root.append(scroll)
}
function rows(key){return selected().flatMap(k=>(state.groups[k][key]||[]).map(row=>[k,...row]))}
function result(v){return node('span',tr(v),'tag '+({success:'green',waiting:'amber',blocked:'red',failed:'red',observed:'gray',unconfirmed:'amber'}[v]||''))}
function local(utc){return new Date(utc.replace(' ','T')+'Z').toLocaleString('zh-CN',{hour12:false})}
function records(root,limit){
 root.classList.add('records')
 const data=rows('audit').sort((a,b)=>b[1].localeCompare(a[1])).slice(0,limit)
 table(root,['时间','群组','操作人','操作','目标','判定','结果'],data.map(([k,t,u,v,act,r,out])=>[local(t),groupName(k),u===-1?'面板':u||'系统',tr(act),v||'—',tr(r),result(out)]))
}
const roleNames={owner:'群主',admin:'管理员',member:'普通成员',unknown:'身份待核实'}
const perPage=8
let directory={entries:{},bots:{}},roles={},loadingRoles=new Set(),scanning=false,scanError='',offset=0,locate=''
const groupLabel=k=>directory.entries[k]||state.groups[k]?.name||'未命名群'
function accounts(){
 const select=$('account'),previous=select.value
 const bots=new Set([...Object.keys(directory.bots),...keys().map(k=>k.split(':')[0])])
 select.replaceChildren(new Option('全部机器人','all'))
 for(const bot of bots)select.add(new Option((directory.bots[bot]||'机器人')+' · '+bot,bot))
 if(bots.has(previous))select.value=previous
}
async function scan(force){
 if(!state||scanning||busy)return
 scanning=true;scanError=''
 const previous=state
 $('rescan').disabled=true
 $('rescan').textContent='发现中…'
 if(!$('directory').hidden)drawDirectory()
 try{
  const next=await api.apiPost('action',{action:'sync',scope:'*',force})
  directory=next.directory||{entries:{},bots:{}}
  roles={};loadingRoles=new Set()
  if(state===previous&&!dirty&&!busy){
   state=next
   if(!state.groups[scope])scope='*'
   draft={...state.groups[scope].values}
  }
 }catch{
  directory={entries:{},bots:{}};roles={};loadingRoles=new Set()
  scanError='无法获取群聊列表，请检查 QQ 连接后重新发现。'
 }finally{
  scanning=false
  $('rescan').disabled=false
  $('rescan').replaceChildren(icon('refresh'),'重新发现')
  if(page==='home'||page==='directory')render()
  else{
   list()
   if(page==='settings'&&$('routeChoices'))reviewChoices()
  }
 }
}
async function loadRoles(batch){
 const current=loadingRoles
 const wanted=batch.filter(k=>Object.hasOwn(directory.entries,k)&&!roles[k]&&!current.has(k))
 if(!wanted.length||scanning)return
 for(const k of wanted)current.add(k)
 let result={}
 try{result=await api.apiPost('action',{action:'roles',scope:'*',scopes:wanted})}catch{}
 if(current!==loadingRoles)return
 for(const k of wanted){
  current.delete(k)
  roles[k]=Object.hasOwn(roleNames,result?.[k])?result[k]:'unknown'
 }
 if(!$('directory').hidden)drawDirectory()
 else if(page==='home')home()
}
function drawDirectory(){
 accounts()
 const rows=$('discovered'),entries=Object.keys(directory.entries),managed=new Set(keys())
 const all=[...new Set([...managed,...entries])]
 const owner=new Map()
 for(const k of managed){
  const [bot,gid]=k.split(':')
  owner.set(gid,owner.has(gid)?'conflict':bot)
 }
 const groupCount=new Set(entries.map(k=>k.split(':')[1])).size
 $('scanCount').textContent=scanning?'正在查询机器人加入的群聊…':
  Object.keys(directory.bots).length+' 个机器人 · 发现 '+groupCount+' 个群 · 已配置 '+owner.size+' 个群'
 const warning=scanError||(state.checks?.invalid?.length?'管理范围存在无效配置，请在工作台查看错误行。修复后可开启管理。':'')||
  (directory.failed?directory.failed+' 个连接查询失败，请检查机器人在线状态后重新发现。':'')||
  (managed.size&&[...managed].some(k=>!Object.hasOwn(directory.entries,k))&&!scanning?'部分已配置的群本次未发现，可能是机器人离线或已退群。仍可关闭管理。':'')
 $('scanInfo').hidden=!warning;$('scanInfo').textContent=warning
 const query=$('groupQuery').value.trim().toLowerCase(),botFilter=$('account').value,filter=$('managed').value
 const matched=all.filter(k=>{
  const [bot,gid]=k.split(':')
  return (botFilter==='all'||bot===botFilter)&&(filter==='all'||(filter==='on'?managed.has(k):!owner.has(gid)))&&
   [k,groupLabel(k),directory.bots[bot]||''].some(v=>v.toLowerCase().includes(query))
 })
 const sorted=matched.sort((a,b)=>{
  const [ba,ga]=a.split(':'),[bb,gb]=b.split(':')
  return Number(owner.has(gb))-Number(owner.has(ga))||Number(ga)-Number(gb)||Number(managed.has(b))-Number(managed.has(a))||Number(ba)-Number(bb)
 })
 if(locate)offset=Math.floor(Math.max(0,sorted.indexOf(locate))/perPage)*perPage
 offset=Math.min(offset,Math.max(0,Math.ceil(sorted.length/perPage)-1)*perPage)
 const pageKeys=sorted.slice(offset,offset+perPage)
 rows.replaceChildren()
 if(!pageKeys.length){
  const tip=all.length?'没有符合条件的群聊':scanning?'正在发现群聊…':Object.keys(directory.bots).length?'机器人还没有加入群聊':'暂未发现在线 QQ 机器人，请检查 AstrBot 的 aiocqhttp 连接。'
  const empty=node('div','','empty')
  empty.append(node('p',tip))
  if(all.length)empty.append(button('清除筛选',()=>{
   $('groupQuery').value='';$('account').value=$('managed').value='all';offset=0;drawDirectory()
  },'link'))
  rows.append(empty)
 }else{
  const title=node('div','','directory-grid directory-titles')
  for(const name of ['群聊','机器人','群内身份','管理状态','操作'])title.append(node('span',name))
  rows.append(title)
 }
 for(const k of pageKeys){
  const [bot,gid]=k.split(':'),on=managed.has(k),online=Object.hasOwn(directory.entries,k)
  const row=node('div','','directory-grid directory-row')
  const name=groupLabel(k),account=directory.bots[bot]||'机器人'
  const info=node('div','','pair')
  info.append(node('div',Array.from(name)[0],'avatar '+['','purple','green','amber'][Number(gid)%4]),pair(name,gid))
  const robot=pair(account,bot);robot.className='directory-bot'
  const role=roles[k],known=role&&role!=='unknown'
  const identity=node('div','','directory-role')
  identity.append(node('span',!online?'未发现':roleNames[role]||'查询中…','tag '+({admin:'green',owner:'purple',member:'gray'}[role]||'amber')))
  if(online&&role==='unknown')identity.append(button('重试',()=>{delete roles[k];drawDirectory()},'link'))
  const other=owner.get(gid),policy=state.groups[k]?.checks?.policy
  let text='未开启',tone='gray'
  if(other==='conflict'){text='账号冲突';tone='red'}
  else if(on){
   text=policy==='invalid'?'配置无效':state.stop?'已配置 · 急停':state.simulate?'已开启 · 模拟':'已开启'
   tone=policy==='invalid'?'red':state.stop||state.simulate?'amber':'green'
  }else if(other)text='由 '+other+' 管理'
  const status=node('div','','directory-state')
  status.append(node('span',text,'pill '+tone))
  const actions=node('div','','actions')
  if(on)actions.append(button('设置',()=>change(k,'settings'),'link'),button('通知',()=>change(k,'notices'),'link'))
  if(on||!other){
   const toggle=button(on?'关闭管理':'开启管理',()=>showManagement(k,!on),on?'close-group':'primary')
   toggle.disabled=busy||(!on&&(!known||scanning||!online||!!state.checks?.invalid?.length))
   actions.append(toggle)
  }else actions.append(button('查看管理账号',()=>{
   $('groupQuery').value=gid;$('account').value='all';$('managed').value='on';offset=0;drawDirectory()
  },'link'))
  row.append(info,robot,identity,status,actions);rows.append(row)
  if(k===locate){
   row.classList.add('located')
   row.scrollIntoView({block:'nearest'})
  }
 }
 locate=''
 const pager=$('pagination');pager.hidden=sorted.length<=perPage
 const prev=button('上一页',()=>{offset-=perPage;drawDirectory()}),next=button('下一页',()=>{offset+=perPage;drawDirectory()})
 prev.disabled=!offset;next.disabled=offset+perPage>=sorted.length
 pager.replaceChildren(node('span','第 '+(offset/perPage+1)+' / '+Math.ceil(sorted.length/perPage)+' 页 · 共 '+sorted.length+' 项'),prev,next)
 loadRoles(pageKeys)
}
$('groupQuery').oninput=$('account').onchange=$('managed').onchange=()=>{offset=0;drawDirectory()}
function showManagement(k,enable){
 if(busy||dirty)return note('请先保存或撤销群设置中的修改')
 const [bot,gid]=k.split(':'),role=roles[k]
 const body=node('div','','management-body'),actions=node('div','','dialog-actions')
 const title=enable?'开启管理':'关闭管理'
 body.append(pair(groupLabel(k)+' · '+gid,'机器人 '+bot+' · '+(roleNames[role]||'身份待核实')))
 if(enable){
  if(role==='member')body.append(node('p','机器人是普通成员，可使用发言统计等功能。禁言、踢人等操作需要先在 QQ 群内授予管理权限。','check-warning'))
  body.append(node('p',state.stop?'当前处于全局急停。开启后可先配置规则，解除急停后才会执行。':state.simulate?'当前为全局模拟，开启后可演练指令。':'当前允许实际执行。开启后本群已保存的规则和已有授权会生效。'))
  body.append(node('p','请确认该机器人已加载本插件。此开关不会额外授权自动处罚或模型调用。'))
 }else{
  body.append(node('p','将停止该机器人在此群的管理和统计，未完成的审核将失效。已保存的群规则、授权配置和历史统计会保留。'))
  const others=keys().filter(other=>other!==k&&other.split(':')[1]===gid)
  if(others.length===1)body.append(node('p','解除账号冲突后，机器人 '+others[0].split(':')[0]+' 将按现有设置管理此群。','check-warning'))
 }
 const error=node('p','','check-warning');error.hidden=true;error.setAttribute('role','alert');body.append(error)
 const submit=button('确认'+title,async()=>{
  if(busy)return
  busy=true;dialog.inert=true;submit.textContent='正在保存…'
  try{
   const next=await api.apiPost('action',{action:'manage',scope:k,enabled:enable,role})
   if(next.error){
    error.textContent=next.error;error.hidden=false
    if(enable){delete roles[k];drawDirectory()}
    submit.disabled=true;return
   }
   state=next
   if(!state.groups[scope])scope='*'
   draft={...state.groups[scope].values}
   dialog.close()
   page='directory'
   if($('managed').value!=='all')$('managed').value='all'
   locate=k
   note(enable?'已开启管理 · 机器人 '+bot:'已关闭管理 · 群 '+gid)
  }catch{
   error.textContent='未能确认保存结果，请刷新查看当前状态。';error.hidden=false;submit.disabled=true
  }finally{
   busy=false;dialog.inert=false;submit.textContent='确认'+title;render()
  }
 },enable?'primary':'stop-group')
 actions.append(button('取消',()=>dialog.close()),submit)
 showDialog(title,body,actions)
}
function onboarding(root){
 const start=box('开始管理第一个群')
 const steps=node('ol','','setup-steps')
 for(const [title,tip,example] of [
  ['选择机器人','在上方找到目标群，核对机器人 QQ 和群内身份，同一群只选一个账号。','开启管理'],
  ['检查机器人范围','确认目标机器人的插件列表允许使用本插件。先保留全局模拟，再按需解除急停。','dry_run = true'],
  ['验证指令和规则','在 QQ 中实际选择机器人并发送状态指令，确认显示模拟。','@机器人 状态']
 ]){
  const step=node('li')
  step.append(node('b',title),node('p',tip),node('code',example));steps.append(step)
 }
 const actions=node('div','','setup-actions')
 actions.append(node('span','可先编辑默认模板并试跑，无需连接 QQ。'),button('查看规则模板',()=>openSection('*','规则模板')),button('试跑规则',()=>change('*','test'),'primary'))
 start.append(steps,actions);root.append(start)
}
function issues(k){
 const g=state.groups[k], c=g.checks||{}, v=g.effective, notes=[]
 if(g.role_check&&!['owner','admin'].includes(g.role_check[0]))notes.push('最近一次巡检发现机器人的群管理权限需要核实。')
 if((v.review_reminder||v.review_role_watch||v.points_enabled)&&!c.auto)notes.push('本群未加入 auto_groups，积分和自动提醒暂不生效。')
 if((v.review_reminder||v.review_role_watch||v.points_enabled)&&!hasRoute(k))notes.push('请先配置接收临期提醒、权限告警或积分复核的审核会话。')
 if(v.points_enabled&&!v.message_human)notes.push('群消息人工复核已关闭，达到复核积分后将暂缓本次处理。')
 if(c.policy==='conflict')notes.push('同一群配置了多个主账号，请在群聊管理中只保留一个。')
 if(c.policy==='invalid')notes.push('管理配置无效，请检查 enabled_groups、max_seconds 和 overrides。')
 if(!c.auto&&(v.join_mode!=='off'||v.punish||Object.keys(noticeKinds).some(k=>noticeActive(v,k))||v.report_at))notes.push('已配置自动功能，但本群未加入 auto_groups。')
 if(!hasRoute(k)&&(v.join_result_notice||v.join_mode==='manual'||v.behavior_action==='human'||v.fixed_rules?.some(r=>r.enabled&&r.action==='human')))notes.push('请指定独立审核群或审核 QQ 接收审核消息。')
 return notes
}
function showChecks(initial){
 const body=node('div','','check-body'),actions=node('div','','dialog-actions')
 const select=picker('选择检查的群',Object.fromEntries(keys().map(k=>[k,groupName(k)+' · 机器人 '+k.split(':')[0]])),initial)
 const list=node('div','','check-list')
 function draw(){
  const k=select.value,g=state.groups[k],c=g.checks||{},v=g.effective,global=state.checks||{}
  list.replaceChildren()
  const add=(title,mode,detail,tone='gray',go)=>{
   const row=node('div','','check-row')
   row.append(pair(title,detail),node('span',mode,'pill '+tone))
  if(go){
   const edit=button('设置',()=>{dialog.close();if(go==='内容审核')contentScene='join';openSection(k,go)},'link')
   edit.setAttribute('aria-label','设置'+title);row.append(edit)
  }
   list.append(row)
  }
  const blocked=issues(k)
  if(v.review_role_watch){
   const [role,stamp]=g.role_check||[]
   const title=({offline:'连接不可用',missing:'未发现群聊'})[role]||roleNames[role]||'等待检查'
   add('群内权限巡检',title,stamp?'最近检查 · '+new Date(stamp*1000).toLocaleString('zh-CN'):'取得自动操作授权且处于实际执行模式时定期检查。',['owner','admin'].includes(role)?'green':'amber','审核通知')
  }
  for(const note of blocked)list.append(node('div',note,'check-warning'))
  const paused=c.policy!=='enabled'||state.stop
  add('管理指令',paused?'已暂停':!global.commands?'关闭':c.message_simulated?'禁言模拟':'已开放',
   state.stop?'全局急停中。需要演练时请保留模拟，先在插件配置解除急停。':
   paused?'请先修复管理范围或授权配置。':!global.commands?'commands_enabled 已关闭，统计与自动规则独立运行。':'实际执行仍需对应操作授权和 QQ 群权限。',paused?'red':!global.commands?'gray':c.message_simulated?'amber':'green')
  const total=v.fixed_rules.filter(r=>r.enabled).length
  add('固定规则',total+' 条启用','优先检查已有硬规则，再按列表顺序匹配首条启用的规则。',total?'green':'gray','固定规则')
  const model=!v.message_model?'本群关闭了消息模型判断。':!c.semantic?'本群未加入 semantic_groups。':!global.provider?'尚未设置 fallback_provider。':!global.budget?'每日模型额度已关闭。':!v.llm_rules.length?'尚未填写群消息 LLM 规则。':!global.triggers&&!v.llm_all?'请设置 semantic_triggers，或按需开启检查全部文本。':''
  add('群消息 LLM',model?'未启用':paused?'已暂停':'已配置',model||'每天最多 '+global.budget+' 次。模拟模式下也可能消耗额度。',model?'gray':paused?'amber':'green','消息风控')
  const pending=paused||!c.auto||c.join_simulated
  add('入群审核',v.join_mode==='off'?'关闭':pending?'不执行':v.join_mode==='rules'?'规则优先':'人工审核',
    v.join_mode==='off'?'申请保留在 QQ 处理。':!c.auto?'本群缺少自动操作授权。':pending?'当前不会自动通过、拒绝或投递入群申请。':'入群申请仍受本群等级和次数限制。',v.join_mode==='off'?'gray':pending?'amber':'green','内容审核')
  add('QQ 审核通知',hasRoute(k)?'已配置':'未配置',hasRoute(k)?(v.review_group?'1 个审核群，':'')+v.review_users.length+' 个私聊接收人。实际投递受场景授权和模拟开关限制。':'每个群单独设置接收人，审核只在 QQ 进行。',hasRoute(k)?'green':'gray','审核通知')
  add('发言统计',!v.stats?'关闭':paused?'已暂停':'开启','只统计启用期间收到的消息，不补录历史。',!v.stats?'gray':paused?'amber':'green','发言统计')
 }
 select.onchange=draw
 body.append(select,list)
 actions.append(node('small','仅检查已保存的配置，不调用模型或发送 QQ 消息。'),button('完成',()=>dialog.close(),'primary'))
 draw();showDialog('配置检查',body,actions)
}
function home(){
 const root=$('home');root.replaceChildren()
 const invalid=state.checks?.invalid||[]
 if(invalid.length){
  const warning=node('div','','check-warning')
  const rows=invalid[0]?'第 '+invalid.slice(0,6).join('、')+' 行'+(invalid.length>6?'等':''):'列表'
  warning.append(node('b','管理范围配置无效'),node('p','enabled_groups '+rows+'格式有误。每行应为 机器人QQ:群号，修复前群管理暂停。'))
  root.append(warning)
 }
 if(!keys().length){onboarding(root);return}
 const stats=node('div','','stats')
 const today=new Date(Date.now()+28800000).toISOString().slice(0,10)
 const models=rows('models').filter(r=>r[1]===today).reduce((sum,r)=>sum+r[3],0)
 for(const [title,n,img,tone,dest] of [
 ['管理群组',selected().length,'users','','settings'],['已配审核通知',selected().filter(k=>hasRoute(k)).length,'chat','amber','route'],
 ['今日规则命中',selected().reduce((sum,k)=>sum+(state.groups[k].today_rules??0),0),'shield','green','audit'],
 ['今日模型调用',models,'spark','purple','audit']]){
  const b=button('',()=>dest==='route'?openRoute(scope):change(scope,dest),'stat'),label=node('div');label.append(node('span',title),node('strong',n));b.append(glyph(img,tone),label);stats.append(b)
 }
 const split=node('div','','split'),groups=box('管理群组','默认模板',()=>openSection('*','消息风控')),quick=box('常用操作')
 const target=scope==='*'?keys()[0]:scope
 const needs=selected().filter(k=>issues(k).length)
 const inspect=button('配置检查',()=>showChecks(needs[0]||target),'check-btn')
 inspect.prepend(icon('review'))
 if(needs.length)inspect.append(node('span',needs.length,'badge'))
 const tools=node('div','','actions'),head=groups.querySelector('.boxhead')
 tools.append(button('发现群聊',()=>change(scope,'directory'),'primary'),inspect,head.lastElementChild);head.append(tools)
 const roster=node('div','','roster')
 for(const k of selected()){
  const g=state.groups[k],v=g.effective
  const entry=node('div','','roster-row')
  const info=button('',()=>openSection(k,'消息风控'),'group-info')
  const identity=group(k)
  identity.querySelector('small').textContent+='  ·  机器人 '+k.split(':')[0]+(roles[k]?' · '+roleNames[roles[k]]:'')
  info.append(identity)
  const status=node('span',g.paused_until>Date.now()/1000?'处罚暂停':({off:'入群审核关闭',manual:'人工审核',rules:'规则优先'})[v.join_mode],'pill '+(g.paused_until>Date.now()/1000?'red':v.join_mode==='off'?'gray':'green'))
  if(g.checks?.policy==='conflict'||g.checks?.policy==='invalid'){
   status.textContent=g.checks.policy==='conflict'?'账号冲突':'配置无效';status.className='pill red'
  }else if(v.join_mode!=='off'&&g.checks&&(!g.checks.auto||g.checks.join_simulated||state.stop)&&!(g.paused_until>Date.now()/1000)){
   status.textContent='入群未执行';status.className='pill amber'
  }
  const route=button(hasRoute(k)?'审核通知':'去配置',()=>openRoute(k),'route-link')
  route.prepend(icon('chat'));route.title='审核通知 · '+groupName(k)
  const edit=button('设置',()=>openSection(k,'消息风控'),'link')
  edit.append(icon('right'));entry.append(info,status,route,edit);roster.append(entry)
 }
 groups.append(roster)
 for(const [img,name,desc,go,tone] of [
  ['shield','规则模板','引用通用交流群规则',()=>openSection(target,'规则模板'),'green'],
  ['rules','固定规则',scope==='*'?'编辑默认模板与匹配顺序':'选择正则模板，调整优先级',()=>openSection(scope,'固定规则'),''],
  ['test','规则试跑','用样例检查匹配结果',()=>change(scope,'test'),'purple'],
  ['chat','审核通知',target?'设置审核群和私聊接收人':'需先添加管理群',()=>openRoute(scope),'green']
 ]){
  const b=button('',go,'line');b.append(glyph(img,tone),pair(name,desc),node('strong',''),icon('right'));quick.append(b)
 }
 split.append(groups,quick)
 const recent=box('近期操作','全部记录',()=>change(scope,'audit'));records(recent,6)
 root.append(stats,split,recent)
 loadRoles(selected().slice(0,perPage))
}
function hasRoute(k){
 const v=state.groups[k].values
 return !!(v.review_group||v.review_users?.length)
}
function openRoute(k){
 if(k==='*'&&keys().length===1)k=keys()[0]
 if(!k)return note('请先添加管理群')
 change(k,'settings')
 if(k===scope&&page==='settings'){section=sections.findIndex(s=>s[0]==='审核通知');fields()}
}
let reportDays=7
function ruleReport(root){
 const panel=box('规则与模型用量'),head=panel.querySelector('.boxhead')
 const period=picker('统计周期',{1:'今天',7:'近 7 天',30:'近 30 天'},String(reportDays))
 const body=node('div','','rule-report'),target=scope
 let serial=0
 head.append(period);panel.append(body);root.append(panel)
 async function draw(){
  const id=++serial
  body.replaceChildren(node('p','正在统计…','empty'))
  try{
   const out=await api.apiPost('action',{scope:target,action:'insights',days:reportDays})
   if(id!==serial||!panel.isConnected||target!==scope||page!=='audit')return
   const s=out.summary
   const metrics=node('div','','report-metrics')
   for(const [title,n,tip] of [
    ['规则命中',s.hits,'含放行、拒绝和转人工'],
    ['硬规则提前处理',s.bypassed,'符合模型预筛的请求'],
    ['模型请求',s.calls,'含面板主动调用'],
    ['已知 Token',s.tokens,s.missing?s.missing+' 次未返回有效用量':'按接口返回汇总'],
    ['有效禁言',s.penalties,'已扣除纠正记录'],
    ['已纠正',s.corrected,'按原违规日期统计']
   ]){
    const metric=node('div')
    metric.append(node('span',title),node('strong',Number(n).toLocaleString('zh-CN')),node('small',tip))
    metrics.append(metric)
   }
   body.replaceChildren(metrics,node('p',out.start+' 至 '+out.end+' · 北京时间。规则按命中时的编号归类，硬规则提前处理量不折算为 Token。','metric-explain'))
   const top=node('div','','report-top')
   const limit=10
   function list(all){
    top.replaceChildren()
    if(!out.rules.length){top.append(node('p','所选时段暂无规则命中','empty'));return}
    const max=out.rules[0][5]
    for(const [k,scene,layer,label,action,hits,skipped] of out.rules.slice(0,all?out.rules.length:limit)){
     const row=node('div','','report-rule'),counts=node('div','','report-count'),bar=node('span','','report-bar')
     const value=node('i');value.style.width=(100*hits/max)+'%';bar.append(value)
     const actionName=({observe:'仅记录',enforce:'按处罚设置',human:'复核',allow:'放行',deny:'拒绝'})[action]||tr(action)
     row.append(pair(label,groupName(k)+' · '+(scenes[scene]||tr(scene))+' · '+actionName))
     counts.append(node('b',hits+' 次'),node('small',skipped?'提前处理 '+skipped+' 次':tr(layer)))
     row.append(bar,counts);top.append(row)
    }
    if(out.rules.length>limit)top.append(button(all?'收起':'查看全部 '+out.rules.length+' 项',()=>list(!all),'link'))
   }
   list(false);body.append(top)
   if(out.calls.length){
    const details=node('details','','usage-breakdown')
    details.append(node('summary','按群和用途查看模型请求'))
    table(details,['群组','用途','请求','已知 Token','缺少用量','异常或待确认'],out.calls.map(([k,scene,n,t,m,f])=>[groupName(k),scenes[scene]||tr(scene),n,t,m,f]))
    body.append(details)
   }
  }catch{
   if(id===serial)body.replaceChildren(node('p','暂时无法读取规则统计','empty'),button('重试',draw,'link'))
  }
 }
 period.onchange=()=>{reportDays=Number(period.value);draw()}
 draw()
}
function audit(){
 const root=$('audit');root.replaceChildren()
 ruleReport(root)
 const input=node('input')
 input.placeholder='搜索群名、QQ 号、操作或结果'
 input.style.width='100%';input.style.marginBottom='16px'
 input.setAttribute('aria-label',input.placeholder)
 input.oninput=()=>{for(const table of root.querySelectorAll('table')){
  if(table.closest('.rule-report'))continue
  for(const row of [...table.rows].slice(1))row.hidden=!row.textContent.toLowerCase().includes(input.value.trim().toLowerCase())
  const box=table.closest('.box')
  let empty=box.querySelector('.no-match')
  if(!empty){empty=node('p','没有匹配的记录','empty no-match');box.append(empty)}
  empty.hidden=[...table.rows].slice(1).some(r=>!r.hidden)
 }}
 root.append(input)
 const log=box('处理记录');records(log,Infinity);root.append(log)
 for(const [title,heads,id,convert] of [
  ['自动规则 · 误判请在 QQ 纠正',['时间','群组','成员','原因','结果','积分','违规编号'],'violations',([k,t,u,r,v,ticket,points,corrected])=>[new Date(t*1000).toLocaleString('zh-CN'),groupName(k),u,r.startsWith('rule:')?'固定规则 '+r.split(':')[1]:tr(r),corrected?node('span',tr(v)+' · 已纠正','tag gray'):result(v),corrected?'已撤销':points?'+'+points:'—',ticket||'—']],
  ['模型调用 · 仅统计供应商返回的用量',['日期','群组','用途','次数','Token'],'models',([k,d,p,n,t])=>[d,groupName(k),tr(p),n,t]],
  ['判定来源',['群组','来源','记录数'],'usage',([k,p,n])=>[groupName(k),tr(p),n]]
 ]){
  const b=box(title);table(b,heads,rows(id).map(convert));root.append(b)
 }
}
const defaults=()=>scope==='*'?state.defaults||state.groups['*'].effective:state.groups['*'].effective
const fixedRows=()=>draft.fixed_rules??defaults().fixed_rules??[]
const fixedScenes={message:'群消息',join:'入群申请',card:'群名片',title:'头衔',appeal:'申诉'}
const fixedModes={template:'正则模板',contains:'包含关键词',exact:'精确匹配'}
const fixedActions={human:'人工复核',allow:'放行',deny:'拒绝'}
function fixedError(rows){
 if(!Array.isArray(rows)||rows.length>48)return '最多 48 条固定规则'
 const seen=new Map()
 for(const [i,r] of rows.entries()){
  if(!r||!Object.hasOwn(fixedScenes,r.scene)||!Object.hasOwn(fixedModes,r.mode)||!Object.hasOwn(fixedActions,r.action)||typeof r.enabled!=='boolean'||typeof r.value!=='string'||!r.value.trim()||r.value.length>100||(r.mode==='template'&&!Object.hasOwn(state.templates,r.value)))return '第 '+(i+1)+' 条规则无效'
  const id=JSON.stringify([r.scene,r.mode,r.value.normalize('NFKC').toLowerCase().trim()])
  if(r.enabled&&seen.has(id))return '第 '+seen.get(id)+' 条与第 '+(i+1)+' 条条件相同，请停用其中一条'
  if(r.enabled)seen.set(id,i+1)
 }
 return ''
}
function picker(title,values,current){
 const select=node('select')
 select.setAttribute('aria-label',title)
 for(const [k,v] of Object.entries(values))select.add(new Option(v,k))
 select.value=current
 return select
}
const dialog=$('editor')
dialog.addEventListener('cancel',e=>{if(busy)e.preventDefault()})
function showDialog(title,body,actions){
 const head=node('div','','dialog-head')
 const h=node('h2',title);h.id='dialogTitle'
 const close=button('',()=>dialog.close(),'bare')
 close.append(icon('close'));close.setAttribute('aria-label','关闭')
 head.append(h,close)
 dialog.replaceChildren(head,body,actions)
 dialog.showModal()
}
function ruleDialog(rows,index,update){
 const original=rows[index]
 const body=node('div','','rule-body'),actions=node('div','','dialog-actions')
 const scene=picker('规则场景',fixedScenes,original?.scene|| (ruleScope==='all'?'message':ruleScope))
 const mode=picker('匹配方式',fixedModes,original?.mode||'template')
 const action=picker('命中动作',fixedActions,original?.action||'human')
 const value=node('input')
 value.maxLength=100;value.placeholder='填写需要匹配的文本';value.setAttribute('aria-label','匹配文本')
 if(original&&original.mode!=='template')value.value=original.value
 const label=(text,input)=>{const item=node('label',text);item.append(input);return item}
 const top=node('div','','rule-options')
 top.append(label('使用场景',scene),label('匹配方式',mode),label('命中后',action))
 const library=node('div','','library'),tiles=node('div','','tiles'),example=node('div','','sample-box')
 const details=node('details'),pattern=node('code')
 details.append(node('summary','查看正则表达式'),pattern)
 library.append(node('h3','选择模板'),tiles,example,details)
 let chosen=original?.mode==='template'?original.value:Object.keys(state.templates)[0]
 function select(id){
  chosen=id
  for(const b of tiles.children)b.setAttribute('aria-pressed',String(b.dataset.id===id))
  pattern.textContent=state.templates[id][1]
  example.replaceChildren(node('span','匹配示例'),node('b',state.templates[id][2]))
 }
 for(const [id,[name]] of Object.entries(state.templates)){
  const b=button(name,()=>select(id),'tile')
  b.dataset.id=id;b.prepend(icon(({link:'link',short:'link',invite:'users',group:'users',phone:'chat',wechat:'chat',email:'chat',spam:'rules'})[id]||'shield'))
  tiles.append(b)
 }
 select(chosen)
 const hint=node('p'),error=node('div','','fixed-error')
 error.setAttribute('role','alert')
 function updateForm(){
  library.hidden=mode.value!=='template';value.hidden=!library.hidden
  hint.textContent=({human:'转给 QQ 管理员处理，请确认已配置审核通知。',allow:'命中后放行，仍保留权限检查和必要审批。',deny:scene.value==='message'?'命中后按本群处罚设置处理，请先试跑。':'命中后拒绝，请核对匹配范围。'})[action.value]
  error.textContent=''
 }
 mode.onchange=action.onchange=scene.onchange=updateForm;updateForm()
 body.append(top,library,value,hint,error)
 actions.append(node('small',original?'应用后请保存配置':'新规则默认关闭'),button('取消',()=>dialog.close()),button(original?'应用修改':'添加规则',()=>{
  const r={scene:scene.value,mode:mode.value,action:action.value,value:mode.value==='template'?chosen:value.value.trim(),enabled:original?.enabled??false}
  if(!r.value){error.textContent='请填写匹配文本';value.focus();return}
  const next=original?rows.map((v,j)=>j===index?r:v):[...rows,r]
  const problem=fixedError(next)
  if(problem){error.textContent=problem;return}
  dialog.close();ruleQuery='';ruleScope=ruleStatus='all';update(next)
  const row=document.querySelectorAll('.fixed-row')[original?index:next.length-1]
  row?.scrollIntoView({block:'center'})
  row?.classList.add('fresh')
 },'primary'))
 showDialog(original?'编辑第 '+(index+1)+' 条规则':'添加固定规则',body,actions)
}
function fixedEditor(){
 const root=node('div','','fixed-editor'),rows=fixedRows(),templates=state.templates
 $('fields').append(root)
 const intro=node('div','','fixed-head')
 const add=button('新增规则',()=>ruleDialog(rows,-1,update),'primary')
 add.prepend(icon('plus'))
 const preview=button('试跑当前列表',()=>{
  if(fixedError(rows))return note(fixedError(rows))
  const r=rows.find((r,i)=>r.enabled&&!entries[i].row.hidden)
  if(!r)return note('先启用一条可见规则，或用单条试跑检查关闭的规则')
  $('scenario').value=r.scene
  $('text').value=r.mode==='template'?templates[r.value][2]:r.value
  $('useModel').checked=false
  change(scope,'test');$('run').click()
 })
 preview.prepend(icon('test'))
 const search=node('input');search.type='search';search.placeholder='搜索规则名称或关键词';search.value=ruleQuery
 search.setAttribute('aria-label','搜索固定规则')
 const kind=picker('筛选场景',{all:'全部场景',...fixedScenes},ruleScope)
 const status=picker('筛选状态',{all:'全部状态',on:'已启用',off:'未启用'},ruleStatus)
 const tools=node('div','','rule-tools')
 const count=node('span'),entries=[]
 const empty=node('div','','empty')
 intro.append(count,node('span',scope==='*'?'默认模板':'fixed_rules' in draft?'仅本群':'继承模板','pill gray'))
 if(scope!=='*'&&'fixed_rules' in draft)intro.append(button('恢复继承',()=>{delete draft.fixed_rules;fields()},'link'))
 const buttons=node('div','','rule-buttons');buttons.append(preview,add);intro.append(buttons)
 tools.append(search,kind,status)
 root.append(intro,tools)
 const names=Object.fromEntries(Object.entries(templates).map(([k,t])=>[k,t[0]]))
 const error=node('p','','fixed-error')
 error.setAttribute('role','alert')
 error.textContent=fixedError(rows)
 root.append(error)
 function update(next){draft.fixed_rules=next;fields()}
 function move(i,j){
  if(i===j||j<0||j>=rows.length)return
  const next=rows.slice();next.splice(j,0,...next.splice(i,1));update(next)
 }
 let dragging=-1
 for(const [i,r] of rows.entries()){
  const row=node('div','','fixed-row')
  row.draggable=true
  row.ondragstart=e=>{dragging=i;e.dataTransfer.setData('text/plain',String(i))}
  row.ondragover=e=>e.preventDefault()
  row.ondrop=e=>{e.preventDefault();if(dragging>=0)move(dragging,i)}
  row.ondragend=()=>{dragging=-1}
  const toggle=node('input')
  toggle.type='checkbox';toggle.checked=r.enabled;toggle.setAttribute('role','switch');toggle.setAttribute('aria-label','启用第 '+(i+1)+' 条')
  toggle.onchange=()=>{
   update(rows.map((v,j)=>j===i?{...v,enabled:toggle.checked}:v))
   const replacement=document.querySelectorAll('.fixed-row')[i]
   if(!replacement.hidden)replacement.querySelector('input').focus({preventScroll:true})
  }
  const label=node('div','','fixed-label')
  label.append(node('b',r.mode==='template'?names[r.value]:r.value),node('small',fixedScenes[r.scene]+' · '+fixedModes[r.mode]))
  const action=picker('第 '+(i+1)+' 条动作',fixedActions,r.action)
  action.onchange=()=>update(rows.map((v,j)=>j===i?{...v,action:action.value}:v))
  const controls=node('div','','fixed-controls')
  const up=button('↑',()=>move(i,i-1)),down=button('↓',()=>move(i,i+1))
  up.disabled=i===0;down.disabled=i===rows.length-1
  up.setAttribute('aria-label','上移第 '+(i+1)+' 条');down.setAttribute('aria-label','下移第 '+(i+1)+' 条')
  const trial=node('div','','fixed-trial')
  trial.hidden=true
  const sample=node('input'),out=node('span')
  sample.value=r.mode==='template'?templates[r.value][2]:r.value
  sample.setAttribute('aria-label','第 '+(i+1)+' 条试跑内容')
  sample.oninput=()=>{out.textContent=''}
  out.setAttribute('aria-live','polite')
  const testOne=button('检查匹配',async()=>{
   const text=sample.value
   testOne.disabled=true
   try{
    const data=await api.apiPost('action',{action:'fixed_preview',scope,rule:r,text})
    if(sample.value===text)out.textContent=data.matched?'已匹配 · '+fixedActions[r.action]:'未匹配'
   }finally{testOne.disabled=false}
  },'primary')
  trial.append(node('small','仅测试本条条件，不启用、不调用模型、不执行动作'),sample,testOne,out)
  controls.append(up,down,button('编辑',()=>ruleDialog(rows,i,update)),button('单条试跑',()=>{trial.hidden=!trial.hidden;if(!trial.hidden)sample.focus()}),button('删除',()=>{if(confirm('从列表移除第 '+(i+1)+' 条规则？保存配置后生效。'))update(rows.filter((_,j)=>j!==i))},'danger'))
  action.className='choice '+r.action
  const indexLabel=node('span',String(i+1).padStart(2,'0'),'position')
  const marker=glyph(r.mode==='template'?'shield':'rules',r.mode==='template'?'':'purple')
  label.prepend(marker)
  row.append(indexLabel,toggle,label,action,controls)
  entries.push({row,trial,r,up,down,i})
  root.append(row,trial)
 }
 root.append(empty)
 function filter(){
  ruleQuery=search.value;ruleScope=kind.value;ruleStatus=status.value
  const filtered=!!ruleQuery.trim()||ruleScope!=='all'||ruleStatus!=='all'
  let n=0
  for(const {row,trial,r,up,down,i} of entries){
   row.hidden=(ruleScope!=='all'&&ruleScope!==r.scene)||(ruleStatus!=='all'&&r.enabled!==(ruleStatus==='on'))||!row.querySelector('b').textContent.toLowerCase().includes(ruleQuery.trim().toLowerCase())
   if(row.hidden)trial.hidden=true
   else n++
   row.draggable=!filtered
   up.disabled=filtered||i===0;down.disabled=filtered||i===rows.length-1
  }
  count.textContent=(filtered?'匹配 '+n+' / '+rows.length+' 条':'共 '+rows.length+' 条')+'　已启用 '+rows.filter(r=>r.enabled).length+' 条'
  empty.hidden=!!n
  empty.replaceChildren(node('strong',rows.length?'没有符合条件的规则':'还没有固定规则'),node('p',rows.length?'试试其他关键词或清除筛选。':'可引用通用交流群规则，或从 '+Object.keys(templates).length+' 个正则模板中添加单条规则。'))
  if(!rows.length)empty.append(button('查看规则模板',()=>openSection(scope,'规则模板'),'link'))
  if(filtered)empty.append(button('清除筛选',()=>{search.value='';kind.value=status.value='all';filter()},'link'))
 }
 search.oninput=kind.onchange=status.onchange=filter;filter()
 root.append(node('p','按顺序匹配，首条命中即结束。拖动或使用箭头排序，筛选时暂停排序。','order-tip'))
}
function changes(){
 const original=state.groups[scope].values
 const changed=Object.keys(labels).filter(k=>JSON.stringify(draft[k])!==JSON.stringify(original[k]))
 dirty=!!changed.length
 $('dirty').parentElement.hidden=!dirty
 for(const row of $('fields').querySelectorAll('.field')){
  row.classList.toggle('modified',changed.includes(row.querySelector('[name]')?.name))
 }
 const link=$('tabs').querySelector(page==='notices'?'[aria-label="群内通知"]':'[aria-label="群设置"]')
 if(link){
  link.querySelector('.badge')?.remove()
  if(dirty)link.append(node('span','未保存','badge'))
 }
 $('dirty').onclick=()=>{
  const body=node('div','','diff-list'),actions=node('div','','dialog-actions')
  const display=(v,k)=>v===undefined?'未单独设置':typeof v==='boolean'?(v?'开启':'关闭'):Array.isArray(v)?v.map(r=>typeof r==='string'?r:fixedScenes[r.scene]+' · '+(r.mode==='template'?state.templates[r.value]?.[0]:r.value)+' · '+fixedActions[r.action]+(r.enabled?'':'（关闭）')).join('、')||'空列表':v===''?'未设置':choices[k]?.[v]??({off:'关闭',rules:'规则优先',manual:'人工审核'})[v]??tr(v)
  for(const k of changed){
   const row=node('div')
   const reset=noticeField(k)?'（恢复初始设置）':'（恢复继承）'
   row.append(node('b',labels[k]),node('small','修改前　'+display(original[k]??defaults()[k],k)),node('p','修改后　'+display(draft[k]??defaults()[k],k)+(draft[k]===undefined?reset:'')))
   body.append(row)
  }
  actions.append(button('继续编辑',()=>dialog.close(),'primary'))
  showDialog('待保存修改 · '+(scope==='*'?'默认模板':groupName(scope)),body,actions)
 }
 $('save').disabled=$('discard').disabled=!dirty||busy
 $('save').textContent=busy?'保存中…':page==='notices'?'保存本群设置':'保存配置'
 $('dirty').textContent=dirty?'查看 '+changed.length+' 项修改':'配置已保存'
 $('dirty').title=changed.map(k=>labels[k]).join('、')
 trialId++;$('result').textContent=''
}
function reviewChoices(){
 const select=$('routeChoices'),[bot]=scope.split(':')
 const choices=Object.keys(directory.entries).filter(k=>k!==scope&&k.split(':')[0]===bot)
 select.replaceChildren(new Option('从机器人加入的其他群中选择…',''))
 for(const k of choices)select.add(new Option(groupLabel(k)+' · '+k.split(':')[1],k.split(':')[1]))
 select.hidden=!choices.length
 select.onchange=()=>{
  if(!select.value)return
  const field=$('field-review_group')
  field.value=select.value;field.dispatchEvent(new Event('input'))
  select.value=''
 }
}
const noticeField=k=>state.notice_fields?.includes(k)||false
function noticeActive(cfg,k){return cfg[k+'_enabled']!==false&&!!cfg[k]?.trim()}
let templateKey='general'
function templateLibrary(tpl,chosen){
 const bar=node('div','','library-bar'),select=picker('规则模板',Object.fromEntries(
  Object.entries(state.rule_templates).map(([key,t])=>[key,(key==='general'?'内置 · ':'自定义 · ')+t.name])
 ),templateKey)
 select.id='library-select'
 select.onchange=()=>{templateKey=select.value;fields()}
 bar.append(select)
 if(scope!=='*')bar.append(button('存为模板',saveTemplate))
 if(templateKey!=='general')bar.append(button('删除模板',async()=>{
  if(busy||!confirm('删除模板「'+tpl.name+'」？已引用的群不会改变。'))return
  busy=true;$('settings').inert=true
  try{
   const out=await api.apiPost('action',{action:'remove_template',scope,template:templateKey})
   if(out.error)return note(out.error)
   state.rule_templates=out.rule_templates;templateKey='general';fields()
   note('模板已删除，群设置未改变')
  }finally{busy=false;$('settings').inert=false;changes()}
 },'link'))
 if(keys().length)bar.append(button('批量引用',()=>batchTemplate(tpl,chosen())))
 return bar
}
function saveTemplate(){
 if(busy||scope==='*')return
 if(dirty)return note('请先保存当前群的修改，再存为模板')
 const body=node('div','','rule-body'),actions=node('div','','dialog-actions'),name=node('input')
 name.maxLength=32;name.placeholder='例如 · 学习交流群';name.setAttribute('aria-label','模板名称')
 const error=node('small','','inline-error')
 body.append(pair('使用「'+groupName(scope)+'」已保存的规则','提取公开群规、固定规则、违禁词、行为检测和群消息、入群模型规则。请先确认文案适用于其他群。'),name,
  node('p','不复制审核去向、账号名单、入群答案、积分、处罚开关、通知或权限。保存后可自行选择引用范围。'),error)
 const submit=button('保存模板',async()=>{
  if(busy)return
  if(!name.value.trim()){error.textContent='请填写模板名称';name.focus();return}
  busy=true;dialog.inert=true
  try{
   const out=await api.apiPost('action',{action:'create_template',scope,name:name.value.trim(),rev:state.groups[scope].rev,shared_rev:state.groups['*'].rev})
   if(out.error){error.textContent=out.error;return}
   state.rule_templates=out.rule_templates;templateKey=out.template;dialog.close();fields();note('已存为自定义模板')
  }catch(e){error.textContent=e.message||'无法保存模板'}finally{busy=false;dialog.inert=false;changes()}
 },'primary')
 actions.append(button('取消',()=>dialog.close()),submit)
 showDialog('存为规则模板',body,actions);name.focus()
}
function batchTemplate(tpl,parts){
 if(busy)return
 if(dirty)return note('请先保存或放弃本群草稿，再批量引用')
 const body=node('div','','rule-body batch-body'),actions=node('div','','dialog-actions')
 const list=node('div','','batch-targets'),preview=node('div','','batch-preview'),intro=node('div')
 const error=node('small','','inline-error'),summary=node('small'),search=node('input')
 search.placeholder='搜索群名、群号或机器人 QQ';search.type='search';search.setAttribute('aria-label',search.placeholder)
 const partNames={public:'公开群规',words:'违禁词',message:'群消息',join:'入群',identity:'名片与头衔',appeal:'申诉',behavior:'行为检测',llm_rules:'消息 LLM',join_llm_rules:'入群 LLM'}
 const partBoxes=new Map(),area=node('div','','batch-parts')
 for(const [key,title] of Object.entries(partNames)){
  if(Array.isArray(tpl[key])?!tpl[key].length:!tpl[key]||!Object.keys(tpl[key]).length)continue
  const box=node('input'),label=node('label');box.type='checkbox';box.checked=parts.includes(key)
  partBoxes.set(key,box);box.onchange=update;label.append(box,node('span',title));area.append(label)
 }
 const checked=new Map()
 for(const key of keys()){
  const row=node('label'),box=node('input'),[bot,gid]=key.split(':')
  box.type='checkbox';box.disabled=state.groups[key].checks?.policy!=='enabled'
  row.append(box,pair(groupName(key),gid+' · 机器人 '+bot+(box.disabled?' · 检查授权冲突':'')))
  row.dataset.key=key;list.append(row);checked.set(key,box);box.onchange=update
 }
 search.oninput=()=>{for(const row of list.children)row.hidden=!(row.textContent+row.dataset.key).toLowerCase().includes(search.value.trim().toLowerCase())}
 const selectedParts=()=>[...partBoxes].filter(([,box])=>box.checked).map(([k])=>k)
 const selectedKeys=()=>[...checked].filter(([,box])=>box.checked&&!box.disabled).map(([k])=>k)
 const step=button('预览变更',next,'primary'),back=button('取消',()=>{if(request){update()}else dialog.close()})
 let request=null
 function update(){
  request=null;preview.replaceChildren();intro.hidden=false;error.textContent=''
  const n=selectedKeys().length, valid=n>0&&n<=50&&selectedParts().length
  summary.textContent=n+' / 50 群';step.textContent='预览变更';back.textContent='取消';step.disabled=!valid
  if(n>50)error.textContent='一次最多选择 50 个群'
 }
 async function next(){
  if(busy)return
  const confirmed=!!request
  const data=request||{scope,template:templateKey,parts:selectedParts(),shared_rev:state.groups['*'].rev,
   targets:Object.fromEntries(selectedKeys().map(k=>[k,state.groups[k].rev]))}
  busy=true;dialog.inert=true;error.textContent=''
  try{
   const out=await api.apiPost('action',{...data,action:confirmed?'batch_apply':'batch_preview',confirmed})
   if(out.error){error.textContent=out.error;return}
   if(confirmed){
    state=out.state;draft={...state.groups[scope].values};dirty=false;dialog.close();render()
    note('已更新 '+out.changed+' 个群，原设置可在各群历史版本查看');return
   }
   request=data;intro.hidden=true;preview.replaceChildren()
   preview.append(node('b','将保存到 '+out.changed+' 个群，其他群保持原设置'),node('p','只补充所选规则，沿用各群权限、审核去向和处罚设置。保存后立即生效。'))
   for(const row of out.rows){
    const card=node('div','','batch-card'),tips=[]
    if(row.punish)tips.push('已开启自动处罚')
    if(row.points)tips.push('已开启积分')
    if(row.join)tips.push('入群规则优先')
    card.append(pair(groupName(row.scope)+' · '+row.scope.split(':')[1],row.added?'新增 '+row.added+' 项 · '+row.fields.map(k=>labels[k]||k).join('、'):'无新增'))
    if(row.added&&tips.length)card.append(node('small',tips.join(' · '),'batch-warn'))
    if(row.skipped.length){
     const more=node('details');more.append(node('summary','保留 '+row.skipped.length+' 项已有设置'))
     for(const line of row.skipped)more.append(node('small',line))
     card.append(more)
    }
    preview.append(card)
   }
   step.textContent='确认保存';step.disabled=!out.changed;back.textContent='返回选择';dialog.scrollTop=0
  }catch(e){error.textContent=e.message||'请刷新后重试'}finally{busy=false;dialog.inert=false;changes()}
 }
 intro.append(node('b','选择要补充的规则'),area,node('b','选择目标群'),search,list)
 body.append(intro,preview,error);actions.append(summary,back,step)
 update();showDialog('批量引用 · '+tpl.name,body,actions)
}
function ruleTemplateEditor(){
 if(!state.rule_templates?.[templateKey])templateKey='general'
 const parent=$('fields'), tpl=state.rule_templates?.[templateKey],custom=templateKey!=='general'
 if(!tpl){
  parent.append(node('p','当前插件版本尚未提供整套规则模板，请更新后刷新。','empty'))
  return
 }
 const local=scope!=='*', groupData=state.groups[scope], effective={...defaults(),...draft}
 const root=node('div','','rule-pack'),head=node('div','','pack-head')
 const title=node('div','','pack-title'),name=node('div')
 const heading=node('h3',tpl.name)
 heading.append(node('span',custom?'自定义模板':'内置模板','pill'))
 name.append(heading,node('p',local?'将规则加入「'+groupName(scope)+'」的草稿，已有设置优先。':'仅引用检查规则，保存后影响继承这些字段的群。'))
 title.append(glyph('shield'),name)
 const actions=node('div','','actions'),apply=button(local?'引用到本群':'引用到默认模板',()=>quoteParts(),'primary')
 apply.prepend(icon('plus'))
 const selectedCount=node('small')
 actions.append(selectedCount,apply);head.append(title,actions)
 const result=node('div','','pack-result');result.hidden=true;result.setAttribute('role','status')
 const layout=node('div','','pack-layout'),left=node('div','','pack-preview'),right=node('div','','pack-parts')
 const publicTitle=node('div','','pack-line'),mark=node('span','','pill gray')
 publicTitle.append(node('h3','公开群规'),mark)
 const text=node('textarea')
 text.id='field-group_rules';text.name='group_rules';text.setAttribute('aria-label','公开群规')
 text.readOnly=!local;text.value=local?(draft.group_rules??tpl.public):tpl.public
 text.placeholder='输入本群的公开群规，最多 300 字'
 const tools=node('div','','pack-tools'),counter=node('small')
 const useText=button('仅引用文案',()=>quoteParts(['public']),'link')
 const toNotice=button('插入欢迎语',()=>{
  if(!text.value.trim())return note('请先填写公开群规')
  if(Array.from(text.value).length>300)return note('公开群规最多 300 字')
  const content=draft.welcome||state.notice_templates.welcome
  const updated=content.includes('{群规}')?content:content.trimEnd()+'\n{群规}'
  if(Array.from(updated).length>300)return note('请先缩短欢迎语，再插入群规')
  draft.group_rules=text.value
  draft.welcome_enabled=noticeActive(effective,'welcome')
  draft.welcome=updated
  noticeKind='welcome'
  change(scope,'notices')
  note(draft.welcome_enabled?'已插入本群群规，保存后生效':'已插入群规。欢迎通知仍关闭，可按需开启。')
 },'link')
 const resetText=button('还原示例',()=>{
  text.value=tpl.public;text.dispatchEvent(new Event('input'))
 },'link')
 if(local){
  if(tpl.public)tools.append(useText,resetText)
  tools.append(toNotice,counter)
 }
 else tools.append(node('small','公开群规由每个群单独保存，请先在上方选群。'))
 const guide=node('p',local?'群员可在 QQ 发送「@机器人 群规」查看保存的文案。修改这里的文字不会改变机器人的判断条件。':'上方文案仅供预览，不会写入默认模板。','pack-guide')
 left.append(publicTitle,text,tools,guide)
 const preview=node('div','','pack-examples')
 preview.append(node('b','用当前草稿试跑'),node('small','只检查匹配结果，不调用模型、不发消息。'))
 const examples=node('div','','actions')
 for(const [label,sample] of [['刷单招募',state.templates.task_offer[2]],['防骗提醒','当心刷单返利骗局，不要给陌生人转账。'],['连续刷屏','明天一起出发吗？']]){
  examples.append(button(label,()=>{
   $('scenario').value='message';$('text').value=sample
   $('count').value=label==='连续刷屏'?8:1;$('streak').value=1
   $('useModel').checked=false
   change(scope,'test');$('run').click()
  }))
 }
 preview.append(examples);if(!custom)left.append(preview)
 const toggles=new Map()
 const rightTitle=node('div','','pack-line')
 rightTitle.append(node('h3','选择引用内容'),node('small','展开可查看具体规则'))
 right.append(rightTitle)
 function part(key,caption,tip,rows=[],selected=true){
  if(!tpl[key]||!Object.keys(tpl[key]).length)return
  const block=node('div','','pack-part')
  const box=node('input');box.type='checkbox';box.checked=selected
  box.setAttribute('aria-label','引用'+caption);box.onchange=updateCount
  toggles.set(key,box)
  const label=node('label');label.append(box,node('b',caption))
  block.append(label,node('small',tip))
  if(rows?.length){
   const details=node('details'),summary=node('summary',rows.length+' 条')
   summary.setAttribute('aria-label','查看'+caption+'详情')
   details.append(summary)
   const list=node('ol')
   for(const row of rows){
    const li=node('li')
    if(typeof row==='string')li.textContent=row
    else{
     const title=row.mode==='template'?state.templates[row.value][0]:row.value
     li.append(node('span',fixedScenes[row.scene]+' · '+title+(row.enabled?'':' · 停用')),node('b',fixedActions[row.action],'choice '+row.action))
    }
    list.append(li)
   }
   details.append(list);block.append(details)
  }
  right.append(block)
 }
 if(local)part('public','公开群规','单独保存在本群，不会覆盖已有群规。')
 part('message','群消息防护',custom?'按模板顺序追加，保留停用项。':'明确招揽刷单、博彩按违规处理，拉群与可疑交易转人工。',tpl.message)
 part('words','违禁词','补充本群没有的消息关键词。',tpl.words)
 const behavior=tpl.behavior||{}
 const behaviorText=[behavior.flood?behavior.window+' 秒内 '+behavior.flood+' 条':'',behavior.duplicate_limit?'连续重复 '+behavior.duplicate_limit+' 次':'',behavior.night?'宵禁 '+behavior.night:'',choices.behavior_action[behavior.behavior_action]].filter(Boolean).join(' · ')
 part('behavior','刷屏与重复消息',behaviorText+'。已有行为设置时跳过。')
 part('join','入群申请',custom?'沿用原有入群模式，请确认是否包含自动放行条件。':'可疑申请交给管理员，沿用原有入群审核模式。',tpl.join,!custom)
 part('identity','名片与头衔','需先开启对应内容审核。',tpl.identity)
 part('appeal','申诉检查','沿用本群受理策略，不自动解禁。',tpl.appeal)
 part('llm_rules','群消息 LLM 规则','沿用本群授权和预筛范围。',tpl.llm_rules)
 part('join_llm_rules',custom?'入群 LLM 规则':'入群 LLM 拒绝规则',custom?'可选。请检查是否包含自动通过或拒绝条件。':'可选。规则优先且模型已授权时，命中会自动拒绝入群。',tpl.join_llm_rules,false)
 const applyBottom=button('引用所选内容',()=>quoteParts(),'primary pack-bottom')
 right.append(applyBottom)
 const help=node('div','','pack-policy')
 help.append(node('b','引用前须知'),node('p','仅补充缺少的规则，保留已有顺序、停用项、名单和授权。不会开启自动处罚或新增审核接收人。'))
 if(local){
  const notes=[]
  if(effective.punish)notes.push('本群已开启自动处罚，新增违规会沿用当前处罚设置。')
  if(!effective.review_group&&!effective.review_users?.length)notes.push('本群未指定审核群或审核 QQ，人工任务暂时无法投递。')
  if(effective.join_mode!=='rules')notes.push('入群检查需要切换到规则优先。')
  if(!groupData.checks?.semantic||!state.checks?.provider)notes.push('本群尚未具备模型调用条件。')
  else if(effective.llm_all&&effective.message_model)notes.push('本群已启用全量模型检查，请留意用量。')
  else if(!state.checks.triggers)notes.push('请在插件配置中设置群消息预筛词。')
  if(notes.length)help.append(node('p',notes.join(' ')))
 }
 left.append(help)
 layout.append(left,right);root.append(templateLibrary(tpl,checked),head,result,layout);parent.append(root)
 function checked(){return [...toggles].filter(([,box])=>box.checked&&!box.disabled).map(([k])=>k)}
 function updateCount(){
  const n=checked().length
  selectedCount.textContent='已选 '+n+' 项';apply.disabled=applyBottom.disabled=!n
 }
 function updateText(){
  const current=local&&!!draft.group_rules?.trim()
  mark.textContent=current?'本群文案':'模板示例'
  mark.className=current?'pill green':'pill gray'
  if(local){
   const length=Array.from(text.value).length
   counter.textContent=length+' / 300'
   counter.className=length>300?'over-limit':''
   useText.hidden=current
   resetText.hidden=!current||text.value===tpl.public
   const box=toggles.get('public')
   if(box){box.disabled=current;box.checked=!current}
  }
  updateCount()
 }
 text.oninput=()=>{if(local){draft.group_rules=text.value;updateText();changes()}}
 updateText()
 async function quoteParts(parts=checked()){
  if(!parts.length||busy)return
  if(!local&&!confirm('将所选规则加入默认模板草稿？保存后，继承这些字段的群会同步更新。'))return
  if(!validateDraft())return
  busy=true;$('settings').inert=true;$('scope').disabled=true
  try{
   const out=await api.apiPost('action',{action:'quote_template',scope,template:templateKey,parts,values:draft,rev:groupData.rev,shared_rev:state.groups['*'].rev})
   if(out.error)return note(out.error)
   const summary=[]
   const config={...defaults(),...draft}
   if(out.patch.fixed_rules)summary.push((out.patch.fixed_rules.length-config.fixed_rules.length)+' 条固定规则')
   const modelCount=['llm_rules','join_llm_rules'].reduce((n,k)=>n+(out.patch[k]?.length??config[k].length)-config[k].length,0)
   if(modelCount)summary.push(modelCount+' 条模型规则')
   if(out.patch.group_rules)summary.push('公开群规')
   if('flood' in out.patch)summary.push('行为检测')
   if(out.patch.words)summary.push((out.patch.words.length-config.words.length)+' 条违禁词')
   draft={...draft,...out.patch}
   if(out.patch.group_rules)text.value=out.patch.group_rules
   updateText()
   result.replaceChildren()
   result.append(node('b',out.added?'草稿已添加'+summary.join('、')+'，保存后生效。':'已保留现有配置，没有需要补充的项。'))
   if(out.skipped.length){
    const details=node('details')
    details.append(node('summary','查看保留的设置（'+out.skipped.length+'）'))
    for(const reason of out.skipped)details.append(node('p',reason))
    result.append(details)
   }
   result.hidden=false
   result.scrollIntoView({block:'nearest'})
  }finally{
   busy=false;$('settings').inert=false;$('scope').disabled=false;changes()
  }
 }
}
function noticeEditor(){
 const root=$('fields'),key=noticeKind,flag=key+'_enabled',data=state.groups[scope]
 root.replaceChildren()
 if(scope==='*'){
  $('sectionName').textContent='请选择管理群'
  $('revision').textContent=''
  const empty=node('div','','empty')
  empty.append(node('p','开启群聊管理后，可为该群设置专属通知。'),button('前往群聊管理',()=>change('*','directory'),'primary'))
  root.append(empty)
  return
 }
 if(!state.notice_fields){
  $('sectionName').textContent='当前插件版本尚未提供群内通知设置'
  $('revision').textContent=''
  root.append(node('p','请更新插件并刷新页面。','empty'))
  return
 }
 const config=()=>({...defaults(),...draft})
 const [name,help]=noticeKinds[key],preset=state.notice_templates[key]
 const effective=config()
 const simulated=['welcome','farewell'].includes(key)?data.checks?.join_simulated:data.checks?.message_simulated
 const paused=state.stop?'全局急停中':state.simulate?'正在模拟':!data.checks?.auto?'本群未授权自动操作':
  data.checks?.policy!=='enabled'?'管理配置异常':simulated?'本群正在模拟':''
 $('sectionName').textContent=groupName(scope)+' · 通知模板'
 $('revision').textContent=paused?paused+' · 仅预览':'版本 '+data.rev
 const layout=node('div','','notice-layout'),menu=node('div','','notice-menu'),editor=node('div','','notice-editor')
 const badges={}
 for(const [k,[title,,img]] of Object.entries(noticeKinds)){
  const b=button('',()=>{noticeKind=k;fields()},k===key?'current':'')
  b.setAttribute('aria-pressed',String(k===key));b.setAttribute('aria-label',title)
  badges[k]=node('span');b.append(icon(img),node('b',title),badges[k]);menu.append(b)
 }
 const switchFor=(id,caption,on)=>{
  const el=node('input');el.type='checkbox';el.name=id;el.checked=on;el.setAttribute('role','switch')
  el.setAttribute('aria-label',caption);return el
 }
 const header=node('div','','notice-top')
 const enabled=switchFor(flag,'开启'+name,noticeActive(effective,key))
 header.append(pair(name,help),enabled)
 const message=node('textarea')
 message.name=key;message.id='field-'+key;message.rows=4
 message.setAttribute('aria-label',labels[key])
 message.value=effective[key]||preset
 const variables=node('div','','notice-vars')
 variables.append(node('small','插入变量'))
 for(const token of state.notice_variables[key]){
  variables.append(button('{'+token+'}',()=>{
   if(token==='群规'){
    if(message.value.includes('{群规}'))return note('这条通知已经引用了群规')
    if(!draft.group_rules?.trim()&&state.rule_templates?.general){
     draft.group_rules=state.rule_templates.general.public
     note('已把通用群规加入本群草稿，可在规则模板中修改')
    }
   }
   message.setRangeText('{'+token+'}',message.selectionStart,message.selectionEnd,'end')
   message.focus();message.dispatchEvent(new Event('input'))
  }))
 }
 const counter=node('small'),origin=node('span'),tools=node('div','','notice-tools')
 const restore=button('重置并关闭',()=>{delete draft[flag];delete draft[key];fields()},'link')
 tools.append(origin,restore,button('使用示例',()=>{message.value=preset;message.dispatchEvent(new Event('input'))},'link'),counter)
 if(state.notice_variables[key].includes('群规'))tools.insertBefore(button('编辑群规',()=>openSection(scope,'规则模板'),'link'),counter)
 const chat=node('div','','notice-sample'),bubble=node('div','','notice-bubble')
 const previewTitle=node('div','','notice-preview-head')
 previewTitle.append(node('b','群聊预览'),node('small','示例数据，不会发送到 QQ'))
 const avatar=node('img');avatar.src='./logo.png';avatar.alt=''
 const conversation=node('div','','notice-conversation')
 conversation.append(avatar,bubble);chat.append(previewTitle,conversation)
 editor.append(header,message,variables,tools,chat)
 layout.append(menu,editor);root.append(layout)
 const hint=node('div','','notice-tips')
 const notes=[]
 if(paused)notes.push(paused+'，当前不会向原群发送通知。')
 if(key==='newcomer_notice'&&!effective.newcomer)notes.push('请先在「内容审核 → 入群申请」设置新人禁言秒数。')
 if(key==='warning_notice'&&effective.punish&&effective.repeat===1)notes.push('当前首次违规就达到处罚门槛。如需先警告，在「行为检测」中提高触发次数。')
 if(key==='penalty_notice'&&!effective.punish)notes.push('本群未开启自动处罚，单独开启通知不会执行禁言或撤回。')
 if(key==='penalty_notice')notes.push('建议用「处理结果」代替写死的动作。仅部分成功时，可能使用简短说明，避免误报。')
 if(key==='warning_notice'||key==='penalty_notice'){
  const edit=button('行为检测',()=>openSection(scope,'行为检测'),'link')
  hint.append(edit)
 }
 if(key==='newcomer_notice')hint.append(button('入群申请',()=>{contentScene='join';openSection(scope,'内容审核')},'link'))
 if(notes.length){hint.prepend(node('p',notes.join(' ')));editor.append(hint)}
 const cooldown=node('div','','notice-option')
 const interval=node('input');interval.type='number';interval.name='notice_cooldown';interval.id='field-notice_cooldown'
 interval.setAttribute('aria-label',labels.notice_cooldown);interval.min=5;interval.max=300;interval.value=effective.notice_cooldown
 const seconds=node('div','','actions')
 seconds.append(interval,node('span','秒'))
 cooldown.append(pair('合并连续警告','同群同一成员在 5 至 300 秒内只提醒一次，累计次数照常计算。处罚成功会另行通知。'),seconds)
 const report=node('div','','notice-option')
 const receipt=switchFor('join_result_notice','入群审核结果回执',effective.join_result_notice)
 report.append(pair('入群审核结果回执','仅发给独立审核群或审核 QQ，包含审核方式和命中依据。原群看不到。'),receipt)
 const override=(k,container)=>{
  const reset=button(k==='notice_cooldown'?'恢复 30 秒':'重置为关闭',()=>{delete draft[k];fields()},'link')
  reset.hidden=!(k in draft);container.firstChild.append(reset)
  container.addEventListener('input',()=>{reset.hidden=false})
 }
 override('notice_cooldown',cooldown);override('join_result_notice',report)
 interval.oninput=()=>{draft.notice_cooldown=Number(interval.value);changes()}
 const delivery=node('small')
 const refreshReceipt=()=>{
  const rule=config()
  delivery.hidden=!receipt.checked
  delivery.textContent=!hasRoute(scope)?'本群尚未设置接收人，回执无法投递。':
   rule.join_mode==='off'?'本群入群审核已关闭。':data.checks?.join_simulated||state.stop||!data.checks?.auto?'当前仅预览，不发送回执。':''
 }
 receipt.oninput=()=>{draft.join_result_notice=receipt.checked;refreshReceipt();changes()}
 const destinations=button(hasRoute(scope)?'查看接收人':'设置接收人',()=>openSection(scope,'审核通知'),'link')
 report.firstChild.append(destinations,delivery)
 refreshReceipt()
 root.append(cooldown,report)
 function update(){
  const cfg=config()
  for(const [k,badge] of Object.entries(badges)){
   const on=noticeActive(cfg,k)
   badge.textContent=on?'已开':'关闭';badge.className=on?'tag green':'tag gray'
  }
  const overridden=flag in draft||key in draft
  origin.textContent=overridden?'本群文案':'示例文案 · 未开启'
  restore.hidden=!overridden
  const length=Array.from(message.value).length
  counter.textContent=length+' / 300';counter.className=length>300?'over-limit':''
  const seconds=n=>[Math.floor(n/3600),Math.floor(n%3600/60),n%60].map((x,i)=>x?x+' '+['小时','分钟','秒'][i]:'').join('')
  const duration=seconds(key==='newcomer_notice'?cfg.newcomer||60:cfg.seconds)
  const vars={昵称:'小明',qq:'12345678',群号:scope.split(':')[1],违规原因:'短时间内连续刷屏',
   违规次数:key==='warning_notice'?1:cfg.repeat,违规积分:cfg.points_enabled?(key==='warning_notice'?cfg.points_content:cfg.points_mute):'未开启',禁言时长:duration,
   处理结果:(cfg.recall?'已撤回消息并':'已')+'禁言 '+duration,
   处罚提示:cfg.points_enabled?'近 '+cfg.points_hours+' 小时累计 '+cfg.points_content+' 分。':cfg.punish&&cfg.repeat>1?'一分钟内累计 '+cfg.repeat+' 次将按群规处理。':''}
  bubble.replaceChildren()
  let mentioned=false,rulesShown=false
  const sample=(s,k)=>{
   for(const part of s.trim().split(/(\{[^{}\r\n]+\})/g)){
    const v=part.slice(1,-1)
    if(!part.startsWith('{')||!state.notice_variables[k].includes(v))bubble.append(part)
    else if(v==='群规'){
     if(!rulesShown)bubble.append(cfg.group_rules?.trim()||'请查看本群公告。')
     rulesShown=true
    }else if(v==='提及'&&!mentioned){bubble.append(node('span','@小明'));mentioned=true}
    else bubble.append(String(v==='提及'?vars.昵称:vars[v]))
   }
  }
  if(key==='newcomer_notice'&&noticeActive(cfg,'welcome')){sample(cfg.welcome,'welcome');bubble.append('\n')}
  sample(message.value,key)
  if(!bubble.textContent)bubble.textContent='填写文案后可在此预览'
 }
 enabled.oninput=()=>{
  draft[flag]=enabled.checked
  if(enabled.checked&&!message.value.trim())message.value=preset
  if(enabled.checked&&message.value!==config()[key])draft[key]=message.value
  update();changes()
 }
 message.oninput=()=>{
  draft[key]=message.value
  draft[flag]=enabled.checked
  update();changes()
 }
 update()
}
function pointsGuide(){
 const cfg={...defaults(),...draft},local=scope!=='*'
 const guide=$('pointsGuide')||node('div','','route-guide')
 guide.id='pointsGuide'
 const stages=node('div','','point-steps')
 stages.append(pair('先提醒','低于 '+cfg.points_mute+' 分'),pair(cfg.punish?'按设置禁言':'仅记录','从 '+cfg.points_mute+' 分起'),pair('先复核','达到 '+cfg.points_review+' 分'))
 guide.replaceChildren(node('h3',cfg.points_enabled?'近 '+cfg.points_hours+' 小时累计':'当前按一分钟内的触发次数处理'),stages)
 if(!cfg.points_enabled)guide.append(node('p','下方阶段会在开启积分后生效。已有观察记录不会补记积分。'))
 if(!cfg.punish)guide.append(node('p','自动处罚已关闭，开启积分也不会自动禁言。'))
 if(!noticeActive(cfg,'warning_notice'))guide.append(node('p','未设置群内违规提醒，低于门槛时只会记录。'))
 if(local&&(!cfg.message_human||(!cfg.review_group&&!cfg.review_users?.length)))guide.append(node('p','尚未开启群消息人工复核或未指定接收人，达到复核门槛将暂缓本次处理。'))
 if(local){
  const gid=scope.split(':')[1]
  guide.append(node('p','在审核群 @机器人 违规记录 '+gid+' 成员QQ，确认误判后发「纠正误判 '+gid+' 违规编号」。审核私聊可直接发指令。只修正记录，不会自动解除禁言。'))
  guide.append(button('审核通知',()=>openSection(scope,'审核通知')),button('处罚与限流',()=>openSection(scope,'行为检测')))
 }
 if(!guide.isConnected)$('fields').prepend(guide)
}
function fields(){
 const data=state.groups[scope]
 $('categories').hidden=page==='notices'
 $('settings').querySelector('details.box').hidden=page==='notices'
 $('settings').classList.toggle('notice-page',page==='notices')
 if(page==='notices'){noticeEditor();changes();return}
 $('versions').replaceChildren(new Option('历史版本预览',''))
 for(const [rev] of data.history)$('versions').add(new Option('版本 '+rev,rev))
 $('reset').hidden=scope==='*'
 $('revision').textContent='版本 '+data.rev
 $('sectionName').textContent=sections[section][0]
 $('categories').replaceChildren(...sections.map(([title],i)=>button(title,()=>{section=i;render()},i===section?'active':'')))
 if(scope!=='*')$('categories').append(button('通知设置',()=>change(scope,'notices'),'link'))
 $('fields').replaceChildren()
 if(sections[section][0]==='规则模板'){ruleTemplateEditor();changes();return}
 if(sections[section][0]==='审核通知'){
  const guide=node('div','','route-guide')
  if(scope==='*'){
   guide.append(node('h3','审核通知需要逐群设置'),node('p','请从上方下拉框或左侧列表选择具体群。审核群和接收人不从模板继承。'))
   for(const k of keys())guide.append(button(groupName(k),()=>openRoute(k)))
   $('fields').append(guide);changes();return
  }
  guide.append(node('h3','审核在 QQ 完成 · 来源群 '+scope.split(':')[1]),node('p','群消息复核、入群申请、成员申诉和高风险操作可同时通知审核群与多个 QQ。群内先 @机器人，私聊直接回复。只有原群群主或管理员可以处理。'))
  const choices=picker('选择独立审核群',{},'')
  choices.id='routeChoices';guide.append(choices)
  $('fields').append(guide)
  reviewChoices()
 }
 const [category,base,scene]=sections[section]
 if(category==='违规积分')pointsGuide()
 if(category==='固定规则')fixedEditor()
 const until=data.paused_until
 if(until>Date.now()/1000)$('fields').prepend(node('div','消息处罚已暂停，预计 '+new Date(until*1000).toLocaleString('zh-CN')+' 恢复','route-guide'))
 const active=category==='内容审核'?contentScene:scene
 let fieldsList=base.split(' ').filter(Boolean)
 if(category==='内容审核'){
  const tabs=node('div','','actions')
  for(const k of ['join','card','title','appeal','friend'])tabs.append(button(scenes[k]||'好友申请',()=>{contentScene=k;fields()},active===k?'primary':''))
  $('fields').append(tabs)
  fieldsList=active==='join'?'join_mode join_allow join_deny join_block join_attempts join_level leave_review newcomer join_llm_rules'.split(' '):active==='friend'?[]:['enabled','allow','deny','llm_rules'].map(x=>active+'_'+x)
 }
 const helpText={
 message:'先检查免检、违禁词与行为规则。普通消息仅对预筛词命中的文本做语义判断。检查全部文本可能显著增加用量和通知。',
 join:'规则优先模式先查名单与回答，未命中再匹配模型。自动放行仍检查等级，退群再入可强制复核。',
 card:'仅检查由本插件发起的名片修改，QQ 内直接修改不在此范围。复核通过后重新核实权限。',
 title:'内容审核通过仍需另一位管理员批准。关闭内容检查时仍保留操作审批。',
 appeal:'仅判断是否受理，受理后交由管理员复核，不会自动解除处罚。',
 friend:'好友申请属于机器人账号。请在 AstrBot 插件配置的 friend_* 项设置。审核由机器人管理员通过 QQ 私聊操作。',
 command:'按权限检查标准命令。未知动词需明确 @目标，LLM 仅建议禁言或解禁写法。踢人、拉黑、设管理员、批量清理等始终需要审批。'
 }
 const guideText=helpText[active]||({'行为检测':'刷屏、重复消息和宵禁按数值判断，不调用模型。重复发言按同一成员相邻两次的间隔计算，重启后重新计数。','默认处理策略':'各场景的默认方式在对应页设置。跳过关闭的层。模型异常默认优先转人工，无法转交时忽略。通知失败和超时不会自动执行。'})[category]
 if(guideText){
  const guide=node('div','','route-guide')
  guide.append(node('p',guideText))
  if(sceneKeys[active]){
   const more=node('details');more.append(node('summary','规则顺序与配置说明'),node('p','硬规则 → LLM 匹配 → QQ 人工复核。匹配即结束，关闭人工或无接收人时使用默认方式。'));guide.append(more)
   if(active!=='command')more.append(node('p','模型规则每行一条，以「允许：」或「拒绝：」开头。需配置 fallback_provider、semantic_groups。'))
   fieldsList.push(...sceneKeys[active])
  }
  $('fields').append(guide)
 }
 for(const key of fieldsList){
  const title=labels[key],v=draft[key]??defaults()[key]
   if(v===undefined)continue
  const row=node('div','','field'),label=node('label',hints[key]?title.replace(/（.*?）/g,''):title),id='field-'+key
  label.htmlFor=id
  if(hints[key])label.append(node('small',hints[key]))
  const el=node((['join_mode','period'].includes(key)||choices[key]||key.endsWith('_default'))?'select':(Array.isArray(v)||key==='llm_rules')?'textarea':'input')
  el.id=id;el.name=key;el.setAttribute('aria-label',title)
  if(choices[key])for(const [id,name] of Object.entries(choices[key]))el.add(new Option(name,id))
  if(key.endsWith('_default'))for(const [id,name] of Object.entries({allow:'放行',deny:'拒绝',ignore:'忽略'}))el.add(new Option(name,id))
  if(key==='join_mode')for(const [id,name] of Object.entries({off:'关闭',manual:'人工审批',rules:'固定规则优先'}))el.add(new Option(name,id))
  if(key==='period')for(const period of ['日','昨日','周','月','年','总'])el.add(new Option(period+'榜',period))
  if(typeof v==='boolean'){el.type='checkbox';el.checked=v;el.setAttribute('role','switch')}
  else{
   if(typeof v==='number'){el.type='number';el.min=0}
   if(key==='llm_rules')el.placeholder='允许：讨论游戏内的交易机制\n拒绝：诱导私下转账购买账号'
   if(key==='join_llm_rules')el.placeholder='允许：说明自己是来交流方舟攻略的玩家\n拒绝：表明是来发布商业推广的'
   if(key==='report_at')el.type='time'
   if(key==='review_group')el.placeholder='例如 888900，留空不发群消息'
  if(key==='review_users')el.placeholder='100001\n100002'
  if(key==='night')el.placeholder='23:00-06:00'
   el.value=Array.isArray(v)?v.join('\n'):v
  }
  row.append(label,el)
  function origin(){
   if(row.children.length>2)row.children[2].remove()
   if(key.startsWith('review_')){row.append(node('span','仅本群'));return}
   row.append(scope==='*'?node('span','默认值'):key in draft?button('恢复继承',()=>{delete draft[key];fields()},'link'):node('span','继承模板'))
  }
  el.oninput=()=>{
   draft[key]=typeof v==='boolean'?el.checked:typeof v==='number'?Number(el.value):Array.isArray(v)?el.value.split('\n').map(x=>x.trim()).filter(Boolean):el.value
   origin();changes()
   if(category==='违规积分')pointsGuide()
  }
  origin();$('fields').append(row)
 }
 if(sections[section][0]==='审核通知'){
  const help=node('div','','route-guide')
  help.append(node('h3','QQ 回复示例'),node('p','协议返回消息编号时，可引用通知直接回复「批准」「拒绝」「忽略」。审核群：@机器人 批准 编号　　私聊：拒绝 编号　　申诉：处理申诉 编号'),node('p','批准、拒绝、忽略在 15 分钟内有效，申诉复核限 24 小时。高风险操作不能自批。请仅使用内部管理群，群内所有成员都能看到通知。'),node('p','未设置接收人时使用场景默认方式。投递失败不会把审核内容发回原群。模拟模式不推送。入群审核还需配置自动操作授权。'))
  $('fields').append(help)
 }
 changes()
}
function render(){
 if(page==='notices'&&scope==='*'&&keys().length&&!dirty){
  scope=keys()[0];draft={...state.groups[scope].values}
 }
 $('mode').textContent=state.stop?'全局急停':state.simulate?'全局模拟':'全局允许执行'
 $('mode').className=state.stop?'red':state.simulate?'amber':'green'
 $('crumb').textContent=pages[page]
 if(page==='test'){testForm();$('useModel').checked=false}
 $('title').textContent=page==='home'?'群管概览':page==='settings'?'规则中心':pages[page]
 $('sub').textContent=({
  dashboard:'群主或管理员可在本群发送「@机器人 群聊统计」或「@机器人 群聊统计 30天」查看同款图片。',
  directory:'每群选择一个机器人。关闭管理后保留规则和统计。',
  notices:scope==='*'?'每个群单独设置通知，默认关闭。':'当前群 '+scope.split(':')[1]+' · 机器人 '+scope.split(':')[0]+'。所有修改仅对本群生效。',
  home:'查看群组状态、审核通知与近期操作',
  settings:scope==='*'?'编辑默认模板。保存后，跟随模板的群组将同步更新。':sections[section][0]==='规则模板'?'引用后可继续逐条调整，保存只影响当前群。':'仅保存本群修改的字段，未修改项跟随默认模板。',

  test:'按当前表单预览硬规则、LLM 判断和 QQ 复核。默认不调用模型。入群使用已记录的申请次数和退群状态，等级需由 QQ 确认。',
  audit:'每群展示最近 50 条处理记录和 30 条自动规则记录。'
 })[page]
 $('scope').replaceChildren(new Option(['settings','test'].includes(page)?'默认模板':'全部群组','*'))
 for(const k of keys()){
  const [bot,gid]=k.split(':')
  const label=state.groups[k].name?groupName(k)+' · '+gid:groupName(k)
  $('scope').add(new Option(label+' · 机器人 '+bot,k))
 }
 if(['dashboard','notices'].includes(page)&&keys().length)$('scope').remove(0)
 $('scope').value=scope
 for(const id of Object.keys(pages))if(id!=='notices')$(id).hidden=id!==page
 if(page==='notices')$('settings').hidden=false
 $('scope').hidden=page==='directory'||(['home','notices'].includes(page)&&!keys().length)
 $('directory').hidden=page!=='directory'&&(page!=='home'||!!keys().length)
 nav()
 if(!$('directory').hidden)drawDirectory()
 if(page==='dashboard')drawDashboard()
 if(page==='home')home()
 if(page==='settings'||page==='notices')fields()

 if(page==='audit')audit()
 trialId++;$('result').textContent=''
}
let days=7, chartRequest=0
$('week').onclick=()=>{days=7;drawDashboard()}
$('month').onclick=()=>{days=30;drawDashboard()}
async function drawDashboard(){
 const id=++chartRequest, chart=$('chart'), link=$('download')
 link.hidden=true;link.removeAttribute('href')
 $('week').classList.toggle('primary',days===7)
 $('month').classList.toggle('primary',days===30)
 if(scope==='*'){chart.textContent='暂无可查看的群组';return}
 if(!state.groups[scope].effective.stats){
  chart.replaceChildren(node('p','本群未开启发言统计。开启后开始记录，无法补录历史消息。'),button('前往发言统计设置',()=>{section=sections.findIndex(s=>s[0]==='发言统计');change(scope,'settings')}))
  return
 }
 chart.textContent='正在生成统计图…'
 try{
  const data=await api.apiPost('action',{action:'dashboard',scope,days})
  if(id!==chartRequest||page!=='dashboard')return
  if(!data.png){chart.textContent=data.text;return}
  const img=new Image()
  img.src='data:image/png;base64,'+data.png;img.alt=data.text
  chart.replaceChildren(img)
  link.href=img.src;link.download='群聊统计-'+scope.split(':')[1]+'-'+days+'天.png';link.hidden=false
 }catch{if(id===chartRequest)chart.textContent='生成失败，请刷新后重试'}
}
async function refresh(preserve=false){
 if(busy)return
 if(!preserve&&dirty&&!confirm('刷新将放弃未保存的修改，继续？'))return
 const next=await api.apiGet('state')
 if(preserve&&dirty){
  if(next.groups[scope]?.rev!==state.groups[scope].rev){note('配置已变化，请先处理未保存的修改');return}
 }else{
  if(!next.groups[scope])scope=page==='dashboard'?Object.keys(next.groups).find(k=>k!=='*')||'*':'*'
  draft={...next.groups[scope].values};dirty=false
 }
 state=next;render()
}
$('scope').onchange=()=>change($('scope').value)
$('refresh').append(icon('refresh'));$('sync').append(icon('plus'));$('rescan').prepend(icon('refresh'))
document.querySelector('.search').prepend(icon('search'))
$('refresh').onclick=run(async()=>{await refresh();if(!dirty)await scan(true)});$('search').oninput=list
$('sync').onclick=run(()=>{if(state)change(scope,'directory')})
$('rescan').onclick=run(()=>scan(true))
$('discard').onclick=()=>{if(!confirm('撤销当前范围内所有未保存的修改？'))return;draft={...state.groups[scope].values};fields()}
function validateDraft(){
 const bounds={flood:[0,100],duplicate_limit:[0,100],window:[1,600],seconds:[1,3600],repeat:[1,10],fuse_limit:[1,3],fuse_minutes:[1,60],newcomer:[0,3600],join_level:[0,200],join_attempts:[0,100],milestone:[0,100000],votes:[0,100]}
 function invalid(key,msg){
  const isNotice=key==='notice_cooldown'||Object.hasOwn(noticeKinds,key)
  const i=sections.findIndex(s=>s[1].split(' ').includes(key))
  if(isNotice){
   if(key!=='notice_cooldown')noticeKind=key
   page='notices'
  }else if(i!==-1)section=i
  else{
   section=sections.findIndex(s=>s[0]==='内容审核')
   contentScene=['card','appeal','title'].includes(key.split('_')[0])?key.split('_')[0]:'join'
  }
  if(!isNotice)page='settings'
  render()
  const input=$('field-'+key)
  if(input){
   const holder=input.closest('.field,.notice-editor,.notice-option,.pack-preview')||input.parentElement
   input.setAttribute('aria-invalid','true')
   holder.append(node('p',msg,'field-error'))
   input.focus({preventScroll:true});input.scrollIntoView({block:'center'})
   input.addEventListener('input',()=>{input.removeAttribute('aria-invalid');holder.querySelector('.field-error')?.remove()},{once:true})
  }else note(msg)
  return false
 }
 bounds.notice_cooldown=[5,300]
 Object.assign(bounds,{points_hours:[1,720],points_content:[1,100],points_behavior:[1,100],points_mute:[1,999],points_review:[2,1000],review_reminder:[0,14]})
 const cfg={...defaults(),...draft}
 if(cfg.points_review<=cfg.points_mute)return invalid('points_review','复核门槛须高于禁言门槛')
 for(const [key,value] of Object.entries(draft)){
  if(key==='group_rules'&&Array.from(value).length>300)return invalid(key,'公开群规最多 300 字')
  if(Object.hasOwn(noticeKinds,key)){
   if(Array.from(value).length>300)return invalid(key,'文案最多 300 字')
   if(!value.trim()&&draft[key+'_enabled']===true)return invalid(key,'请填写文案或关闭该通知')
  }
  if(bounds[key]){
   const [lo,hi]=bounds[key]
   if(!Number.isInteger(value)||value<lo||value>hi)return invalid(key,'请输入 '+lo+' 至 '+hi+' 之间的整数')
  }
  if(key.endsWith('llm_rules')&&(value.length>12||value.some(rule=>!/^(允许|拒绝)[：:]\s*\S/.test(rule))))return invalid(key,'每行以「允许：」或「拒绝：」开头，最多 12 条')
  if(key==='night'&&value&&!/^(?:[01]\d|2[0-3]):[0-5]\d-(?:[01]\d|2[0-3]):[0-5]\d$/.test(value))return invalid(key,'请按 23:00-06:00 的格式填写时间段')
  if(Array.isArray(value)&&key!=='fixed_rules'&&(value.length>200||value.some(s=>Array.from(s).length>80)))return invalid(key,'每行最多 80 字，最多 200 行')
 }
 return true
}
$('save').onclick=run(async()=>{
 if(!dirty||busy)return
 if(!validateDraft())return
 if(fixedError(fixedRows()))return note(fixedError(fixedRows()))
 const [bot,gid]=scope.split(':')
 const dest=draft.review_group?.trim(),users=draft.review_users||[]
 if(dest===gid&&gid) return note('不能使用原群作为审核群')
 if(users.includes(bot)||users.length>20||new Set(users).size!==users.length||[...users,...(dest?[dest]:[])].some(v=>!/^[1-9][0-9]{4,11}$/.test(v)))return note('请检查审核群号和 QQ 号，最多 20 个不同接收人')
 if(draft.review_group!==undefined)draft.review_group=dest
 busy=true;changes();$('settings').inert=true
 try{
  const out=await api.apiPost('action',{action:'save',scope,rev:state.groups[scope].rev,values:draft})
  if(out.error)return note(out.error)
  state=out
  draft={...state.groups[scope].values};dirty=false;render();note('保存成功')
 }finally{busy=false;$('settings').inert=false;changes()}
})
$('back').onclick=()=>change(scope,'settings')
function testForm(){
 for(const id of ['count','clock','streak'])$(id).closest('label').hidden=$('scenario').value!=='message'
 $('back').textContent=dirty?'返回规则中心 · 有未保存修改':'返回规则中心'
 trialId++;$('result').replaceChildren()
}
$('test').addEventListener('input',testForm)
$('run').onclick=run(async()=>{
 const kind=$('scenario').value
 if(!/^[1-9][0-9]{0,11}$/.test($('actor').value.trim())){note('请填写有效的发言人 QQ');$('actor').focus();return}
 $('result').textContent='正在校验…'
 const request=++trialId
 $('run').disabled=true
 try{
 const r=await api.apiPost('action',{action:'test',scope,kind,streak:$('streak').value,use_model:$('useModel').checked,values:{...defaults(),...draft},actor:$('actor').value.trim(),text:$('text').value,count:$('count').value,clock:$('clock').value})
 if(request!==trialId)return
 const fixed=r.basis||(r.hits?.length?r.hits[0]:kind==='join'?({off:'入群审核关闭',manual:'转下一层',pass:'允许入群',reject:'拒绝入群'})[r.join]:tr(r.rule))
 $('result').replaceChildren(...[["01  硬规则",fixed],["02  LLM 判断",r.model],["03  后续处理",r.human]].map(([title,value])=>{
  const item=node('div');item.append(node('b',title),node('p',value));return item
 }))
 if(r.hits?.length>1)$('result').append(node('div','以下条件也匹配，因优先级较低未执行：'+r.hits.slice(1).join('；'),'full'))
 }catch(e){if(request!==trialId)return;$('result').textContent='试跑失败，请检查输入和配置';throw e}
 finally{$('run').disabled=false}
})
function preview(obj){
 if(!obj||typeof obj!=='object'||Array.isArray(obj)||Object.keys(obj).some(k=>!Object.hasOwn(labels,k)))throw Error('配置格式无效')
 for(const [k,v] of Object.entries(obj)){
  if(typeof v!==typeof defaults()[k]||Array.isArray(v)!==Array.isArray(defaults()[k]))throw Error('配置类型错误：'+labels[k])
 }
 if(scope==='*'&&Object.keys(obj).some(noticeField))throw Error('含群内通知的配置请切换到具体群后再导入')
 if(scope==='*'&&(obj.review_group||obj.review_users?.length||obj.review_reminder||obj.review_role_watch))throw Error('请单独设置每个群的审核通知')
 if(obj.fixed_rules&&fixedError(obj.fixed_rules))throw Error(fixedError(obj.fixed_rules))
 draft={...obj};fields();note('预览中，保存后生效')
}
$('reset').onclick=run(()=>preview(Object.fromEntries(Object.entries(draft).filter(([k])=>noticeField(k)||k.startsWith('review_')))))
$('versions').onchange=run(()=>{const entry=state.groups[scope].history.find(x=>String(x[0])===$('versions').value);if(entry)preview(entry[1])})
$('export').onclick=()=>{const a=node('a','');a.download='group-settings.json';a.href=URL.createObjectURL(new Blob([JSON.stringify(draft,null,2)]));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}
$('importBtn').onclick=()=>{$('import').value='';$('import').click()}
$('import').onchange=run(async()=>{const f=$('import').files[0];if(!f||f.size>65536)throw Error('请选择 64KB 内的配置文件');const data=JSON.parse(await f.text())
 if(data.default&&Object.hasOwn(data.default,'join_switch')){
  const old=data.default,out={punish:false,join_mode:old.join_switch?'manual':'off'}
  for(const [from,to] of Object.entries({join_min_level:'join_level',join_max_time:'join_attempts',join_accept_words:'join_allow',join_reject_words:'join_deny',custom_ban_words:'words',block_ids:'join_block',join_welcome:'welcome',leave_notify:'farewell'})){
   const v=old[from]
   if(Array.isArray(v))out[to]=v.map(String)
   else if(typeof v===typeof state.groups['*'].effective[to])out[to]=v
  }
  preview(out);note('旧配置预览 · 仅映射兼容字段，自动处罚关闭，入群须人工复核')
 }else preview(data)})

window.addEventListener('beforeunload',event=>{if(dirty){event.preventDefault();event.returnValue=''}})

run(async()=>{
 for(let i=0;i<60&&!api;i++){api=window.AstrBotPluginView||window.AstrBotPluginPage;if(!api)await new Promise(r=>setTimeout(r,100))}
 if(!api)throw Error('请在 AstrBot 插件页打开')
 if(api.ready)await api.ready()
 await refresh()
 if(location.hash==='#directory')change('*','directory')
 if(location.hash==='#notices')change(keys()[0]||'*','notices')
 if(location.hash==='#templates')openSection(keys()[0]||'*','规则模板')
 run(()=>scan(false))()
 if(location.hash==='#dashboard')change(scope,'dashboard')
 if(location.hash==='#fixed'){change(keys()[0]||'*','settings');section=sections.findIndex(s=>s[0]==='固定规则');fields()}
 if(location.hash==='#rules')change(keys()[0]||'*','settings')
 if(location.hash==='#test')change(keys()[0]||'*','test')
})()
