import { deepEqual } from '../shared/useDraft'

export const KIND_OPTIONS = [
  { value: 'departures', label: 'Abfahrten', description: 'Nächste Busse und Züge der gewählten Haltestellen.' },
  { value: 'substitutions', label: 'Vertretungsplan', description: 'Vertretungen und Ausfälle aus WebUntis für heute und den nächsten Schultag.' },
  { value: 'split', label: 'Geteilt', description: 'Vertretungsplan und Abfahrten nebeneinander auf einem Bildschirm.' },
  { value: 'media', label: 'Medien', description: 'PDFs und Bilder als Seiten, nacheinander oder nebeneinander.' },
  { value: 'info', label: 'Info', description: 'Ankündigungen, Termine und ein Countdown.' },
  { value: 'rotation', label: 'Wechsel', description: 'Zeigt mehrere Ansichten nacheinander, jede für eine feste Zeit.' },
]

export const kindLabel = (kind) => KIND_OPTIONS.find((k) => k.value === kind)?.label ?? kind

export const LAYOUT_OPTIONS = [
  { value: 'auto', label: 'Automatisch' },
  { value: 'normal', label: 'Normal' },
  { value: 'wide', label: 'Breit' },
]

export function layoutHelp(layout, kind) {
  if (kind === 'media') {
    if (layout === 'normal') return 'Immer im Rahmen mit Schullogo und Uhr.'
    if (layout === 'wide') return 'Immer im Vollbild, ohne Rahmen und Uhr.'
    return 'Vollbild, wenn die Seite zum Bildschirm passt (Querformat auf Querformat), sonst im Rahmen mit Uhr.'
  }
  if (layout === 'normal') return 'Inhalt rechts neben dem Schullogo.'
  if (layout === 'wide') return 'Inhalt über die ganze Breite, das Schullogo liegt dahinter.'
  return 'Info und Medien: Normal. Abfahrten, Vertretungsplan, Geteilt und Wechsel: Breit.'
}

export const MIN_ROTATION_SECONDS = 5
export const MAX_ROTATION_SECONDS = 600
export const DEFAULT_MAX_DEPARTURES = 10

// Number fields with ranges as the backend checks them (signage/validation.py)
export const NUMBER_RULES = {
  page_seconds: { label: 'Blättertakt', min: 5, max: 120 },
  media_seconds: { label: 'Sekunden pro Seite', min: 3, max: 600 },
  pdf_per_screen: { label: 'Seiten nebeneinander', min: 1, max: 3 },
  pdf_static_page: { label: 'Feste Seite', min: 1, max: 999 },
  split_left_percent: { label: 'Breite links', min: 20, max: 80 },
  map_zoom: { label: 'Ausschnitt', min: 13, max: 17 },
  transit_duration: { label: 'Vorausschau', min: 10, max: 240 },
  transit_columns: { label: 'Spalten', min: 1, max: 5 },
}
export const DEFAULT_COLUMNS = 4
export const MAX_COLUMNS = 5
export const WALK_MINUTES_LIMIT = 60
export const MAX_DEPARTURES_LIMIT = 50

const numberMessage = (label, min, max) => `${label} ungültig (ganze Zahl von ${min} bis ${max}).`
const inRange = (value, min, max) => value !== '' && value != null && Number.isInteger(Number(value))
  && Number(value) >= min && Number(value) <= max

export const EDITABLE_FIELDS = [
  'name', 'kind', 'layout', 'page_seconds',
  'show_weather', 'clock_seconds', 'weather_city', 'show_qr_code', 'qr_code_url', 'qr_code_label',
  'transit_stops', 'transit_disruption_rail', 'transit_disruption_bus', 'transit_disruption_rail_lines',
  'transit_disruption_bus_lines', 'transit_disruption_manual',
  'transit_duration', 'transit_columns', 'transit_time_format', 'transit_show_disruptions', 'transit_disruption_column', 'transit_strip_city', 'transit_source_db', 'transit_source_nahsh', 'transit_show_via', 'transit_disruption_hidden',
  'transit_strike_active', 'transit_strike_text', 'transit_strike_lines', 'transit_strike_types',
  'substitutions_source', 'substitutions_format', 'substitutions_custom_format', 'substitutions_show_absences',
  'substitutions_show_exams', 'substitutions_next_day_from', 'substitutions_expand_pages', 'webuntis_url', 'webuntis_url_next_day', 'webuntis_link_id', 'webuntis_link_next_day_id',
  'media_items', 'media_seconds', 'pdf_per_screen', 'pdf_mode', 'pdf_pages', 'pdf_static_page',
  'show_announcements', 'show_events', 'show_countdown',
  'show_custom_countdown', 'custom_countdown_name', 'custom_countdown_date',
  'split_left', 'split_right', 'split_left_percent', 'map_center', 'map_zoom', 'map_all_lines',
  'rotation_items',
]

