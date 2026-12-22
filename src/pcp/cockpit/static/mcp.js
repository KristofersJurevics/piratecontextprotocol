// Form values stay typed. An unchecked optional filter is omitted from the MCP call.
function parameterControl(p) {
  const title = p.name + (p.required ? '' : ' (optional)')
  const group = document.createElement('div')
  group.className = 'mcp-parameter'
  let read
  if (p.type === 'array') {
    const fieldset = document.createElement('fieldset')
    const legend = document.createElement('legend')
    legend.textContent = title
    const options = document.createElement('div')
    options.className = 'tools checks'
    const choices = p.choices.map((value) => {
      const label = document.createElement('label')
      const box = document.createElement('input')
      box.type = 'checkbox'
      box.checked = p.default?.includes(value) ?? false
      label.append(box, String(value))
      options.append(label)
      return { box, value }
    })
    fieldset.append(legend, options)
    group.append(fieldset)
    read = () => {
      const values = choices.filter((c) => c.box.checked).map((c) => c.value)
      const active = p.required || values.length
      choices[0].box.setCustomValidity(
        active && (values.length < p.minimum || values.length > p.maximum)
          ? 'Select between ' + p.minimum + ' and ' + p.maximum + ' choices.'
          : '',
      )
      return active ? values : undefined
    }
  } else {
    const label = document.createElement('label')
    label.textContent = title
    const variants = p.variants || [p]
    const kind = document.createElement('select')
    const names = { string: 'Text', integer: 'Number', boolean: 'Yes / no' }
    kind.setAttribute('aria-label', p.name + ' input type')
    const controls = variants.map((v, i) => {
      kind.add(new Option(names[v.type], String(i)))
      const options = v.choices.length ? v.choices : v.type === 'boolean' ? [true, false] : []
      const input = document.createElement(options.length ? 'select' : 'input')
      if (options.length) {
        input.add(new Option(p.required ? 'Choose a value' : 'Omit', ''))
        for (const value of options) input.add(new Option(String(value), String(value)))
      } else if (v.type === 'integer') {
        input.type = 'number'
        input.step = '1'
        input.min = String(Math.max(v.minimum ?? Number.MIN_SAFE_INTEGER, Number.MIN_SAFE_INTEGER))
        input.max = String(Math.min(v.maximum ?? Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER))
      } else {
        if (v.minLength != null) input.minLength = Math.min(131072, v.minLength)
        if (v.maxLength != null) input.maxLength = Math.min(131072, v.maxLength)
      }
      if (p.default !== undefined && typeof p.default === (v.type === 'integer' ? 'number' : v.type)) {
        input.value = String(p.default)
        kind.value = String(i)
      }
      return input
    })
    const sync = () => {
      controls.forEach((input, i) => {
        const active = kind.selectedIndex === i
        input.disabled = !active
        input.required = active && p.required
      })
      label.replaceChildren(title, controls[kind.selectedIndex])
    }
    sync()
    if (variants.length > 1) {
      group.classList.add('mcp-choice')
      kind.oninput = sync
      group.append(kind)
    }
    group.prepend(label)
    read = () => {
      const i = kind.selectedIndex,
        value = controls[i].value
      if (value === '') return undefined
      return variants[i].type === 'integer'
        ? Number(value)
        : variants[i].type === 'boolean'
          ? value === 'true'
          : value
    }
  }
  if (p.description) {
    const detail = document.createElement('small')
    detail.className = 'sub'
    detail.textContent = p.description
    group.append(detail)
  }
  return { name: p.name, group, read }
}

