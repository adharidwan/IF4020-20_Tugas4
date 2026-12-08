// Scroll reveals and light parallax. Off under reduced motion (theme.js
// only adds the .motion class when motion is allowed).
const root = document.documentElement
if (root.classList.contains('motion')) {
  const targets = document.querySelectorAll([
    '.hero-copy > *', '.hero-visual', '.keyvisual', '.how h2', '.steps li', '.menu-head', '.tile', '.codes',
    '.shop-title', '.block', '.receipt', '.history', '.footer-word', '.footer-row',
  ].join(','))

  // Siblings in the same row come in one after another.
  targets.forEach((node) => {
    const siblings = [...node.parentElement.children].filter((child) => child.matches?.('.steps li, .tile, .hero-copy > *, .block'))
    const index = siblings.indexOf(node)
    if (index > 0) node.style.setProperty('--delay', `${index * 90}ms`)
    node.classList.add('reveal')
  })

  const observer = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue
      entry.target.classList.add('in')
      observer.unobserve(entry.target)
    }
  }, { rootMargin: '0px 0px -8% 0px' })
  targets.forEach((node) => observer.observe(node))

  // Parallax: the background art drifts slowly, the key visual pans inside its frame.
  const keyvisual = document.querySelector('.keyvisual')
  let frame
  const update = () => {
    frame = null
    root.style.setProperty('--scroll', String(scrollY))
    // Anything a fast jump skipped past still gets shown.
    for (const node of document.querySelectorAll('.reveal:not(.in)')) {
      if (node.getBoundingClientRect().top < innerHeight) node.classList.add('in')
    }
    if (keyvisual) {
      const box = keyvisual.getBoundingClientRect()
      const progress = (box.top + box.height / 2 - innerHeight / 2) / innerHeight
      keyvisual.style.setProperty('--pan', `${(progress * -6).toFixed(2)}%`)
    }
  }
  addEventListener('scroll', () => { frame ??= requestAnimationFrame(update) }, { passive: true })
  update()
}
