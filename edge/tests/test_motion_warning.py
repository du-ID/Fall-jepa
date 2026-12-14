import unittest
from unittest.mock import patch
import numpy as np

import edge.runtime
from fall_jepa.warning import DescentWarning
from fall_jepa.overlay import OverlayPolicy, OverlayState, draw_overlay


class MotionWarningTests(unittest.TestCase):
    def setUp(self):
        self.rule = DescentWarning()
        self.image = np.zeros((160, 200, 3), np.uint8)
        self.person = dict(person_track_id=7, person_present=True, person_bbox=(.2, .1, .5, .9))

    def simulate(self, *, camera=(0., 0.), torso=(0., 0.), feet=(0., 0.)):
        field = np.zeros((160, 200, 2), np.float32) + np.array(camera, np.float32)
        field[25:95, 45:95] += np.array(torso, np.float32)
        field[100:143, 45:95] += np.array(feet, np.float32)
        with patch('fall_jepa.warning.cv2.calcOpticalFlowFarneback', return_value=field) as flow:
            states = []
            for i in range(6):
                flow.return_value = field.copy()
                states.append(self.rule.update(self.image, i/8, self.person)['trend_level'])
        return states

    def test_persistent_unbalanced_descent_precedes_confirmation(self):
        levels = self.simulate(torso=(2., 4.), feet=(1.6, 0.))
        self.assertNotIn('EARLY WARNING', levels[:2])
        self.assertIn('EARLY WARNING', levels)
        self.assertEqual(self.rule.update(self.image, .75, {**self.person, 'person_present': False})['trend_level'], '')
        self.assertEqual(self.rule.update(self.image, 1., {**self.person, 'person_track_id': 9})['trend_level'], '')

    def test_global_camera_motion_or_pure_horizontal_walk_cannot_trigger(self):
        self.assertFalse(any(self.simulate(camera=(2., 4.))))
        self.rule.clear()
        self.assertFalse(any(self.simulate(torso=(4., 0.), feet=(4., 0.))))

    def test_alert_values_remain_raw_and_panel_stays_fixed(self):
        row = dict(timestamp=1., observation_time=1., body_box=(.6,.3,.8,.85), track_id=7,
                   current_probability=.02, future_probability=.01, trend_level='EARLY WARNING',
                   trend_reason='Sustained upper-body descent')
        state = OverlayPolicy().update(row, 1.)
        self.assertEqual((state.status, state.warning_source, state.future_probability), ('EARLY WARNING','motion',.01))
        for shape in [(720,1280), (360,640), (240,320)]:
            images = []
            for left in (.05,.75):
                sample = OverlayState('MONITORING','',track_id=7,body_box=(left,.85,min(.99,left+.18),.99))
                frame = np.zeros((*shape,3),np.uint8)
                images.append(draw_overlay(frame, sample))
                self.assertFalse(frame.any())
            height, width = shape
            np.testing.assert_array_equal(images[0][:height // 2], images[1][:height // 2])
            self.assertTrue(images[0][:height // 2, :width // 2].any())
            self.assertFalse(images[0][:height // 2, width * 9 // 10:].any())
            self.assertFalse(np.array_equal(images[0], images[1]))


if __name__ == '__main__':
    unittest.main()
