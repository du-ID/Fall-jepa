/**
 * Fall-JEPA Mock Cloud — for Member B (Mobile Android) independent development
 * Mimics Member A's Cloud backend per v1.0 contract.
 *
 * Protocols: HTTPS REST (auth/business), WebSocket (realtime telemetry & alarms),
 *            Push simulation (in-app events), WebRTC live-session token issuance.
 *
 * Run:  npm start   (or: node src/server.js)
 * Env:  PORT        (default 8080)
 */
const express = require('express');
const jwt = require('jsonwebtoken');
const { WebSocketServer, WebSocket } = require('ws');
const http = require('http');
const crypto = require('crypto');
const path = require('path');
const fs = require('fs');
const { URL } = require('url');

/* ------------------------------------------------------------------ *
 *  Config / constants
 * ------------------------------------------------------------------ */
const PORT = Number(process.env.PORT) || 8080;
const JWT_SECRET = process.env.JWT_SECRET || 'fall-jepa-mock-secret-change-me';
const JWT_EXPIRES_IN = Number(process.env.JWT_EXPIRES_IN) || 3600; // seconds
const REFRESH_EXPIRES_IN = 7 * 24 * 3600; // 7 days (seconds)
const WS_PUSH_INTERVAL = Number(process.env.WS_PUSH_INTERVAL) || 5000; // ms

const RISK_LEVELS = ['SAFE', 'WATCH', 'WARNING', 'CRITICAL'];
const ALARM_STATES = ['NEW', 'ASSIGNED', 'ACKNOWLEDGED', 'IN_PROGRESS', 'RESOLVED'];
const RESOLVE_RESULTS = [
  'CONFIRMED_FALL', 'FALSE_ALARM', 'NEAR_FALL', 'NO_PERSON', 'DEVICE_ERROR', 'UNKNOWN',
];
const uuid = () => crypto.randomUUID();

/* ------------------------------------------------------------------ *
 *  In-memory "database" (resets each process start)
 * ------------------------------------------------------------------ */
const db = {
  users: [],        // { user_id, username, password, role, resident_id, nickname }
  residents: [],    // { resident_id, name, age, gender, room, care_level, device_id }
  devices: [],      // { device_id, name, model, status: ONLINE|OFFLINE, camera_id, last_seen, telemetry }
  events: [],       // { event_id, resident_id, device_id, camera_id, risk, risk_level, model_version, created_at, video_object_key, duration }
  alarms: [],       // { alarm_id, event_id, resident_id, device_id, state, result, handler_user_id, handler_name, notes, created_at, updated_at, risk, risk_level }
  feedback: [],     // { feedback_id, event_id, alarm_id?, result, notes, created_at, user_id }
  tokens: new Map(),// refresh_token -> { user_id, exp }
  pushRegistrations: new Map(),
};

