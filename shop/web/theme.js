// Runs synchronously in <head> so the page paints in the right theme.
(() => {
  const root = document.documentElement
  const saved = localStorage.getItem('ckks-theme')
  root.dataset.theme = saved === 'light' || saved === 'dark'
    ? saved
    : (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) root.classList.add('motion')

  addEventListener('DOMContentLoaded', () => {
    const button = document.getElementById('theme-toggle')
    if (!button) return
    const sync = () => {
      const dark = root.dataset.theme === 'dark'
      button.setAttribute('aria-pressed', String(dark))
      button.title = dark ? 'Switch to light theme' : 'Switch to dark theme'
    }
    sync()
    button.addEventListener('click', () => {
      root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark'
      localStorage.setItem('ckks-theme', root.dataset.theme)
      sync()
    })
  })
})()
