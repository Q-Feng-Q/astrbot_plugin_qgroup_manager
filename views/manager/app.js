const $=id=>document.getElementById(id)
const node=(tag,text)=>{const el=document.createElement(tag);el.textContent=text;return el}
const note=text=>$('status').textContent=text
const labels={builtin:'内置广告词检查',recall:'处罚时尝试撤回原消息',escalate:'24 小时内重复违规加倍',join_level:'自动通过最低等级',join_attempts:'24 小时申请次数上限（0 关闭）',newcomer:'新人禁言秒数（0 关闭）',join_block:'拒绝入群 QQ（每行一个）',leave_review:'退群后再入需复核',votes:'投票门槛（0 关闭）',report_at:'榜单推送时间 HH:MM',period:'榜单周期（昨日、日周月年总）',stats:'发言统计',milestone:'每日里程碑间隔（0 关闭）',words:'违禁词（每行一个）',exempt:'免检 QQ（每行一个）',flood:'刷屏条数（0 关闭）',window:'统计窗口秒数',night:'宵禁 23:00-06:00',repeat:'一分钟内触发次数',seconds:'禁言秒数',punish:'启用自动处罚',join_mode:'入群审核',join_allow:'通过回答（完全一致）',join_deny:'拒绝词（包含）',welcome:'欢迎语（{qq} 为群员）',farewell:'退群提示'}
let api,state,scope='*',draft={},page='settings',dirty=false
const run=fn=>async()=>{try{await fn()}catch(e){note(e.message||'操作失败')}}
function button(text,fn){const b=node('button',text);b.type='button';b.onclick=run(fn);return b}
function choose(key){
 if(dirty&&!confirm('放弃未保存的修改？'))return
 scope=key;dirty=false;draft={...state.groups[key].values};render()
}
function list(){
 $('groups').replaceChildren()
 for(const k of Object.keys(state.groups)){
  const name=state.groups[k].name||'';if(k!=='*'&&!(name+k).includes($('search').value.trim()))continue
  const b=button(k==='*'?'默认模板':name+' '+k.replace(':',' · '),()=>choose(k))
  if(scope===k)b.className='active'
  $('groups').append(b)
 }
}
function fields(){
 $('fields').replaceChildren()
 for(const [key,title] of Object.entries(labels)){
  const v=draft[key]??state.groups['*'].effective[key]
  const row=node('label',title), el=node(key==='join_mode'?'select':Array.isArray(v)?'textarea':'input','')
  el.name=key;el.setAttribute('aria-label',title)
  if(key==='join_mode')for(const [id,name] of Object.entries({off:'关闭',manual:'人工审批',rules:'固定规则优先'}))el.add(new Option(name,id))
  if(typeof v==='boolean'){el.type='checkbox';el.checked=v}
  else{if(typeof v==='number')el.type='number';el.value=Array.isArray(v)?v.join('\n'):v}
  el.oninput=()=>{dirty=true;draft[key]=typeof v==='boolean'?el.checked:typeof v==='number'?Number(el.value):Array.isArray(v)?el.value.split('\n').map(x=>x.trim()).filter(Boolean):el.value;note('有未保存的修改')}
  row.append(el)
  if(scope!=='*')row.append(button(key in draft?'恢复继承':'继承中',()=>{delete draft[key];dirty=true;fields()}))
  $('fields').append(row)
 }
}
function table(root,title,heads,rows){
 root.append(node('h2',title))
 if(!rows?.length){root.append(node('p','暂无记录'));return}
 const t=node('table',''),head=t.insertRow()
 for(const name of heads)head.append(node('th',name))
 for(const row of rows){const tr=t.insertRow();for(const val of row)tr.insertCell().textContent=val}
 root.append(t)
}
function render(){
 const data=state.groups[scope]
 $('mode').textContent=state.stop?'全局急停':state.simulate?'全局模拟':'全局允许执行 · 仍受单群限制'
 $('title').textContent=scope==='*'?'默认模板':'群 '+scope.split(':')[1]
 note(dirty?'有未保存的修改':'配置版本 '+data.rev+' · 自动动作还需在插件配置中单独授权')
 list();fields()
 $('tabs').replaceChildren()
 for(const [id,title] of Object.entries({settings:'群设置',test:'规则试跑',review:'待审批',audit:'操作审计'})){
  const b=button(title,()=>{page=id;render()});$(id).hidden=page!==id
  if(page===id)b.className='active'
  $('tabs').append(b)
 }
 $('reset').hidden=scope==='*'
 $('versions').replaceChildren(new Option('历史版本预览',''))
 for(const [rev] of data.history)$('versions').add(new Option('版本 '+rev,rev))
 const review=$('review');review.replaceChildren(node('h2','入群申请'))
 if(!data.joins?.length)review.append(node('p','暂无申请'))
 for(const [key,uid] of data.joins||[]){
  const row=node('p','QQ '+uid+' ')
  for(const [action,title] of Object.entries({pass:'通过',reject:'拒绝',ignore:'忽略'}))
   row.append(button(title,async()=>{if(!confirm(title+' '+uid+' 的申请？'))return
    const res=await api.apiPost('action',{action,scope,key});await refresh();note(res.message)}))
  review.append(row)
 }
 table(review,'待复核申诉（在群内回复 处理申诉 编号）',['编号','成员','原因'],data.appeals)
 table(review,'高风险申请（需在群内确认身份）',['编号','申请人','操作','参数'],data.pending)
 const a=$('audit');a.replaceChildren()
 table(a,'模型调用（仅统计供应商返回的用量）',['日期','用途','次数','Token'],data.models)
 table(a,'按判定来源统计',['来源','记录数'],data.usage)
 table(a,'处理记录',['时间 UTC','操作人','目标','操作','规则','结果'],data.audit)
 table(a,'自动规则',['时间','成员','原因','结果'],data.violations?.map(([t,...r])=>[new Date(t*1000).toLocaleString(),...r]))
}
async function refresh(){
 if(dirty&&!confirm('刷新将放弃未保存的修改，继续？'))return
 state=await api.apiGet('state');dirty=false;choose(state.groups[scope]?scope:'*')
}
$('sync').onclick=run(async()=>{if(dirty)return note('请先保存修改');state=await api.apiPost('action',{action:'sync',scope});choose(scope);note('已同步已建立连接的机器人群名')})
$('refresh').onclick=run(refresh);$('search').oninput=list
$('save').onclick=run(async()=>{
 const key=scope
 const updated=await api.apiPost('action',{action:'save',scope:key,rev:state.groups[key].rev,values:draft})
 state=updated;dirty=false;choose(key);note('保存成功')
})
$('run').onclick=run(async()=>{
 const r=await api.apiPost('action',{action:'test',scope,values:{...state.groups['*'].effective,...draft},actor:$('actor').value,text:$('text').value,count:$('count').value,clock:$('clock').value})
 $('result').textContent='消息判定 '+r.rule+' · 入群判定 '+r.join
})
function preview(obj){
 if(!obj||typeof obj!=='object'||Array.isArray(obj)||Object.keys(obj).some(k=>!Object.hasOwn(labels,k)))throw Error('配置格式无效')
 draft={...obj};dirty=true;fields();note('预览中，保存后生效')
}
$('reset').onclick=run(()=>preview({}))
$('versions').onchange=run(()=>{const entry=state.groups[scope].history.find(x=>String(x[0])===$('versions').value);if(entry)preview(entry[1])})
$('export').onclick=()=>{const a=node('a','');a.download='group-settings.json';a.href=URL.createObjectURL(new Blob([JSON.stringify(draft,null,2)]));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}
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
run(async()=>{
 for(let i=0;i<60&&!api;i++){api=window.AstrBotPluginView||window.AstrBotPluginPage;if(!api)await new Promise(r=>setTimeout(r,100))}
 if(!api)throw Error('请在 AstrBot 插件页打开')
 if(api.ready)await api.ready()
 await refresh()
})()