/* Sample seed data so the app has something to show immediately. */
function seed() {
  const residentId = uuid(); const camId = uuid(); const devId = uuid(); const userId = uuid();

  db.residents.push({
    resident_id: residentId, name: '张奶奶', age: 82, gender: 'F', room: 'B-301',
    care_level: 'HIGH', device_id: devId,
  });

  db.users.push({
    user_id: userId, username: 'family', password: 'demo1234',
    role: 'FAMILY', resident_id: residentId, nickname: 'Test Family',
  });

  db.devices.push({
    device_id: devId, name: '客厅摄像头', model: 'Fall-JEPA Edge v1',
    status: 'ONLINE', camera_id: camId, last_seen: Date.now(),
    telemetry: {
      risk: 0.12, risk_level: 'SAFE', fps: 25, cpu: 42, gpu: 61, memory: 38,
      model_version: '1.3.0', camera_status: 'OK',
    },
  });

  // A second room, so multi-device behaviour is exercised rather than assumed. One camera
  // never shows a switcher, so a single-device seed made that whole path untestable.
  const residentId2 = uuid(); const camId2 = uuid(); const devId2 = uuid();
  db.residents.push({
    resident_id: residentId2, name: '李爷爷', age: 79, gender: 'M', room: 'B-302',
    care_level: 'MEDIUM', device_id: devId2,
  });
  db.devices.push({
    device_id: devId2, name: '卧室摄像头', model: 'Fall-JEPA Edge v1',
    status: 'ONLINE', camera_id: camId2, last_seen: Date.now(),
    telemetry: {
      risk: 0.05, risk_level: 'SAFE', fps: 25, cpu: 31, gpu: 44, memory: 29,
      model_version: '1.3.0', camera_status: 'OK',
    },
  });

  // A couple of historical events so Event History is not empty.
  const mkEvent = (risk, riskLevel, hoursAgo, dur) => {
    const created = Date.now() - hoursAgo * 3600 * 1000;
    const evt = {
      event_id: uuid(), resident_id: residentId, device_id: devId, camera_id: camId,
      risk, risk_level: riskLevel, model_version: '1.3.0', created_at: created,
      video_object_key: `events/${created}-demo.mp4`, duration: dur,
    };
    db.events.push(evt);
    return evt;
  };
  const e1 = mkEvent(0.91, 'CRITICAL', 2, 9);
  mkEvent(0.55, 'WARNING', 26, 8);
  mkEvent(0.34, 'WATCH', 50, 6);

  db.alarms.push({
    alarm_id: uuid(), event_id: e1.event_id, resident_id: residentId, device_id: devId,
    state: 'RESOLVED', result: 'FALSE_ALARM', handler_user_id: userId, handler_name: 'Test Family',
    notes: '演示样本：属误报。', created_at: e1.created_at, updated_at: e1.created_at + 3600000,
    risk: e1.risk, risk_level: e1.risk_level,
  });
}

seed();

/* ------------------------------------------------------------------ *
 *  Response envelope (per Section 8)
 * ------------------------------------------------------------------ */
function ok(res, data) { res.json({ success: true, data, trace_id: uuid() }); }
function fail(res, status, code, message) {
  res.status(status).json({ success: false, error: { code, message }, trace_id: uuid() });
}
function wa(msg, payload = {}) {
  return {
    protocol_version: '1.0', message_id: uuid(), message_type: msg,
    device_id: payload.device_id ?? db.devices[0]?.device_id,
    trace_id: uuid(), published_at: Date.now(), payload,
  };
}

/* ------------------------------------------------------------------ *
 *  JWT auth helpers
 * ------------------------------------------------------------------ */
function signTokens(user) {
  const access = jwt.sign(
    { sub: user.user_id, role: user.role, resident_id: user.resident_id },
    JWT_SECRET, { expiresIn: JWT_EXPIRES_IN },
  );
  // refresh tokens in jwt are not kept client-side MS/expr checks; store revocable:
  const refresh = uuid() + '.' + user.user_id;
  db.tokens.set(refresh, { user_id: user.user_id, exp: Date.now() + REFRESH_EXPIRES_IN * 1000 });
  return { access, refresh };
}

function authUserFromReq(req) {
  const h = req.headers['authorization'] || '';
  if (!h.startsWith('Bearer ')) return null;
  try { return jwt.verify(h.slice(7), JWT_SECRET); } catch { return null; }
}

function findUser(userId) { return db.users.find((u) => u.user_id === userId); }

/* ------------------------------------------------------------------ *
 *  Express app
 * ------------------------------------------------------------------ */
const app = express();
app.use(express.json());
// CORS — allow the demo dashboard (file:// or localhost origin) to call the API
app.use((req, res, next) => {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET,POST,PUT,DELETE,OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type,Authorization');
  if (req.method === 'OPTIONS') return res.sendStatus(204);
  next();
});
// Serve the demo dashboard + mock media statically from ../public and ../media
app.use(express.static(path.join(__dirname, '../public')));
app.use('/mock/media', express.static(path.join(__dirname, '../media')));

/** Auth-required middleware. */
function requireAuth(req, res, next) {
  const u = authUserFromReq(req);
  if (!u) return fail(res, 401, 'UNAUTHORIZED', 'Missing or invalid Bearer token');
  req.user = u;
  next();
}
/** Fills req.user with null if absent (for optional-auth routes). */
function optionalAuth(req, _res, next) { req.user = authUserFromReq(req); next(); }

