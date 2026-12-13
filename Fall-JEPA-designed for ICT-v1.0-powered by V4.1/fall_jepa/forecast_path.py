import cv2
import numpy as np


def draw_forecast_path(frame_bgr, trajectory, *, origin=None, color=(225, 205, 87)):
    states = np.asarray(trajectory, dtype=np.float32)
    if states.ndim != 2 or states.shape[0] != 8 or states.shape[1] < 2:
        return
    centers = states[:, :2]
    if not np.isfinite(centers).all():
        return

    height, width = frame_bgr.shape[:2]
    extent = np.array([width - 1, height - 1])
    pixels = np.rint(np.clip(centers, 0, 1) * extent).astype(np.int32)
    points = [tuple(map(int, point)) for point in pixels]
    start = None
    if origin is not None:
        observed = np.asarray(origin, dtype=np.float32)
        if observed.shape == (2,) and np.isfinite(observed).all():
            start = tuple(map(int, np.rint(np.clip(observed, 0, 1) * extent)))

    scale = min(width / 1280., height / 720.)
    stroke = max(1, round(2 * scale))
    radius = max(2, round(3 * scale))
    line_type = cv2.LINE_AA
    outline = (31, 28, 25)
    white = (251, 250, 245)
    route = np.array(([start] if start is not None else []) + points, dtype=np.int32)
    cv2.polylines(frame_bgr, [route], False, outline, stroke + 2, line_type)
    cv2.polylines(frame_bgr, [route], False, color, stroke, line_type)

    lengths = np.linalg.norm(np.diff(route, axis=0), axis=1)
    segment = int(np.argmax(lengths))
    if lengths[segment] >= max(15, 20 * scale):
        direction = (route[segment + 1] - route[segment]) / lengths[segment]
        normal = np.array([-direction[1], direction[0]])
        tip = route[segment] + .65 * (route[segment + 1] - route[segment])
        size = max(3, round(4 * scale))
        base = tip - size * direction
        wings = np.rint([base + size * normal, tip, base - size * normal]).astype(np.int32)
        cv2.polylines(frame_bgr, [wings], False, outline, stroke + 2, line_type)
        cv2.polylines(frame_bgr, [wings], False, color, stroke, line_type)

    for step, point in enumerate(points):
        if step in (3, 7):
            continue
        tint = tuple(round(c + (255 - c) * (.68 - .08 * step)) for c in color)
        cv2.circle(frame_bgr, point, radius + 1, outline, -1, line_type)
        cv2.circle(frame_bgr, point, radius, tint, -1, line_type)

    for point, marker, size in ((points[3], cv2.MARKER_DIAMOND, 2 * radius + 5),
                                (points[7], cv2.MARKER_SQUARE, 2 * radius + 9)):
        cv2.drawMarker(frame_bgr, point, outline, marker, size, stroke + 2, line_type)
        cv2.drawMarker(frame_bgr, point, color, marker, size, stroke, line_type)

    if start is not None:
        size = 2 * radius + 3
        cv2.drawMarker(frame_bgr, start, outline, cv2.MARKER_CROSS, size, stroke + 2, line_type)
        cv2.drawMarker(frame_bgr, start, white, cv2.MARKER_CROSS, size, stroke, line_type)
