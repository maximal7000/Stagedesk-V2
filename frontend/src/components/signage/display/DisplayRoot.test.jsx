import { describe, it, expect, afterEach } from 'vitest'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import DisplayRoot from './DisplayRoot'

globalThis.IS_REACT_ACT_ENVIRONMENT = true

const screen = { slug: 'glocke', name: 'Glocke', orientation: 'landscape', scale: 'auto', power: true }
const view = { id: 1, kind: 'info', layout: 'normal', page_seconds: 15, show_weather: false, weather: null, qr: null,
  data: { announcements: [], events: [], countdown: null } }
const emergency = { kind: 'emergency', text: 'Bitte das Gebäude verlassen', note: 'Sammelplatz Schulhof',
  since: '2026-10-19T08:38:00+00:00' }
const onAir = { kind: 'on_air', display: 'fullscreen', side: 'right', text: 'ON AIR', animation: 'still',
  show_clock: true, since: '2026-10-19T08:30:00+00:00' }

let root
let host
function render(props) {
  host = document.createElement('div')
  root = createRoot(host)
  act(() => { root.render(<DisplayRoot {...props} />) })
  return host
}
const stateOf = (el) => el.querySelector('[data-display-state]')?.getAttribute('data-display-state')

afterEach(() => {
  act(() => root.unmount())
})

