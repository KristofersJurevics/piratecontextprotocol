// Only the owner UI uses sessions. PCP capability requests always keep their original GET path.
const csrf = document.querySelector('meta[name=pcp-admin]')?.content
export const adminRoot = csrf ? '/pcp/admin' : ''
export const nestedDemo = location.pathname.startsWith(adminRoot + '/demo/')
export const apiRoot = adminRoot + (nestedDemo ? '/demo' : '') + '/_cockpit/'
const writes = new Set([
  'workspace',
  'issue',
  'revoke',
  'policy',
  'apps/manage',
  'plan',
  'check',
  'identify',
  'links/preview',
  'links/compile',
])
function forget() {
  for (const key of Object.keys(sessionStorage)) {
    if (key.startsWith('pcp.') || /^draft\.(demo|local)\./.test(key)) sessionStorage.removeItem(key)
  }
}
function signedOut() {
  forget()
  document.body.replaceChildren()
  history.replaceState(null, '', adminRoot + '/')
  location.reload()
}
export async function api(path, args = {}) {
  const params = new URLSearchParams(args)
  const post = path === 'apps/anything' || path === 'apps/mcp' || (csrf && writes.has(path))
  const res = await fetch(apiRoot + path + (post ? '' : '?' + params), {
    cache: 'no-store',
    redirect: 'error',
    ...(post
      ? { method: 'POST', headers: csrf ? { 'X-PCP-CSRF': csrf } : { 'X-PCP-Cockpit': '1' }, body: params }
      : {}),
  })
  if (csrf && res.status === 401) {
    signedOut()
    throw new Error('Session expired.')
  }
  const result = await res.json()
  if (!res.ok) throw new Error(result.detail || 'Request failed')
  return result
}
export function attachSession(failure) {
  if (!csrf) return
  const logout = document.querySelector('#sign-out')
  logout.hidden = false
  window.addEventListener('storage', (e) => {
    if (e.key === 'pcp.logout') signedOut()
  })
  window.addEventListener('pageshow', (e) => {
    if (e.persisted) location.reload()
  })
  logout.onclick = async () => {
    logout.disabled = true
    try {
      const res = await fetch(adminRoot + '/logout', {
        method: 'POST',
        headers: csrf ? { 'X-PCP-CSRF': csrf } : { 'X-PCP-Cockpit': '1' },
        redirect: 'error',
      })
      if (!res.ok && res.status !== 401) throw Error('Could not sign out. Reload and try again.')
      localStorage.setItem('pcp.logout', String(Date.now()))
      signedOut()
    } catch (error) {
      logout.disabled = false
      failure(error)
    }
  }
}
