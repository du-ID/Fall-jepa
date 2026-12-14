import os
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import numpy as np

from edge.config import SourceConfig
from edge.risk import LocalWarningUpdate, RiskUpdate
from edge.runtime import Prediction
from edge.vision import OverlayPolicy, OverlayState, PreviewOverlay, fresh_display_state

try:
    from PySide6.QtWidgets import QApplication
    from edge.ui import MonitorPage
except ImportError:
    QApplication = None


class SharedDisplayTests(unittest.TestCase):
    def test_confirmed_person_has_track_path_then_eight_step_model_path_at_low_risk(self):
        preview = PreviewOverlay()
        path = tuple((.3 + i*.01, .5) for i in range(1, 9))
        origin = (.3, .5)
        row = dict(observation_time=1., timestamp=1., track_id=1, generation=0,
                   body_box=(.1,.2,.7,.9), track_origin=origin, track_forecast=path,
                   latency_ms=5., observation_latency_ms=2.)
        def update(at, **changes):
            record = {**row, **changes}
            item = SimpleNamespace(source_seconds=at)
            return preview.update(item, SimpleNamespace(overlay=record), inference='ready', generation=1, now=at)
        warming = update(1.)
        self.assertEqual(warming.trajectory_source, 'track')
        np.testing.assert_allclose(warming.trajectory, path)
        poses = np.zeros((2,8,8), dtype=np.float32)
        poses[1,:,:2] = np.asarray(path)
        out = dict(current_probability=.01, future_probability=.02, forecast_origin=origin,
                   proposal_trajectory=poses.tolist(), proposal_probability=[.2,.8])
        modeled = update(1., **out)
        self.assertEqual((modeled.trajectory_source, modeled.status, modeled.trajectory_count),
                         ('model','MONITORING',2))
        np.testing.assert_allclose(np.asarray(modeled.trajectory)[:,:2], path)
        new_path = [(x,y+.1) for x,y in path]
        newest = update(2., observation_time=2., track_origin=(.3,.6), track_forecast=new_path, **out)
        self.assertEqual((newest.trajectory_source, newest.trajectory_index, newest.trajectory_count), ('track',None,0))
        self.assertIsNone(newest.current_probability)
        np.testing.assert_allclose(newest.trajectory, new_path)
        stale = fresh_display_state(newest, 3.)
        self.assertIsNone(stale.trajectory_source)
        self.assertFalse(stale.trajectory)
        self.assertIsNone(stale.body_box)

    def test_score_uses_evidence_and_releases_on_observation_time(self):
        policy = OverlayPolicy()
        def observe(t, motion, identity=2, generation=1, person=True):
            row = dict(timestamp=t, observation_time=t, generation=generation, track_id=identity,
                       body_box=(.2,.1,.45,.95) if person else None, motion_evidence=motion,
                       trend_level='', current_probability=.02, future_probability=.01)
            return policy.update(row, now=t)
        self.assertAlmostEqual(observe(0., .8).display_score, 80.)
        self.assertAlmostEqual(observe(.35, 0.).display_score, 40.)
        self.assertLess(observe(.4, 0., identity=3).display_score, 1.)
        self.assertIsNone(observe(.5, 0., person=False).display_score)
        self.assertAlmostEqual(observe(.6, .9).display_score, 90.)
        stale = policy.update(None, now=2.)
        self.assertIsNone(stale.display_score)
        self.assertFalse(stale.trajectory or stale.body_box or stale.alarm)
        self.assertLess(observe(2.1, 0., generation=2).display_score, 1.)

    def state(self):
        return OverlayState('EARLY WARNING', 'Sustained descent', alarm=True, warning_source='motion',
                            observation_time=1., timestamp=0., latency_ms=5000., track_id=1,
                            body_box=(.1,.1,.7,.9), display_score=76., reason_zh='持续下降，留意身体失衡')

    def test_preview_reuses_authoritative_state_without_reprocessing_policy(self):
        preview = PreviewOverlay()
        frame = SimpleNamespace(source_seconds=1.)
        state = self.state()
        with patch.object(preview.policy, 'update', side_effect=AssertionError('UI must not advance policy')):
            for _ in range(20):
                result = preview.update(frame, generation=1, now=1., policy_state=state, authoritative=True)
                self.assertIs(result, state)
                self.assertEqual((result.display_score, result.reason_zh), (76., state.reason_zh))

    def test_snapshot_expiry_hides_score_without_mutating_service_state(self):
        state = self.state()
        self.assertIs(fresh_display_state(state, 1.1), state)
        expired = fresh_display_state(state, 2.)
        self.assertEqual(expired.status, 'RESULT DELAYED')
        self.assertIsNone(expired.display_score)
        self.assertFalse(expired.alarm)
        self.assertEqual(expired.reason_zh, '等待最新人体观测')
        self.assertEqual(state.display_score, 76.)

    def test_shared_display_score_does_not_depend_on_refresh_count(self):
        once, repeated = OverlayPolicy(), OverlayPolicy()
        for index, evidence in enumerate((.1, .4, .7, .2, .1)):
            now = index / 8
            row = dict(timestamp=now, observation_time=now, generation=1, track_id=1,
                       body_box=(.1,.1,.6,.9), motion_evidence=evidence, trend_level='', trend_reason='',
                       current_probability=.02, future_probability=.03, observation_latency_ms=2., latency_ms=5.)
            expected = once.update(row, now=now)
            for _ in range(12):
                actual = repeated.update(row, now=now)
            self.assertEqual((actual.status, actual.display_score, actual.reason_zh),
                             (expected.status, expected.display_score, expected.reason_zh))
            self.assertEqual((row['current_probability'], row['future_probability']), (.02, .03))


