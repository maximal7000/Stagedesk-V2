import { describe, it, expect, afterEach } from 'vitest'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import MediaView from './MediaView'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

const page = (extra = {}) => ({ url: '/media/monitor/pages/p.webp', width: 1920, height: 1080, orientation: 'landscape', ...extra })

describe('MediaView mit Video und Animation', () => {
  let root
  let host
  afterEach(() => {
    act(() => root.unmount())
    host.remove()
  })

  function render(pages) {
    host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    act(() => root.render(<MediaView view={{ kind: 'media', layout: 'normal', data: { seconds: 10, per_screen: 1, pages } }} />))
    return host
  }

  it('spielt ein Video stumm in Schleife, das Seitenbild ist das Vorschaubild', () => {
    const el = render([page({ motion: '/media/monitor/video/santa.mp4', motion_type: 'video' })])
    const video = el.querySelector('video[data-media-video]')
    expect(video.getAttribute('src')).toBe('/media/monitor/video/santa.mp4')
    expect(video.getAttribute('poster')).toBe('/media/monitor/pages/p.webp')
    expect(video.muted && video.loop && video.autoplay).toBe(true)
    expect(el.querySelector('img')).toBeNull()
  })

  it('zeigt ein animiertes Bild als Datei selbst, ein Standbild als Seitenbild', () => {
    expect(render([page({ motion: '/media/monitor/bild/tanz.gif', motion_type: 'image' })])
      .querySelector('img').getAttribute('src')).toBe('/media/monitor/bild/tanz.gif')
    act(() => root.unmount())
    host.remove()
    expect(render([page()]).querySelector('img').getAttribute('src')).toBe('/media/monitor/pages/p.webp')
  })
})
