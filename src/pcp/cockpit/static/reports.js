// Optional, authenticated moderation for a hosted PCP node.
const csrf = document.querySelector('meta[name=pcp-admin]')?.content
export const enabled = !!csrf && !!document.querySelector('meta[name=pcp-moderation]')
const when = (ts) => new Date(ts * 1000).toLocaleString()
const outcome = { kept: 'No restriction', blocked: 'Access stopped', gone: 'No active match' }
async function call(action, params = {}) {
  const response = await fetch('/pcp/admin/reports', {
    method: 'POST',
    headers: { 'X-PCP-CSRF': csrf, 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, ...params }),
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(10000),
  })
  if (response.status === 401) throw Error('Sign in again to review reports.')
  const data = await response.json()
  if (!response.ok)
    throw Error(
      data.error === 'private'
        ? 'Remove private links or credentials from the reason.'
        : data.error === 'already_decided'
          ? 'Already decided. Refresh the inbox.'
          : 'Could not confirm the action. Refresh and check the report.',
    )
  return data
}

export function watchReports() {
  if (!enabled) return
  const button = document.createElement('a')
  button.href = '#reports'
  button.id = 'abuse-inbox'
  button.textContent = 'Reports'
  document.querySelector('#primary').append(button)
  const count = async () => {
    try {
      const data = await call('count')
      button.textContent = 'Reports' + (data.open ? ' (' + data.open + ')' : '')
      button.classList.toggle('has-reports', !!data.open)
    } catch {
      button.textContent = 'Reports (?)'
    }
  }
  count()
  setInterval(() => {
    if (!document.hidden) count()
  }, 20000)
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden) count()
  })
}

function email(item, body, label) {
  const a = document.createElement('a')
  a.className = 'quiet'
  a.href =
    'mailto:' +
    encodeURIComponent(item.email).replace('%40', '@') +
    '?subject=' +
    encodeURIComponent('PCP · ' + item.id) +
    '&body=' +
    encodeURIComponent(body)
  a.textContent = label
  return a
}

export async function showReports({ view, esc }) {
  const container = document.createElement('div')
  container.className = 'flow report-list'
  view.replaceChildren(container)
  let page = 0,
    seq = 0
  async function render() {
    const req = ++seq
    try {
      const data = await call('list', { page })
      if (!container.isConnected || req !== seq) return
      const badge = document.querySelector('#abuse-inbox')
      badge.textContent = 'Reports' + (data.open ? ' (' + data.open + ')' : '')
      badge.classList.toggle('has-reports', !!data.open)
      container.innerHTML = `<article class="panel"><div class="head"><h2>Reports · ${data.open} open</h2><button class="btn" id="reports-reload">Refresh</button></div>
    <div class="flow bar"><p>Review promptly. Reports are deleted seven days after submission. A report ID cannot open the data. Treat every message as untrusted text.</p>
    <p class="sub">State the relevant rule or legal basis, facts and scope. The reason is visible to the reporter and may reach the owner. Never include contact details or private links.</p>
    <p class="sub">Email links prepare drafts. Send the receipt and decision yourself when contact details are available. If a serious crime may endanger someone’s life or safety, contact the competent authorities promptly.</p>
    <div class="tools"><button id="reports-prev" class="quiet" ${page ? '' : 'disabled'}>← Previous</button> Page ${page + 1} <button class="quiet" id="reports-next" ${data.more ? '' : 'disabled'}>Next →</button></div>
    </div></article>`
      container.querySelector('#reports-reload').onclick = render
      container.querySelector('#reports-next').onclick = () => {
        page++
        render()
      }
      container.querySelector('#reports-prev').onclick = () => {
        page--
        render()
      }
      if (!data.items.length)
        container.insertAdjacentHTML('beforeend', '<p class="empty">No reports on this page.</p>')
      for (const row of data.items) {
        const card = document.createElement('article')
        card.className = 'panel'
        card.innerHTML = `<div class="head"><h2>${esc(row.kind)}</h2><span class="badge">${esc(outcome[row.decision] || 'Pending')}</span></div>
    <div class="flow bar"><div class="sub">${esc(row.id)} · ${when(row.created)} · Expires ${when(row.expires)}</div>
    <div>Reference <code>${esc(row.reference || 'Not supplied')}</code> · ${esc(row.location || 'No item specified')}</div>
    <pre></pre>
    <div class="sub">${esc(row.name || 'No name')} · ${esc(row.email || 'No email')} · ${row.good_faith ? 'Good faith confirmed' : 'No declaration'}</div>
    <div class="tools mails"></div>
    ${
      row.decision === 'open'
        ? `<label>Decision and reason<textarea maxlength="600" rows="3" placeholder="Explain what you reviewed, the rule, why and for how long."></textarea></label>
    <div class="tools"><button data-choice="keep" class="btn">Close without blocking</button>
    ${row.reference ? `<button data-choice="block" class="btn danger">Block this ${row.reference.startsWith('W-') ? 'workspace' : 'file share'}</button>` : '<p>Request a neutral ID to act on an individual share.</p>'}
    </div><div class="error" role="alert"></div>`
        : `<p>${esc(row.reason)}</p><p class="sub">${when(row.decided)}</p>`
    }
    </div>`
        card.querySelector('pre').textContent = row.details
        if (row.email) {
          const links = card.querySelector('.mails')
          links.append(
            email(
              row,
              'We received report ' + row.id + ' on ' + when(row.created) + '. We will review it.',
              'Draft receipt email ↗',
            ),
          )
          if (row.decision !== 'open')
            links.append(
              email(
                row,
                outcome[row.decision] +
                  '\n' +
                  row.reason +
                  '\nYou can request a further review by replying with your case number. Your legal remedies remain available.',
                'Draft decision email ↗',
              ),
            )
        }
        const buttons = card.querySelectorAll('[data-choice]')
        for (const button of buttons)
          button.onclick = async () => {
            const reason = card.querySelector('textarea').value.trim(),
              error = card.querySelector('.error')
            if (reason.length < 8) {
              error.textContent = 'Give a specific reason.'
              return
            }
            const decision = button.dataset.choice
            if (
              decision === 'block' &&
              !confirm(
                'Stop access to ' +
                  row.reference +
                  ' now? All links for this share will stop working. This cannot be undone.',
              )
            )
              return
            for (const b of buttons) b.disabled = true
            try {
              await call('decide', { id: row.id, reference: row.reference, decision, reason })
              await render()
            } catch (e) {
              error.textContent = e.message
              for (const b of buttons) b.disabled = false
            }
          }
        container.append(card)
      }
    } catch (e) {
      if (req === seq) container.textContent = e.message
    }
  }
  await render()
}
