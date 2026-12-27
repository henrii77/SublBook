import unittest
from unittest.mock import Mock, patch

from editor import pointer


class Pointer(unittest.TestCase):
    def test_native_reader_uses_only_the_primary_button(self):
        read = Mock(side_effect=[True, False, OSError()])
        with patch.object(pointer, "_button_reader", return_value=read):
            self.assertTrue(pointer.primary_button_down())
            read.assert_called_once_with(0, 0)
            self.assertFalse(pointer.primary_button_down())
            self.assertFalse(pointer.primary_button_down())

    def test_other_platforms_and_missing_framework_use_timer(self):
        for platform in ("linux", "darwin"):
            with (
                self.subTest(platform=platform),
                patch.object(pointer.sys, "platform", platform),
                patch("ctypes.CDLL", side_effect=OSError()) as load,
            ):
                pointer._button_reader.cache_clear()
                self.addCleanup(pointer._button_reader.cache_clear)
                self.assertFalse(pointer.primary_button_down())
                self.assertFalse(pointer.primary_button_down())
                self.assertEqual(load.call_count, int(platform == "darwin"))