const INT_FIELDS = new Set(['page_seconds', 'media_seconds', 'pdf_per_screen', 'pdf_static_page', 'split_left_percent', 'substitutions_expand_pages', 'map_zoom', 'transit_duration', 'transit_columns'])
const TEXT_FIELDS = new Set(['name', 'substitutions_custom_format', 'weather_city', 'qr_code_url', 'qr_code_label', 'transit_strike_text',
  'webuntis_url', 'webuntis_url_next_day', 'pdf_pages', 'custom_countdown_name', 'map_center'])
const LINK_FIELDS = new Set(['webuntis_link_id', 'webuntis_link_next_day_id'])
const LIST_FIELDS = new Set(['transit_disruption_rail_lines', 'transit_disruption_bus_lines', 'transit_strike_lines', 'transit_strike_types'])

const pad = (n) => String(n).padStart(2, '0')

// ISO with zone -> datetime-local value (local time). The server reads a value without zone as local time.
export function toLocalInput(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return ''
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

export function draftFromView(view) {
  const draft = Object.fromEntries(EDITABLE_FIELDS.map((f) => [f, view?.[f]]))
  draft.custom_countdown_date = toLocalInput(view?.custom_countdown_date)
  return draft
}

export function changedKeys(base, draft) {
  return EDITABLE_FIELDS.filter((f) => !deepEqual(base?.[f], draft?.[f]))
}

const toInt = (value, fallback) => {
  const n = Number.parseInt(value, 10)
  return Number.isFinite(n) ? n : fallback
}
const trimList = (list) => (Array.isArray(list) ? list.map((x) => String(x).trim()).filter(Boolean) : [])

export function normalizeStop(stop) {
  const max = toInt(stop.max_departures, DEFAULT_MAX_DEPARTURES)
  return {
    ...stop,
    name: String(stop.name ?? '').trim(),
    walk_minutes: Math.max(0, toInt(stop.walk_minutes, 0)),
    max_departures: max >= 1 ? Math.min(max, MAX_DEPARTURES_LIMIT) : DEFAULT_MAX_DEPARTURES,
    filter_lines: trimList(stop.filter_lines),
    filter_direction: String(stop.filter_direction ?? '').trim(),
    filter_via: String(stop.filter_via ?? '').trim(),
    show_bus: stop.show_bus !== false,
    show_rail: stop.show_rail !== false,
    show_long_distance: stop.show_long_distance !== false,
  }
}

function normalizeField(key, value) {
  if (INT_FIELDS.has(key)) return toInt(value, null)
  if (TEXT_FIELDS.has(key)) return String(value ?? '').trim()
  if (LIST_FIELDS.has(key)) return trimList(value)
  if (LINK_FIELDS.has(key)) return value ? Number(value) : null
  if (key === 'custom_countdown_date') return value || null
  if (key === 'transit_disruption_column') return value ? Number(value) : null
  if (key === 'transit_stops') return (value ?? []).map(normalizeStop)
  if (key === 'rotation_items') {
    return (value ?? [])
      .filter((item) => item?.view_id)
      .map((item) => ({ view_id: Number(item.view_id), seconds: toInt(item.seconds, 15) }))
  }
  if (key === 'transit_disruption_hidden') return (value ?? []).map(String)
  if (key === 'media_items') return (value ?? []).map(Number).filter(Number.isFinite)
  if (key === 'transit_disruption_manual') {
    return (value ?? [])
      .map((m) => ({ ...m, title: String(m.title ?? '').trim(), text: String(m.text ?? '').trim() }))
      .filter((m) => m.title || m.text)
  }
  return value
}

export function viewPayload(draft, keys) {
  return Object.fromEntries(keys.map((k) => [k, normalizeField(k, draft[k])]))
}

export function previewPayload(id, base, draft) {
  return { id, ...viewPayload(draft, changedKeys(base, draft)) }
}

export function rotationProblems(items) {
  const problems = []
  if (!items?.length) problems.push('Wechsel braucht mindestens eine Ansicht.')
  ;(items ?? []).forEach((item, i) => {
    if (!item?.view_id) {
      problems.push(`Wechsel, Zeile ${i + 1}: Ansicht fehlt.`)
      return
    }
    const seconds = Number(item.seconds)
    if (!Number.isInteger(seconds) || seconds < MIN_ROTATION_SECONDS || seconds > MAX_ROTATION_SECONDS) {
      problems.push(`Wechsel, Zeile ${i + 1}: Dauer muss zwischen ${MIN_ROTATION_SECONDS} und ${MAX_ROTATION_SECONDS} Sekunden liegen.`)
    }
  })
  return problems
}

// keys: changed fields; only their numbers are checked (old unchanged values block nothing)
// "53.8699, 10.6892" as Google Maps copies it; inside Germany (backend: parse_map_center)
export function validMapCenter(value) {
  const parts = String(value ?? '').replace(';', ',').split(',').map((p) => p.trim())
  if (parts.length !== 2 || parts.some((p) => p === '' || Number.isNaN(Number(p)))) return false
  const [lat, lon] = parts.map(Number)
  return lat >= 47 && lat <= 56 && lon >= 5 && lon <= 16
}

export function viewProblems(draft, keys = []) {
  const problems = []
  if (!String(draft.name ?? '').trim()) problems.push('Name fehlt.')
  if (draft.kind === 'rotation') problems.push(...rotationProblems(draft.rotation_items))
  for (const [key, { label, min, max }] of Object.entries(NUMBER_RULES)) {
    if (keys.includes(key) && !inRange(draft[key], min, max)) problems.push(numberMessage(label, min, max))
  }
  if (keys.includes('map_center') && !validMapCenter(draft.map_center)) {
    problems.push('Mittelpunkt ungültig (Breite, Länge, zum Beispiel 53.8699, 10.6892).')
  }
  if (keys.includes('transit_stops')) {
    for (const stop of draft.transit_stops ?? []) {
      if (!inRange(stop.walk_minutes ?? 0, 0, WALK_MINUTES_LIMIT)) {
        problems.push(`Haltestelle „${stop.name}“: ${numberMessage('Fußweg', 0, WALK_MINUTES_LIMIT)}`)
      }
      // 0 meant "no limit" in the old admin and becomes the default on save (normalizeStop)
      const max = stop.max_departures === 0 ? DEFAULT_MAX_DEPARTURES : stop.max_departures
      if (!inRange(max ?? DEFAULT_MAX_DEPARTURES, 1, MAX_DEPARTURES_LIMIT)) {
        problems.push(`Haltestelle „${stop.name}“: ${numberMessage('Max. Zeilen', 1, MAX_DEPARTURES_LIMIT)}`)
      }
    }
  }
  return problems
}

// A rotation never contains a rotation (backend: validate_rotation_items) nor itself
export function rotationChoices(views, ownId) {
  return (views ?? []).filter((v) => v.kind !== 'rotation' && v.id !== ownId)
}

export function moveItem(list, from, to) {
  if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return list
  const next = [...list]
  const [item] = next.splice(from, 1)
  next.splice(to, 0, item)
  return next
}

// A view inside a rotation cannot become a rotation itself (backend: validation._check_not_in_rotation).
// Deleted rotations do not count. Split views reference content, not views.
export function kindChangeProblem(viewId, nextKind, views) {
  if (nextKind !== 'rotation') return null
  const rotation = (views ?? []).find((v) => v.kind === 'rotation' && !v.deleted_at
    && (v.rotation_items ?? []).some((item) => item?.view_id === viewId))
  return rotation ? `Diese Ansicht ist Teil des Wechsels „${rotation.name}“. Erst dort entfernen.` : null
}

export function usedOn(viewId, screens, now = new Date()) {
  const out = []
  for (const s of screens ?? []) {
    const roles = []
    if (s.default_view_id === viewId) roles.push('Standard-Ansicht')
    if (s.override_view_id === viewId && (!s.override_until || new Date(s.override_until) > now)) roles.push('Vorübergehend')
    if ((s.schedule ?? []).some((e) => e?.view_id === viewId)) roles.push('Zeitplan')
    if (roles.length) out.push({ id: s.id, name: s.name, role: roles.join(', ') })
  }
  return out
}

// A station found only at NAH.SH stays there; railway stations keep "automatic" (DB with NAH.SH as fallback).
export function newStop(result) {
  return {
    id: result.id, name: result.name, walk_minutes: 0, max_departures: DEFAULT_MAX_DEPARTURES, filter_lines: [],
    filter_direction: '', filter_via: '', show_bus: true, show_rail: true, show_long_distance: true, split_modes: true,
    // A hit from one system only uses that system: its id belongs to it (DB: EVA number).
    source: result.source === 'db' || result.source === 'nahsh' ? result.source : '',
  }
}

export const STOP_SOURCES = [
  { value: '', label: 'Automatisch' },
  { value: 'db', label: 'Deutsche Bahn' },
  { value: 'nahsh', label: 'NAH.SH' },
  { value: 'both', label: 'Beide (zusammengeführt)' },
  { value: 'openboards', label: 'DB OpenBoards (nur Bahn, mit SEV)' },
]

// Same rule as the backend (transit/departures.py): DB Timetables knows only railway stations (EVA 80xxxxx).
export const isRailwayStation = (id) => /^80\d{5}$/.test(String(id ?? '').trim())

const DB_MISSING = 'auf dem Server nicht eingerichtet'

// Which source the backend actually asks for this stop; the view-wide switches apply only to "automatic".
// dbConfigured false: the server has no DB access, so "automatic" never asks the DB.
export function stopSource(stop, draft, dbConfigured = true) {
  if (stop.source === 'db') return dbConfigured ? 'DB' : `DB (${DB_MISSING})`
  if (stop.source === 'nahsh') return 'NAH.SH'
  if (stop.source === 'both') return dbConfigured ? 'DB und NAH.SH' : `NAH.SH (DB ${DB_MISSING})`
  if (stop.source === 'openboards') return dbConfigured ? 'DB OpenBoards' : `DB OpenBoards (${DB_MISSING})`
  const db = dbConfigured && draft.transit_source_db !== false && isRailwayStation(stop.id)
  const nahsh = draft.transit_source_nahsh !== false
  if (db && nahsh) return 'DB, Ersatz NAH.SH'
  if (db) return 'DB'
  if (nahsh) return 'NAH.SH'
  return 'keine'
}

export function stopTransport(stop) {
  const parts = []
  if (stop.show_bus !== false) parts.push('Bus')
  if (stop.show_rail !== false) parts.push('Zug')
  if (stop.show_long_distance !== false) parts.push('Fernzug')
  return parts.length ? parts.join(', ') : 'Keine'
}

const parseSize = (value) => {
  const match = /^(\d{3,5})x(\d{3,5})/.exec(value ?? '')
  return match ? { width: Number(match[1]), height: Number(match[2]) } : null
}

// Preview size in the screen's own pixels: what its Pi last reported, else the resolution set in the
// admin, else 4K. A rotation by 90 or 270 degrees swaps width and height. Without anything reported or set,
// "Hoch" still means portrait, as before.
export function screenSize(screen) {
  const reported = parseSize(screen?.display_resolution)
  const size = reported ?? parseSize(screen?.output_mode) ?? { width: 3840, height: 2160 }
  const transform = screen?.display_transform || screen?.output_transform || 'normal'
  if (transform === '90' || transform === '270') return { width: size.height, height: size.width }
  const known = reported || screen?.display_transform || screen?.output_mode || (screen?.output_transform && screen.output_transform !== 'normal')
  if (!known && screen?.orientation === 'portrait' && size.width > size.height) return { width: size.height, height: size.width }
  return size
}
