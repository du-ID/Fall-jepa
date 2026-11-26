#!/usr/bin/env python3
"""
Mock Edge — a real WebRTC sender that speaks the signaling shape the Android app expects.

Why this exists: the app's WebRTC path had only ever talked to a fake signaling endpoint
that returned a canned SDP string. That proves the HTTP call works and nothing about whether
the app can actually receive video. This process is a genuine aiortc peer that offers H264,
answers a real offer, gathers ICE, and pushes frames — so a green picture in the app is
evidence, not hope.

Endpoints (match CloudSignaling.Mode.DirectEdge):
    POST /offer      {"sdp": "<offer>"}  -> {"sdp": "<answer>"}
    POST /candidate  {"candidate": ..., "sdpMid": ..., "sdpMLineIndex": ...}
    GET  /health     -> {"status": "up", "peers": n}

Run:  .venv/Scripts/python.exe edge_webrtc.py
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import time
from fractions import Fraction

import numpy as np
from aiohttp import web
from aiortc import RTCPeerConnection, RTCSessionDescription, VideoStreamTrack
from aiortc.mediastreams import MediaStreamError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("edge")


class SyntheticFallTrack(VideoStreamTrack):
    """
    Generates frames without a camera.

    Deliberately *not* a black screen and not a static image: the app's decoder, the surface
    renderer and the risk overlay all look fine against a still frame and can be broken
    against a moving one. A moving target plus a burned-in clock makes "is this live?"
    answerable by looking at it.
    """

    kind = "video"

    def __init__(self, width: int = 1280, height: int = 720, fps: int = 25):
        super().__init__()
        self.width = width
        self.height = height
        self.fps = fps
        self._frame_no = 0
        self._t0 = time.time()

    async def recv(self):
        pts, time_base = await self.next_timestamp()
        # Pace to the requested fps; aiortc does not do this for a synthetic source.
        await asyncio.sleep(max(0.0, 1.0 / self.fps - 0.002))
        self._frame_no += 1

        img = np.zeros((self.height, self.width, 3), dtype=np.uint8)

        # Room: a dark floor and a lighter wall, split at the horizon.
        horizon = int(self.height * 0.62)
        img[:horizon] = (34, 38, 44)
        img[horizon:] = (22, 25, 29)

        # A "person" rectangle that drifts left-right, so motion is unmistakable.
        phase = (self._frame_no % (self.fps * 6)) / (self.fps * 6)
        cx = int(self.width * (0.25 + 0.5 * abs(1 - 2 * phase)))
        w, h = 130, 300
        y0 = horizon - h
        img[y0:horizon, max(0, cx - w // 2):min(self.width, cx + w // 2)] = (72, 92, 118)

        # A bright marker on top of it, so a decoder that drops chroma is still obvious.
        img[y0 - 60:y0 - 10, max(0, cx - 30):min(self.width, cx + 30)] = (210, 90, 70)

        # Burned-in frame counter + elapsed seconds, top-left, as a coarse 5x7 block font
        # would be overkill — a moving bar is enough to prove liveness at a glance.
        bar_w = int(self.width * ((self._frame_no % 100) / 100.0))
        img[8:24, 8:8 + max(1, bar_w)] = (79, 209, 197)

        from av import VideoFrame

        frame = VideoFrame.from_ndarray(img, format="bgr24")
        frame.pts = pts
        frame.time_base = time_base
        return frame


class EdgeServer:
    def __init__(self):
        self.pcs: set[RTCPeerConnection] = set()

    async def offer(self, request: web.Request) -> web.Response:
        params = await request.json()
        offer_sdp = params.get("sdp")
        if not offer_sdp:
            return web.json_response({"error": "missing sdp"}, status=400)

        pc = RTCPeerConnection()
        self.pcs.add(pc)
        log.info("offer received (%d chars), peers=%d", len(offer_sdp), len(self.pcs))

        @pc.on("connectionstatechange")
        async def on_state():
            log.info("peer state -> %s", pc.connectionState)
            if pc.connectionState in ("failed", "closed"):
                await pc.close()
                self.pcs.discard(pc)

        @pc.on("iceconnectionstatechange")
        async def on_ice():
            log.info("ice -> %s", pc.iceConnectionState)

        # Send-only: this stands in for a camera. The app is receive-only.
        pc.addTrack(SyntheticFallTrack())

        await pc.setRemoteDescription(RTCSessionDescription(sdp=offer_sdp, type="offer"))
        answer = await pc.createAnswer()
        await pc.setLocalDescription(answer)

        # Wait for ICE gathering so the answer carries candidates — the app does trickle, but
        # a complete answer makes the exchange work even if the candidate POST is dropped.
        for _ in range(100):
            if pc.iceGatheringState == "complete":
                break
            await asyncio.sleep(0.05)

        log.info("answer ready, ice=%s", pc.iceGatheringState)
        return web.json_response({"sdp": pc.localDescription.sdp, "type": "answer"})

    async def candidate(self, request: web.Request) -> web.Response:
        # The app fires these best-effort; we have nothing to add because the answer above
        # already carried the full candidate set.
        body = await request.json()
        log.debug("candidate: %s", str(body)[:120])
        return web.json_response({"accepted": True})

    async def health(self, request: web.Request) -> web.Response:
        return web.json_response({"status": "up", "peers": len(self.pcs)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8090)
    args = ap.parse_args()

    edge = EdgeServer()
    app = web.Application()
    app.router.add_post("/offer", edge.offer)
    app.router.add_post("/candidate", edge.candidate)
    app.router.add_get("/health", edge.health)

    log.info("Mock Edge WebRTC listening on http://%s:%d", args.host, args.port)
    log.info("  POST /offer  POST /candidate  GET /health")
    web.run_app(app, host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
