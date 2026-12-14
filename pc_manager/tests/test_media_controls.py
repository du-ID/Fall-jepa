"""Verify native seek gestures and clipboard completion feedback."""

import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from pc_manager.ui.clipboard import CopyButton
from pc_manager.ui.media import SeekSlider, VideoPanel
from pc_manager.ui import theme


class MediaControlsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["native-media-controls", "-platform", "offscreen"])

    def test_seek_drag_preview_commits_on_release_and_keyboard_clamps(self):
        slider = SeekSlider()
        self.addCleanup(slider.close)
        slider.resize(300, 46)
        slider.setRange(0, 60_000)
        slider.show()
        committed, previews = [], []
        slider.seekRequested.connect(committed.append)
        slider.previewPositionChanged.connect(previews.append)
        QTest.mouseMove(slider, QPoint(150, 34))
        self.assertEqual(slider.preview_position, 30_000)
        self.assertEqual(committed, [])
        QTest.mousePress(slider, Qt.MouseButton.LeftButton, pos=QPoint(80, 34))
        QTest.mouseMove(slider, QPoint(220, 34))
        self.assertTrue(slider.isSliderDown())
        self.assertEqual(previews[-1], 45_000)
        self.assertEqual(committed, [])
        QTest.mouseRelease(slider, Qt.MouseButton.LeftButton, pos=QPoint(220, 34))
        self.assertEqual(committed, [45_000])
        self.assertFalse(slider.isSliderDown())
        QTest.keyClick(slider, Qt.Key.Key_End)
        QTest.keyClick(slider, Qt.Key.Key_Right)
        QTest.keyClick(slider, Qt.Key.Key_Left)
        QTest.keyClick(slider, Qt.Key.Key_Home)
        QTest.keyClick(slider, Qt.Key.Key_Left)
        self.assertEqual(committed[-5:], [60_000, 60_000, 55_000, 0, 0])
        slider.setEnabled(False)
        self.assertIsNone(slider.preview_position)
        count = len(committed)
        QTest.keyClick(slider, Qt.Key.Key_End)
        self.assertEqual(len(committed), count)

    def test_player_progress_preserves_drag_preview_and_error_disables_controls(self):
        media = VideoPanel()
        self.addCleanup(media.widget.close)
        media.player = Mock()
        media.player.duration.return_value = 60_000
        media.player.position.return_value = 10_000
        media.player.isSeekable.return_value = True
        media.player.mediaStatus.return_value = QMediaPlayer.MediaStatus.BufferedMedia
        media.player.playbackState.return_value = QMediaPlayer.PlaybackState.PlayingState
        media.update_state(QMediaPlayer.MediaStatus.BufferedMedia)
        self.assertTrue(media.slider.isEnabled())
        self.assertEqual(media.toggle.text(), "暂停")
        media.slider.setSliderDown(True)
        media.slider.setSliderPosition(42_000)
        media.preview_position(42_000)
        media.update_progress()
        self.assertEqual(media.clock.text(), "00:42 / 01:00")
        self.assertEqual(media.slider.sliderPosition(), 42_000)
        media.slider.setSliderDown(False)
        media.seek_to(90_000)
        media.player.setPosition.assert_called_once_with(60_000)
        media.report_error(QMediaPlayer.Error.NetworkError, "unavailable")
        media.update_progress()
        self.assertFalse(media.slider.isEnabled())
        self.assertFalse(media.toggle.isEnabled())
        media.player.play.reset_mock()
        media.toggle_playback()
        media.player.play.assert_not_called()
        self.assertEqual(media.format_time(3_601_000), "1:00:01")

    def test_copy_done_only_after_clipboard_confirmation_and_resets(self):
        copy = CopyButton("复制地址", lambda: "https://test.invalid/&守衡")
        self.addCleanup(copy.close)
        copied, failures = [], []
        copy.copied.connect(lambda: copied.append(True))
        copy.failed.connect(lambda: failures.append(True))
        with patch("pc_manager.ui.clipboard.copy_text", return_value=False):
            copy.click()
        self.assertEqual(copy.text(), "复制地址")
        self.assertEqual((copied, failures), ([], [True]))
        original = self.app.clipboard().text()
        self.addCleanup(self.app.clipboard().setText, original)
        copy.click()
        self.assertEqual(self.app.clipboard().text(), "https://test.invalid/&守衡")
        self.assertEqual(copy.text(), "已复制")
        self.assertTrue(copy.reset_timer.isActive())
        copy.click()
        self.assertEqual(copied, [True, True])
        QTest.qWait(copy.reset_timer.interval() + 80)
        self.assertEqual(copy.text(), "复制地址")
        self.assertFalse(copy.reset_timer.isActive())

    def test_destroyed_seek_slider_disconnects_theme_updates(self):
        slider = SeekSlider()
        slider.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        with patch("sys.excepthook") as errors:
            theme.theme_state.changed.emit("dark")
        errors.assert_not_called()


if __name__ == "__main__":
    unittest.main()
