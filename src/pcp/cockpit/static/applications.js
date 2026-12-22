import { apiRoot } from './session.js'
// User-supplied Python packages are installed by the operator at the CLI.
export function applicationMenu(apps, page, esc, icon) {
  const menu = document.querySelector('#installed-apps')
  menu.innerHTML = apps
    .filter((a) => !a.builtin)
    .map(
      (a) => `<a href="#app/${esc(a.id)}" ${page === 'app/' + a.id ? 'aria-current="page"' : ''}>
    <span class="symbol">${icon('overview', 19)}</span><span><b>${esc(a.name)}</b><small>${a.enabled ? 'Version ' + esc(a.version) : a.broken ? 'Unavailable' : 'Disabled'}</small></span></a>`,
    )
    .join('')
}

export function applicationManager(ctx, page) {
  const { view, apps, esc, icon, btn, api, refresh, modal, failure, showToast } = ctx
  const root = document.createElement('div')
  root.className = 'grid docs-grid app-manager'
  view.replaceChildren(root)
  const weather = apps.find((a) => a.id === 'weather')
  const download = (id) => apiRoot + 'apps/starter?app=' + encodeURIComponent(id)
  const commands = (id) => `pcp app check --smoke ./${id}
pcp app install ./${id}`
  if (page === 'create') {
    root.innerHTML = `<article class="panel"><div class="head"><h2>Start with a working app</h2>${icon('playground')}</div>
    <div class="flow bar"><p>Get a small Python handler and its manifest. Edit both files in your own project.</p>
    <label>Application ID<input id="app-id" value="greetings" maxlength="32" pattern="[a-z][a-z0-9_]{0,31}" required></label>
    <p class="sub">Use lowercase letters, digits and underscores. Start with a letter.</p>
    <div id="starter-example" class="page-sample"></div>
    <div class="tools"><a class="btn hot" id="download" download>${icon('down', 16)} Download ZIP</a>${btn('Try on this node', 'try-starter', 'play')}</div>
    <div class="error" role="alert"></div></div></article>
    <article class="panel"><div class="head"><h2>Make it yours</h2></div>
    <h3>1. Unzip the package</h3><p>Declare operations, inputs, landing fields and NEXT actions in <code>manifest.yaml</code>.</p>
    <h3>2. Connect your data</h3><p>Edit <code>handlers.py</code>. Each function returns a JSON object. Use <code>context.set</code> for local writes.</p>
    <h3>3. Install on the PCP host</h3><pre id="starter-commands"></pre>
    <p>Run these commands beside the extracted folder. Open Applications to build your first agent link.</p>
    </article>`
    const input = root.querySelector('#app-id')
    input.oninput = () => {
      const id = input.value
      const reserved = ctx.reserved.includes(id)
      const valid = input.checkValidity() && !reserved
      const a = root.querySelector('#download')
      const button = root.querySelector('[data-action="try-starter"]')
      const installed = apps.some((app) => app.id === id)
      button.disabled = !valid || installed
      root.querySelector('.error').textContent = reserved
        ? 'This ID is reserved by PCP.'
        : installed
          ? 'This ID is already installed. Choose another ID to try a fresh copy.'
          : ''
      root.querySelector('#starter-example').textContent = valid
        ? id === 'weather'
          ? 'READ weather/current/Hamburg'
          : 'READ ' + id + '/hello/World'
        : 'Enter a valid ID.'
      if (valid) a.href = download(id)
      else a.removeAttribute('href')
      root.querySelector('#starter-commands').textContent = valid ? commands(id) : ''
    }
    input.oninput()
  } else {
    root.innerHTML = `<div class="flow">
      <article class="panel"><div class="head"><h2>Weather</h2><span class="tag">Offline sample</span></div>
        <p>Try a second application with sample weather for any city. See how a single READ operation becomes a chatbot link.</p>
        <pre>weather/current/Hamburg</pre><div class="tools">${weather && !weather.enabled ? '<span class="tag">Disabled</span>' : weather ? '<a class="btn hot" href="#app/weather">Open Weather →</a>' : btn('Install Weather', 'weather', 'plus', 'hot')}
        <a class="quiet" href="${download('weather')}" download>Download source ↓</a></div>
      </article>
      <article class="panel"><div class="head"><h2>Local packages</h2></div>
        <p>Run these commands on the PCP host with the same database setting. Only check and install Python you trust. Handlers run with the server’s permissions.</p>
        <pre>${commands('my_app')}</pre>
        <a class="quiet" href="#create">Create an application →</a>
      </article>
    </div><article class="panel"><div class="head"><h2>Installed</h2>${btn('Refresh', 'refresh-apps', 'clock')}</div>
      ${apps
        .map(
          (
            a,
          ) => `<section class="app-item"><div class="inline"><b>${esc(a.name)}</b><span class="tag">${a.builtin ? 'Built in' : a.broken ? 'Unavailable' : a.enabled ? 'Enabled' : 'Disabled'}</span></div>
      <p class="sub">${esc(a.id)} · v${esc(a.version)}</p><div class="tools">${
        a.builtin
          ? '<a class="quiet" href="#demo-workspace">Open demo →</a>'
          : `${a.enabled ? `<a class="quiet" href="#app/${esc(a.id)}">Open →</a>` : ''}
      ${a.broken ? '' : `<button class="btn" data-change="${a.enabled ? 'disable' : 'enable'}" data-id="${esc(a.id)}">${a.enabled ? 'Disable' : 'Enable'}</button>`}
      <button class="btn danger" data-change="remove" data-id="${esc(a.id)}">Remove</button>`
      }</div></section>`,
        )
        .join('')}
      <p class="sub bar">Disabling pauses existing links. Enabling restores them.</p>
    </article>`
  }
  async function manage(app, action) {
    await api('apps/manage', { app, action })
    await refresh()
    if (action === 'install') location.hash = 'app/' + app
    else showToast(action === 'remove' ? 'Application removed' : 'Application updated')
  }
  root.onclick = async (e) => {
    const button = e.target.closest('button')
    if (!button || button.disabled) return
    const { action, change, id } = button.dataset
    if (change === 'remove') {
      modal(
        'Remove application?',
        `<div class="flow"><p>Removing <b>${esc(id)}</b> permanently disconnects its links and state. Reinstalling starts fresh. Original source files and receipts stay in place.</p>
      <div class="tools right">${btn('Cancel', 'close') + btn('Remove application', 'confirm-remove', null, 'danger')}</div></div>`,
      )
      document.querySelector('[data-action="confirm-remove"]').onclick = async () => {
        try {
          await manage(id, change)
          document.querySelector('#dialog').close()
        } catch (err) {
          failure(err)
        }
      }
      return
    }
    button.disabled = true
    try {
      if (action === 'refresh-apps') await refresh()
      if (action === 'weather') await manage('weather', 'install')
      if (action === 'try-starter') await manage(root.querySelector('#app-id').value, 'install')
      if (change) await manage(id, change)
    } catch (err) {
      failure(err)
    } finally {
      button.disabled = false
    }
  }
}

