// Read-only node metrics are independent of the currently selected workspace.
const number = (n) => (n == null ? '—' : n.toLocaleString('en-US'))
function size(n) {
  if (n == null) return '—'
  let i = 0
  while (n >= 1024 && i < 4) {
    i++
    n /= 1024
  }
  return number(Math.round(n * 10) / 10) + ' ' + ['B', 'KiB', 'MiB', 'GiB', 'TiB'][i]
}
function age(seconds) {
  if (seconds == null) return '—'
  const d = Math.floor(seconds / 86400),
    h = Math.floor(seconds / 3600) % 24,
    m = Math.floor(seconds / 60) % 60
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m ${seconds % 60}s`
}
const time = (stamp) =>
  new Date(stamp * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
const $ = (s) => document.querySelector(s)
let browserProbe,
  last,
  range = 'day',
  checking = false,
  pending = false

function paintTraffic() {
  if (!last || !$('#plot')) return
  const series = last.traffic[range]
  const data = series.buckets
  const max = Math.max(...data, 1)
  $('#test-read').hidden = series.requests > 0 || last.source !== 'embedded'
  const span = range === 'day' ? 3600 : 120
  const begin = last.traffic.end - span * data.length
  for (const b of document.querySelectorAll('[data-range]'))
    b.setAttribute('aria-pressed', String(b.dataset.range === range))
  $('#traffic-count').textContent = number(series.requests)
  $('#breakdown').textContent =
    `${number(series.readers)} reader requests · ${number(series.errors)} HTTP errors`
  $('#plot').innerHTML = data
    .map((value, i) => {
      const text = `${time(begin + i * span)} – ${time(begin + (i + 1) * span)} · ${number(value)} requests`
      return `<button type="button" aria-label="${text}" data-tip="${text}"><span style="height:${(100 * value) / max}%"></span></button>`
    })
    .join('')
  $('#chart-labels').innerHTML = [0, 0.25, 0.5, 0.75, 1]
    .map((f) => `<span>${time(begin + span * data.length * f)}</span>`)
    .join('')
  const tip = $('#chart-tip')
  const baseline = series.requests
    ? `${range === 'day' ? 'Hourly' : 'Two-minute'} totals · local time`
    : 'No PCP requests in this window.'
  tip.textContent = baseline
  for (const b of $('#plot').children) {
    b.onpointerenter = b.onfocus = b.onclick = () => (tip.textContent = b.dataset.tip)
    b.onpointerleave = b.onblur = () => (tip.textContent = baseline)
  }
}

function paintStatus(info, ctx) {
  const { esc, icon } = ctx
  const db = info.database
  const local = info.source === 'embedded'
  const check = info.probe
  const down = info.status === 'offline'
  const degraded = info.status === 'degraded' || check.status === 'failed' || !info.listenerOK
  const status = down ? 'Offline' : degraded ? 'Degraded' : 'Online'
  const connection = $('#connection')
  connection.className = status.toLowerCase()
  connection.querySelector('span').textContent = status
  connection.title = (local ? 'Built-in PCP listener' : 'pcp serve') + ' · ' + status
  $('#sample').hidden = !info.demo
  if (!$('#node-panel')) return
  $('#eyeline').textContent = 'Server overview'
  $('#page-title-main').textContent = new URL(info.origin).host
  $('#app-story').textContent =
    `PCP ${info.pcp} + ${info.versions[0]}  ·  NBL ${info.nbl}  ·  Server ${info.server}`
  $('#node-stats').innerHTML = [
    ['clock', 'Uptime', age(info.uptime)],
    ['activity', 'Requests · 24h', number(info.traffic.day.requests)],
    ['grants', 'Active grants', number(db.grants)],
    ['memory', 'Database', size(db.bytes)],
  ]
    .map(([glyph, title, value]) => `<div><span>${icon(glyph, 15)}${title}</span><b>${esc(value)}</b></div>`)
    .join('')
  const probeStatus = {
    ok: 'Reachable',
    failed: 'Failed',
    unchecked: 'Not checked',
    unconfigured: 'Not configured',
  }
  const row = (name, detail, state, value) =>
    `<div class="check-row"><i class="light ${state}"></i><div><b>${name}</b><small>${esc(detail)}</small></div><span class="check-value ${state}">${esc(value)}</span></div>`
  $('#checks').innerHTML =
    row(
      local ? 'Local PCP listener' : 'PCP service',
      local ? 'Built-in endpoint · /healthz' : 'Last report ' + time(info.lastReport),
      down || !info.listenerOK ? 'bad' : 'good',
      down ? 'No heartbeat' : info.listenerOK ? 'Online' : 'Check failed',
    ) +
    row(
      'Database',
      db.ok
        ? `${db.workspaces} workspace${db.workspaces === 1 ? '' : 's'} · ${size(db.free)} free on disk`
        : 'SQLite query failed',
      db.ok ? 'good' : 'bad',
      db.ok ? 'Readable' : 'Unavailable',
    ) +
    row(
      'Public HTTPS',
      check.status === 'ok'
        ? `${check.ms} ms · checked ${time(check.at)}`
        : check.detail || info.publicHealth || 'Set PCP_PUBLIC_ORIGIN to an HTTPS origin',
      check.status === 'ok' ? 'good' : check.status === 'failed' ? 'bad' : 'idle',
      probeStatus[check.status],
    ) +
    row(
      'External agent',
      info.publicHealth ? 'Verify from a chat using the test prompt' : 'Needs a public endpoint',
      'idle',
      'Unverified',
    )
  $('#copy-probe').disabled = !info.publicHealth
  $('#status-time').textContent =
    `Updated ${time(info.observed)} · ${number(db.receipts)} receipts across all workspaces`
  $('#check-now').textContent = checking ? 'Checking…' : info.publicHealth ? 'Check now' : 'Refresh'
  $('#check-now').disabled = checking
  paintTraffic()
}

export async function checkStatus(ctx, probe = false) {
  if (pending && !probe) return
  pending = true
  try {
    if (probe) {
      checking = true
      if (last) paintStatus(last, ctx)
      if (last.publicHealth && new URL(last.publicHealth).origin === location.origin) {
        const start = performance.now()
        try {
          const r = await fetch(last.publicHealth, {
            cache: 'no-store',
            redirect: 'error',
            credentials: 'omit',
            signal: AbortSignal.timeout(6000),
          })
          const health = await r.json()
          if (!r.ok || health.status !== 'ok' || health.pcp !== last.pcp) throw Error()
          browserProbe = { status: 'ok', ms: Math.round(performance.now() - start), at: Date.now() / 1000 }
        } catch {
          browserProbe = { status: 'failed', detail: 'Public health check failed.' }
        }
      } else await ctx.api('check')
    }
    const info = await ctx.api('status')
    if (browserProbe) info.probe = browserProbe
    info.listenerOK = true
    if (info.source === 'embedded') {
      try {
        const res = await fetch(info.localHealth, { cache: 'no-store', redirect: 'error' })
        info.listenerOK = res.ok && (await res.json()).status === 'ok'
      } catch {
        info.listenerOK = false
      }
    }
    checking = false
    last = info
    paintStatus(info, ctx)
  } catch (e) {
    ctx.disconnected()
    if ($('#check-now')) {
      $('#check-now').disabled = false
      $('#check-now').textContent = 'Retry'
      $('#status-time').textContent = 'Status unavailable. Showing the last known values.'
    }
  } finally {
    checking = false
    pending = false
  }
}

export function server(ctx) {
  const { view, btn, icon, copy, failure } = ctx
  view.innerHTML = `<div id="node-panel">
    <div id="node-stats" class="panel"></div>
    <div class="grid server-grid">
      <article class="panel traffic">
        <div class="head"><h2>Request activity</h2><div class="switches"><button data-range="hour">1h</button><button data-range="day">24h</button></div></div>
        <div class="count-row"><b id="traffic-count">—</b><span id="breakdown"></span></div>
        <div class="plot-box"><div id="plot" aria-label="Requests per interval"></div><button hidden id="test-read" class="btn">Send a test read</button></div>
        <div id="chart-labels"></div><p id="chart-tip">Waiting for the local server…</p>
      </article>
      <article class="panel connectivity">
        <div class="head"><h2>Connectivity</h2><button class="quiet" id="check-now">Check now</button></div>
        <div id="checks"></div>
        <div class="tools check-actions"><button class="quiet" id="copy-probe" disabled>${icon('copy', 14)} Copy test prompt</button><button class="quiet" data-action="diagnose">${icon('link', 14)} Check a link</button></div>
      </article>
    </div>
    <div class="node-foot"><span id="status-time"></span><a class="quiet" href="#activity">Receipt activity ${icon('arrow', 15)}</a></div>
  </div>`
  $('#test-read').onclick = async (e) => {
    e.currentTarget.disabled = true
    try {
      const res = await fetch(last.localHealth.replace(/\/healthz$/, ''), {
        cache: 'no-store',
        redirect: 'error',
      })
      if (!res.ok) throw Error('Local read failed')
      await checkStatus(ctx)
    } catch (error) {
      failure(error)
    } finally {
      if ($('#test-read')) $('#test-read').disabled = false
    }
  }
  $('#check-now').onclick = () => checkStatus(ctx, !!last?.publicHealth)
  $('#copy-probe').onclick = () =>
    copy(
      'Open this public PCP health URL and report the exact status, PCP and NBL versions you received. If fetching is unavailable, say so.\n\n' +
        last.publicHealth,
    ).catch(failure)
  for (const b of view.querySelectorAll('[data-range]'))
    b.onclick = () => {
      range = b.dataset.range
      paintTraffic()
    }
  if (last) paintStatus(last, ctx)
  checkStatus(ctx)
}

export function diagnose(ctx) {
  const { modal, api, esc, detail } = ctx
  modal(
    'Check a link',
    `<div class="flow">
    <p>Check an entry or action URL against this node’s grants. The URL will never be opened.</p>
    <label>PCP URL<input id="inspect-url" type="password" placeholder="https://…" autocomplete="off"></label>
    <button class="btn dark" id="identify">Check grant</button>
    <div id="diagnosis" aria-live="polite"></div></div>`,
  )
  const input = $('#inspect-url'),
    output = $('#diagnosis')
  $('#identify').onclick = async () => {
    try {
      const url = new URL(input.value.trim())
      let path = url.pathname
      if (path.startsWith('/g/')) path = atob(path.split('/')[3].replaceAll('-', '+').replaceAll('_', '/'))
      const match = path.match(/\/(0\.[45])\/([a-zA-Z0-9_-]{22})(?:\/|$)/)
      if (!match) throw Error('Use a PCP 0.4 or 0.5 capability URL.')
      const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(match[2]))
      const digest = [...new Uint8Array(bytes)].map((n) => n.toString(16).padStart(2, '0')).join('')
      const g = await api('identify', { digest })
      if (!g.id) {
        output.textContent = 'Unknown grant on this node. Check the workspace database and origin.'
        return
      }
      const notes = []
      if (match[1] !== g.pcp) notes.push('This link uses a different PCP version.')
      if (last && new URL(last.origin).origin !== url.origin)
        notes.push('The URL origin differs from the configured origin.')
      for (const [suffix, feature] of [
        ['/history', 'core.history'],
        ['/p/', 'core.programs'],
      ])
        if (path.includes(suffix) && !g.modules.includes(feature))
          notes.push('Missing ' + feature + ' on this grant.')
      output.innerHTML =
        detail('Grant', g.label + ' · #' + g.id) +
        detail('Status', g.status) +
        detail('Workspace', g.slug + ' · v' + g.version) +
        detail('Binding', 'PCP ' + g.pcp) +
        (g.revokedAt ? detail('Revoked', new Date(g.revokedAt).toLocaleString()) : '') +
        (g.expires ? detail('Expires', new Date(g.expires * 1000).toLocaleString()) : '') +
        `<p class="sub">${esc(g.modules.join(' · '))}</p>` +
        notes.map((n) => `<p class="error">${esc(n)}</p>`).join('')
    } catch {
      output.textContent = 'Could not check this link. Verify the address and local connection.'
    }
  }
  input.onkeydown = (e) => {
    if (e.key === 'Enter') $('#identify').click()
  }
}

export async function tools(ctx, page) {
  const { view, api, detail, esc, btn, current, copy, failure, showToast } = ctx
  const root = document.createElement('div')
  root.innerHTML = '<div class="empty">Loading node configuration…</div>'
  view.replaceChildren(root)
  const { env, registry, policies } = await api('configuration')
  if (!root.isConnected) return
  const entry = env.PCP_MOUNT_PREFIX_V05
  if (page === 'docs') {
    root.innerHTML = `<div class="grid docs-grid">
      <article class="panel"><div class="head"><h2>Working with PCP</h2></div>
      <h3>Share context</h3><p>Open <a href="#links">Links &amp; Access</a>, choose a workspace and build an entry link. Choose selected records to limit follow-up reads. Anyone with the URL can use its permissions.</p>
      <h3>Run a program</h3><p>In the <a href="#playground">NBL Playground</a>, pick a grant and try a dry run. Batches use <code>/n/{nonce}/b/</code> and separate steps with <code>/--/</code>.</p>
      <pre>note/add/Brief/--/task/add/Review/ref=@1</pre>
      <h3>Recover a result</h3><p>Check <code>/receipt/{nonce}</code> if a response disappears. A missing receipt leaves the outcome unknown. Retry with the original nonce and exact program.</p></article>
      <article class="panel"><div class="head"><h2>Node reference</h2></div>
      <a class="row" href="${esc(entry)}" target="_blank" rel="noreferrer">Agent quickstart ↗</a>
      <a class="row" href="#create">Build an application →</a><a class="row" href="#inspector">Protocol Inspector →</a>
      <a class="row" href="#grants">Manage grants →</a>
      <a class="row" href="#settings">Limits and policies →</a></article></div>`
    return
  }
  if (page === 'inspector') {
    root.innerHTML = `<article class="panel inspect-panel"><div class="head"><h2>Node capabilities</h2>${btn('Check a link', 'diagnose', 'link')}</div>
    <p class="sub bar">Operations from the built-in Workspace and enabled applications. Each grant exposes its permitted subset.</p>
    <pre>GET ${esc(entry)}/{cap}
GET ${esc(entry)}/{cap}/help
GET ${esc(entry)}/{cap}/s/{seed}/read/note/{id}
GET ${esc(entry)}/{cap}/n/{nonce}/b/{program}
GET ${esc(entry)}/{cap}/receipt/{nonce}</pre>
    <div class="tools bar"><input id="find-operation" type="search" placeholder="Filter operations or modules" aria-label="Filter operations"></div>
    <div id="operations"></div></article>`
    const render = () => {
      const q = root.querySelector('input').value.trim().toLowerCase()
      const rows = registry.filter((op) =>
        [op.name, op.module, op.description, op.signature].join(' ').toLowerCase().includes(q),
      )
      root.querySelector('#operations').innerHTML =
        rows
          .map(
            (op) =>
              `<div class="detail"><div><b>${esc(op.name)}</b><p class="sub">${esc(op.description)}</p></div><div><code>${esc(op.module)}</code><p class="mono">${esc(op.signature)}</p></div></div>`,
          )
          .join('') || '<p class="empty">No matching operations</p>'
    }
    root.querySelector('input').oninput = render
    render()
    return
  }
  root.innerHTML = `<div class="grid settings-grid">
    <article class="panel"><div class="head"><h2>Server configuration</h2>${btn('Copy settings', 'copy-env', 'copy')}</div>
      <p class="sub bar">These are the local process settings. Copy the environment values for your deployment. Restart the affected listener after changing them.</p>
      ${Object.entries(env)
        .map(([k, v]) =>
          detail(k.replace('PCP_', '').replaceAll('_', ' ').toLowerCase(), v === '' ? 'Local only' : v),
        )
        .join('')}
    </article>
    <article class="panel"><div class="head"><h2>Workspace policy</h2></div>
    ${
      current
        ? `<div class="flow bar">
      ${detail('Workspace', current.slug + ' · v' + current.version)}
      <label>Require opt/expect<select id="rule">${policies.map((v) => `<option value="${v}" ${current.policy === v ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      <p class="sub">Off accepts unguarded writes. Stateful protects changes to existing records. All requires a version for every write, including ticket changes.</p>
      ${btn('Save policy', 'policy', null, 'hot')}</div>`
        : btn('Create workspace', 'workspace', 'plus')
    }
    </article></div>`
  root.querySelector('[data-action="copy-env"]').onclick = () =>
    copy(
      Object.entries(env)
        .map(([k, v]) => k + '=' + v)
        .join('\n'),
    ).catch(failure)
  const save = root.querySelector('[data-action="policy"]')
  if (save)
    save.onclick = async () => {
      save.disabled = true
      try {
        const { policy } = await api('policy', {
          wid: current.id,
          value: root.querySelector('#rule').value,
        })
        current.policy = policy
        showToast('Policy saved for ' + current.slug)
      } catch (e) {
        failure(e)
      } finally {
        save.disabled = false
      }
    }
}
