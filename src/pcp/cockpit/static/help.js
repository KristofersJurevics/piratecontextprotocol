// Explanations stay in the owner UI and never enter an agent's response.
const hints = {
  'offline example':
    'Pick an example, then click Try offline sample. Library shows columns. Sensors shows lists, objects, dates and JSON.',
  'input mapping':
    'Fixed keeps the owner’s value. Agent input uses a test value. Default allows a caller override. Hidden stays owner-only. Each rule covers the entire top-level input, including nested fields.',
  'reusable mapping':
    'Save one template per server and tool. On your next visit, reconnect and choose the tool to restore it. Read again before sharing. Deleting the template leaves earlier snapshots unchanged.',

  'connect an mcp server':
    'MCP is a way for software to offer tools. Paste the address of a server you trust, or try the offline example.',
  'mcp endpoint':
    'The address that accepts MCP requests, often ending in /mcp. Your PCP server needs to be able to reach it.',
  'bearer token':
    'A key issued by the MCP service. Enter only the key. It is sent through this PCP node to the selected service and stays out of agent links.',
  'available tools':
    'Discovery lists the tools available to this connection. Choose a read-only tool. You can switch tools here after a read. Disconnect clears the token and unsaved preview.',
  'map a tool':
    'Choose a read, set its inputs and pick the fields to keep. A saved application gives the agent a short PCP command for the result.',
  'review inputs':
    'Check the exact values before running the tool once. A read-only label is supplied by the MCP server and cannot prove what it will do.',
  'map result fields':
    'Select all includes every page. Filter by group or field name to add or clear just the matches. Fields already selected outside the filter stay selected. Check the preview before sharing.',
  'agent preview':
    'This is the saved command and its data. You can narrow the fields further when building the link.',
  'application name':
    'A human-readable name shown in the menu and to the agent. Leave out private information.',

  'pcp link':
    'Give a chatbot a temporary read-only copy of selected text. You can do this from your browser without setting up a public server.',
  'grant id':
    'A reference number for this access link on your server. Knowing this number alone gives no access.',
  revoked:
    'The owner disabled this access link at the time shown. Changes already saved remain in the workspace.',
  protocol:
    'The set of rules used by this link. The version tells the agent which commands and response format to expect.',
  application:
    'The service or workspace this link opens. Its available commands depend on the permissions you choose.',
  'context for the chatbot':
    'Background information included on the first page. Anyone with the link can read it.',
  'message for the chatbot':
    'Text copied alongside the link when you choose Copy for chat. Edit it to tell the agent what you want done.',
  'shared records':
    'Items saved in this workspace. The access settings of each link decide which ones a reader can see.',
  'recent activity':
    'A receipt records a change, its time and the link used. Opening a page to read it does not create one.',
  'recover a result':
    'A nonce identifies one request. Keep the same nonce and program when retrying a change so it runs only once.',
  '1. unzip the package':
    'The manifest is a list of the commands your app offers and the information each one needs.',
  '2. connect your data':
    'A handler is the part of your app that retrieves or changes data when an agent requests a command.',
  '3. install on the pcp host': 'Run these commands in a terminal on the computer that runs your PCP server.',
  'run options':
    'Dry run previews a plan. Short URL saves a link to a preview. Execute can change real data. Retry repeats the same request after a lost response.',
  'choose files':
    'Pick a folder to list files on this device. Nothing in a folder is checked automatically. Only the files you review can be shared.',
  'what the agent sees':
    'A snapshot is a copy of the selected text at the time you review it. Other files and later edits stay private.',
  'link lifetime':
    'The link stops working when this timer runs out or you leave this page. You can also stop it early. A recipient may already have saved a copy.',
  'one snapshot':
    'The relay is the server that connects this tab to the reader. It can see the file names and text while delivering them. It does not keep a file archive.',
  uptime: 'Time since this server process started.',
  'active grants':
    'A grant gives anyone with its link specific permissions. Active means it has not expired or been revoked.',
  'requests · 24h':
    'How many requests reached this node over the last day. Several requests can come from the same agent.',
  database: 'Where this node saves workspaces, access permissions and records of changes.',
  'request activity':
    'Requests over time. One agent can make many requests. Checking server health does not count.',
  connectivity:
    'Whether the node responds locally and at its public address. An online node can still be unreachable from a particular chatbot.',
  'local pcp listener':
    'The copy of PCP running on your device. An agent on another computer cannot use a localhost link.',
  'pcp service':
    'The process that answers incoming links. Its heartbeat is a short status update sent every few seconds.',
  'public https':
    'The address a remote agent uses. A successful check only confirms that the public server answers.',
  'external agent':
    'A chatbot running elsewhere. Its browsing permissions decide which addresses it can open.',
  'link builder':
    'Choose what an agent may access and what appears first. Compile link creates the private URL you can give to the agent.',
  'agent name': 'A label for the link and its receipts. It does not verify which person or AI opened it.',
  access:
    'Read only permits viewing. Read & write permits changes. Selected records restricts access to the records you pick.',
  expires: 'After this deadline the link stops working. The workspace and changes already made remain.',
  history: 'Lets the holder see permitted changes by other agents in this workspace.',
  'view workspace history':
    'Allow this link to see the workspace’s change history, including work by other agents.',
  'saved programs':
    'Store a longer sequence of actions under a short URL. Opening that URL previews the sequence. Run executes it.',
  'save programs as short urls':
    'Lets this agent save a longer sequence of actions and share a shorter preview link.',
  'first fetch': 'What the agent receives when it opens the link for the first time.',
  'fat landing page':
    'A first page with the relevant data and next actions already included. Hiding an item here alone does not remove access to it.',
  'page content':
    'Choose what appears on the first page and in which order. Use Access to restrict subsequent reads.',
  'prioritize next actions':
    'Move the most useful actions to the top of the agent’s page. Each action still needs permission.',
  'quote from visible notes':
    'Show the calculated total if the configured source notes are available to this link.',
  'saved searches': 'Show results from searches already configured for this workspace.',
  'agent grants': 'Each grant belongs to one link. Revoke a grant to stop future requests using that link.',
  'capability url': 'This private link is the access key. Anyone who receives it can use its permissions.',
  'entry url': 'The address to give your agent. It contains the permission to open this view.',
  'open at': 'Decide whether the link opens the first page or jumps straight to one available read.',
  'use a fresh read address':
    'Give the reader a new URL for the same view to avoid a cached answer. Permissions and expiry stay the same.',
  'activity log':
    'Receipts show which changes the server committed, when they happened and which grant was used.',
  'workspace name': 'A workspace groups data and links. Its state number changes when saved data changes.',
  'connect a json api':
    'Connect a service that returns structured data. The PCP server requests it for the agent, so the agent needs no integration.',
  'endpoint url':
    'The web address your server reads. Use {name} where the agent may supply a value. Start with the release feed if you want to try it.',
  'application id':
    'A short internal name used in commands. Start with a lowercase letter. Use letters, digits and underscores.',
  'describe the operation': 'A short explanation that helps the agent decide when to use this command.',
  'choose fields':
    'Pick individual values from the reply. The names on the right are what the agent will see.',
  'returned fields': 'Only checked values from this operation will be returned to the agent.',
  operations: 'Commands available in this app. READ gets information. WRITE can change stored data.',
  'local packages':
    'An application installed on this machine. Only install code you trust because it runs with the server’s permissions.',
  'nbl playground':
    'Try a sequence of PCP commands. A dry run checks the plan. Execute can make real changes.',
  'run as': 'Use the permissions of this link while testing commands.',
  'batch program':
    'A list of commands for one request. Separate commands with /--/. Start with an example and use Dry run first.',
  'execution plan':
    'The steps PCP understood and whether they read or change data. A valid plan does not guarantee success.',
  'node capabilities':
    'Commands available on this server. A cap is the secret part of the link. A seed gives a read a fresh address. A nonce identifies one request.',
  'pcp url':
    'Paste a workspace or application link to check its status without opening it. Temporary file shares are managed in the sharing tab.',
  'workspace policy':
    'Choose when an agent must check that the workspace has not changed since it last read it.',
  'require opt/expect':
    'Require the version the agent saw earlier before accepting changes. If someone else changed the data, the agent must read it again.',
  'server configuration':
    'Settings for this running server. To change one, update the corresponding environment variable and restart the service.',
  'public origin': 'The public address used to build agent links, including https:// and the host name.',
  'mount prefix': 'The part of the address before a PCP 0.4 access key.',
  'mount prefix v05': 'The part of the address before a PCP 0.5 access key.',
  'max url bytes': 'Maximum size of the full URL. Encoded special characters may take more than one byte.',
  'max batch ops': 'Most operations the agent may combine in one request.',
  'max text bytes': 'Maximum size of one text input. Some characters take several bytes.',
  'confirm ttl': 'Seconds available to confirm a staged deletion. If it expires, the item stays intact.',
  'program ttl': 'How many seconds a saved program can wait before it expires.',
  'max registered bytes': 'Maximum size of a stored program behind a short link.',
  'reader replay ttl': 'Seconds the server may reuse a read response if its data is still current.',
  'preview guard':
    'Suppress recognized automatic link previews. Unknown previews may still open a write URL.',
  'handover links':
    'Copyable addresses a person can pass to another agent. They carry the same permissions as the original link.',
}