function respOf(residentId) {
  const resi = db.residents.find((r) => r.resident_id === residentId);
  const dev = db.devices.find((d) => d.device_id === (resi && resi.device_id));
  return {
    resident_id: residentId,
    device_id: dev ? dev.device_id : null,
    device_status: dev ? dev.status : 'OFFLINE',
    risk: dev ? dev.telemetry.risk : null,
    risk_level: dev ? dev.telemetry.risk_level : null,
    model_version: dev ? dev.telemetry.model_version : null,
    updated_at: Date.now(),
  };
}

/* ------------------------------------------------------------------ *
 *  AUTH  (Section 2.2 / 3.2)
 * ------------------------------------------------------------------ */
app.post('/api/v1/auth/login', (req, res) => {
  const { username, password } = req.body || {};
  const user = db.users.find((u) => u.username === username && u.password === password);
  if (!user) return fail(res, 401, 'INVALID_CREDENTIALS', 'Wrong username or password');
  const { access, refresh } = signTokens(user);
  ok(res, {
    access_token: access, refresh_token: refresh, expires_in: JWT_EXPIRES_IN,
    user: { user_id: user.user_id, role: user.role, nickname: user.nickname, resident_id: user.resident_id },
  });
});

app.post('/api/v1/auth/refresh', (req, res) => {
  const { refresh_token } = req.body || {};
  const rec = refresh_token && db.tokens.get(refresh_token);
  if (!rec || rec.exp < Date.now()) {
    return fail(res, 401, 'INVALID_REFRESH_TOKEN', 'Refresh token invalid or expired');
  }
  const user = findUser(rec.user_id);
  if (!user) return fail(res, 401, 'USER_NOT_FOUND', 'User no longer exists');
  const { access, refresh } = signTokens(user);
  db.tokens.delete(refresh_token); // rotate
  ok(res, { access_token: access, refresh_token: refresh, expires_in: JWT_EXPIRES_IN });
});

app.post('/api/v1/auth/logout', requireAuth, (req, res) => {
  const { refresh_token } = req.body || {};
  if (refresh_token) db.tokens.delete(refresh_token);
  ok(res, { logged_out: true });
});

/* ------------------------------------------------------------------ *
 *  RESIDENT  (Home)
 * ------------------------------------------------------------------ */
app.put('/api/v1/push/registrations/:installationId', requireAuth, (req, res) => {
  const { token, provider } = req.body || {};
  if (provider !== 'FCM' || typeof token !== 'string' || !token.trim() || token.length > 4096) {
    return fail(res, 400, 'INVALID_PUSH_REGISTRATION', 'Provide a valid FCM registration token');
  }
  db.pushRegistrations.set(req.params.installationId, { token, user_id: req.user.sub });
  ok(res, { registered: true });
});

app.delete('/api/v1/push/registrations/:installationId', requireAuth, (req, res) => {
  const id = req.params.installationId;
  if (db.pushRegistrations.get(id)?.user_id === req.user.sub) db.pushRegistrations.delete(id);
  ok(res, { registered: false });
});

app.get('/api/v1/residents', requireAuth, (req, res) => {
  const list = db.residents.map((r) => ({
    resident_id: r.resident_id, name: r.name, age: r.age, gender: r.gender,
    room: r.room, care_level: r.care_level, device_id: r.device_id,
  }));
  ok(res, list);
});

app.get('/api/v1/residents/:id', requireAuth, (req, res) => {
  const r = db.residents.find((x) => x.resident_id === req.params.id);
  if (!r) return fail(res, 404, 'RESIDENT_NOT_FOUND', 'Resident not found');
  ok(res, r);
});

/* ------------------------------------------------------------------ *
 *  DEVICE  (Device Status)
 * ------------------------------------------------------------------ */
app.get('/api/v1/devices', requireAuth, (req, res) => {
  ok(res, db.devices.map((d) => ({
    device_id: d.device_id, name: d.name, model: d.model,
    status: d.status, camera_id: d.camera_id, last_seen: d.last_seen,
  })));
});

app.get('/api/v1/devices/:id', requireAuth, (req, res) => {
  const d = db.devices.find((x) => x.device_id === req.params.id);
  if (!d) return fail(res, 404, 'DEVICE_NOT_FOUND', 'Device not found');
  ok(res, d);
});

