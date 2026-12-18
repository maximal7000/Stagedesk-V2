"""build_payload() is the only place that defines the response shape. The data sources (weather,
transit, disruptions) cache on the view; a preview (draft) view never writes to the database and
caches its fetches by their inputs instead, so editing display-only settings does not refetch."""
import hashlib
import json
import logging
import re
import secrets
import urllib.parse
import urllib.request

from django.core.cache import cache
from django.utils import timezone

from . import color_scheme, substitutions, transit
from .models import Announcement, DisplayView, MediaFile, MonitorSettings
from .power import compute_power_state, scheduled_power_state
from .transit.vehicles import line_key
from .validation import parse_map_center

logger = logging.getLogger(__name__)

DEFAULT_MAX_DEPARTURES = 10
PREVIEW_CACHE_PREFIX = 'signage:preview:'
PREVIEW_SECONDS = 600
PREVIEW_TRANSIT_SECONDS = 60
PREVIEW_DISRUPTION_SECONDS = 300
TRANSIT_LOCK_SECONDS = 30
# Fetched per stop regardless of the rows shown: the walk filter runs later and drops the first ones
FETCH_PER_STOP = 50
# A stop whose source failed keeps its previous departures for this long
KEEP_FAILED_SECONDS = 600
_PREVIEW_TOKEN_RE = re.compile(r'^[A-Za-z0-9_-]{32}$')
_NULLABLE_DRAFT_FIELDS = {'webuntis_link_id', 'webuntis_link_next_day_id', 'custom_countdown_date',
                          'substitutions_show_exams', 'transit_disruption_column'}


def _iso(value):
    return value.isoformat() if value else None


def _store_cache(view, fields):
    """Preview drafts are never written."""
    if getattr(view, '_preview', False) or view.pk is None:
        return
    view.save(update_fields=fields + ['updated_at'])


def _wants_transit(view):
    if view.kind == 'departures' or view.show_transit:
        return True
    # The map takes its lines from the departures at the view's stops
    return view.kind == 'split' and bool({'departures', 'map'} & {view.split_left, view.split_right})


def _fetch_weather(view):
    settings = MonitorSettings.load()
    api_key = settings.weather_api_key or view.weather_api_key   # the global key wins
    if not view.show_weather or not view.weather_city or not api_key:
        return None

    if view.weather_cache and view.weather_cache_at:
        age = (timezone.now() - view.weather_cache_at).total_seconds()
        if age < 900:
            return view.weather_cache

    try:
        url = (
            f"https://api.openweathermap.org/data/2.5/weather"
            f"?q={urllib.parse.quote(view.weather_city)}"
            f"&appid={api_key}"
            f"&units=metric&lang=de"
        )
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read())

        weather = {
            'temperature': round(data['main']['temp'], 1),
            'feels_like': round(data['main']['feels_like'], 1),
            'description': data['weather'][0]['description'].capitalize(),
            'icon': data['weather'][0]['icon'],
            'humidity': data['main']['humidity'],
            'city': data['name'],
        }
        view.weather_cache = weather
        view.weather_cache_at = timezone.now()
        _store_cache(view, ['weather_cache', 'weather_cache_at'])
        return weather
    except Exception:
        return view.weather_cache or None


# Applied per request in _departures_data, so changing them needs no new fetch
_STOP_DISPLAY_KEYS = {'walk_minutes', 'column', 'split_modes', 'max_departures'}


def transit_fetch_args(view):
    return {
        'stops': [{k: v for k, v in s.items() if k not in _STOP_DISPLAY_KEYS}
                  for s in (view.transit_stops or []) if isinstance(s, dict)],
        'duration': view.transit_duration,
        'max_per_stop': max(view.transit_max_departures or 0, FETCH_PER_STOP),
        'show_bus': view.transit_show_bus,
        'show_rail': view.transit_show_rail,
        'show_long_distance': view.transit_show_long_distance,
        'use_db': view.transit_source_db,
        'use_nahsh': view.transit_source_nahsh,
        'show_via': view.transit_show_via,
        'strike_lines': view.transit_strike_lines if view.transit_strike_active else None,
        'strike_types': view.transit_strike_types if view.transit_strike_active else None,
    }


