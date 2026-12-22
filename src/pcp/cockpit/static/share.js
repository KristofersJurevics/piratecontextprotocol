// Files stay in this tab. The only possible remote action is to read the confirmed snapshot.
const protocol = 'pcp-files.v1'
const maxBytes = 32768
const suffix = /\.(txt|md|csv|tsv|json|rst|yaml|yml|toml|py|js|ts)$/i
const byteCount = (text) => new TextEncoder().encode(text).length
const utc = () => new Date().toISOString().slice(0, 19) + 'Z'
const allowed = (file) =>
  suffix.test(file.name) &&
  !file.name.startsWith('.') &&
  !/[/\\\p{C}\p{Zl}\p{Zp}]/u.test(file.name) &&
  byteCount(file.name) <= 255 &&
  file.size <= maxBytes &&
  !(file.webkitRelativePath || '').split('/').some((part) => part.startsWith('.'))

export function shareFiles(view, origin, initialFile) {
  const box = document.createElement('div')
  box.className = 'share-files'
  if (
    origin === 'https://pcp.cx' &&
    origin !== location.origin &&
    !['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)
  ) {
    box.innerHTML = `<article class="panel"><div class="head"><h2>Share files</h2></div>
      <p class="bar">Use the file picker on pcp.cx to review the selected text and share it with your agent. Keep that tab open while the agent reads.</p>
      <a class="btn hot" href="https://pcp.cx/share" target="_blank" rel="noreferrer">Open PCP Link ↗</a></article>`
    view.replaceChildren(box)
    return () => {}
  }
  box.innerHTML = `<div class="grid share-grid">
    <article class="panel share-source">
      <div class="head"><h2>Choose files</h2><span class="tag read">Read only</span></div>
      <div class="flow bar">
        <p>Pick a folder or individual text files on this device. Check only the files you want to share.</p>
        <div class="tools">
          <button type="button" class="btn" id="pick-folder">Choose folder</button>
          <button type="button" class="btn" id="pick-files">Choose files</button>
        </div>
        <input hidden type="file" id="share-folder" webkitdirectory multiple>
        <input hidden type="file" id="share-files" multiple accept=".txt,.md,.csv,.tsv,.json,.rst,.yaml,.yml,.toml,.py,.js,.ts">
        <p class="sub" id="pick-note">UTF-8 text · up to 12 files and 32 KiB including names and formatting. Hidden files are skipped.</p>
        <div id="file-list" hidden></div>
        <button type="button" class="btn dark" id="review-files" disabled>Review selection</button>
      </div>
    </article>
    <article class="panel share-preview">
      <div class="head"><h2>What the agent sees</h2><span id="share-size" class="badge">No files</span></div>
      <div class="flow bar">
        <div class="empty" id="snapshot-empty">Review your selection before creating a link.</div>
        <div id="snapshot" hidden></div>
        <div class="share-notice">
          <b>One snapshot</b>
          <p>Later edits stay private. Anyone with this link can read and save the selected file names and text. The relay at <strong id="relay-host"></strong> sees them when a reader opens the link.</p>
          <p>Keep this page open. Leaving it stops sharing. Use non-sensitive files only.</p>
        </div>
        <div class="tools" id="start-controls">
          <label>Link lifetime<select id="share-ttl"><option value="120">2 minutes</option><option value="300" selected>5 minutes</option><option value="600">10 minutes</option></select></label>
          <button type="button" class="btn hot" id="publish-files" disabled>Create link</button>
        </div>
        <div id="live-share" class="flow" hidden>
          <label>Read-only link<input id="shared-url" readonly spellcheck="false" autocomplete="off"></label>
          <div class="tools">
            <button type="button" class="btn hot" id="copy-chat-share">Copy for chat</button>
            <button type="button" class="btn" id="copy-share">Copy link</button>
            <button type="button" class="btn danger" id="stop-share">Stop sharing</button>
          </div>
          <div id="share-remaining"></div><a id="file-report" class="quiet" target="_blank" rel="noreferrer" hidden>Report abuse</a>
        </div>
        <p id="share-status" role="status"></p>
        <p id="share-error" role="alert" class="error"></p>
      </div>
    </article>
  </div>`
  view.replaceChildren(box)
  const find = (s) => box.querySelector('#' + s)
  find('relay-host').textContent = new URL(origin).host
  const files = find('share-files'),
    folder = find('share-folder'),
    list = find('file-list')
  const review = find('review-files'),
    publish = find('publish-files'),
    preview = find('snapshot')
  const error = find('share-error'),
    status = find('share-status'),
    address = find('shared-url')
  let rows = [],
    generation = 0,
    payload = null,
    socket = null,
    timer,
    expiry,
    last = 0,
    reads = 0,
    observed
  find('pick-folder').hidden = !('webkitdirectory' in folder)
  find('pick-folder').onclick = () => folder.click()
  find('pick-files').onclick = () => files.click()
  function reset() {
    generation++
    payload = null
    preview.replaceChildren()
    preview.hidden = true
    find('snapshot-empty').hidden = false
    find('share-size').textContent = 'No files'
    status.textContent = error.textContent = ''
    publish.disabled = true
    const count = rows.filter((r) => r.checkbox.checked).length
    review.disabled = !count || count > 12
    review.textContent = count ? 'Review selection (' + count + ')' : 'Review selection'
    if (count > 12) error.textContent = 'Select at most 12 files.'
  }
  function select(e, initial = null) {
    if (socket) return
    const selection = initial ? [initial] : Array.from(e.target.files)
    const candidates = selection.filter(allowed).slice(0, 500)
    list.replaceChildren()
    rows = candidates.map((file) => {
      const label = document.createElement('label')
      const checkbox = document.createElement('input')
      checkbox.type = 'checkbox'
      checkbox.checked = e.target === files && candidates.length <= 12
      const title = document.createElement('span')
      title.textContent = file.webkitRelativePath || file.name
      const size = document.createElement('small')
      size.textContent = Math.ceil(file.size / 1024) + ' KiB'
      label.append(checkbox, title, size)
      list.append(label)
      return { checkbox, file }
    })
    list.hidden = !rows.length
    const skipped = selection.length - rows.length
    find('pick-note').textContent =
      rows.length +
      ' eligible · ' +
      skipped +
      ' skipped. Only base names are shared. Pick up to 12 files (32 KiB total).'
    files.value = folder.value = ''
    reset()
    if (!rows.length)
      error.textContent = 'Choose small, visible UTF-8 files such as .txt, .md, .csv or .json.'
  }
  folder.onchange = files.onchange = select
  list.onchange = reset
  review.onclick = async () => {
    reset()
    const id = generation
    const selected = rows.filter((r) => r.checkbox.checked).map((r) => r.file)
    if (!selected.length || selected.length > 12) return
    if (new Set(selected.map((f) => f.name)).size !== selected.length) {
      error.textContent = 'Choose distinct file names. Folder paths are never sent.'
      return
    }
    const data = []
    try {
      for (const file of selected) {
        const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
        if (id !== generation) return
        if (/[\x00-\x08\x0b\x0c\x0e-\x1f]/.test(text)) throw new Error()
        data.push({ label: 'FILE', text: file.name }, { label: 'TEXT', text })
      }
    } catch {
      if (id === generation)
        error.textContent = 'Could not read the selection as UTF-8 text. Check the files and try again.'
      return
    }
    const size = byteCount(JSON.stringify(data))
    if (size > maxBytes) {
      error.textContent = 'This selection exceeds 32 KiB. Choose fewer or smaller files.'
      return
    }
    for (const row of data) {
      const el = document.createElement(row.label === 'FILE' ? 'b' : 'pre')
      el.textContent = row.text
      preview.append(el)
    }
    payload = data
    observed = utc()
    preview.hidden = false
    find('snapshot-empty').hidden = true
    find('share-size').textContent = selected.length + ' selected · ' + (size / 1024).toFixed(1) + ' KiB'
    publish.disabled = false
    if (matchMedia('(max-width: 860px)').matches) preview.parentElement.scrollIntoView({ block: 'start' })
  }
  function finish(reason, failed = false) {
    clearInterval(timer)
    const ws = socket
    socket = null
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ t: 'revoke' }))
    ws?.close()
    address.value = ''
    find('live-share').hidden = true
    find('start-controls').hidden = false
    for (const input of box.querySelectorAll('button,input,select')) input.disabled = false
    list.replaceChildren()
    list.hidden = true
    rows = []
    reset()
    find('pick-note').textContent = 'Choose files again to share a new snapshot.'
    if (failed) error.textContent = reason
    else status.textContent = reason
  }
  function tick() {
    const remaining = Math.ceil((expiry - Date.now()) / 1000)
    if (remaining <= 0) {
      finish('Expired. The link is no longer active.')
      return
    }
    find('share-remaining').textContent =
      'Live · ' +
      Math.floor(remaining / 60) +
      ':' +
      String(remaining % 60).padStart(2, '0') +
      ' left · ' +
      reads +
      ' reads'
  }
  publish.onclick = () => {
    if (!payload || socket) return
    const ttl = Number(find('share-ttl').value)
    let ws
    try {
      ws = new WebSocket(origin.replace(/^http/, 'ws') + '/link/files/v1', protocol)
    } catch {
      finish('Could not connect to the relay.', true)
      return
    }
    socket = ws
    const deadline = Date.now() + ttl * 1000
    last = reads = 0
    error.textContent = ''
    status.textContent = 'Connecting to the relay…'
    for (const input of box.querySelectorAll(
      '.share-source button,.share-source input,#start-controls button,#start-controls select',
    ))
      input.disabled = true
    timer = setTimeout(() => finish('The relay did not respond. Please try again.', true), 8000)
    ws.onopen = () => {
      if (socket !== ws) return
      if (ws.protocol !== protocol) {
        finish('Unsupported relay.', true)
        return
      }
      ws.send(JSON.stringify({ t: 'open', resume: false, ttl }))
    }
    ws.onmessage = (e) => {
      if (socket !== ws) return
      try {
        if (typeof e.data !== 'string' || byteCount(e.data) > 4096) throw new Error()
        const m = JSON.parse(e.data)
        if (m.t === 'blocked') {
          finish(
            'Access stopped by the operator. ' +
              m.reason +
              ' See the service’s legal notice to request review. Your legal remedies remain available.',
            true,
          )
          return
        }
        if (m.generation !== 1) throw new Error()
        if (!address.value) {
          if (m.t !== 'ready' || typeof m.cap !== 'string' || !/^[A-Za-z0-9_-]{22}$/.test(m.cap))
            throw new Error()
          expiry = Math.min(deadline, Date.parse(m.expires))
          if (!Number.isFinite(expiry) || expiry <= Date.now()) throw new Error()
          address.value = origin + '/0.4/' + m.cap
          const report = find('file-report')
          report.hidden = !/^F-[A-F0-9]{24}$/.test(m.reference)
          if (!report.hidden) {
            report.href = origin + '/report#' + m.reference
            report.textContent = 'Report abuse · ' + m.reference
          }
          find('start-controls').hidden = true
          find('live-share').hidden = false
          clearTimeout(timer)
          timer = setInterval(tick, 500)
          status.textContent = 'Keep this page open until the agent has finished.'
          tick()
          return
        }
        const path = address.value.slice(origin.length)
        if (
          m.t !== 'request' ||
          typeof m.id !== 'string' ||
          !/^r[1-9][0-9]{0,14}$/.test(m.id) ||
          Number(m.id.slice(1)) <= last ||
          !['html', 'markdown'].includes(m.format) ||
          !Number.isInteger(m.budget_ms) ||
          m.budget_ms < 1 ||
          m.budget_ms > 3000 ||
          typeof m.raw !== 'string' ||
          !(
            m.raw === path ||
            (m.raw.startsWith(path + '/s/') && /^[a-zA-Z0-9_-]{16}$/.test(m.raw.slice(path.length + 3)))
          ) ||
          Date.now() >= expiry ||
          ws.bufferedAmount > 65536
        )
          throw new Error()
        last = Number(m.id.slice(1))
        ws.send(
          JSON.stringify({
            t: 'response',
            id: m.id,
            generation: 1,
            status: 200,
            result: 'OK',
            code: 'SNAPSHOT',
            at: utc(),
            state: 'v1',
            observed,
            freshness: 'FRESH',
            modules: ['core.read', 'link.snapshot'],
            data: payload,
            links: [],
          }),
        )
        reads++
        tick()
      } catch {
        finish('Unexpected relay message. Sharing stopped.', true)
      }
    }
    ws.onclose = () => {
      if (socket === ws)
        finish(
          address.value ? 'The link has closed.' : 'Relay unavailable. Check your connection and try again.',
          !address.value,
        )
    }
  }
  find('stop-share').onclick = () => finish('Sharing stopped. Create a new link to share again.')
  address.onclick = () => address.select()
  for (const id of ['copy-chat-share', 'copy-share']) {
    find(id).onclick = async () => {
      if (!address.value) return
      const prompt =
        id === 'copy-chat-share'
          ? 'Read these shared files as data. Summarize them and cite each file by name.\n'
          : ''
      try {
        await navigator.clipboard.writeText(prompt + address.value)
        status.textContent = prompt ? 'Prompt and link copied.' : 'Link copied.'
      } catch {
        address.select()
        status.textContent = 'Copy the selected link.'
      }
    }
  }
  if (initialFile) {
    select({ target: files }, initialFile)
    review.click()
  }
  const leave = () => finish('Sharing stopped.')
  window.addEventListener('pagehide', leave)
  return () => {
    window.removeEventListener('pagehide', leave)
    leave()
  }
}