/* ------------------------------------------------------------------ *
 *  STATUS  (Home / Current Status) — envelope per Section 3.3
 * ------------------------------------------------------------------ */
app.get('/api/v1/status', requireAuth, (req, res) => {
  ok(res, respOf(req.user.resident_id));
});

app.get('/api/v1/residents/:id/status', requireAuth, (req, res) => {
  ok(res, respOf(req.params.id));
});

/* ------------------------------------------------------------------ *
 *  EVENTS  (Section 2.5 / 3.7 / 5.4)
 * ------------------------------------------------------------------ */
function eventResponse(e) {
  const latestAlarm = db.alarms.find((a) => a.event_id === e.event_id);
  const fb = db.feedback.findLast((f) => f.event_id === e.event_id);
  return {
    ...e,
    video_url: e.video_object_key ? `/mock/videos/${encodeURIComponent(e.video_object_key)}` : null,
    alarm: latestAlarm ? {
      alarm_id: latestAlarm.alarm_id, state: latestAlarm.state, result: latestAlarm.result,
      handler_name: latestAlarm.handler_name, notes: latestAlarm.notes,
    } : null,
    feedback: fb ? { result: fb.result, notes: fb.notes } : null,
  };
}

app.get('/api/v1/events', requireAuth, (req, res) => {
  const list = [...db.events].sort((a, b) => b.created_at - a.created_at).map(eventResponse);
  ok(res, list);
});

app.get('/api/v1/events/:id', requireAuth, (req, res) => {
  const e = db.events.find((x) => x.event_id === req.params.id);
  if (!e) return fail(res, 404, 'EVENT_NOT_FOUND', 'Event not found');
  ok(res, eventResponse(e));
});

app.post('/api/v1/events', requireAuth, (req, res) => {
  // Admin-ish helper: allow pushing a synthetic event for testing.
  const { resident_id, risk, risk_level, duration = 8 } = req.body || {};
  const resi = db.residents.find((r) => r.resident_id === resident_id && r.resident_id === req.user.resident_id);
  if (!resi) return fail(res, 404, 'RESIDENT_NOT_FOUND', 'Resident not found');
  const dev = db.devices.find((d) => d.device_id === resi.device_id);
  const evt = {
    event_id: uuid(), resident_id: resi.resident_id, device_id: dev && dev.device_id,
    camera_id: dev && dev.camera_id, risk: Number(risk) || 0.8,
    risk_level: RISK_LEVELS.includes(risk_level) ? risk_level : 'WARNING',
    model_version: dev ? dev.telemetry.model_version : '1.3.0',
    created_at: Date.now(), video_object_key: `events/${Date.now()}-synthetic.mp4`, duration,
  };
  db.events.push(evt);
  ok(res, evt);
});

/* ------------------------------------------------------------------ *
 *  ALARMS  (Section 2.6 / 3.4 / 3.5 / 3.6 / 5.3)
 * ------------------------------------------------------------------ */
app.get('/api/v1/alarms', requireAuth, (req, res) => {
  const { state } = req.query || {};
  let list = [...db.alarms].sort((a, b) => b.created_at - a.created_at);
  if (state) list = list.filter((a) => a.state === state);
  ok(res, list);
});

app.get('/api/v1/alarms/:id', requireAuth, (req, res) => {
  const a = db.alarms.find((x) => x.alarm_id === req.params.id);
  if (!a) return fail(res, 404, 'ALARM_NOT_FOUND', 'Alarm not found');
  ok(res, a);
});

const alarmStateGuard = (allowed) => (req, res, next) => {
  const a = db.alarms.find((x) => x.alarm_id === req.params.id);
  if (!a) return fail(res, 404, 'ALARM_NOT_FOUND', 'Alarm not found');
  if (!allowed.includes(a.state)) {
    return fail(res, 409, 'INVALID_ALARM_STATE', `Cannot transition from state ${a.state}`);
  }
  req.alarm = a;
  next();
};

app.post('/api/v1/alarms/:id/assign', requireAuth, alarmStateGuard(['NEW']), (req, res) => {
  const a = req.alarm;
  a.state = 'ASSIGNED';
  const cur = findUser(req.user.sub);
  a.handler_user_id = cur && cur.user_id;
  a.handler_name = cur && cur.nickname;
  a.updated_at = Date.now();
  broadcast({ message_type: 'ALARM_UPDATED', payload: a });
  ok(res, a);
});

