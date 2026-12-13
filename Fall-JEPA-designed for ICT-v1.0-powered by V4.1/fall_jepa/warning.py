from collections import deque

import cv2
import numpy as np


class DescentWarning:
    def __init__(self):
        self.clear()

    def clear(self):
        self.previous = None
        self.history = deque()
        self.until = [float('-inf'), float('-inf')]

    def update(self, rgb, timestamp, person):
        t = float(timestamp)
        result = {'observation_time': t, 'trend_level': '', 'trend_reason': '',
                  'descent_rate': 0., 'relative_drop': 0., 'motion_evidence': 0.}
        if not person['person_present'] or person['person_bbox'] is None or person['person_track_id'] is None:
            self.clear()
            return result
        h, w = rgb.shape[:2]
        scale = min(1., 320 / max(h, w))
        small = cv2.resize(rgb, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
        sh, sw = gray.shape
        box = np.clip(person['person_bbox'], 0., 1.) * [sw, sh, sw, sh]
        identity = person['person_track_id']
        prev = self.previous
        if (prev is None or prev[3] != identity or prev[0].shape != gray.shape
                or not 0 < t - prev[2] <= .32):
            self.clear()
            self.previous = (gray, box, t, identity)
            return result
        old, bounds, then, _ = prev
        self.previous = (gray, box, t, identity)
        x, y, u, v = bounds
        width, height = u - x, v - y
        if width < 10 or height < 24:
            self.history.clear()
            self.until = [float('-inf'), float('-inf')]
            return result
        flow = cv2.calcOpticalFlowFarneback(old, gray, None, .5, 3, 15, 3, 5, 1.1, 0)
        bg = np.ones((sh, sw), dtype=bool)
        for left, top, right, bottom in (bounds, box):
            bg[max(0, int(top)-4):min(sh, int(bottom)+5), max(0, int(left)-4):min(sw, int(right)+5)] = False
        back = flow[::4, ::4][bg[::4, ::4]]
        if len(back) >= 12:
            flow -= np.median(back, axis=0)
        dt = t - then
        flow /= max(height * dt, 1e-6)
        torso = flow[int(y+.10*height):int(y+.60*height), int(x+.18*width):int(x+.82*width)].reshape(-1, 2)
        feet = flow[int(y+.72*height):int(y+.95*height), int(x+.15*width):int(x+.85*width)].reshape(-1, 2)
        sx, sy = np.median(torso, axis=0)
        fx, fy = np.median(feet, axis=0)
        down = float(min(sy, sy - fy))
        agreement = float(np.mean(torso[:, 1] > .02))
        self.history.append((then, t, down, float(sx), float(fx), agreement, height, width, v))
        while self.history and self.history[0][1] <= t - .45:
            self.history.popleft()
        extent = np.array([min(end-start, end - max(start, t-.45)) for start,end,*_ in self.history])
        ds, xs, foot_x, votes, hs, ws, bottoms = np.asarray([s[2:] for s in self.history]).T
        drop = float(np.dot(ds, extent))
        side = abs(float(np.dot(xs, extent)))
        foot_drift = abs(float(np.dot(foot_x, extent)))
        supported = float(extent[(ds >= .035) & (votes >= .55)].sum())
        height_loss = 1 - (box[3] - box[1]) / max(hs.max(), 1.)
        widening = (box[2] - box[0]) / max(box[3] - box[1], 1.) - ws[0] / hs[0]
        receding = (max(bottoms) - box[3]) / max(hs.max(), 1.) > .05
        slipping = foot_drift >= .025 and abs(float(fx)) >= .06
        changing_posture = height_loss >= .10 and widening >= .16 and drop >= .05
        def unit(value):
            return max(0., min(1., value))

        slip_strength = min(unit(foot_drift / .05), unit(abs(float(fx)) / .12))
        shape_strength = min(unit(height_loss / .20), unit(widening / .32))
        balance_change = max(slip_strength, shape_strength)
        descent = (unit(drop / .06) + unit(down / .17)) / 2
        evidence = 0. if receding else descent * (unit(supported / .45) * balance_change) ** .5
        if (not receding and supported >= .18 and drop >= .016 and down >= .045
                and (slipping or changing_posture)):
            self.until[0] = t + .6
        if (not receding and supported >= .24 and drop >= .03 and down >= .085
                and ((slipping and side >= .018) or changing_posture)):
            self.until[1] = t + .8
        level = 'EARLY WARNING' if t <= self.until[1] else 'PRE-WARNING' if t <= self.until[0] else ''
        result.update(trend_level=level, trend_reason='Sustained upper-body descent' if level else '',
                      descent_rate=down, relative_drop=drop, motion_evidence=evidence)
        return result
