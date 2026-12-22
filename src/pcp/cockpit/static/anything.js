// An operator selects one read-only endpoint. The agent sees a normal application.
export function anything({ view, esc, icon, api, btn, refresh }) {
  const panel = document.createElement('div')
  panel.className = 'grid endpoint-builder'
  panel.innerHTML = `<article class="panel"><div class="head"><h2>Connect a JSON API</h2><span class="tag read">GET only</span></div>
    <form class="bar" id="source-settings">
      <p class="sub">Create a PCP application from a read-only endpoint. Your server fetches the JSON. You choose which fields the agent can read.</p>
      <label>Endpoint URL<input name="url" required autocomplete="off" spellcheck="false" maxlength="2048" placeholder="https://example.org/search?q={term}"></label>
      <div class="tools"><button type="button" class="quiet" id="sample-source">Use the PCP release feed ↗</button></div>
      <p class="sub">Use {name} in the path or query to let agents supply a value. Keep secrets out of the URL. Only use endpoints without side effects.</p>
      <div class="flow" id="source-inputs" hidden></div>
      <div class="builder-pair">
        <label>Application name<input name="name" maxlength="80" required placeholder="Search"></label>
        <label>Application ID<input name="id" maxlength="32" required pattern="[a-z][a-z0-9_]{0,31}" placeholder="search_api"></label>
      </div>
      <label>Describe the operation<input name="summary" required maxlength="180" placeholder="Search the catalog by keyword"></label>
      <div id="endpoint-command" class="page-sample"></div>
      <div class="tools"><button class="btn hot" id="inspect-source">${icon('play', 16)} Inspect response</button></div>
      <div role="alert" class="error"></div>
    </form></article>
    <article class="panel"><div class="head"><h2>Choose fields</h2><span class="badge" id="selected-count">0 selected</span></div>
    <div id="field-list" class="empty">Inspect a response to choose the fields your agent can read.</div>
    <div class="flow bar">
      <p class="sub">Check up to 32 fields. Edit their public names on the right, then narrow the selection further for each link.</p>
      <div class="tools">${btn('Create application', 'save-endpoint', 'plus', 'hot')}<a href="#install" class="quiet">Manage apps →</a></div>
      <div role="alert" class="error"></div>
    </div></article>`
  view.replaceChildren(panel)
  const find = (sel) => panel.querySelector(sel)
  const form = find('#source-settings')
  const fieldList = find('#field-list')
  const inputList = find('#source-inputs')
  const save = find('[data-action="save-endpoint"]')
  const inspect = find('#inspect-source')
  const err = form.querySelector('.error')
  const message = panel.querySelector('article:last-child .error')
  let rows = []
  let generation = 0
  const values = () =>
    Object.fromEntries([...inputList.querySelectorAll('input')].map((e) => [e.dataset.input, e.value]))
  function draft() {
    const [url, id, name, summary] = ['url', 'id', 'name', 'summary'].map((key) =>
      form.querySelector('[name="' + key + '"]'),
    )
    return {
      url: url.value.trim(),
      id: id.value.trim(),
      name: name.value.trim(),
      summary: summary.value.trim(),
      inputs: values(),
    }
  }
  function invalidate() {
    generation++
    err.textContent = message.textContent = ''
    rows = []
    fieldList.className = 'empty'
    fieldList.textContent = 'Inspect a response to choose the fields your agent can read.'
    save.disabled = true
    inspect.disabled = false
    find('#selected-count').textContent = '0 selected'
    const old = values()
    const keys = [
      ...new Set([...form.elements.url.value.matchAll(/\{([a-z][a-z0-9_]{0,31})\}/g)].map((m) => m[1])),
    ]
    if (JSON.stringify(keys) !== JSON.stringify(Object.keys(old))) {
      inputList.hidden = keys.length === 0
      inputList.innerHTML = keys
        .map(
          (k) =>
            `<label>Default for ${k}<input data-input="${k}" required maxlength="1024" value="${esc(Object.hasOwn(old, k) ? old[k] : '')}"></label>`,
        )
        .join('')
    }
    const label = form.elements.id.value || 'app'
    find('#endpoint-command').textContent = 'READ ' + label + '/read' + '/TEXT'.repeat(keys.length)
  }
  function update() {
    const selected = rows.filter((r) => r.checkbox.checked)
    for (const row of rows) row.alias.disabled = !row.checkbox.checked
    find('#selected-count').textContent = selected.length + ' selected'
    const names = selected.map((r) => r.alias.value)
    message.textContent =
      selected.length > 32
        ? 'Select at most 32 fields.'
        : names.some((n) => !/^[a-z][a-z0-9_]{0,31}$/.test(n))
          ? 'Use lowercase field names starting with a letter.'
          : new Set(names).size !== names.length
            ? 'Give each selected field a different name.'
            : ''
    save.disabled = !selected.length || !!message.textContent
    return selected
  }
  form.oninput = invalidate
  invalidate()
  find('#sample-source').onclick = () => {
    form.elements.url.value = 'https://pcp.cx/try/manifest.json'
    form.elements.name.value = 'PCP releases'
    form.elements.id.value = 'releases'
    form.elements.summary.value = 'Read the current PCP release'
    invalidate()
  }
  form.onsubmit = async (e) => {
    e.preventDefault()
    invalidate()
    const request = generation
    inspect.disabled = true
    fieldList.textContent = 'Reading JSON…'
    try {
      const result = await api('apps/anything', { action: 'inspect', draft: JSON.stringify(draft()) })
      if (request !== generation || !panel.isConnected) return
      fieldList.className = 'endpoint-fields'
      fieldList.replaceChildren()
      rows = result.fields.map(({ path, sample }) => {
        const item = document.createElement('div')
        item.className = 'endpoint-field'
        const caption = path.length
          ? path
              .map((key, i) => {
                if (typeof key === 'number') return '[' + key + ']'
                return /^[a-zA-Z_][a-zA-Z0-9_]*$/.test(key)
                  ? (i ? '.' : '') + key
                  : '[' + JSON.stringify(key) + ']'
              })
              .join('')
          : 'root'
        const alias = String(path.at(-1) ?? 'value')
          .toLowerCase()
          .replace(/[^a-z0-9_]/g, '_')
          .replace(/^(?=[^a-z]|$)/, 'value_')
          .slice(0, 32)
        item.innerHTML = `<label><input type="checkbox"><span>${esc(caption)}<small>${esc(sample)}</small></span></label>
          <input type="text" aria-label="Public name for ${esc(caption)}" value="${esc(alias)}" maxlength="32">`
        fieldList.append(item)
        return {
          path,
          checkbox: item.querySelector('[type=checkbox]'),
          alias: item.querySelector('[type=text]'),
        }
      })
      update()
    } catch (error) {
      if (request === generation) {
        err.textContent = error.message
        fieldList.textContent = 'Check your endpoint and try again.'
      }
    } finally {
      if (request === generation) inspect.disabled = false
    }
  }
  fieldList.oninput = update
  save.onclick = async () => {
    const fields = Object.fromEntries(update().map((r) => [r.alias.value, r.path]))
    if (save.disabled) return
    const config = { ...draft(), fields }
    save.disabled = true
    try {
      await api('apps/anything', { action: 'install', draft: JSON.stringify(config) })
      await refresh()
      if (location.hash === '#anything') location.hash = 'app/' + config.id
    } catch (error) {
      message.textContent = error.message
      save.disabled = false
    }
  }
}