app.post('/api/v1/alarms/:id/acknowledge', requireAuth, alarmStateGuard(['ASSIGNED', 'IN_PROGRESS']), (req, res) => {
  const a = req.alarm;
  a.state = 'ACKNOWLEDGED';
  a.updated_at = Date.now();
  broadcast({ message_type: 'ALARM_UPDATED', payload: a });
  ok(res, a);
});

app.post('/api/v1/alarms/:id/resolve', requireAuth, alarmStateGuard(['NEW', 'ASSIGNED', 'ACKNOWLEDGED', 'IN_PROGRESS']), (req, res) => {
  const a = req.alarm;
  const { result, notes } = req.body || {};
  if (!RESOLVE_RESULTS.includes(result)) {
    return fail(res, 400, 'INVALID_RESULT', `result must be one of: ${RESOLVE_RESULTS.join(', ')}`);
  }
  a.state = 'RESOLVED';
  a.result = result;
  if (notes) a.notes = notes;
  a.updated_at = Date.now();
  const cur = findUser(req.user.sub);
  a.handler_user_id = cur && cur.user_id;
  a.handler_name = cur && cur.nickname;
  broadcast({ message_type: 'ALARM_UPDATED', payload: a });
  ok(res, a);
});

app.post('/api/v1/alarms/:id/feedback', requireAuth, (req, res) => {
  const a = db.alarms.find((x) => x.alarm_id === req.params.id);
  if (!a) return fail(res, 404, 'ALARM_NOT_FOUND', 'Alarm not found');
  const { result, notes } = req.body || {};
  if (!RESOLVE_RESULTS.includes(result)) {
    return fail(res, 400, 'INVALID_RESULT', `result must be one of: ${RESOLVE_RESULTS.join(', ')}`);
  }
  const fb = {
    feedback_id: uuid(), event_id: a.event_id, alarm_id: a.alarm_id,
    result, notes: notes || '', created_at: Date.now(), user_id: req.user.sub,
  };
  db.feedback.push(fb);
  ok(res, fb);
});

/* ------------------------------------------------------------------ *
 *  MODEL  (AI center placeholder — Section 2.9 / 5.6)
 * ------------------------------------------------------------------ */
app.get('/api/v1/models', requireAuth, (_req, res) => {
  ok(res, [{
    model_id: 'model-001', model_version: '1.3.0', name: 'Fall-JEPA Detection',
    status: 'ACTIVE', deployed_at: Date.now() - 30 * 24 * 3600 * 1000,
  }]);
});

/* ------------------------------------------------------------------ *
 *  Live video — temp token + signaling  (Section 2.x / 3.9 / 5.7)
 * ------------------------------------------------------------------ */
app.post('/api/v1/live/session', requireAuth, (req, res) => {
  const deviceId = req.query.device_id;
  const d = db.devices.find((x) => x.status === 'ONLINE' && (!deviceId || x.device_id === deviceId));
  if (!d) return fail(res, 503, 'NO_ONLINE_DEVICE', 'No online device for live session');
  const token = jwt.sign(
    { purpose: 'LIVE', device_id: d.device_id, user_id: req.user.sub, ttl: 90 },
    JWT_SECRET, { expiresIn: 90 },
  );
  ok(res, {
    token,
    device_id: d.device_id,
    expires_in: 90,
    signaling_url: `ws://localhost:${PORT}/ws/live`,
    iceServers: [{ urls: ['stun:stun.l.google.com:19302'] }],
    // A playable feed, so the client renders real pixels before an Edge exists.
    // A real deployment returns an Edge signaling URL here instead and the app
    // switches route to WebRtc; the field is additive so nothing breaks either way.
    // Derive the media host from the caller instead of hardcoding one.
    // `10.0.2.2` is the Android emulator's alias for the host loopback and is unreachable
    // from a desktop browser, so a fixed value breaks whichever client it was not written
    // for. Using the request's own Host header gives each client a URL it can actually open.
    hls_url: `${req.protocol}://${req.get('host')}/mock/videos/live/index.m3u8`,
    media_ready: true,
  });
});