export function parameterFields(op, values, esc) {
  return op.parameters
    .map((p) => {
      const value = Object.hasOwn(values, p.name) ? values[p.name] : ''
      const attr = `data-param="${esc(p.name)}" required`
      const field =
        p.type === 'PRIO'
          ? `<select ${attr}>${['low', 'normal', 'high'].map((v) => `<option ${value === v ? 'selected' : ''}>${v}</option>`).join('')}</select>`
          : `<input ${attr} type="${p.type === 'DATE' ? 'date' : 'text'}" value="${esc(value)}">`
      return `<label>${esc(p.name)} · ${esc(p.type)}${field}</label>`
    })
    .join('')
}

export function applicationFields(app, esc) {
  const op = app.operations.find((o) => o.name === app.landing)
  return `<div class="builder-pair"><label>Access<select id="access"><option value="read">Read only</option>
    ${app.operations.some((o) => o.effect === 'WRITE') ? '<option value="write">Read &amp; write</option>' : ''}</select></label>
    <label><input id="programs" type="checkbox">Saved programs</label></div>
    <div class="section-title"><h3>First fetch</h3><code>${esc(op.name)}</code></div>
    ${parameterFields(op, app.inputs, esc)}
    <div><p class="sub">${op.parameters.length ? 'These values set the first fetch. Agents can supply other inputs on follow-up reads.' : 'This operation takes no parameters.'}</p></div>
    <div><div class="section-caption">Returned fields <span>${esc(op.name)}</span></div>
    ${app.fields.length > 1 ? '<div class="tools app-bulk"><button type="button" class="quiet" data-fields="all">Select all</button><button type="button" class="quiet" data-fields="none">Clear all</button></div>' : ''}
    <div class="tools checks app-checks">${app.fields.map((f) => `<label><input type="checkbox" checked data-field="${esc(f)}">${esc(f)}</label>`).join('')}</div></div>
    <p class="sub">Field selection applies to every call of this operation. Other commands return their own fields.</p>
    <div class="section-title"><h3>Operations</h3><a class="quiet" href="#install">Manage apps →</a></div>
    <div>${app.operations.map((o) => `<div class="block" data-effect="${o.effect}"><code>${o.effect} ${esc(o.name)}</code><p class="sub">${esc(o.summary)}</p></div>`).join('')}</div>`
}
