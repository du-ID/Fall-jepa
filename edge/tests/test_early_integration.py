from pathlib import Path
from dataclasses import replace
from queue import Empty
from threading import Event, Lock
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import numpy as np

from edge.app import EdgeService
from edge.config import RiskConfig
from edge.risk import LocalWarningUpdate
from edge.runtime import Prediction
from edge.vision import PreviewOverlay


def prediction(observed_at, *, risk=None, forecast_at=None, trend='EARLY WARNING', present=True):
    timestamp = observed_at if forecast_at is None else forecast_at
    overlay = dict(timestamp=timestamp, observation_time=observed_at, generation=2, track_id=1,
                   body_box=[.1, .1, .6, .9] if present else None, motion8=[.35, .5, .5, .8, .2, .4, 0., 0.],
                   latency_ms=5., observation_latency_ms=2., trend_level=trend,
                   trend_reason='Sustained upper-body descent')
    if risk is not None:
        overlay.update(current_probability=.02, future_probability=.03,
                       future_risk_curve=[.03] * 8)
    return Prediction(risk, .02 if risk is not None else None, .03 if risk is not None else None,
                      (.03,) * 8 if risk is not None else (), 1 if risk is not None else 0, False,
                      'fixture-F42', 5., timestamp, overlay)


def model_warning(observed_at):
    value = prediction(observed_at, risk=.78, trend='')
    trajectories = np.zeros((1, 8, 8), np.float32)
    trajectories[0, :, 1] = np.linspace(.25, .45, 8)
    value.overlay.update(current_probability=.6, future_probability=.8,
                         future_risk_curve=[.8] * 8,
                         proposal_trajectory=trajectories.tolist(), proposal_probability=[1.])
    return replace(value, current_probability=.6, future_probability=.8,
                   future_risk_curve=(.8,) * 8)


class _Frames:
    def __init__(self, service, values):
        self.service = service
        self.values = iter(values)

    def get(self, timeout):
        try:
            at, value = next(self.values)
        except StopIteration:
            raise Empty
        frame = SimpleNamespace(frame=np.zeros((8, 8, 3), np.uint8), source_seconds=at,
                                captured_at=1_750_000_000_000 + round(at * 1000))
        self.service.latest = frame
        self.service.latest_received_at = 100.
        self.service.next_prediction = value
        return frame


class _Worker:
    def __init__(self, service):
        self.service = service
    def start(self, cancel_event=None):
        pass
    def push(self, frame, timestamp):
        return self.service.next_prediction
    def reset(self):
        pass
    def close(self):
        pass