def _remote_disruption_args(view):
    return {
        'rail': bool(view.transit_disruption_rail), 'rail_lines': view.transit_disruption_rail_lines or None,
        'bus': bool(view.transit_disruption_bus), 'bus_lines': view.transit_disruption_bus_lines or None,
    }


def disruption_cache_args(view):
    """The saved cache holds the manual messages too."""
    return {**_remote_disruption_args(view), 'manual': view.transit_disruption_manual or []}


def transit_lock_key(view):
    return f'signage:transit-fetch:{view.pk}'


def _preview_key(kind, args):
    digest = hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()
    return f'signage:preview-{kind}:{digest}'


def _keep_failed_stations(result, previous, previous_at):
    """A stop whose source failed this time (timeouts happen) keeps its recent departures."""
    if not previous or not previous_at or (timezone.now() - previous_at).total_seconds() > KEEP_FAILED_SECONDS:
        return result
    before = {s.get('station_id'): s for s in (_as_transit(previous) or {}).get('stations', [])
              if s.get('departures') and not s.get('error')}
    stations = []
    for station in result.get('stations') or []:
        old = before.get(station.get('station_id'))
        if station.get('error') and not station.get('departures') and old:
            station = {**station, 'departures': old['departures']}
            station.pop('error')
        stations.append(station)
    return {**result, 'stations': stations}


def _as_transit(cache):
    """A cache saved before the sources field existed is a plain list of stations."""
    if isinstance(cache, list):
        return {'stations': cache, 'sources': {}}
    if isinstance(cache, dict):
        return {'stations': cache.get('stations') or [], 'sources': cache.get('sources') or {}}
    return None


def _fetch_transit(view):
    if not _wants_transit(view):
        return None
    if not view.transit_stops:
        return None

    if view.transit_cache_at:
        age = (timezone.now() - view.transit_cache_at).total_seconds()
        # Even with an empty cache wait at least 60 s (no API spam on errors)
        if age < 60:
            return _as_transit(view.transit_cache)

    args = transit_fetch_args(view)
    if getattr(view, '_preview', False):
        key = _preview_key('transit', args)
        result = cache.get(key)
        if result is None:
            try:
                result = _keep_failed_stations(transit.fetch_departures(**args), view.transit_cache,
                                               view.transit_cache_at)
            except Exception as e:
                logger.warning(f"ÖPNV-Fehler: {e}")
                result = {'stations': [], 'sources': {}}
            cache.set(key, result, PREVIEW_TRANSIT_SECONDS)
        return _as_transit(result)

    # One fetch per view at a time: after a save every screen and the preview ask at once, and the
    # DB API answers a burst with rate-limit errors. The others get the previous data meanwhile.
    lock = transit_lock_key(view)
    if not cache.add(lock, 1, TRANSIT_LOCK_SECONDS):
        return _as_transit(view.transit_cache) if view.transit_cache else None
    try:
        result = _keep_failed_stations(transit.fetch_departures(**args), view.transit_cache, view.transit_cache_at)
        view.transit_cache = result
        view.transit_cache_at = timezone.now()
        _store_cache(view, ['transit_cache', 'transit_cache_at'])
        return _as_transit(result)
    except Exception as e:
        logger.warning(f"ÖPNV-Fehler: {e}")
        # Set the timestamp on errors too: next retry in 60 s at the earliest
        view.transit_cache_at = timezone.now()
        _store_cache(view, ['transit_cache_at'])
        return _as_transit(view.transit_cache) if view.transit_cache else None
    finally:
        cache.delete(lock)


def _remote_disruptions(view):
    """(messages, whether every active source delivered)."""
    result = []
    all_sources_ok = True
    try:
        if view.transit_disruption_rail:
            rail = transit.fetch_disruptions_nahsh(view.transit_disruption_rail_lines or None)
            all_sources_ok = all_sources_ok and bool(rail)
            result += rail
        if view.transit_disruption_bus:
            bus = transit.fetch_disruptions_swl(view.transit_disruption_bus_lines or None)
            all_sources_ok = all_sources_ok and bool(bus)
            result += bus
    except Exception as e:
        all_sources_ok = False
        logger.warning(f"Störungs-Fehler: {e}")
    return result, all_sources_ok