@unittest.skipIf(QApplication is None, 'Qt runtime unavailable')
class QtDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication(['edge-display-test'])

    def test_sidebar_keeps_original_event_risk_and_preview_uses_shared_score(self):
        display = SharedDisplayTests().state()
        frame = SimpleNamespace(frame=np.zeros((180,320,3),np.uint8), source_seconds=1.,
                                captured_at=1_750_000_000_000, fps=30.)
        prediction = Prediction(.12,.02,.03,(.03,)*8,1,False,'fixture',5.,1.,
                                {'timestamp':1.,'observation_time':1.,'motion_evidence':.76})
        state = dict(source='streaming', inference='ready', risk=RiskUpdate(.12,'SAFE',False),
                     prediction=prediction, frame=frame, source_now=1., source_generation=1,
                     display_state=display, display_score=76., reason_zh=display.reason_zh,
                     warning=LocalWarningUpdate('EARLY WARNING','Observed descent',1.,False,'WARNING','motion',1.),
                     business_level='WARNING', model='fixture', cpu=0., memory=0., pending=0, event=None, error='')
        idle = Event()
        service = SimpleNamespace(device='fixture-local-display', idle=idle,
                                  settings=SimpleNamespace(source=SourceConfig('file','fixture.mp4'),values={'vision_enabled':True}),
                                  get_state=lambda:state, stop_source=lambda:None,
                                  store=SimpleNamespace(recent=lambda limit:[]))
        page = MonitorPage(service, lambda *args:None)
        try:
            with patch.object(page.preview.overlay.policy, 'update', side_effect=AssertionError('UI policy recalculated')):
                for _ in range(8):
                    page.update_display()
                    self.qt.processEvents()
            self.assertIs(page.preview.overlay.state, display)
            self.assertEqual(page.preview.overlay.state.display_score, 76.)
            self.assertIn('12.0%', page.score.text())
            self.assertNotIn('76', page.score.text())
            captions = [widget.text() for widget in page.findChildren(__import__('PySide6.QtWidgets',fromlist=['QLabel']).QLabel)]
            self.assertIn('Event risk', captions)
            self.assertEqual(page.risk_level.text(), 'SAFE')
            self.assertNotRegex(page.feedback.text(), r'[\u4e00-\u9fff]')
            self.assertIn('2.0%', page.values.text())
            self.assertIn('3.0%', page.values.text())
            self.assertIsNotNone(page.preview.image)
        finally:
            page.close()
