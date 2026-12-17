import io
import logging
import shutil
import subprocess
import threading
import uuid

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import close_old_connections, connection, transaction

from . import push
from .models import MediaFile, MediaPage

logger = logging.getLogger(__name__)

MAX_PAGES = 50
MAX_BYTES = 50 * 1024 * 1024
LONG_EDGE = 3840
WEBP_QUALITY = 90
VIDEO_TYPES = {'.mp4': 'video/mp4', '.webm': 'video/webm'}
FFMPEG_TIMEOUT = 60
MAX_POSTER_BYTES = 10 * 1024 * 1024


def _orientation(width, height):
    return 'portrait' if height > width else 'landscape'


def _store_page(media_file, index, image):
    buf = io.BytesIO()
    image.convert('RGB').save(buf, format='WEBP', quality=WEBP_QUALITY)
    name = default_storage.save(
        f'monitor/pages/{media_file.id}-{index}-{uuid.uuid4().hex[:8]}.webp',
        ContentFile(buf.getvalue()))
    return {
        'image': name, 'width': image.width, 'height': image.height,
        'orientation': _orientation(image.width, image.height),
    }


def _iter_pdf(media_file):
    """One page at a time to bound memory; checks run before the first render."""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(media_file.file.path)
    try:
        count = len(pdf)
        if count > MAX_PAGES:
            raise ValueError(f'PDF hat {count} Seiten, erlaubt sind höchstens {MAX_PAGES}.')
        if count == 0:
            raise ValueError('PDF enthält keine Seiten.')
        for i in range(count):
            page = pdf[i]
            bitmap = None
            try:
                w, h = page.get_size()
                bitmap = page.render(scale=LONG_EDGE / max(w, h))
                yield bitmap.to_pil()
            finally:
                if bitmap is not None:
                    bitmap.close()
                page.close()
    finally:
        pdf.close()


def _fit(img):
    from PIL import Image

    if max(img.size) > LONG_EDGE:
        img.thumbnail((LONG_EDGE, LONG_EDGE), Image.LANCZOS)
    return img


def _iter_image(media_file, state):
    from PIL import Image, ImageOps

    with Image.open(media_file.file.path) as src:
        # GIF/WebP with several frames: the screen shows the file itself, the page is the poster
        state['animated'] = bool(getattr(src, 'is_animated', False))
        img = ImageOps.exif_transpose(src)
        img.load()
    yield _fit(img)


def _poster_from_bytes(data):
    from PIL import Image

    with Image.open(io.BytesIO(data)) as src:
        img = src.copy()
    return _fit(img)


def _poster_from_ffmpeg(path):
    """First frame of a video; only when the browser sent no poster (upload over the API)."""
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        raise ValueError('Vorschaubild fehlt (im Admin hochladen oder ffmpeg auf dem Server installieren).')
    try:
        out = subprocess.run(
            [ffmpeg, '-v', 'error', '-i', path, '-frames:v', '1', '-f', 'image2pipe', '-c:v', 'png', '-'],
            capture_output=True, timeout=FFMPEG_TIMEOUT, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        raise ValueError('Video nicht lesbar.')
    if not out:
        raise ValueError('Video nicht lesbar.')
    return _poster_from_bytes(out)


def _iter_video(media_file, poster):
    yield _poster_from_bytes(poster) if poster else _poster_from_ffmpeg(media_file.file.path)


def _delete_stored(names):
    for name in names:
        try:
            default_storage.delete(name)
        except Exception:  # cleanup must never break the flow
            logger.warning('Seitenbild %s konnte nicht gelöscht werden', name)


def render_file(media_file, poster=None):
    """poster: first frame of a video as image bytes (the admin sends it). Old pages are deleted from storage only after a successful swap (transaction) and after the
    commit; on an error they stay unchanged."""
    media_file = MediaFile.objects.get(pk=media_file.pk)
    staged = []
    state = {'animated': False}
    try:
        if media_file.kind == 'pdf':
            source = _iter_pdf(media_file)
        elif media_file.kind == 'video':
            source = _iter_video(media_file, poster)
        else:
            source = _iter_image(media_file, state)
        for index, image in enumerate(source):
            try:
                staged.append(_store_page(media_file, index, image))
            finally:
                image.close()
        with transaction.atomic():
            old_names = [p.image.name for p in media_file.pages.all()]
            media_file.pages.all().delete()
            MediaPage.objects.bulk_create([
                MediaPage(file=media_file, index=i, **data) for i, data in enumerate(staged)])
            MediaFile.objects.filter(pk=media_file.pk).update(
                status='ready', page_count=len(staged), error='', animated=state['animated'])
            transaction.on_commit(lambda: _delete_stored(old_names))
            push.notify_changed_on_commit()
    except Exception as exc:  # broken files must not get stuck in 'processing'
        logger.warning('Umwandlung von MediaFile %s fehlgeschlagen: %s', media_file.pk, exc)
        _delete_stored([d['image'] for d in staged])
        if isinstance(exc, ValueError):
            message = str(exc)
        else:
            message = 'Datei nicht lesbar.'
        # Old pages stay; page_count belongs to them and is left alone.
        MediaFile.objects.filter(pk=media_file.pk).update(status='failed', error=message)
        push.notify_changed_on_commit()


def _render_in_thread(media_file_id):
    try:
        media_file = MediaFile.objects.filter(pk=media_file_id).first()
        if media_file:
            render_file(media_file)
    finally:
        connection.close()


def render_async(media_file_id):
    """Background thread with its own DB connection."""
    close_old_connections()
    threading.Thread(target=_render_in_thread, args=(media_file_id,), daemon=True).start()
