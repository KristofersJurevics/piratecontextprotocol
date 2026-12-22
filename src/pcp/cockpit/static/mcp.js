import { inputs } from './mcp-inputs.js'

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
      <div class="tools"><button class="btn hot" id="discover-mcp">Discover tools</button></div>
      <div class="mcp-examples">
        <label>Offline example<select id="sample-case"><option value="inventory">Inventory · Single result</option><option value="library">Library · Repeated records</option><option value="sensors">Sensors · Nested inputs</option></select></label>
        <button type="button" class="quiet" id="example-mcp">Try offline sample ↗</button>
      </div>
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
    form.elements.token.value = ''
    form.elements.endpoint.value = 'sample:' + find('#sample-case').value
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
        const tag = row.querySelector('.tag')
        tool.setSaved = (saved) => {
          tool.saved = saved
          tag.textContent = saved ? 'Saved →' : 'Review →'
        }
        if (tool.saved) tool.setSaved(true)
        row.onclick = async () => {
          for (const node of list.children) node.setAttribute('aria-pressed', String(node === row))
          discard(capture)
          capture = null
          editor.oninput = null
          const id = ++generation
          error.textContent = ''
          let profile
          if (tool.saved) {
            editor.textContent = 'Loading mapping…'
            try {
              const response = await send('load', { review, name: tool.name })
              if (id !== generation || !panel.isConnected) return
              profile = response.profile
            } catch (ex) {
              if (id === generation) error.textContent = ex.message
              return
            }
          }
          choose(tool, source, profile)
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
  function choose(tool, source, saved) {
    const profile = saved?.stale ? null : saved
    editor.innerHTML = `<div class="head"><h2>Review inputs</h2><span class="tag read">Run once</span></div>
      <form class="bar">
        <p><b>${esc(tool.name)}</b> · ${esc(source.url)}</p>
        <p class="sub">${esc(tool.description)}</p>
        ${saved ? `<div class="mcp-notice"><p>${saved.stale ? 'The tool definition changed. Review a new mapping.' : 'Saved mapping loaded. Test values and hidden inputs need to be supplied again.'}</p><button type="button" class="quiet" id="mcp-forget">Delete mapping</button></div>` : ''}
        ${tool.parameters.length ? '<div><h3>Input mapping</h3><p class="sub">Test caller inputs here. The link only reads the captured result.</p></div>' : ''}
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
    if (saved)
      find('#mcp-forget').onclick = async () => {
        if (!window.confirm('Delete this saved mapping? Existing snapshots will stay available.')) return
        try {
          const id = generation
          await send('forget', { review, name: tool.name })
          if (id === generation) {
            tool.setSaved(false)
            choose(tool, source)
          }
        } catch (ex) {
          error.textContent = ex.message
        }
      }
    const values = inputs(args, tool.parameters, profile)
    const validate = () => {
      try {
        const { preview, ...draft } = values()
        find('#mcp-request').textContent = JSON.stringify(
          { name: tool.name, arguments: tool.parameters[0]?.whole ? preview.arguments : preview },
          null,
          2,
        )
        return draft
      } catch (ex) {
        find('#mcp-request').textContent = ex.message
        return null
      }
    }
    args.oninput = () => {
      approve.checked = false
      run.disabled = true
      approve.disabled = !validate()
    }
    args.oninput()
    approve.onchange = () => {
      run.disabled = !approve.checked || !validate()
    }
    editor.querySelector('form').onsubmit = async (e) => {
      e.preventDefault()
      if (!review || run.disabled || !approve.checked) return
      const id = generation
      const evaluated = validate()
      if (!evaluated) return
      const draft = { ...source, review, name: tool.name, ...evaluated, confirmed: true }
      review = null
      const active = [
        ...panel.querySelectorAll('input:enabled,button:enabled,select:enabled,textarea:enabled'),
      ]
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
        if (result.fields.length) projection(tool, result, profile)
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
  function projection(tool, result, profile) {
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
    const app = unique(profile?.id || tool.name.replace(/^get[_.-]/, ''), new Set(installed))
    editor.innerHTML = `<div class="head"><h2>Map result fields</h2><span class="badge" id="mapped"></span></div>
      <div class="flow bar">
        <p class="sub">${esc(tool.name)} · ${esc(result.observed)}<br>Check the values to share. Edit their public names on the right.</p>
        ${result.truncated ? '<p class="sub">Only the first ' + result.fields.length + ' fields are shown. Narrow your request to see later fields.</p>' : ''}
        <p id="mcp-restore" class="sub" hidden></p>
        <div class="mcp-field-bar">
          <div class="mcp-views" hidden><div class="switches"><button type="button" id="mcp-individual" aria-pressed="true">Fields</button><button type="button" id="mcp-columns" aria-pressed="false">Columns</button></div><p class="sub">[*] selects one field across all rows. Missing values appear as null.</p></div>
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
        <div class="mcp-notice"><h3>Reusable mapping</h3>
          <p>Save the field paths, names and fixed or default inputs on this node. Keep secrets in Hidden. Tokens, caller inputs and results stay out of the mapping.</p>
          <button type="button" class="quiet" id="mcp-save-mapping">${profile ? 'Update mapping' : 'Save mapping'}</button>
          <span id="mapping-state" role="status"></span>
        </div>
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
    title.value = profile?.name || app.replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase())
    const paths = new Map(
      Object.entries(profile?.outputs || {}).map(([k, path]) => [JSON.stringify(path), k]),
    )
    const used = new Set(paths.values())
    const all = [...result.fields, ...(result.columns || [])]
    let asColumns = false
    const counts = new Map()
    for (const { path } of result.fields) {
      const key = path.at(-1)
      counts.set(key, (counts.get(key) || 0) + 1)
    }
    const rows = all.map(({ path, value }, index) => {
      const caption =
        path
          .map((k, n) =>
            k === null
              ? '[*]'
              : typeof k === 'number'
                ? '[' + k + ']'
                : /^[a-zA-Z_]\w*$/.test(k)
                  ? (n ? '.' : '') + k
                  : '[' + JSON.stringify(k) + ']',
          )
          .join('') || 'text'
      const column = index >= result.fields.length
      const base = column
        ? path.filter((k) => k !== null).join('_') || 'values'
        : counts.get(path.at(-1)) > 1
          ? path.join('_')
          : (path.at(-1) ?? 'text')
      const restored = paths.get(JSON.stringify(path))
      return {
        index,
        caption,
        group: path[0],
        value,
        column,
        selected: !!restored,
        name: restored || unique(base, used),
      }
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
    const fieldTab = find('#mcp-individual'),
      columnTab = find('#mcp-columns')
    find('.mcp-views').hidden = !result.columns?.length
    asColumns = rows.some((r) => r.selected && r.column)
    const missing = paths.size - rows.filter((r) => r.selected).length
    const notice = find('#mcp-restore')
    if (missing || result.columnsLimited) {
      notice.hidden = false
      notice.textContent =
        (missing ? missing + ' saved paths are missing. Review the selection. ' : '') +
        (result.columnsLimited ? 'Some columns exceed the projection limit. Narrow the request.' : '')
    }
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
    function switchView(column) {
      asColumns = column
      group.value = filter.value = ''
      refine()
      update()
    }
    fieldTab.onclick = () => switchView(false)
    columnTab.onclick = () => switchView(true)
    function refine() {
      fieldTab.setAttribute('aria-pressed', String(!asColumns))
      columnTab.setAttribute('aria-pressed', String(asColumns))
      const query = filter.value.trim().toLowerCase()
      filtered = rows.filter(
        (r) =>
          r.column === asColumns &&
          (!group.value || r.group === group.value) &&
          r.caption.toLowerCase().includes(query),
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
      find('#mapping-state').textContent = ''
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
      const count = checked.filter((r) => r.column === asColumns).length
      find('#mapped').textContent =
        count + ' / ' + (asColumns ? result.columns.length : result.fields.length) + ' selected'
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
        names.length > 2048
          ? 'Select up to 2,048 fields and columns.'
          : bytes > 32768
            ? 'This selection exceeds 32 KiB. Choose fewer fields.'
            : names.some((n) => !valid(n)) || new Set(names).size !== names.length
              ? 'Use distinct lowercase field names starting with a letter.'
              : !valid(alias.value) || !title.value.trim()
                ? 'Enter a name and a valid identifier.'
                : installed.includes(alias.value)
                  ? 'Choose an unused application ID.'
                  : ''
      save.disabled = !names.length || !!message.textContent
      find('#mcp-save-mapping').disabled = save.disabled
      if (temp) temp.disabled = save.disabled
      return { fields, json }
    }
    editor.oninput = () => {
      find('#mapping-state').textContent = ''
      update()
    }
    const saveMapping = find('#mcp-save-mapping')
    saveMapping.onclick = async () => {
      const { fields } = update()
      if (saveMapping.disabled || !capture) return
      const id = generation
      const enabled = [...panel.querySelectorAll('button:enabled,input:enabled,select:enabled')]
      for (const el of enabled) el.disabled = true
      try {
        await send('save_mapping', { capture, fields, name: title.value.trim(), id: alias.value })
        if (id !== generation || !panel.isConnected) return
        tool.setSaved(true)
        saveMapping.textContent = 'Update mapping'
        find('#mapping-state').textContent = 'Saved on this node.'
      } catch (ex) {
        message.textContent = ex.message
      } finally {
        for (const el of enabled) el.disabled = false
      }
    }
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
