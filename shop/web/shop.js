const el = (id) => document.getElementById(id)
const money = new Intl.NumberFormat('id-ID', { style: 'currency', currency: 'IDR', maximumFractionDigits: 2 })
const account = el('user-id')
const products = new Map()
const discounts = new Map()
const still = matchMedia('(prefers-reduced-motion: reduce)')
const preview = document.body.hasAttribute('data-preview')
let pending = false

// The store API answers in Indonesian (its docs and report are Indonesian); the UI speaks English.
const ERRORS = {
  'Akun belum diaktifkan.': 'This account has not been activated yet.',
  'Produk atau kode diskon tidak dikenal.': 'Unknown product or discount code.',
  'ID akun telah diaktifkan.': 'This user ID is already active.',
  'Struktur atau tipe data permintaan tidak valid.': 'The request was malformed.',
  'Server toko tidak dapat dihubungi.': 'Cannot reach the store server.',
  'Server toko gagal memproses permintaan.': 'The store server could not process the request.',
  'Respons server toko tidak valid.': 'The store server sent an invalid response.',
  'Permintaan ditolak.': 'Request refused.',
  'Kunci lokal belum tersedia. Aktifkan akun atau impor kunci.': 'No local keys for this account. Activate it or import its keys.',
  'Profil CKKS tidak dikenal.': 'Unknown CKKS profile.',
  'Profil yang dipilih berbeda dari kunci lokal akun ini.': 'The selected profile does not match this account’s keys.',
  'Kunci lokal untuk akun ini tidak ditemukan.': 'No local keys found for this account.',
  'Kunci yang diimpor tidak membentuk satu pasangan yang cocok.': 'The imported keys do not form a matching pair.',
  'Format berkas kunci lokal tidak valid.': 'That key file is not valid.',
  'Nilai hasil dekripsi berada di luar rentang.': 'The decrypted value is out of range.',
}
const DRINKS = ['kopi', 'cokelat', 'teh']
const DISCOUNT_NAMES = { 'Tanpa diskon': 'No discount' }

function translate(detail) {
  if (typeof detail !== 'string') return null
  if (ERRORS[detail]) return ERRORS[detail]
  if (detail.startsWith('Artefak CKKS')) return 'The server returned an invalid CKKS ciphertext.'
  return detail
}

function userId() {
  if (!/^[a-zA-Z0-9_-]{1,64}$/.test(account.value)) throw new Error('Enter a valid user ID: letters, numbers, - or _.')
  return account.value
}

let statusTimer
function status(message, isError = false) {
  clearTimeout(statusTimer)
  el('status').textContent = message
  el('status').classList.toggle('error', isError)
  // Success messages fade after a moment; errors stay until the next action.
  if (!isError && message !== 'Working…') statusTimer = setTimeout(() => { el('status').textContent = '' }, 4000)
}

async function api(path, options = {}) {
  const response = await fetch(path, options)
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(translate(body?.detail) || `Request failed (HTTP ${response.status}).`)
  }
  return response
}

async function json(path, body) {
  const options = body === undefined ? {} : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  }
  return (await api(path, options)).json()
}

function action(id, eventName, operation) {
  if (preview && eventName !== 'submit') return
  el(id).addEventListener(eventName, async (event) => {
    event.preventDefault()
    if (preview || pending) return
    pending = true
    account.disabled = true
    el('profile').disabled = true
    const button = event.submitter || (event.currentTarget.tagName === 'BUTTON' && event.currentTarget)
    if (button) button.disabled = true
    status('Working…')
    try {
      await operation()
    } catch (error) {
      status(error.message, true)
    } finally {
      pending = false
      account.disabled = false
      el('profile').disabled = false
      if (button) button.disabled = false
    }
  })
}

