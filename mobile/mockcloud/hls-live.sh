#!/usr/bin/env bash
# Live HLS feeder — the closest thing to a real Edge stream without an Edge.
#
# Loops media/camera.mp4 into a rolling HLS playlist under media/hls so the app's
# live panel shows actual moving pixels. Kill this process and the panel goes back to
# "缓冲中"; that is the honest behaviour of a viewer with no upstream.
#
# Usage:  ./hls-live.sh          (foreground; Ctrl-C to stop)
#         ./hls-live.sh --bg     (detach)

set -u
cd "$(dirname "$0")"

SRC="media/camera.mp4"
OUT="media/hls"

[ -f "$SRC" ] || { echo "missing $SRC"; exit 1; }
mkdir -p "$OUT"

# Clear stale segments so the playlist does not reference dead files from a prior run.
rm -f "$OUT"/seg*.ts "$OUT"/index.m3u8 2>/dev/null

ARGS=(
  -re -stream_loop -1 -i "$SRC"
  -c:v libx264 -preset veryfast -tune zerolatency
  -profile:v baseline -level 3.1 -pix_fmt yuv420p
  -g 48 -keyint_min 48 -sc_threshold 0
  -b:v 900k -maxrate 1000k -bufsize 1800k
  -c:a aac -b:a 64k -ac 2
  -f hls
  -hls_time 2
  -hls_list_size 6
  -hls_flags delete_segments+omit_endlist+independent_segments
  -hls_segment_filename "$OUT/seg%d.ts"
  "$OUT/index.m3u8"
)

echo "feeder: $SRC -> $OUT/index.m3u8 (looping)"
if [ "${1:-}" = "--bg" ]; then
  nohup ffmpeg -hide_banner -loglevel warning "${ARGS[@]}" >/tmp/hls-live.log 2>&1 &
  echo "pid $!"
else
  exec ffmpeg -hide_banner -loglevel warning "${ARGS[@]}"
fi
