const form = document.querySelector('form')
const theme = document.querySelector('#theme')
const reveal = document.querySelector('#reveal')
const password = document.querySelector('#password')
const error = document.querySelector('.error')
const button = form.querySelector('button[type=submit]')
document.querySelector('#host').textContent = location.host
const paint = () => (theme.textContent = document.documentElement.dataset.theme === 'dark' ? '☀' : '☾')
paint()
theme.onclick = () => {
  const mode = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'
  document.documentElement.dataset.theme = mode
  localStorage.setItem('pcp.theme', mode)
  paint()
}
reveal.onclick = () => {
  password.type = password.type === 'text' ? 'password' : 'text'
  reveal.textContent = password.type === 'password' ? 'Show' : 'Hide'
  reveal.setAttribute('aria-label', reveal.textContent + ' password')
}
form.onsubmit = async (e) => {
  e.preventDefault()
  button.disabled = true
  error.textContent = ''
  try {
    const response = await fetch(form.action, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      cache: 'no-store',
      redirect: 'error',
      body: JSON.stringify({
        username: form.elements.username.value.trim(),
        password: password.value,
        remember: form.elements.remember.checked,
      }),
    })
    if (response.ok) {
      location.reload()
      return
    }
    error.textContent = (await response.json()).detail || 'Sign-in failed.'
  } catch {
    error.textContent = 'Could not reach this node. Please try again.'
  }
  password.value = ''
  password.focus()
  button.disabled = false
}
