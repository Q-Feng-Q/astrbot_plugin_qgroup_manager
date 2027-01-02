import {adminCard} from './admins.js'
import {createReviewTexts} from './review-texts.js'
import {createRuntime} from './runtime.js'
import {createHealth} from './health.js'
import {createDashboard} from './stats.js'
import {createDraftPanel, reconcile, trackDraft} from './drafts.js'

const labels={fixed_rules:'固定规则',fuse_limit:'每分钟处罚上限',fuse_minutes:'暂停分钟数',llm_all:'检查全部文本',llm_rules:'群消息 LLM 规则',join_llm_rules:'入群 LLM 规则',review_group:'审核群号',review_users:'审核 QQ',builtin:'内置广告词检查',recall:'处罚时尝试撤回原消息',escalate:'24 小时内重复违规加倍',join_level:'自动通过最低等级',join_attempts:'24 小时申请次数上限（0 关闭）',newcomer:'新人禁言秒数（0 关闭）',join_block:'拒绝入群 QQ（每行一个）',leave_review:'退群后再入需复核',votes:'投票门槛（0 关闭）',report_at:'榜单推送时间 HH:MM',period:'榜单周期（昨日、日周月年总）',stats:'发言统计',milestone:'每日里程碑间隔（0 关闭）',words:'违禁词（每行一个）',exempt:'免检 QQ（每行一个）',flood:'刷屏条数（0 关闭）',window:'统计窗口秒数',night:'宵禁 23:00-06:00',repeat:'一分钟内触发次数',seconds:'禁言秒数',punish:'启用自动处罚',join_mode:'入群审核',join_allow:'通过回答（完全一致）',join_deny:'拒绝词（包含）',welcome:'欢迎语（{qq} 为群员）',farewell:'退群提示'}
const $=id=>document.getElementById(id)
function node(tag,text='',cls=''){
 const e=document.createElement(tag);e.className=cls;e.textContent=text;return e
}
const paths={
 pause:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 8v8m6-8v8',play:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M10 8l6 4-6 4z',
 download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
 send:'M21 3 3 10l7 3 3 8 8-18zm-11 10L21 3',
 calendar:'M4 5h16v16H4z M4 10h16M8 3v4m8-4v4M8 14h2m4 0h2m-8 3h2',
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
paths.library=paths.folder
paths.reviewTexts='M4 4h16v11H9l-5 5V4zM8 8h8M8 11h5'
const pages={home:'工作台',directory:'群聊管理',dashboard:'群聊统计',library:'通用模板库',reviewTexts:'审核文案',audit:'操作审计'}
const noticeKinds={
 welcome:['入群欢迎','成员实际入群后发送，可以引用本群群规。','add'],
 farewell:['退群提示','离群后无法提及该成员，查不到昵称时使用 QQ 号。','users'],
 newcomer_notice:['新人禁言','新人禁言成功后发送。已开启欢迎语时合为一条。','clock'],
 warning_notice:['违规警告','未达到处罚次数时提醒，也可单独开启警告。仅记录模式不提醒。','chat'],
 penalty_notice:['处罚结果','仅在处罚成功后发送。用「处理结果」显示实际撤回和禁言情况。','shield']
}
for(const [key,[name]] of Object.entries(noticeKinds)){
 labels[key]=name+'文案';labels[key+'_enabled']=name+'开关'
}
Object.assign(labels,{notice_cooldown:'警告合并间隔',join_result_notice:'入群审核结果回执',group_rules:'公开群规'})
Object.assign(labels,{report_image:'推送图片榜单',model_limit:'每日模型次数上限',model_cache_seconds:'重复消息复用秒数',debug_mode:'调试模式',review_mode:'群通知位置'})
const scenes={message:'群消息',join:'入群申请',card:'群名片',title:'头衔',appeal:'申诉',command:'未知管理动词'}
for(const [key,title] of Object.entries(scenes)){
 for(const [suffix,caption] of Object.entries({model:'LLM 匹配',human:'QQ 人工复核',default:'默认方式'})){
  const id=key+'_'+suffix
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
const sections=['入群规则','内容审核','审核通知','群管理']
const modeOptions={current:'本群',custom:'指定群',none:'不发群聊'}
choices.review_mode={...modeOptions,auto:'自动判断'}
const hints={fuse_limit:'同群一分钟内最多 1 至 3 次消息处罚。超出后暂停消息撤回和禁言，并通知审核会话。',fuse_minutes:'1 至 60 分钟，到期自动恢复。',card_default:'放行只允许本次名片修改，仍须通过权限校验。',title_default:'管理员设置头衔仍检查身份。成员发起的申请需要管理员处理。',appeal_default:'放行表示受理后转交管理员，不自动解禁。',command_default:'放行仅提示标准命令，不直接执行。',message_default:'拒绝会按处罚设置处理。',join_default:'放行会尝试同意申请，请谨慎设置。',llm_all:'关闭时仅检查含预筛词的群消息。开启后检查所有未命中硬规则的文本，可能增加模型费用与审核通知。',llm_rules:'每行一条，最多 12 条。允许则放行，拒绝按消息防护设置处理。',join_llm_rules:'仅规则优先模式生效。允许仍需满足等级门槛，拒绝将直接拒绝申请。',review_group:'请输入一个独立的管理群号，机器人需要加入该群。',review_users:'每行一个 QQ 号，最多 20 人。只通知来源群群主、群管理员、机器人管理员或 AstrBot 管理员。',builtin:'识别常见的引流与刷单广告',words:'每行一个，命中任意一项触发',exempt:'每行一个 QQ 号，跳过消息检查',flood:'窗口内达到此数量判定刷屏，0 关闭',window:'刷屏计数的时间范围，单位秒',night:'北京时间，支持跨日。留空关闭',punish:'需同时开放本群自动操作权限',join_mode:'优先匹配拒绝词，再核对通过回答',report_at:'北京时间，留空不推送',recall:'需单独开放消息管理权限'}
const names={update_risk:'更新高危指令授权',kick_limit:'移出人数超限',kick_paused:'移出成员暂停中',owner_resume:'群主提前恢复',not_paused:'当前未暂停',resume_kick:'恢复踢人',update_group_model:'更新本群模型',runtime_settings:'运行设置',update_runtime:'更新全局设置',update_access:'更新本群授权',paused:'处罚暂停中',tripped:'已触发熔断',repeated:'重复发言',confirmed:'已确认',content:'内容规则',default:'默认方式',selected:'已选择',unmatched:'规则未匹配',allow:'放行',deny:'拒绝',dismissed:'判定正常',notify:'审核通知',review_group:'审核群',review_user:'审核私聊',unconfigured:'未配置接收人',fixed:'硬规则',llm:'模型判断',human:'人工审批',mute:'禁言',release:'解禁',join:'入群审核',member:'查询成员',card:'修改名片',lock:'全群禁言',unlock:'解除全群禁言',kick:'踢出成员',blacklist:'拉黑',promote:'设管理员',demote:'取消管理员',notice:'发公告',everyone:'提醒全体',title:'设置头衔',query:'信息查询',review:'人工复核',authorized:'权限通过',hierarchy:'权限不足',verb:'指令识别',message:'消息分析',join_review:'入群审核',simulation:'模拟运行',waiting:'待审批',success:'已完成',simulated:'模拟通过',pending:'执行中',unconfirmed:'待核实',failed:'失败',ignored:'已忽略',expired:'已过期',skipped:'已跳过',blocked:'已拦截',rejected:'已拒绝',suggested:'已建议',observed:'仅记录',word:'命中违禁词',flood:'触发刷屏限制',clear:'未命中',night:'宵禁时段',builtin:'命中广告词',manual:'转人工审核',pass:'通过',reject:'拒绝',exempt:'免检',ignore:'忽略',limited:'已限流',counting:'累计中',protected:'受保护',semantic:'语义判断',no_match:'未匹配',invalid:'参数无效',disabled:'未启用',emergency:'急停',ambiguous:'成员重名',rename:'修改群名',upload:'上传群文件',cleanup:'清理成员',recall:'批量撤回',like:'点赞',poke:'戳一戳',unknown:'待核实'}
Object.assign(names,{stats_switch:'群聊统计开关',stats_on:'开启统计',stats_off:'关闭统计',stats_share:'发送统计图',stats_image:'群聊统计图',model_access:'本群模型授权',grant_model:'授权本群',revoke_model:'撤销授权',management:'群聊管理',enable:'开启管理',disable:'关闭管理'})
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
Object.assign(names,{grant_admin:'添加机器人管理员',revoke_admin:'移除机器人管理员',list_admins:'机器人管理员列表',joined:'已在 QQ 入群'})
names.warning_cooldown='提醒冷却中'
names.lookup_failed='群内身份查询失败'
Object.assign(names,{review_receipt:'审核回复',review_message:'群消息复核',review_join:'入群审核',review_appeal:'成员申诉',review_card:'名片审核',review_command:'指令复核',review_risk:'高风险审批',review_friend:'好友审核',interrupted:'执行中断，待核实'})
const tr=v=>Object.hasOwn(names,v)?names[v]:v
const keys=()=>Object.keys(state.groups).filter(k=>k!=='*')
const selected=()=>scope==='*'?keys():[scope]
const groupName=k=>k==='*'?'默认模板':state.groups[k].name||'群 '+k.split(':')[1]
function pair(a,b){const e=node('div');e.append(node('b',a),node('small',b));return e}
function group(k){
 const e=node('div','','pair'), [,gid]=k.split(':')
 e.append(node('div',Array.from(groupName(k))[0],'avatar '+['','purple','green','amber'][keys().indexOf(k)%4]),pair(groupName(k),gid));return e
}
let trialId=0
const drafts=new Map()
const groupView=()=>page==='settings'||page==='test'
const config=()=>({...defaults(),...draft})
const setting=key=>draft[key]??defaults()[key]
function reviewMode(v){
 if(v.review_mode&&v.review_mode!=='auto')return v.review_mode
 return v.review_group?'custom':v.review_users?.length?'none':'current'
}
function routeLabel(v){
 const mode=reviewMode(v),n=v.review_users?.length||0
 return [mode==='current'?'本群':mode==='custom'?'指定群':'',n?n+' 个 QQ':''].filter(Boolean).join(' + ')||'不推送'
}
function openSection(k,title){
 if(busy)return
 section=({'入群规则':0,'内容审核':1,'审核通知':2,'群管理':3,'固定规则':1,'消息风控':1,'发言统计':3})[title]??0
 change(k,'settings')
}
function chooseManagedGroup(where){
 const body=node('div','','rule-body group-chooser'),actions=node('div','','dialog-actions')
 const search=node('input'),list=node('div','','managed-choices')
 search.type='search';search.placeholder='搜索群名、群号或机器人 QQ'
 search.setAttribute('aria-label',search.placeholder)
 function draw(){
  const term=search.value.trim().toLowerCase()
  list.replaceChildren()
  for(const k of keys()){
   if(!(groupName(k)+k).toLowerCase().includes(term))continue
   const b=button('',()=>{dialog.close();change(k,where)})
   const info=group(k)
   info.querySelector('small').textContent+=' · 机器人 '+k.split(':')[0]
   b.append(info,icon('right'));list.append(b)
  }
  if(!list.children.length)list.append(hint('没有匹配的群聊'))
 }
 search.oninput=draw;draw()
 body.append(search,list);actions.append(button('取消',()=>dialog.close()))
 showDialog('选择群聊 · '+(where==='test'?'规则试跑':sections[section]),body,actions)
 search.focus()
}
function change(k,where=page){
 if(!state||busy)return
 $('status').hidden=true
 if(k==='*'&&['settings','test'].includes(where)&&keys().length>1)return chooseManagedGroup(where)
 if(where==='dashboard'&&k==='*')k=keys().find(key=>state.groups[key].effective.stats)||keys()[0]||'*'
 if(['settings','test'].includes(where)&&k==='*')k=keys()[0]||'*'
 if(k==='*'&&['settings','test'].includes(where))where='directory'
 if(!state.groups[k])return
 if(k!==scope){
  scope=k;draft={...(drafts.get(k)?.values||state.groups[k].values)};dirty=drafts.has(k)
  $('useModel').checked=false
  $('text').value=''
 }
 page=where;render();window.scrollTo(0,0)
}
function nav(){
 draftPanel.update()
 $('tabs').replaceChildren()
 for(const [id,title] of Object.entries(pages)){
  const b=button(title,()=>id==='library'?openLibrary():change(id==='reviewTexts'?'*':scope,id),page===id?'active':'');b.prepend(icon(id))
  if(id==='reviewTexts'){b.classList.add('text-templates-nav');b.classList.toggle('has-changes',reviewTexts.dirty())}
  b.setAttribute('aria-label',title)
  if(page===id)b.setAttribute('aria-current','page')
  $('tabs').append(b)
 }
 list()
}
function list(){
 const groups=$('groups'), mobile=$('mobileGroups')
 groups.replaceChildren()
 mobile.replaceChildren(new Option('已开启管理 · 选择群聊',''))
 mobile.hidden=!keys().length||(!groupView()&&page!=='directory')
 for(const k of keys()){
  const unread=drafts.has(k), active=groupView()&&scope===k
  const name=groupName(k)+' · '+k.split(':')[1]+(unread?' · 未保存':'')
  mobile.add(new Option(name,k))
  if(!(groupName(k)+k).toLowerCase().includes($('search').value.trim().toLowerCase()))continue
  const b=button('',()=>change(k,'settings'),active?'active':'')
  b.append(group(k));b.title=name+' · 机器人 '+k.split(':')[0]
  b.setAttribute('aria-label',b.title)
  if(active)b.setAttribute('aria-current','page')
  if(unread)b.append(node('span','',drafts.get(k).conflicts.length?'unsaved-dot conflicted':'unsaved-dot'))
  groups.append(b)
 }
 mobile.value=groupView()?scope:''
 if(!groups.children.length)groups.append(node('p',keys().length?'没有匹配的群':'尚未开启管理','empty'))
}
$('mobileGroups').onchange=()=>{if($('mobileGroups').value)change($('mobileGroups').value,'settings')}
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
function result(v){return node('span',tr(v),'tag '+({success:'green',waiting:'amber',blocked:'red',failed:'red',observed:'gray',unconfirmed:'amber',unknown:'amber',lookup_failed:'red',expired:'gray',stale:'amber',protected:'amber'}[v]||''))}
function local(utc){return new Date(utc.replace(' ','T')+'Z').toLocaleString('zh-CN',{hour12:false})}
function records(root,limit){
 root.classList.add('records')
 const data=rows('audit').sort((a,b)=>b[1].localeCompare(a[1])).slice(0,limit)
 table(root,['时间','群组','操作人','操作','目标','判定与原因','结果'],data.map(([k,t,u,v,act,r,out,decision])=>{
  let what=tr(act)
  if(out==='joined'&&act==='join')what='QQ 已通知入群'
  else if(decision&&decision!=='undecided'&&u>0&&!['grant_admin','revoke_admin'].includes(act)){
   const label=act==='message'?({pass:'违规',reject:'正常',ignore:'忽略'}[decision]||tr(decision)):tr(decision)
   what=(act==='message'?'群消息复核':what)+' · '+label
  }
  const reason=r==='review'&&u>0?'人工复核':tr(r)
  const badge=result(out)
   if(act==='message'&&out==='observed'&&r?.includes('已撤回原消息'))badge.textContent='已撤回，未禁言'
   if(act==='message'&&r?.includes('撤回结果待核实')){
    badge.textContent=out==='success'?'已禁言，撤回待核实':'撤回待核实'
    badge.className='tag amber'
   }
  const related=act.startsWith('review_')||act==='notify'||act==='reminder'||(decision&&['join','message','appeal','card','command'].includes(act))
  const issue=act.startsWith('review_')||['blocked','failed','expired','unconfirmed','unknown','lookup_failed','stale','protected','limited','tripped','paused','unconfigured'].includes(out)||/未授权撤回|撤回结果待核实|超过上限/.test(r)
  if(related&&issue)badge.dataset.reviewIssue='1'
  const actor=u===-1?'面板':u||(out==='joined'?'未获知':'系统')
  return [local(t),groupName(k),actor,what,v||'—',reason,badge]
 }))
}
const roleNames={owner:'群主',admin:'管理员',member:'普通成员',unknown:'身份待核实'}
function updateGroupRole(){
 if(page!=='settings'||scope==='*')return
 const [bot,gid]=scope.split(':'),role=roleNames[roles[scope]]||'身份待核实'
 $('sub').textContent='群号 '+gid+'　·　机器人 '+bot+'　·　'+role
 const label=$('currentRobotRole')
 if(label)label.textContent='当前机器人 QQ '+bot+' · '+role
}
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
  if(state===previous&&!drafts.size&&!busy&&!dialog.open){
   adoptState(next)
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
   if(page==='dashboard'&&!dialog.open)statsPage.draw()
   if(page==='settings'&&scope!=='*'){
    $('title').textContent=groupName(scope)
     updateGroupRole();loadRoles([scope])
    if($('routeChoices'))reviewChoices()
   }
  }
 }
}
async function loadRoles(batch){
 const current=loadingRoles
 const wanted=batch.filter(k=>Object.hasOwn(directory.entries,k)&&!roles[k]&&!current.has(k))
 if(!wanted.length||scanning)return
 for(const k of wanted)current.add(k)
 let result
 try{result=await api.apiPost('action',{action:'roles',scope:'*',scopes:wanted})}
 catch{result=null} // 单次查询失败时标为待核实，重新发现群聊后再检查。
 if(current!==loadingRoles)return
 for(const k of wanted){
  current.delete(k)
  roles[k]=Object.hasOwn(roleNames,result?.[k])?result[k]:'unknown'
 }
 if(!$('directory').hidden)drawDirectory()
 else if(page==='home')home()
 else if(page==='settings')updateGroupRole()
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
  if(on)actions.append(button('配置',()=>change(k,'settings'),'link'))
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
 if(busy||keys().some(id=>drafts.has(id)))return note('请先处理已管理群的草稿，可从顶部查看全部未保存修改。')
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
   adoptState(next)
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
  ['检查机器人范围','确认目标机器人的插件列表允许使用本插件。点击顶栏「运行设置」选择模拟或正式运行。','运行设置'],
  ['验证指令和规则','在 QQ 中提及机器人或使用已配置的文字唤醒词，发送状态指令，确认显示模拟。','@机器人 状态']
 ]){
  const step=node('li')
  step.append(node('b',title),node('p',tip),node('code',example));steps.append(step)
 }
 const actions=node('div','','setup-actions')
 actions.append(node('span','可先整理模板，开启群聊管理后在群设置中引用。'),button('通用模板库',()=>change('*','library')))
 start.append(steps,actions);root.append(start)
}
function groupIssues(k){
 const g=state.groups[k], c=g.checks||{}, v=g.effective, notes=[]
 if(g.role_check&&!['owner','admin'].includes(g.role_check[0]))notes.push('最近一次巡检发现机器人的群管理权限需要核实。')
 if((v.review_reminder||v.review_role_watch||v.points_enabled)&&!c.auto)notes.push('本群尚未授权自动操作，积分和自动提醒暂不生效。')
 if((v.review_reminder||v.review_role_watch||v.points_enabled)&&!hasRoute(k))notes.push('请先配置接收临期提醒、权限告警或积分复核的审核会话。')
 if(v.points_enabled&&!v.message_human)notes.push('群消息人工复核已关闭，达到复核积分后将暂缓本次处理。')
 if(c.policy==='conflict')notes.push('同一群配置了多个主账号，请在群聊管理中只保留一个。')
 if(c.policy==='invalid')notes.push('管理配置无效，请检查 enabled_groups、max_seconds 和 overrides。')
 if(!c.auto&&(v.join_mode!=='off'||v.punish||Object.keys(noticeKinds).some(k=>noticeActive(v,k))||v.report_at))notes.push('已配置自动规则，需先为本群开启「自动操作」。')
 if(v.recall&&!c.messages)notes.push('已开启撤回违规消息，但本群尚未授权「撤回与精华」。')
 if(!hasRoute(k)&&(v.join_result_notice||v.join_mode==='manual'||v.behavior_action==='human'||v.fixed_rules?.some(r=>r.enabled&&r.action==='human')))notes.push('请启用本群、指定群或私聊审核通知。')
 return notes
}
function showChecks(initial){
 const body=node('div','','check-body'),actions=node('div','','dialog-actions')
 const select=picker('选择检查的群',Object.fromEntries(keys().map(k=>[k,groupName(k)+' · 机器人 '+k.split(':')[0]])),initial)
 const list=node('div','','check-list')
 const health=createHealth({node,icon,button,dialog,post:body=>api.apiPost('action',body),
  readSaved:()=>api.apiGet('state'),adoptSaved:(next,k)=>{
   if(!next.groups?.[k]){
    dialog.close();adoptState(next);render();note('本群管理范围已变化，请重新选择群聊。');return
   }
   adoptState(next);render();draw(false)
  },onRole:(k,role)=>{
  roles[k]=role
  if(page==='settings'&&scope===k)updateGroupRole()
 }})
 function draw(query=true){
  const k=select.value,g=state.groups[k],c=g.checks||{},v=g.effective,global=state.checks||{}
  list.replaceChildren()
  const add=(title,mode,detail,tone='gray',go)=>{
   const row=node('div','','check-row')
   row.append(pair(title,detail),node('span',mode,'pill '+tone))
    if(go){
     const edit=button('设置',()=>{dialog.close();return typeof go==='function'?go():openSection(k,go)},'link')
     edit.setAttribute('aria-label','设置'+title);row.append(edit)
    }
   list.append(row)
  }
  const blocked=groupIssues(k)
  if(query)health.run(k)
  if(v.review_role_watch){
   const [role,stamp]=g.role_check||[]
   const title=({offline:'连接不可用',missing:'未发现群聊'})[role]||roleNames[role]||'等待检查'
   add('群内权限巡检',title,stamp?'最近检查 · '+new Date(stamp*1000).toLocaleString('zh-CN'):'取得自动操作授权且处于实际执行模式时定期检查。',['owner','admin'].includes(role)?'green':'amber','审核通知')
  }
  for(const note of blocked)list.append(node('div',note,'check-warning'))
  const paused=c.policy!=='enabled'||state.stop
  add('管理指令',paused?'已暂停':!global.commands?'关闭':c.message_simulated?'禁言模拟':'已开放',
   state.stop?'全局急停中。可在顶栏「运行设置」选择模拟或正式运行。':
    paused?'请先修复管理范围或授权配置。':!global.commands?'群管理指令已关闭，统计与自动规则独立运行。':'实际执行仍需对应操作授权和 QQ 群权限。',paused?'red':!global.commands?'gray':c.message_simulated?'amber':'green',()=>runtime.open(k))
  const granted=[c.auto&&'自动操作',c.semantic&&'模型判断',c.messages&&'撤回与精华'].filter(Boolean)
  add('本群授权',granted.length+' / 3',granted.length?'已授权 '+granted.join('、')+'。':'按需单独授予权限，开启管理不会自动授权。',granted.length?'green':'gray',()=>runtime.open(k,'access'))
  const total=v.fixed_rules.filter(r=>r.enabled).length
  add('固定规则',total+' 条启用','优先检查硬规则，命中后跳过模型判断。',total?'green':'gray',total&&v.fixed_rules.every(r=>!r.enabled||r.scene==='join')?'入群规则':'固定规则')
  const modelIssues=modelProblems(k,v,'message')
  const modelSetup=!c.provider||c.provider_loaded===false||!c.semantic||!global.budget||(!global.triggers&&!v.llm_all)
  const modelSource=c.custom_provider?'本群独立模型':'跟随默认模型'
  const modelSummary=modelIssues.length?modelIssues.slice(1).map(item=>item.name).join('、')||modelIssues[0].reason:modelSource+' · 每天最多 '+dailyLimit(v)+' 次'
  add('群消息 LLM',modelIssues[0]?.name||'已配置',modelSummary,modelIssues.length?'amber':'green',modelSetup?()=>runtime.open(k,'provider'):'内容审核')
  const pending=paused||!c.auto||c.join_simulated
  add('入群审核',v.join_mode==='off'?'关闭':pending?'不执行':v.join_mode==='rules'?'规则优先':'人工审核',
    v.join_mode==='off'?'申请保留在 QQ 处理。':!c.auto?'本群缺少自动操作授权。':pending?'当前不会自动通过、拒绝或投递入群申请。':'入群申请仍受本群等级和次数限制。',v.join_mode==='off'?'gray':pending?'amber':'green','入群规则')
  add('QQ 审核通知',hasRoute(k)?'已配置':'未配置',hasRoute(k)?routeLabel(v)+'。实际投递受场景授权和模拟开关限制。':'每个群单独设置接收人，审核只在 QQ 进行。',hasRoute(k)?'green':'gray','审核通知')
  add('发言统计',!v.stats?'关闭':paused?'已暂停':'开启','只统计启用期间收到的消息，不补录历史。',!v.stats?'gray':paused?'amber':'green','发言统计')
 }
 select.onchange=()=>draw()
 body.append(select,health.box,list)
 actions.append(node('small','只读查询，不发消息或调用模型。'),button('完成',()=>dialog.close(),'primary'))
 draw();showDialog('配置检查',body,actions)
}
function openStatsSetting(k){
 openSection(k,'发言统计')
 $('field-stats')?.closest('.config-card')?.scrollIntoView({block:'center'})
}
function todayBoard(k){
 if(!state.groups[k]?.effective.stats)return openStatsSetting(k)
 statsPage.today()
 change(k,'dashboard')
}
function home(){
 const root=$('home');root.replaceChildren()
 if(state.stop||state.simulate)root.append(runtime.banner(state))
 const invalid=state.checks?.invalid||[]
 if(invalid.length){
  const warning=node('div','','check-warning')
  const rows=invalid[0]?'第 '+invalid.slice(0,6).join('、')+' 行'+(invalid.length>6?'等':''):'列表'
  warning.append(node('b','管理范围配置无效'),node('p','enabled_groups '+rows+'格式有误。每行应为 机器人QQ:群号，修复前群管理暂停。'))
  root.append(warning)
 }
 if(state.checks?.auto_invalid?.length){
  const invalid=state.checks.auto_invalid
  const where=invalid[0]?'第 '+invalid.slice(0,6).join('、')+' 行':'格式'
  const warning=node('div','','check-warning')
  warning.append(node('b','自动操作名单需要检查'),node('p','auto_groups '+where+'无效。请使用列表，每项填写机器人 QQ 和群号，例如 10001:12345。无效项不授权。'))
  root.append(warning)
 }
 if(!keys().length){onboarding(root);return}
 const stats=node('div','','stats')
 const managed=selected()
 const tracked=managed.filter(k=>state.groups[k].effective.stats)
 const messages=tracked.reduce((sum,k)=>sum+(state.groups[k].today_speech||0),0)
 const busiest=tracked.reduce((best,k)=>!best||state.groups[k].today_speech>state.groups[best].today_speech?k:best,null)
 const routes=managed.filter(k=>hasRoute(k)).length
 const today=new Date(Date.now()+28800000).toISOString().slice(0,10)
 const models=rows('models').filter(r=>r[1]===today).reduce((sum,r)=>sum+r[3],0)
 for(const [title,n,img,tone,dest] of [
  ['管理群组',managed.length,'users','','directory'],['今日发言',tracked.length?messages:null,'dashboard','amber','today'],
  ['今日规则命中',managed.reduce((sum,k)=>sum+(state.groups[k].today_rules??0),0),'shield','green','audit'],
 ['今日模型调用',models,'spark','purple','audit']]){
  const b=button('',()=>dest==='today'?todayBoard(busiest||managed[0]):change(scope,dest),'stat')
  const label=node('div'),amount=node('strong',n===null?'未开启':n.toLocaleString('zh-CN'))
  if(n===null||n>=100000)amount.className='long-number'
  if(dest==='today'){
   b.classList.add('speech-total')
   b.title=tracked.length?'合计 '+tracked.length+' 个群，点击查看各群日榜':'选择本群，开启发言统计'
  }
  label.append(node('span',title),amount);b.append(glyph(img,tone),label);stats.append(b)
 }
 const split=node('div','','split'),groups=box('管理群组'),quick=box('常用操作')
 const target=scope==='*'?keys()[0]:scope
 const needs=selected().filter(k=>groupIssues(k).length)
 const inspect=button('配置检查',()=>showChecks(needs[0]||target),'check-btn')
 inspect.prepend(icon('review'))
 if(needs.length)inspect.append(node('span',needs.length,'badge'))
 const tools=node('div','','actions'),head=groups.querySelector('.boxhead')
 tools.append(button('发现群聊',()=>change(scope,'directory'),'primary'),inspect);head.append(tools)
 const roster=node('div','','roster')
 for(const k of managed){
  const g=state.groups[k],v=g.effective
  const entry=node('div','','roster-row')
  const info=button('',()=>openSection(k,'入群规则'),'group-info')
  const identity=group(k)
  identity.querySelector('small').textContent+='  ·  机器人 '+k.split(':')[0]+(roles[k]?' · '+roleNames[roles[k]]:'')
  info.append(identity)
  const status=node('span',g.paused_until>Date.now()/1000?'处罚暂停':({off:'入群审核关闭',manual:'人工审核',rules:'规则优先'})[v.join_mode],'pill '+(g.paused_until>Date.now()/1000?'red':v.join_mode==='off'?'gray':'green'))
  if(g.checks?.policy==='conflict'||g.checks?.policy==='invalid'){
   status.textContent=g.checks.policy==='conflict'?'账号冲突':'配置无效';status.className='pill red'
  }else if(v.join_mode!=='off'&&g.checks&&(!g.checks.auto||g.checks.join_simulated||state.stop)&&!(g.paused_until>Date.now()/1000)){
   status.textContent='入群未执行';status.className='pill amber'
  }
  const route=button(routeLabel(v),()=>openRoute(k),'route-link')
  route.prepend(icon('chat'));route.title='审核通知 · '+groupName(k)
  const speech=button('',()=>todayBoard(k),'today-link'+(v.stats?'':' no-stats'))
  const amount=(g.today_speech??0).toLocaleString('zh-CN')
  speech.append(icon('dashboard'),node('span',v.stats?amount+' 条':'未统计'))
  speech.title=groupName(k)+(v.stats?' · 今日发言 '+amount+' 条，查看日榜':' · 去开启发言统计')
  speech.setAttribute('aria-label',speech.title)
  const edit=button('设置',()=>openSection(k,'入群规则'),'link')
  edit.append(icon('right'));entry.append(info,speech,status,route,edit);roster.append(entry)
 }
 groups.append(roster)
 for(const [img,name,desc,go,tone] of [
  ['folder','通用模板库','整理规则模板、正则和通知文案',openLibrary,'green'],
  ['rules','内容审核','管理固定规则、刷屏和处罚',()=>openSection(scope,'内容审核'),''],
  ['test','规则试跑','用样例检查匹配结果',()=>change(scope,'test'),'purple'],
  ['chat','审核通知','已配置 '+routes+' 个群，管理审核群和私聊接收人',()=>openRoute(scope),'green']
 ]){
  const b=button('',go,'line');b.append(glyph(img,tone),pair(name,desc),node('strong',''),icon('right'));quick.append(b)
 }
 split.append(groups,quick)
 const recent=box('近期操作','全部记录',()=>change(scope,'audit'));records(recent,6)
 root.append(stats,split,recent)
 loadRoles(managed.slice(0,perPage))
}
function hasRoute(k){
 const v=state.groups[k].effective
 return reviewMode(v)!=='none'||!!v.review_users.length
}
function openRoute(k){openSection(k,'审核通知')}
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
 input.placeholder='搜索群名、QQ 号、操作、原因或结果'
 input.style.width='100%';input.style.marginBottom='16px'
 input.setAttribute('aria-label',input.placeholder)
 input.oninput=()=>{for(const table of root.querySelectorAll('table')){
  if(table.closest('.rule-report'))continue
  for(const row of [...table.rows].slice(1)){
   const hidden=only.checked&&table.closest('.records')&&!row.querySelector('[data-review-issue]')
   row.hidden=!!hidden||!row.textContent.toLowerCase().includes(input.value.trim().toLowerCase())
  }
  const box=table.closest('.box')
  let empty=box.querySelector('.no-match')
  if(!empty){empty=node('p','没有匹配的记录','empty no-match');box.append(empty)}
  empty.hidden=[...table.rows].slice(1).some(r=>!r.hidden)
 }}
 root.append(input)
 const log=box('处理记录');records(log,Infinity);root.append(log)
 const filter=node('label','','audit-filter'),only=node('input')
 only.type='checkbox';only.onchange=()=>input.oninput()
 filter.append(only,node('span','只看审核异常'))
 log.querySelector('.boxhead').append(filter)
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
const riskHint='同时检查风险话题和招揽、交易或联系意图，识别常见繁体、谐写和插入的符号。'
const lureHint='固定规则默认转人工复核，可展开逐条选择。模型规则单独勾选，明确命中拒绝规则时会按本群设置处理。'
const isRisk=id=>state.risk_templates.includes(id)
const builtinPack=id=>state.builtin_templates.includes(id)
function fixedError(rows){
 if(!Array.isArray(rows)||rows.length>48)return '最多 48 条固定规则'
 const seen=new Map()
 for(const [i,r] of rows.entries()){
  if(!r||!Object.hasOwn(fixedScenes,r.scene)||!Object.hasOwn(fixedModes,r.mode)||!Object.hasOwn(fixedActions,r.action)||typeof r.enabled!=='boolean'||typeof r.value!=='string'||!r.value.trim()||r.value.length>100||(r.mode==='template'&&!Object.hasOwn(state.templates,r.value)))return '第 '+(i+1)+' 条规则无效'
  const id=JSON.stringify([r.scene,r.mode,r.value.replace(/[\u200b-\u200d\ufeff]/g,'').normalize('NFKC').toLowerCase().trim()])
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
dialog.addEventListener('close',()=>{if(!dialog.open)dialog.replaceChildren()})
function showDialog(title,body,actions,host=dialog){
 const head=node('div','','dialog-head')
 const h=node('h2',title);h.id=host===dialog?'dialogTitle':'ruleTitle'
 host.setAttribute('aria-labelledby',h.id)
 const close=button('',()=>host.close(),'bare')
 close.append(icon('close'));close.setAttribute('aria-label','关闭')
 head.append(h,close)
 host.replaceChildren(head,body,actions)
 if(!host.open)host.showModal()
 host.scrollTop=0
}
function ruleDialog(rows,index,update,lockedScene){
 const host=dialog.open?node('dialog'):dialog
 if(host!==dialog){
  document.body.append(host)
  host.addEventListener('close',()=>host.remove(),{once:true})
 }
 const original=rows[index]
 const body=node('div','','rule-body'),actions=node('div','','dialog-actions')
 const scene=picker('规则场景',fixedScenes,original?.scene||lockedScene||'message')
 const mode=picker('匹配方式',fixedModes,original?.mode||'contains')
 const action=picker('命中动作',fixedActions,original?.action||'human')
 const value=node('input')
 value.maxLength=100;value.placeholder='填写需要匹配的文本';value.setAttribute('aria-label','匹配文本')
 if(original&&original.mode!=='template')value.value=original.value
 const label=(text,input)=>{const item=node('label',text);item.append(input);return item}
 const top=node('div','','rule-options')
 if(!lockedScene)top.append(label('使用场景',scene))
 else top.classList.add('locked')
 top.append(label('匹配方式',mode),label('命中后',action))
 const library=node('div','','library'),tiles=node('div','','tiles'),example=node('div','','sample-box')
 const details=node('details'),pattern=node('code')
 const search=node('input'),tip=node('small',riskHint,'risk-hint')
 search.type='search';search.placeholder='搜索模板或示例，例如 赌博、跑分'
 search.setAttribute('aria-label','搜索正则模板')
 const empty=node('small','没有匹配的模板，请更换关键词。')
 const hint=node('p'),error=node('div','','fixed-error')
 empty.hidden=true
 details.append(node('summary','查看正则表达式'),pattern)
 library.append(search,tiles,empty,example,tip,details)
 let chosen=original?.mode==='template'?original.value:Object.keys(state.templates)[0]
 function select(id){
  chosen=id
  for(const b of tiles.children)b.setAttribute('aria-pressed',String(b.dataset.id===id))
  const [name,regex,sample]=state.templates[id]
  const hidden=tiles.querySelector('[aria-pressed=true]').hidden
  example.hidden=details.hidden=hidden;tip.hidden=hidden||!isRisk(id)
  error.textContent='';pattern.textContent=regex;details.open=false
  example.replaceChildren(node('span',name),node('b',sample))
 }
 for(const [id,[name]] of Object.entries(state.templates)){
  const b=button(name,()=>select(id),'tile')
  b.dataset.id=id;b.prepend(icon(({link:'link',short:'link',invite:'users',group:'users',phone:'chat',wechat:'chat',email:'chat',spam:'rules'})[id]||'shield'))
  tiles.append(b)
 }
 search.oninput=()=>{
  const term=search.value.trim().toLowerCase()
  for(const b of tiles.children){
   const [name,,sample]=state.templates[b.dataset.id]
   b.hidden=!(name+' '+sample).toLowerCase().includes(term)
  }
  empty.hidden=!!tiles.querySelector('button:not([hidden])')
  tiles.scrollTop=0;select(chosen)
 }
 select(chosen)
 error.setAttribute('role','alert')
 function updateForm(){
  library.hidden=mode.value!=='template';value.hidden=!library.hidden
  hint.textContent=({human:'转给审核人处理，沿用本群的审核通知设置。',allow:'命中后放行，仍保留权限检查和必要审批。',deny:scene.value==='message'?'命中后按所在群的处罚设置处理，请先试跑。':'命中后拒绝，请核对匹配范围。'})[action.value]
  error.textContent=''
 }
 mode.onchange=action.onchange=scene.onchange=updateForm;updateForm()
 body.append(top,library,value,hint,error)
 const active=toggleInput('启用此规则',original?.enabled??true)
 const toggle=node('label','启用此规则','toggle-row')
 toggle.append(active)
 actions.append(toggle,button('取消',()=>host.close()),button(original?'应用修改':'添加规则',()=>{
  if(mode.value==='template'&&example.hidden){
   error.textContent='请点选搜索结果中的模板，或清空搜索。';return
  }
  const r={scene:scene.value,mode:mode.value,action:action.value,value:mode.value==='template'?chosen:value.value.trim(),enabled:active.checked}
  if(!r.value){error.textContent='请填写匹配文本';value.focus();return}
  const next=original?rows.map((v,j)=>j===index?r:v):[...rows,r]
  const problem=fixedError(next)
  if(problem){error.textContent=problem;return}
  host.close();update(next,original?index:next.length-1)
 },'primary'))
 showDialog((lockedScene?fixedScenes[lockedScene]+' · ':'')+(original?'编辑固定规则':'添加固定规则'),body,actions,host)
 if(!library.hidden)tiles.querySelector('[aria-pressed=true]').scrollIntoView({block:'nearest'})
}
function ruleName(r){return r.mode==='template'?state.templates[r.value]?.[0]||r.value:r.value}
function appendRuleRows(root,rules,indexes,scene,update,commit){
 for(const [pos,i] of indexes.entries()){
  const r=rules[i], name=ruleName(r),row=node('div','','mini-rule'+(r.enabled?'':' off'))
  row.id=(scene?'rule-':'pack-rule-')+i
  const toggle=toggleInput('启用'+name,r.enabled,enabled=>commit(rules.map((v,j)=>i===j?{...v,enabled}:v)))
  const edit=button('',()=>ruleDialog(rules,i,update,scene),'rule-name')
  edit.setAttribute('aria-label','编辑'+name)
  const source=scene?sourceLabel(r):''
  const prefix=scene==='join'?'第 '+(pos+1)+' 条 · ':scene?'':fixedScenes[r.scene]+' · '
  edit.append(node('b',name),node('small',prefix+fixedModes[r.mode]+(source?' · '+source:'')))
  edit.title=r.mode==='template'?state.templates[r.value][2]:name
  const move=(offset,title)=>{
   const to=indexes[pos+offset]
   const b=button('',()=>{const next=[...rules];next[i]=rules[to];next[to]=r;commit(next,to)},'mini-action')
   b.append(icon('right'));b.classList.add(offset>0?'down':'up')
   b.disabled=to===undefined;b.title=title;b.setAttribute('aria-label',title+name)
   return b
  }
  const remove=button('',()=>{if(confirm('移除「'+name+'」？'))commit(rules.filter((_,j)=>i!==j))},'mini-action')
  remove.append(icon('close'));remove.title='移除';remove.setAttribute('aria-label','移除'+name)
  const action=button(fixedActions[r.action],()=>edit.click(),'rule-action '+r.action)
  action.title='修改命中方式'
  row.append(toggle,edit,action,move(-1,'上移'),move(1,'下移'),remove)
  root.append(row)
 }
}
function fixedEditor(scene){
 const root=node('div','','fixed-list')
 root.id='fixed-'+scene
 function draw(){
  const rules=fixedRows()
  const indexes=rules.map((r,i)=>r.scene===scene?i:-1).filter(i=>i>=0)
  const head=node('div','','option-head'),tools=node('div','','actions')
  const add=button('添加规则',()=>ruleDialog(rules,-1,update,scene),'link')
  add.prepend(icon('plus'));add.disabled=rules.length>=48
  const known=new Set(indexes.filter(i=>rules[i].mode==='template').map(i=>rules[i].value))
  if(['message','join'].includes(scene)&&!add.disabled&&state.risk_templates.some(id=>!known.has(id))){
   const risk=button('防赌与反引流',()=>openQuote(scene,false,'anti_lure'),'link')
   risk.title='引用防赌博与违法引流模板'
   tools.append(risk)
  }
  if(!['message','join'].includes(scene)&&indexes.length)tools.append(button('引用模板',()=>openQuote(scene),'link'))
  tools.append(add)
  const title=node('b','固定规则')
  title.append(node('span',indexes.length,'counter'));head.append(title,tools)
  root.replaceChildren(head)
  if(!indexes.length){
   const n=['join','message'].includes(scene)?state.rule_templates.general[scene].length:0
   const start=button('',async()=>{
    if(!n)return openQuote(scene)
    const out=await mergeTemplate('general',[scene])
    if(!out)return
    draw()
    note('已补充 '+out.added+' 条固定规则。'+(scene==='join'&&setting('join_mode')!=='rules'?'选择「规则优先」后才会匹配。':'保存本群后生效。'))
   },'empty-rules')
   start.append(icon('folder'),node('span',n?'一键引入 '+n+' 条常用规则':'引用模板'),icon('right'))
   root.append(start)
  }
  const commit=(next,i)=>{
   const error=fixedError(next)
   if(error){note(error);draw();return}
   put('fixed_rules',next);draw();root.dispatchEvent(new Event('rules-updated',{bubbles:true}))
   if(i!==undefined){
    const row=$('rule-'+i)
    row?.scrollIntoView({block:'nearest'})
    row?.classList.add('fresh')
   }
  }
  function update(next,i){
   const row=next[i]
   commit(next,i)
   if(scene==='join'&&setting('join_mode')!=='rules')note('已加入草稿。选择「规则优先」后才会检查入群回答')
   else if(row&&scene!=='message'&&scene!=='join'&&!setting(scene+'_enabled'))note('已加入草稿。请按需开启'+scenes[scene]+'审核')
  }
  appendRuleRows(root,rules,indexes,scene,update,commit)
  if(indexes.length)root.append(node('small','从上到下，以第一条匹配的规则为准。点击名称可编辑。','rule-foot'))
 }
 draw()
 return root
}
function displaySetting(v,k){
 if(v===undefined)return '未单独设置'
 if(typeof v==='boolean')return v?'开启':'关闭'
 if(Array.isArray(v))return v.map(r=>typeof r==='string'?r:fixedScenes[r.scene]+' · '+(r.mode==='template'?state.templates[r.value]?.[0]:r.value)+' · '+fixedActions[r.action]+(r.enabled?'':'（关闭）')).join('、')||'空列表'
 if(v==='')return '未设置'
 return choices[k]?.[v]??({off:'关闭',rules:'规则优先',manual:'人工审核'})[v]??tr(v)
}
const draftPanel=createDraftPanel({
 $,node,button,dialog,showDialog,drafts,labels,display:displaySetting,
 busy:()=>busy,groups:()=>state.groups,
 open:(k,key)=>{
  section=sectionFor(key,drafts.get(k)?.values)
  change(k,'settings')
  const el=$('field-'+key)
  if(el){
   for(let p=el.parentElement;p&&p!==$('fields');p=p.parentElement)if(p.tagName==='DETAILS')p.open=true
   el.scrollIntoView({block:'center'})
  }
 },
 resolve:(k,values)=>{
  if(k!==scope)return
  draft=values
  drafts.get(k).conflicts=[]
  render()
  note(dirty?'已更新草稿，确认后再保存本群。':'已采用服务器的设置。')
 },
 remove:async(k,name)=>{
  if(!await decisionDialog('放弃草稿',[name+' 的未保存修改将丢失，服务器配置不受影响。'],'确认放弃'))return false
  drafts.delete(k);return true
 }
})

// 面板所有返回完整状态的操作都走同一入口，保留其他群正在编辑的字段。
function adoptState(next,committed){
 if(committed)drafts.delete(committed)
 for(const [k,saved] of drafts){
  const merged=reconcile(saved,next.groups[k],next.groups['*'])
  if(merged)drafts.set(k,merged)
  else drafts.delete(k)
 }
 state=next
 if(!state.groups[scope]){
  scope=page==='dashboard'?(keys().find(k=>state.groups[k].effective.stats)||keys()[0]||'*'):'*'
  $('useModel').checked=false;$('text').value=''
 }
 draft={...(drafts.get(scope)?.values||state.groups[scope].values)}
 dirty=drafts.has(scope)
}

function put(key,value){
 const original=state.groups[scope].values
 if(!Object.hasOwn(original,key)&&JSON.stringify(defaults()[key])===JSON.stringify(value))delete draft[key]
 else draft[key]=value
 if(key==='join_mode'||key==='llm_all'||key==='model_limit'||key.endsWith('_enabled')||key.endsWith('_model')||key.endsWith('llm_rules'))refreshModelAccess()
 changes()
}
function changes(){
 const original=state.groups[scope].values
 const pending=trackDraft(state.groups[scope],state.groups['*'],draft,drafts.get(scope))
 const changed=pending?.changed||[]
 const wasDirty=drafts.has(scope),wasConflict=!!drafts.get(scope)?.conflicts.length
 dirty=!!pending
 if(dirty)drafts.set(scope,pending)
 else drafts.delete(scope)
 const conflict=!!pending?.conflicts.length
 if(wasDirty!==dirty||wasConflict!==conflict)list()
 draftPanel.update()
 const touched=new Set(changed.map(key=>sectionFor(key,draft)))
 for(const [i,tab] of Array.from($('categories').children).entries())tab.classList.toggle('edited',touched.has(i))
 $('dirty').parentElement.hidden=!dirty
 for(const el of $('fields').querySelectorAll('[name]'))el.closest('.option-row')?.classList.toggle('modified',changed.includes(el.name))
 $('dirty').onclick=()=>{
  const body=node('div','','diff-list'),actions=node('div','','dialog-actions')
  const display=displaySetting
  for(const k of changed){
   const row=node('div')
   const reset='（恢复初始设置）'
   row.append(node('b',labels[k]||k),node('small','修改前　'+display(original[k]??defaults()[k],k)),node('p','修改后　'+display(draft[k]??defaults()[k],k)+(draft[k]===undefined?reset:'')))
   body.append(row)
  }
  actions.append(button('继续编辑',()=>dialog.close(),'primary'))
  showDialog('待保存修改 · '+(groupName(scope)),body,actions)
 }
 $('save').disabled=$('discard').disabled=!dirty||busy
 $('save').textContent=busy?'保存中…':conflict?'处理冲突':'保存本群'
 $('save').classList.toggle('resolve-first',conflict)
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
function noticeActive(cfg,k){return cfg[k+'_enabled']!==false&&!!cfg[k]?.trim()}
function saveTemplate(goBack){
 if(busy||scope==='*'||dirty)return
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
   setCatalog(out);dialog.close();note('本群规则已保存到通用模板库')
  }catch(e){error.textContent=e.message||'无法保存模板'}finally{busy=false;dialog.inert=false;changes()}
 },'primary')
 actions.append(button('返回',goBack),submit)
 showDialog('存为规则模板',body,actions);name.focus()
}
function batchTemplate(templateKey,tpl,parts,goBack,picks){
 if(busy||dirty||!parts.length)return
 const body=node('div','','rule-body batch-body'),actions=node('div','','dialog-actions')
 const list=node('div','','batch-targets'),preview=node('div','','batch-preview'),intro=node('div')
 const error=node('small','','inline-error'),summary=node('small'),search=node('input')
 search.placeholder='搜索群名、群号或机器人 QQ';search.type='search';search.setAttribute('aria-label',search.placeholder)
 const selectedRules=pair('已选 '+parts.length+' 类内容',parts.map(k=>{
  if(k==='identity')return [...new Set(picks[k].map(i=>fixedScenes[tpl.identity[i].scene]))].join('、')+' '+picks[k].length+' 条'
  return partTitles[k]+(picks?.[k]?' '+picks[k].length+' 条':'')
 }).join('、'))
 selectedRules.className='selected-rules'
 const checked=new Map()
 for(const key of [scope,...keys().filter(k=>k!==scope)]){
  const row=node('label'),box=node('input'),[bot,gid]=key.split(':')
  box.type='checkbox';box.checked=key===scope;box.disabled=box.checked||drafts.has(key)||state.groups[key].checks?.policy!=='enabled'
  row.append(box,pair(groupName(key),gid+' · 机器人 '+bot+(key===scope?' · 当前群':drafts.has(key)?' · 有未保存草稿':box.disabled?' · 检查授权冲突':'')))
  row.dataset.key=key;list.append(row);checked.set(key,box);box.onchange=update
 }
 search.oninput=()=>{for(const row of list.children)row.hidden=row.dataset.key!==scope&&!(row.textContent+row.dataset.key).toLowerCase().includes(search.value.trim().toLowerCase())}
 const selectedKeys=()=>[...checked].filter(([,box])=>box.checked).map(([k])=>k)
 const step=button('预览变更',next,'primary'),back=button('返回',()=>{if(request)update();else goBack()})
 let request=null
 function update(){
  request=null;preview.replaceChildren();intro.hidden=false;error.textContent=''
  const n=selectedKeys().length, valid=n>1&&n<=50
  summary.textContent=n+' / 50 群';step.textContent='预览变更';back.textContent='返回';step.disabled=!valid
  if([...checked.values()].every(box=>box.disabled))error.textContent='暂无其他可选群，请先保存目标群草稿或检查授权。'
  if(n>50)error.textContent='一次最多选择 50 个群'
 }
 async function next(){
  if(busy)return
  const confirmed=!!request
  const data=request||{scope,template:templateKey,parts,picks,shared_rev:state.groups['*'].rev,
   targets:Object.fromEntries(selectedKeys().map(k=>[k,state.groups[k].rev]))}
  busy=true;dialog.inert=true;error.textContent=''
  try{
   const out=await api.apiPost('action',{...data,action:confirmed?'batch_apply':'batch_preview',confirmed})
   if(out.error){error.textContent=out.error;return}
   if(confirmed){
    adoptState(out.state);dialog.close();render()
    note('已更新 '+out.changed+' 个群，保留了各群已有的设置');return
   }
   request=data;intro.hidden=true;preview.replaceChildren()
   preview.append(node('b','将保存到 '+out.changed+' 个群，其他群保持原设置'),node('p','只补充所选规则，沿用各群权限、审核去向和处罚设置。保存后立即生效。'))
   for(const row of out.rows){
    const card=node('div','','batch-card'),tips=[]
    if(row.punish)tips.push('已开启自动处罚')
    if(row.points)tips.push('已开启积分')
    if(row.join)tips.push('入群规则优先')
    const [bot,gid]=row.scope.split(':')
    const fields=row.fields.filter(k=>!Object.hasOwn(tpl.behavior||{},k))
    const items=fields.map(k=>k==='words'?'违禁词':labels[k]||k)
    if(fields.length!==row.fields.length)items.push(...templateLines('behavior',tpl.behavior))
    card.append(pair(groupName(row.scope)+' · '+gid+' · 机器人 '+bot,row.added?'新增 '+row.added+' 项 · '+items.join('、'):'无新增'))
    if(row.added&&tips.length)card.append(node('small',tips.join(' · '),'batch-warn'))
    for(const msg of row.conflicts||[])card.append(node('p',msg,'batch-warn'))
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
 intro.append(node('b','除当前群外，再选择要引用的群'),search,list)
 body.append(selectedRules,intro,preview,error);actions.append(summary,back,step)
 update();showDialog('批量引用 · '+tpl.name,body,actions)
}
// 所有分组使用同一份本群草稿，折叠和切换分类不会改变设置。
function toggleInput(name,on,changed){
 const input=node('input')
 input.type='checkbox';input.checked=on;input.setAttribute('role','switch');input.setAttribute('aria-label',name)
 if(changed)input.onchange=()=>changed(input.checked)
 return input
}
function card(title,img,...items){
 const part=node('article','','config-card')
 const head=node('div','','config-head')
 head.append(glyph(img),node('h2',title))
 part.append(head,...items)
 return part
}
function fold(title,description,...items){
 const details=node('details','','fold')
 const head=node('summary'),body=node('div','','fold-body')
 head.append(pair(title,description),icon('right'));body.append(...items)
 details.append(head,body)
 return details
}
function hint(text){return node('p',text,'hint-text')}
function segment(key,options,value,after){
 const area=node('div','','segments')
 area.setAttribute('role','group');area.setAttribute('aria-label',labels[key])
 for(const [id,name] of Object.entries(options)){
  const b=button(name,()=>{
   if(id===value)return
   value=id;put(key,id);sync();after?.(id)
  })
  b.dataset.value=id;area.append(b)
 }
 function sync(){for(const b of area.children)b.setAttribute('aria-pressed',String(value===b.dataset.value))}
 sync()
 return area
}
function field(key,caption,tip,after){
 const v=setting(key),name=caption||labels[key],help=tip??hints[key]
 const row=node('div','','option-row'),label=node('label',name)
 const list=Array.isArray(v),large=list||key==='group_rules'
 const options=choices[key]||(key.endsWith('_default')?{allow:'放行',deny:'拒绝',ignore:'忽略'}:
  key==='period'?Object.fromEntries(['日','昨日','周','月','年','总'].map(p=>[p,p+'榜'])):null)
 const update=value=>{put(key,value);after?.(value)}
 const el=typeof v==='boolean'?toggleInput(name,v,update):options?picker(name,options,v):node(large?'textarea':'input')
 el.id='field-'+key;el.name=key;el.setAttribute('aria-label',name);label.htmlFor=el.id
 if(help)label.append(node('small',help))
 if(large)row.classList.add('block-input')
 if(typeof v!=='boolean'){
  if(typeof v==='number'){el.type='number';el.min=0;el.step=1}
  if(key==='report_at')el.type='time'
  if(large)el.rows=key==='group_rules'?6:Math.min(6,Math.max(key.endsWith('llm_rules')?3:2,v.length))
  if(key==='review_group')el.inputMode='numeric'
  el.placeholder=({review_group:'输入群号',review_users:'填写审核人 QQ，每行一个',night:'23:00-06:00',
   group_rules:'填写本群群规，欢迎语可通过 {群规} 引用',join_allow:'每行一个完整答案',join_deny:'每行一个拒绝词',join_block:'每行一个 QQ 号',
   words:'每行一个关键词',exempt:'每行一个 QQ 号'})[key]||(key.endsWith('llm_rules')?'允许：正常讨论和求助\n拒绝：发布刷单广告':list?'每行一条':'')
  el.value=list?v.join('\n'):v
  el.oninput=()=>update(typeof v==='number'?Number(el.value):list?el.value.split('\n').map(x=>x.trim()).filter(Boolean):key==='review_group'?el.value.trim():el.value)
 }
 row.append(label,el)
 return row
}
function flag(key,title,description,items){
 const wrap=node('div','','conditional'),body=node('div','','conditional-body')
 body.hidden=!setting(key);body.append(...items)
 const control=field(key,title,description,on=>body.hidden=!on)
 wrap.append(control,body)
 return wrap
}
function modelProblems(k,v,scene){
 const g=state.groups[k],c=g.checks,checks=state.checks,issues=[]
 const add=(name,reason)=>issues.push({name,reason})
 if(!c.semantic)add('未授权','在「LLM 判断」下点击「授权本群」，核对机器人和群号后确认。')
 if(c.provider_invalid)add('模型设置异常','请在运行设置中为本群重新选择模型或恢复跟随默认模型。')
 else if(!c.provider)add('未选模型','点「选择模型」为本群单独选择或设置默认模型（fallback_provider）。')
 else if(c.provider_loaded===false)add('模型未加载','请启用指定的文本模型，或在运行设置中重新选择。不会自动切换到其他模型。')
 if(!checks.budget)add('全局额度为 0','「运行设置」中的每日模型上限（model_daily）须大于 0。')
 else if(!dailyLimit(v))add('本群额度为 0','到「群管理」调整本群每日请求次数，保存后生效。')
 else if(usedToday(g)>=dailyLimit(v))add('今日额度用尽','模型额度按北京时间每日零点重置。')
 if(state.stop)add('全局急停','插件处于急停状态，所有群都暂停调用。')
 if(c.policy!=='enabled')add('管理范围异常','请核对管理范围，确保本群只由一个机器人管理。')
 if(!scene){
  const selected=Object.keys(fixedScenes).filter(s=>{
   if(s==='join'&&v.join_mode!=='rules')return false
   if(!['message','join'].includes(s)&&!v[s+'_enabled'])return false
   return v[s+'_model']&&v[s==='message'?'llm_rules':s+'_llm_rules'].length
  })
  if(!selected.length)add('未配置场景','请在「入群规则」或「内容审核」中启用相应场景，并填写模型规则。')
  else if(selected.every(s=>s==='join'&&(!c.auto||c.join_simulated)||s==='message'&&!checks.triggers&&!v.llm_all)){
   add('场景未就绪','已设置的场景暂不满足调用条件，请在对应的「LLM 判断」下查看原因。')
  }
 }else{
  if(scene==='join'){
   if(v.join_mode!=='rules')add('未使用入群规则','入群审核选择「规则优先」才会判断入群回答。')
   if(!c.auto)add('入群操作未授权','请在「运行设置」为本群开启自动操作（auto_groups）。')
   if(c.join_simulated)add('入群模拟中','模拟模式下不处理真实入群申请。')
  }else if(scene==='message'){
   if(!checks.triggers&&!v.llm_all)add('未设置预筛词','请在「运行设置」中添加群消息预筛词（semantic_triggers），或按需开启「检查全部文本」。')
  }else if(!v[scene+'_enabled'])add('场景已关闭','请先启用本场景的内容检查。')
  if(!v[scene+'_model'])add('模型判断已关闭','此场景已关闭 LLM 判断。')
  const key=scene==='message'?'llm_rules':scene+'_llm_rules'
  if(!v[key].length)add('缺少模型规则','请填写至少一条模型规则，或从「引用模板」中选取。')
 }
 return issues
}
function accessBlocker(k){
 const c=state.groups[k].checks,checks=state.checks
 if(!checks.model_writable)return '当前配置只读，请在插件配置的 semantic_groups 中设置。'
 if(c.semantic)return ''
 const invalid=checks.model_invalid||[]
 if(invalid.length){
  const where=invalid[0]?'第 '+invalid.slice(0,5).join('、')+' 行':'列表'
  return '请先修正插件配置 semantic_groups 的'+where+'，每行填写 机器人QQ:群号。'
 }
 return c.policy==='enabled'?'':'管理范围异常，请先核对本群的机器人。'
}
function changeAccess(current,scene){
 if(busy||current!==scope||page!=='settings'||accessBlocker(current))return
 const g=state.groups[current],expected=g.checks.semantic,enabled=!expected,[bot,gid]=current.split(':')
 const body=node('div','','rule-body access-body'),actions=node('div','','dialog-actions')
 const error=node('small','','inline-error')
 error.setAttribute('role','alert')
 const group=node('div','','access-target')
 group.append(glyph('users'),pair(groupName(current),'群号 '+gid+' · 机器人 '+bot))
 body.append(group)
 if(enabled){
  body.append(node('p','仅限当前机器人和本群。群消息、入群回答、群名片、头衔和申诉共用授权，各场景保留自己的开关。'),
   node('p','硬规则未判定时，可能向模型供应商发送脱敏片段和规则。模拟模式下也可能产生费用。'))
  if(g.effective.llm_all)body.append(node('p','本群已开启「检查全部文本」，所有未被硬规则处理的群消息都可能进入模型判断或人工复核。','access-caution'))
  const reasons=modelProblems(current,g.effective,scene).slice(1)
  if(reasons.length){
   const box=node('div','','access-summary')
   box.append(node('b','授权后仍需检查已保存的设置'))
   for(const issue of reasons)box.append(node('p',issue.reason))
   body.append(box)
  }
 }else{
  body.append(node('p','立即停止该机器人在本群的模型规则判断，清除本群缓存。普通群消息的模型预筛和后续人工转交也会停止。'),
   node('p','硬规则仍会执行，规则和额度设置保留。其他群和独立的管理指令建议不受影响。已发出的请求无法撤回。'))
 }
 body.append(node('small',dirty?'确认后立即生效。当前草稿会保留，需另点「保存本群」。':'确认后立即生效，不改变自动操作授权或处罚设置。'),error)
 const cancel=button('取消',()=>dialog.close())
 const confirm=button(enabled?'确认授权':'确认撤销',async()=>{
  if(busy||scope!==current||!dialog.open)return
  busy=true;dialog.inert=true;lockGroupTools(true)
  error.textContent=''
  try{
   const out=await api.apiPost('action',{action:'model_access',scope:current,enabled,expected})
   if(out.error||out.semantic!==enabled)throw Error(out.error||'未确认授权状态，请刷新后核对。')
   g.checks.semantic=out.semantic
   if(out.audit)g.audit=out.audit
   dialog.close()
   refreshModelAccess();overview()
   note(out.warning||groupName(current)+(enabled?' · 已授权本群使用模型':' · 已撤销模型授权'))
  }catch(e){
   error.textContent=e.message||'未能确认授权状态，请刷新后核对。'
   error.scrollIntoView({block:'nearest'})
  }finally{busy=false;dialog.inert=false;lockGroupTools(false)}
 },enabled?'primary':'danger')
 actions.append(cancel,confirm)
 showDialog(enabled?'授权本群使用模型':'撤销本群模型授权',body,actions)
}
function modelAccess(scene=''){
 const current=scope,area=node('div','','model-access')
 area.dataset.scene=scene
 const line=node('div','','access-line'),label=node('b'),action=button('',()=>changeAccess(current,scene),'link')
 const desc=node('p'),more=node('details','','access-more'),summary=node('summary'),list=node('ul')
 const choose=button(state.groups[current].checks.provider?'更换模型':'选择模型',()=>runtime.open(current,'provider'),'link model-picker')
 line.append(label,choose,action);more.append(summary,list);area.append(line,desc,more)
 if(scene==='message'&&!state.checks.triggers){
  const trigger=button('设置预筛词',()=>runtime.open(current,'triggers'),'link model-picker')
  area.append(trigger);trigger.hidden=!!setting('llm_all');area.trigger=trigger
 }
 area.refresh=()=>{
  const allowed=state.groups[current].checks.semantic,blocker=accessBlocker(current)
  if(area.trigger)area.trigger.hidden=!!setting('llm_all')
   const reasons=modelProblems(current,config(),scene)
  if(!allowed)reasons.shift()
  area.dataset.authorized=String(allowed)
  area.dataset.ready=String(allowed&&!reasons.length)
  label.textContent=allowed?'本群已授权'+(reasons.length?' · 暂不调用':' · 已配置'):'本群未授权'
  action.textContent=allowed?'撤销授权':'授权本群'
  action.hidden=!!blocker
  desc.textContent=blocker||(!allowed?'授权前，群规则判断不会发送内容给模型。':reasons.shift()?.reason||
   ((state.groups[current].checks.custom_provider?'本群独立模型':'跟随默认模型')+' · '+(scene?'硬规则未判定时，按当前规则和额度调用。':'各场景共用授权，具体规则和开关按场景设置。')))
  more.hidden=!reasons.length
  summary.textContent=(allowed?'其他调用条件':'授权后仍需检查')+'（'+reasons.length+'）'
  list.replaceChildren(...reasons.map(r=>node('li',r.reason)))
 }
 area.refresh()
 return area
}
function refreshModelAccess(){
 for(const item of $('fields').querySelectorAll('.model-access'))item.refresh()
}
function fallbackFields(scene){
 const area=node('div','','fallbacks'),key=scene==='message'?'llm_rules':scene+'_llm_rules'
 const title=scene==='command'?'模型辅助识别':'LLM 判断'
 if(scene==='command')area.append(field('command_model',title,'只建议标准禁言或解禁写法，不代替权限检查。'))
 else{
  const items=[modelAccess(scene),field(key,'模型规则','每行以「允许：」或「拒绝：」开头，最多 12 条。')]
  if(scene==='message')area.append(field('llm_all','检查全部文本','关闭时只有命中预筛词的候选消息继续判断。开启可能增加模型调用和人工复核。'))
  area.append(flag(scene+'_model',title,'硬规则未判定时，再按本场景的模型规则判断。',items))
 }
 area.append(field(scene+'_human','转人工复核','仍无法判断时，按「审核通知」中的去向推送。'),
  field(scene+'_default','默认处理',hints[scene+'_default']||'未转人工且没有判定时生效。'))
 return area
}
function noticeEditor(key){
 const [name,help]=noticeKinds[key],flag=key+'_enabled',preset=state.notice_templates[key]
 const main=node('div','','notice-block'),body=node('div','','notice-content'),intro=node('div','','option-row')
 const toggle=toggleInput(name,noticeActive(config(),key),on=>{
  if(on&&!message.value.trim()){message.value=preset;draft[key]=preset}
  put(flag,on);body.hidden=!on;preview()
 })
 toggle.id='field-'+flag;toggle.name=flag
 const label=node('label',name);label.htmlFor=toggle.id;label.append(node('small',help))
 intro.append(label,toggle)
 const message=node('textarea'),tools=node('div','','notice-buttons'),counter=node('small')
 message.rows=3;message.id='field-'+key;message.name=key;message.setAttribute('aria-label',name+'文案')
 message.value=setting(key);message.placeholder=preset
 for(const variable of state.notice_variables[key]){
  tools.append(button('＋'+variable,()=>{
   if(variable==='群规'&&!setting('group_rules').trim()){
    draft.group_rules=state.rule_templates.general.public
    note('已把通用群规加入草稿，可在「群管理」修改')
   }
   const token='{'+variable+'}'
   if(['群规','提及'].includes(variable)&&message.value.includes(token))return note('已插入'+variable)
   const line=variable==='群规'&&message.selectionStart&&!message.value.slice(0,message.selectionStart).endsWith('\n')
   message.setRangeText((line?'\n':'')+token,message.selectionStart,message.selectionEnd,'end')
   message.focus();message.dispatchEvent(new Event('input'))
  }))
 }
 const bar=node('div','','option-head'),content=node('p','','notice-example')
 const sample=button('使用通用文案',()=>{
  if(message.value.trim()&&!confirm('用通用文案替换本群草稿中的「'+name+'」？'))return
  message.value=preset;message.dispatchEvent(new Event('input'))
 },'link')
 bar.append(sample,counter)
 const values={提及:'@群成员',昵称:'群成员',qq:'成员 QQ',群号:scope.split(':')[1],禁言时长:'1 分钟',违规原因:'重复发言',违规次数:'2',违规积分:'2',处罚提示:'请遵守群规。',处理结果:'已撤回消息'}
 function preview(){
  const n=Array.from(message.value).length
  counter.textContent=n+' / 300';counter.classList.toggle('over-limit',n>300)
  const value=message.value.replace(/\{([^{}\n]+)\}/g,(raw,k)=>state.notice_variables[key].includes(k)?(k==='群规'?setting('group_rules'):values[k])??raw:raw)
  content.textContent=(setting('debug_mode')?'【Q群管理工具】 ':'')+value
  sample.disabled=message.value===preset
 }
 message.oninput=()=>{put(key,message.value);preview()}
 body.hidden=!toggle.checked
 body.append(message,tools,bar,content);main.append(intro,body)
 main.refreshPreview=preview
 preview()
 return main
}
function secondaryScene(scene,title,tip){
 const body=flag(scene+'_enabled','启用'+title,tip,[
  field(scene+'_allow','直接放行','每行一条，完整匹配。'),
  field(scene+'_deny','拒绝词','每行一条，包含即拒绝。')
 ])
 const count=fixedRows().filter(r=>r.scene===scene).length
 const summary=(setting(scene+'_enabled')?'已开启':'已关闭')+' · '+count+' 条固定规则'
 const result=fold(title,summary,body,fixedEditor(scene),fallbackFields(scene))
 const status=result.querySelector('summary small')
 result.addEventListener('rules-updated',()=>status.textContent=(setting(scene+'_enabled')?'已开启':'已关闭')+' · '+fixedRows().filter(r=>r.scene===scene).length+' 条固定规则')
 body.addEventListener('change',()=>result.dispatchEvent(new Event('rules-updated')))
 return result
}
function sectionFor(key,values=draft){
 if(key==='fixed_rules'&&values.fixed_rules?.length&&values.fixed_rules.every(r=>r.scene==='join'))return 0
 if(/^(join_|leave_review|newcomer|welcome|farewell)/.test(key))return 0
 if(/^review_|_policy$/.test(key))return 2
 if(/^(group_rules|stats|period|milestone|report_at|report_image|votes|command_|debug_mode|model_limit|model_cache_seconds)/.test(key))return 3
 return 1
}
function joinView(left,right){
 const modes={off:'关闭',manual:'人工审核',rules:'规则优先'}
 const explain={off:'申请留在 QQ 处理。可以先配置规则，欢迎语与退群提示独立生效。',
  manual:'申请直接交给审核人，拒绝名单和申请次数仍会限制批准。',
  rules:'先查名单和回答，再匹配固定规则。未判定时按下方设置继续处理。'}
 const descript=hint(explain[setting('join_mode')])
 const policy=segment('join_mode',modes,setting('join_mode'),mode=>{
  descript.textContent=explain[mode]
  if(mode==='manual'&&!setting('join_human'))$('field-join_human').click()
  if(mode==='manual'&&routeLabel(config())==='不推送')note('当前没有审核接收人，请先到「审核通知」设置去向')
 })
 const list=node('div','','two-inputs')
 list.append(field('join_deny','拒绝词','包含即拒绝，优先判断。'),field('join_allow','通过回答','完整匹配才通过。'))
 left.append(card('入群审核','add',policy,descript,
  fold('账号与申请限制','黑名单、次数上限、等级和退群再入',
   field('join_block','拒绝入群 QQ','每行一个 QQ 号。'),
   field('join_attempts','24 小时申请次数上限','0 表示不限次数。'),
   field('join_level','自动通过最低等级','等级不足或无法核实时不自动通过。'),
   field('leave_review','退群后再入需复核')),
  list,fixedEditor('join')),
  card('规则未判定时','spark',fallbackFields('join')))
 right.append(card('入群与退群通知','notices',noticeEditor('welcome'),
  field('newcomer','新人禁言时长','单位为秒，填 0 关闭。'),
  noticeEditor('newcomer_notice'),noticeEditor('farewell'),
  field('join_result_notice','审核结果回执','按审核去向发送申请人资料、申请摘要和判定结果。选择本群时，全群可见。')))
}
function contentView(left,right){
 const exempt=fold('免检名单','',field('exempt','免检 QQ','每行一个 QQ 号。'))
 const score=fold('提醒间隔与积分','')
 function refreshSummary(){
  exempt.querySelector('summary small').textContent=setting('exempt').length+' 个 QQ 跳过消息检查'
  score.querySelector('summary small').textContent=setting('notice_cooldown')+' 秒内合并提醒 · '+(setting('points_enabled')?'已开启积分':'积分关闭')
 }
 exempt.addEventListener('input',refreshSummary)
 score.addEventListener('change',refreshSummary)
 refreshSummary()
 const basic=card('群消息规则','shield',field('builtin','识别常见广告','检查引流、刷单等常见广告词。'),
  field('words','违禁词','每行一个，包含任意一个即命中。'),
  exempt,
  fixedEditor('message'))
 const filters=card('刷屏与重复消息','clock',
  field('flood','刷屏条数','在统计窗口内达到此条数，填 0 关闭。'),
  field('window','统计窗口','单位为秒。'),
  field('duplicate_limit','连续重复条数','同一成员重复发言，填 0 关闭。'),
  field('night','宵禁时段','北京时间，留空关闭。'),field('behavior_action','命中后'))
 const points=flag('points_enabled','启用违规积分','到达门槛后按积分决定禁言或复核。',[
  field('points_hours'),field('points_content'),field('points_behavior'),field('points_mute'),field('points_review','人工复核门槛（分）','需高于禁言门槛。')
 ])
 score.querySelector('.fold-body').append(field('notice_cooldown','警告合并间隔（秒）'),points)
 const punish=card('处罚与群内提醒','notices',flag('punish','自动处罚','需要机器人具有管理员权限及本群自动操作授权。',[
   field('repeat','一分钟内触发次数','达到次数后处罚。'),field('seconds','禁言秒数'),
  field('escalate'),fold('处罚频率限制','避免短时间内连续处罚',field('fuse_limit'),field('fuse_minutes'))
 ]),field('recall','撤回违规消息','管理员判定违规后尝试撤回，无需达到禁言门槛。自动禁言时也会尝试撤回。需授权「自动操作」和「撤回与精华」。'),
  noticeEditor('warning_notice'),noticeEditor('penalty_notice'),
  score)
 left.append(basic,card('规则未判定时','spark',fallbackFields('message')))
 right.append(filters,punish,card('其他内容','rules',
  secondaryScene('card','群名片审核','只检查通过本插件发起的名片修改。'),
  secondaryScene('title','头衔审核','管理员设置头衔时按内容规则检查。成员自己申请头衔仍需审核。'),
  secondaryScene('appeal','申诉受理','受理后交给管理员复核，不自动解禁。')))
}
function dailyLimit(v){
 const ceiling=state.checks.budget||0
 return v.model_limit<0?ceiling:Math.min(ceiling,v.model_limit)
}
function usedToday(group){
 const today=new Date(Date.now()+28800000).toISOString().slice(0,10)
 return (group.models||[]).filter(row=>row[0]===today).reduce((n,row)=>n+row[2],0)
}
function overview(){
 const root=$('groupStatus'),g=state.groups[scope],v=g.effective,c=g.checks||{}
 const invalid=c.policy!=='enabled',blocked=state.stop||invalid
 const content=v.words.length||v.builtin||v.flood||v.duplicate_limit||v.night||v.fixed_rules.some(r=>r.enabled&&r.scene==='message')
 const eligible=v.message_model&&v.llm_rules.length&&(v.llm_all||state.checks.triggers)
 const cap=dailyLimit(v),delivering=routeLabel(v)
 const modelIssue=modelProblems(scope,v,'').find(item=>!['全局急停','管理范围异常'].includes(item.name))
 const model=modelIssue?.name||(blocked?(c.custom_provider?'独立模型':'默认模型'):usedToday(g)+' / '+cap+' 次')
 const join=v.join_mode==='off'?'关闭':!c.auto?'待授权':!blocked&&c.join_simulated?'模拟':v.join_mode==='manual'?'人工审核':'规则优先'
 const controls=!(content||eligible)?'未配置':g.paused_until>Date.now()/1000?'处罚暂停':!c.auto?'待授权':blocked?'已配置':c.message_simulated?'模拟':v.punish?'可处罚':'不自动处罚'
 root.replaceChildren()
 if(state.stop||invalid){
  const pause=button('',()=>state.stop?runtime.open(scope):showChecks(scope),'group-stop red')
  pause.append(icon(state.stop?'pause':'shield'),node('b',state.stop?'全局急停':'配置异常'),
   node('span',state.stop?'所有群已暂停处理。下方显示已保存的配置。':'请核对本群管理账号及权限范围。'),
   node('strong',state.stop?'解除急停':'查看原因'),icon('right'))
  root.append(pause)
 }
 const add=(label,value,sectionName,tone,detail,open)=>{
  const recovery=['模拟','待授权'].includes(value)
  const line=button('',open||(recovery?()=>runtime.open(scope,value==='待授权'?'access':''):()=>openSection(scope,sectionName)),'live-item '+tone)
  line.append(node('i'),node('span',label),node('b',value))
  line.title=recovery?'点击打开运行设置':detail||label+' · '+value
  line.setAttribute('aria-label','已保存的'+label+'状态 · '+value)
  root.append(line)
 }
 const tone=value=>['待授权','模拟','处罚暂停'].includes(value)?'warn':
  blocked||['关闭','未配置','不推送'].includes(value)?'off':'ok'
 add('入群',join,'入群规则',tone(join))
 add('群消息',controls,'内容审核',tone(controls))
 add('模型',model,'群管理',modelIssue?'warn':tone(model),'点击选择本群规则模型或查看授权',()=>runtime.open(scope,'provider'))
 add('审核通知',!blocked&&state.simulate&&delivering!=='不推送'?'模拟':delivering,'审核通知',
  !blocked&&state.simulate&&delivering!=='不推送'?'warn':tone(delivering),'已配置 '+delivering+'，实际投递需场景授权和接收人权限')
 add('发言统计',!v.stats?'关闭':blocked?'已暂停':(g.today_speech??0).toLocaleString('zh-CN')+' 条',
  '发言统计',v.stats&&!blocked?'ok':'off',v.stats?'查看本群今日发言榜':'前往本群发言统计设置',()=>todayBoard(scope))
 const health=button('检查本群',()=>showChecks(scope),'link health-shortcut')
 health.prepend(icon('shield'));root.append(health)
 const updates=(g.sources||[]).reduce((n,x)=>n+x.updates,0)
 if(updates){
  const b=button('模板更新 '+updates,()=>openQuote('',true),'link source-update')
  b.prepend(icon('refresh'));root.append(b)
 }
}
function modelSettings(){
 const g=state.groups[scope],top=node('div','','budget-usage'),text=node('b'),meter=node('progress')
 const ceiling=state.checks.budget,used=usedToday(g),custom=setting('model_limit')>=0
 const number=field('model_limit','每日请求次数','填 0 关闭本群模型请求。',sync)
 const input=number.querySelector('input')
 input.min=0;input.max=ceiling
 number.hidden=!custom
 const line=node('label','自定义本群上限','toggle-row quota-toggle')
 const toggle=toggleInput('自定义本群上限',custom,on=>{
  number.hidden=!on
  input.value=on?ceiling:-1
  put('model_limit',+input.value);sync()
 })
 line.append(toggle)
 function sync(){
  const limit=dailyLimit(config())
  text.textContent='今日已用 '+used+' / '+limit+' 次'
  meter.max=Math.max(1,limit);meter.value=Math.min(used,limit)
  meter.setAttribute('aria-label',text.textContent)
 }
 sync()
 top.append(text,node('small','今日复用 '+(g.cache_hits||0)+' 次'),meter)
 return card('模型授权与额度','spark',modelAccess(),top,
  hint('全局上限为每群每天 '+ceiling+' 次，按北京时间重置。各场景共用额度。'),
  line,number,field('model_cache_seconds','重复消息复用（秒）','仅复用本群相同消息的明确判定。0 关闭，最长 600 秒。'))
}
function receiverCheck(){
 const box=card('接收人检查','users'),action=button('检查接收人',()=>refresh(true),'link')
 const output=node('div','','recipient-list'),current=scope
 const statuses={offline:'机器人离线或无法查询',missing_source:'未找到来源群',missing:'未发现审核群',joined:'机器人已加入',owner:'来源群群主',admin:'来源群管理员',astrbot_admin:'AstrBot 管理员',plugin_admin:'本群机器人管理员',member:'无审核权限',unknown:'身份待核实',blocked:'操作人权限受限'}
 const results={success:'已发送',failed:'投递失败',blocked:'权限不足',unconfigured:'未配置'}
 let serial=0,timer
 box.querySelector('.config-head').append(action)
 box.append(hint('核对来源群的 QQ、插件和 AstrBot 管理员身份，不发消息。最近结果来自投递记录，发送成功不代表对方已读。'),output)
 function read(){
  const v=config(),mode=reviewMode(v)
  return {review_mode:mode,review_users:v.review_users,review_group:mode==='custom'?v.review_group:''}
 }
 async function refresh(check){
  const ticket=++serial
  clearTimeout(timer)
  const values=read()
  const valid=()=>ticket===serial&&current===scope&&box.isConnected&&page==='settings'
  if(!valid())return
  action.disabled=true;action.textContent=check?'检查中…':'检查接收人'
  output.replaceChildren(hint(check?'正在查询机器人和群成员身份…':'正在读取投递记录…'))
  try{
   const out=await api.apiPost('action',{action:'review_status',scope:current,values,check})
   if(!valid())return
   if(out.error){output.replaceChildren(hint(out.error));return}
   output.replaceChildren()
   if(!out.rows.length){output.append(hint('未设置审核接收人。'));return}
   for(const r of out.rows){
    const title=(r.dest<0?(-r.dest===+current.split(':')[1]?'本群 ':'审核群 '):'QQ ')+Math.abs(r.dest)
    const desc=r.last?'最近 '+local(r.last[0])+' · '+(results[r.last[1]]||tr(r.last[1])):'暂无投递记录'
    const item=node('div','','recipient-row')
    item.append(pair(title,desc))
    if(r.role)item.append(node('span',statuses[r.role]||'未知','pill '+(['joined','owner','admin','astrbot_admin','plugin_admin'].includes(r.role)?'green':'amber')))
    output.append(item)
   }
  }catch{if(valid())output.replaceChildren(hint('暂时无法检查，请稍后重试。'))}
  finally{if(valid()){action.disabled=false;action.textContent='检查接收人'}}
 }
 return {box,schedule(){
  serial++;clearTimeout(timer);action.disabled=true
  output.replaceChildren(hint('正在读取投递记录…'))
  timer=setTimeout(()=>refresh(false),200)
 }}
}
function routingView(left,right){
 const recipients=receiverCheck()
 let mode=reviewMode(config())
 const details=node('div','','destination'),intro=hint(''),summary=node('div','','destination-summary')
 const choose=node('select');choose.id='routeChoices';choose.setAttribute('aria-label','选择审核群')
 const manual=field('review_group','审核群号','机器人需要已加入该群。',update)
 details.append(choose,manual)
 const target=segment('review_mode',modeOptions,mode,id=>{mode=id;update()})
 const people=field('review_users','私聊通知','留空不私聊。最多 20 个 QQ，可填本群群主、群管理员、机器人管理员或 AstrBot 管理员。',()=>{
  if(setting('review_mode')==='auto')put('review_mode',mode)
  update()
 })
 function update(){
  details.hidden=mode!=='custom'
  const v={...config(),review_mode:mode}
  const local=mode==='current'||(mode==='custom'&&v.review_group===scope.split(':')[1])
  intro.textContent=local?'本群能看到入群申请资料和脱敏摘要。群消息复核会引用原发言并 @ 发言人，申诉原文仍隐藏。':mode==='custom'?'审核详情在指定群里可见，请选可信的管理群。':'仅向下方指定的 QQ 私聊。留空则不发审核通知。'
  recipients.schedule()
  summary.replaceChildren(icon('notices'),node('b','接收位置'),node('span',routeLabel(v)))
 }
 update()
 left.append(card('审核通知发到哪里','notices',target,intro,details,people,summary),recipients.box)
 right.append(card('审核提醒','clock',
  field('review_reminder','到期前提醒','提前 1 至 14 分钟，填 0 关闭。'),
  field('review_role_watch','机器人权限异常提醒','失去群管理权限或恢复时通知。'),
  fold('异常处理','模型异常、投递失败与审核超时',
   field('failure_policy'),field('quota_policy'),field('sensitive_policy'),field('delivery_policy'),field('timeout_policy'))),
  card('在 QQ 中处理','chat',
   hint('来源群的群主、群管理员、机器人管理员和 AstrBot 管理员均可审核。指定群与私聊也按来源群权限判断。'),
   hint('只有 AstrBot 管理员能复核自己发的群消息，判定违规则按本群规则处理。管理员直接执行的指令不发送审批通知。'),
   hint('入群用「通过」「拒绝」「忽略」，群消息用「违规」「正常」「忽略」。按通知中的指令带编号回复，支持引用时也可直接引用。'),
   hint(state.checks?.review_recovery===false?'当前缺少稳定的加密密钥。服务重启后，入群等含凭据的旧申请需在 QQ 中核对。':'重启后可继续处理有效的待办，截止时间不变。处理失败时请到「操作审计」查看具体原因。'),
   button('编辑全局审核文案',()=>change('*','reviewTexts'),'link')))
 reviewChoices()
}
function groupManagement(left,right){
 const role=hint('');role.id='currentRobotRole'
 const kick=state.groups[scope].checks?.kick_authorized
 const risk=node('div','','actions')
 risk.append(button('高危指令授权',()=>runtime.open(scope,'risk')),
  node('span',kick?'踢人已授权':'踢人未授权','pill '+(kick?'green':'gray')))
 const rules=field('group_rules','公开群规','欢迎语可插入「群规」变量，最多 300 字。')
 const use=button('使用通用群规',()=>{
  const text=$('field-group_rules')
  if(text.value.trim()&&!confirm('用通用群规替换当前草稿中的群规？'))return
  text.value=state.rule_templates.general.public;text.dispatchEvent(new Event('input'));text.focus()
 },'link')
 left.append(card('群规','rules',rules,use),
  card('发言统计','dashboard',flag('stats','开启统计','仅记录开启期间的发言。管理员在群里发送「@机器人 发送群聊统计」可获取总榜图，也可加「今天」「本周」「本月」「今年」。',[
   button('查看群聊统计',()=>setting('stats')&&!state.groups[scope].effective.stats?note('先保存本群开启统计，再查看榜单。'):change(scope,'dashboard'),'link'),
   fold('定时推送和里程碑','可选，默认不推送。',
    field('report_at','每天推送时间','北京时间。留空关闭，主动推送需本群自动操作授权。'),
    field('period','定时榜单周期','只影响定时推送，查看统计时可自由切换周期。'),
    field('report_image','推送图片榜单','开启后推送发言排行图。关闭时保留文字榜和操作榜。'),
    field('milestone','每日里程碑间隔','填 0 关闭。'))
  ])))
 const activeScope=scope
 right.append(card('管理指令','settings',
   risk,
   hint('发「@机器人 踢人状态」或「唤醒词，踢人状态」查看本群开关和限额。'),
   button('运行设置与本群授权',()=>runtime.open(scope,'access'),'link'),
  field('votes','投票门槛','填 0 关闭。'),
  fold('无法识别的管理指令','仅辅助识别，所有操作都要校验权限。',fallbackFields('command'))),
  adminCard({node,button,card,pair,hint,icon,note,confirm:decisionDialog,
   groupName:groupName(activeScope),scope:activeScope,post:body=>api.apiPost('action',body),
   current:()=>scope===activeScope&&page==='settings'&&section===3,busy:()=>busy,lock:value=>{busy=value}
  }),modelSettings(),
  card('机器人权限','users',role,
   button('查看权限与配置',()=>showChecks(scope),'link'),button('前往群聊管理',()=>change(scope,'directory'),'link')))
}
function lockGroupTools(on){
 $('groupTools').inert=on
 $('scope').disabled=$('mobileGroups').disabled=on
}
function fields(){
 overview()
 const tabs=$('categories'),container=$('fields')
 tabs.replaceChildren()
 const icons=['add','shield','notices','settings']
 sections.forEach((name,i)=>{
  const tab=button(name,()=>{if(section!==i){$('status').hidden=true;section=i;fields();window.scrollTo(0,0)}},section===i?'active':'')
  tab.setAttribute('aria-pressed',String(section===i))
  tab.prepend(icon(icons[i]));tabs.append(tab)
 })
 const left=node('div','','config-stack'),right=node('div','','config-stack')
 container.replaceChildren(left,right)
 const data=state.groups[scope]
 const alerts=[]
 if(data.checks?.policy==='invalid'||data.checks?.policy==='conflict')alerts.push('管理范围异常，请先核对机器人和所在群。')
 else if(section!==3&&!state.stop&&!state.simulate&&!data.checks?.auto)alerts.push('本群暂未授权自动操作，入群处理和自动处罚不会执行。')
 if(section===1&&data.paused_until>Date.now()/1000)alerts.push('消息处罚暂停至 '+new Date(data.paused_until*1000).toLocaleString('zh-CN'))
 if(section===1&&setting('recall')&&!data.checks?.messages)alerts.push('本群尚未授权「撤回与精华」，确认违规后也无法撤回消息。')
 if(alerts.length){
  const warning=node('div','','check-warning runtime-warning')
  warning.append(node('span',alerts.join(' ')))
  if(data.checks?.policy==='enabled'&&(!data.checks.auto||!data.checks.messages))warning.append(button('本群授权',()=>runtime.open(scope,'access'),'link'))
  container.prepend(warning)
 }
 ;[joinView,contentView,routingView,groupManagement][section](left,right)
 updateGroupRole();loadRoles([scope])
 $('trial').hidden=section>1
 changes()
}

const partTitles={public:'公开群规',message:'群消息固定规则',join:'入群固定规则',identity:'群名片与头衔',appeal:'申诉',words:'违禁词',behavior:'刷屏与重复消息',llm_rules:'群消息 LLM 规则',join_llm_rules:'入群 LLM 规则'}
const partsFor={public:['public'],join:['join','join_llm_rules'],message:['message','words','behavior','llm_rules'],appeal:['appeal'],card:['identity'],title:['identity']}
function openLibrary(){change('*','library')}
function templateLines(k,value){
 if(k==='public')return value.split('\n')
 if(k==='behavior'){
  const lines=[]
  if(value.flood)lines.push(value.window+' 秒内达到 '+value.flood+' 条')
  if(value.duplicate_limit)lines.push('连续重复 '+value.duplicate_limit+' 条')
  if(value.night)lines.push('宵禁 '+value.night)
  lines.push('命中后'+choices.behavior_action[value.behavior_action])
  return lines
 }
 return value.map(r=>typeof r==='string'?r:fixedScenes[r.scene]+' · '+ruleName(r)+'　'+fixedActions[r.action]+(r.enabled?'':'（停用）'))
}
function revealRules(scene){
 section=scene==='join'?0:1
 change(scope,'settings')
 const block=$('fixed-'+scene)
 if(!block)return
 const fold=block.closest('details')
 if(fold)fold.open=true
 block.scrollIntoView({block:'nearest'})
}
function setCatalog(out){
 state={...state,rule_templates:out.rule_templates}
 for(const [key,sources] of Object.entries(out.source_states||{})){
  if(state.groups[key])state.groups[key].sources=sources
 }
}
function versions(){
 const saved=drafts.get(scope)
 return {rev:saved?.rev??state.groups[scope].rev,shared_rev:saved?.shared_rev??state.groups['*'].rev}
}
function applyPlan(out){
 draft={...draft,...out.patch};changes()
 if(out.receipt?.items?.length&&dirty){
  const list=drafts.get(scope).sources
  const previous=list.find(v=>v.template===out.receipt.template)
  if(previous)previous.items=[...new Set([...previous.items,...out.receipt.items])]
  else list.push(out.receipt)
 }
}
function decisionDialog(title,lines,caption,cancel='回去调整'){
 return new Promise(resolve=>{
  const host=node('dialog'),body=node('div','','rule-body warning-list'),actions=node('div','','dialog-actions')
  for(const line of lines)body.append(node('p',line))
  actions.append(button(cancel,()=>host.close()),button(caption,()=>host.close('yes'),'primary'))
  host.addEventListener('close',()=>{host.remove();resolve(host.returnValue==='yes')},{once:true})
  document.body.append(host);showDialog(title,body,actions,host)
 })
}
async function confirmRules(values,group){
 const check=await api.apiPost('action',{action:'rule_check',scope:group,values})
 if(check.error)throw Error(check.error)
 if(!check.issues.length)return true
 return decisionDialog('发现 '+check.issues.length+' 处规则冲突',check.issues.map(v=>v.text),'保留规则并保存')
}
function sourceLabel(rule){
 const g=state.groups[scope]
 for(const source of g.sources||[]){
  for(const [pos,changed] of source.fixed){
   const old=g.effective.fixed_rules[pos]
   if(old&&old.scene===rule.scene&&old.mode===rule.mode&&old.value===rule.value){
    return source.name+(changed||old.action!==rule.action||old.enabled!==rule.enabled?' · 本群已改':'')
   }
  }
 }
 return ''
}
async function sourceDetails(source,goBack){
 if(busy)return
 const current=scope,request={action:'template_diff',scope:current,family:source.family,values:draft,...versions()}
 busy=true;dialog.inert=true
 try{
  const result=await api.apiPost('action',request)
  if(result.error)throw Error(result.error)
  const area=node('div','','rule-body source-body'),actions=node('div','','dialog-actions')
  const error=node('small','','inline-error'),choices=new Map(),list=node('div','','source-rows')
  const same=fold('与模板一致','无需调整')
  const summary=node('small')
  const submit=button('加入本群草稿',async()=>{
   if(busy||scope!==current)return
   const selected=[...choices].filter(([,box])=>box.checked).map(([ref])=>ref)
   if(!selected.length)return
   busy=true;dialog.inert=true
   try{
    const out=await api.apiPost('action',{...request,template:result.template,items:selected})
    if(out.error){error.textContent=out.error;dialog.scrollTop=dialog.scrollHeight;return}
    applyPlan(out);dialog.close()
    note('已把 '+selected.length+' 项更新加入本群草稿，保存后生效')
    render()
   }catch(e){error.textContent=e.message||'无法生成更新草稿'}
   finally{busy=false;dialog.inert=false;changes()}
  },'primary')
  function sync(){
   const n=[...choices.values()].filter(box=>box.checked).length
   submit.disabled=n===0;summary.textContent='已选 '+n+' 项'
  }
  let matched=0
  for(const row of result.rows){
   if(row.status==='一致'){
    same.querySelector('.fold-body').append(hint(row.part+' · '+row.current));matched++;continue
   }
   const line=node(row.ref?'label':'div','','source-row')
   const text=node('div'),badge=node('span',row.status,'pill '+(row.ref?'':'gray'))
   text.append(node('b',row.part),badge)
   if(row.ref){
    const box=node('input');box.type='checkbox';box.onchange=sync
    choices.set(row.ref,box);line.append(box)
   }
   if(row.status!=='新增')text.append(node('p','本群　'+row.current))
   if(row.original!==row.current&&row.original!=='无')text.append(node('small','引用时　'+row.original))
   if(row.latest!=='无')text.append(node('p','模板　'+row.latest))
   line.append(text);list.append(line)
  }
  same.querySelector('summary small').textContent=matched+' 项'
  area.append(pair(groupName(current)+' · '+result.name,result.template?
   '只勾选需要的变更。本群已改的规则不会被覆盖，模板移除的规则仍留在本群。':
   '来源模板已删除，本群保留已引用的规则。'),list)
  if(matched)area.append(same)
  area.append(error)
  if(choices.size)actions.append(summary)
  actions.append(button('返回',goBack))
  if(choices.size)actions.append(submit)
  sync();showDialog('模板差异',area,actions)
 }catch(e){
  const error=dialog.querySelector('.inline-error')
  if(error){error.textContent=e.message||'请刷新后重试';dialog.scrollTop=dialog.scrollHeight}
 }finally{busy=false;dialog.inert=false}
}
function sourceList(show,expand){
 const list=state.groups[scope].sources||[]
 if(!list.length)return null
 const total=list.reduce((n,v)=>n+v.updates,0)
 const root=fold('本群已引用',list.length+' 个模板'+(total?' · '+total+' 项可更新':' · 查看本群调整和模板变化'))
 root.classList.add('source-list')
 root.open=!!expand||total>0
 for(const source of list){
  const line=button('',()=>sourceDetails(source,show),'source-link')
  const label=!source.template?'来源已删除':source.updates?source.updates+' 项可更新':'查看差异'
  line.append(pair(source.name,'已引用 '+source.total+' 项'+(source.local?' · 本群已改 '+source.local+' 项':'')),
   node('span',label),icon('right'))
  root.querySelector('.fold-body').append(line)
 }
 return root
}
async function mergeTemplate(template,parts,error,picks){
 if(scope==='*'||busy||!parts.length||!validateDraft())return
 const root=$(page)
 busy=true;root.inert=true;lockGroupTools(true)
 try{
  const out=await api.apiPost('action',{action:'quote_template',scope,template,parts,picks,values:draft,...versions()})
  if(out.error){if(error)error.textContent=out.error;else note(out.error);return}
  if(out.conflicts?.length&&out.added&&!await decisionDialog('引用时发现规则冲突',out.conflicts,'保留本群并继续','取消引用'))return
  if(out.added)applyPlan(out)
  return out
 }finally{busy=false;root.inert=false;lockGroupTools(false);changes()}
}
const templateKinds={pack:'规则模板',regex:'正则模板',notice:'通知文案'}
function templateParts(tpl){
 return Object.keys(partTitles).filter(key=>tpl[key]&&Object.keys(tpl[key]).length)
}
function catalogEntries(){
 const entries=[]
 for(const [id,tpl] of Object.entries(state.rule_templates)){
  const parts=templateParts(tpl),tag=builtinPack(id)?'内置':'自定义'
  entries.push({key:id,id,kind:'pack',name:tpl.name,tag,desc:parts.length+' 项',
   search:parts.flatMap(k=>[partTitles[k],...templateLines(k,tpl[k])]).join(' ')})
 }
 for(const [id,[name,,sample]] of Object.entries(state.templates)){
  entries.push({key:'regex:'+id,id,kind:'regex',name,tag:'内置',search:sample})
 }
 for(const [id,text] of Object.entries(state.notice_templates)){
  entries.push({key:'notice:'+id,id,kind:'notice',name:noticeKinds[id][0],tag:'内置',search:text})
 }
 return entries
}
function catalogOptions(select,entries,current){
 select.replaceChildren()
 for(const [kind,title] of Object.entries(templateKinds)){
  const group=node('optgroup')
  group.label=title
  for(const item of entries.filter(v=>v.kind===kind)){
   group.append(new Option(item.name+(kind==='pack'?' · '+item.tag:''),item.key))
  }
  if(group.children.length)select.append(group)
 }
 if(current)select.value=current
}
function previewPreset(item){
 const wrap=node('div','','preset-detail')
 if(item.kind==='regex'){
  const [,pattern,example]=state.templates[item.id]
  wrap.append(node('b','匹配示例'),node('p',example,'sample-text'))
  if(isRisk(item.id)){
   const details=node('details')
   details.append(node('summary','查看正则表达式'),node('code',pattern))
   wrap.append(hint(riskHint),details)
  }else wrap.append(node('b','正则表达式'),node('code',pattern))
 }else{
  wrap.append(node('p',noticeKinds[item.id][1]),node('p',state.notice_templates[item.id],'sample-text'),
   node('b','可用变量'),node('p',state.notice_variables[item.id].map(name=>'{'+name+'}').join('　')))
 }
 return wrap
}
function previewPart(tpl,key,box){
 const lines=templateLines(key,tpl[key])
 const wrap=node('div','','part-row'),more=node('details'),head=node('summary')
 if(box)wrap.append(box)
 const list=node('div','','part-lines')
 for(const line of lines)list.append(node('p',line))
 const title=node('b',partTitles[key])
 if(box&&['join','join_llm_rules'].includes(key)){
  const actions=tpl[key].map(v=>typeof v==='string'?v.startsWith('允许')?'allow':'deny':v.enabled?v.action:'')
  const automatic=[actions.includes('allow')?'通过':'',actions.includes('deny')?'拒绝':''].filter(Boolean).join('或')
  if(automatic)title.append(node('small','规则优先模式下，命中时可能自动'+automatic+'申请'))
 }
 head.append(title,node('small',key==='behavior'?'检测阈值':lines.length+' 条'),icon('right'))
 more.append(head,list);wrap.append(more)
 return wrap
}
let libraryKey='general',librarySearch=''
function drawLibrary(){
 const root=$('library'),entries=catalogEntries()
 if(!entries.some(item=>item.key===libraryKey))libraryKey='general'
 const grid=node('div','','catalog-grid'),index=node('div','','config-card catalog-index')
 const search=node('input'),list=node('div','','catalog-list'),detail=node('article','','config-card catalog-detail')
 search.type='search';search.placeholder='搜索名称、规则或示例';search.value=librarySearch
 search.setAttribute('aria-label',search.placeholder)
 const add=button('新建模板',()=>editTemplate(),'primary')
 add.prepend(icon('plus'))
 const head=node('div','','option-head')
 head.append(node('h2','模板目录'),add)
 const mobile=node('select')
 mobile.setAttribute('aria-label','查看模板');mobile.className='catalog-select'
 mobile.onchange=()=>choose(mobile.value)
 index.append(head,search,mobile,list);grid.append(index,detail);root.replaceChildren(grid)
 function choose(key){
  libraryKey=key;mobile.value=key
  for(const b of list.querySelectorAll('button'))b.setAttribute('aria-pressed',String(b.dataset.key===key))
  const item=entries.find(v=>v.key===key)
  detail.replaceChildren()
  if(!item){
   detail.append(pair('没有匹配的模板','换个关键词，或清空搜索后查看全部模板。'))
   return
  }
  const header=node('div','','option-head catalog-title'),title=node('div','','config-head')
  title.append(glyph(({pack:'folder',regex:'rules',notice:'notices'})[item.kind]),
   pair(item.name,item.tag+' · '+templateKinds[item.kind]))
  header.append(title);detail.append(header)
  if(item.kind!=='pack'){detail.append(previewPreset(item));return}
  const tpl=state.rule_templates[key],parts=templateParts(tpl),tools=node('div','','actions')
  if(!builtinPack(key))tools.append(button('编辑',()=>editTemplate(key),'primary'))
  tools.append(button('复制为新模板',()=>editTemplate(key,true)))
  if(!builtinPack(key))tools.append(button('删除',()=>removeTemplate(key),'delete-template'))
  header.append(tools)
  if(key==='anti_lure')detail.append(hint(riskHint+'在各群的「入群规则」或「内容审核」中引用。'))
  const all=button('全部展开',()=>{
   const expand=all.textContent==='全部展开'
   for(const d of detail.querySelectorAll('details'))d.open=expand
  },'link')
  const info=node('div','','option-head catalog-meta')
  info.append(node('small','包含 '+parts.length+' 项内容'),all)
  detail.append(info)
  const sync=()=>{all.textContent=detail.querySelector('details:not([open])')?'全部展开':'全部收起'}
  for(const [i,k] of parts.entries()){
   const row=previewPart(tpl,k),d=row.querySelector('details')
   d.open=i===0;d.ontoggle=sync;detail.append(row)
  }
  sync()
 }
 function filter(){
  librarySearch=search.value
  const term=librarySearch.trim().toLowerCase()
  const matched=entries.filter(v=>[templateKinds[v.kind],v.tag,v.name,v.search].join(' ').toLowerCase().includes(term))
  list.replaceChildren()
  for(const [kind,title] of Object.entries(templateKinds)){
   const items=matched.filter(v=>v.kind===kind)
   if(!items.length)continue
   const section=node('div','','catalog-section'),heading=node('h3',title)
   heading.append(node('span',items.length,'counter'));section.append(heading)
   for(const item of items){
    const b=button('',()=>choose(item.key),'catalog-item')
    b.append(node('span',item.name),node('small',item.kind==='pack'?item.tag+' · '+item.desc:''),icon('right'))
    b.dataset.key=item.key;section.append(b)
   }
   list.append(section)
  }
  const key=matched.some(v=>v.key===libraryKey)?libraryKey:matched[0]?.key
  catalogOptions(mobile,matched,key);mobile.hidden=!matched.length
  choose(key)
 }
 search.oninput=filter;filter()
 list.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'})
}
async function removeTemplate(key){
 const title=state.rule_templates[key].name
 if(busy||!confirm('删除模板「'+title+'」？已引用的群会保留各自的规则。'))return
 busy=true;$('library').inert=true
 try{
  const out=await api.apiPost('action',{action:'remove_template',scope:'*',template:key})
  if(out.error)return note(out.error)
  setCatalog(out);libraryKey='general';librarySearch='';drawLibrary()
  note('模板已删除，已引用的群不受影响')
 }finally{busy=false;$('library').inert=false}
}
// 模板编辑器使用独立表单。保存与取消都不读取或修改某个群的草稿。
function editTemplate(key,copy=false){
 if(busy)return
 const tpl=state.rule_templates[key]||{},editing=!!key&&!copy
 const body=node('div','','rule-body pack-editor'),actions=node('div','','dialog-actions')
 const error=node('small','','inline-error')
 error.setAttribute('role','alert')
 function labeled(name,field){
  const label=node('label',name,'pack-field')
  field.setAttribute('aria-label',name);label.append(field)
  return label
 }
 const name=node('input')
 name.maxLength=32;name.placeholder='例如 · 学习交流群'
 name.value=copy?Array.from(tpl.name).slice(0,27).join('')+' 副本':tpl.name||''
 const text={}
 function multiline(k,title,placeholder,n=3){
  const field=text[k]=node('textarea')
  field.placeholder=placeholder;field.rows=n
  field.value=Array.isArray(tpl[k])?tpl[k].join('\n'):tpl[k]||''
  return labeled(title,field)
 }
 const rows=node('div','','fixed-list'),rulesHeader=node('div','','option-head')
 const add=button('添加规则',()=>ruleDialog(rules,-1,setRules),'link')
 add.prepend(icon('plus'))
 const count=node('b')
 rulesHeader.append(count,add)
 let rules
 function setRules(next,i){
  rules=Object.keys(fixedScenes).flatMap(scene=>next.filter(v=>v.scene===scene))
  rows.replaceChildren(rulesHeader)
  count.textContent='固定规则 · '+rules.length+' / 48'
  add.disabled=rules.length>=48
  for(const scene of Object.keys(fixedScenes)){
   const indexes=rules.flatMap((v,index)=>v.scene===scene?[index]:[])
   appendRuleRows(rows,rules,indexes,null,setRules,setRules)
  }
  if(!rules.length)rows.append(hint('可添加关键词、精确匹配或内置正则。'))
  if(i!==undefined)$('pack-rule-'+rules.indexOf(next[i]))?.scrollIntoView({block:'nearest'})
 }
 setRules(['message','join','identity','appeal'].flatMap(k=>tpl[k]||[]))
 const behavior=node('div','','pack-limits'),limits={}
 for(const [k,title,min,max] of [['flood','刷屏条数',0,100],['window','统计窗口（秒）',1,600],['duplicate_limit','连续重复条数',0,100]]){
  const input=limits[k]=node('input')
  input.type='number';input.min=min;input.max=max;input.required=true
  input.value=tpl.behavior?.[k]??state.defaults?.[k]??(k==='window'?10:0)
  behavior.append(labeled(title,input))
 }
 const night=node('input')
 night.placeholder='23:00-06:00';night.value=tpl.behavior?.night||''
 const action=picker('命中后',choices.behavior_action,tpl.behavior?.behavior_action||'observe')
 const more=fold('刷屏、重复消息与宵禁','条数填 0、宵禁留空可关闭对应检测。',behavior,
  labeled('宵禁时段',night),labeled('命中后',action))
 const models=fold('LLM 规则','每行以「允许：」或「拒绝：」开头，每组最多 12 条。',
  multiline('join_llm_rules','入群 LLM 规则','拒绝：入群目的明确为推广博彩'),
  multiline('llm_rules','群消息 LLM 规则','允许：正常讨论或防骗提醒'))
 body.append(labeled('模板名称',name),multiline('public','公开群规','可用于群公告或欢迎语，最多 300 字。',4),
  rows,multiline('words','违禁词','每行一个，空行会自动忽略。',2),more,models,error)
 const lines=k=>text[k].value.split('\n').map(v=>v.trim()).filter(Boolean)
 const save=button('保存模板',async()=>{
  if(busy)return
  if(!name.value.trim()){error.textContent='请填写模板名称';name.focus();return}
  for(const input of Object.values(limits)){
   if(!input.checkValidity()){more.open=true;input.reportValidity();return}
  }
  const values={group_rules:text.public.value.trim(),fixed_rules:rules,words:lines('words'),
   llm_rules:lines('llm_rules'),join_llm_rules:lines('join_llm_rules'),night:night.value.trim(),behavior_action:action.value}
  for(const [k,input] of Object.entries(limits))values[k]=input.valueAsNumber
  busy=true;dialog.inert=true;error.textContent=''
  try{
   if(!await confirmRules(values,'*'))return
   const out=await api.apiPost('action',{action:'save_template',scope:'*',name:name.value.trim(),values,...(editing?{template:key}:{})})
   if(out.error){error.textContent=out.error;return}
   setCatalog(out);libraryKey=out.template;librarySearch=''
   dialog.close();drawLibrary();note('模板已保存，群设置保持不变')
  }catch(e){error.textContent=e.message||'无法保存模板'}
  finally{
   busy=false;dialog.inert=false
   if(error.textContent){
    if(error.textContent.includes('LLM'))models.open=true
    if(error.textContent.includes('宵禁'))more.open=true
    dialog.scrollTop=dialog.scrollHeight
   }
  }
 },'primary')
 actions.append(node('small','仅保存到通用模板库'),button('取消',()=>dialog.close()),save)
 showDialog(editing?'编辑模板':copy?'复制为新模板':'新建模板',body,actions)
 name.focus();name.select()
}
// 所有引用入口都从已打开的群设置进入，模板选择与全局目录互不影响。
function openQuote(scene='',expandSources=false,initialPack='general'){
 if(busy||scope==='*'||page!=='settings')return
 const current=scope,[bot,gid]=current.split(':'),entries=catalogEntries()
 const body=node('div','','rule-body quote-body'),actions=node('div','','dialog-actions quote-actions')
 const context=node('div','','quote-context'),controls=node('div','','quote-controls')
 const select=node('select'),content=node('div','','quote-content'),error=node('small','','inline-error')
 const summary=node('small'),batch=button('批量引用',()=>{
  if(dirty)return warn('请先保存或撤销本群草稿，再批量引用')
  if(state.groups[current].checks?.policy!=='enabled')return warn('请先核对当前群的授权')
  batchTemplate(select.value,state.rule_templates[select.value],chosen(),show,selection())
 },'link')
 function warn(text){
  error.textContent=text;dialog.scrollTop=dialog.scrollHeight
 }
 const saveAs=button('本群规则存为模板',()=>{
  if(dirty)return warn('请先保存本群草稿，再存为模板')
  saveTemplate(show)
 },'link')
 context.append(glyph('users'),pair(groupName(current),'群号 '+gid+' · 机器人 '+bot),saveAs)
 select.setAttribute('aria-label','选择模板');select.id='library-select'
 const kindSelect=picker('模板类型',templateKinds,'pack')
 function chooseType(){
  const items=entries.filter(v=>v.kind===kindSelect.value)
  const first=items.find(v=>(v.kind==='pack'&&v.id===initialPack)||(v.kind==='notice'&&sectionFor(v.id)===section))||items[0]
  select.replaceChildren(...items.map(v=>new Option(v.name+(v.kind==='pack'?' · '+v.tag:''),v.key)))
  select.value=first.key
  draw()
 }
 controls.append(kindSelect,select)
 error.setAttribute('role','alert')
 const apply=button('加入本群草稿',add,'primary')
 apply.id='apply-template'
 actions.append(batch,button('取消',()=>dialog.close()),apply)
 const checks=[],all=node('input')
 all.type='checkbox'
 const chosen=()=>[...new Set(checks.filter(c=>c.box.checked||c.box.indeterminate).map(c=>c.key))]
 function selection(){
  const result={}
  for(const {key,children} of checks){
   for(const [index,child] of children){
    if(child.checked)(result[key]??=[]).push(index)
   }
  }
  return result
 }
 function sync(){
  let count=0,total=0
  for(const {box,children,counter} of checks){
   if(children.length){
    const n=children.filter(([,el])=>el.checked).length
    box.checked=n===children.length;box.indeterminate=n>0&&!box.checked
    counter.textContent=n+' / '+children.length+' 条'
    count+=n;total+=children.length
   }else{count+=Number(box.checked);total++}
  }
  all.checked=count>0&&count===total
  all.indeterminate=count>0&&count<total
  summary.textContent='已选 '+count+' / '+total+' 条'
  batch.disabled=apply.disabled=!count
  error.textContent=''
 }
 function toggleItem(entry,on){
  entry.box.checked=on
  for(const [,child] of entry.children)child.checked=on
 }
 all.onchange=()=>{for(const entry of checks)toggleItem(entry,all.checked);sync()}
 function selectable(tpl,key,preselect,subScene=''){
  const box=node('input')
  const caption=subScene?fixedScenes[subScene]+'固定规则':partTitles[key]
  box.type='checkbox';box.setAttribute('aria-label',caption);box.checked=preselect
  const row=previewPart(tpl,key,box)
  if(subScene)row.querySelector('summary b').textContent=caption
  const entry={key,box,children:[],counter:row.querySelector('summary>small')}
  if(Array.isArray(tpl[key])){
   const target=row.querySelector('.part-lines')
   target.replaceChildren()
   const lines=templateLines(key,tpl[key])
   for(const [i,v] of tpl[key].entries()){
    if(subScene&&v.scene!==subScene)continue
    const child=node('input'),label=node('label','','pick-line')
    child.type='checkbox';child.checked=preselect
    child.onchange=sync;entry.children.push([i,child])
    label.append(child,node('span',lines[i]));target.append(label)
   }
  }
  box.onchange=()=>{toggleItem(entry,box.checked);sync()}
  checks.push(entry)
  return row
 }
 const ruleScene=picker('规则场景',fixedScenes,fixedScenes[scene]?scene:'message')
 const ruleAction=picker('命中动作',fixedActions,'human')
 const item=()=>entries.find(v=>v.key===select.value)
 function draw(){
  const {id,kind}=item()
  content.replaceChildren();error.textContent='';checks.length=0
  saveAs.hidden=kind!=='pack'
  batch.hidden=kind!=='pack'||keys().length<2
  apply.disabled=false
  if(kind==='regex'){
   const options=node('div','','rule-options locked')
   const a=node('label','使用场景'),b=node('label','命中后')
   a.append(ruleScene);b.append(ruleAction);options.append(a,b)
   content.append(previewPreset(item()),options,hint('仅添加这条固定规则，沿用本群审核和处罚设置。'))
   return
  }
  if(kind==='notice'){
   const on=noticeActive(config(),id)
   content.append(previewPreset(item()),hint('文案将放到「'+sections[sectionFor(id)]+'」。'+(on?'本群已开启此通知。':'当前通知关闭，引用文案后仍保持关闭。')))
   if(setting(id)===state.notice_templates[id]){error.textContent='本群已使用此文案';apply.disabled=true}
   return
  }
  const tpl=state.rule_templates[id],parts=templateParts(tpl),preferred=partsFor[scene]
  const bar=node('div','','option-head'),label=node('label','全选','parts-all')
  label.prepend(all);bar.append(label,summary)
  const partList=node('div','','template-parts')
  for(const key of parts){
   if(key==='identity'){
    for(const subScene of ['card','title']){
     if(tpl[key].some(r=>r.scene===subScene))partList.append(selectable(tpl,key,scene===subScene,subScene))
    }
   }else{
    const selected=key!=='join_llm_rules'&&(key!=='join'||builtinPack(id))&&
     !(id==='anti_lure'&&key==='llm_rules')&&!!preferred?.includes(key)
    partList.append(selectable(tpl,key,selected))
   }
  }
  content.append(hint(id==='anti_lure'?lureHint:'展开可逐条勾选。只补充缺少的内容，保存本群后生效。'),bar,partList)
  sync()
 }
 async function add(){
  if(busy||scope!==current||page!=='settings')return
  const {id,kind}=item()
  if(kind==='regex'){
   const row={mode:'template',scene:ruleScene.value,value:id,action:ruleAction.value,enabled:true}
   const next=[...fixedRows(),row]
   if(fixedRows().some(v=>v.scene===row.scene&&v.mode===row.mode&&v.value===id)){
    return warn('此场景已有相同规则，请在固定规则中编辑')
   }
   const problem=fixedError(next)
   if(problem)return warn(problem)
   put('fixed_rules',next);dialog.close();revealRules(row.scene)
   note('已加入'+fixedScenes[row.scene]+'固定规则，保存本群后生效')
   return
  }
  if(kind==='notice'){
   if(setting(id).trim()&&!confirm('用通用文案替换本群草稿中的「'+noticeKinds[id][0]+'」？'))return
   const active=noticeActive(config(),id)
   put(id+'_enabled',active);put(id,state.notice_templates[id])
   dialog.close();openSection(current,sections[sectionFor(id)])
   $('field-'+id+'_enabled')?.scrollIntoView({block:'nearest'})
   note('文案已加入本群草稿。'+(active?'保存本群后生效。':'通知仍关闭，可按需开启。'))
   return
  }
  const parts=chosen()
  error.textContent='';dialog.inert=true
  try{
   const out=await mergeTemplate(id,parts,error,selection())
   if(!out)return
   if(!out.added){
    error.textContent='已保留现有配置，没有需要补充的项。'+(out.conflicts?.length?out.conflicts:out.skipped).slice(0,4).join('、')
    return
   }
   dialog.close()
   const identity=state.rule_templates[id].identity?.[selection().identity?.[0]]?.scene
   const focus=partsFor[scene]?.some(k=>parts.includes(k))&&(!['card','title'].includes(scene)||selection().identity?.some(i=>state.rule_templates[id].identity[i].scene===scene))?scene:
    parts.includes('message')?'message':parts.includes('join')?'join':parts.includes('identity')?identity||'card':
    parts.includes('appeal')?'appeal':parts.includes('join_llm_rules')?'join':parts.length===1&&parts[0]==='public'?'public':'message'
   if(focus==='public')openSection(current,'群管理')
   else revealRules(focus)
   note('已补充 '+out.added+' 项'+(out.skipped.length?'，保留 '+out.skipped.length+' 项已有设置':'')+'。保存本群后生效')
  }catch(e){error.textContent=e.message||'引用失败，请稍后重试'}
  finally{dialog.inert=false;if(error.textContent)dialog.scrollTop=dialog.scrollHeight}
 }
 kindSelect.onchange=chooseType;select.onchange=draw;chooseType()
 body.append(context)
 const linked=sourceList(show,expandSources)
 if(linked)body.append(linked)
 body.append(controls,content,error)
 function show(){showDialog('引用模板',body,actions)}
 show()
}

function render(){
 document.body.classList.toggle('view-stats',page==='dashboard')
 if(page!=='dashboard')statsPage.leave()
 if(groupView()&&scope==='*')page='directory'
 runtime.paint(state)
 const title=pages[page]||(page==='test'?'规则试跑':'群聊配置')
 $('crumb').textContent=title
 if(page==='test'){testForm();$('useModel').checked=false}
 $('title').textContent=page==='home'?'群管概览':page==='settings'?groupName(scope):title
 $('sub').textContent=({
  dashboard:'发送「@机器人 发送群聊统计」获取总榜图片，也可加「今天」「本周」等周期。',
  directory:'每群选择一个机器人。关闭管理后保留规则和统计。',
  home:'点击群聊的发言数查看日榜，点击群名调整设置。',
  settings:'',
  library:'管理可复用的模板。请在各群设置中点击「引用模板」。',
  reviewTexts:'所有机器人共用这套文案。接收位置和审核权限仍在各群单独设置。',
  test:groupName(scope)+' · 使用当前草稿，默认不调用模型。',
  audit:'每群展示最近 50 条处理记录和 30 条自动规则记录。'
 })[page]
 $('scope').replaceChildren(new Option('全部群组','*'))
 for(const k of keys()){
  const [id,groupId]=k.split(':')
  const name=state.groups[k].name?groupName(k)+' · '+groupId:groupName(k)
  $('scope').add(new Option(name+' · 机器人 '+id,k))
 }
 if(page==='dashboard'&&keys().length)$('scope').remove(0)
 $('scope').value=scope
 $('scope').hidden=groupView()||page==='dashboard'||page==='directory'||page==='library'||page==='reviewTexts'||!keys().length
 const tools=$('groupTools')
 tools.replaceChildren();tools.hidden=page!=='settings'
 if(page==='settings'){
  const debug=node('label','调试模式','debug-control')
  debug.title='保存后，本插件在该群产生的回复和推送会带上【Q群管理工具】'
  const toggle=toggleInput('调试模式',setting('debug_mode'),on=>{
   put('debug_mode',on)
   for(const row of document.querySelectorAll('#fields .notice-block'))row.refreshPreview()
   if(on)note('保存后，本群的插件消息将带有【Q群管理工具】')
  })
  toggle.id='field-debug_mode';toggle.name='debug_mode';debug.prepend(toggle)
  const template=button('引用模板',()=>openQuote(['join','message','','public'][section]),'primary')
  template.id='templateQuick';template.prepend(icon('folder'))
  const trial=button('试跑',()=>{$('scenario').value=section===0?'join':'message';change(scope,'test')})
  trial.id='trial';trial.prepend(icon('test'))
  tools.append(debug,trial,template)
 }
 for(const id of [...Object.keys(pages),'settings','test'])$(id).hidden=id!==page
 $('directory').hidden=page!=='directory'&&(page!=='home'||!!keys().length)
 nav()
 if(!$('directory').hidden)drawDirectory()
 if(page==='dashboard')statsPage.draw()
 if(page==='home')home()
 if(page==='settings')fields()
 if(page==='library')drawLibrary()
 else $('library').replaceChildren()
 if(page==='reviewTexts')reviewTexts.draw();else reviewTexts.leave()
 if(page==='audit')audit()
 trialId++;$('result').textContent=''
}

const reviewTexts=createReviewTexts({
 $,node,icon,button,note,post:body=>api.apiPost('action',body),active:()=>page==='reviewTexts',
 busy:()=>busy,lock:v=>{busy=v},confirm:decisionDialog
})
const runtime=createRuntime({
 $,node,icon,button,dialog,showDialog,decisionDialog,toggleInput,note,keys,
 post:body=>api.apiPost('action',body),busy:()=>busy,lock:v=>{busy=v},
 current:()=>scope,group:k=>state.groups[k],
 adopt:next=>{adoptState(next);render()}
})
const statsPage=createDashboard({
 $,node,icon,button,groupName,keys,note,showDialog,dialog,
 post:body=>api.apiPost('action',body),
 current:()=>scope, groups:()=>state.groups, active:()=>page==='dashboard',
 setBusy:value=>{busy=value},
 select:k=>change(k,'dashboard'),
 directory:()=>change('*','directory'),
 settings:openStatsSetting
})
async function refresh(){
 if(busy)return false
 busy=true
 document.querySelector('main').inert=true
 try{
  const next=await api.apiGet('state')
  adoptState(next)
 }finally{busy=false;document.querySelector('main').inert=false}
 render()
 if(drafts.size)note([...drafts.values()].some(d=>d.conflicts.length)?'数据已刷新，请从顶部「待处理」核对冲突项。':'数据已刷新，保留了 '+drafts.size+' 个群的草稿。')
 return true
}
$('scope').onchange=()=>change($('scope').value)
$('refresh').append(icon('refresh'));$('sync').append(icon('plus'));$('rescan').prepend(icon('refresh'))
document.querySelector('.search').prepend(icon('search'))
$('refresh').onclick=run(async()=>{if(await refresh())await scan(true)});$('search').oninput=list
$('sync').onclick=run(()=>{if(state)change(scope,'directory')})
$('rescan').onclick=run(()=>scan(true))
$('discard').onclick=()=>{if(!confirm('撤销本群所有未保存的修改？'))return;draft={...state.groups[scope].values};render()}
function validateDraft(){
 const bounds={model_limit:[-1,100000],model_cache_seconds:[0,600],flood:[0,100],duplicate_limit:[0,100],window:[1,600],seconds:[1,3600],repeat:[1,10],fuse_limit:[1,3],fuse_minutes:[1,60],newcomer:[0,3600],join_level:[0,200],join_attempts:[0,100],milestone:[0,100000],votes:[0,100]}
 function invalid(key,msg){
  if(dialog.open)dialog.close()
  section=sectionFor(key);page='settings';render()
  const input=$('field-'+key)
  if(input){
   for(let parent=input.parentElement;parent&&parent!==$('fields');parent=parent.parentElement){
    if(parent.tagName==='DETAILS')parent.open=true
    parent.hidden=false
   }
   const holder=input.closest('.option-row,.notice-content')||input.parentElement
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
 if(reviewMode(cfg)==='custom'&&!/^[1-9][0-9]{4,11}$/.test(cfg.review_group))return invalid('review_group','请选择审核群或输入正确的群号')
 const users=cfg.review_users
 if(users.includes(scope.split(':')[0])||users.length>20||new Set(users).size!==users.length||users.some(v=>!/^[1-9][0-9]{4,11}$/.test(v)))return invalid('review_users','最多 20 个不同的有效 QQ 号，不能包含机器人')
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
 if(drafts.get(scope)?.conflicts.length)return draftPanel.compare(scope)
 if(!validateDraft())return
 if(fixedError(fixedRows()))return note(fixedError(fixedRows()))
 const values={...draft}
 if(reviewMode(config())!=='custom')delete values.review_group
 busy=true;changes();$('settings').inert=true;lockGroupTools(true)
 try{
  if(!await confirmRules(values,scope))return
  const data={action:'save',scope,...versions(),values,sources:drafts.get(scope)?.sources}
  let out=await api.apiPost('action',data)
  if(out.error?.includes('草稿引用的模板')&&await decisionDialog('模板版本已变化',[out.error,'仅保存草稿中的规则，不记录本次的模板来源。'],'仅保存规则')){
   out=await api.apiPost('action',{...data,sources:[]})
  }
  if(out.code==='settings_changed'){
   adoptState(await api.apiGet('state'));render()
   if(drafts.get(scope)?.conflicts.length)note('相同设置已被修改，请先处理冲突。')
   else note(dirty?'已同步最新设置，草稿已保留。请核对后再次保存。':'已同步最新设置。')
   return
  }
  if(out.error)return note(out.error)
  adoptState(out,scope);render();note(groupName(scope)+' · 已保存')
 }finally{busy=false;$('settings').inert=false;lockGroupTools(false);changes()}
})
$('back').onclick=()=>change(scope,'settings')
function testForm(event){
 if(!event||event.target===$('scenario')){
  const select=$('trialSample')
  const rules=fixedRows().filter(r=>r.enabled&&r.scene===$('scenario').value&&r.mode==='template')
  select.closest('label').hidden=!rules.length
  select.replaceChildren(new Option('选一条示例填入下方，仍可编辑',''),...rules.map(r=>new Option(ruleName(r),r.value)))
 }
 for(const id of ['count','clock','streak'])$(id).closest('label').hidden=$('scenario').value!=='message'
 $('back').textContent=dirty?'返回本群 · 未保存':'返回本群'
 trialId++;$('result').replaceChildren()
}
$('trialSample').onchange=()=>{
 const sample=state.templates[$('trialSample').value]
 if(!sample)return
 $('text').value=sample[2];$('useModel').checked=false
 $('trialSample').value='';$('text').focus()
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
window.addEventListener('beforeunload',event=>{if(drafts.size||reviewTexts.dirty()){event.preventDefault();event.returnValue=''}})

run(async()=>{
 for(let i=0;i<60&&!api;i++){api=window.AstrBotPluginView||window.AstrBotPluginPage;if(!api)await new Promise(r=>setTimeout(r,100))}
 if(!api)throw Error('请在 AstrBot 插件页打开')
 if(api.ready)await api.ready()
 await refresh()
 const hash=location.hash.slice(1)
 if(Object.hasOwn(pages,hash))change('*',hash)
 if(hash==='notices')openSection('*','入群规则')
 if(hash==='templates')openLibrary()
 if(hash==='fixed')openSection('*','内容审核')
 if(hash==='rules')openSection('*','入群规则')
 if(hash==='test')change('*','test')
 run(()=>scan(false))()
})()
