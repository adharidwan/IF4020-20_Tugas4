const el = (id) => document.getElementById(id)
const money = new Intl.NumberFormat('id-ID', { style: 'currency', currency: 'IDR', maximumFractionDigits: 2 })
const account = el('user-id')
const products = new Map()
const discounts = new Map()
let pending = false

function userId() {
  if (!/^[a-zA-Z0-9_-]{1,64}$/.test(account.value)) throw new Error('Masukkan ID pengguna yang valid.')
  return account.value
}

function status(message, isError = false) {
  el('status').textContent = message
  el('status').classList.toggle('error', isError)
}

async function api(path, options = {}) {
  const response = await fetch(path, options)
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(body?.detail || `Permintaan gagal (HTTP ${response.status}).`)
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
  el(id).addEventListener(eventName, async (event) => {
    event.preventDefault()
    if (pending) return
    pending = true
    account.disabled = true
    el('profile').disabled = true
    const button = event.submitter || (event.currentTarget.tagName === 'BUTTON' && event.currentTarget)
    if (button) button.disabled = true
    status('Memproses…')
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

function displayBalance(balance) {
  el('balance').textContent = money.format(balance.value)
  el('balance-cipher').textContent = balance.ciphertext_preview
  el('negative').hidden = balance.value >= 0
}

function clearAccountDisplay() {
  el('balance').textContent = '—'
  el('balance-cipher').textContent = '—'
  el('negative').hidden = true
  el('purchase-result').hidden = true
  el('history-table').hidden = true
  el('history-rows').replaceChildren()
  el('history-empty').textContent = 'Pilih akun untuk memuat riwayat pembelian.'
  el('history-empty').hidden = false
}

function displayHistory(transactions) {
  const rows = transactions.map((entry) => {
    const row = document.createElement('tr')
    const values = [
      entry.transaction_id, products.get(entry.product_id)?.name || `Produk ${entry.product_id}`,
      entry.quantity, discounts.get(entry.discount_id)?.name || `Diskon ${entry.discount_id}`,
      money.format(entry.total.value),
    ]
    for (const value of values) row.insertCell().textContent = value
    const encrypted = row.insertCell()
    for (const [label, value] of [['Metadata', entry.metadata_preview], ['Tagihan', entry.total.ciphertext_preview]]) {
      const code = document.createElement('code')
      code.textContent = `${label} ${value}`
      encrypted.append(code)
    }
    return row
  })
  el('history-rows').replaceChildren(...rows)
  el('history-table').hidden = rows.length === 0
  el('history-empty').textContent = 'Belum ada transaksi.'
  el('history-empty').hidden = rows.length !== 0
}

account.value = localStorage.getItem('ckks-user-id') || ''
account.addEventListener('input', () => {
  localStorage.setItem('ckks-user-id', account.value)
  clearAccountDisplay()
})

action('activation', 'submit', async () => {
  const result = await json('/local/activate', { user_id: userId(), profile: el('profile').value })
  displayBalance(result.balance)
  status(`Akun ${result.user_id} aktif.`)
})

action('check-balance', 'click', async () => {
  const result = await json(`/local/balance?user_id=${encodeURIComponent(userId())}`)
  displayBalance(result.balance)
  status('Saldo berhasil dimuat.')
})

action('topup', 'submit', async () => {
  const result = await json('/local/topup', { user_id: userId(), amount: el('amount').valueAsNumber })
  displayBalance(result.balance)
  el('amount').value = ''
  status('Topup berhasil.')
})

action('purchase', 'submit', async () => {
  const result = await json('/local/transact', {
    user_id: userId(), product_id: Number(el('product').value), discount_id: Number(el('discount').value),
    quantity: el('quantity').valueAsNumber,
  })
  displayBalance(result.balance)
  el('total').textContent = money.format(result.total.value)
  el('total-cipher').textContent = result.total.ciphertext_preview
  el('purchase-result').hidden = false
  status(`Transaksi #${result.transaction_id} tersimpan.`)
})

action('get-history', 'click', async () => {
  const result = await json(`/local/transactions?user_id=${encodeURIComponent(userId())}`)
  displayHistory(result.transactions)
  status('Riwayat berhasil dimuat.')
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
  status('Berkas kunci diekspor.')
})

el('import-keys').addEventListener('click', () => el('keys-file').click())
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
  status(`Kunci ${result.user_id} berhasil diimpor.`)
})

try {
  const catalog = await json('/local/catalog')
  for (const product of catalog.products) {
    products.set(product.id, product)
    el('product').add(new Option(`${product.name} · ${money.format(product.price)}`, product.id))
  }
  for (const discount of catalog.discounts) {
    discounts.set(discount.id, discount)
    el('discount').add(new Option(discount.name, discount.id))
  }
} catch (error) {
  status(error.message, true)
}
