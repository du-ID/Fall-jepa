"""Edge Simulator：模拟 Edge 设备向云端上报消息，验证「Edge -> Cloud -> 落库」链路。

使用 falljepa_contracts 构造消息，保证与契约一致。默认 4 台设备对应
Room101 SAFE / Room102 WARNING / Room103 CRITICAL / Room104 OFFLINE 四类场景。

模拟能力（均可通过参数调节，默认保持 4 房间行为）：
    - 风险演化：基线游走 -> 事件前攀升 -> 峰值触发 EVENT_CREATED -> 指数回落；
    - 运行指标：CPU/GPU/内存/帧率/队列随机游走，小概率短时异常（CPU 飙高、队列堆积、掉帧）；
    - 规模扩展：--rooms 增加房间、--residents-per-room 增加住户、--pc-every/--mobile-every 混入接入形态；
    - 生命周期：--offline-every 周期性离线并恢复，--command-fail-rate/--command-delay 模拟命令异常。

用法：
    python simulator.py --host 127.0.0.1 --port 8000 --devices 4 --interval 2 --rounds 5

    # 更丰富的演示数据
    python simulator.py --rooms 12 --residents-per-room 2 --pc-every 4 --mobile-every 5 \\
        --offline-every 20 --command-fail-rate 0.15 --keep-alive

依赖：httpx + falljepa_contracts（见 README）。
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import threading
import time
import uuid

import httpx

from live_server import start_live_server

from falljepa_contracts import (
    CommandResultPayload,
    DeviceStatusMessage,
    DeviceStatusPayload,
    EventCreatedMessage,
    EventCreatedPayload,
    HeartbeatMessage,
    HeartbeatPayload,
    RiskUpdateMessage,
    RiskUpdatePayload,
    TelemetryMessage,
    TelemetryPayload,
    UpdateResultPayload,
)

# 固定命名空间：使 device/camera/resident/room 的 ID 每次运行保持一致，便于复现验证
_NAMESPACE = uuid.UUID("6ba7b810-9dad-11d1-80b4-00c04fd430c8")

# 场景按固定顺序循环，默认 4 间与旧版 Room101-104 行为一致
SCENARIO_CYCLE = ["SAFE", "WARNING", "CRITICAL", "OFFLINE"]
# 基线区间留出上探空间，使「攀升 -> 事件 -> 回落」在曲线上可见（等级仍按阈值判定）
SCENARIO_RISK_RANGE = {
    "SAFE": (0.05, 0.15),
    "WARNING": (0.34, 0.52),
    "CRITICAL": (0.72, 0.88),
}

# 不同接入形态的常规运行区间（异常叠加前）：CPU / GPU / 内存 / 帧率 / 队列
DEVICE_PROFILES = {
    "EDGE": {"cpu": (30, 60), "gpu": (40, 75), "mem": (40, 60), "fps": (21, 28), "queue": (0, 3)},
    "PC": {"cpu": (10, 35), "gpu": (5, 25), "mem": (30, 55), "fps": (24, 30), "queue": (0, 2)},
    "MOBILE": {"cpu": (15, 40), "gpu": (10, 30), "mem": (35, 58), "fps": (18, 26), "queue": (0, 4)},
}


def stable_id(name: str) -> str:
    return str(uuid.uuid5(_NAMESPACE, name))


def now_ms() -> int:
    return int(time.time() * 1000)


def risk_level_of(risk: float) -> str:
    """风险等级按阈值推导，与云端告警规则的等级口径一致。"""
    if risk >= 0.7:
        return "CRITICAL"
    if risk >= 0.3:
        return "WARNING"
    return "SAFE"


def build_rooms(count: int) -> list[dict]:
    """生成房间列表：场景按 SAFE/WARNING/CRITICAL/OFFLINE 循环，名称 Room101 起递增。"""
    rooms = []
    for i in range(count):
        scenario = SCENARIO_CYCLE[i % len(SCENARIO_CYCLE)]
        rooms.append(
            {
                "name": f"Room{101 + i}",
                "scenario": scenario,
                "risk_range": SCENARIO_RISK_RANGE.get(scenario),
            }
        )
    return rooms


def pick_device_type(index: int, pc_every: int, mobile_every: int) -> tuple[str, str]:
    """按间隔混入 PC / 移动端接入形态；默认全部 EDGE + LINUX（与旧版一致）。"""
    n = index + 1
    if pc_every > 0 and n % pc_every == 0:
        return "PC", "WINDOWS"
    if mobile_every > 0 and n % mobile_every == 0:
        return "MOBILE", "ANDROID"
    return "EDGE", "LINUX"


class DeviceState:
    """单台设备的模拟运行态。

    - 风险演化：基线随机游走 → 事件前逐步攀升 → 峰值落 EVENT_CREATED → 指数回落；
    - 运行指标：CPU/GPU/内存/帧率/队列随机游走，按概率进入短时异常（CPU 飙高、队列堆积、掉帧）；
    - 生命周期：可选周期性离线，恢复后重新上报 ONLINE，命令回执可模拟延迟与失败。
    """

    def __init__(
        self,
        room: dict,
        rng: random.Random,
        device_type: str,
        platform: str,
        *,
        event_every: int,
        incident_ticks: int,
        recovery_ticks: int,
        anomaly_rate: float,
        offline_every: int,
        offline_ticks: int,
    ):
        self.room = room
        self.rng = rng
        self.device_type = device_type
        self.platform = platform
        self.scenario = room["scenario"]
        self.resident_ids = [
            stable_id(f"{room['name']}:resident{j}") for j in range(1, room.get("residents", 1) + 1)
        ]
        lo, hi = room["risk_range"] or (0.0, 0.0)
        self.risk_lo, self.risk_hi = lo, hi
        self.base_risk = round((lo + hi) / 2, 2)
        self.risk = self.base_risk

        # 事件节奏：CRITICAL 保持原有 event_every；WARNING 更慢且峰值止于 WARNING 区间；SAFE 不触发
        if self.scenario == "CRITICAL":
            self.event_every = max(1, event_every)
            self.peak_range = (max(0.93, self.base_risk + 0.05), 0.99)
        elif self.scenario == "WARNING":
            self.event_every = max(3, event_every * 3)
            self.peak_range = (0.62, 0.69)
        else:
            self.event_every = 0
            self.peak_range = (0.0, 0.0)
        self.incident_ticks = max(1, incident_ticks)
        self.recovery_ticks = max(1, recovery_ticks)
        self.phase = "NORMAL"
        self.phase_ticks = 0
        self.incident_peak = 0.0
        self.ticks = 0

        profile = DEVICE_PROFILES[device_type]
        self.profile = profile
        self.cpu = rng.uniform(*profile["cpu"])
        self.gpu = rng.uniform(*profile["gpu"])
        self.mem = rng.uniform(*profile["mem"])
        self.fps = rng.uniform(*profile["fps"])
        self.queue = float(rng.randint(*profile["queue"]))
        self.disk_free_mb = rng.randint(16384, 65536)
        self.anomaly_rate = anomaly_rate
        self.anomaly_left = 0

        self.offline_every = offline_every
        self.offline_ticks = offline_ticks
        self.offline_left = 0
        self.offline_announced = False
        self.lifecycle_ticks = 0
        self.uptime_s = 3600
        self.agent_version = "0.4.2"

    def resident_id(self) -> str:
        return self.rng.choice(self.resident_ids)

    def _wander(self, value: float, bounds: tuple[float, float], step: float) -> float:
        lo, hi = bounds
        return min(hi, max(lo, value + self.rng.uniform(-step, step)))

    def next_risk(self) -> tuple[float, str, bool]:
        """推进一个风险周期，返回 (risk, risk_level, 是否在峰值落事件)。"""
        self.ticks += 1
        event_due = False
        if self.phase == "RISING":
            self.phase_ticks += 1
            ratio = min(1.0, self.phase_ticks / self.incident_ticks)
            self.risk = min(0.99, self.base_risk + (self.incident_peak - self.base_risk) * ratio)
            if ratio >= 1.0:
                self.phase = "FALLING"
                self.phase_ticks = 0
                event_due = True
        elif self.phase == "FALLING":
            self.phase_ticks += 1
            ratio = min(1.0, self.phase_ticks / self.recovery_ticks)
            self.risk = max(
                self.base_risk, self.incident_peak - (self.incident_peak - self.base_risk) * ratio
            )
            if ratio >= 1.0:
                self.phase = "NORMAL"
                self.phase_ticks = 0
        else:
            self.risk = min(
                self.risk_hi, max(self.risk_lo, self.risk + self.rng.uniform(-0.02, 0.02))
            )
            if self.event_every and self.ticks % self.event_every == 0:
                self.phase = "RISING"
                self.phase_ticks = 0
                self.incident_peak = round(self.rng.uniform(*self.peak_range), 3)
        return round(self.risk, 3), risk_level_of(self.risk), event_due

    def next_telemetry(self) -> dict:
        """推进一次运行指标：常态随机游走 + 小概率短时异常。"""
        profile = self.profile
        if self.anomaly_left > 0:
            self.anomaly_left -= 1
        elif self.anomaly_rate > 0 and self.rng.random() < self.anomaly_rate:
            self.anomaly_left = self.rng.randint(2, 4)

        self.cpu = self._wander(self.cpu, profile["cpu"], 4)
        self.gpu = self._wander(self.gpu, profile["gpu"], 5)
        self.mem = self._wander(self.mem, profile["mem"], 3)
        self.fps = self._wander(self.fps, profile["fps"], 1.2)
        self.queue = max(0.0, self._wander(self.queue, profile["queue"], 1))
        # 磁盘缓慢消耗，低于 2GB 时模拟一次日志清理
        self.disk_free_mb = max(512, self.disk_free_mb - self.rng.randint(20, 120))
        if self.disk_free_mb < 2048:
            self.disk_free_mb = 32768

        cpu, fps, queue = self.cpu, self.fps, self.queue
        if self.anomaly_left > 0:
            cpu = max(cpu, self.rng.uniform(85, 98))
            queue = max(queue, float(self.rng.randint(8, 20)))
            fps = fps * 0.6
        return {
            "fps": round(fps, 1),
            "cpu_percent": round(min(100.0, cpu), 1),
            "gpu_percent": round(min(100.0, self.gpu), 1),
            "memory_percent": round(min(100.0, self.mem), 1),
            "disk_free_mb": self.disk_free_mb,
            "queue_depth": int(round(queue)),
        }

    def next_offline(self) -> bool:
        """返回本轮是否离线；离线时长耗尽后自动恢复。"""
        if self.offline_left > 0:
            self.offline_left -= 1
            return True
        if self.offline_every > 0 and self.offline_ticks > 0:
            self.lifecycle_ticks += 1
            if self.lifecycle_ticks % self.offline_every == 0:
                self.offline_left = self.offline_ticks
                return True
        return False


def make_envelope(device_id: str, msg_type: str) -> dict:
    return {
        "protocol_version": "1.0",
        "message_id": str(uuid.uuid4()),
        "message_type": msg_type,
        "device_id": device_id,
        "trace_id": str(uuid.uuid4()),
        "published_at": now_ms(),
    }


class LiveSessionPoller(threading.Thread):
    """模拟设备侧实时预览接入：轮询待接入会话并 ack。

    Cloud 只负责签发会话与 token，真正的视频流由 Edge 的 MJPEG 服务提供，
    因此这里只做「收到请求 -> 确认 ACTIVE」，供控制台随后直连拉流。
    """

    def __init__(self, base_url: str, device_id: str, device_token: str | None, interval: float = 1.5):
        super().__init__(daemon=True, name=f"live-ack-{device_id[:8]}")
        self.base_url = base_url.rstrip("/")
        self.device_id = device_id
        self.interval = interval
        self.headers = {"X-Device-Token": device_token} if device_token else {}
        self.client = httpx.Client(timeout=5.0)

    def _ack(self, session_id: str) -> None:
        resp = self.client.post(
            f"{self.base_url}/api/v1/live-sessions/{session_id}/ack",
            json={"device_id": self.device_id},
            headers=self.headers,
        )
        if resp.status_code == 200:
            print(f"  [LIVE] session_id={session_id} -> ACTIVE")
        else:
            print(f"  [LIVE] session_id={session_id} ack 失败: {resp.status_code} {resp.text[:120]}")

    def run(self) -> None:
        while True:
            try:
                resp = self.client.get(
                    f"{self.base_url}/api/v1/devices/{self.device_id}/live-sessions/pending",
                    headers=self.headers,
                )
                if resp.status_code == 200:
                    for item in resp.json()["data"]["items"]:
                        self._ack(item["session_id"])
            except Exception:
                # 云端重启期间静默等待，避免刷屏
                pass
            time.sleep(self.interval)


class ModelUpdatePoller(threading.Thread):
    """模拟 Edge 侧 OTA：轮询待执行更新，模拟下载/校验后回执 UPDATE_RESULT。

    云端没有 MQTT 下行通道时用轮询代替 MODEL_UPDATE 消息；回执语义与契约一致，
    上云后可把本线程换成 MQTT 订阅，无需改动服务端状态机。
    """

    def __init__(
        self,
        base_url: str,
        device_id: str,
        device_token: str | None,
        interval: float = 2.0,
        download_seconds: float = 1.5,
        versions: dict | None = None,
    ):
        super().__init__(daemon=True, name=f"ota-{device_id[:8]}")
        self.base_url = base_url.rstrip("/")
        self.device_id = device_id
        self.interval = interval
        self.download_seconds = download_seconds
        self.headers = {"X-Device-Token": device_token} if device_token else {}
        self.client = httpx.Client(timeout=10.0)
        # 与心跳共享的运行版本：升级成功后心跳应上报新版本，而不是写死 1.3.0
        self.versions = versions if versions is not None else {}

    def run(self) -> None:
        while True:
            try:
                resp = self.client.get(
                    f"{self.base_url}/api/v1/devices/{self.device_id}/model-updates/pending",
                    headers=self.headers,
                )
                if resp.status_code == 200:
                    for task in resp.json()["data"]["items"]:
                        self._apply(task)
            except Exception:
                # 云端重启期间静默等待，避免刷屏
                pass
            time.sleep(self.interval)

    def _apply(self, task: dict) -> None:
        print(f"  [OTA] {task['model_version']} 下载中 dev={self.device_id[:8]} sha256={task['sha256'][:12]}…")
        time.sleep(self.download_seconds)
        env = make_envelope(self.device_id, "UPDATE_RESULT")
        env["payload"] = UpdateResultPayload(
            deployment_id=task["deployment_id"],
            model_version=task["model_version"],
            from_version=task.get("from_version"),
            result="SUCCESS",
            message="simulator 校验并切换成功",
            finished_at=now_ms(),
        ).model_dump(mode="json", exclude_none=True)
        resp = self.client.post(
            f"{self.base_url}/api/v1/ingest/device/{self.device_id}/messages", json=env
        )
        state = "SUCCESS" if resp.status_code == 202 else f"FAILED({resp.status_code})"
        if resp.status_code == 202:
            self.versions[self.device_id] = task["model_version"]
        print(f"  [OTA] {task['model_version']} -> {state}")


class EdgeSimulator:
    def __init__(
        self,
        base_url: str,
        interval: float,
        rooms: list[dict],
        event_every: int,
        seed: int | None,
        versions: dict | None = None,
        *,
        device_token: str | None = None,
        incident_ticks: int = 3,
        recovery_ticks: int = 4,
        anomaly_rate: float = 0.05,
        offline_every: int = 0,
        offline_ticks: int = 2,
        command_fail_rate: float = 0.0,
        command_delay: float = 0.0,
        pc_every: int = 0,
        mobile_every: int = 0,
    ):
        self.base_url = base_url.rstrip("/")
        self.interval = interval
        self.rooms = rooms
        self.rng = random.Random(seed)
        self.headers = {"X-Device-Token": device_token} if device_token else {}
        self.client = httpx.Client(timeout=10.0, headers=self.headers)
        # 设备当前运行版本，OTA 成功后由 ModelUpdatePoller 更新，心跳/遥测/风险据此上报
        self.versions = versions if versions is not None else {}
        self.command_fail_rate = command_fail_rate
        self.command_delay = command_delay
        self.states = []
        for index, room in enumerate(rooms):
            if room["scenario"] == "OFFLINE":
                continue
            device_type, platform = pick_device_type(index, pc_every, mobile_every)
            self.states.append(
                DeviceState(
                    room,
                    self.rng,
                    device_type,
                    platform,
                    event_every=event_every,
                    incident_ticks=incident_ticks,
                    recovery_ticks=recovery_ticks,
                    anomaly_rate=anomaly_rate,
                    offline_every=offline_every,
                    offline_ticks=offline_ticks,
                )
            )

    def close(self):
        self.client.close()

    def send(self, device_id: str, payload: dict) -> None:
        url = f"{self.base_url}/api/v1/ingest/device/{device_id}/messages"
        resp = self.client.post(url, json=payload, headers=self.headers)
        resp.raise_for_status()

    def _device_ids(self, room: dict) -> dict:
        return {
            "device_id": stable_id(f"{room['name']}:device"),
            "camera_id": stable_id(f"{room['name']}:camera"),
            "resident_id": stable_id(f"{room['name']}:resident"),
            # room_id 必须与云端 rooms 表一致：main 会尝试用管理账号从 /rooms 拉真实值写入
            # room['room_id']；拉取失败（离线/无凭证）时回退到确定性 uuid5。
            "room_id": room.get("room_id") or stable_id(f"{room['name']}:room"),
        }

    def heartbeat(self, ids: dict, state: DeviceState) -> None:
        state.uptime_s += int(self.interval)
        env = make_envelope(ids["device_id"], "HEARTBEAT")
        env["payload"] = HeartbeatPayload(
            agent_version=state.agent_version,
            model_version=self.versions.get(ids["device_id"], "1.3.0"),
            uptime_s=state.uptime_s,
            device_type=state.device_type,
            platform=state.platform,
        ).model_dump(mode="json", exclude_none=True)
        self.send(ids["device_id"], env)

    def telemetry(self, ids: dict, state: DeviceState) -> None:
        metrics = state.next_telemetry()
        env = make_envelope(ids["device_id"], "TELEMETRY")
        env["payload"] = TelemetryPayload(
            **metrics,
            agent_version=state.agent_version,
            model_version=self.versions.get(ids["device_id"], "1.3.0"),
        ).model_dump(mode="json", exclude_none=True)
        self.send(ids["device_id"], env)

    def risk_update(self, ids: dict, state: DeviceState, risk: float, risk_level: str) -> None:
        env = make_envelope(ids["device_id"], "RISK_UPDATE")
        env["payload"] = RiskUpdatePayload(
            resident_id=state.resident_id(),
            camera_id=ids["camera_id"],
            room_id=ids["room_id"],
            risk=risk,
            risk_level=risk_level,
            model_version=self.versions.get(ids["device_id"], "1.3.0"),
            inferred_at=now_ms(),
        ).model_dump(mode="json", exclude_none=True)
        self.send(ids["device_id"], env)

    def event(self, ids: dict, state: DeviceState, risk: float, risk_level: str) -> None:
        env = make_envelope(ids["device_id"], "EVENT_CREATED")
        env["payload"] = EventCreatedPayload(
            event_id=str(uuid.uuid4()),
            resident_id=state.resident_id(),
            camera_id=ids["camera_id"],
            room_id=ids["room_id"],
            risk=risk,
            risk_level=risk_level,
            model_version=self.versions.get(ids["device_id"], "1.3.0"),
            created_at=now_ms(),
            video_expected=True,
        ).model_dump(mode="json", exclude_none=True)
        self.send(ids["device_id"], env)
        print(f"  [EVENT] {state.room['name']} risk={risk} {risk_level}")

    def offline(self, ids: dict, reason: str = "模拟离线设备") -> None:
        env = make_envelope(ids["device_id"], "DEVICE_STATUS")
        env["payload"] = DeviceStatusPayload(
            device_status="OFFLINE", reason=reason, reported_at=now_ms()
        ).model_dump(mode="json", exclude_none=True)
        self.send(ids["device_id"], env)

    def online(self, ids: dict) -> None:
        env = make_envelope(ids["device_id"], "DEVICE_STATUS")
        env["payload"] = DeviceStatusPayload(
            device_status="ONLINE", reason="模拟故障恢复", reported_at=now_ms()
        ).model_dump(mode="json", exclude_none=True)
        self.send(ids["device_id"], env)

    def poll_commands(self, ids: dict) -> None:
        """模拟 MQTT 下行通道：轮询待执行命令并回执 COMMAND_RESULT。"""
        url = f"{self.base_url}/api/v1/devices/{ids['device_id']}/commands/pending"
        resp = self.client.get(url)
        resp.raise_for_status()
        for task in resp.json()["data"]["items"]:
            self.reply_command(ids, task)

    def reply_command(self, ids: dict, task: dict) -> None:
        if self.command_delay > 0:
            time.sleep(self.command_delay)
        failed = self.command_fail_rate > 0 and self.rng.random() < self.command_fail_rate
        result = "FAILED" if failed else "SUCCESS"
        env = make_envelope(ids["device_id"], "COMMAND_RESULT")
        env["payload"] = CommandResultPayload(
            command_id=task["command_id"],
            result=result,
            message="simulator 模拟执行失败" if failed else "simulator 执行成功",
            finished_at=now_ms(),
        ).model_dump(mode="json", exclude_none=True)
        self.send(ids["device_id"], env)
        print(f"  [{task['command_type']}] command_id={task['command_id']} -> {result}")

    def tick(self, state: DeviceState) -> None:
        """推进一台设备一轮：离线周期 → 心跳/遥测/风险/事件 → 命令回执。"""
        ids = self._device_ids(state.room)
        if state.next_offline():
            if not state.offline_announced:
                self.offline(ids, "模拟周期性离线")
                state.offline_announced = True
                print(f"  [LIFECYCLE] {state.room['name']} -> OFFLINE")
            return
        if state.offline_announced:
            self.online(ids)
            state.offline_announced = False
            print(f"  [LIFECYCLE] {state.room['name']} -> ONLINE")

        self.heartbeat(ids, state)
        self.telemetry(ids, state)
        risk, risk_level, event_due = state.next_risk()
        self.risk_update(ids, state, risk, risk_level)
        if event_due:
            self.event(ids, state, risk, risk_level)
        self.poll_commands(ids)

    def announce_offline_rooms(self) -> None:
        for room in self.rooms:
            if room["scenario"] != "OFFLINE":
                continue
            ids = self._device_ids(room)
            print(f"[{room['name']}] device_id={ids['device_id']} scenario=OFFLINE")
            self.offline(ids, "模拟离线设备")

    def run(self, rounds: int) -> None:
        self.announce_offline_rooms()
        for state in self.states:
            ids = self._device_ids(state.room)
            print(
                f"[{state.room['name']}] device_id={ids['device_id']} "
                f"scenario={state.scenario} type={state.device_type}"
            )
        for index in range(rounds):
            for state in self.states:
                self.tick(state)
            if index < rounds - 1:
                time.sleep(self.interval)

    def keep_alive(self) -> None:
        """持续模拟在线设备：心跳 / 遥测 / 风险演化 / 事件 / 命令回执，供曲线与在线状态演示。"""
        while True:
            for state in self.states:
                try:
                    self.tick(state)
                except Exception:
                    # 云端重启期间静默等待，避免刷屏
                    pass
            time.sleep(self.interval)


class MobilePushReceiver(threading.Thread):
    """模拟移动端 App：登录 -> 注册推送 Token -> 轮询通知中心 -> 可选自动点击。

    真实推送由服务商下发，这里消费的是同一份通知数据，用来核对多设备 fan-out、
    偏好免打扰与重发后的投递状态；不依赖 FCM/APNs，本地即可闭环验证。
    """

    def __init__(
        self,
        base_url: str,
        username: str,
        password: str,
        *,
        auto_click: bool = False,
        interval: float = 3.0,
        platform: str = "ANDROID",
        app_version: str = "1.0.0",
        build_number: int = 1,
        channel: str = "STABLE",
        os_version: str = "14",
        install_key: str | None = None,
    ):
        super().__init__(daemon=True, name=f"mobile-{username}")
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.auto_click = auto_click
        self.interval = interval
        self.platform = platform
        self.app_version = app_version
        self.build_number = build_number
        self.channel = channel
        self.os_version = os_version
        # 每次启动都是「新装机」：Token 随机生成，便于验证多设备同时投递
        self.push_token = f"sim-mobile-{uuid.uuid4().hex[:12]}"
        # install_key 可通过参数固定，用于复现同一台设备的灰度分桶
        self.install_key = install_key or f"sim-install-{uuid.uuid4().hex[:12]}"
        self.access: str | None = None
        self.seen: set[str] = set()
        self.primed = False
        self.polls = 0
        self.last_update_sig = None
        self.client = httpx.Client(timeout=10.0)

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.access}"} if self.access else {}

    def _login(self) -> bool:
        resp = self.client.post(
            f"{self.base_url}/api/v1/auth/login",
            json={"username": self.username, "password": self.password},
        )
        if resp.status_code != 200:
            print(
                f"  [MOBILE] 登录失败 {resp.status_code}: {resp.text[:120]}",
                flush=True,
            )
            return False
        self.access = resp.json()["data"]["access_token"]
        return True

    def _register(self) -> None:
        resp = self.client.post(
            f"{self.base_url}/api/v1/push-tokens",
            json={
                "token": self.push_token,
                "platform": self.platform,
                "app_version": self.app_version,
            },
            headers=self._headers(),
        )
        if resp.status_code == 201:
            print(
                f"  [MOBILE] {self.username} Token 已注册 {self.push_token[:16]}…",
                flush=True,
            )
        else:
            print(f"  [MOBILE] Token 注册失败 {resp.status_code}: {resp.text[:120]}", flush=True)

    def _report_install(self) -> None:
        """上报当前安装版本，服务端顺带返回是否有更新。"""
        resp = self.client.post(
            f"{self.base_url}/api/v1/app-installs",
            json={
                "install_key": self.install_key,
                "platform": self.platform,
                "channel": self.channel,
                "app_version": self.app_version,
                "build_number": self.build_number,
                "os_version": self.os_version,
                "device_model": "Simulated Phone",
            },
            headers=self._headers(),
        )
        if resp.status_code != 200:
            print(f"  [MOBILE] 安装上报失败 {resp.status_code}: {resp.text[:120]}", flush=True)
            return
        data = resp.json()["data"]
        hint = "有更新" if data["update_available"] else "已是最新"
        force = "（强制）" if data["force"] else ""
        print(
            f"  [MOBILE] 安装上报 {self.app_version}({self.build_number}) · "
            f"{hint}{force} · 最新 {data['latest_version'] or '—'}",
            flush=True,
        )

    def _check_update(self) -> None:
        """周期性检查更新；状态未变化时不重复打印，避免刷屏。"""
        resp = self.client.get(
            f"{self.base_url}/api/v1/app-updates/check",
            params={
                "platform": self.platform,
                "version": self.app_version,
                "build_number": self.build_number,
                "channel": self.channel,
                "install_key": self.install_key,
            },
        )
        if resp.status_code != 200:
            return
        data = resp.json()["data"]
        latest = data.get("latest") or {}
        signature = (data["update_available"], data["reason"], latest.get("version"))
        if signature == self.last_update_sig:
            return
        self.last_update_sig = signature
        if data["update_available"]:
            print(
                f"  [MOBILE] 发现更新 {latest.get('version')}({latest.get('build_number')}) · "
                f"{data['reason']} · 强制={'是' if data['force'] else '否'} · {latest.get('artifact_url')}",
                flush=True,
            )
        else:
            print(f"  [MOBILE] 更新检查：{data['reason']}", flush=True)

    def _poll(self) -> None:
        self.polls += 1
        if self.polls % 10 == 0:
            self._check_update()
        resp = self.client.get(
            f"{self.base_url}/api/v1/notifications?page_size=20", headers=self._headers()
        )
        if resp.status_code != 200:
            print(f"  [MOBILE] 拉取通知失败 {resp.status_code}", flush=True)
            return
        items = resp.json()["data"]["items"]
        if not self.primed:
            # 首轮只记基线，避免把历史通知当成「刚收到」刷屏或误点
            self.seen.update(item["notification_id"] for item in items)
            self.primed = True
            print(f"  [MOBILE] 基线 {len(self.seen)} 条历史通知，之后只提示新通知", flush=True)
            return
        for item in items:
            notification_id = item["notification_id"]
            if notification_id in self.seen:
                continue
            self.seen.add(notification_id)
            print(
                f"  [MOBILE] 收到 {item['severity']} {item['title']} | {item['body']} "
                f"| 推送={item['delivery_status']}",
                flush=True,
            )
            if self.auto_click:
                clicked = self.client.post(
                    f"{self.base_url}/api/v1/notifications/{notification_id}/click",
                    headers=self._headers(),
                )
                state = "已点击并已读" if clicked.status_code == 200 else f"点击失败 {clicked.status_code}"
                print(f"  [MOBILE] {state}: {notification_id[:8]}…", flush=True)

    def run(self) -> None:
        while not self._login():
            time.sleep(3)
        self._register()
        self._report_install()
        self._check_update()
        print(f"  [MOBILE] {self.username} 开始轮询通知（{self.interval}s）", flush=True)
        while True:
            try:
                self._poll()
            except Exception:
                # 云端重启期间静默等待，避免刷屏
                pass
            time.sleep(self.interval)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fall-JEPA Edge Simulator")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--devices",
        type=int,
        default=4,
        help="设备数（旧参数，等价 --rooms；场景按 SAFE/WARNING/CRITICAL/OFFLINE 循环）",
    )
    parser.add_argument("--rooms", type=int, default=None, help="房间数，缺省沿用 --devices")
    parser.add_argument(
        "--residents-per-room", type=int, default=1, help="每间房间的住户数（风险/事件从住户中随机）"
    )
    parser.add_argument("--interval", type=float, default=2.0, help="每轮间隔秒数")
    parser.add_argument("--rounds", type=int, default=5, help="每台设备发送轮数")
    parser.add_argument("--event-every", type=int, default=2, help="CRITICAL 设备每 N 轮发一次事件")
    parser.add_argument("--incident-ticks", type=int, default=3, help="事件前风险攀升轮数")
    parser.add_argument("--recovery-ticks", type=int, default=4, help="事件后风险回落轮数")
    parser.add_argument("--anomaly-rate", type=float, default=0.05, help="运行指标异常发生率（0~1）")
    parser.add_argument("--offline-every", type=int, default=0, help="每 N 轮模拟一次离线，0 表示不模拟")
    parser.add_argument("--offline-ticks", type=int, default=2, help="单次离线持续轮数")
    parser.add_argument("--command-fail-rate", type=float, default=0.0, help="命令回执失败率（0~1）")
    parser.add_argument("--command-delay", type=float, default=0.0, help="命令执行延迟秒数")
    parser.add_argument("--pc-every", type=int, default=0, help="每 N 台模拟一台 PC 接入（WINDOWS）")
    parser.add_argument("--mobile-every", type=int, default=0, help="每 N 台模拟一台移动端接入（ANDROID）")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--live-port", type=int, default=9100, help="Edge MJPEG 供流端口")
    parser.add_argument(
        "--live-host",
        default="127.0.0.1",
        help="Edge MJPEG 绑定地址；容器/局域网联调用 0.0.0.0",
    )
    parser.add_argument("--live-secret", default=None, help="与云端 LIVE_SECRET 一致")
    parser.add_argument(
        "--device-token", default=os.environ.get("INGEST_AUTH_TOKEN"), help="设备令牌（可选）"
    )
    parser.add_argument(
        "--mobile-user", default=None, help="同时模拟一个移动端账号接收通知（用户名）"
    )
    parser.add_argument("--mobile-password", default="Demo@12345", help="移动端模拟账号密码")
    parser.add_argument(
        "--admin-user",
        default=os.environ.get("ADMIN_USER") or "admin",
        help="用管理账号从 /rooms 拉取云端真实 room_id（默认 admin；可用 env ADMIN_USER 覆盖）",
    )
    parser.add_argument(
        "--admin-password",
        default=os.environ.get("ADMIN_PASSWORD") or os.environ.get("BOOTSTRAP_ADMIN_PASSWORD"),
        help="管理账号密码（默认取 env BOOTSTRAP_ADMIN_PASSWORD；可用 ADMIN_PASSWORD 覆盖，勿写入公开文档）",
    )
    parser.add_argument("--mobile-only", action="store_true", help="只运行移动端通知接收，不上报设备数据")
    parser.add_argument(
        "--mobile-auto-click", action="store_true", help="移动端收到通知后自动点击（置 CLICKED 并已读）"
    )
    parser.add_argument("--mobile-poll", type=float, default=3.0, help="移动端轮询通知间隔秒数")
    parser.add_argument(
        "--mobile-platform", default="ANDROID", choices=["ANDROID", "IOS"], help="移动端平台"
    )
    parser.add_argument("--mobile-app-version", default="1.0.0", help="模拟安装的 App 版本（x.y.z）")
    parser.add_argument("--mobile-build", type=int, default=1, help="模拟安装的构建号")
    parser.add_argument(
        "--mobile-channel", default="STABLE", choices=["STABLE", "BETA"], help="模拟 App 渠道"
    )
    parser.add_argument("--mobile-os-version", default="14", help="模拟系统版本")
    parser.add_argument(
        "--mobile-install-key", default=None, help="固定安装标识（用于复现灰度分桶）"
    )
    parser.add_argument(
        "--keep-alive", action="store_true", help="上报结束后保持进程存活（持续 ack 实时预览请求）"
    )
    args = parser.parse_args()

    base_url = f"http://{args.host}:{args.port}"

    # 移动端通知接收：可单独运行，也可与设备上报并行，用于观察同一账号多设备投递
    if args.mobile_user:
        MobilePushReceiver(
            base_url,
            args.mobile_user,
            args.mobile_password,
            auto_click=args.mobile_auto_click,
            interval=args.mobile_poll,
            platform=args.mobile_platform,
            app_version=args.mobile_app_version,
            build_number=args.mobile_build,
            channel=args.mobile_channel,
            os_version=args.mobile_os_version,
            install_key=args.mobile_install_key,
        ).start()
        if args.mobile_only:
            print("移动端模拟接收中（Ctrl+C 退出）…", flush=True)
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                pass
            return 0

    httpd = start_live_server(
        args.live_port,
        args.live_secret,
        cloud_base_url=base_url,
        device_token=args.device_token,
        host=args.live_host,
    )
    print(f"Edge Live 已启动: http://{args.live_host}:{args.live_port}/live.mjpg (SIMULATED EDGE)")

    versions: dict[str, str] = {}
    room_count = args.rooms if args.rooms is not None else args.devices
    rooms = build_rooms(max(1, room_count))
    # 用管理账号从云端 /rooms 拉取真实 room_id，使事件/告警的房间能正确解析（否则显示「未知房间」）。
    if args.admin_user and args.admin_password:
        try:
            with httpx.Client(timeout=10.0) as admin:
                login = admin.post(
                    f"{base_url}/api/v1/auth/login",
                    json={"username": args.admin_user, "password": args.admin_password},
                )
                login.raise_for_status()
                token = login.json()["data"]["access_token"]
                resp = admin.get(
                    f"{base_url}/api/v1/rooms",
                    headers={"Authorization": f"Bearer {token}"},
                )
                resp.raise_for_status()
                cloud_rooms = resp.json()["data"]["items"]
            if cloud_rooms:
                for i, room in enumerate(rooms):
                    room["room_id"] = cloud_rooms[i % len(cloud_rooms)]["room_id"]
                print(
                    f"  [ROOMS] 已按云端对齐 {len(rooms)} 个房间 room_id（源 {len(cloud_rooms)} 个）",
                    flush=True,
                )
        except Exception as exc:  # noqa: BLE001 - 拉取失败时降级，不阻断模拟
            print(f"  [ROOMS] 拉取云端 room_id 失败，回退 uuid5：{exc}", flush=True)
    for room in rooms:
        room["residents"] = max(1, args.residents_per_room)
    sim = EdgeSimulator(
        base_url=base_url,
        interval=args.interval,
        rooms=rooms,
        event_every=args.event_every,
        seed=args.seed,
        versions=versions,
        incident_ticks=args.incident_ticks,
        recovery_ticks=args.recovery_ticks,
        anomaly_rate=args.anomaly_rate,
        offline_every=args.offline_every,
        offline_ticks=args.offline_ticks,
        command_fail_rate=args.command_fail_rate,
        command_delay=args.command_delay,
        pc_every=args.pc_every,
        mobile_every=args.mobile_every,
        device_token=args.device_token,
    )

    # 在线设备各起一个守护线程，模拟设备侧轮询并 ack 实时预览会话 / 拉取 OTA 任务
    for state in sim.states:
        ids = sim._device_ids(state.room)
        LiveSessionPoller(base_url, ids["device_id"], args.device_token).start()
        ModelUpdatePoller(base_url, ids["device_id"], args.device_token, versions=versions).start()

    try:
        sim.run(rounds=args.rounds)
        if args.keep_alive:
            print("Simulator 保持运行中（Ctrl+C 退出）：持续上报心跳/遥测/风险，并等待实时预览请求…")
            sim.keep_alive()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.shutdown()
        sim.close()
    print("Simulator 完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
