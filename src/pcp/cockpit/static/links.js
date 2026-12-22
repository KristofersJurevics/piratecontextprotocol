import { applicationFields } from './applications.js'
// The link is always a plain, read-only entry request. Configuration lives on its grant.
const sections = {
  notes: ['Notes', 'note', 'note.'],
  tasks: ['Tasks', 'task', 'task.'],
  board: ['Board posts', 'post', 'dd.'],
  memory: ['Memory', 'memory', 'mem.'],
}
const defaultPrompt =
  'Open this PCP workspace and summarize the key facts and outstanding tasks. Cite the source IDs.'

export function shareLink({ grant, address, nonce, modal, btn, esc, copy, failure, api, wid }) {
  const base = address(grant)
  const prompt = grant.application
    ? 'Open this PCP application and summarize the data you find.'
    : defaultPrompt
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(new URL(base).hostname)
  const preference = 'pcp.chat.' + grant.prefix
  modal(
    'Share with a chatbot',
    `<div class="flow share-box">
    <p><b>${esc(grant.label)}</b> · ${grant.partial ? 'Selected records' : grant.write ? 'Read & write' : 'Read only'}${grant.expires ? ' · expires ' + esc(new Date(grant.expires * 1000).toLocaleString()) : ''}</p>
    <label>Open at<select id="entry-point"><option value="">Fat landing page</option></select></label>
    <label>Entry URL<input class="field" id="link-url" value="${esc(base)}" readonly></label>
    <label><input id="fresh" type="checkbox"> Use a fresh read address</label>
    <label>Message for the chatbot<textarea id="chat-prompt" rows="3" maxlength="2500">${esc(sessionStorage.getItem(preference) ?? prompt)}</textarea></label>
    <p class="sub">Copy for chat includes this message and the URL. The message stays in this tab.</p>
    ${local ? '<div class="local-note">Local link. A cloud chatbot needs a public PCP server serving this database. Set PCP_PUBLIC_ORIGIN to its address.</div>' : ''}
    <div class="tools">${btn('Copy for chat', 'copy-chat', 'copy', 'hot')}${btn('Copy link', 'copy-link', 'link')}<a class="quiet" id="open-link" target="_blank" rel="noreferrer">Open ↗</a></div>
  </div>`,
  )
  const find = (s) => document.querySelector('.share-box ' + s)
  const url = find('#link-url'),
    message = find('#chat-prompt'),
    open = find('#open-link')
  open.href = base
  url.onclick = () => url.select()
  const picker = find('#entry-point'),
    fresh = find('#fresh')
  api('links/targets', { wid, grant: grant.id })
    .then((targets) => {
      for (const target of targets) {
        const path = target.path.replace(/^\/s\/[A-Za-z0-9_-]{16}(?=\/)/, '')
        picker.add(new Option(target.caption, path))
      }
    })
    .catch(failure)
  function changeAddress() {
    const path = picker.value
    fresh.disabled = path.startsWith('/n/')
    if (fresh.disabled) fresh.checked = false
    url.value = base + (fresh.checked ? '/s/' + nonce() : '') + path
    open.href = url.value
    if (sessionStorage.getItem(preference) === null)
      message.value = path
        ? 'Open this PCP read address and report what you find. Cite the source IDs.'
        : prompt
  }
  picker.onchange = fresh.onchange = changeAddress
  message.oninput = () => sessionStorage.setItem(preference, message.value)
  for (const action of ['copy-chat', 'copy-link']) {
    const b = find('[data-action="' + action + '"]')
    const original = b.innerHTML
    b.onclick = async () => {
      try {
        await copy(
          (action === 'copy-chat' && message.value.trim() ? message.value.trim() + '\n\n' : '') + url.value,
        )
        b.textContent = 'Copied ✓'
        setTimeout(() => (b.innerHTML = original), 1800)
      } catch (e) {
        url.select()
        failure(e)
      }
    }
  }
}

