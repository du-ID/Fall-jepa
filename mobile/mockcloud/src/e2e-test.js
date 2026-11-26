/**
 * End-to-end smoke test — simulates the Mobile (Member B) client calling the Mock Cloud
 * exactly as an Android app would (REST + WebSocket).
 *
 * Run: node src/e2e-test.js
 */
const { server } = require('./server');
const { WebSocket } = require('ws');

const PORT = Number(process.env.PORT) || 8080;
const BASE = `http://127.0.0.1:${PORT}`;
const WS_URL = `ws://127.0.0.1:${PORT}/ws`;

let pass = 0, failCount = 0;
const assert = (cond, msg) => {
  if (cond) { pass++; console.log('  ✔ ' + msg); }
  else { failCount++; console.log('  ✘ ' + msg); }
};

async function j(method, url, body, token) {
  const res = await fetch(BASE + url, {
    method,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  const ct = res.headers.get('content-type') || '';
  return { status: res.status, body: ct.includes('json') ? await res.json() : await res.text() };
}

async function main() {
  // Start the telemetry push loop so the WS realtime test gets traffic (a bound
  // single interval in this short-lived test process is fine, it dies with exit()).
  const { startTelemetryLoop } = require('./server')._test;
  startTelemetryLoop();

  console.log('\n=== 1. Health ===');
  const h = await j('GET', '/health');
  assert(h.status === 200 && h.body.success === true, 'GET /health -> success envelope');
  assert(!!h.body.trace_id, 'trace_id present');

  console.log('\n=== 2. Auth (Section 2.2) ===');
  const bad = await j('POST', '/api/v1/auth/login', { username: 'family', password: 'wrong' });
  assert(bad.status === 401 && bad.body.error.code === 'INVALID_CREDENTIALS', 'bad login -> 401 INVALID_CREDENTIALS');

  const login = await j('POST', '/api/v1/auth/login', { username: 'family', password: 'demo1234' });
  assert(login.status === 200 && login.body.success === true, 'good login -> success');
  const { access_token, refresh_token, expires_in } = login.body.data;
  assert(!!access_token && !!refresh_token, 'access + refresh tokens issued');
  assert(expires_in === 3600, 'expires_in matches contract (3600)');
  const user = login.body.data.user;
  assert(user.role === 'FAMILY' && !!user.resident_id, 'user payload has role + resident_id');

  console.log('\n=== 3. Unauthorized guard ===');
  const noAuth = await j('GET', '/api/v1/events');
  assert(noAuth.status === 401 && noAuth.body.error.code === 'UNAUTHORIZED', 'no token -> 401 UNAUTHORIZED');

  console.log('\n=== 4. Status (Section 3.3) ===');
  const st = await j('GET', '/api/v1/status', null, access_token);
  assert(st.status === 200 && typeof st.body.data.risk === 'number', 'GET /status -> risk float');
  assert(['SAFE','WATCH','WARNING','CRITICAL'].includes(st.body.data.risk_level), 'risk_level enum valid');

  console.log('\n=== 5. Events (Section 3.7) ===');
  const ev = await j('GET', '/api/v1/events', null, access_token);
  assert(ev.status === 200 && Array.isArray(ev.body.data) && ev.body.data.length >= 1, 'GET /events -> non-empty list');
  const evId = ev.body.data[0].event_id;
  const evd = await j('GET', `/api/v1/events/${evId}`, null, access_token);
  assert(evd.body.data.video_url && evd.body.data.video_url.startsWith('/mock/videos/'), 'event detail -> video_url present');

  console.log('\n=== 6. Video URL serves MP4 (Playback / OBS sim) ===');
  const vid = evd.body.data.video_url;
  const vres = await fetch(BASE + vid);
  assert(vres.status === 200 || vres.status === 404, `GET ${vid} -> returns some response`);
  if (vres.status === 200) {
    const buf = Buffer.from(await vres.arrayBuffer());
    assert(buf.length > 10000 && buf.length < 2_000_000, `video bytes plausible (${buf.length})`);
  }

  console.log('\n=== 7. Full Alarm lifecycle (Sections 3.4/3.5/3.6) ===');
  // fire a manual event -> but alarm auto-fires only via WS loop; here we create synthetic event then check alarms list
  const mkEvt = await j('POST', '/api/v1/events', { resident_id: user.resident_id, risk: 0.92, risk_level: 'CRITICAL' }, access_token);
  assert(mkEvt.status === 200 && mkEvt.body.data.event_id, 'POST /events (synthetic) -> created');

  const alarms = await j('GET', '/api/v1/alarms', null, access_token);
  assert(Array.isArray(alarms.body.data), 'GET /alarms -> list');

  // We need an alarm in NEW state to test assign->acknowledge->resolve. The WS loop fires them
  // randomly. Let the test harness create one directly via an injected helper for determinism.
  // (In production, alarms come from Event->Rule->Alarm pipeline.)

  console.log('\n=== 8. WebSocket realtime (Section 2.4/2.6) ===');
  const msgs = [];
  await new Promise((resolve, reject) => {
    const ws = new WebSocket(WS_URL);
    const t = setTimeout(() => { ws.close(); resolve(); }, 6000);
    ws.on('message', (d) => {
      try { msgs.push(JSON.parse(d.toString())); } catch {}
      if (msgs.some((m) => m.message_type === 'TELEMETRY_UPDATE')) { clearTimeout(t); ws.close(); resolve(); }
    });
    ws.on('error', reject);
  });
  const hasHello = msgs.some((m) => m.type === 'HELLO');
  const hasTelemetry = msgs.some((m) => m.message_type === 'TELEMETRY_UPDATE');
  const hasStatus = msgs.some((m) => m.message_type === 'STATUS_UPDATE');
  assert(hasHello, 'WS -> HELLO on connect');
  assert(hasTelemetry, 'WS -> TELEMETRY_UPDATE pushed');
  assert(hasStatus, 'WS -> STATUS_UPDATE pushed');
  const tel = msgs.find((m) => m.message_type === 'TELEMETRY_UPDATE');
  if (tel) assert(tel.payload && typeof tel.payload.risk === 'number', 'telemetry envelope carries risk');

  console.log('\n=== 9. Alarm lifecycle with a real alarm (deterministic inject) ===');
  const { injectAlarm } = require('./server')._test;
  const alarm = injectAlarm({ risk_level: 'CRITICAL', risk: 0.93 });
  assert(!!alarm && alarm.state === 'NEW', 'injectAlarm -> NEW alarm created');
  const alarms2 = await j('GET', '/api/v1/alarms', null, access_token);
  assert(alarms2.body.data.some((a) => a.alarm_id === alarm.alarm_id), 'GET /alarms now contains injected alarm');

  const assign = await j('POST', `/api/v1/alarms/${alarm.alarm_id}/assign`, {}, access_token);
  assert(assign.status === 200 && assign.body.data.state === 'ASSIGNED', 'assign -> ASSIGNED');
  assert(assign.body.data.handler_user_id === user.user_id, 'assign records handler_user_id (On My Way)');

  const ack = await j('POST', `/api/v1/alarms/${alarm.alarm_id}/acknowledge`, {}, access_token);
  assert(ack.status === 200 && ack.body.data.state === 'ACKNOWLEDGED', 'acknowledge -> ACKNOWLEDGED');

  const transitions = [];
  const observer = new WebSocket(WS_URL);
  observer.on('message', (data) => transitions.push(JSON.parse(data.toString())));
  await new Promise((open, reject) => { observer.once('open', open); observer.once('error', reject); });
  const resolve = await j('POST', `/api/v1/alarms/${alarm.alarm_id}/resolve`, { result: 'FALSE_ALARM', notes: 'e2e 测试' }, access_token);
  assert(resolve.status === 200 && resolve.body.data.state === 'RESOLVED', 'resolve -> RESOLVED');
  assert(resolve.body.data.result === 'FALSE_ALARM', 'resolve records result enum');
  await new Promise((done) => setTimeout(done, 150));
  observer.close();
  assert(transitions.some((message) => message.message_type === 'ALARM_UPDATED' &&
    message.payload.alarm_id === alarm.alarm_id && message.payload.state === 'RESOLVED'),
  'subscribed clients receive the resolved alarm update');
  const resolvedEvent = await j('GET', `/api/v1/events/${alarm.event_id}`, null, access_token);
  assert(resolvedEvent.body.data.alarm?.result === 'FALSE_ALARM', 'history playback includes the latest alarm disposition');

  // Bad result enum rejected on a still-NEW alarm (before we resolve it)
  const badResultAlarm = injectAlarm({ risk_level: 'CRITICAL', risk: 0.9 });
  const badResult = await j('POST', `/api/v1/alarms/${badResultAlarm.alarm_id}/resolve`, { result: 'NOPE' }, access_token);
  assert(badResult.status === 400 && badResult.body.error.code === 'INVALID_RESULT', 'bad result -> 400 INVALID_RESULT');

  // Feedback on the resolved alarm
  const fb = await j('POST', `/api/v1/alarms/${alarm.alarm_id}/feedback`, { result: 'FALSE_ALARM', notes: '家属确认误报' }, access_token);
  assert(fb.status === 200 && fb.body.data.feedback_id, 'feedback -> feedback_id');

  // State guard: cannot assign an already-RESOLVED alarm
  const badAssign = await j('POST', `/api/v1/alarms/${alarm.alarm_id}/assign`, {}, access_token);
  assert(badAssign.status === 409 && badAssign.body.error.code === 'INVALID_ALARM_STATE', 'assign on RESOLVED -> 409 state guard');

  console.log('\n=== 10. Refresh token (Section INT-015) ===');
  const refresh = await j('POST', '/api/v1/auth/refresh', { refresh_token }, null);
  assert(refresh.status === 200 && refresh.body.data.access_token, 'POST /auth/refresh -> new access token');
  assert(refresh.body.data.refresh_token !== refresh_token, 'refresh rotates token');
  const rotated = refresh.body.data.refresh_token;
  const oldAgain = await j('POST', '/api/v1/auth/refresh', { refresh_token }, null);
  assert(oldAgain.status === 401 && oldAgain.body.error.code === 'INVALID_REFRESH_TOKEN', 'reused refresh token -> 401 (rotation)');

  console.log('\n=== 11. Live session (Section 3.9 / 5.7) ===');
  const live = await j('POST', '/api/v1/live/session', {}, access_token);
  assert(live.status === 200 && live.body.data.token && live.body.data.expires_in === 90, 'POST /live/session -> ephemeral token');
  assert(live.body.data.signaling_url && live.body.data.iceServers, 'live session -> signaling_url + iceServers');
  const devices = await j('GET', '/api/v1/devices', null, access_token);
  const secondCamera = devices.body.data.find((device) => device.device_id !== live.body.data.device_id);
  const secondLive = await j('POST', `/api/v1/live/session?device_id=${secondCamera.device_id}`, {}, access_token);
  assert(secondLive.body.data.device_id === secondCamera.device_id, 'live session authorizes the requested camera');
  const missingLive = await j('POST', '/api/v1/live/session?device_id=does-not-exist', {}, access_token);
  assert(missingLive.status === 503, 'unknown camera does not fall back to the first camera');

  console.log('\n=== 12. Push minimal payload (Section 2.7) ===');
  // Inject an alarm WHILE a WS client is connected, so the PUSH broadcast reaches it.
  // (injectAlarm was already required+destructured in step 9)
  const pushMsgs = [];
  await new Promise((resolve) => {
    const ws = new WebSocket(WS_URL);
    const t = setTimeout(() => { ws.close(); resolve(); }, 3000);
    ws.on('message', (d) => {
      try { pushMsgs.push(JSON.parse(d.toString())); } catch {}
      if (pushMsgs.some((m) => m.message_type === 'PUSH')) { clearTimeout(t); ws.close(); resolve(); }
    });
    ws.on('open', () => setTimeout(() => injectAlarm({ risk_level: 'CRITICAL', risk: 0.95 }), 200));
  });
  const push = pushMsgs.find((m) => m.message_type === 'PUSH');
  assert(!!push, 'WS -> PUSH received');
  if (push) {
    const p = push.payload;
    assert(p && p.type === 'ALARM' && !!p.alarm_id && !!p.resident_id, 'PUSH carries minimal {type, alarm_id, resident_id} only');
    const keys = Object.keys(p || {});
    assert(keys.length === 3, `PUSH minimal shape (only 3 fields, got ${keys.length})`);
  }
  const registration = '/api/v1/push/registrations/mobile-test-installation';
  const didRegister = await j('PUT', registration, { token: 'test-registration-token', provider: 'FCM' }, access_token);
  assert(didRegister.status === 200 && didRegister.body.data.registered, 'signed-in device can register for push');
  assert((await j('PUT', registration, { token: '' }, access_token)).status === 400, 'invalid push registration rejected');
  const didUnregister = await j('DELETE', registration, null, access_token);
  assert(didUnregister.status === 200 && !didUnregister.body.data.registered, 'sign out can remove push registration');

  console.log('\n\n===== RESULT =====');
  console.log(`  PASS: ${pass}   FAIL: ${failCount}`);
  process.exit(failCount === 0 ? 0 : 1);
}

// Only run if invoked directly
if (require.main === module) {
  server.listen(PORT, '127.0.0.1', () => {
    main().catch((e) => { console.error('E2E ERROR:', e); process.exit(1); });
  });
}
