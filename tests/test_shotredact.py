from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from PIL import Image

from shotredact.detect import Mark, Word, detect
from shotredact.images import load_image, save_copy
from shotredact.watch import Settler, snapshot, watch


def line(*words):
    return [Word(word, (index * 40, 10, index * 40 + 30, 35)) for index, word in enumerate(words)]


class ShotRedactTests(unittest.TestCase):
    def test_separated_phone_extension_and_order_number(self):
        words = line('Тел.:', '+7', '(900)', '123‑45‑67', 'доб.', '42', 'Заказ:', '2025550148')
        self.assertEqual(detect([words], {'phone'}), [Mark('phone', (40, 10, 230, 35))])

    def test_categories_split_name_and_address_stops_at_next_label(self):
        words = line('ФИО:', 'Иванов', 'Иван', 'Адрес:', 'ул.', 'Садовая,', '12', 'Сумма:', '100')
        self.assertEqual(detect([words], {'last'}), [Mark('last', (40, 10, 70, 35))])
        self.assertEqual(detect([words], {'first'}), [Mark('first', (80, 10, 110, 35))])
        self.assertEqual(detect([words], {'address'}), [Mark('address', (120, 10, 270, 35))])

    def test_fills_and_saves_safe_copy_without_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'image.png'
            image = Image.new('RGB', (64, 64), 'white')
            image.save(source)
            before = source.read_bytes()
            marks = [Mark('phone', (2, 3, 18, 19))]
            stop = threading.Event()
            first = save_copy(source, root, image, marks, 'Заливка', stop)
            second = save_copy(source, root, image, marks, 'Заливка', stop)
            self.assertNotEqual(first, second)
            self.assertEqual(source.read_bytes(), before)
            with Image.open(first) as result:
                self.assertEqual(result.getpixel((2, 3)), (0, 0, 0))
                self.assertEqual(result.getpixel((18, 19)), (255, 255, 255))
            stop.set()
            self.assertIsNone(save_copy(source, root, image, marks, 'Заливка', stop))

    def test_watcher_waits_for_stability_and_skips_old_files(self):
        state = Settler()
        self.assertEqual(state.update({'old': 1}), [])
        self.assertEqual(state.update({'old': 1, 'new': 2}), [])
        self.assertEqual(state.update({'old': 1, 'new': 3}), [])
        self.assertEqual(state.update({'old': 1, 'new': 3}), [('new', 3)])
        self.assertEqual(state.update({'old': 1, 'new': 3}), [])

    def test_snapshot_stamp_matches_open_file_on_windows(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'image.png'
            Image.new('RGB', (32, 32), 'white').save(path)
            stamp = snapshot(root, threading.Event())[path]
            with load_image(path, expected=stamp) as image:
                self.assertEqual(image.size, (32, 32))

    def test_multiline_address_stops_before_next_field(self):
        result = detect([line('Адрес:'), line('Москва,', 'Садовая,'), line('д.', '12', 'кв.', '7'),
                         line('Сумма:', '100')], {'address'})
        self.assertIn(Mark('address', (0, 10, 70, 35)), result)
        self.assertIn(Mark('address', (0, 10, 150, 35)), result)
        self.assertEqual(len(result), 3)

    def test_email_and_handle_do_not_leak_into_other_categories(self):
        words = line('Email', 'address:', 'John', '@', 'example', '.', 'test', 'Login:', '@demo_name')
        self.assertEqual(detect([words], {'email', 'handle', 'first', 'last', 'address'}),
                         [Mark('email', (80, 10, 270, 35)), Mark('handle', (320, 10, 350, 35))])

    def test_cards_documents_and_birth_date_use_context(self):
        items = [
            line('Номер', 'карты:', '4111', '1111', '1111', '1111'),
            line('Паспорт:', '12', '34', '№', '567890'),
            line('Дата', 'рождения:', '01.02.1990'),
            line('Заказ:', '2222', '3333', '4444', '5555'),
            line('Дата:', '01.02.1990'),
        ]
        found = detect(items, {'card', 'document', 'birth', 'phone'})
        self.assertEqual(found, [Mark('card', (80, 10, 230, 35)),
                                 Mark('document', (40, 10, 190, 35)),
                                 Mark('birth', (80, 10, 110, 35))])
        self.assertEqual(detect(items, {'phone'}), [])

    def test_electronic_address_label_cannot_start_postal_redaction(self):
        self.assertEqual(detect([line('Email', 'address:'), line('Total', '100')], {'address'}), [])
        words = line('Электронный', 'адрес:', 'demo@example.test')
        self.assertEqual(detect([words], {'address', 'email'}), [Mark('email', (80, 10, 110, 35))])

    def test_document_and_birth_date_on_line_after_label(self):
        items = [line('Паспорт:'), line('12', '34', '567890'),
                 line('Дата', 'рождения:'), line('01.02.1990'), line('Заказ:', '34')]
        self.assertEqual(detect(items, {'document', 'birth', 'phone'}),
                         [Mark('document', (0, 10, 110, 35)), Mark('birth', (0, 10, 30, 35))])
        self.assertEqual(detect(items, {'phone'}), [])

    def test_labeled_split_nickname_covers_both_tokens(self):
        self.assertEqual(detect([line('Username:', '@demo', 'name')], {'handle'}),
                         [Mark('handle', (40, 10, 110, 35))])

    def test_watch_retries_locked_file_without_timestamp_change(self):
        from shotredact.images import Analysis

        root = Path('inbox')
        path = root / 'new.png'
        stamp = (1, 500, 1)
        stop = threading.Event()
        image = Image.new('RGB', (10, 10), 'white')
        analysis = Analysis(image, [Mark('phone', (0, 0, 3, 3))])
        found = iter([{}, {path: stamp}, {path: stamp}, {path: stamp}])
        reports = []

        def report(path, status, destination):
            reports.append((path, status, destination))
            if destination:
                stop.set()

        with patch('shotredact.watch.POLL', 0), patch('shotredact.watch.snapshot', side_effect=lambda *_: next(found)), \
                patch('shotredact.watch.analyze', side_effect=[PermissionError('locked'), analysis]) as read, \
                patch('shotredact.watch.fingerprint', return_value=stamp), patch.object(Path, 'stat'), \
                patch('shotredact.watch.save_copy', return_value=Path('out/redacted.png')) as save:
            watch([root], Path('out'), {'phone'}, 'EN', 'Заливка', stop, report)
        self.assertEqual(read.call_count, 2)
        save.assert_called_once()
        self.assertEqual(len(reports), 2)  # Started, then saved.

    def test_retry_limit_and_replaced_file(self):
        state = Settler()
        state.update({'file': 1})
        state.update({'file': 2})
        for _ in range(3):
            self.assertEqual(state.update({'file': 2}), [('file', 2)])
            self.assertTrue(state.retry('file', 2))
        self.assertEqual(state.update({'file': 2}), [('file', 2)])
        self.assertFalse(state.retry('file', 2))
        self.assertEqual(state.update({'file': 3}), [])
        self.assertEqual(state.update({'file': 3}), [('file', 3)])
        self.assertTrue(state.retry('file', 3))
