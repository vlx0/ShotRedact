"""Poll selected folders and wait for complete image writes."""
import os
from pathlib import Path

from .images import SUFFIXES, analyze, fingerprint, save_copy

MAX_FOLDER_ENTRIES = 20_000
POLL = 1.2
MAX_READ_RETRIES = 3


class Settler:
    def __init__(self):
        self.baseline = None
        self.pending = {}
        self.retries = {}

    def update(self, current):
        if self.baseline is None:
            self.baseline = current
            return []
        ready = [(path, stamp) for path, stamp in self.pending.items() if current.get(path) == stamp]
        changes = {path: stamp for path, stamp in current.items() if self.baseline.get(path) != stamp}
        self.pending = changes
        self.baseline = current
        self.retries = {path: count for path, count in self.retries.items()
                        if current.get(path) is not None and path not in changes}
        return ready

    def retry(self, path, stamp):
        count = self.retries.get(path, 0)
        if count >= MAX_READ_RETRIES:
            return False
        self.retries[path] = count + 1
        self.pending[path] = stamp
        return True


def snapshot(folder, stop):
    files = {}
    with os.scandir(folder) as entries:
        for count, entry in enumerate(entries, 1):
            if stop.is_set():
                break
            if count > MAX_FOLDER_ENTRIES:
                raise ValueError('В папке больше 20 000 элементов.')
            path = Path(entry.path)
            if path.suffix.lower() in SUFFIXES and entry.is_file(follow_symlinks=False):
                try:
                    # DirEntry.stat on Windows can omit the file ID returned by fstat.
                    files[path] = fingerprint(os.stat(path, follow_symlinks=False))
                except FileNotFoundError:
                    pass
    return files


def watch(folders, output, selected, language, mode, stop, report):
    states = {folder: Settler() for folder in folders}
    unavailable = {}
    first_pass = True
    while not stop.is_set():
        ready = []
        for folder, state in states.items():
            if stop.is_set():
                return
            try:
                ready.extend((state, path, stamp) for path, stamp in state.update(snapshot(folder, stop)))
            except (OSError, ValueError) as error:
                if unavailable.get(folder) != str(error):
                    report(folder, f'Папка недоступна: {error}', None)
                unavailable[folder] = str(error)
            else:
                unavailable.pop(folder, None)
        if first_pass:
            first_pass = False
            report(None, f'Наблюдение включено · папок: {len(states) - len(unavailable)}/{len(states)}', None)
        for state, path, stamp in ready:
            if stop.is_set():
                return
            try:
                try:
                    analysis = analyze(path, selected, language, stop, expected=stamp)
                except PermissionError:
                    if state.retry(path, stamp):
                        continue
                    raise
                if fingerprint(path.stat()) != stamp:
                    continue  # Revisit the replacement on the next filesystem pass.
                dest = save_copy(path, output, analysis.image, analysis.marks, mode, stop)
                suffix = f' · {analysis.warning}' if analysis.warning else ''
                if dest is not None:
                    report(path, f'Сохранено · областей: {len(analysis.marks)}{suffix}', dest)
                elif not stop.is_set():
                    report(path, 'Совпадений не найдено' + suffix, None)
            except Exception as error:
                report(path, f'Ошибка: {error}', None)
            state.retries.pop(path, None)
        stop.wait(POLL)
