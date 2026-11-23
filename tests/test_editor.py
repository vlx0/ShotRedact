import unittest

from PIL import Image

from shotredact.detect import Mark
from shotredact.editor import dragged_box, make_view, render_tile


class EditorTests(unittest.TestCase):
    def test_zoomed_preview_draws_only_the_visible_tile(self):
        image = Image.new('RGB', (2000, 1000), 'white')
        view = make_view(image.size, (300, 200), 2, (770, 410))
        self.assertEqual(view.point(150, 100), (770, 410))
        marks = [Mark('email', (700, 389, 810, 430)), Mark('phone', (1200, 389, 1250, 430))]
        tile, origin = render_tile(image, view, marks)
        self.assertEqual((tile.size, origin), ((300, 200), (0, 0)))
        self.assertEqual(tile.getpixel((150, 100)), (0, 0, 0))
        self.assertEqual(tile.getpixel((150, 180)), (255, 255, 255))
        self.assertEqual(marks[1].box, (1200, 389, 1250, 430))

    def test_resize_and_move_keep_full_image_coordinates(self):
        original = (20, 40, 500, 150)
        self.assertEqual(dragged_box('resize', (500, 150), (650.01, 200.1), original, 'es', (900, 300)),
                         (20, 40, 651, 201))
        self.assertEqual(dragged_box('move', (300, 80), (0, 0), original, None, (900, 300)),
                         (0, 0, 480, 110))
        self.assertEqual(dragged_box('new', (100.8, 100.4), (10.01, 20.7), None, None, (900, 300)),
                         (10, 20, 101, 101))
