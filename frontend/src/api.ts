interface NativeBridge {
  get_session: () => Promise<{ token: string }>
  download: (path: string, name: string) => Promise<{ saved?: boolean; cancelled?: boolean; error?: string }>
}

declare global {
  interface Window { pywebview?: { api: NativeBridge } }
}

let desktopSession: Promise<void> | undefined

async function prepareDesktop() {
  if (!navigator.userAgent.includes('YantaiDesktop/')) return
  if (!desktopSession) desktopSession = (async () => {
    if (!window.pywebview?.api?.get_session) await new Promise<void>((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('桌面连接超时，请关闭并重新启动应用')), 20000)
      window.addEventListener('pywebviewready', () => { clearTimeout(timer); resolve() }, { once: true })
    })
    const session = await window.pywebview!.api.get_session()
    const response = await fetch('/api/login', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: session.token }) })
    if (!response.ok) throw new Error('桌面会话初始化失败，请重新启动应用')
  })().catch(error => { desktopSession = undefined; throw error })
  await desktopSession
}

export async function api<Result>(path: string, options: RequestInit = {}): Promise<Result> {
  await prepareDesktop()
  const headers = new Headers(options.headers)
  if (options.body && !(options.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  let response: Response
  try {
    response = await fetch(`/api${path}`, { ...options, headers, credentials: 'same-origin' })
  } catch {
    throw new Error('连接服务失败，请确认后端正在运行')
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    if (response.status === 401) window.dispatchEvent(new Event('auth-required'))
    throw new Error(typeof body.detail === 'string' ? body.detail : response.status === 422 ? '输入格式不正确，请检查必填项和数值范围' : `请求失败（${response.status}）`)
  }
  return response.json() as Promise<Result>
}

export async function download(path: string, name: string) {
  await prepareDesktop()
  if (navigator.userAgent.includes('YantaiDesktop/') && window.pywebview?.api) {
    const result = await window.pywebview.api.download(path, name)
    if (result.error) throw new Error(result.error)
    return !result.cancelled
  }
  const response = await fetch(`/api${path}`, { credentials: 'same-origin' })
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    throw new Error(body.detail || '导出失败，请稍后重试')
  }
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = name
  anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
  return true
}