const selector =
  'label, h2, h3, .section-caption, .detail > span, .check-row b, #node-stats > div > span, .share-notice > b, .priority > summary'
export function attachHelp(root = document.body) {
  const panel = document.createElement('div')
  panel.className = 'pcp-explanation'
  panel.id = 'pcp-explanation'
  panel.role = 'tooltip'
  panel.hidden = true
  let active = null,
    pinned = false
  function close() {
    if (active) {
      active.setAttribute('aria-expanded', 'false')
      active.removeAttribute('aria-describedby')
    }
    active = null
    pinned = false
    panel.hidden = true
  }
  function show(button, text, fixed = false) {
    if (pinned && !fixed) return
    close()
    active = button
    pinned = fixed
    ;(button.closest('dialog') || document.body).append(panel)
    panel.textContent = text
    panel.hidden = false
    button.setAttribute('aria-describedby', panel.id)
    button.setAttribute('aria-expanded', 'true')
    const r = button.getBoundingClientRect()
    const left = Math.max(10, Math.min(innerWidth - panel.offsetWidth - 10, r.left - 16))
    const y = r.bottom + 8
    panel.style.left = left + 'px'
    panel.style.top =
      (y + panel.offsetHeight <= innerHeight - 8 ? y : Math.max(8, r.top - panel.offsetHeight - 8)) + 'px'
  }
  function add(el) {
    if (
      el.querySelector(':scope > .hint,:scope > .hint-title') ||
      el.closest('#preview,#snapshot,#file-list,.endpoint-fields,.page-sample,button,a')
    )
      return
    const node = [...el.childNodes].find((n) => n.nodeType === 3 && n.textContent.trim())
    if (!node) return
    const title = node.textContent.trim()
    const text = Object.hasOwn(hints, title.toLowerCase()) ? hints[title.toLowerCase()] : null
    if (!text) return
    const button = document.createElement('span')
    button.className = 'hint'
    button.tabIndex = 0
    button.setAttribute('role', 'button')
    button.setAttribute('aria-label', 'Explain ' + title)
    button.setAttribute('aria-expanded', 'false')
    const wrap = document.createElement('span')
    wrap.className = 'hint-title'
    node.replaceWith(wrap)
    wrap.append(node, button)
    button.addEventListener('mouseenter', () => show(button, text))
    button.addEventListener('mouseleave', () => {
      if (!pinned && active === button) close()
    })
    button.onfocus = () => show(button, text)
    button.onblur = () => {
      if (active === button) close()
    }
    button.onclick = (e) => {
      e.stopPropagation()
      e.preventDefault()
      if (active === button && pinned) close()
      else show(button, text, true)
    }
    button.onkeydown = (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault()
        button.click()
      }
    }
  }
  root.querySelectorAll(selector).forEach(add)
  new MutationObserver((records) => {
    if (active && !active.isConnected) close()
    for (const record of records)
      for (const child of record.addedNodes) {
        if (child.nodeType !== 1 || child === panel || child.classList.contains('hint-title')) continue
        if (child.matches(selector)) add(child)
        child.querySelectorAll(selector).forEach(add)
      }
  }).observe(root, { childList: true, subtree: true })
  document.addEventListener(
    'pointerdown',
    (e) => {
      if (!e.target.closest('.hint,.pcp-explanation')) close()
    },
    true,
  )
  document.addEventListener(
    'keydown',
    (e) => {
      if (e.key === 'Escape' && active) {
        close()
        e.stopPropagation()
        e.preventDefault()
      }
    },
    true,
  )
  window.addEventListener('resize', close)
  document.addEventListener(
    'scroll',
    (e) => {
      if (e.target !== panel) close()
    },
    true,
  )
}