export async function links(ctx) {
  const { view, current, api, esc, icon, btn, source, issued, failure } = ctx
  const root = document.createElement('div')
  root.className = 'builder grid'
  root.innerHTML = '<div class="empty">Loading workspace records…</div>'
  view.replaceChildren(root)
  const app = ctx.application
  const catalog = app ? {} : await api('links/catalog', { wid: current.id, source: source || 0 })
  if (!root.isConnected) return
  const find = (sel) => root.querySelector(sel)
  const records = catalog.records
  const saved = catalog.draft
  const stored = saved?.layout
  const defs = Object.fromEntries(
    Object.keys(sections).map((name) => [
      name,
      {
        name,
        mode: 'latest',
        count: name === 'memory' ? 10 : 5,
        ids: [],
        enabled: !saved,
      },
    ]),
  )
  for (const s of stored?.sections || []) Object.assign(defs[s.name], s, { enabled: true })
  const order = [...new Set([...(stored?.sections || []).map((s) => s.name), ...Object.keys(sections)])]
  let priority = stored?.priority || [],
    preview,
    timer,
    generation = 0,
    busy = false
  const options = (choices, selected) =>
    choices
      .map(
        ([v, name]) => `<option value="${esc(v)}" ${v === selected ? 'selected' : ''}>${esc(name)}</option>`,
      )
      .join('')
  root.innerHTML = `<article class="panel builder-fields">
    <div class="head"><h2>Link builder</h2>${btn('Compile link', 'compile', 'link', 'hot')}</div>
    <div class="flow builder-editor">
    ${
      ctx.apps?.length > 1
        ? `<label>Application<select id="choose-app">${options(
            ctx.apps.filter((a) => a.enabled).map((a) => [a.id, a.builtin ? 'Workspace' : a.name]),
            app?.id || 'workspace',
          )}</select></label>`
        : ''
    }
      <div class="builder-pair">
        <label>Agent name<input id="recipient" list="agents" value="${esc(saved?.label || 'Assistant')}" maxlength="64">
        <datalist id="agents"><option>ChatGPT</option><option>Claude</option><option>Gemini</option><option>Grok</option><option>DeepSeek</option></datalist></label>
        <label>Expires<select id="expiry">${options(
          [
            [0, 'Never'],
            [3600, 'In 1 hour'],
            [86400, 'In 24 hours'],
            [604800, 'In 7 days'],
            [2592000, 'In 30 days'],
          ],
          saved?.ttl || 0,
        )}</select></label>
      </div>
      ${
        app
          ? applicationFields(app, esc)
          : `<div><label>Access<select id="access">${options(
              [
                ['read', 'Whole workspace · Read only'],
                ['write', 'Whole workspace · Read & write'],
                ['selected', 'Selected records only · Read only'],
              ],
              saved?.access || 'read',
            )}</select></label>
      <p class="sub" id="access-note"></p></div>
      <div class="tools checks" id="extras">
        <label><input type="checkbox" id="history" ${saved?.history ? 'checked' : ''}>History</label>
        <label><input type="checkbox" id="programs" ${saved?.programs ? 'checked' : ''}>Saved programs</label>
      </div>
      <div class="section-title"><h3>First fetch</h3><select id="template" aria-label="Landing page preset"><option value="">Presets</option><option value="full">Full briefing</option><option value="open">Open work</option><option value="notes">Notes only</option></select></div>
      <label>Page title<input id="page-title" placeholder="${esc(current.name)}" value="${esc(stored?.title)}" maxlength="80"></label>
      <label>Context for the chatbot<textarea id="brief" maxlength="1500" rows="2" placeholder="What should the agent know before it reads the records?">${esc(stored?.brief)}</textarea></label>
      <div><div class="section-caption">Page content <span>Top to bottom</span></div><div id="sections"></div></div>
      <div class="checks tools" id="derived">
        <label ${catalog.quote ? '' : 'hidden'}><input id="quote" type="checkbox" ${(stored?.quote ?? true) ? 'checked' : ''}>Quote from visible notes</label>
        <label ${catalog.searches.length ? '' : 'hidden'}><input id="searches" type="checkbox" ${(stored?.searches ?? true) ? 'checked' : ''}>Saved searches</label>
      </div>
      <details class="priority"><summary>Prioritize NEXT actions</summary>
        <p class="sub">Pick up to three in order. Other slots fill automatically from eligible actions.</p>
        <div id="choices" class="tools"></div>
      </details>`
      }
      <div class="tools right">${btn('Compile link', 'compile', 'link', 'hot')}</div>
    </div></article>
    <article class="panel live-preview">
      <div class="head"><h2>Fat landing page</h2><span class="live"><i class="light"></i> Live preview</span></div>
      <div class="preview-bar">
        <div class="switches"><button data-mode="operator" aria-pressed="true">Operator</button><button data-mode="reader" aria-pressed="false">Reader</button></div>
        <select id="format" aria-label="Preview format"><option value="summary">Content</option><option value="prefix">First 1,000 chars</option><option value="markdown">Markdown</option><option value="html">HTML source</option></select>
      </div>
      <div id="preview"></div>
      <div class="measure" id="measure"></div>
      <p class="sub">Preview addresses are inert. Compiling creates one new grant with its own URL.</p><div class="bottom-compile"></div>
    </article>`
  const restricted = () => find('#access').value === 'selected'
  find('.bottom-compile').innerHTML = btn('Compile link', 'compile', 'link', 'hot')
  const buttons = root.querySelectorAll('[data-action="compile"]')
  const disabled = (v) => buttons.forEach((b) => (b.disabled = v))
  function showSections() {
    if (app) {
      root
        .querySelectorAll('[data-effect="WRITE"]')
        .forEach((el) => (el.hidden = find('#access').value !== 'write'))
      return
    }
    const only = restricted()
    find('#extras').hidden = only
    find('#template').hidden = only
    find('#access-note').textContent = only
      ? 'Only the records you pick are accessible, even on follow-up reads.'
      : 'Page content controls the first fetch. This link can still read the entire workspace.'
    find('#derived').hidden = !defs.notes.enabled || (!catalog.quote && (!catalog.searches.length || only))
    find('#searches').parentElement.hidden = only || !catalog.searches.length
    find('#sections').innerHTML = order
      .map((name, index) => {
        const [title, glyph, prefix] = sections[name],
          d = defs[name],
          items = records[name],
          mode = only ? 'pick' : d.mode
        const modes = [['latest', name === 'memory' ? 'Current' : 'Latest']]
        if (name === 'tasks' || name === 'board') modes.push(['open', 'Open only'])
        modes.push(['pick', 'Pick records'])
        return `<section class="block" data-section="${name}">
        <div class="block-head"><label><input data-enabled type="checkbox" ${d.enabled ? 'checked' : ''}>${icon(glyph, 16)}${title}</label>
          ${d.enabled && !only ? `<select aria-label="${title} selection" data-mode-select>${options(modes, mode)}</select>` : ''}
          ${d.enabled && mode !== 'pick' ? `<input type="number" aria-label="${title} limit" min="1" max="25" data-count value="${d.count}">` : ''}
          <div class="arrows"><button title="Move ${title} up" aria-label="Move ${title} up" data-move="-1" ${index ? '' : 'disabled'}>↑</button><button title="Move ${title} down" aria-label="Move ${title} down" data-move="1" ${index === 3 ? 'disabled' : ''}>↓</button></div>
        </div>
        ${
          d.enabled && mode === 'pick'
            ? `<div class="pick">
          ${items.length ? items.map((item) => `<label><input type="checkbox" data-pick="${esc(item.id)}" ${d.ids.includes(item.id) ? 'checked' : ''}><code>${esc(prefix + item.id)}</code><span>${esc(item.text)}</span></label>`).join('') : '<p class="sub">No records yet.</p>'}
        </div>`
            : ''
        }
      </section>`
      })
      .join('')
  }
  function draft() {
    if (app)
      return JSON.stringify({
        label: find('#recipient').value.trim(),
        access: find('#access').value,
        ttl: Number(find('#expiry').value),
        programs: find('#programs').checked,
        inputs: Object.fromEntries(
          [...root.querySelectorAll('[data-param]')].map((e) => [e.dataset.param, e.value]),
        ),
        fields: [...root.querySelectorAll('[data-field]:checked')].map((e) => e.dataset.field),
      })
    const only = restricted()
    const active = order.map((name) => defs[name]).filter((d) => d.enabled && (!only || d.ids.length))
    const sectionList = active.map((d) => {
      const mode = only ? 'pick' : d.mode
      return { name: d.name, mode, count: mode === 'pick' ? 5 : d.count, ids: mode === 'pick' ? d.ids : [] }
    })
    return JSON.stringify({
      label: find('#recipient').value.trim(),
      access: find('#access').value,
      ttl: Number(find('#expiry').value),
      history: !only && find('#history').checked,
      programs: !only && find('#programs').checked,
      layout: {
        title: find('#page-title').value.trim(),
        brief: find('#brief').value.trim(),
        sections: sectionList,
        priority,
        quote: !!(defs.notes.enabled && catalog.quote && find('#quote').checked),
        searches: !!(!only && defs.notes.enabled && catalog.searches.length && find('#searches').checked),
      },
    })
  }
  function display() {
    const p = preview
    if (!p) return
    const format = find('#format').value
    const article = new DOMParser().parseFromString(p.html, 'text/html').querySelector('article')
    const visible = Array.from(article.textContent.trim())
    const excerpt = visible.slice(0, 1000).join('')
    const complete = [...article.querySelectorAll('section:first-of-type li')]
      .slice(0, p.next.length)
      .filter((row) => excerpt.includes(row.textContent)).length
    find('#preview').innerHTML =
      format === 'summary'
        ? `<div class="page-sample">
      <h3>${esc(p.title)}</h3>
      <p class="stamp">STATE v${p.version} · ${esc(p.coverage)} · ${esc(p.scope)}</p>
      <div class="evidence">${p.rows
        .map((row) => {
          const parts = row.match(/^([a-z]+\.[^ |]+|BRIEF:|QUOTE|SAVED SEARCH:)(?: \| | )([\s\S]*)$/)
          return parts ? `<div><b>${esc(parts[1])}</b> ${esc(parts[2])}</div>` : `<div>${esc(row)}</div>`
        })
        .join('')}</div>
      ${p.next.length ? `<div class="stamp">NEXT</div><div class="tools">${p.next.map((k) => `<code>${esc(k)}</code>`).join('')}</div>` : ''}
      <details><summary>${p.commands.length} command${p.commands.length === 1 ? '' : 's'} · ${p.controls.length} controls</summary>
        ${p.commands.map((s) => `<div>${esc(s)}</div>`).join('')}
        ${p.controls.map((c) => `<div>${esc(c.key)} · ${esc(c.caption)} · ${c.role}</div>`).join('')}</details>
    </div>`
        : `<pre>${esc(format === 'prefix' ? excerpt : p[format])}</pre>`
    const size = format === 'markdown' ? new TextEncoder().encode(p.markdown).length : p.bytes
    find('#measure').textContent =
      `${p.rows.length} data rows  ·  ${(size / 1024).toFixed(1)} KiB ${format === 'markdown' ? 'Markdown' : 'HTML'}${size > 15000 ? ' · Above the 15 kB target' : ''}`
    if (format === 'prefix')
      find('#measure').textContent =
        complete + '/' + p.next.length + ' NEXT actions in 1,000 characters · estimated from HTML'
    if (app) return
    find('#choices').innerHTML = p.controls
      .map((c) => {
        const i = priority.indexOf(c.key)
        return `<button type="button" data-choice="${esc(c.key)}" title="${esc(c.caption)}" aria-pressed="${i >= 0}" ${priority.length >= 3 && i < 0 ? 'disabled' : ''}>${i >= 0 ? i + 1 + ' · ' : ''}${esc(c.key)}</button>`
      })
      .join('')
  }
  function error(message) {
    disabled(true)
    preview = null
    find('#measure').textContent = ''
    find('#preview').innerHTML = `<p class="link-error">${esc(message)}</p>`
  }
  function update() {
    disabled(true)
    const id = ++generation
    clearTimeout(timer)
    timer = setTimeout(async () => {
      if (!root.isConnected) return
      if (app && !root.querySelector('[data-field]:checked'))
        return error('Select at least one returned field.')
      if (restricted() && !Object.values(defs).some((d) => d.enabled && d.ids.length))
        return error('Select at least one record on the left.')
      try {
        const p = await api('links/preview', {
          wid: current.id,
          draft: draft(),
          application: app?.id || '',
          reader: find('[data-mode="reader"]').getAttribute('aria-pressed'),
        })
        if (id !== generation || !root.isConnected) return
        priority = priority.filter((k) => p.controls.some((c) => c.key === k))
        preview = p
        display()
        disabled(busy)
      } catch (e) {
        if (id === generation) error(e.message)
      }
    }, 160)
  }
  root.oninput = (e) => {
    const el = e.target
    if (el.tagName === 'SELECT' || el.type === 'checkbox') return
    if (el.hasAttribute('data-count'))
      defs[el.closest('[data-section]').dataset.section].count = Number(el.value)
    update()
  }
  root.onchange = (e) => {
    const el = e.target,
      block = el.closest('[data-section]')
    // Text fields already update on input. A second preview on blur swallows a compile click.
    if (el.tagName !== 'SELECT' && el.type !== 'checkbox') return
    if (el.id === 'choose-app') {
      location.hash = el.value === 'workspace' ? 'links' : 'app/' + el.value
      return
    }
    if (el.id === 'format') return display()
    if (block) {
      const d = defs[block.dataset.section]
      if (el.hasAttribute('data-mode-select')) d.mode = el.value
      else if (el.hasAttribute('data-enabled')) d.enabled = el.checked
      else if (el.dataset.pick) {
        d.ids = el.checked ? [...d.ids, el.dataset.pick] : d.ids.filter((id) => id !== el.dataset.pick)
        return update()
      } else return
      showSections()
    }
    if (el.id === 'template' && el.value) {
      for (const d of Object.values(defs)) {
        d.enabled =
          el.value === 'full' ||
          (el.value === 'open' ? ['tasks', 'board'].includes(d.name) : d.name === 'notes')
        d.mode = el.value === 'open' && d.enabled ? 'open' : 'latest'
        d.count = d.name === 'memory' ? 10 : 5
      }
      priority = []
      el.value = ''
      showSections()
    }
    if (el.id === 'access') showSections()
    update()
  }
  root.onclick = async (e) => {
    const el = e.target.closest('button')
    if (!el || el.disabled || busy) return
    const d = el.dataset
    if (app && d.fields) {
      for (const box of root.querySelectorAll('[data-field]')) box.checked = d.fields === 'all'
      update()
      return
    }
    if (d.move) {
      const i = order.indexOf(el.closest('[data-section]').dataset.section),
        j = i + Number(d.move)
      ;[order[i], order[j]] = [order[j], order[i]]
      showSections()
      update()
    }
    if (d.mode) {
      root.querySelectorAll('[data-mode]').forEach((b) => b.setAttribute('aria-pressed', String(b === el)))
      update()
    }
    if (d.choice) {
      priority = priority.includes(d.choice)
        ? priority.filter((k) => k !== d.choice)
        : [...priority, d.choice]
      display()
      update()
    }
    if (d.action === 'compile' && preview) {
      const raw = draft()
      busy = true
      disabled(true)
      try {
        const result = await api('links/compile', { wid: current.id, draft: raw, application: app?.id || '' })
        await issued(result)
      } catch (e) {
        failure(e)
      } finally {
        busy = false
        disabled(!preview)
      }
    }
  }
  showSections()
  update()
}
