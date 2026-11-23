import gc
from pathlib import Path
import tempfile
from threading import Event
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from shotredact.detect import Mark
from shotredact.images import Analysis, apply_marks
from shotredact.ui import App


class EditorUiTests(unittest.TestCase):
    def setUp(self):
        self.app = App()
        self.app.attributes('-alpha', 0)
        self.app.geometry('860x740')
        self.app.update()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def tearDown(self):
        self.app.close()
        del self.app
        gc.collect()

    def wait(self, condition):
        end = time.monotonic() + 4
        while not condition() and time.monotonic() < end:
            self.app.update()
            time.sleep(.01)
        self.assertTrue(condition())

    def load(self, image, marks):
        with patch('shotredact.ui.analyze', return_value=Analysis(image, marks)):
            self.app.open_image(self.root / 'source.png')
            self.wait(lambda: self.app.display is not None)

    def test_delete_during_drag_does_not_touch_another_mask(self):
        email = Mark('email', (20, 20, 60, 60))
        birth = Mark('birth', (65, 65, 90, 90))
        self.load(Image.new('RGB', (100, 100), 'white'), [email, birth])
        app = self.app
        x1, y1, x2, y2 = app.display.screen_box(email.box)
        start = SimpleNamespace(x=int((x1 + x2) / 2), y=int((y1 + y2) / 2))
        app.drag_start(start)
        self.assertEqual(app.active_mask, 0)
        app.delete_mask()
        app.drag_end(SimpleNamespace(x=start.x + 15, y=start.y + 18))
        self.assertEqual(app.masks, [birth])
        app.undo()
        self.assertEqual(app.masks, [email, birth])

    def test_first_zoom_after_window_grows(self):
        app = self.app
        self.load(Image.new('RGB', (3500, 2300), 'white'), [])
        app.zoom_by(1.1)
        self.wait(lambda: app.draw_id is None)
        app.geometry('1400x950')
        app.update()
        self.wait(lambda: app.draw_id is None)
        before = int(app.zoom_caption.get().rstrip('%'))
        app.zoom_by(1.4)
        self.wait(lambda: app.draw_id is None)
        self.assertGreater(int(app.zoom_caption.get().rstrip('%')), before)

    def test_blur_matches_reopened_png_at_viewport_edge(self):
        app = self.app
        source = Image.new('RGB', (1600, 1200), 'white')
        ImageDraw.Draw(source).rectangle((425, 100, 570, 1100), fill='black')
        self.load(source, [Mark('manual', (400, 80, 1300, 1120))])
        app.mode.set('Размытие')
        app.change_mode()
        app.zoom = 1
        app.center = (800, 600)
        self.wait(lambda: app.draw_id is None and not getattr(app, 'blur_pending', False) and app.photo is not None)
        x, y = 40, app.canvas.winfo_height() // 2
        original_xy = tuple(map(int, app.display.point(x, y)))
        expected = app.tk.call(str(app.photo), 'get', x, y)
        app.output.set(str(self.root))
        app.save_manual()
        self.wait(lambda: not app.manual_busy)
        with Image.open(self.root / 'source-redacted.png') as result:
            self.assertEqual(result.getpixel(original_xy), tuple(expected))
            self.assertLess(result.getpixel(original_xy)[0], 250)

    def test_pending_blur_preserves_preview_and_active_drag(self):
        app = self.app
        image = Image.new('RGB', (200, 160), 'white')
        self.load(image, [Mark('email', (20, 20, 55, 45))])
        started, release = Event(), Event()

        def delayed(source, marks, mode):
            started.set()
            if not release.wait(3):
                raise TimeoutError
            return apply_marks(source, marks, mode)

        try:
            with patch('shotredact.ui.apply_marks', side_effect=delayed):
                app.mode.set('Размытие')
                app.change_mode()
                self.wait(started.is_set)
                self.assertIsNotNone(app.photo)
                self.assertTrue(app.canvas.find_withtag('preview-notice'))
                self.assertEqual(tuple(app.tk.call(str(app.photo), 'get', 35, 35)), (0, 0, 0))
                left, top = app.display.origin
                start = SimpleNamespace(x=left + 80, y=top + 70)
                end = SimpleNamespace(x=left + 120, y=top + 110)
                app.drag_start(start)
                app.drag_update(end)
                self.assertTrue(app.canvas.find_withtag('draft'))
                release.set()
                self.wait(lambda: not app.blur_pending and app.draw_id is None)
                self.assertTrue(app.canvas.find_withtag('draft'))
                self.assertFalse(app.canvas.find_withtag('preview-notice'))
                app.drag_end(end)
                self.assertEqual(app.masks[-1], Mark('manual', (80, 70, 120, 110)))
        finally:
            release.set()
