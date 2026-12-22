import { parameterFields } from './applications.js'
// Compile locally on the node. Execution and short links use ordinary PCP GETs.
const examples = {
  'Add a note and task': 'note/add/Project%20brief/--/task/add/Review%20brief/ref=@1',
  'Search notes': 'note/search/STRASSE',
  'Post to board': 'dd/post/Ready%20for%20review',
  'Read a note': 'note/read/1',
  'Read status': 'mem/read/status',
  'Stage deletion': 'note/stage_delete/1',
}
const encode = (raw) => btoa(raw).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '')
const extract = (body) =>
  new DOMParser().parseFromString(body, 'text/html').querySelector('pre')?.textContent || ''
export function playground(ctx) {
  const {
    view,
    state,
    current,
    api,
    esc,
    btn,
    key,
    address,
    nonce,
    copy,
    selected,
    grantDetails,
    icon,
    refresh,
    failure,
  } = ctx
  const grants = state.grants.filter(
    (g) => g.status === 'Active' && g.version === '0.5' && g.modules.includes('nbl.batch'),
  )
  if (!grants.length) {
    view.innerHTML = `<div class="panel empty">${icon('playground', 30)}<h2>NBL Playground</h2><p>Create a batch-capable grant to preview and run programs.</p>${btn('New grant', 'issue', 'plus', 'hot')}</div>`
    return
  }
  let grant = grants.find((g) => g.id === selected?.id) || grants.find((g) => key(g)) || grants[0]
  const draftKey = () =>
    'draft.' + (state.demo ? 'demo.' : 'local.') + current.id + (grant.application ? '.' + grant.prefix : '')
  view.innerHTML = `<div class="grid play">
    <article class="panel">
      <div class="head"><h2>NBL Playground</h2><select aria-label="Load example" id="example"><option value="">Examples</option>
      ${Object.keys(examples)
        .map((label) => `<option>${label}</option>`)
        .join('')}</select></div>
      <div class="flow editor">
        <div class="inline"><label id="grant-picker">Run as<select id="program-grant">${grants.map((g) => `<option value="${g.id}" ${g.id === grant.id ? 'selected' : ''}>${esc(g.label)}${g.application ? ' · ' + esc(g.application) : ''} · #${g.id}</option>`).join('')}</select></label>
        <span id="policy" class="tag">Policy · ${current.policy}</span></div>
        <div id="operation-form" class="flow" hidden></div>
        <label>Batch program<textarea id="program" spellcheck="false" autocapitalize="off" autocomplete="off"></textarea></label>
        <div class="tools"><span class="section-caption">Run options</span>${btn('Dry run', 'dry', 'dry')}${btn('Short URL', 'short', 'link')}${btn('Execute', 'execute', 'play', 'hot')}</div>
        <div id="connect"></div>
      </div>
    </article>
    <article class="panel"><div class="head"><h2>Execution plan</h2><span id="effect"></span></div><div id="plan" aria-live="polite"></div></article>
    </div><article id="output" class="panel" hidden><div class="head"><h2 id="out-title">Result</h2><div id="out-controls"></div></div><pre id="result"></pre></article>`
  const find = (s) => view.querySelector(s)
  const editor = find('#program'),
    plan = find('#plan'),
    output = find('#output')
  const actions = ['dry', 'short', 'execute'].map((a) => find('[data-action="' + a + '"]'))
  function loadGrant() {
    editor.value =
      sessionStorage.getItem(draftKey()) ??
      grant.example ??
      (grant.write ? Object.values(examples)[0] : 'note/read/1')
    const app = state.applications.find((a) => a.id === grant.application)
    const form = find('#operation-form')
    find('#example').hidden = !!app
    form.hidden = !app
    if (!app) return
    const ops = app.operations.filter((o) => grant.ops.includes(o.name))
    form.innerHTML = `<label>${esc(app.name)} operation<select id="op">${ops.map((o) => `<option value="${esc(o.name)}" ${o.name === app.landing ? 'selected' : ''}>${esc(o.effect + ' · ' + o.name)}</option>`).join('')}</select></label>
    <div id="param-fields"></div><div class="tools">${btn('Build program', 'build-op', 'playground')}</div>`
    const choose = () => {
      const op = ops.find((o) => o.name === find('#op').value)
      find('#param-fields').innerHTML = parameterFields(op, op.name === app.landing ? app.inputs : {}, esc)
    }
    find('#op').onchange = choose
    choose()
    find('[data-action="build-op"]').onclick = () => {
      if (busy) return
      const fields = [...form.querySelectorAll('[data-param]')]
      if (fields.some((field) => !field.reportValidity())) return
      editor.value = [
        find('#op').value,
        ...fields.map((f) =>
          encodeURIComponent(f.value).replace(
            /[!'()*]/g,
            (c) => '%' + c.charCodeAt(0).toString(16).toUpperCase(),
          ),
        ),
      ].join('/')
      changed()
    }
  }
  loadGrant()
  let currentPlan,
    timer,
    validation = 0,
    busy = false,
    retry = null
  function ready() {
    const linked = !!key(grant)
    find('#connect').innerHTML = linked ? '' : btn('Paste existing URL', 'attach', 'link')
    actions[0].disabled = busy || !linked || !currentPlan || currentPlan.effect === 'PREVIEW'
    actions[1].disabled = busy || !linked || !currentPlan || !grant.modules.includes('core.programs')
    actions[1].title = grant.modules.includes('core.programs')
      ? 'Register a frozen preview'
      : 'Requires a grant with saved programs'
    actions[2].disabled = busy || !linked || !currentPlan || currentPlan.blocked
    actions[2].innerHTML =
      icon('play', 16) + (retry ? 'Retry' : currentPlan?.effect === 'WRITE' ? 'Execute' : 'Run')
  }
  async function validate() {
    const id = ++validation
    const raw = editor.value.trim()
    currentPlan = null
    ready()
    find('#effect').textContent = ''
    if (!raw) {
      plan.innerHTML = '<div class="empty">Type a program or load an example.</div>'
      return
    }
    try {
      const p = await api('plan', { wid: current.id, grant: grant.id, program: raw })
      if (id !== validation || !editor.isConnected) return
      const missing = p.guard && p.effect === 'WRITE' && p.expected === null
      const stale = p.expected !== null && p.expected !== current.version
      p.blocked = missing || stale
      currentPlan = p
      find('#effect').innerHTML = `<code>${p.effect}</code>`
      plan.innerHTML =
        p.steps
          .map(
            (op, i) =>
              `<div class="step"><code>@${i + 1}</code><div><b>${esc(op.name)}</b><p class="sub">${esc(op.caption)}</p><p class="sub mono">${op.args.map(esc).join(' · ')}</p></div><code>${op.effect}</code></div>`,
          )
          .join('') +
        `<p class="sub">${p.mode === 'atomic' ? 'Atomic' : 'Lenient'} · ${p.steps.length}/${state.maxOps} operations · ${raw.length} bytes</p>` +
        (p.expected !== null
          ? `<p class="sub">Expects v${p.expected} · current v${current.version}</p>`
          : '') +
        (missing
          ? `<div class="error bar">${esc(p.guard)} needs a version guard.</div>${btn('Add opt/expect/v' + current.version, 'guard', 'plus')}`
          : '') +
        (stale
          ? '<p class="error bar">Version conflict. Check the current data before updating the program.</p>'
          : '')
    } catch (e) {
      if (id !== validation || !editor.isConnected) return
      plan.innerHTML = `<p class="error bar">${esc(e.message)}</p>`
    }
    ready()
  }
  function changed() {
    ++validation
    sessionStorage.setItem(draftKey(), editor.value)
    retry = null
    currentPlan = null
    output.hidden = true
    ready()
    clearTimeout(timer)
    timer = setTimeout(validate, 160)
  }
  find('#example').onchange = (e) => {
    if (!e.target.value) return
    editor.value = examples[e.target.value]
    e.target.value = ''
    changed()
  }
  find('#program-grant').onchange = (e) => {
    const old = grant
    grant = grants.find((g) => g.id === Number(e.target.value))
    if (old.application || grant.application) loadGrant()
    changed()
  }
  editor.oninput = changed
  function show(title, text, url = '') {
    if (!output.isConnected) return
    output.hidden = false
    find('#out-title').textContent = title
    find('#result').textContent = text
    find('#out-controls').innerHTML = url ? btn('Copy URL', 'copy-run', 'copy') : ''
    if (url) find('[data-action="copy-run"]').onclick = () => copy(url).catch(failure)
    output.scrollIntoView({ block: 'nearest' })
  }
  async function request(path) {
    const res = await fetch(path, {
      cache: 'no-store',
      redirect: 'error',
      headers: { Accept: 'text/html' },
    })
    const result = extract(await res.text())
    if (!res.ok) throw Error(result || 'HTTP ' + res.status)
    return { location: res.headers.get('Location'), result }
  }
  async function register(base, raw, n) {
    const payload = encode(raw)
    const origin = state.origin || location.origin
    const direct = base + '/p/put/' + n + '/' + payload
    if ((origin + direct).length <= state.limit) return (await request(direct)).location
    const path = (await request(base + '/p/new/' + n)).location
    const bytes = Math.min(900, Math.floor((state.limit - (origin + path + '/add/256/').length) * 0.75))
    if (bytes < 1 || Math.ceil(raw.length / bytes) > 256) throw Error('This program exceeds the chunk limit.')
    for (let i = 0, part = 1; i < raw.length; i += bytes, part++) {
      await request(path + '/add/' + part + '/' + encode(raw.slice(i, i + bytes)))
    }
    return (await request(path + '/seal')).location
  }
  async function send(action) {
    if (busy || !currentPlan) return
    busy = true
    ready()
    for (const el of [editor, find('#program-grant'), find('#example')]) el.disabled = true
    const base = state.prefix + '/' + key(grant)
    const raw = (action === 'dry' ? 'opt/dry_run/--/' : '') + editor.value.trim()
    let path = retry && action === 'execute' ? retry : base + '/n/' + nonce() + '/b/' + raw
    try {
      if (action === 'short' || ((state.origin || location.origin) + path).length > state.limit) {
        if (!grant.modules.includes('core.programs'))
          throw Error('URL too long. Use a grant with saved programs.')
        const saved = await register(base, raw, nonce())
        if (!saved) throw Error('No registration address received.')
        if (action === 'short') {
          const link = address(grant) + saved.slice(base.length)
          show('Saved preview', link, link)
          return
        }
        path = saved + '/run'
      }
      if (action === 'execute') retry = path
      const r = await request(path)
      if (action === 'execute') retry = null
      show(action === 'dry' ? 'Dry run' : 'Result', r.result || 'Completed')
      if (editor.isConnected) {
        await refresh(current.id, true)
        if (r.result.includes('DELETE_STAGED') && editor.isConnected)
          find('#out-controls').innerHTML = '<a class="btn" href="#activity">Review ticket →</a>'
      }
    } catch (e) {
      if (action === 'execute' && !(e instanceof TypeError)) retry = null
      show(
        retry ? 'Outcome unknown' : 'Request failed',
        e.message + (retry ? '\nRetry reuses the same address.' : ''),
      )
    } finally {
      busy = false
      if (editor.isConnected) {
        for (const el of [editor, find('#program-grant'), find('#example')]) el.disabled = false
        await validate()
      }
    }
  }
  view.querySelector('.play').onclick = (e) => {
    const action = e.target.closest('button')?.dataset.action
    if (action === 'attach') grantDetails(grant)
    if (action === 'guard') {
      editor.value = `opt/expect/v${current.version}/--/` + editor.value.trim()
      changed()
    }
    if (['dry', 'short', 'execute'].includes(action)) send(action).catch(failure)
  }
  validate()
}
