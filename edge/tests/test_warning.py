import unittest
from types import SimpleNamespace

from edge.risk import LocalWarningGate, LocalWarningUpdate


def observation(timestamp=1., level='EARLY WARNING', **values):
    return dict(observation_time=timestamp, trend_level=level, trend_reason='downward motion',
                generation=3, track_id=2, body_box=(.1, .1, .6, .9), **values)


class LocalWarningGateTests(unittest.TestCase):
    def test_early_has_one_entry_and_does_not_modify_probability(self):
        gate = LocalWarningGate()
        row = observation(risk=.001, current_probability=.002, future_probability=.003)
        first = gate.update(row, 1., 1)
        self.assertEqual((first.level, first.business_level, first.entered), ('EARLY WARNING', 'WARNING', True))
        self.assertFalse(gate.update(row, 1.1, 1).entered)
        self.assertFalse(gate.update(observation(1.2), 1.2, 1).entered)
        self.assertEqual((row['risk'], row['current_probability'], row['future_probability']), (.001, .002, .003))

    def test_pre_and_cleared_levels_do_not_trigger_business_alarm(self):
        gate = LocalWarningGate()
        pre = gate.update(observation(level='PRE-WARNING'), 1., 1)
        self.assertEqual(pre.level, 'PRE-WARNING')
        self.assertIsNone(pre.business_level)
        self.assertFalse(pre.entered)
        same = gate.update(observation(level='EARLY WARNING'), 1.1, 1)
        self.assertEqual(same.level, 'PRE-WARNING')
        self.assertFalse(same.entered)
        early = gate.update(observation(1.2), 1.2, 1)
        self.assertTrue(early.entered)
        cleared = gate.update(observation(1.3, ''), 1.3, 1)
        self.assertEqual(cleared.level, '')
        self.assertEqual(cleared.reason, '')
        self.assertIsNone(cleared.business_level)

    def test_stale_missing_person_and_invalid_latency_suppress_warning(self):
        for row, now in [(observation(), 1.8),
                         ({**observation(), 'body_box': None}, 1.),
                         ({**observation(), 'body_box': (.3, .1, .2, .8)}, 1.),
                         (observation(observation_latency_ms=751.), 1.),
                         (observation(observation_latency_ms=float('nan')), 1.),
                         ({**observation(), 'observation_time': float('nan')}, 1.),
                         (observation(2.), 1.), (None, 1.)]:
            with self.subTest(row=row, now=now):
                gate = LocalWarningGate()
                gate.update(observation(.9), .9, 1)
                update = gate.update(row, now, 1)
                self.assertEqual(update, LocalWarningUpdate())

    def test_fresh_observation_is_independent_of_old_forecast(self):
        row = observation(timestamp=1., observation_latency_ms=12., latency_ms=5000.)
        row['timestamp'] = -10.
        self.assertTrue(LocalWarningGate().update(row, 1.1, 1).entered)

    def test_duplicate_observation_does_not_extend_validity(self):
        gate = LocalWarningGate()
        row = observation()
        gate.update(row, 1., 1)
        for now in (1.1, 1.2, 1.4, 1.6):
            self.assertFalse(gate.update(row, now, 1).entered)
        self.assertEqual(gate.update(row, 1.8, 1), LocalWarningUpdate())

    def test_source_runtime_track_and_clock_reset_isolate_alerts(self):
        gate = LocalWarningGate()
        self.assertTrue(gate.update(observation(), 1., 1).entered)
        self.assertTrue(gate.update(observation(1.1), 1.1, 2).entered)
        self.assertTrue(gate.update({**observation(1.2), 'generation': 4}, 1.2, 2).entered)
        self.assertTrue(gate.update({**observation(1.3), 'generation': 4, 'track_id': 9}, 1.3, 2).entered)
        self.assertTrue(gate.update(observation(.2), .2, 2).entered)
        gate.reset()
        self.assertTrue(gate.update(observation(.3), .3, 2).entered)

    def test_out_of_order_observation_cannot_reenter_an_alarm(self):
        gate = LocalWarningGate()
        gate.update(observation(1.2), 1.2, 1)
        self.assertEqual(gate.update(observation(1.1), 1.3, 1), LocalWarningUpdate())

    def test_shared_model_policy_uses_forecast_freshness_and_source_dedup(self):
        gate = LocalWarningGate()
        policy = SimpleNamespace(status='EARLY WARNING', warning_source='model', message='Predicted trajectory descent')
        row = observation(1., level='', latency_ms=5.)
        row['timestamp'] = 1.
        first = gate.update(row, 1., 1, policy_state=policy)
        self.assertTrue(first.entered)
        self.assertEqual(first.source, 'model')
        newer_observation = {**row, 'observation_time': 1.125}
        duplicate = gate.update(newer_observation, 1.125, 1, policy_state=policy)
        self.assertFalse(duplicate.entered)
        self.assertEqual(duplicate.source_time, 1.)
        stale_forecast = gate.update({**row, 'observation_time': 1.8}, 1.8, 1, policy_state=policy)
        self.assertEqual(stale_forecast.level, '')
        self.assertFalse(stale_forecast.entered)

    def test_source_transition_and_short_gap_do_not_restart_early_sound(self):
        gate = LocalWarningGate()
        motion = SimpleNamespace(status='EARLY WARNING', warning_source='motion', message='Observed descent')
        model = SimpleNamespace(status='EARLY WARNING', warning_source='model', message='Predicted trajectory descent')
        quiet = SimpleNamespace(status='MONITORING', warning_source=None, message='Observing')
        row = {**observation(1.), 'timestamp': 1., 'latency_ms': 5.}
        self.assertTrue(gate.update(row, 1., 1, policy_state=motion).entered)
        cleared = gate.update({**row, 'observation_time': 1.125}, 1.125, 1, policy_state=quiet)
        self.assertEqual(cleared.level, '')
        switched = gate.update({**row, 'timestamp': 1.25, 'observation_time': 1.25}, 1.25, 1, policy_state=model)
        self.assertEqual((switched.level, switched.source, switched.reason),
                         ('EARLY WARNING', 'model', 'Predicted trajectory descent'))
        self.assertFalse(switched.entered)

    def test_continuous_reused_model_early_then_motion_does_not_replay_sound(self):
        gate = LocalWarningGate()
        model = SimpleNamespace(status='EARLY WARNING', warning_source='model', message='Predicted descent')
        motion = SimpleNamespace(status='EARLY WARNING', warning_source='motion', message='Observed descent')
        row = {**observation(1.), 'timestamp': 1., 'latency_ms': 5.}
        self.assertTrue(gate.update(row, 1., 1, policy_state=model).entered)
        for at in (1.25, 1.5, 1.75):
            self.assertFalse(gate.update({**row, 'observation_time': at}, at, 1, policy_state=model).entered)
        moved = gate.update({**row, 'observation_time': 1.875}, 1.875, 1, policy_state=motion)
        self.assertEqual(moved.source, 'motion')
        self.assertFalse(moved.entered)

    def test_shared_fall_preserves_warning_without_entering_early_or_critical(self):
        gate = LocalWarningGate()
        early = SimpleNamespace(status='EARLY WARNING', warning_source='motion', message='Observed descent')
        fall = SimpleNamespace(status='FALL DETECTED', warning_source='model', message='Current risk with body posture')
        row = {**observation(1.), 'timestamp': 1., 'latency_ms': 5.}
        self.assertTrue(gate.update(row, 1., 1, policy_state=early).entered)
        value = gate.update({**row, 'observation_time': 1.25, 'timestamp': 1.25}, 1.25, 1, policy_state=fall)
        self.assertEqual((value.level, value.business_level, value.source), ('FALL DETECTED', 'WARNING', 'model'))
        self.assertFalse(value.entered)


if __name__ == '__main__':
    unittest.main()