describe('DisplayRoot', () => {
  const lastOkAt = new Date('2026-10-19T08:40:00+00:00').getTime()

  it('zeigt bei verlorener Verbindung den zwischengespeicherten Notfall statt "Verbindung verloren"', () => {
    const el = render({ payload: { screen, view, mode: emergency }, state: 'lost', lastOkAt, nextRetryAt: null })
    expect(stateOf(el)).toBe('mode')
    expect(el.querySelector('[data-mode-kind="emergency"]')).not.toBeNull()
    expect(el.textContent).toContain('Bitte das Gebäude verlassen')
    expect(el.textContent).toContain('Stand')
  })

  it('der Notfall gilt auch, wenn der Bildschirm laut Zwischenspeicher aus ist', () => {
    const el = render({ payload: { screen: { ...screen, power: false }, view, mode: emergency }, state: 'lost', lastOkAt })
    expect(el.querySelector('[data-mode-kind="emergency"]')).not.toBeNull()
  })

  it('andere Sondermodi und Ansichten zeigen bei verlorener Verbindung weiter "Verbindung verloren"', () => {
    expect(stateOf(render({ payload: { screen, view, mode: onAir }, state: 'lost', lastOkAt }))).toBe('lost')
    act(() => root.unmount())
    expect(stateOf(render({ payload: { screen, view, mode: null }, state: 'lost', lastOkAt }))).toBe('lost')
  })

  it('Sondermodi im Vollbild zeigen bei veralteten Daten "Stand HH:MM"', () => {
    const el = render({ payload: { screen, view, mode: onAir }, state: 'stale', lastOkAt })
    expect(el.querySelector('[data-mode-kind="on_air"]')).not.toBeNull()
    expect(el.textContent).toContain('Stand')
  })

  it('Abfahrten: Wetter im Footer-Kasten, die Uhr wiederholt es nicht', () => {
    const departures = {
      id: 2, kind: 'departures', layout: 'wide', page_seconds: 15, show_weather: true,
      weather: { temperature: 12, description: 'Regen' }, qr: null,
      data: { stations: [], disruptions: [], columns: 4, time_format: 'minutes', show_disruptions: true, strip_city: true,
        status: { fetched_at: null, sources: {} } },
    }
    const el = render({ payload: { screen, view: departures, mode: null }, state: 'ok', lastOkAt })
    expect(el.querySelector('[data-clock="box"]').textContent).not.toContain('Regen')
    expect([...el.querySelectorAll('[data-footer-part]')].map((p) => p.textContent)).toContain('12 °C Regen')
  })

  it('geteilt: zeigt eine Seite Abfahrten, steht das Wetter nur im Footer-Kasten', () => {
    const departures = { stations: [], disruptions: [], columns: 4, time_format: 'minutes', show_disruptions: true,
      strip_city: true, status: { fetched_at: null, sources: {} } }
    const split = (right) => ({
      id: 3, kind: 'split', layout: 'wide', page_seconds: 15, show_weather: true,
      weather: { temperature: 12, description: 'Regen' }, qr: null,
      data: { left: { kind: 'exam', data: null }, right, left_percent: 50 },
    })
    let el = render({ payload: { screen, view: split({ kind: 'departures', data: departures }), mode: null }, state: 'ok', lastOkAt })
    expect(el.querySelector('[data-clock="box"]').textContent).not.toContain('Regen')
    // Footer columns are measured against the full content width (clock box included), like the sides
    const grid = el.querySelector('.d-footer-row [style*="grid-template-columns"]')
    expect(grid.style.gridTemplateColumns).toBe('calc(50cqw - 0.625rem) minmax(0, 1fr)')
    expect([...el.querySelectorAll('[data-footer-part]')].map((p) => p.textContent)).toContain('12 °C Regen')
    act(() => root.unmount())

    el = render({ payload: { screen, view: split({ kind: 'exam', data: null }), mode: null }, state: 'ok', lastOkAt })
    expect(el.querySelector('[data-clock="box"]').textContent).toContain('Regen')
  })

  it('geteilt: Ankündigungen auf einer Seite', () => {
    const view = {
      id: 5, kind: 'split', layout: 'wide', page_seconds: 15, show_weather: false, weather: null, qr: null,
      data: {
        left: { kind: 'info', data: { announcements: [{ id: 1, title: 'Aula gesperrt', text: 'Generalprobe', priority: 'high', active_until: null }], events: [], countdown: null } },
        right: { kind: 'info', data: { announcements: [], events: [], countdown: null } },
        left_percent: 50,
      },
    }
    const el = render({ payload: { screen, view, mode: null }, state: 'ok', lastOkAt })
    expect(el.querySelector('[data-split-side="left"]').textContent).toContain('Aula gesperrt')
    expect(el.querySelector('[data-split-side="right"]').textContent).toBe('Keine Ankündigungen oder Termine.')
  })

  it('geteilt: Medien auf einer Seite passen in die Seite, Uhr bleibt im Rahmen', () => {
    const view = {
      id: 4, kind: 'split', layout: 'wide', page_seconds: 15, show_weather: false, weather: null, qr: null,
      data: {
        left: { kind: 'media', data: { seconds: 10, per_screen: 1, pages: [{ url: '/media/p-0.webp', width: 2160, height: 3840, orientation: 'portrait' }] } },
        right: { kind: 'media', data: { seconds: 10, per_screen: 1, pages: [] } },
        left_percent: 40,
      },
    }
    const el = render({ payload: { screen, view, mode: null }, state: 'ok', lastOkAt })
    const left = el.querySelector('[data-split-side="left"]')
    expect(left.querySelector('[data-media-pane] img').getAttribute('src')).toBe('/media/p-0.webp')
    expect(el.querySelector('[data-split-side="right"]').textContent).toBe('Keine Medien.')
    expect(el.querySelectorAll('.d-root')).toHaveLength(1)
    expect(el.querySelector('[data-clock="box"]')).not.toBeNull()
  })

  it('Klausur und On-Air geteilt ersetzen bei einer geteilten Ansicht ihre Seite, die Breite der Ansicht zählt nicht', () => {
    const view = {
      id: 5, kind: 'split', layout: 'wide', page_seconds: 15, show_weather: false, weather: null, qr: null,
      data: {
        left: { kind: 'info', data: { announcements: [{ id: 1, title: 'Aula gesperrt', text: '', priority: 'normal', active_until: null }], events: [], countdown: null } },
        right: { kind: 'media', data: { seconds: 10, per_screen: 1, pages: [] } },
        left_percent: 70,
      },
    }
    const exam = { kind: 'exam', display: 'split', side: 'right', title: 'Abitur Mathematik', text: '',
      active_from: null, active_until: null, location: null }
    let el = render({ payload: { screen, view, mode: exam }, state: 'ok', lastOkAt })
    expect(el.querySelector('[data-mode-split="right"]')).not.toBeNull()
    expect(el.textContent).toContain('Abitur Mathematik')
    expect(el.textContent).toContain('Aula gesperrt')
    expect(el.textContent).not.toContain('Keine Medien.')
    expect(el.querySelector('[data-split-side]')).toBeNull()
    act(() => root.unmount())
    el = render({ payload: { screen, view, mode: { ...onAir, display: 'split', side: 'left' } }, state: 'ok', lastOkAt })
    expect(el.querySelector('[data-mode-split="left"]')).not.toBeNull()
    expect(el.textContent).not.toContain('Aula gesperrt')
    expect(el.textContent).toContain('Keine Medien.')
  })

  const mediaPage = { url: '/media/p-0.webp', width: 1240, height: 1754, orientation: 'portrait' }
  const media = (perScreen, extra = {}) => ({ id: 6, kind: 'media', layout: 'normal', page_seconds: 15, show_weather: false, weather: null,
    qr: null, data: { seconds: 10, per_screen: perScreen, pages: [mediaPage, mediaPage] }, ...extra })

  it('Medien, Normal, mehrere Seiten: Uhr mit Datum unten in der Logo-Spalte, im Rahmen (CI-Schrift), keine Uhr-Zeile', () => {
    let el = render({ payload: { screen, view: media(2), mode: null }, state: 'ok', lastOkAt })
    expect(el.querySelectorAll('img[src="/media/p-0.webp"]')).toHaveLength(2)
    const corner = el.querySelector('.d-root [data-frame-corner] [data-clock="corner"]')
    expect(corner).not.toBeNull()
    expect(corner.querySelector('.d-clock .d-clock-sec').textContent).toMatch(/^\d{2}$/)
    expect(corner.textContent).toMatch(/Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag/i)
    expect(el.querySelector('.d-footer')).toBeNull()
    act(() => root.unmount())
    el = render({ payload: { screen, view: media(2, { clock_seconds: false }), mode: null }, state: 'ok', lastOkAt })
    expect(el.querySelector('[data-clock="corner"] .d-clock-sec')).toBeNull()
  })

  it('Medien im Rahmen: Uhr immer unten (Breit unter den Seiten, Normal unten in der Logo-Spalte, auch bei einer Seite)', () => {
    let el = render({ payload: { screen, view: media(2, { layout: 'wide' }), mode: null }, state: 'ok', lastOkAt })
    expect(el.querySelector('.d-footer-row .d-clock')).not.toBeNull()
    expect(el.querySelector('[data-clock="corner"]')).toBeNull()
    act(() => root.unmount())
    el = render({ payload: { screen, view: media(1), mode: null }, state: 'ok', lastOkAt })
    expect(el.querySelector('[data-clock="corner"]')).not.toBeNull()
    expect(el.querySelectorAll('.d-clock')).toHaveLength(1)
  })

  it('Medien: der Stand-Hinweis steht bei der Uhr in der Logo-Ecke bzw. neben der Uhr unter den Seiten', () => {
    let el = render({ payload: { screen, view: media(2), mode: null }, state: 'stale', lastOkAt })
    expect(el.querySelector('[data-clock="corner"]').textContent).toContain('Stand')
    act(() => root.unmount())
    el = render({ payload: { screen, view: media(2, { layout: 'wide' }), mode: null }, state: 'stale', lastOkAt })
    const clock = el.querySelector('.d-footer-row .d-clock')
    // One row: the footer is 4.75rem high, a second line would push the clock up into the pages
    expect(clock.parentElement.classList.contains('flex-row')).toBe(true)
    expect(clock.parentElement.textContent).toContain('Stand')
  })

  describe('Uhr', () => {
    const departures = (extra = {}) => ({
      id: 2, kind: 'departures', layout: 'wide', page_seconds: 15, show_weather: false, weather: null, qr: null,
      data: { stations: [], disruptions: [], columns: 4, time_format: 'minutes', show_disruptions: false, strip_city: true,
        status: { fetched_at: null, sources: {} } },
      ...extra,
    })
    const boxClock = (el) => el.querySelector('[data-clock="box"] .d-clock')

    it('ohne Sekunden zeigt der Kasten HH:MM', () => {
      const el = render({ payload: { screen, view: departures({ clock_seconds: false }), mode: null }, state: 'ok', lastOkAt })
      expect(boxClock(el).textContent).toMatch(/^\d{2}:\d{2}$/)
    })

    it('nur die Sekunden stehen in einem festen Feld, die Uhrzeit selbst mitten im Kasten', () => {
      const el = render({ payload: { screen, view: departures({ clock_seconds: true }), mode: null }, state: 'ok', lastOkAt })
      const clock = boxClock(el)
      const sec = clock.querySelector('.d-clock-sec')
      expect(sec.textContent).toMatch(/^\d{2}$/)
      expect(clock.textContent.endsWith(sec.textContent)).toBe(true)
      // No fixed width on the whole time: it is as wide as its digits and centred by the box
      expect([...clock.classList].some((c) => c.startsWith('w-') || c === 'd-clock-seconds' || c === 'd-clock-short')).toBe(false)
      expect(clock.parentElement.classList.contains('justify-center')).toBe(true)
    })

    it('alte Daten ohne clock_seconds zeigen Sekunden', () => {
      const el = render({ payload: { screen, view: departures(), mode: null }, state: 'ok', lastOkAt })
      expect(boxClock(el).textContent).toMatch(/^\d{2}:\d{2}:\d{2}$/)
    })
  })

  it('wechselt das Schema ohne Neuladen', () => {
    const el = render({ payload: { screen, view, mode: null, scheme: 'light' }, state: 'ok', lastOkAt })
    const before = el.querySelector('.d-root')
    expect(before.classList.contains('d-scheme-light')).toBe(true)
    act(() => { root.render(<DisplayRoot payload={{ screen, view, mode: null, scheme: 'dark' }} state="ok" lastOkAt={lastOkAt} />) })
    const after = el.querySelector('.d-root')
    expect(after).toBe(before)
    expect(after.classList.contains('d-scheme-dark')).toBe(true)
    expect(after.classList.contains('d-scheme-light')).toBe(false)
  })

  it('ohne Schema im Payload gilt Hell, die Aufteilung kommt aus der Ansicht', () => {
    const el = render({ payload: { screen, view: { ...view, layout: 'wide' }, mode: null }, state: 'ok', lastOkAt })
    const rootEl = el.querySelector('.d-root')
    expect(rootEl.classList.contains('d-scheme-light')).toBe(true)
    expect(rootEl.classList.contains('d-layout-wide')).toBe(true)
  })

  it('On-Air zeigt kein "seit"', () => {
    const el = render({ payload: { screen, view, mode: onAir }, state: 'ok', lastOkAt })
    expect(el.textContent).not.toContain('seit')
    expect(el.textContent).not.toContain('Stand')
  })
})
