// 草稿只留在当前面板内。列表和固定规则作为一个字段比较，不重新排序。
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b)

export function editedKeys(base, values) {
  const keys = new Set([...Object.keys(base), ...Object.keys(values)])
  return [...keys].filter(key => !same(base[key], values[key]))
}

function assign(values, source, key) {
  if (Object.hasOwn(source, key)) values[key] = source[key]
  else delete values[key]
}

function currentSources(sources, changed) {
  const parts = new Set(changed)
  if (parts.has('group_rules')) parts.add('public')
  if (parts.has('fixed_rules')) {
    for (const part of ['message', 'join', 'identity', 'appeal']) parts.add(part)
  }
  if (['flood', 'window', 'night', 'duplicate_limit', 'behavior_action'].some(k => parts.has(k))) {
    parts.add('behavior')
  }
  return sources.map(row => ({
    template: row.template,
    items: row.items.filter(ref => parts.has(ref.split(':')[0]))
  })).filter(row => row.items.length)
}

// 使用服务器原值区分「本群覆盖」与「继承」，值相同但来源不同也需保留。
export function trackDraft(group, shared, values, previous) {
  const changed = editedKeys(group.values, values)
  if (!changed.length) return null
  const conflicts = (previous?.conflicts || []).filter(k => changed.includes(k))
  return {
    rev: group.rev,
    shared_rev: shared.rev,
    name: group.name || previous?.name,
    base: group.values,
    defaults: shared.effective,
    sources: currentSources(previous?.sources || [], changed),
    values, changed, conflicts
  }
}

export function reconcile(saved, group, shared) {
  if (!group) return saved
  const values = {...group.values}
  const conflicts = []
  for (const key of saved.changed) {
    if (same(group.values[key], saved.values[key])) continue
    const changedOnServer = !same(group.values[key], saved.base[key])
    const inheritedChanged = (!Object.hasOwn(saved.base, key) || !Object.hasOwn(saved.values, key))
      && !same(shared.effective[key], saved.defaults[key])
    if (saved.conflicts.includes(key) || changedOnServer || inheritedChanged) conflicts.push(key)
    assign(values, saved.values, key)
  }
  return trackDraft(group, shared, values, {...saved, conflicts})
}

export function applyChoices(saved, choices) {
  const values = {...saved.values}
  for (const key of saved.conflicts) {
    if (choices.get(key) === 'saved') assign(values, saved.base, key)
    else if (choices.get(key) !== 'mine') throw Error('请为每个冲突项选择一个版本')
  }
  return values
}

export function createDraftPanel({$, node, button, dialog, showDialog, drafts, labels,
                                  groups, open, resolve, remove, display, busy}) {
  const badge = $('drafts')
  const title = (scope, item) => groups()[scope]?.name || item.name || '群 ' + scope.split(':')[1]
  const count = item => item.conflicts.length ? item.conflicts.length + ' 项冲突' : item.changed.length + ' 项修改'

  function update() {
    const conflicts = [...drafts.values()].some(item => item.conflicts.length)
    badge.hidden = !drafts.size
    badge.textContent = (conflicts ? '待处理 ' : '未保存 ') + drafts.size
    badge.title = '查看所有群的未保存修改'
    badge.setAttribute('aria-label', badge.title + '，共 ' + drafts.size + ' 个群')
    badge.classList.toggle('has-conflict', conflicts)
  }

  function list() {
    if (busy() || !drafts.size) return
    const body = node('div', '', 'draft-list')
    body.append(node('p', '刷新数据会保留这些修改。关闭或重新加载页面后，未保存的草稿将丢失。'))
    for (const [scope, item] of drafts) {
      const [bot, gid] = scope.split(':')
      const active = !!groups()[scope]
      const row = node('div', '', 'draft-row')
      const info = node('div')
      info.append(node('b', title(scope, item)), node('small', '群号 ' + gid + ' · 机器人 ' + bot))
      const summary = node('span', count(item) + ' · ' + item.changed.map(k => labels[k] || k).join('、'))
      if (item.conflicts.length) summary.classList.add('draft-warning')
      info.append(summary)
      row.append(info)
      if (active) {
        row.append(button(item.conflicts.length ? '处理冲突' : '继续编辑', () => {
          dialog.close()
          open(scope, item.conflicts[0] || item.changed[0])
          if (item.conflicts.length) compare(scope)
        }, 'link'))
      } else {
        info.append(node('small', '本群已关闭管理，不能保存。'))
        row.append(button('放弃草稿', async () => {
          if (await remove(scope, title(scope, item))) {
            update()
            if (drafts.size) list()
            else dialog.close()
          }
        }, 'link'))
      }
      body.append(row)
    }
    const actions = node('div', '', 'dialog-actions')
    actions.append(button('完成', () => dialog.close()))
    showDialog('未保存的群设置', body, actions)
  }

  function compare(scope) {
    const item = drafts.get(scope)
    if (!item?.conflicts.length || busy()) return
    const choices = new Map()
    const body = node('div', '', 'draft-compare')
    const actions = node('div', '', 'dialog-actions')
    body.append(node('p', '以下设置同时被修改。选好后仅更新本群草稿，确认无误再保存。'))
    const apply = button('应用到草稿', () => {
      if (drafts.get(scope) !== item) return
      const values = applyChoices(item, choices)
      dialog.close()
      resolve(scope, values)
    }, 'primary')
    apply.disabled = true
    actions.append(button('稍后处理', () => dialog.close()), apply)
    for (const key of item.conflicts) {
      const field = node('fieldset')
      field.append(node('legend', labels[key] || key))
      for (const [id, caption, source] of [['saved', '已保存', item.base], ['mine', '我的草稿', item.values]]) {
        const option = node('label')
        const radio = node('input')
        radio.type = 'radio'
        radio.name = 'choice-' + key
        radio.value = id
        radio.onchange = () => {
          choices.set(key, id)
          apply.disabled = choices.size !== item.conflicts.length
        }
        const value = display(source[key] ?? item.defaults[key], key)
        const text = (Object.hasOwn(source, key) ? '' : '继承默认 · ') + value
        option.append(radio, node('b', caption), node('span', text))
        field.append(option)
      }
      body.append(field)
    }
    showDialog('处理冲突 · ' + title(scope, item), body, actions)
  }
  badge.onclick = list
  return {update, compare}
}
