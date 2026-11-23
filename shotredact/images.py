"""Read images, locate personal details, and save flattened copies."""
import asyncio
from dataclasses import dataclass
import math
import os
from pathlib import Path
import tempfile

from PIL import Image, ImageFilter, ImageOps

from .detect import Mark, Word, detect

SUFFIXES = {'.png', '.jpg', '.jpeg', '.bmp', '.webp', '.gif', '.tif', '.tiff', '.avif', '.heic', '.heif'}
MAX_PIXELS = 40_000_000


@dataclass
class Analysis:
    image: Image.Image
    marks: list
    warning: str = ''
    preview: Image.Image | None = None


def fingerprint(info):
    return info.st_ino, info.st_size, info.st_mtime_ns


def load_image(path, expected=None):
    with Path(path).open('rb') as stream, Image.open(stream) as image:
        stamp = fingerprint(os.fstat(stream.fileno()))
        if expected is not None and expected != stamp:
            raise ValueError('Файл ещё меняется.')
        if not 0 < image.width * image.height <= MAX_PIXELS:
            raise ValueError('Изображение больше 40 мегапикселей.')
        if getattr(image, 'n_frames', 1) != 1:
            raise ValueError('Изображение содержит несколько кадров.')
        ImageOps.exif_transpose(image, in_place=True)
        pixels = image.convert('RGBA')
        result = Image.new('RGB', image.size, 'white')
        result.paste(pixels, mask=pixels.getchannel('A'))
        if fingerprint(os.fstat(stream.fileno())) != stamp:
            raise ValueError('Файл изменился во время чтения.')
        return result


async def recognize(image, selected, language, stop):
    from winocr import OcrEngine, Language, recognize_pil

    requested = ('ru', 'en') if language == 'RU + EN' else (language[:2].lower(),)
    available = [lang for lang in requested if OcrEngine.is_language_supported(Language(lang))]
    if not available:
        raise ValueError('Установите компонент OCR для выбранного языка в настройках Windows.')
    limit = min(int(OcrEngine.max_image_dimension), 2400)
    scale = min(limit / max(image.size), max(1, 850 / max(image.size)))
    scaled = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))),
                          Image.Resampling.LANCZOS)
    sx, sy = image.width / scaled.width, image.height / scaled.height
    marks = []
    errors = []
    successes = 0
    for lang in available:
        if stop.is_set():
            break
        try:
            result = await asyncio.wait_for(recognize_pil(scaled, lang), timeout=30)
        except (OSError, RuntimeError, TimeoutError) as error:
            errors.append(f'{lang.upper()}: {error}')
            continue
        successes += 1
        lines = []
        for line in result.lines:
            words = []
            for word in line.words:
                rect = word.bounding_rect
                pad = max(2, math.ceil(rect.height * 0.14))
                box = (max(0, int((rect.x - pad) * sx)), max(0, int((rect.y - pad) * sy)),
                       min(image.width, math.ceil((rect.x + rect.width + pad) * sx)),
                       min(image.height, math.ceil((rect.y + rect.height + pad) * sy)))
                if box[0] < box[2] and box[1] < box[3]:
                    words.append(Word(word.text, box))
            if words:
                lines.append(words)
        marks.extend(detect(lines, selected))
    if not successes and not stop.is_set():
        raise ValueError('Распознавание не завершилось. ' + ' '.join(errors))
    missing = [lang.upper() for lang in requested if lang not in available]
    warning = f'В Windows нет OCR: {", ".join(missing)}.' if missing else ''
    if errors:
        warning += ' Один из языков не распознан.'
    return merge_marks(marks), warning.strip()


def merge_marks(marks):
    result = []
    for mark in marks:
        # The two language passes can find almost identical boxes.
        for index, previous in enumerate(result):
            if previous.category != mark.category:
                continue
            a, b = previous.box, mark.box
            width = max(0, min(a[2], b[2]) - max(a[0], b[0]))
            height = max(0, min(a[3], b[3]) - max(a[1], b[1]))
            area = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
            if width * height >= 0.75 * area:
                result[index] = Mark(mark.category, (min(a[0], b[0]), min(a[1], b[1]),
                                                     max(a[2], b[2]), max(a[3], b[3])))
                break
        else:
            result.append(mark)
    return result


def analyze(path, selected, language, stop, expected=None, manual=False):
    image = load_image(path, expected)
    preview = None
    if manual:
        preview = image.copy()
        preview.thumbnail((1440, 1440), Image.Resampling.LANCZOS)
    if not selected or stop.is_set():
        return Analysis(image, [], preview=preview)
    try:
        marks, warning = asyncio.run(recognize(image, selected, language, stop))
    except Exception as error:
        if not manual:
            raise
        return Analysis(image, [], f'OCR: {error}', preview)
    return Analysis(image, marks, warning, preview)


def apply_marks(image, marks, mode):
    result = image.copy()
    for mark in marks:
        x1, y1, x2, y2 = mark.box
        if mode == 'Размытие':
            radius = max(7, min(y2 - y1, x2 - x1) / 3)
            patch = image.crop(mark.box).filter(ImageFilter.GaussianBlur(radius))
            result.paste(patch, (x1, y1))
        else:
            result.paste((0, 0, 0), mark.box)
    return result


def save_copy(source, folder, image, marks, mode, stop):
    if not marks or stop.is_set():
        return None
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    output = apply_marks(image, marks, mode)
    output.info.clear()
    with tempfile.TemporaryDirectory(dir=folder, prefix='.shotredact-') as tmp:
        pending = Path(tmp) / 'output.png'
        output.save(pending, format='PNG', compress_level=3)
        base = Path(source).stem[:95] + '-redacted'
        for attempt in range(10000):
            if stop.is_set():
                return None
            suffix = f' ({attempt})' if attempt else ''
            dest = folder / f'{base}{suffix}.png'
            try:
                os.rename(pending, dest)
            except FileExistsError:
                continue
            return dest
    raise OSError('Не удалось выбрать свободное имя копии.')
