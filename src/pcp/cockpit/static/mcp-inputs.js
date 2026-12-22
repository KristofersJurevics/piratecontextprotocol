// Recursively render the reviewed descriptors. Only the server validates the full schema.
const types = {
  string: 'Text',
  integer: 'Number',
  number: 'Decimal',
  boolean: 'Yes / no',
  null: 'Null',
  object: 'Object',
  list: 'List',
  array: 'Choices',
  json: 'JSON',
  enum: 'Selection',
  constant: 'Constant',
}
const modes = { fixed: 'Fixed', agent: 'Agent input', default: 'Default', hidden: 'Hidden' }
const describe = {
  fixed: 'Use the value above for every read.',
  agent: 'Use the value above as a test input. The mapping saves no test value.',
  default: 'Use this value unless the caller provides another.',
  hidden: 'Only the owner supplies this value. Re-enter it for each review.',
}

function el(tag, text, cls) {
  const node = document.createElement(tag)
  if (text !== undefined) node.textContent = text
  if (cls) node.className = cls
  return node
}

function picker(title, entries) {
  const input = el('select')
  input.setAttribute('aria-label', title)
  for (const [key, text] of entries) input.add(new Option(text, key))
  return input
}

function action(text, fn) {
  const button = el('button', text, 'quiet')
  button.type = 'button'
  button.onclick = fn
  return button
}

function fits(spec, value) {
  if (value === undefined) return false
  if (spec.type === 'enum' || spec.type === 'constant') return (spec.choices || [spec.value]).includes(value)
  if (spec.type === 'null') return value === null
  if (spec.type === 'integer') return Number.isSafeInteger(value)
  if (spec.type === 'array' || spec.type === 'list') return Array.isArray(value)
  if (spec.type === 'object') return value !== null && typeof value === 'object' && !Array.isArray(value)
  return typeof value === spec.type
}

function field(p, name, initial, required = true) {
  const node = el('div', undefined, 'mcp-parameter')
  const title = name + (required ? '' : ' (optional)')
  const changed = () => node.dispatchEvent(new Event('input', { bubbles: true }))
  let read
  const complex = ['object', 'list', 'json', 'choice', 'null', 'constant'].includes(p.type)
  let present
  const body = el('div', undefined, 'mcp-body')
  if (complex && !required) {
    const label = el('label')
    present = el('input')
    present.type = 'checkbox'
    present.checked = initial !== undefined
    label.append(present, 'Include ' + name)
    present.oninput = () => {
      if (present.checked) node.append(body)
      else body.remove()
    }
    node.append(label)
  }
  if (!present || present.checked) node.append(body)
  if (p.type === 'object') {
    const group = el('fieldset', undefined, 'mcp-object')
    group.append(el('legend', title))
    const children = p.children.map((child) => {
      const value = initial && Object.hasOwn(initial, child.name) ? initial[child.name] : child.default
      const part = field(child, child.name, value, child.required)
      group.append(part.node)
      return [child.name, part]
    })
    body.append(group)
    read = () =>
      Object.fromEntries(children.map(([key, f]) => [key, f.read()]).filter(([, v]) => v !== undefined))
  } else if (p.type === 'list') {
    const group = el('fieldset', undefined, 'mcp-object')
    const items = el('div', undefined, 'mcp-list')
    const rows = []
    function append(value) {
      if (rows.length >= p.maximum) return
      const row = el('div', undefined, 'mcp-item')
      const child = field(p.item, p.item.title || 'Item', value)
      const del = action('Remove', () => {
        rows.splice(rows.indexOf(child), 1)
        row.remove()
        add.disabled = false
        changed()
      })
      rows.push(child)
      row.append(child.node, del)
      items.append(row)
      add.disabled = rows.length >= p.maximum
    }
    const add = action('+ Add item', () => {
      append(p.item.default)
      changed()
    })
    group.append(el('legend', title), items, add)
    body.append(group)
    for (const value of initial || []) append(value)
    read = () => {
      if (rows.length < p.minimum) throw Error('Add at least ' + p.minimum + ' items for ' + name + '.')
      return rows.map((child) => child.read())
    }
  } else if (p.type === 'choice') {
    const index = p.variants.findIndex((v) => fits(v, initial))
    const kind = picker(
      name + ' input type',
      p.variants.map((v, i) =>
        [
          i,
          v.title ||
            types[v.type] + ' ' + (p.variants.some((c, j) => i !== j && c.type === v.type) ? i + 1 : ''),
        ].map((x) => String(x).trim()),
      ),
    )
    if (index >= 0) kind.selectedIndex = index
    const parts = []
    const slot = el('div')
    body.classList.add('mcp-choice')
    const activate = () => {
      const i = kind.selectedIndex
      const v = p.variants[i]
      parts[i] ??= field(v, name, index === i ? initial : v.default)
      slot.replaceChildren(parts[i].node)
    }
    kind.oninput = activate
    body.append(slot, kind)
    activate()
    read = () => parts[kind.selectedIndex].read()
  } else if (p.type === 'array') {
    const group = el('fieldset'),
      options = el('div', undefined, 'tools checks')
    group.append(el('legend', title), options)
    const choices = p.choices.map((value) => {
      const label = el('label'),
        box = el('input')
      box.type = 'checkbox'
      box.checked = initial?.includes(value) ?? false
      label.append(box, String(value))
      options.append(label)
      return { box, value }
    })
    body.append(group)
    read = () => {
      const values = choices.filter((c) => c.box.checked).map((c) => c.value)
      if (!required && !values.length) return undefined
      if (values.length < p.minimum || values.length > p.maximum)
        throw Error('Check the number of choices for ' + name + '.')
      return values
    }
  } else if (p.type === 'constant' || p.type === 'null') {
    const value = p.type === 'null' ? null : p.value
    body.append(el('strong', title), el('code', JSON.stringify(value)))
    read = () => value
  } else {
    const options = p.type === 'boolean' ? [true, false] : p.choices || []
    const json = p.type === 'json'
    const dateTime = p.type === 'string' && p.format === 'date-time' && !options.length
    const input = el(json ? 'textarea' : options.length ? 'select' : 'input')
    input.required = required
    input.setAttribute('aria-label', name)
    const label = el('label', title + (json ? ' · JSON' : dateTime ? ' · UTC' : ''))
    label.append(input)
    body.append(label)
    if (options.length) {
      input.add(new Option(required ? 'Choose a value' : 'Omit', ''))
      for (const value of options) input.add(new Option(String(value), String(value)))
      if (initial !== undefined) input.selectedIndex = options.indexOf(initial) + 1
    } else if (json) {
      input.rows = 5
      input.spellcheck = false
      input.placeholder = 'Enter valid JSON'
      if (initial !== undefined) input.value = JSON.stringify(initial, null, 2)
    } else {
      if (['integer', 'number'].includes(p.type)) {
        input.type = 'number'
        input.step = p.type === 'integer' ? '1' : 'any'
        input.min = String(Math.max(p.minimum ?? Number.MIN_SAFE_INTEGER, Number.MIN_SAFE_INTEGER))
        input.max = String(Math.min(p.maximum ?? Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER))
      } else if (p.format === 'date') {
        input.type = 'date'
      } else if (dateTime) {
        input.type = 'datetime-local'
        input.step = '0.001'
      } else {
        if (p.minLength != null) input.minLength = Math.min(131072, p.minLength)
        if (p.maxLength != null) input.maxLength = Math.min(131072, p.maxLength)
      }
      if (initial !== undefined)
        input.value = dateTime ? new Date(initial).toISOString().slice(0, -1) : String(initial)
    }
    read = () => {
      if (options.length) {
        if (input.selectedIndex > 0) return options[input.selectedIndex - 1]
      } else if (input.value !== '') {
        if (json) {
          try {
            return JSON.parse(input.value)
          } catch {
            throw Error('Check the JSON for ' + name + '.')
          }
        }
        if (dateTime) return new Date(input.value + 'Z').toISOString()
        if (input.type === 'number') return input.valueAsNumber
        return input.value
      }
      if (required) throw Error('Enter a value for ' + name + '.')
      return undefined
    }
  }
  if (p.description) node.append(el('small', p.description, 'sub'))
  return { node, read: () => (present && !present.checked ? undefined : read()) }
}