def _fetch_disruptions(view):
    if not _wants_transit(view):
        return []
    if not (view.transit_disruption_rail or view.transit_disruption_bus or (view.transit_disruption_manual or [])):
        return []
    if view.transit_disruption_cache_at:
        age = (timezone.now() - view.transit_disruption_cache_at).total_seconds()
        if age < 300:
            return view.transit_disruption_cache or []
    if getattr(view, '_preview', False):
        key = _preview_key('disruptions', _remote_disruption_args(view))
        remote = cache.get(key)
        if remote is None:
            remote = _remote_disruptions(view)
            cache.set(key, remote, PREVIEW_DISRUPTION_SECONDS)
    else:
        remote = _remote_disruptions(view)
    result, all_sources_ok = list(remote[0]), remote[1]
    for m in (view.transit_disruption_manual or []):
        if isinstance(m, dict) and (m.get('title') or m.get('text')):
            result.insert(0, {
                # Hash input keeps the old source key 'manuell' so hidden messages
                # (transit_disruption_hidden) stay hidden.
                'id': transit.disruption_id('manuell', m.get('title'), m.get('text')),
                'source': 'manual', 'kind': 'disruption',
                'title': m.get('title') or 'Hinweis', 'text': m.get('text') or '',
                'lines': [], 'from': '', 'until': '',
                'all_lines': False, 'image': m.get('image') or '', 'stops': [], 'suggestion': '',
                'highlighted': bool(m.get('highlighted')),
            })
    # Prune the hidden list only when every active source delivered data; an outage
    # (missing token, network error) must not drop hidden entries for good.
    if all_sources_ok:
        current_ids = {s.get('id') for s in result}
        hidden = [h for h in (view.transit_disruption_hidden or []) if h in current_ids]
    else:
        hidden = list(view.transit_disruption_hidden or [])
    fields = ['transit_disruption_cache', 'transit_disruption_cache_at']
    if hidden != (view.transit_disruption_hidden or []):
        view.transit_disruption_hidden = hidden
        fields.append('transit_disruption_hidden')
    view.transit_disruption_cache = result
    view.transit_disruption_cache_at = timezone.now()
    _store_cache(view, fields)
    return result


