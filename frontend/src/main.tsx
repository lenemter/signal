import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './styles/index.css'
import App from './App.tsx'
import { SPOTIFY_CALLBACK_PATH, SPOTIFY_CHANNEL } from './shared/music/spotifyAuth.ts'

if (window.location.pathname === SPOTIFY_CALLBACK_PATH) {
  const params = new URLSearchParams(window.location.search)
  const payload = {
    type: SPOTIFY_CHANNEL,
    code: params.get('code'),
    error: params.get('error'),
    state: params.get('state'),
  }
  if (window.opener && !window.opener.closed) {
    window.opener.postMessage(payload, window.location.origin)
  }
  try {
    const channel = new BroadcastChannel(SPOTIFY_CHANNEL)
    channel.postMessage(payload)
    channel.close()
  } catch {
    // BroadcastChannel may be unavailable in restricted contexts
  }
  window.close()
  createRoot(document.getElementById('root')!).render(
    <div style={{ padding: '24px', fontFamily: 'sans-serif', color: '#fff' }}>
      {payload.error
        ? `Ошибка авторизации Spotify: ${payload.error}`
        : 'Авторизация завершена. Это окно можно закрыть.'}
    </div>,
  )
} else {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
}