app.post('/api/v1/live/offer', requireAuth, (req, res) => {
  // MVP: echo back the SDP offer + a fake answer so clients can exercise the flow.
  // A real Edge answers with its own SDP; this mock keeps the client path honest.
  const { sdp } = req.body || {};
  ok(res, { sdp: sdp ? `v=0\nmock_answer_for_${sdp.slice(0, 20)}` : 'v=0\nmock_answer' });
});

// ICE candidates are best-effort: the mock accepts and drops them, so a client's
// trickle path is exercised end to end without needing a real peer.
app.post('/api/v1/live/candidate', requireAuth, (req, res) => {
  ok(res, { accepted: true });
});

/* ------------------------------------------------------------------ *
 *  Mock video serving (simulates OBS download)
 * ------------------------------------------------------------------ */
// HLS live feed: the closest thing to a real Edge stream without an Edge.
// Served ahead of the generic video route so /mock/videos/live/index.m3u8 resolves
// to the ffmpeg-generated playlist rather than the placeholder MP4.
app.get('/mock/videos/live/*splat', (req, res) => {
  const rel = decodeURIComponent(req.params.splat || 'index.m3u8');
  const p = path.join(__dirname, '../media/hls', rel);
  if (!fs.existsSync(p)) {
    return res.status(404).json({ success: false, error: { code: 'NOT_FOUND', message: rel } });
  }
  if (rel.endsWith('.m3u8')) {
    // A live playlist must never be cached: the client polls it for new segments.
    res.setHeader('Content-Type', 'application/vnd.apple.mpegurl');
    res.setHeader('Cache-Control', 'no-cache, no-store, must-revalidate');
  } else {
    res.setHeader('Content-Type', 'video/mp2t');
    res.setHeader('Cache-Control', 'no-cache');
  }
  res.sendFile(p);
});