// The real text is set at once (for screen readers and tests); an overlay
// runs through Base64 characters and settles on it, left to right.
const BASE64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
function reveal(node, text) {
  node.textContent = text
  cancelAnimationFrame(node.scrambleFrame)
  if (still.matches) return node.classList.remove('scrambling')
  const start = performance.now()
  const duration = 520
  node.classList.add('scrambling')
  const frame = (now) => {
    const progress = (now - start) / duration
    if (progress >= 1) {
      node.classList.remove('scrambling')
      node.removeAttribute('data-scramble')
      return
    }
    const settled = Math.floor(progress * text.length)
    node.dataset.scramble = [...text].map((char, i) =>
      i < settled || !/[0-9A-Za-z]/.test(char) ? char : BASE64[(Math.random() * 64) | 0]
    ).join('')
    node.scrambleFrame = requestAnimationFrame(frame)
  }
  node.scrambleFrame = requestAnimationFrame(frame)
}

function selectedProduct() {
  const checked = el('product').querySelector('input[name="product"]:checked')
  if (!checked) throw new Error('Pick a drink first.')
  return Number(checked.value)
}

const discountName = (discount) => DISCOUNT_NAMES[discount.name] || discount.name

function updateEstimate() {
  const checked = el('product').querySelector('input[name="product"]:checked')
  const product = checked && products.get(Number(checked.value))
  const discount = discounts.get(Number(el('discount').value))
  const quantity = el('quantity').valueAsNumber
  if (!product || !discount || !Number.isFinite(quantity)) {
    el('line-item').textContent = '—'
    el('line-subtotal').textContent = ''
    el('line-saving').textContent = ''
    el('estimate').textContent = '—'
    return
  }
  // Same formula the server evaluates on ciphertext; shown here only as a plaintext preview.
  const subtotal = product.price * quantity
  const total = subtotal * (1 - discount.rate) - discount.deduction
  el('line-item').textContent = `${product.name} × ${quantity}`
  el('line-subtotal').textContent = money.format(subtotal)
  el('line-discount').textContent = discountName(discount)
  el('line-saving').textContent = subtotal === total ? '' : `−${money.format(subtotal - total)}`
  if (el('estimate').textContent !== money.format(total)) reveal(el('estimate'), money.format(total))
}

function productOption(product, index) {
  const option = document.createElement('label')
  option.className = 'product-option'
  const input = document.createElement('input')
  Object.assign(input, { type: 'radio', name: 'product', value: product.id, required: true, checked: index === 0 })
  const card = document.createElement('span')
  card.className = 'card'
  const drink = DRINKS[index % DRINKS.length]
  const art = document.createElement('span')
  art.className = `art tone-${drink}`
  art.innerHTML = `<svg aria-hidden="true"><use href="${new URL(`./drinks.svg#${drink}`, import.meta.url)}"/></svg>`
  card.append(art)
  for (const [className, text] of [['name', product.name], ['price', money.format(product.price)]]) {
    const part = document.createElement('span')
    part.className = className
    part.textContent = text
    card.append(part)
  }
  option.append(input, card)
  return option
}

function displayBalance(balance) {
  reveal(el('balance'), money.format(balance.value))
  el('balance-cipher').textContent = balance.ciphertext_preview
  el('negative').hidden = !balance.is_negative
}

function clearAccountDisplay() {
  el('balance').textContent = '—'
  el('balance-cipher').textContent = '—'
  el('total-cipher').textContent = '—'
  el('negative').hidden = true
  el('purchase-result').hidden = true
  el('history-table').hidden = true
  el('history-rows').replaceChildren()
  el('history-empty').textContent = 'Activate an account to see its purchases.'
  el('history-empty').hidden = false
}

