import argparse
import json
import os
from pathlib import Path
from threading import Event
from time import perf_counter
from types import SimpleNamespace

import cv2
import numpy as np

from edge.config import RiskConfig, SourceConfig
from edge.risk import LocalWarningGate, RiskEngine
from edge.runtime import InferenceWorker, MODEL_VERSION
from edge.vision import OverlayPolicy, PreviewOverlay
from fall_jepa.overlay import COLORS, reason_text


def run(input_path, output_dir):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    worker = InferenceWorker(cpu_threads=4, startup_timeout=60)
    reference = OverlayPolicy()
    service_policy = PreviewOverlay()
    warning_gate = LocalWarningGate()
    risk_cfg = RiskConfig.read(json.loads((Path(__file__).resolve().parents[1]/'config.example.json').read_text(encoding='utf-8'))['risk'])
    raw_engine = RiskEngine(risk_cfg)
    raw_result = None
    previous_prediction = None
    capture = cv2.VideoCapture(str(input_path))
    if not capture.isOpened():
        raise RuntimeError('Local parity video could not open')
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    rows, snapshots = [], []
    started = perf_counter()
    try:
        worker.start()
        index = 0
        previous_time = -1.
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            timestamp = float(capture.get(cv2.CAP_PROP_POS_MSEC)) / 1000
            if not np.isfinite(timestamp) or timestamp <= previous_time:
                timestamp = max(index / fps, previous_time + 1 / fps)
            previous_time = timestamp
            index += 1
            prediction = worker.push(frame, timestamp)
            if prediction is None:
                continue
            item = SimpleNamespace(frame=frame, source_seconds=timestamp, captured_at=1_750_000_000_000 + round(timestamp*1000), fps=fps)
            expected = reference.update(prediction.overlay, now=timestamp)
            actual = service_policy.update(item, prediction, source='streaming', inference='ready', generation=1, now=timestamp)
            for key in ('status', 'display_score', 'reason_zh', 'current_probability', 'future_probability',
                        'trajectory', 'trajectory_source', 'trajectory_origin', 'trajectory_index', 'trajectory_count'):
                first, second = getattr(expected, key), getattr(actual, key)
                if isinstance(first, float) and isinstance(second, float):
                    if not np.isclose(first, second, rtol=0, atol=1e-7):
                        raise AssertionError((timestamp, key, first, second))
                elif first != second:
                    raise AssertionError((timestamp, key, first, second))
            if COLORS.get(expected.status) != COLORS.get(actual.status):
                raise AssertionError(f'Display colors differ at {timestamp:.3f}s')
            if actual.body_box is not None:
                if len(actual.trajectory) != 8 or not actual.trajectory_source:
                    raise AssertionError(f'Confirmed track has no complete path at {timestamp:.3f}s')
            elif actual.trajectory:
                raise AssertionError(f'Path shown without a confirmed track at {timestamp:.3f}s')
            warning = warning_gate.update(prediction.overlay, timestamp, 1, policy_state=actual)
            if prediction.risk is None:
                raw_engine = RiskEngine(risk_cfg)
                raw_result = previous_prediction = None
            elif previous_prediction is None or prediction.timestamp_seconds > previous_prediction:
                raw_result = raw_engine.push(prediction.risk, prediction.timestamp_seconds)
                previous_prediction = prediction.timestamp_seconds
            row = {'time': timestamp, 'status': actual.status, 'display_score': actual.display_score,
                   'reason': reason_text(actual), 'source': actual.warning_source,
                   'locked': actual.body_box is not None, 'trajectory_steps': len(actual.trajectory),
                   'trajectory_source': actual.trajectory_source, 'trajectory_origin': actual.trajectory_origin,
                   'current_probability': actual.current_probability,
                   'future_probability': actual.future_probability, 'event_risk': prediction.risk,
                   'status_bgr': COLORS.get(actual.status),
                   'observation_time': prediction.overlay.get('observation_time'),
                   'motion_evidence': prediction.overlay.get('motion_evidence'), 'clip_count': prediction.clip_count}
            rows.append(row)
            if (not snapshots or actual.status == 'MONITORING' and snapshots[-1][2].status not in {'MONITORING', 'EARLY WARNING'}
                    or actual.status == 'EARLY WARNING' and snapshots[-1][2].status != 'EARLY WARNING'):
                snapshots.append((item, prediction, actual, raw_result, warning))
        requests_before_ui = worker._request_id
        first_status = {}
        for row in rows:
            first_status.setdefault(row['status'], row['time'])
        image = snapshots[-1]
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from PySide6.QtGui import QFontDatabase
        from PySide6.QtWidgets import QApplication
        from edge.ui import MonitorPage
        qt = QApplication.instance() or QApplication(['edge-display-parity'])
        for filename in ('msyh.ttc', 'msyhbd.ttc', 'segoeui.ttf', 'segoeuib.ttf'):
            font = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts' / filename
            if font.is_file():
                QFontDatabase.addApplicationFont(str(font))
        item, prediction, display, raw_result, warning = image
        state = dict(source='streaming', inference='ready', risk=raw_result,
                     prediction=prediction, frame=item, source_now=item.source_seconds, source_generation=1,
                     display_state=display, display_score=display.display_score, reason_zh=display.reason_zh,
                     warning=warning, business_level=('CRITICAL' if raw_result and raw_result.level=='CRITICAL' else warning.business_level or (raw_result.level if raw_result else None)), model=MODEL_VERSION,
                     cpu=0., memory=0., pending=0, event=None, error='')
        idle = Event()
        settings = SimpleNamespace(source=SourceConfig('file', str(input_path)), values={'vision_enabled': True})
        service = SimpleNamespace(device='local-display-parity', idle=idle, settings=settings,
                                  get_state=lambda:state, stop_source=lambda:None,
                                  store=SimpleNamespace(recent=lambda limit:[]))
        page = MonitorPage(service, lambda *args:None)
        page.resize(1200, 800)
        page.show()
        qt.processEvents()
        durations = []
        for _ in range(40):
            begin = perf_counter()
            page.update_display()
            qt.processEvents()
            durations.append((perf_counter()-begin)*1000)
        if worker._request_id != requests_before_ui:
            raise AssertionError('UI rendering unexpectedly requested neural inference')
        if page.preview.overlay.state is not display:
            raise AssertionError('Preview did not reuse the service display snapshot')
        if raw_result is not None and page.score.text() != f'{raw_result.score:.1%}':
            raise AssertionError('Event risk sidebar does not show the event score')
        page.grab().save(str(output_dir/'edge-display-parity.png'))
        for normal_frame, normal_prediction, normal_state, _, _ in snapshots:
            if normal_state.status == 'MONITORING' and normal_state.trajectory_source == 'model':
                page.preview.show_frame(normal_frame, normal_prediction, source='streaming', inference='ready',
                                        generation=1, now=normal_frame.source_seconds, display_state=normal_state)
                page.preview.image.save(str(output_dir/'edge-monitoring-forecast.png'))
                break
        reports_with_track = [row for row in rows if row['locked']]
        report = dict(input=str(Path(input_path).resolve()), samples=len(rows),
                      tracked_observations=len(reports_with_track),
                      tracked_with_eight_steps=sum(row['trajectory_steps'] == 8 for row in reports_with_track),
                      unlocked_with_path=sum(bool(row['trajectory_steps']) for row in rows if not row['locked']),
                      path_sources={source:sum(row['trajectory_source'] == source for row in reports_with_track)
                                    for source in sorted({row['trajectory_source'] for row in reports_with_track})},
                      eight_step_paths_by_status={name:sum(row['trajectory_steps'] == 8 and row['status'] == name
                                                           for row in reports_with_track)
                                                  for name in first_status},
                      actual_clip_forwards=rows[-1]['clip_count'] if rows else 0,
                      state_score_reason_color_matches=len(rows), first_status_s=first_status,
                      qt_offscreen=True, repeated_ui_updates=40, additional_inference_requests=0,
                      draw_update_ms_p50=float(np.median(durations)), draw_update_ms_p95=float(np.percentile(durations,95)),
                      sidebar_event_score=page.score.text(), shared_reason=reason_text(display),
                      sidebar_event_level=page.risk_level.text(), elapsed_s=perf_counter()-started)
        page.close()
        (output_dir/'edge-display-parity.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        (output_dir/'edge-display-trace.jsonl').write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows),encoding='utf-8')
        return report
    finally:
        capture.release()
        worker.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.input,args.output),ensure_ascii=False))