def _max_departures(stop):
    value = stop.get('max_departures', DEFAULT_MAX_DEPARTURES) if isinstance(stop, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return DEFAULT_MAX_DEPARTURES
    return value


BUS_KINDS = ('bus', 'faehre', 'taxi')


def _limit_departures(station, limit):
    """With buses and trains shown separately each half gets its own limit, so buses do not crowd out
    the trains."""
    departures = [d for d in station.get('departures') or [] if isinstance(d, dict)]
    if station.get('split_modes') is False:
        return departures[:limit]
    counts = {True: 0, False: 0}
    kept = []
    for dep in departures:
        bus = dep.get('kind_icon') in BUS_KINDS
        if counts[bus] < limit:
            counts[bus] += 1
            kept.append(dep)
    return kept


def _int_or(value, default):
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _departures_data(view, now):
    stops = {s.get('id'): s for s in (view.transit_stops or []) if isinstance(s, dict)}
    fetched = _fetch_transit(view) or {}
    local_now = timezone.localtime(now, transit.TIMEZONE)
    stations = []
    for station in fetched.get('stations', []):
        stop = stops.get(station.get('station_id'), {})
        limit = _max_departures(stop)
        walk = max(0, _int_or(stop.get('walk_minutes'), 0))
        # Copy: the cache on the view stays unchanged
        entry = {k: v for k, v in station.items() if k != 'walk_minutes'}
        entry['column'] = _int_or(stop.get('column'), None)
        entry['split_modes'] = stop.get('split_modes') is not False
        entry['departures'] = [d for d in station.get('departures') or []
                               if isinstance(d, dict) and transit.departure_visible(d, local_now, walk)]
        if view.transit_time_format != 'clock':
            # Minutes count to the actual departure, so a late trip moves down the list
            entry['departures'].sort(key=lambda d: transit.minutes_until(d, local_now) or 0)
        entry['departures'] = _limit_departures(entry, limit)
        entry['max_departures'] = limit
        if walk:
            entry['walk_minutes'] = walk
        stations.append(entry)
    disruptions = []
    if view.transit_show_disruptions:
        hidden = set(view.transit_disruption_hidden or [])
        disruptions = [s for s in _fetch_disruptions(view) if s.get('id') not in hidden]
    fetched_at = view.transit_cache_at.isoformat() if view.transit_cache_at else None
    return {
        'stations': stations,
        'disruptions': disruptions,
        'columns': view.transit_columns,
        'time_format': view.transit_time_format,
        'show_disruptions': view.transit_show_disruptions,
        'strip_city': view.transit_strip_city,
        'disruption_column': view.transit_disruption_column,
        'status': {'fetched_at': fetched_at, 'sources': fetched.get('sources') or {}},
    }


def _substitutions_data(view, key_ok, now, compact=False, single_day=False):
    """Without a valid key only the embedded page, no substitution rows."""
    full, next_day = view.get_webuntis_url(), view.get_webuntis_url_next_day()
    embed_url = (next_day or full) if compact else (full or next_day)
    result = substitutions.load(view, now, single_day=single_day) if key_ok else substitutions.empty()
    live = result['source'] not in (None, 'unavailable')
    expand = view.substitutions_expand_pages if view.substitutions_expand_pages in (2, 3, 4) else 0
    return {**result, 'embed_url': embed_url or None, 'mode': 'live' if live else 'embed', 'expand_pages': expand}


def _split_side(view, content, key_ok, now):
    if content in ('substitutions', 'webuntis'):
        return {'kind': 'substitutions',
                'data': _substitutions_data(view, key_ok, now, compact=True, single_day=True)}
    if content == 'departures':
        return {'kind': 'departures', 'data': _departures_data(view, now)}
    if content == 'media':
        return {'kind': 'media', 'data': _media_data(view)}
    if content == 'info':
        return {'kind': 'info', 'data': _info_data(view, now)}
    if content == 'map':
        return {'kind': 'map', 'data': _map_data(view)}
    return {'kind': content, 'data': None}


DEFAULT_MAP_CENTER = (53.8699, 10.6892)  # Katharineum


def _map_data(view):
    """The screen loads the vehicles itself (/display/vehicles) every 15 s; here only centre, scale and
    the lines to show (None = all)."""
    lat, lon = parse_map_center(view.map_center) or DEFAULT_MAP_CENTER
    lines = None
    if not view.map_all_lines and view.transit_stops:
        fetched = _fetch_transit(view) or {}
        lines = sorted({line_key(d.get('line')) for s in fetched.get('stations', []) for d in s.get('departures') or []
                        if isinstance(d, dict) and d.get('line')})
    zoom = view.map_zoom if isinstance(view.map_zoom, int) else 15
    return {'center': [lat, lon], 'zoom': max(13, min(17, zoom)), 'lines': lines}


def _split_data(view, key_ok, now):
    percent = view.split_left_percent if isinstance(view.split_left_percent, int) else 50
    return {
        'left': _split_side(view, view.split_left, key_ok, now),
        'right': _split_side(view, view.split_right, key_ok, now),
        'left_percent': max(20, min(80, percent)),
    }


def parse_page_selection(text, count):
    out = []
    for part in (text or '').split(','):
        part = part.strip()
        match = re.fullmatch(r'(\d+)\s*-\s*(\d+)', part)
        if match:
            a, b = sorted((int(match.group(1)), int(match.group(2))))
            numbers = range(a, b + 1)
        elif part.isdigit():
            numbers = [int(part)]
        else:
            continue
        for n in numbers:
            if 1 <= n <= count and n not in out:
                out.append(n)
    return out


def _pdf_page_numbers(view, count, per_screen):
    if view.pdf_mode == 'static':
        start = min(max(1, view.pdf_static_page or 1), count)
        return list(range(start, min(start + per_screen, count + 1)))
    return parse_page_selection(view.pdf_pages, count) or list(range(1, count + 1))


def _motion(media_file):
    """Videos and animated images: the screen plays the file, the page image is the poster."""
    if not media_file.moves or not media_file.file:
        return {}
    return {'motion': media_file.file.url, 'motion_type': 'video' if media_file.kind == 'video' else 'image'}


def _media_data(view):
    per_screen = max(1, min(3, view.pdf_per_screen or 1))
    ids = [i for i in (view.media_items or []) if isinstance(i, int) and not isinstance(i, bool)]
    files = {f.id: f for f in MediaFile.objects.filter(id__in=ids, deleted_at__isnull=True,
                                                       status__in=['ready', 'failed'])
             .prefetch_related('pages')}
    pages = []
    for file_id in ids:
        media_file = files.get(file_id)
        if media_file is None:
            continue
        # A failed re-render keeps the old pages.
        file_pages = list(media_file.pages.all())
        if not file_pages:
            continue
        if media_file.kind == 'pdf':
            numbers = _pdf_page_numbers(view, len(file_pages), per_screen)
            file_pages = [file_pages[n - 1] for n in numbers]
        motion = _motion(media_file)
        pages += [{'url': p.image.url, 'width': p.width, 'height': p.height,
                   'orientation': p.orientation, **motion} for p in file_pages]
    return {'seconds': view.media_seconds, 'per_screen': per_screen, 'pages': pages}


def _upcoming_events(now):
    from veranstaltung.models import Veranstaltung
    upcoming = Veranstaltung.objects.filter(
        status='geplant',
        datum_bis__gte=now,
        datum_von__lte=now + timezone.timedelta(days=7),
    ).order_by('datum_von')[:10]
    events = []
    for v in upcoming:
        is_running = v.effektiv_status == 'laufend' or (
            v.datum_von and v.datum_bis and v.datum_von <= now <= v.datum_bis)
        events.append({
            'id': v.id, 'name': v.titel, 'location': v.ort or '',
            'date_from': _iso(v.datum_von), 'date_until': _iso(v.datum_bis),
            'status': v.status, 'is_running': bool(is_running),
        })
    return events


def _info_data(view, now):
    announcements = []
    if view.show_announcements:
        # Ordered by priority via Announcement.Meta.ordering
        for a in Announcement.objects.filter(is_active=True):
            if (a.active_from and now < a.active_from) or (a.active_until and now > a.active_until):
                continue
            announcements.append({'id': a.id, 'title': a.title, 'text': a.text, 'priority': a.priority,
                                  'active_until': _iso(a.active_until)})
    events = _upcoming_events(now) if (view.show_events or view.show_countdown) else []
    countdown = None
    if view.show_custom_countdown and view.custom_countdown_date and view.custom_countdown_date > now:
        countdown = {'name': view.custom_countdown_name, 'date': _iso(view.custom_countdown_date)}
    elif view.show_countdown:
        upcoming = next((e for e in events if not e['is_running']), None)
        if upcoming:
            countdown = {'name': upcoming['name'], 'date': upcoming['date_from']}
    return {'announcements': announcements,
            'events': events if view.show_events else [],
            'countdown': countdown}


def _rotation_data(view, key_ok, now, single_day):
    items = []
    for item in view.rotation_items or []:
        if not isinstance(item, dict):
            continue
        target = DisplayView.objects.filter(id=item.get('view_id'), deleted_at__isnull=True).first()
        if target is None or target.kind == 'rotation':
            continue
        seconds = item.get('seconds')
        if isinstance(seconds, bool) or not isinstance(seconds, int):
            seconds = 15
        items.append({'seconds': seconds, 'view': _view_object(target, key_ok, now, single_day)})
    return {'items': items}


def _view_data(view, key_ok, now, single_day):
    if view.kind == 'departures':
        return _departures_data(view, now)
    if view.kind == 'substitutions':
        return _substitutions_data(view, key_ok, now, single_day=single_day)
    if view.kind == 'split':
        return _split_data(view, key_ok, now)
    if view.kind == 'media':
        return _media_data(view)
    if view.kind == 'info':
        return _info_data(view, now)
    if view.kind == 'rotation':
        return _rotation_data(view, key_ok, now, single_day)
    return None


def _view_object(view, key_ok, now, single_day=False):
    """`single_day`: the special mode splits the screen, the substitution plan shows one day."""
    qr = None
    if view.show_qr_code and view.qr_code_url:
        qr = {'url': view.qr_code_url, 'label': view.qr_code_label}
    return {
        'id': view.id,
        'kind': view.kind,
        'layout': view.effective_layout(),
        # Media: "Automatisch" picks frame or full screen per page, a chosen layout always applies
        'layout_auto': view.layout == 'auto',
        'page_seconds': view.page_seconds,
        'show_weather': view.show_weather,
        'clock_seconds': view.clock_seconds is not False,
        'weather': _fetch_weather(view),
        'qr': qr,
        'data': _view_data(view, key_ok, now, single_day),
    }


def _mode(screen, view, settings, now):
    """Precedence: emergency > exam > on-air."""
    if settings.emergency_active:
        return {'kind': 'emergency', 'text': settings.emergency_text, 'note': settings.emergency_note,
                'since': _iso(settings.emergency_since)}
    exam = screen.get_active_exam() if screen else None
    # display_mode 'standard' forces nothing: the view stays visible.
    if exam and exam.display_mode in ('fullscreen', 'split'):
        return {'kind': 'exam', 'display': exam.display_mode, 'side': exam.split_side,
                'title': exam.title, 'text': exam.text,
                'active_from': _iso(exam.active_from), 'active_until': _iso(exam.active_until),
                'location': None}
    if settings.on_air_active and screen is not None and screen.on_air_enabled:
        # Outside its own times the screen is only on for on air, so nothing sits beside it.
        display = screen.on_air_display if scheduled_power_state(screen, now) else 'fullscreen'
        return {'kind': 'on_air', 'display': display, 'side': screen.on_air_side,
                'text': settings.on_air_text, 'animation': settings.on_air_animation,
                'show_clock': settings.on_air_show_clock, 'since': _iso(settings.on_air_since)}
    return None


def _screen_object(screen, now, settings):
    return {'slug': screen.slug, 'name': screen.name, 'location': screen.location,
            'scale': screen.scale, 'orientation': screen.orientation,
            'power': compute_power_state(screen, now),
            'scheme': color_scheme.resolve(screen, settings, now)}


def build_payload(screen, view, *, key_ok, now, preview=False):
    """`screen=None, view=None` stands for an unknown screen.

    `preview=True`: the draft always shows, regardless of the screen's power and of emergency,
    exam or on-air."""
    settings = MonitorSettings.load()
    screen_data = _screen_object(screen, now, settings) if screen else None
    if screen_data and preview:
        screen_data['power'] = True
    mode = _mode(screen, view, settings, now) if view and not preview else None
    single_day = bool(mode) and mode.get('display') == 'split'
    return {
        'generated_at': now.isoformat(),
        'reload_requested_at': _iso(screen.reload_requested_at) if screen else None,
        'screen': screen_data,
        'scheme': screen_data['scheme'] if screen_data else color_scheme.resolve(None, settings, now),
        'mode': mode,
        'view': _view_object(view, key_ok, now, single_day) if view else None,
    }


def store_preview(draft: dict, screen_id=None) -> str:
    """The token is the authorization; the draft expires after 10 minutes."""
    token = secrets.token_urlsafe(24)[:32]
    cache.set(PREVIEW_CACHE_PREFIX + token, {'view': draft, 'screen_id': screen_id}, PREVIEW_SECONDS)
    return token


def load_preview(token):
    if not token or not _PREVIEW_TOKEN_RE.match(token):
        return None
    return cache.get(PREVIEW_CACHE_PREFIX + token)


def draft_view(draft: dict) -> DisplayView:
    draft = dict(draft)
    view_id = draft.pop('id', None)
    view = None
    if view_id:
        view = DisplayView.objects.filter(id=view_id, deleted_at__isnull=True).first()
    if view is None:
        view = DisplayView(name='Vorschau')
    transit_before, disruptions_before = transit_fetch_args(view), disruption_cache_args(view)
    for key, value in draft.items():
        if value is None and key not in _NULLABLE_DRAFT_FIELDS:
            continue
        setattr(view, key, value)
    # Changed stops or filters: the saved view's cache does not fit the draft
    if transit_fetch_args(view) != transit_before:
        view.transit_cache_at = None
    if disruption_cache_args(view) != disruptions_before:
        view.transit_disruption_cache_at = None
    view._preview = True
    return view