// Only the owner can contact MCP. Agent-facing applications contain fixed data.
export function mcp({ view, api, esc, refresh, share, installed }) {
  const panel = document.createElement('div')
  panel.className = 'grid endpoint-builder mcp-builder'
  panel.innerHTML = `<article class="panel">
    <div class="head"><h2>Connect an MCP server</h2></div>
    <form class="bar" id="mcp-source">
      <p class="sub">Find the tools this server offers. Discovery reads the catalog without running a tool.</p>
      <label>MCP endpoint<input name="endpoint" type="url" required autocomplete="off" spellcheck="false" maxlength="2048" placeholder="https://example.org/mcp"></label>
      <details><summary>Authentication (optional)</summary>
        <label>Bearer token<input name="token" type="password" maxlength="4096" autocomplete="off" placeholder="Token for this server only"></label>
        <p class="sub">Sent to the selected server via your PCP node. Keep secrets out of the endpoint URL.</p>
      </details>
      <div class="tools"><button class="btn hot" id="discover-mcp">Discover tools</button>
        <button type="button" class="quiet" id="example-mcp">Try offline sample ↗</button></div>
      <div role="alert" class="error"></div>
    </form>
    <div class="bar" id="mcp-catalog" hidden>
      <div class="head"><h2>Available tools</h2><span class="badge"></span></div>
      <div class="tools mcp-nav"><p class="sub">Choose another tool to replace the preview.</p><button class="quiet" id="disconnect-mcp">Disconnect</button></div>
      <input type="search" aria-label="Filter tools" placeholder="Filter tools" hidden>
      <div id="mcp-tools"></div>
    </div>
    </article>
    <article class="panel" id="mcp-editor"></article>`
  view.replaceChildren(panel)
  const find = (selector) => panel.querySelector(selector)
  const form = find('#mcp-source'),
    catalog = find('#mcp-catalog'),
    list = find('#mcp-tools')
  const editor = find('#mcp-editor'),
    error = form.querySelector('.error')
  const discover = find('#discover-mcp'),
    example = find('#example-mcp'),
    search = catalog.querySelector('input')
  let review,
    capture,
    generation = 0
  const send = (action, draft) => api('apps/mcp', { action, draft: JSON.stringify(draft) })
  const discard = (key) => {
    if (key) api('apps/mcp', { action: 'discard', draft: key }).catch(() => {})
  }
  function empty() {
    editor.innerHTML = `<div class="head"><h2>Map a tool</h2><span class="tag read">Read only</span></div>
      <div class="flow bar">
      <p>Choose a tool, check its inputs and run it once. Then decide which results the agent can read.</p>
      <div class="page-sample">get_stock(warehouse="Hamburg")<br>↓<br>stock/read<br>available | 42</div>
      <p class="sub">Example mapping · Agents read a snapshot. They cannot change the inputs or run the MCP tool.</p>
      </div>`
  }
  function reset() {
    editor.oninput = null
    generation++
    discard(review)
    discard(capture)
    review = capture = null
    search.value = error.textContent = ''
    list.replaceChildren()
    catalog.hidden = true
    discover.disabled = example.disabled = false
    discover.textContent = 'Discover tools'
    empty()
  }
  reset()
  form.elements.endpoint.oninput = () => {
    form.elements.token.value = ''
    reset()
  }
  form.elements.token.oninput = reset
  find('#disconnect-mcp').onclick = () => {
    form.elements.token.value = ''
    reset()
  }
  example.onclick = () => {
    form.reset()
    form.elements.endpoint.value = 'sample:inventory'
    form.requestSubmit()
  }
  search.oninput = () => {
    for (const row of list.children)
      row.hidden = !row.textContent.toLowerCase().includes(search.value.trim().toLowerCase())
  }
  form.onsubmit = async (e) => {
    e.preventDefault()
    reset()
    const id = generation
    const source = { url: form.elements.endpoint.value.trim(), token: form.elements.token.value.trim() }
    discover.disabled = example.disabled = true
    discover.textContent = 'Discovering…'
    try {
      const result = await send('discover', source)
      if (id !== generation || !panel.isConnected) {
        discard(result.review)
        return
      }
      review = result.review
      catalog.hidden = false
      catalog.querySelector('.badge').textContent = result.version + ' · ' + result.tools.length
      search.hidden = result.tools.length < 6
      if (!result.tools.length) list.textContent = 'This server returned an empty catalog.'
      for (const tool of result.tools.slice().sort((a, b) => Number(!!a.blocked) - Number(!!b.blocked))) {
        const row = document.createElement('button')
        row.className = 'mcp-tool'
        row.disabled = !!tool.blocked
        row.innerHTML = `<span><b>${esc(tool.name)}</b><small>${esc(tool.description)}</small>${tool.blocked ? '<small>' + esc(tool.blocked) + '</small>' : ''}</span>
          <span class="tag ${tool.blocked ? '' : 'read'}">${tool.blocked ? 'Unavailable' : 'Review →'}</span>`
        row.onclick = () => {
          for (const node of list.children) node.setAttribute('aria-pressed', String(node === row))
          discard(capture)
          capture = null
          editor.oninput = null
          choose(tool, source)
          if (matchMedia('(max-width:860px)').matches) editor.scrollIntoView({ block: 'start' })
        }
        list.append(row)
      }
    } catch (ex) {
      if (id === generation) error.textContent = ex.message
    } finally {
      if (id === generation) {
        discover.disabled = example.disabled = false
        discover.textContent = 'Discover tools'
      }
    }
  }
  function choose(tool, source) {
    editor.innerHTML = `<div class="head"><h2>Review inputs</h2><span class="tag read">Run once</span></div>
      <form class="bar">
        <p><b>${esc(tool.name)}</b> · ${esc(source.url)}</p>
        <p class="sub">${esc(tool.description)}</p>
        <div class="flow" id="mcp-args"></div>
        <pre id="mcp-request"></pre>
        <p class="sub">This server describes the tool as read only. Check the source and inputs before you continue.</p>
        <label><input id="mcp-approve" type="checkbox" required>I trust this tool to read without changing data.</label>
        <div class="tools"><button class="btn hot" id="run-mcp" disabled>Run once</button></div>
        <div class="error" role="alert"></div>
      </form>`
    const run = find('#run-mcp'),
      approve = find('#mcp-approve'),
      args = find('#mcp-args')
    const fields = tool.parameters.map(parameterControl)
    for (const field of fields) args.append(field.group)
    const values = () =>
      Object.fromEntries(fields.map((f) => [f.name, f.read()]).filter(([, v]) => v !== undefined))
    args.hidden = !fields.length
    args.oninput = () => {
      approve.checked = false
      run.disabled = true
      find('#mcp-request').textContent = JSON.stringify({ name: tool.name, arguments: values() }, null, 2)
    }
    args.oninput()
    approve.onchange = () => {
      run.disabled = !approve.checked
    }
    editor.querySelector('form').onsubmit = async (e) => {
      e.preventDefault()
      if (!review || run.disabled || !approve.checked) return
      const id = generation
      const draft = { ...source, review, name: tool.name, arguments: values(), confirmed: true }
      review = null
      const active = [...panel.querySelectorAll('input:enabled,button:enabled,select:enabled')]
      for (const el of active) el.disabled = true
      run.textContent = 'Reading…'
      try {
        const result = await send('capture', draft)
        if (id !== generation || !panel.isConnected) {
          discard(result.capture)
          return
        }
        review = result.review
        capture = result.capture
        if (result.fields.length) projection(tool, result)
        else
          editor.innerHTML =
            '<div class="head"><h2>No results</h2></div><p class="bar">This read returned an empty list or object. Choose a tool to try other inputs.</p>'
      } catch (ex) {
        if (panel.isConnected)
          editor.querySelector('.error').textContent =
            ex.message + ' Discover tools again to start a new review.'
      } finally {
        for (const el of active) if (el.isConnected && !editor.contains(el)) el.disabled = false
        if (!review) {
          list.replaceChildren()
          catalog.hidden = true
        }
      }
    }
  }
  function projection(tool, result) {
    const unique = (base, used) => {
      const clean = String(base)
        .toLowerCase()
        .replace(/[^a-z0-9_]/g, '_')
        .replace(/^(?=[^a-z]|$)/, 'value_')
        .slice(0, 28)
      let name = clean,
        n = 1
      while (used.has(name)) name = clean + '_' + ++n
      used.add(name)
      return name
    }
    const app = unique(tool.name.replace(/^get[_.-]/, ''), new Set(installed))
    editor.innerHTML = `<div class="head"><h2>Map result fields</h2><span class="badge" id="mapped"></span></div>
      <div class="flow bar">
        <p class="sub">${esc(tool.name)} · ${esc(result.observed)}<br>Check the values to share. Edit their public names on the right.</p>
        ${result.truncated ? '<p class="sub">Only the first ' + result.fields.length + ' fields are shown. Narrow your request to see later fields.</p>' : ''}
        <div class="mcp-field-bar">
          <div class="mcp-field-filter"><select id="field-group" aria-label="Field group"><option value="">All groups</option></select>
            <input id="field-filter" type="search" aria-label="Filter result fields" placeholder="Filter by field name"></div>
          <div class="tools"><button class="quiet" id="select-mcp">Select all</button>
            <button class="quiet" id="clear-mcp">Clear all</button>
            <span class="sub" id="mcp-selection" aria-live="polite"></span></div>
        </div>
        <div id="mcp-fields" class="endpoint-fields"></div>
        <div class="tools" id="mcp-pager" hidden><button class="quiet" id="mcp-previous">← Previous</button><span id="mcp-position" class="sub"></span><button class="quiet" id="mcp-next">Next →</button></div>
        <div class="builder-pair"><label>Application name<input id="mcp-name" maxlength="80"></label>
        <label>Application ID<input id="mcp-id" maxlength="32" value="${esc(app)}"></label></div>
        <h3>Agent preview</h3><pre id="mcp-preview"></pre>
        <p class="sub">Create application saves only the mapped fields on this PCP node and opens the link builder. Remove the app to delete its saved snapshot.</p>
        <div class="tools"><button class="btn hot" id="save-mcp">Create application</button>
          ${share ? '<button class="btn" id="temporary-mcp">Temporary link</button>' : ''}
          <button class="quiet" id="discard-mcp">Discard</button></div>
        ${share ? '<p class="sub">Temporary link opens PCP Link with a JSON file for review. It expires in up to ten minutes.</p>' : ''}
        <div role="alert" class="error"></div>
      </div>`
    const title = find('#mcp-name'),
      alias = find('#mcp-id'),
      preview = find('#mcp-preview')
    const save = find('#save-mcp'),
      temp = find('#temporary-mcp'),
      message = editor.querySelector('.error')
    title.value = app.replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase())
    const used = new Set()
    const counts = new Map()
    for (const { path } of result.fields) {
      const key = path.at(-1)
      counts.set(key, (counts.get(key) || 0) + 1)
    }
    const rows = result.fields.map(({ path, value }, index) => {
      const caption =
        path
          .map((k, n) =>
            typeof k === 'number'
              ? '[' + k + ']'
              : /^[a-zA-Z_]\w*$/.test(k)
                ? (n ? '.' : '') + k
                : '[' + JSON.stringify(k) + ']',
          )
          .join('') || 'text'
      const base = counts.get(path.at(-1)) > 1 ? path.join('_') : (path.at(-1) ?? 'text')
      return { index, caption, group: path[0], value, selected: false, name: unique(base, used) }
    })
    const picker = find('#mcp-fields'),
      filter = find('#field-filter'),
      group = find('#field-group')
    const selectAll = find('#select-mcp'),
      clearAll = find('#clear-mcp')
    const previous = find('#mcp-previous'),
      next = find('#mcp-next')
    const totals = new Map()
    for (const row of rows)
      if (typeof row.group === 'string') totals.set(row.group, (totals.get(row.group) || 0) + 1)
    for (const [key, n] of totals) if (n > 1) group.add(new Option(key + ' (' + n + ')', key))
    group.hidden = group.options.length === 1
    let filtered = rows,
      page = 0
    const pageSize = 128
    function renderPage() {
      const start = page * pageSize
      picker.replaceChildren()
      for (const row of filtered.slice(start, start + pageSize)) {
        const el = document.createElement('div')
        el.className = 'endpoint-field'
        el.innerHTML = `<label><input type="checkbox"><span>${esc(row.caption)}<small>${esc(JSON.stringify(row.value).slice(0, 180))}</small></span></label>
          <input aria-label="Public name for ${esc(row.caption)}" type="text" maxlength="32">`
        const box = el.querySelector('[type=checkbox]'),
          field = el.querySelector('[type=text]')
        box.checked = row.selected
        field.value = row.name
        field.disabled = !row.selected
        box.oninput = () => {
          row.selected = box.checked
          field.disabled = !row.selected
        }
        field.oninput = () => {
          row.name = field.value
        }
        picker.append(el)
      }
      if (!filtered.length) picker.textContent = 'No matching fields.'
      picker.scrollTop = 0
      previous.disabled = page === 0
      next.disabled = start + pageSize >= filtered.length
      find('#mcp-pager').hidden = filtered.length <= pageSize
      find('#mcp-position').textContent =
        start + 1 + '–' + Math.min(start + pageSize, filtered.length) + ' of ' + filtered.length
    }
    function refine() {
      const query = filter.value.trim().toLowerCase()
      filtered = rows.filter(
        (r) => (!group.value || r.group === group.value) && r.caption.toLowerCase().includes(query),
      )
      const limited = group.value || query
      selectAll.textContent = limited ? 'Select matches (' + filtered.length + ')' : 'Select all'
      clearAll.textContent = limited ? 'Clear matches' : 'Clear all'
      page = 0
      renderPage()
    }
    previous.onclick = () => {
      page--
      renderPage()
    }
    next.onclick = () => {
      page++
      renderPage()
    }
    filter.oninput = group.oninput = refine
    function bulk(selected) {
      for (const row of filtered) row.selected = selected
      renderPage()
      update()
    }
    selectAll.onclick = () => bulk(true)
    clearAll.onclick = () => bulk(false)
    refine()
    const valid = (s) => /^[a-z][a-z0-9_]{0,31}$/.test(s)
    function update() {
      selectAll.disabled = !filtered.some((r) => !r.selected)
      clearAll.disabled = !filtered.some((r) => r.selected)
      const checked = rows.filter((r) => r.selected)
      const names = checked.map((r) => r.name)
      const values = Object.fromEntries(checked.map((r) => [r.name, r.value]))
      const fields = Object.fromEntries(checked.map((r) => [r.name, r.index]))
      const json = JSON.stringify({ captured_at: result.observed, fields: values }, null, 2)
      const bytes = new TextEncoder().encode(
        JSON.stringify({
          id: alias.value,
          name: title.value.trim(),
          observed: result.observed,
          fields: values,
        }),
      ).length
      find('#mapped').textContent = names.length + ' / ' + rows.length + ' selected'
      const hidden = checked.length - filtered.filter((r) => r.selected).length
      find('#mcp-selection').textContent =
        (hidden ? hidden + ' selected outside this filter · ' : '') + (bytes / 1024).toFixed(1) + ' / 32 KiB'
      preview.textContent = checked.length
        ? [
            'READ ' + alias.value + '/read',
            ...checked.map((r) => r.name + ' | ' + JSON.stringify(r.value)),
          ].join('\n')
        : 'Select at least one result field.'
      message.textContent =
        bytes > 32768
          ? 'This selection exceeds 32 KiB. Choose fewer fields.'
          : names.some((n) => !valid(n)) || new Set(names).size !== names.length
            ? 'Use distinct lowercase field names starting with a letter.'
            : !valid(alias.value) || !title.value.trim()
              ? 'Enter a name and a valid identifier.'
              : installed.includes(alias.value)
                ? 'Choose an unused application ID.'
                : ''
      save.disabled = !names.length || !!message.textContent
      if (temp) temp.disabled = save.disabled
      return { fields, json }
    }
    editor.oninput = update
    update()
    save.onclick = async () => {
      const { fields } = update()
      if (save.disabled) return
      const id = alias.value
      const enabled = [...panel.querySelectorAll('button:enabled,input:enabled,select:enabled')]
      for (const el of enabled) el.disabled = true
      try {
        await send('install', { capture, fields, name: title.value.trim(), id })
        capture = null
        await refresh()
        if (location.hash === '#mcp') location.hash = 'app/' + id
      } catch (ex) {
        for (const el of enabled) el.disabled = false
        update()
        message.textContent = ex.message
      }
    }
    if (temp)
      temp.onclick = () => {
        const { json } = update()
        if (temp.disabled) return
        if (
          new TextEncoder().encode(
            JSON.stringify([
              { label: 'FILE', text: alias.value + '.json' },
              { label: 'TEXT', text: json },
            ]),
          ).length > 32768
        ) {
          message.textContent = 'Choose fewer fields for a temporary link (32 KiB).'
          return
        }
        share(new File([json], alias.value + '.json', { type: 'application/json' }))
      }
    find('#discard-mcp').onclick = () => {
      discard(capture)
      capture = null
      editor.oninput = null
      empty()
    }
  }
  return () => {
    form.elements.token.value = ''
    generation++
    discard(review)
    discard(capture)
  }
}