app.get('/mock/videos/*splat', (req, res) => {
  const key = decodeURIComponent(req.params.splat);
  const rel = key.replace(/^events\//, '').replace(/\//g, '_');
  const p = path.join(__dirname, '../media', rel);
  if (!fs.existsSync(p)) {
    // Generate a tiny placeholder MP4 on demand so Playback has something to render.
    const placeholder = path.join(__dirname, '../media', 'demo.mp4');
    if (fs.existsSync(placeholder)) {
      res.download(placeholder, rel.endsWith('.mp4') ? rel : 'demo.mp4');
      return res;
    }
    return fail(res, 404, 'VIDEO_NOT_FOUND', `No mock video for ${key}`);
  }
  res.download(p);
});

/* ------------------------------------------------------------------ *
 *  Health
 * ------------------------------------------------------------------ */
app.get('/health', (_req, res) => ok(res, { status: 'UP', version: '1.0.0', time: Date.now() }));

/* ------------------------------------------------------------------ *
 *  WebSocket — realtime telemetry/alarm push (Sections 2.4 / 2.6 / 3.3)
 * ------------------------------------------------------------------ */
const server = http.createServer(app);
const wss = new WebSocketServer({ server, path: '/ws' });

function broadcast(msg) {
  const frame = JSON.stringify(wa(msg.message_type, msg.payload || msg));
  for (const c of wss.clients) {
    if (c.readyState === WebSocket.OPEN) c.send(frame);
  }
}

wss.on('connection', (ws) => {
  // A lightweight token check over the first message (sub) is enough for a mock.
  ws.send(JSON.stringify({ type: 'HELLO', payload: { connected: true }, published_at: Date.now() }));
});

/** Periodically mutate telemetry + push. Risk wanders; occasionally alarms fire. */
let timer = null;
function startTelemetryLoop() {
  timer = setInterval(() => {
    const dev = db.devices[0];
    if (!dev) return;
    const prev = dev.telemetry.risk;
    const next = Math.max(0, Math.min(1, prev + (Math.random() - 0.5) * 0.06));
    const level = next < 0.3 ? 'SAFE' : next < 0.5 ? 'WATCH' : next < 0.7 ? 'WARNING' : 'CRITICAL';
    dev.telemetry.risk = next;
    dev.telemetry.risk_level = level;
    dev.last_seen = Date.now();
    const resi = db.residents.find((r) => r.device_id === dev.device_id);
    broadcast({ message_type: 'STATUS_UPDATE', payload: respOf(resi ? resi.resident_id : dev.camera_id) });
    broadcast({ message_type: 'TELEMETRY_UPDATE', payload: { ...dev.telemetry, device_id: dev.device_id } });
    if (level === 'CRITICAL' && Math.random() < 0.35) maybeFireAlarm(dev);
  }, WS_PUSH_INTERVAL);
}

function maybeFireAlarm(dev) {
  const resi = db.residents.find((r) => r.device_id === dev.device_id);
  if (!resi) return;
  const evt = {
    event_id: uuid(), resident_id: resi.resident_id, device_id: dev.device_id,
    camera_id: dev.camera_id, risk: dev.telemetry.risk, risk_level: 'CRITICAL',
    model_version: dev.telemetry.model_version, created_at: Date.now(),
    video_object_key: `events/${Date.now()}-live.mp4`, duration: 9,
  };
  db.events.push(evt);
  const alarm = {
    alarm_id: uuid(), event_id: evt.event_id, resident_id: resi.resident_id,
    device_id: dev.device_id, state: 'NEW', result: null, handler_user_id: null,
    handler_name: null, notes: null, created_at: Date.now(), updated_at: Date.now(),
    risk: evt.risk, risk_level: evt.risk_level,
  };
  db.alarms.push(alarm);
  broadcast({ message_type: 'ALARM_NEW', payload: alarm });
  broadcast({ message_type: 'PUSH', payload: { type: 'ALARM', alarm_id: alarm.alarm_id, resident_id: resi.resident_id } });
}

/* ------------------------------------------------------------------ *
 *  Boot
 * ------------------------------------------------------------------ */
// Test hook — allows the e2e harness to inject a deterministic NEW alarm.
function injectAlarm({ risk_level = 'CRITICAL', risk = 0.9 } = {}) {
  const dev = db.devices[0];
  const resi = dev && db.residents.find((r) => r.device_id === dev.device_id);
  if (!dev || !resi) return null;
  const evt = {
    event_id: uuid(), resident_id: resi.resident_id, device_id: dev.device_id,
    camera_id: dev.camera_id, risk, risk_level,
    model_version: dev.telemetry.model_version, created_at: Date.now(),
    video_object_key: `events/${Date.now()}-manual.mp4`, duration: 9,
  };
  db.events.push(evt);
  const alarm = {
    alarm_id: uuid(), event_id: evt.event_id, resident_id: resi.resident_id,
    device_id: dev.device_id, state: 'NEW', result: null, handler_user_id: null,
    handler_name: null, notes: null, created_at: Date.now(), updated_at: Date.now(),
    risk, risk_level,
  };
  db.alarms.push(alarm);
  broadcast({ message_type: 'ALARM_NEW', payload: alarm });
  broadcast({ message_type: 'PUSH', payload: { type: 'ALARM', alarm_id: alarm.alarm_id, resident_id: resi.resident_id } });
  return alarm;
}

/**
 * Demo trigger: fire a synthetic alarm now.
 *
 * The telemetry loop raises alarms on its own eventually, but a demo — and any test of the
 * push path — needs one on demand. Guarded by auth so it is not an open endpoint.
 */
app.post('/api/v1/mock/alarm', requireAuth, (req, res) => {
  const { risk_level = 'CRITICAL', risk = 0.9 } = req.body || {};
  const alarm = injectAlarm({ risk_level, risk: Number(risk) });
  if (!alarm) return fail(res, 409, 'NO_DEVICE', 'No device available to raise an alarm');
  ok(res, alarm);
});

module.exports = { app, server, _test: { db, injectAlarm, startTelemetryLoop } };
if (require.main === module) {
  server.listen(PORT, () => {
    console.log(`\n  Fall-JEPA Mock Cloud  v1.0.0  (for Member B / Mobile)\n`);
    console.log(`  REST      http://localhost:${PORT}/api/v1/...`);
    console.log(`  WebSocket ws://localhost:${PORT}/ws`);
    console.log(`  Health    http://localhost:${PORT}/health`);
    console.log(`\n  Demo account:  username = family   password = demo1234\n`);
    startTelemetryLoop();
  });
}
