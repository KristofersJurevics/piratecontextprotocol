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
      for (const tool of result.tools) {
        const row = document.createElement('button')
        row.className = 'mcp-tool'
        row.disabled = !!tool.blocked
        row.innerHTML = `<span><b>${esc(tool.name)}</b><small>${esc(tool.description)}</small>${tool.blocked ? '<small>' + esc(tool.blocked) + '</small>' : ''}</span>
          <span class="tag ${tool.blocked ? '' : 'read'}">${tool.blocked ? 'Unavailable' : 'Review →'}</span>`
        row.onclick = () => {
          for (const node of list.children) node.setAttribute('aria-pressed', String(node === row))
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
    const fields = tool.parameters.map((p) => {
      const label = document.createElement('label')
      label.textContent = p.name + (p.required ? '' : ' (optional)')
      const options = p.choices.length ? p.choices : p.type === 'boolean' ? [true, false] : []
      const input = document.createElement(options.length ? 'select' : 'input')
      input.required = p.required
      if (options.length) {
        input.add(new Option(p.required ? 'Choose a value' : 'Omit', ''))
        for (const v of options) input.add(new Option(String(v), String(v)))
      } else if (p.type === 'integer') {
        input.type = 'number'
        input.step = '1'
        input.min = '-9007199254740991'
        input.max = '9007199254740991'
      }
      if (p.default !== undefined) input.value = String(p.default)
      label.append(input)
      if (p.description) {
        const detail = document.createElement('small')
        detail.className = 'sub'
        detail.textContent = p.description
        label.append(detail)
      }
      args.append(label)
      return { p, input }
    })
    const values = () =>
      Object.fromEntries(
        fields
          .filter(({ input }) => input.value !== '')
          .map(({ p, input }) => [
            p.name,
            p.type === 'integer'
              ? Number(input.value)
              : p.type === 'boolean'
                ? input.value === 'true'
                : input.value,
          ]),
      )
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
      for (const el of panel.querySelectorAll('input,button,select')) el.disabled = true
      run.textContent = 'Reading…'
      try {
        const result = await send('capture', draft)
        if (id !== generation || !panel.isConnected) {
          discard(result.capture)
          return
        }
        capture = result.capture
        list.replaceChildren()
        catalog.hidden = true
        projection(tool, result)
      } catch (ex) {
        if (panel.isConnected)
          editor.querySelector('.error').textContent =
            ex.message + ' Discover tools again to start a new review.'
      } finally {
        form.elements.token.value = ''
        source.token = ''
        for (const el of form.elements) el.disabled = false
        if (!catalog.hidden) {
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
        <div id="mcp-fields" class="endpoint-fields"></div>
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
    const rows = result.fields.map(({ path, value }, i) => {
      const el = document.createElement('div')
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
      el.className = 'endpoint-field'
      el.innerHTML = `<label><input type="checkbox"><span>${esc(caption)}<small>${esc(JSON.stringify(value).slice(0, 180))}</small></span></label>
        <input aria-label="Public name for ${esc(caption)}" type="text" maxlength="32" value="${unique(path.at(-1) ?? 'text', used)}">`
      find('#mcp-fields').append(el)
      return {
        index: i,
        box: el.querySelector('[type=checkbox]'),
        field: el.querySelector('[type=text]'),
        value,
      }
    })
    const valid = (s) => /^[a-z][a-z0-9_]{0,31}$/.test(s)
    function update() {
      for (const r of rows) r.field.disabled = !r.box.checked
      const checked = rows.filter((r) => r.box.checked)
      const names = checked.map((r) => r.field.value)
      const values = Object.fromEntries(checked.map((r) => [r.field.value, r.value]))
      const fields = Object.fromEntries(checked.map((r) => [r.field.value, r.index]))
      const json = JSON.stringify({ captured_at: result.observed, fields: values }, null, 2)
      find('#mapped').textContent = names.length + ' selected'
      preview.textContent = checked.length
        ? [
            'READ ' + alias.value + '/read',
            ...checked.map((r) => r.field.value + ' | ' + JSON.stringify(r.value)),
          ].join('\n')
        : 'Select at least one result field.'
      message.textContent =
        names.length > 32
          ? 'Choose up to 32 fields.'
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
      for (const el of panel.querySelectorAll('button,input')) el.disabled = true
      try {
        await send('install', { capture, fields, name: title.value.trim(), id })
        capture = null
        await refresh()
        if (location.hash === '#mcp') location.hash = 'app/' + id
      } catch (ex) {
        for (const el of panel.querySelectorAll('button,input')) el.disabled = false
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
    find('#discard-mcp').onclick = reset
  }
  return () => {
    generation++
    discard(review)
    discard(capture)
  }
}
