// Draws the portrait as Base64 characters on the server side of the split.
const ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
const figure = document.querySelector('.split')
const image = figure.querySelector('img')
const canvas = figure.querySelector('canvas')
const range = figure.querySelector('input[type="range"]')
const still = matchMedia('(prefers-reduced-motion: reduce)')

let context, cells = [], columns = 0, cellWidth = 0, cellHeight = 0, visible = true, timer

const randomChar = () => ALPHABET[(Math.random() * ALPHABET.length) | 0]

range.addEventListener('input', () => figure.style.setProperty('--seam', `${range.value}%`))

function build() {
  const { width, height } = figure.getBoundingClientRect()
  if (!width) return
  const ratio = Math.min(devicePixelRatio || 1, 2)
  canvas.width = Math.round(width * ratio)
  canvas.height = Math.round(height * ratio)
  context = canvas.getContext('2d')
  context.setTransform(ratio, 0, 0, ratio, 0, 0)

  cellHeight = width < 380 ? 7 : 8.5
  cellWidth = cellHeight * 0.62
  columns = Math.ceil(width / cellWidth)
  const rows = Math.ceil(height / cellHeight)

  // Sample the image with the same cover crop the <img> uses (object-position 50% 30%).
  const sample = document.createElement('canvas')
  sample.width = columns
  sample.height = rows
  const pen = sample.getContext('2d', { willReadFrequently: true })
  const imageRatio = image.naturalWidth / image.naturalHeight
  const frameRatio = width / height
  let sw, sh, sx, sy
  if (imageRatio > frameRatio) {
    sh = image.naturalHeight; sw = sh * frameRatio; sx = (image.naturalWidth - sw) / 2; sy = 0
  } else {
    sw = image.naturalWidth; sh = sw / frameRatio; sx = 0; sy = (image.naturalHeight - sh) * 0.3
  }
  pen.drawImage(image, sx, sy, sw, sh, 0, 0, columns, rows)
  const pixels = pen.getImageData(0, 0, columns, rows).data

  // Stretch brightness between the 4th and 98th percentile so the face keeps its shape.
  const lights = []
  for (let i = 0; i < columns * rows; i++) lights.push((0.299 * pixels[i * 4] + 0.587 * pixels[i * 4 + 1] + 0.114 * pixels[i * 4 + 2]) / 255)
  const sorted = [...lights].sort((a, b) => a - b)
  const low = sorted[Math.floor(sorted.length * 0.04)], high = sorted[Math.floor(sorted.length * 0.98)]
  cells = lights.map((light, i) => ({
    light: Math.min(1, Math.max(0, (light - low) / (high - low || 1))),
    rgb: [pixels[i * 4], pixels[i * 4 + 1], pixels[i * 4 + 2]],
    char: randomChar(),
  }))
  context.font = `500 ${cellHeight}px "DM Mono", monospace`
  context.textBaseline = 'alphabetic'
  context.fillStyle = '#08080a'
  context.fillRect(0, 0, width, height)
  cells.forEach((_, i) => drawCell(i))
}

function drawCell(i) {
  const x = (i % columns) * cellWidth
  const y = Math.floor(i / columns) * cellHeight
  const { light, rgb, char } = cells[i]
  const t = Math.pow(light, 1.7)
  // The pixel's own colour, pulled a third of the way toward cipher cyan.
  const [r, g, b] = [rgb[0] * .66 + 110 * .34, rgb[1] * .66 + 225 * .34, rgb[2] * .66 + 245 * .34].map(Math.round)
  context.fillStyle = '#08080a'
  context.fillRect(x, y, cellWidth + .5, cellHeight + .5)
  context.fillStyle = `rgba(${r}, ${g}, ${b}, ${0.08 + 0.92 * t})`
  context.fillText(char, x, y + cellHeight * 0.82)
}

function shimmer() {
  if (!visible || document.hidden || !cells.length) return
  for (let n = 0; n < 40; n++) {
    const i = (Math.random() * cells.length) | 0
    cells[i].char = randomChar()
    drawCell(i)
  }
}

function start() {
  clearInterval(timer)
  if (!still.matches) timer = setInterval(shimmer, 110)
}

new IntersectionObserver(([entry]) => { visible = entry.isIntersecting }).observe(figure)
let resizeFrame
new ResizeObserver(() => {
  cancelAnimationFrame(resizeFrame)
  resizeFrame = requestAnimationFrame(build)
}).observe(figure)
still.addEventListener('change', start)

await Promise.all([image.decode().catch(() => {}), document.fonts.load('500 10px "DM Mono"')])
build()
start()

// Once, on arrival: sweep the seam to show it can be dragged. Stops if the visitor grabs it.
if (!still.matches) {
  let touched = false
  range.addEventListener('pointerdown', () => { touched = true }, { once: true })
  range.addEventListener('keydown', () => { touched = true }, { once: true })
  const keys = [[0, 50], [700, 26], [1500, 70], [2200, 50]]
  const begin = performance.now() + 900
  const ease = (t) => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2
  const sweep = (now) => {
    if (touched) return
    const t = now - begin
    if (t < 0) return requestAnimationFrame(sweep)
    const k = keys.findIndex(([time]) => time > t)
    if (k === -1) { range.value = 50; figure.style.setProperty('--seam', '50%'); return }
    const [t0, v0] = keys[k - 1], [t1, v1] = keys[k]
    const value = v0 + (v1 - v0) * ease((t - t0) / (t1 - t0))
    range.value = value
    figure.style.setProperty('--seam', `${value}%`)
    requestAnimationFrame(sweep)
  }
  requestAnimationFrame(sweep)
}
