"""One-command component test of the local relay and demonstration service."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory, gettempdir
from time import monotonic, sleep
from urllib.request import Request, urlopen

from PySide6.QtCore import QEventLoop, QTimer, QUrl, Qt
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtWidgets import QApplication

from pc_manager import __version__
from pc_manager.client import ApiError, CloudClient, ConnectionConfig, PcController
from pc_manager.edge_relay import start_relay
from pc_manager.mock_cloud import start_mock
from pc_manager.mock_data import TEMPORARY_PASSWORD, TEMPORARY_USERNAME


def require(value, message):
    if not value:
        raise AssertionError(message)


def wait_until(condition, timeout=9):
    start = monotonic()
    while monotonic() - start < timeout:
        if condition():
            return round((monotonic() - start) * 1000)
        sleep(0.04)
    raise AssertionError("等待状态更新超时")


def run_self_test(path=None):
    report = {
        "component": "守衡 · EquiGuard",
        "component_version": __version__,
        "protocol_version": "1.0",
        "api_version": "v1",
        "schema_version": "1.0-draft",
        "commit": None,
        "environment": platform.platform(),
        "test_time": datetime.now(timezone.utc).astimezone().isoformat(),
        "checks": [],
    }
    target = path or (Path(os.environ.get("LOCALAPPDATA", gettempdir())) / "Fall-JEPA" / "PC Manager" / "self-test.json")
    mock = None
    controllers = []

    def check(name, work):
        start = monotonic()
        check_result = {"case": name}
        try:
            detail = work()
            check_result["result"] = "PASS"
            if detail is not None:
                check_result["detail"] = detail
        except Exception as exc:
            check_result.update(result="FAIL", detail=f"{type(exc).__name__}: {exc}")
        check_result["duration_ms"] = round((monotonic() - start) * 1000)
        report["checks"].append(check_result)
        return check_result["result"] == "PASS"

    def relay_isolation():
        with TemporaryDirectory() as data_dir, start_relay(port=0, data_dir=data_dir) as relay:
            client = CloudClient(ConnectionConfig(relay.base_url, relay.ws_url, timeout=3))
            client.login("operator", relay.operator_password)
            client.health()
            require(not any((client.devices(), client.events(), client.alarms(), client.models(), client.residents())),
                    "新建真实中继中出现了未上报的设备、事件、告警或其他数据")
            client.logout()

    check("真实 Edge 中继启动与演示数据隔离", relay_isolation)
    try:
        mock = start_mock(fault_delay=0.9)
        config = ConnectionConfig(mock.base_url, mock.ws_url, timeout=0.6)
        controller = PcController(CloudClient(config))
        controllers.append(controller)
        cloud = controller.cloud
        state = {}

        def snapshot():
            controller.login(TEMPORARY_USERNAME, TEMPORARY_PASSWORD)
            cloud.health()
            controller.refresh()
            state.update(controller.snapshot())
            require(state["user"]["role"] == "ORGANIZATION_ADMIN", "临时测试机构管理员角色无效")
            require(len(state["devices"]) == 4 and state["alarms"] and state["events"], "快照数据不完整")
            require(sum(d.get("device_status") == "ONLINE" for d in state["devices"]) == 3, "默认设备状态错误")

        def websocket():
            controller.start_live()
            wait_until(lambda: controller.snapshot()["diagnostics"]["websocket"] == "ONLINE")
            count = len(controller.snapshot()["alarms"])
            mock.set_scenario("new_alarm")
            return {"alarm_delivery_wait_ms": wait_until(lambda: len(controller.snapshot()["alarms"]) > count)}

        def workspace():
            from pc_manager.ui.window import Window
            from pc_manager.ui.workspace_store import WorkspaceStore

            with TemporaryDirectory() as folder:
                window = Window(initial_config=config)
                window.pages.workspaces.store = WorkspaceStore(Path(folder))
                window.controller, window.mock = controller, mock
                window.mode, window.mode_name = "local", "演示模式"
                window.enable_equiguard()
                window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
                window.show()
                window.render()
                try:
                    deadline = monotonic() + 15
                    result = []
                    query = """(() => {
                        const rooms = document.querySelectorAll('.d-room').length;
                        const pages = document.querySelectorAll('.d-nav-item').length;
                        const cards = document.querySelectorAll('.d-metric').length;
                        return rooms ? JSON.stringify([rooms, pages, cards, document.title]) : "";
                    })()"""
                    while monotonic() < deadline:
                        QApplication.processEvents()
                        if window.desktop.connected and not result:
                            result.append(None)
                            window.desktop.page.runJavaScript(query, lambda value: result.append(value))
                        if len(result) > 1:
                            if result[-1]:
                                break
                            result.clear()
                        sleep(.04)
                    require(window.desktop.connected, "界面进程未连接到 Qt 数据通道")
                    require(result and result[-1] and json.loads(result[-1]) == [4, 10, 5, "守衡 · EquiGuard"],
                            "主界面未成功显示四个演示房间、十个导航项和五项指标")
                    # Use the same controls as an operator. All changes below stay in
                    # this temporary window, including the unsaved form draft.
                    interactions = """(() => {
                        const find = selector => document.querySelector(selector);
                        find('.d-metric[data-index="3"]').click();
                        const filter = find('.p-tab[aria-pressed="true"]')?.dataset.filter;
                        if (filter !== 'high' || find('[data-action="today"]')?.getAttribute('aria-pressed') !== 'true') return 'metric';
                        find('.w-sort[data-id="name"]').click();
                        find('.w-sort[data-id="created_at"]').click();
                        if (find('.w-sort[data-rank="1"]')?.dataset.id !== 'name') return 'sorting';
                        find('.d-nav-item[data-view="residents"]').click();
                        find('[data-action="edit-room"]').click();
                        const field = find('#fjn-field-name');
                        const original = field.value;
                        field.value = '临时检查';
                        field.dispatchEvent(new Event('input', {bubbles:true}));
                        if (!find('.w-dirty.dirty') || find('.w-remaining').textContent !== '4/24') return 'counter';
                        find('[data-action="restore-field"][data-id="name"]').click();
                        if (field.value !== original || find('.w-dirty.dirty')) return 'restore';
                        find('[data-action="cancel-edit"]').click();
                        return 'OK';
                    })()"""
                    checked = []
                    window.desktop.page.runJavaScript(interactions, checked.append)
                    deadline = monotonic() + 5
                    while not checked and monotonic() < deadline:
                        QApplication.processEvents()
                        sleep(.02)
                    require(checked and checked[0] == "OK", f"组件交互验证失败（{checked or '超时'}）")
                    return {"rooms": 4, "navigation": 10, "metrics": 5, "widgets": "PASS"}
                finally:
                    window.controller = window.mock = None
                    window.desktop.page.setWebChannel(None)
                    window.close()
                    window.deleteLater()
                    QApplication.processEvents()

        def alarm_state():
            alarm = next(a for a in controller.snapshot()["alarms"] if a["status"] == "NEW")
            alarm_id = alarm["alarm_id"]
            owner = state["user"]["user_id"]
            for op, body, actual in (
                ("assign", {"handler_user_id": owner}, "ASSIGNED"),
                ("acknowledge", {}, "ACKNOWLEDGED"),
                ("assign", {"action": "ON_MY_WAY"}, "IN_PROGRESS"),
                ("resolve", {"result": "CONFIRMED_FALL", "notes": "self-test"}, "RESOLVED"),
            ):
                require(controller.alarm_action(alarm_id, op, **body)["status"] == actual, f"{op} 返回状态错误")
            return {"alarm_id": alarm_id}

        def event_feedback():
            event = next(e for e in state["events"] if e.get("video_available"))
            opened = cloud.event(event["event_id"])
            require(opened.get("risk_curve"), "缺少事件风险曲线")
            feedback = controller.feedback(event["event_id"], "NEAR_FALL", "self-test")
            require(feedback.get("result") == "NEAR_FALL", "人工标签未保存")

        def verify_stream(url):
            with urlopen(Request(url, headers={"Range": "bytes=0-63"}), timeout=3) as response:
                require(response.status == 206 and b"ftyp" in response.read(64), "合成 MP4 Range 请求失败")

        def video():
            event = next(e for e in state["events"] if e.get("video_available"))
            verify_stream(cloud.event_video(event["event_id"])["url"])
            device = next(d for d in state["devices"] if d["device_status"] == "ONLINE")
            verify_stream(cloud.live_session(device["device_id"], device["cameras"][0]["camera_id"])["stream_url"])
            frames = []
            loop = QEventLoop()
            player = QMediaPlayer()
            audio = QAudioOutput()
            audio.setMuted(True)
            player.setAudioOutput(audio)
            sink = QVideoSink()
            player.setVideoSink(sink)

            def frame_arrived(frame):
                if frame.isValid():
                    frames.append(frame.size())
                    loop.quit()

            sink.videoFrameChanged.connect(frame_arrived)
            player.errorOccurred.connect(lambda *_: loop.quit())
            deadline = QTimer()
            deadline.setSingleShot(True)
            deadline.timeout.connect(loop.quit)
            deadline.start(6500)
            player.setSource(QUrl(cloud.event_video(event["event_id"])["url"]))
            player.play()
            if not frames:
                loop.exec()
            player.stop()
            require(frames, f"Qt 解码未输出视频帧（{player.errorString() or player.mediaStatus().name}）")
            return {"width": frames[0].width(), "height": frames[0].height()}

        def command_and_deploy():
            device = next(d for d in state["devices"] if d["device_status"] == "ONLINE")
            command = controller.device_command(device["device_id"], "UPDATE_CONFIG", {"risk": {"warning": 0.72}})
            models = state["models"]
            model = next(model for model in models if model["stage"] == "CANDIDATE")
            deploy = controller.model_action(model["model_id"], "deploy", [device["device_id"]])
            for resource, field, identifier in (
                ("commands", "command_id", command["command_id"]),
                ("deployments", "deployment_id", deploy["deployment_id"]),
            ):
                wait_until(lambda: any(row.get(field) == identifier and row.get("status") == "SUCCEEDED"
                                       for row in controller.snapshot()[resource]))

        def permissions():
            read = PcController(CloudClient(config))
            controllers.append(read)
            read.login("viewer", "demo123")
            require(read.cloud.devices(), "观察员无法读取设备")
            try:
                read.cloud.alarm_action(state["alarms"][0]["alarm_id"], "acknowledge")
            except ApiError as exc:
                require(exc.status == 403, "缺少预期的 HTTP 403")
            else:
                raise AssertionError("观察员可变更告警")

        def enrollment():
            for target, role, linked_key in (("MOBILE", "FAMILY", "user_id"), ("EDGE", None, "device_id")):
                issued = cloud.create_enrollment(target, f"Self-test {target}", 900, role)
                enrollment_id = issued["enrollment_id"]
                require("enrollment_code" not in cloud.enrollment(enrollment_id), "接入记录回传了明文码")
                payload = json.dumps({"target": target, "enrollment_code": issued["enrollment_code"]}).encode()
                request = Request(
                    f"{mock.base_url}/api/v1/enrollments/redeem", data=payload,
                    headers={"Content-Type": "application/json"}, method="POST",
                )
                with urlopen(request, timeout=3) as response:
                    redeemed = json.load(response)["data"]
                require(redeemed.get("status") == "REDEEMED" and redeemed.get(linked_key), "接入结果未登记")
                require(cloud.enrollment(enrollment_id).get(linked_key) == redeemed[linked_key], "PC 未获得接入状态")

        def faults():
            event = next(e for e in state["events"] if e.get("video_available"))
            for scenario, status, action in (
                ("401", 401, cloud.devices), ("403", 403, cloud.devices),
                ("404", 404, cloud.devices), ("500", 500, cloud.devices),
                ("timeout", None, cloud.devices),
                ("video_unavailable", 404, lambda: cloud.event_video(event["event_id"])),
                ("cloud_offline", 503, cloud.devices),
            ):
                mock.set_scenario(scenario)
                try:
                    action()
                except ApiError as exc:
                    require(exc.status == status, f"{scenario} 返回 {exc.status}，预期 {status}")
                else:
                    raise AssertionError(f"未复现 {scenario}")
                finally:
                    mock.set_scenario("normal")
                if scenario == "401":
                    controller.login(TEMPORARY_USERNAME, TEMPORARY_PASSWORD)
                    controller.refresh()
                    controller.start_live()
                    wait_until(lambda: controller.snapshot()["diagnostics"]["websocket"] == "ONLINE")

        def reconnect():
            mock.set_scenario("ws_disconnect")
            wait_until(lambda: controller.snapshot()["diagnostics"]["websocket"] != "ONLINE")
            return {"reconnect_wait_ms": wait_until(lambda: controller.snapshot()["diagnostics"]["websocket"] == "ONLINE")}

        if check("REST / JWT 与总览快照", snapshot):
            check("守衡桌面渲染与数据通道", workspace)
            check("WebSocket 与告警推送", websocket)
            check("告警分派 / 确认 / 赶往 / 关闭", alarm_state)
            check("事件详情 / 人工反馈", event_feedback)
            check("事件回放 / Demo 实时流 HTTP Range / Qt 视频解码", video)
            check("设备配置 / 模型部署与异步回执", command_and_deploy)
            check("角色权限", permissions)
            check("机构移动端 / Edge 接入登记与状态回读", enrollment)
            check("WebSocket 断线恢复", reconnect)
            check("HTTP / 超时 / 视频 / 云服务故障", faults)
    except Exception as exc:
        report["checks"].append({"case": "启动本地 Mock", "result": "FAIL", "detail": str(exc)})
    finally:
        try:
            for controller in controllers:
                controller.logout()
        finally:
            if mock:
                mock.close()
    report["passed"] = sum(case["result"] == "PASS" for case in report["checks"])
    report["failed"] = sum(case["result"] == "FAIL" for case in report["checks"])
    report["known_issues"] = [
        "自测包括空数据目录的本机 Edge 中继、演示模式接口和演示视频解码。",
        "真实 Edge 视频、事件回放及团队 Cloud 服务需要搭配各自环境测试。",
    ]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if sys.stdout:
        print(f"{report['passed']} PASS / {report['failed']} FAIL | {target}")
    return int(report["failed"] > 0)
