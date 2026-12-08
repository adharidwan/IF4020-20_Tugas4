// Aemeath's signature: every few seconds one piece of art or a headline glitches
// for a moment. Torn slices, a cyan/pink channel split, a few pixel blocks.
(() => {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return

  const ART = [
    { box: '.split', image: '.split img', position: '50% 30%', before: 'canvas' },
    { box: '.keyvisual', image: '.keyvisual img', position: '50% 62%' },
    { box: '.receipt-art', image: '.receipt-art img', position: '52% 34%' },
    { box: '.site-footer', url: '/assets/aemeath-stage.webp', position: '50% 24%', before: '.container' },
  ]
  const BLOCK_STYLES = ['cyan', 'pink', 'lilac', 'paper', 'lines', 'lines-pink']
  const targets = []
  const visible = new Set()
  const observer = new IntersectionObserver((entries) => {
    for (const entry of entries) entry.isIntersecting ? visible.add(entry.target) : visible.delete(entry.target)
  })

  for (const config of ART) {
    const box = document.querySelector(config.box)
    if (!box) continue
    const url = config.url || box.querySelector(config.image.split(' ').pop())?.getAttribute('src')
    if (!url) continue
    const anchor = config.before ? box.querySelector(config.before) : null
    for (const name of ['a', 'b']) {
      const layer = document.createElement('span')
      layer.className = `glitch-layer ${name}`
      layer.setAttribute('aria-hidden', 'true')
      layer.style.backgroundImage = `url("${url}")`
      layer.style.backgroundPosition = config.position
      box.insertBefore(layer, anchor)
    }
    box.classList.add('glitch-art')
    targets.push(box)
    observer.observe(box)
  }
  for (const heading of document.querySelectorAll('[data-text]')) {
    heading.classList.add('glitch-text')
    targets.push(heading)
    observer.observe(heading)
  }

  function blocks(box) {
    const { width, height } = box.getBoundingClientRect()
    const made = []
    const count = 3 + ((Math.random() * 4) | 0)
    for (let i = 0; i < count; i++) {
      const block = document.createElement('span')
      block.className = `glitch-block ${BLOCK_STYLES[(Math.random() * BLOCK_STYLES.length) | 0]}`
      block.setAttribute('aria-hidden', 'true')
      const w = 18 + Math.random() * Math.min(160, width * 0.3)
      const h = 4 + Math.random() * 26
      Object.assign(block.style, {
        left: `${Math.random() * (width - w)}px`,
        top: `${Math.random() * (height - h)}px`,
        width: `${w}px`,
        height: `${h}px`,
        animationDelay: `${(Math.random() * 160) | 0}ms`,
      })
      box.append(block)
      made.push(block)
    }
    return made
  }

  function glitch(node, duration = 460) {
    if (node.classList.contains('glitching')) return
    node.classList.add('glitching')
    const made = node.classList.contains('glitch-art') ? blocks(node) : []
    setTimeout(() => {
      node.classList.remove('glitching')
      made.forEach((block) => block.remove())
    }, duration)
  }

  function tick() {
    if (!document.hidden) {
      const onScreen = targets.filter((node) => visible.has(node))
      const pick = onScreen[(Math.random() * onScreen.length) | 0]
      if (pick) glitch(pick)
      // Now and then the faint background art joins in.
      if (Math.random() < 0.35) {
        document.documentElement.classList.add('bg-glitching')
        setTimeout(() => document.documentElement.classList.remove('bg-glitching'), 420)
      }
    }
    setTimeout(tick, 2600 + Math.random() * 3400)
  }
  setTimeout(tick, 3400)

  // Grabbing the portrait's seam makes it glitch too.
  document.querySelector('#seam-range')?.addEventListener('pointerdown', () => glitch(document.querySelector('.split'), 360))
})()
