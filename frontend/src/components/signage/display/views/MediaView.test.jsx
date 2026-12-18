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

describe('MediaView Aufteilung', () => {
  let root
  let host
  afterEach(() => {
    act(() => root.unmount())
    host.remove()
  })

  function render(view, orientation = 'landscape') {
    host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    act(() => root.render(<MediaView orientation={orientation} frame={{ scheme: 'light' }}
      view={{ kind: 'media', data: { seconds: 10, per_screen: 1, pages: [page({ orientation: 'portrait', width: 1080, height: 1920 })] }, ...view }} />))
    return host
  }

  it('Breit: immer Vollbild auf Schwarz, ohne Rahmen und Uhr', () => {
    const el = render({ layout: 'wide', layout_auto: false })
    expect(el.querySelector('[data-media-full]').className).toContain('bg-[#000]')
    expect(el.querySelector('.d-root')).toBeNull()
  })

  it('Normal: immer im Rahmen mit Uhr, auch wenn die Seite zum Bildschirm passt', () => {
    const el = render({ layout: 'normal', layout_auto: false }, 'portrait')
    expect(el.querySelector('[data-media-full]')).toBeNull()
    expect(el.querySelector('.d-root')).not.toBeNull()
  })

  it('Automatisch: Vollbild nur bei passender Ausrichtung', () => {
    expect(render({ layout: 'normal', layout_auto: true }, 'portrait').querySelector('[data-media-full]')).not.toBeNull()
    act(() => root.unmount())
    host.remove()
    expect(render({ layout: 'normal', layout_auto: true }).querySelector('[data-media-full]')).toBeNull()
  })
})