function binding(p, saved) {
  const group = el('div', undefined, 'mcp-binding')
  const select = picker(p.name + ' mapping', Object.entries(modes))
  select.className = 'mcp-mode'
  select.value = saved?.mode || 'fixed'
  const first = field(p, p.name, saved ? saved.value : p.default, p.required)
  const detail = el('small', undefined, 'sub')
  const extra = el('div', undefined, 'mcp-override')
  let override
  function sync() {
    detail.textContent = describe[select.value]
    extra.replaceChildren()
    if (select.value === 'default') {
      override ??= field(p, 'Override ' + p.name, undefined, false)
      extra.append(override.node)
    }
  }
  select.oninput = sync
  sync()
  group.append(first.node, select, detail, extra)
  return {
    group,
    apply(draft) {
      const mode = select.value
      const value = first.read()
      const rule = (draft.bindings[p.name] = { mode })
      if (mode === 'fixed' || mode === 'default') {
        if (value !== undefined) rule.value = value
        if (mode === 'default') {
          if (value === undefined) throw Error('Choose a default for ' + p.name + '.')
          const replacement = override.read()
          if (replacement !== undefined) draft.arguments[p.name] = replacement
        }
      } else if (value !== undefined) {
        if (mode === 'agent') draft.arguments[p.name] = value
        else draft.private[p.name] = value
      }
      const actual = Object.hasOwn(draft.arguments, p.name) ? draft.arguments[p.name] : value
      if (actual !== undefined) draft.preview[p.name] = mode === 'hidden' ? '[owner only]' : actual
    },
  }
}

export function inputs(root, parameters, profile) {
  const fields = parameters.map((p) => binding(p, profile?.bindings?.[p.name]))
  root.replaceChildren(...fields.map((f) => f.group))
  root.hidden = !fields.length
  return () => {
    const draft = {
      bindings: Object.create(null),
      arguments: Object.create(null),
      private: Object.create(null),
      preview: Object.create(null),
    }
    for (const f of fields) f.apply(draft)
    return draft
  }
}
