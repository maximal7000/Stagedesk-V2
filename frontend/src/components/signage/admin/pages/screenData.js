import { formatTime } from '../../display/lib/format'
import { formatDayTime } from '../shared/explain'
import { describeSchedule, normalizeExceptions, normalizeSchedule } from '../shared/schedule'

// Saving sends only the fields of its own section. Display needs signage.setup, schedule and
// power signage.power (backend: SCREEN_POWER_FIELDS).
export const DISPLAY_FIELDS = ['name', 'location', 'default_view_id', 'scale', 'orientation', 'color_scheme',
  'on_air_enabled', 'on_air_display', 'on_air_side']
export const POWER_FIELDS = ['power_mode', 'schedule', 'off_during_holidays', 'power_exceptions']
// The backend needs signage.devices for these fields.
export const DEVICE_FIELDS = ['power_method', 'power_config', 'auto_updates', 'update_window', 'daily_reboot', 'output_mode', 'output_transform', 'proxy']

// proxy: null = keep what the Pi has, '' = none, else http://host:port (backend validation.PROXY_URL).
export const PROXY_MODE_OPTIONS = [
  { value: 'keep', label: 'Wie am Pi' },
  { value: 'none', label: 'Kein Proxy' },
  { value: 'proxy', label: 'Proxy' },
]
export const proxyMode = (proxy) => (proxy == null ? 'keep' : proxy === '' ? 'none' : 'proxy')
const PROXY_URL = /^http:\/\/([A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?):(\d{1,5})\/?$/
export function proxyProblem(proxy) {
  if (proxy == null || proxy === '') return ''
  const match = PROXY_URL.exec(proxy.trim())
  const port = match ? Number(match[2]) : 0
  return port > 0 && port < 65536 ? '' : 'Proxy ungültig (zum Beispiel http://webcache:3128).'
}

export const POWER_METHOD_OPTIONS = [
  { value: 'none', label: 'Keine Steuerung' },
  { value: 'cec', label: 'CEC' },
  { value: 'hybrid', label: 'Netzwerk (SICP)' },
  { value: 'serial', label: 'Seriell (SICP)' },
  { value: 'ddc', label: 'DDC' },
  { value: 'hdmi', label: 'HDMI-Signal' },
]

// power_config defaults per method; the agent uses the same
export const POWER_CONFIG_DEFAULTS = {
  none: {},
  cec: { cec_device: '0' },
  hdmi: { output: 'HDMI-A-1' },
  hybrid: { display_ip: '', display_port: 5000, monitor_id: 0, cec_device: '0' },
  // serial_port empty = the first adapter the Pi finds
  serial: { serial_port: '', monitor_id: 1 },
  ddc: { vcp_on: '01', vcp_off: '04', no_verify: false },
}
const POWER_CONFIG_INTS = { display_port: [1, 65535], monitor_id: [0, 255] }
const POWER_CONFIG_BOOLS = new Set(['no_verify'])
const POWER_CONFIG_OPTIONAL = new Set(['serial_port'])
const POWER_CONFIG_MAX_LENGTH = { serial_port: 255 }
const POWER_CONFIG_LABELS = {
  cec_device: 'CEC-Gerät', output: 'HDMI-Ausgang', display_ip: 'SICP-IP', display_port: 'Port', monitor_id: 'Monitor-ID',
  serial_port: 'Serieller Anschluss',
  vcp_on: 'DDC-Wert an', vcp_off: 'DDC-Wert aus', no_verify: 'Ohne Rückprüfung',
}

export const WEEKDAY_OPTIONS = ['Montag', 'Dienstag', 'Mittwoch', 'Donnerstag', 'Freitag', 'Samstag', 'Sonntag']
  .map((label, value) => ({ value, label }))
export const DEFAULT_UPDATE_WINDOW = { weekday: 6, from: '03:00', until: '05:00' }

export const configLabel = (key) => POWER_CONFIG_LABELS[key] ?? key

export function configFor(method, config) {
  const defaults = POWER_CONFIG_DEFAULTS[method] ?? {}
  return Object.fromEntries(Object.keys(defaults).map((k) => [k, config?.[k] ?? defaults[k]]))
}

export function deviceDefaults(draft) {
  const method = draft?.power_method ?? 'none'
  return {
    power_method: method,
    power_config: configFor(method, draft?.power_config),
    auto_updates: draft?.auto_updates ?? true,
    update_window: { ...DEFAULT_UPDATE_WINDOW, ...(draft?.update_window || {}) },
    daily_reboot: draft?.daily_reboot ?? true,
    output_mode: draft?.output_mode ?? '',
    output_transform: draft?.output_transform ?? 'normal',
    proxy: draft?.proxy ?? null,
  }
}

export const ON_AIR_DISPLAY_OPTIONS = [
  { value: 'fullscreen', label: 'Vollbild' },
  { value: 'split', label: 'Geteilt' },
]
export const ON_AIR_SIDE_OPTIONS = [
  { value: 'left', label: 'Links' },
  { value: 'right', label: 'Rechts' },
]

export function onAirLabel(screen) {
  if (screen?.on_air_display !== 'split') return 'Vollbild'
  return screen.on_air_side === 'left' ? 'Geteilt, links' : 'Geteilt, rechts'
}

export const OUTPUT_TRANSFORM_OPTIONS = [
  { value: 'normal', label: 'Keine' },
  { value: '90', label: '90°' },
  { value: '180', label: '180°' },
  { value: '270', label: '270°' },
]
export const isPortraitTransform = (value) => value === '90' || value === '270'

// "3840x2160@59.939999" -> "3840 × 2160, 59,94 Hz"
export function formatOutputMode(mode) {
  const match = /^(\d+)x(\d+)(?:@([\d.]+))?$/.exec(mode ?? '')
  if (!match) return mode ?? ''
  const size = `${match[1]} × ${match[2]}`
  if (!match[3]) return size
  const hz = Math.round(Number(match[3]) * 100) / 100
  return `${size}, ${String(hz).replace('.', ',')} Hz`
}

// Modes the Pi reports, plus a saved one it no longer lists (so the selection never jumps).
export function outputModeOptions(reported, saved) {
  const modes = Array.isArray(reported) ? reported.filter((m) => typeof m === 'string') : []
  if (saved && !modes.includes(saved)) modes.unshift(saved)
  return modes.map((value) => ({ value, label: formatOutputMode(value) }))
}

export const SCALE_OPTIONS = [
  { value: 'auto', label: 'Automatisch' },
  ...['75', '90', '100', '110', '125', '150', '175', '200'].map((v) => ({ value: v, label: `${v} %` })),
]

export const ORIENTATION_OPTIONS = [
  { value: 'landscape', label: 'Quer' },
  { value: 'portrait', label: 'Hoch' },
]

export const COLOR_SCHEME_OPTIONS = [
  { value: 'inherit', label: 'Wie eingestellt' },
  { value: 'light', label: 'Immer hell' },
  { value: 'dark', label: 'Immer dunkel' },
]

export const POWER_MODE_OPTIONS = [
  { value: 'auto', label: 'Automatisch' },
  { value: 'manual_on', label: 'Immer an' },
  { value: 'manual_off', label: 'Immer aus' },
]

// No zoom: a URL zoom would override the scaling set in the admin
export function kioskUrl(origin, screen) {
  return `${origin}/signage?screen=${encodeURIComponent(screen.slug)}&key=${encodeURIComponent(screen.access_key)}`
}

export function pickFields(screen, fields) {
  return Object.fromEntries(fields.map((f) => [f, screen?.[f]]))
}

const sameValue = (a, b) => JSON.stringify(a) === JSON.stringify(b)

export function normalizedConfig(method, config) {
  const full = configFor(method, config)
  return Object.fromEntries(Object.entries(full).map(([k, v]) => [k, k in POWER_CONFIG_INTS ? Number(v) : POWER_CONFIG_BOOLS.has(k) ? v === true : String(v).trim()]))
}

// Only changed fields. If method or config changes, both go together (the server checks the
// config against the method of the request).
export function devicePayload(draft, original) {
  const out = {}
  for (const key of ['auto_updates', 'update_window', 'daily_reboot', 'output_mode', 'output_transform']) {
    if (draft[key] !== undefined && !sameValue(draft[key], original?.[key])) out[key] = draft[key]
  }
  const proxy = typeof draft.proxy === 'string' ? draft.proxy.trim() : draft.proxy
  if (proxy !== undefined && !sameValue(proxy ?? null, original?.proxy ?? null)) out.proxy = proxy
  if (!sameValue(draft.power_method, original?.power_method) || !sameValue(draft.power_config, original?.power_config)) {
    const method = draft.power_method ?? 'none'
    out.power_method = method
    out.power_config = normalizedConfig(method, draft.power_config)
  }
  return out
}

const timeOk = (v) => /^([01]\d|2[0-3]):[0-5]\d$/.test(v ?? '')

export function deviceProblems(draft, original) {
  const problems = { window: '', config: {}, proxy: '' }
  if (draft && !sameValue(draft.proxy ?? null, original?.proxy ?? null)) problems.proxy = proxyProblem(draft.proxy)
  const w = draft?.update_window
  if (w && !sameValue(w, original?.update_window)) {
    if (!timeOk(w.from) || !timeOk(w.until)) problems.window = 'Von oder bis ungültig (HH:MM).'
    else if (w.from >= w.until) problems.window = '„Von“ muss vor „Bis“ liegen.'
  }
  if (draft && (!sameValue(draft.power_method, original?.power_method) || !sameValue(draft.power_config, original?.power_config))) {
    const method = draft.power_method ?? 'none'
    const config = configFor(method, draft.power_config)
    for (const [key, value] of Object.entries(config)) {
      const label = configLabel(key)
      if (POWER_CONFIG_BOOLS.has(key)) continue
      if (key in POWER_CONFIG_INTS) {
        const [lo, hi] = POWER_CONFIG_INTS[key]
        const n = Number(value)
        if (String(value).trim() === '' || !Number.isInteger(n) || n < lo || n > hi) problems.config[key] = `${label} ungültig (ganze Zahl von ${lo} bis ${hi}).`
      } else if (String(value).trim() === '') {
        if (POWER_CONFIG_OPTIONAL.has(key)) continue
        problems.config[key] = key === 'display_ip'
          ? 'SICP-IP fehlt.'
          : `${label} fehlt.`
      } else if (String(value).length > (POWER_CONFIG_MAX_LENGTH[key] ?? 64)) {
        problems.config[key] = `${label}: höchstens ${POWER_CONFIG_MAX_LENGTH[key] ?? 64} Zeichen.`
      }
    }
  }
  return problems
}

export function sectionPayload(section, draft, original) {
  if (section === 'device') return devicePayload(draft, original)
  if (section === 'display') {
    return {
      name: (draft.name ?? '').trim(),
      location: (draft.location ?? '').trim(),
      default_view_id: draft.default_view_id ? Number(draft.default_view_id) : null,
      scale: draft.scale,
      orientation: draft.orientation,
      color_scheme: draft.color_scheme ?? 'inherit',
      on_air_enabled: draft.on_air_enabled === true,
      on_air_display: draft.on_air_display ?? 'fullscreen',
      on_air_side: draft.on_air_side ?? 'right',
    }
  }
  return {
    power_mode: draft.power_mode,
    off_during_holidays: !!draft.off_during_holidays,
    schedule: normalizeSchedule(draft.schedule),
    power_exceptions: normalizeExceptions(draft.power_exceptions),
  }
}

export function powerSummary(screen) {
  if (screen.power_mode === 'manual_on') return 'Manuell immer an'
  if (screen.power_mode === 'manual_off') return 'Manuell immer aus'
  return describeSchedule(screen.schedule)
}

const CEC_TEXT = { on: 'an', standby: 'Standby' }
export const cecLabel = (status) => CEC_TEXT[status] ?? 'unbekannt'

export function lastReport(value, now = new Date()) {
  const at = value ? new Date(value) : null
  if (!at || Number.isNaN(at.getTime())) return 'noch nie'
  if (at.toDateString() === now.toDateString()) return `heute ${formatTime(at)}`
  return formatDayTime(at)
}

// Applies like the backend (Screen.get_active_view): without an end or until a future time. A view
// missing from `views` does not count (override_view.deleted_at); empty list = not loaded, discard nothing.
export function activeOverride(screen, now = new Date(), views = null) {
  if (!screen?.override_view_id) return null
  const until = screen.override_until ? new Date(screen.override_until) : null
  if (until && !(until > now)) return null
  if (views?.length && !views.some((v) => v.id === screen.override_view_id)) return null
  return { viewId: screen.override_view_id, until }
}

export const OVERRIDE_CLEAR = { override_view_id: null, override_until: null }

export function overridePayload(viewId, untilLocal) {
  return {
    override_view_id: Number(viewId),
    override_until: untilLocal ? new Date(untilLocal).toISOString() : null,
  }
}

export function overrideProblem(viewId, untilLocal, now = new Date()) {
  if (!viewId) return 'Keine Ansicht gewählt.'
  if (untilLocal) {
    const until = new Date(untilLocal)
    if (Number.isNaN(until.getTime()) || until <= now) return '„Bis“ muss in der Zukunft liegen.'
  }
  return ''
}
