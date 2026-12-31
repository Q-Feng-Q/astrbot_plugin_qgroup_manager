// 名单独立保存，不把授权放进群规草稿或模板。
export function adminCard({node,button,card,pair,hint,icon,note,confirm,post,scope,groupName,current,busy,lock}){
 const [bot,gid]=scope.split(':')
 const box=card('机器人管理员','users'),head=box.querySelector('.config-head')
 box.id='pluginAdmins'
 const count=node('span','', 'pill gray')
 const refresh=button('刷新',load,'link')
 refresh.prepend(icon('refresh'));refresh.setAttribute('aria-label','刷新机器人管理员')
 head.append(count,refresh)
 const search=node('div','','admin-search'),field=node('input')
 field.placeholder='QQ 号、昵称或群名片';field.maxLength=80;field.autocomplete='off'
 field.setAttribute('aria-label','查找机器人管理员候选人')
 const find=button('查找',lookup,'primary')
 find.prepend(icon('search'))
 search.append(field,find)
 const message=node('div','','admin-state'),choices=node('div','','admin-candidates')
 const roster=node('div','','admin-roster')
 message.setAttribute('role','status')
 roster.setAttribute('aria-label','本群机器人管理员')
 const tip=node('details','','admin-tip')
 tip.append(node('summary','查看权限及群主指令'),
  hint('可执行本群已开放的管理指令，也能处理指定会话中的本群审核。高风险操作仍需另一个人确认。不能转授权限、任免 QQ 官方管理员或进入 AstrBot 后台。'),
  node('code','@机器人 添加机器人管理员 @群友'),
  node('code','@机器人 移除机器人管理员 @群友'),
  node('code','@机器人 机器人管理员列表'))
 box.append(hint('只在本群生效，不占 QQ 管理员名额。确认后立即保存，成员退群时自动移除。'),search,message,choices,roster,tip)
 const names=new Map()
 let data=null,serial=0,saving=false
 const live=()=>box.isConnected&&current()
 const request=(action,values={})=>post({action,scope,...values})
 const show=(text='',bad=false)=>{
  message.textContent=text;message.classList.toggle('invalid',bad)
 }
 function waiting(value){
  box.setAttribute('aria-busy',String(value))
  find.disabled=value||!data;refresh.disabled=value
 }
 function row(person,add){
  const wrap=node('div','','admin-row')
  const title=person.name||names.get(person.qq)||'QQ '+person.qq
  const info=[]
  if(person.name||names.has(person.qq))info.push('QQ '+person.qq)
  if(add&&person.nick&&person.nick!==person.name&&person.nick!=='无')info.push('昵称 '+person.nick)
  if(!add){
   info.push(person.origin==='owner'?'群主添加':'后台添加')
   if(person.issue)info.push(person.issue)
  }
  const exists=add&&data.members.some(m=>m.qq===person.qq)
  const action=button(add?exists?'已添加':'添加':'移除',()=>update(person,add,title),add?'':'link')
  action.disabled=exists
  action.setAttribute('aria-label',(add?'添加':'移除')+' QQ '+person.qq)
  const avatar=node('span',Array.from(title)[0],'admin-initial')
  if(title==='QQ '+person.qq)avatar.replaceChildren(icon('users'))
  wrap.append(avatar,pair(title,info.join(' · ')),action)
  return wrap
 }
 function paint(next){
  data=next
  for(const m of next.members)if(m.name)names.set(m.qq,m.name)
  count.textContent=next.members.length+' 人'
  choices.replaceChildren()
  roster.replaceChildren(...next.members.map(m=>row(m,false)))
  if(!next.members.length)roster.append(hint('还没有机器人管理员，可查找本群成员添加。'))
 }
 async function load(){
  if(saving)return
  const id=++serial
  waiting(true);show('正在读取名单…')
  try{
   const next=await request('plugin_admins')
   if(id!==serial||!live())return
   if(next.error)throw Error(next.error)
   paint(next);show(next.warning)
  }catch(e){
   if(id===serial&&live()){data=null;roster.replaceChildren();choices.replaceChildren();count.textContent='';show(e.message||'名单读取失败，请刷新。',true)}
  }finally{if(id===serial)waiting(false)}
 }
 async function lookup(){
  if(!live()||!data||saving||find.disabled)return
  const term=field.value.trim()
  if(!term){field.focus();show('请输入 QQ 号、昵称或群名片。',true);return}
  const id=++serial
  waiting(true);choices.replaceChildren();show('正在核对本群成员…')
  try{
   const out=await request('plugin_admin_search',{term})
   if(id!==serial||!live())return
   if(out.error)throw Error(out.error)
   const list=out.candidates
   show(list.length>1?'找到 '+list.length+' 位同名成员，请核对 QQ 号。':list.length?'请核对要授权的成员。':'未找到本群成员，请核对昵称或用 QQ 号查找。')
   choices.replaceChildren(...list.map(m=>row(m,true)))
  }catch(e){if(id===serial&&live())show(e.message||'暂时无法查询，请稍后重试。',true)}
  finally{if(id===serial)waiting(false)}
 }
 async function update(person,enabled,title){
  if(!live()||!data||busy()||saving)return
  const rev=data.rev
  const what=enabled?'添加':'移除'
  const ok=await confirm(what+'机器人管理员',[
   groupName+'（群号 '+gid+'） · 机器人 '+bot,
   (title==='QQ '+person.qq?'':title+' · ')+'QQ '+person.qq,
   enabled?'确认后可在本群使用管理指令和人工审核。不会改变 QQ 官方身份、模型或群规则。':'确认后立即撤销本插件授予的管理权限。该成员原有的 QQ 或 AstrBot 管理员身份不受影响。'
  ],'确认'+what,'取消')
  if(!ok||!live()||busy()||saving||rev!==data?.rev)return
  ++serial;saving=true;lock(true);box.inert=true;waiting(true)
  try{
   const out=await request('plugin_admin_change',{enabled,qq:person.qq,rev,confirmed:true})
   if(!live())return
   if(out.latest)paint(out.latest)
   if(out.error){show(out.error,true);return}
   if(enabled&&person.name)names.set(person.qq,person.name)
   field.value='';paint(out);show(out.warning,!!out.warning)
   note('已'+what+'本群机器人管理员 QQ '+person.qq)
  }catch{if(live())show('未能确认操作结果，请刷新名单后核对。',true)}
  finally{box.inert=false;lock(false);saving=false;waiting(false)}
 }
 field.oninput=()=>{if(!data||saving)return;serial++;waiting(false);choices.replaceChildren();show()}
 field.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing){e.preventDefault();find.click()}}
 load()
 return box
}
