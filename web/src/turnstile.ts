// Cloudflare Turnstile (https://developers.cloudflare.com/turnstile/), the demo's bot check. Cloudflare requires the
// script to come from this exact URL, so it can't be bundled; it loads only for visitors who get the check.
declare const turnstile: {
  render: (el: HTMLElement, options: Record<string, unknown>) => string
  remove: (widgetId: string) => void
}

let loading: Promise<void> | null = null

function loadTurnstile(): Promise<void> {
  loading ??= new Promise((resolve, reject) => {
    const s = document.createElement('script')
    s.src = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'
    s.onload = () => resolve()
    s.onerror = () => reject(new Error('could not load the bot check'))
    document.head.appendChild(s)
  })
  return loading
}

/** Shows the check in `el`. `onToken` gets the token for the server to confirm. Returns a function that removes it. */
export async function showTurnstile(
  el: HTMLElement,
  siteKey: string,
  onToken: (token: string) => void,
  onError: () => void,
): Promise<() => void> {
  await loadTurnstile()
  const id = turnstile.render(el, { sitekey: siteKey, theme: 'light', callback: onToken, 'error-callback': onError })
  return () => turnstile.remove(id)
}