class EdgeEarlyIntegrationTests(unittest.TestCase):
    def _run_service(self, values, risk_config=None):
        service = EdgeService.__new__(EdgeService)
        service.settings = SimpleNamespace(risk=risk_config or RiskConfig(.55, .85, 1., .5, .5),
                                           values={'sound_alert': False})
        service.state_lock = Lock()
        service.state = dict(source='streaming', inference='warming', risk=None, prediction=None,
                             inferred_at=None, warning=LocalWarningUpdate(), business_level=None,
                             source_generation=1, error='', fps=None)
        service.latest = service.latest_received_at = None
        service.model_lock = Lock()
        service.model = (Path('.'), 'fixture-F42')
        service.model_ready = Event()
        service.capture_stop = Event()
        service.capture_done = Event()
        service.capture_done.set()
        service.reset = Event()
        service.idle = Event()
        service.camera = 'camera-fixture'
        service.resident = 'resident-fixture'
        service.bridge = Mock()
        service.recorder = Mock()
        service.create_event = Mock()
        service.play_local_warning = Mock()
        service.frames = _Frames(service, values)
        history = []
        def remember(**updates):
            EdgeService.update_state(service, **updates)
            history.append(service.get_state())
        service.update_state = remember
        with patch('edge.app.InferenceWorker', side_effect=lambda *args, **kw: _Worker(service)):
            with patch('edge.app.time.monotonic', return_value=100.):
                service.infer_loop()
        self.assertFalse(service.capture_stop.is_set(), service.state.get('error'))
        return service, history

    def test_early_before_probabilities_is_local_warning_without_cloud_or_event(self):
        values = [(at, prediction(at, forecast_at=-2.)) for at in (0., .125, .25)]
        service, history = self._run_service(values)
        business = [state for state in history if state['business_level'] == 'WARNING']
        self.assertTrue(business)
        self.assertTrue(all(state['risk'] is None for state in business))
        self.assertEqual(service.play_local_warning.call_count, 1)
        service.bridge.send.assert_not_called()
        service.create_event.assert_not_called()
        service.recorder.trigger.assert_not_called()

    def test_fresh_low_scores_are_preserved_in_cloud_while_local_early_warns(self):
        values = [(at, prediction(at, risk=.1)) for at in (0., .25, .5)]
        service, history = self._run_service(values)
        ready = [state for state in history if state['risk'] is not None]
        self.assertTrue(ready)
        self.assertTrue(all(state['risk'].score == .1 and state['risk'].level == 'SAFE' for state in ready))
        self.assertTrue(any(state['business_level'] == 'WARNING' for state in ready))
        service.play_local_warning.assert_called_once()
        service.create_event.assert_not_called()
        for call in service.bridge.send.call_args_list:
            self.assertEqual(call.args[0], 'RISK_UPDATE')
            self.assertEqual(call.args[1]['risk'], .1)
            self.assertEqual(call.args[1]['risk_level'], 'SAFE')

    def test_duplicate_forecast_does_not_duplicate_business_update_or_early_sound(self):
        values = [(at, prediction(at, risk=.1, forecast_at=0., trend='' if at == 0 else 'EARLY WARNING'))
                  for at in (0., .125, .25, .375)]
        service, history = self._run_service(values)
        self.assertEqual(service.bridge.send.call_count, 1)
        service.play_local_warning.assert_called_once()
        service.create_event.assert_not_called()
        self.assertTrue(any(state['business_level'] == 'WARNING' for state in history))

    def test_stale_or_missing_observation_cannot_trigger_early(self):
        values = [(1., prediction(0., forecast_at=0.)),
                  (1.125, prediction(1.125, present=False)),
                  (1.25, prediction(1.25, trend='PRE-WARNING'))]
        service, history = self._run_service(values)
        service.play_local_warning.assert_not_called()
        service.bridge.send.assert_not_called()
        service.create_event.assert_not_called()
        self.assertFalse(any(state['business_level'] == 'WARNING' for state in history))
        self.assertTrue(any(state['warning'].level == 'PRE-WARNING' for state in history))

    def test_original_critical_transition_still_creates_one_event(self):
        values = [(at, prediction(at, risk=.99, trend='')) for at in (0., .25, .5, .75)]
        service, history = self._run_service(values)
        service.create_event.assert_called_once()
        self.assertEqual(service.create_event.call_args.args[0]['risk'], .99)
        self.assertEqual(service.create_event.call_args.args[0]['risk_level'], 'CRITICAL')
        service.play_local_warning.assert_not_called()
        self.assertTrue(any(state['business_level'] == 'CRITICAL' for state in history))

    def test_new_person_restarts_critical_hold_without_inheriting_previous_score(self):
        values = [(at, prediction(at, risk=.99, trend='')) for at in (0., .25, .5, .75, 1., 1.25)]
        for at, value in values:
            if at >= .75:
                value.overlay['track_id'] = 2
        service, history = self._run_service(values)
        self.assertEqual(service.create_event.call_count, 2)
        self.assertEqual([call.args[1].source_seconds for call in service.create_event.call_args_list], [.5, 1.25])
        first_new_person = next(state for state in history
                                if state['prediction'] is not None and state['prediction'].timestamp_seconds == .75)
        self.assertEqual(first_new_person['risk'].level, 'SAFE')

    def test_new_runtime_generation_clears_high_ema_and_relay_snapshot(self):
        values = [(at, prediction(at, risk=.99 if at < .75 else .1, trend=''))
                  for at in (0., .25, .5, .75, 1.)]
        for at, value in values:
            if at >= .75:
                value.overlay['generation'] = 3
        service, history = self._run_service(values, RiskConfig(.55, .85, .1, .5, 2.))
        self.assertEqual(service.create_event.call_count, 1)
        new_generation = [state for state in history
                          if state['prediction'] is not None and state['prediction'].timestamp_seconds >= .75]
        self.assertTrue(new_generation)
        self.assertTrue(all(state['risk'].score == .1 and state['risk'].level == 'SAFE'
                            for state in new_generation))
        self.assertEqual(service.bridge.send.call_args.args[1]['risk_level'], 'SAFE')

    def test_model_policy_early_reaches_headless_service_without_motion_rule(self):
        values = [(at, model_warning(at)) for at in (0., .25, .5)]
        service, history = self._run_service(values)
        service.play_local_warning.assert_called_once()
        warning = service.play_local_warning.call_args.args[0]
        self.assertEqual(warning.source, 'model')
        self.assertTrue(warning.reason)
        self.assertTrue(any(state['business_level'] == 'WARNING' and state['warning'].source == 'model'
                            for state in history))
        for call in service.bridge.send.call_args_list:
            self.assertEqual(call.args[1]['risk'], .78)
            self.assertNotEqual(call.args[1]['risk_level'], 'CRITICAL')
        service.create_event.assert_not_called()
        service.recorder.trigger.assert_not_called()
        self.assertTrue(all(value.overlay['current_probability'] == .6
                            and value.overlay['future_probability'] == .8 for _, value in values))

    def test_continuous_motion_to_model_early_is_one_notification_episode(self):
        values = [(0., prediction(0.)), (.125, model_warning(.125)),
                  (.25, model_warning(.25)), (.375, prediction(.375))]
        service, history = self._run_service(values)
        service.play_local_warning.assert_called_once()
        self.assertEqual(service.play_local_warning.call_args.args[0].source, 'motion')
        sources = {state['warning'].source for state in history if state['warning'].level == 'EARLY WARNING'}
        self.assertEqual(sources, {'model', 'motion'})
        service.create_event.assert_not_called()

    def test_model_early_shortly_after_short_motion_warning_does_not_replay_sound(self):
        values = [(0., prediction(0.)), (.125, prediction(.125, trend='')),
                  (.25, model_warning(.25)), (.375, model_warning(.375))]
        service, history = self._run_service(values)
        service.play_local_warning.assert_called_once()
        self.assertTrue(any(state['warning'].source == 'model' and state['warning'].level == 'EARLY WARNING'
                            for state in history))
        service.create_event.assert_not_called()

    def test_early_to_shared_fall_keeps_local_warning_with_low_raw_ema(self):
        values = [(0., prediction(0., risk=.1, trend='')),
                  (.25, prediction(.25, risk=.1))]
        for at in (.5, .75):
            value = prediction(at, risk=.9, trend='')
            value.overlay.update(body_box=[.05, .55, .95, .95], current_probability=.9,
                                 future_probability=.9, future_risk_curve=[.9] * 8)
            values.append((at, replace(value, current_probability=.9, future_probability=.9,
                                       future_risk_curve=(.9,) * 8)))
        service, history = self._run_service(values, RiskConfig(.55, .85, .1, .5, .5))
        fall_states = [state for state in history if state['warning'].level == 'FALL DETECTED']
        self.assertTrue(fall_states)
        self.assertTrue(all(state['business_level'] == 'WARNING' for state in fall_states))
        self.assertTrue(all(state['risk'] is None or (state['risk'].level == 'SAFE' and state['risk'].score < .55)
                            for state in fall_states))
        service.play_local_warning.assert_called_once()
        self.assertEqual(service.play_local_warning.call_args.args[0].level, 'EARLY WARNING')
        service.create_event.assert_not_called()
        service.recorder.trigger.assert_not_called()
        self.assertTrue(all(call.args[1]['risk_level'] != 'CRITICAL'
                            for call in service.bridge.send.call_args_list))

    def test_preview_uses_fresh_observation_even_with_stale_or_missing_probabilities(self):
        preview = PreviewOverlay()
        frame = SimpleNamespace(source_seconds=1.)
        value = prediction(1., forecast_at=-10.)
        value.overlay['latency_ms'] = 5000.
        state = preview.update(frame, value, inference='warming', generation=1, now=1.)
        self.assertEqual(state.status, 'EARLY WARNING')
        self.assertEqual(state.warning_source, 'motion')
        self.assertIsNone(state.current_probability)
        self.assertIsNone(state.future_probability)
        stale = preview.update(frame, value, inference='warming', generation=1, now=2.)
        self.assertNotEqual(stale.status, 'EARLY WARNING')
        self.assertFalse(stale.alarm)

    def test_early_and_critical_sounds_are_distinct_without_early_event(self):
        service = EdgeService.__new__(EdgeService)
        service.settings = SimpleNamespace(values={'sound_alert': True})
        service.device = str(uuid4())
        service.update_state = Mock()
        service.store = Mock()
        service.recorder = Mock()
        service.bridge = Mock()
        service.relay = Mock()
        sound = SimpleNamespace(PlaySound=Mock(), SND_ALIAS=1, SND_ASYNC=2)
        with patch.dict(sys.modules, {'winsound': sound}):
            with patch('edge.app.os.name', 'nt'):
                service.play_local_warning()
                sound.PlaySound.assert_called_once_with('SystemAsterisk', 3)
                service.store.record_event.assert_not_called()
                service.recorder.trigger.assert_not_called()
                service.create_event(dict(camera_id=str(uuid4()), resident_id=str(uuid4()),
                                          risk=.99, risk_level='CRITICAL', model_version='fixture-F42'),
                                     SimpleNamespace(captured_at=1_750_000_000_000, source_seconds=2.5))
        self.assertEqual([call.args[0] for call in sound.PlaySound.call_args_list],
                         ['SystemAsterisk', 'SystemExclamation'])
        service.store.record_event.assert_called_once()
        service.recorder.trigger.assert_called_once()


if __name__ == '__main__':
    unittest.main()