function displayHistory(transactions) {
  const rows = transactions.map((entry) => {
    const row = document.createElement('tr')
    const discount = discounts.get(entry.discount_id)
    const values = [
      ['#', entry.transaction_id],
      ['Item', products.get(entry.product_id)?.name || `Product ${entry.product_id}`],
      ['Qty', entry.quantity],
      ['Discount', discount ? discountName(discount) : `Discount ${entry.discount_id}`],
      ['Total', money.format(entry.total.value)],
    ]
    for (const [label, value] of values) {
      const cell = row.insertCell()
      cell.dataset.label = label
      cell.textContent = value
    }
    const encrypted = row.insertCell()
    for (const [label, value] of [['Order', entry.metadata_preview], ['Bill', entry.total.ciphertext_preview]]) {
      const code = document.createElement('code')
      const name = document.createElement('span')
      name.textContent = label
      code.append(name, value)
      encrypted.append(code)
    }
    return row
  })
  el('history-rows').replaceChildren(...rows)
  el('history-table').hidden = rows.length === 0
  el('history-empty').textContent = 'No purchases yet.'
  el('history-empty').hidden = rows.length !== 0
}

if (preview) {
  for (const control of document.querySelectorAll('#activation input, #activation select, #topup input, .shop button')) {
    control.disabled = true
  }
  el('history-empty').textContent = 'Purchase history is available when you run the local client.'
} else {
  account.value = localStorage.getItem('ckks-user-id') || ''
  account.addEventListener('input', () => {
    localStorage.setItem('ckks-user-id', account.value)
    clearAccountDisplay()
  })
}

action('activation', 'submit', async () => {
  const result = await json('/local/activate', { user_id: userId(), profile: el('profile').value })
  displayBalance(result.balance)
  status(`Account ${result.user_id} is active.`)
})

action('check-balance', 'click', async () => {
  const result = await json(`/local/balance?user_id=${encodeURIComponent(userId())}`)
  displayBalance(result.balance)
  status('Balance decrypted.')
})

action('topup', 'submit', async () => {
  const result = await json('/local/topup', { user_id: userId(), amount: el('amount').valueAsNumber })
  displayBalance(result.balance)
  el('amount').value = ''
  status('Balance topped up.')
})

action('purchase', 'submit', async () => {
  const result = await json('/local/transact', {
    user_id: userId(), product_id: selectedProduct(), discount_id: Number(el('discount').value),
    quantity: el('quantity').valueAsNumber,
  })
  displayBalance(result.balance)
  el('purchase-result').hidden = false
  reveal(el('total'), money.format(result.total.value))
  el('total-cipher').textContent = result.total.ciphertext_preview
  status(`Purchase #${result.transaction_id} saved.`)
})

action('get-history', 'click', async () => {
  const result = await json(`/local/transactions?user_id=${encodeURIComponent(userId())}`)
  displayHistory(result.transactions)
  status('History loaded.')
})

action('export-keys', 'click', async () => {
  const id = userId()
  const response = await api(`/local/keys/${encodeURIComponent(id)}`)
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `account-${id}.ckks.json`
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
  status('Key file exported.')
})

el('product').addEventListener('change', updateEstimate)
el('discount').addEventListener('change', updateEstimate)
el('quantity').addEventListener('input', updateEstimate)

if (!preview) el('import-keys').addEventListener('click', () => el('keys-file').click())
action('keys-file', 'change', async () => {
  const [file] = el('keys-file').files
  el('keys-file').value = ''
  if (!file) return
  const response = await api('/local/keys/import', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: await file.text(),
  })
  const result = await response.json()
  account.value = result.user_id
  localStorage.setItem('ckks-user-id', account.value)
  clearAccountDisplay()
  status(`Keys for ${result.user_id} imported.`)
})

try {
  const catalog = await json(preview ? './catalog.json' : '/local/catalog')
  catalog.products.forEach((product, index) => {
    products.set(product.id, product)
    el('product').append(productOption(product, index))
  })
  for (const discount of catalog.discounts) {
    discounts.set(discount.id, discount)
    el('discount').add(new Option(discountName(discount), discount.id))
  }
  updateEstimate()
} catch (error) {
  status(error.message, true)
}
