"""移动端 App 版本管理与更新下发。

平台 + 渠道内同一时刻只有一个 PUBLISHED 版本；客户端启动时调用
`GET /app-updates/check` 拉到最新版本、下载地址与是否强制更新，
每次启动再通过 `POST /app-installs` 上报版本，控制台据此看更新覆盖率。

与模型 OTA 的差异：App 是用户设备主动拉取（无云端下行通道），
因此不需要逐设备任务表，灰度用 install_key 稳定分桶表达。
"""
import hashlib
import time
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from .. import models, notification_service
from ..audit import record
from ..db import get_db
from ..deps import (
    ORGANIZATION_ADMIN,
    SYSTEM_ADMIN,
    get_current_user,
    require_roles,
    visible_organization,
)
from ..errors import AppError
from ..events_bus import bus
from ..response import ok
from ..serializers import app_install_dict, app_release_dict, to_ms

router = APIRouter(tags=["app"])

VERSION_PATTERN = r"^[0-9]+\.[0-9]+\.[0-9]+$"
PLATFORMS = ("ANDROID", "IOS", "HARMONYOS")
CHANNELS = ("STABLE", "BETA")
STATUSES = ("DRAFT", "PUBLISHED", "WITHDRAWN")
# 版本注册与发布是全局动作，仅系统管理员；机构管理员只读
APP_READ_ROLES = (SYSTEM_ADMIN, ORGANIZATION_ADMIN)

Platform = Literal["ANDROID", "IOS", "HARMONYOS"]
Channel = Literal["STABLE", "BETA"]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _version_tuple(value: str | None) -> tuple[int, int, int] | None:
    if not value:
        return None
    parts = value.split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return None
    return int(parts[0]), int(parts[1]), int(parts[2])


def _rollout_bucket(platform: str, channel: str, install_key: str) -> int:
    """稳定分桶：同一 install_key 每次命中的灰度结果一致，避免反复放量/收回。"""
    digest = hashlib.sha256(f"{platform}|{channel}|{install_key}".encode()).hexdigest()
    return int(digest[:8], 16) % 100


def _organization_allowed(
    release: models.AppRelease, organization_id: str | None
) -> bool:
    targets = release.target_organization_ids or []
    if not targets:
        return True
    return bool(organization_id) and organization_id in targets


def _effective_rollout_percent(
    release: models.AppRelease, now_ms: int | None = None
) -> int:
    """定时扩量：按 start_at 与每日增量计算当前放量比例，不改数据库。"""
    percent = int(release.rollout_percent or 0)
    plan = release.rollout_plan or {}
    if not isinstance(plan, dict):
        return percent

    start_at = int(plan.get("start_at") or 0)
    increment = int(plan.get("increment_per_day") or 0)
    raw_max = plan.get("max_percent")
    max_percent = int(raw_max) if raw_max is not None else 100
    if start_at <= 0 or increment <= 0:
        return min(percent, max_percent)

    now = now_ms if now_ms is not None else int(time.time() * 1000)
    elapsed_days = max(0, (now - start_at) // 86_400_000)
    return min(max_percent, percent + elapsed_days * increment)


def _evaluate_update(
    release: models.AppRelease,
    platform: str,
    channel: str,
    version: str,
    build_number: int,
    install_key: str | None,
    organization_id: str | None = None,
) -> dict:
    """更新判定：组织定向 / 新版本 / 强制更新 / 强制降级 / 灰度拦截。"""
    if not _organization_allowed(release, organization_id):
        return {
            "update_available": False,
            "force": False,
            "reason": "ORGANIZATION_EXCLUDED",
        }

    current = _version_tuple(version) or (0, 0, 0)
    latest = _version_tuple(release.version) or (0, 0, 0)
    min_supported = _version_tuple(release.min_supported_version)
    below_min = min_supported is not None and current < min_supported

    targeted = False
    force = False
    reason = "UP_TO_DATE"
    if release.version == version and release.build_number == build_number:
        reason = "UP_TO_DATE"
    elif latest > current or (latest == current and release.build_number > build_number):
        targeted = True
        force = bool(release.force_update or below_min)
        if below_min:
            reason = "BELOW_MIN_SUPPORTED"
        elif release.force_update:
            reason = "FORCE_UPDATE"
        else:
            reason = "NEW_VERSION"
    elif release.force_update:
        # 发布旧版本（回滚）并开启强制更新：允许客户端降级
        targeted = True
        force = True
        reason = "FORCED_DOWNGRADE"
    else:
        reason = "UP_TO_DATE"

    # 灰度只拦「自愿更新」；强制更新必须全量，否则会长期停留在不兼容版本
    rollout_percent = _effective_rollout_percent(release)
    if targeted and not force and rollout_percent < 100 and install_key:
        if _rollout_bucket(platform, channel, install_key) >= rollout_percent:
            targeted = False
            reason = "ROLLOUT_HOLD"

    return {
        "update_available": targeted,
        "force": force if targeted else False,
        "reason": reason,
    }


def _latest_published(db: Session, platform: str, channel: str) -> models.AppRelease | None:
    return (
        db.query(models.AppRelease)
        .filter(
            models.AppRelease.platform == platform,
            models.AppRelease.channel == channel,
            models.AppRelease.status == "PUBLISHED",
        )
        .order_by(models.AppRelease.published_at.desc())
        .first()
    )


def _outdated_user_ids(db: Session, release: models.AppRelease) -> list[str]:
    """仍在使用低于该版本的用户，用于发布通知与手动提醒。

    只统计同平台同渠道的安装；版本与构建号都相同时视为已是最新，不做打扰。
    """
    rows = (
        db.query(
            models.AppInstall.user_id,
            models.AppInstall.app_version,
            models.AppInstall.build_number,
        )
        .filter(
            models.AppInstall.platform == release.platform,
            models.AppInstall.channel == release.channel,
            models.AppInstall.user_id.is_not(None),
        )
        .all()
    )
    target = ((_version_tuple(release.version) or (0, 0, 0)), release.build_number)
    return sorted(
        {
            user_id
            for user_id, version, build_number in rows
            if ((_version_tuple(version) or (0, 0, 0)), build_number) < target
        }
    )


class RegisterReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: Platform
    channel: Channel = "STABLE"
    version: str = Field(pattern=VERSION_PATTERN)
    build_number: int = Field(default=1, ge=1)
    artifact_url: str = Field(min_length=1, max_length=512)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    size_bytes: int = Field(ge=1)
    release_notes: str | None = Field(default=None, max_length=1024)
    force_update: bool = False
    min_supported_version: str | None = Field(default=None, pattern=VERSION_PATTERN)
    min_os_version: str | None = Field(default=None, max_length=32)


class RolloutPlan(BaseModel):
    """定时扩量：从 start_at 起每天增加 increment_per_day，直到 max_percent。"""

    model_config = ConfigDict(extra="forbid")
    start_at: int = Field(ge=0)
    increment_per_day: int = Field(ge=1, le=100)
    max_percent: int = Field(default=100, ge=0, le=100)


class PublishReleaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rollout_percent: int = Field(default=100, ge=0, le=100)
    # 不传表示沿用登记值；传 null / 空串表示清空最低支持版本
    force_update: bool | None = None
    min_supported_version: str | None = Field(default=None, pattern=VERSION_PATTERN)
    # 组织定向灰度：空/不传表示全组织
    target_organization_ids: list[str] | None = Field(default=None, max_length=200)
    rollout_plan: RolloutPlan | None = None


class InstallReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    install_key: str = Field(min_length=4, max_length=64)
    platform: Platform
    channel: Channel = "STABLE"
    app_version: str = Field(pattern=VERSION_PATTERN)
    build_number: int = Field(default=0, ge=0)
    os_version: str | None = Field(default=None, max_length=32)
    device_model: str | None = Field(default=None, max_length=64)


@router.get("/app-releases")
def list_app_releases(
    platform: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=100),
    user=Depends(require_roles(*APP_READ_ROLES)),
    db: Session = Depends(get_db),
):
    query = db.query(models.AppRelease)
    if platform:
        if platform not in PLATFORMS:
            raise AppError(422, "INVALID_PLATFORM", "平台取值非法")
        query = query.filter(models.AppRelease.platform == platform)
    if channel:
        if channel not in CHANNELS:
            raise AppError(422, "INVALID_CHANNEL", "渠道取值非法")
        query = query.filter(models.AppRelease.channel == channel)
    if status:
        if status not in STATUSES:
            raise AppError(422, "INVALID_RELEASE_STATUS", "版本状态取值非法")
        query = query.filter(models.AppRelease.status == status)
    total = query.count()
    rows = (
        query.order_by(models.AppRelease.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return ok(
        {
            "items": [app_release_dict(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    )


@router.post("/app-releases", status_code=201)
def register_app_release(
    body: RegisterReleaseRequest,
    request: Request,
    user=Depends(require_roles(SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
):
    exists = (
        db.query(models.AppRelease)
        .filter(
            models.AppRelease.platform == body.platform,
            models.AppRelease.channel == body.channel,
            models.AppRelease.version == body.version,
            models.AppRelease.build_number == body.build_number,
        )
        .first()
    )
    if exists is not None:
        raise AppError(409, "APP_RELEASE_EXISTS", "该平台渠道下相同版本与构建号已登记")

    release = models.AppRelease(
        platform=body.platform,
        channel=body.channel,
        version=body.version,
        build_number=body.build_number,
        artifact_url=body.artifact_url.strip(),
        sha256=body.sha256,
        size_bytes=body.size_bytes,
        release_notes=(body.release_notes or "").strip() or None,
        force_update=body.force_update,
        min_supported_version=body.min_supported_version,
        min_os_version=(body.min_os_version or "").strip() or None,
        status="DRAFT",
        created_by=user.user_id,
    )
    db.add(release)
    db.commit()
    record(
        action="app_release.register",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=user.organization_id,
        resource_type="app_release",
        resource_id=release.app_release_id,
        detail={
            "platform": release.platform,
            "channel": release.channel,
            "version": release.version,
            "build_number": release.build_number,
        },
        request=request,
    )
    return ok(app_release_dict(release))


@router.post("/app-releases/{app_release_id}/publish")
def publish_app_release(
    app_release_id: str,
    body: PublishReleaseRequest,
    request: Request,
    user=Depends(require_roles(SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
):
    """发布版本：同平台同渠道的旧 PUBLISHED 自动下线，客户端从下一轮检查起拿到新版本。"""
    release = db.get(models.AppRelease, app_release_id)
    if release is None:
        raise AppError(404, "APP_RELEASE_NOT_FOUND", "版本不存在")

    withdrawn = (
        db.query(models.AppRelease)
        .filter(
            models.AppRelease.platform == release.platform,
            models.AppRelease.channel == release.channel,
            models.AppRelease.status == "PUBLISHED",
            models.AppRelease.app_release_id != release.app_release_id,
        )
        .all()
    )
    for old in withdrawn:
        old.status = "WITHDRAWN"

    release.status = "PUBLISHED"
    release.rollout_percent = body.rollout_percent
    if body.force_update is not None:
        release.force_update = body.force_update
    release.min_supported_version = body.min_supported_version
    if body.target_organization_ids is not None:
        release.target_organization_ids = body.target_organization_ids
    if body.rollout_plan is not None:
        release.rollout_plan = body.rollout_plan.model_dump()
    release.published_at = _now()

    # 发布即触达：给仍在旧版本的安装用户写站内通知，推送由后台 Outbox 派发
    targets = _outdated_user_ids(db, release)
    notified = notification_service.notify_app_release(db, release, targets)
    db.commit()

    data = app_release_dict(release)
    data["notified_users"] = notified
    bus.publish({"type": "APP_RELEASE_UPDATED", "data": data})
    record(
        action="app_release.publish",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=user.organization_id,
        resource_type="app_release",
        resource_id=release.app_release_id,
        detail={
            "platform": release.platform,
            "channel": release.channel,
            "version": release.version,
            "build_number": release.build_number,
            "rollout_percent": release.rollout_percent,
            "force_update": release.force_update,
            "withdrawn": [old.app_release_id for old in withdrawn],
            "target_users": len(targets),
            "notified_users": notified,
        },
        request=request,
    )
    return ok(data)


@router.post("/app-releases/{app_release_id}/remind")
def remind_app_release(
    app_release_id: str,
    request: Request,
    user=Depends(require_roles(SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
):
    """提醒待更新用户：对仍停留在旧版本的安装再发一次站内通知（同一天去重）。"""
    release = db.get(models.AppRelease, app_release_id)
    if release is None:
        raise AppError(404, "APP_RELEASE_NOT_FOUND", "版本不存在")
    if release.status != "PUBLISHED":
        raise AppError(409, "APP_RELEASE_NOT_PUBLISHED", "只有已发布版本可以提醒用户更新")

    targets = _outdated_user_ids(db, release)
    # 按天去重：同一天多次点击只产生一批通知
    dedupe_key = (
        f"app-remind:{release.app_release_id}:{notification_service.local_date_str()}"
    )
    notified = notification_service.notify_app_release(
        db, release, targets, dedupe_key=dedupe_key
    )
    db.commit()
    record(
        action="app_release.remind",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=user.organization_id,
        resource_type="app_release",
        resource_id=release.app_release_id,
        detail={
            "platform": release.platform,
            "version": release.version,
            "target_users": len(targets),
            "notified_users": notified,
        },
        request=request,
    )
    return ok({"target_users": len(targets), "notified_users": notified})


@router.post("/app-releases/{app_release_id}/withdraw")
def withdraw_app_release(
    app_release_id: str,
    request: Request,
    user=Depends(require_roles(SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
):
    """下线版本：不再对外提供更新，已安装用户不受影响。"""
    release = db.get(models.AppRelease, app_release_id)
    if release is None:
        raise AppError(404, "APP_RELEASE_NOT_FOUND", "版本不存在")
    if release.status != "PUBLISHED":
        raise AppError(409, "APP_RELEASE_NOT_PUBLISHED", "只有已发布版本可以下线")

    release.status = "WITHDRAWN"
    db.commit()
    data = app_release_dict(release)
    bus.publish({"type": "APP_RELEASE_UPDATED", "data": data})
    record(
        action="app_release.withdraw",
        actor_user_id=user.user_id,
        actor_role=user.role,
        organization_id=user.organization_id,
        resource_type="app_release",
        resource_id=release.app_release_id,
        detail={"platform": release.platform, "version": release.version},
        request=request,
    )
    return ok(data)


@router.get("/app-updates/check")
def check_app_update(
    platform: Platform = Query(...),
    version: str = Query(pattern=VERSION_PATTERN),
    build_number: int = Query(default=0, ge=0),
    channel: Channel = Query(default="STABLE"),
    install_key: str | None = Query(default=None, min_length=4, max_length=64),
    organization_id: str | None = Query(default=None, max_length=36),
    db: Session = Depends(get_db),
):
    """客户端更新检查（公开接口，登录前也需要能升级）。

    灰度按 install_key 稳定分桶；未提供 install_key 时视为命中全量，
    低于 min_supported_version 的客户端忽略灰度强制升级。
    """
    release = _latest_published(db, platform, channel)
    if release is None:
        return ok(
            {
                "platform": platform,
                "channel": channel,
                "current_version": version,
                "current_build_number": build_number,
                "update_available": False,
                "force": False,
                "reason": "NO_RELEASE",
                "rollout_percent": 0,
                "latest": None,
            }
        )

    verdict = _evaluate_update(
        release,
        platform,
        channel,
        version,
        build_number,
        install_key,
        organization_id,
    )
    return ok(
        {
            "platform": platform,
            "channel": channel,
            "current_version": version,
            "current_build_number": build_number,
            "update_available": verdict["update_available"],
            "force": verdict["force"],
            "reason": verdict["reason"],
            "rollout_percent": _effective_rollout_percent(release),
            "latest": app_release_dict(release),
        }
    )


@router.get("/app-releases/{app_release_id}/compare")
def compare_app_release(
    app_release_id: str,
    with_id: str = Query(...),
    user=Depends(require_roles(*APP_READ_ROLES)),
    db: Session = Depends(get_db),
):
    """版本对比：返回两个版本的字段差异，便于发布前复核。"""
    left = db.get(models.AppRelease, app_release_id)
    right = db.get(models.AppRelease, with_id)
    if left is None or right is None:
        raise AppError(404, "APP_RELEASE_NOT_FOUND", "版本不存在")

    fields = (
        "platform",
        "channel",
        "version",
        "build_number",
        "size_bytes",
        "force_update",
        "min_supported_version",
        "min_os_version",
        "release_notes",
        "status",
        "rollout_percent",
        "target_organization_ids",
        "rollout_plan",
    )
    differences = {}
    for field in fields:
        from_value = getattr(left, field)
        to_value = getattr(right, field)
        if from_value != to_value:
            differences[field] = {"from": from_value, "to": to_value}
    return ok(
        {
            "left": app_release_dict(left),
            "right": app_release_dict(right),
            "differences": differences,
        }
    )


@router.post("/app-installs")
def report_app_install(
    body: InstallReportRequest,
    user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """移动端启动上报：按 install_key upsert，返回最新版本提示。"""
    now = _now()
    install = (
        db.query(models.AppInstall)
        .filter(models.AppInstall.install_key == body.install_key)
        .first()
    )
    if install is None:
        install = models.AppInstall(
            install_key=body.install_key,
            user_id=user.user_id,
            first_seen_at=now,
        )
        db.add(install)
    # 换人使用同一安装时以最近一次登录账号为准
    previous_date = (
        notification_service.local_date_of(install.last_seen_at)
        if install.last_seen_at is not None
        else None
    )
    install.user_id = user.user_id
    install.platform = body.platform
    install.channel = body.channel
    install.app_version = body.app_version
    install.build_number = body.build_number
    install.os_version = (body.os_version or "").strip() or None
    install.device_model = (body.device_model or "").strip() or None
    install.last_seen_at = now

    # 同一安装同一天只计一次，趋势图展示的是「当日上报过该版本的安装数」
    stat_date = notification_service.local_date_str()
    if previous_date != stat_date:
        organization_id = user.organization_id or ""
        daily = (
            db.query(models.AppInstallDaily)
            .filter(
                models.AppInstallDaily.organization_id == organization_id,
                models.AppInstallDaily.platform == body.platform,
                models.AppInstallDaily.channel == body.channel,
                models.AppInstallDaily.app_version == body.app_version,
                models.AppInstallDaily.build_number == body.build_number,
                models.AppInstallDaily.stat_date == stat_date,
            )
            .first()
        )
        if daily is None:
            db.add(
                models.AppInstallDaily(
                    organization_id=organization_id,
                    platform=body.platform,
                    channel=body.channel,
                    app_version=body.app_version,
                    build_number=body.build_number,
                    stat_date=stat_date,
                    devices=1,
                )
            )
        else:
            daily.devices += 1
    db.commit()

    release = _latest_published(db, body.platform, body.channel)
    verdict = {"update_available": False, "force": False, "reason": "NO_RELEASE"}
    if release is not None:
        verdict = _evaluate_update(
            release,
            body.platform,
            body.channel,
            body.app_version,
            body.build_number,
            body.install_key,
        )
    return ok(
        {
            "install": app_install_dict(install),
            "update_available": verdict["update_available"],
            "force": verdict["force"],
            "reason": verdict["reason"],
            "latest_version": release.version if release else None,
        }
    )


@router.get("/app-installs/stats")
def app_install_stats(
    user=Depends(require_roles(*APP_READ_ROLES)),
    db: Session = Depends(get_db),
):
    """安装覆盖率：按平台 / 版本聚合，并与当前已发布版本对比得出待更新数量。"""
    scope = visible_organization(user)
    query = db.query(models.AppInstall)
    if scope:
        query = query.join(
            models.User, models.User.user_id == models.AppInstall.user_id
        ).filter(models.User.organization_id == scope)

    total = query.count()
    cutoff = _now() - timedelta(days=7)
    active_7d = query.filter(models.AppInstall.last_seen_at >= cutoff).count()

    by_platform = {
        row[0]: row[1]
        for row in query.with_entities(models.AppInstall.platform, func.count())
        .group_by(models.AppInstall.platform)
        .all()
    }
    version_rows = (
        query.with_entities(
            models.AppInstall.platform,
            models.AppInstall.channel,
            models.AppInstall.app_version,
            models.AppInstall.build_number,
            func.count(),
        )
        .group_by(
            models.AppInstall.platform,
            models.AppInstall.channel,
            models.AppInstall.app_version,
            models.AppInstall.build_number,
        )
        .order_by(func.count().desc())
        .all()
    )

    published = (
        db.query(models.AppRelease).filter(models.AppRelease.status == "PUBLISHED").all()
    )
    latest_by_key = {(row.platform, row.channel): row for row in published}

    versions = []
    outdated = 0
    for platform, channel, app_version, build_number, count in version_rows:
        latest = latest_by_key.get((platform, channel))
        is_latest = bool(
            latest
            and latest.version == app_version
            and latest.build_number == build_number
        )
        if latest is not None and not is_latest:
            outdated += count
        versions.append(
            {
                "platform": platform,
                "channel": channel,
                "version": app_version,
                "build_number": build_number,
                "installs": count,
                "share": round(count / total, 4) if total else 0.0,
                "is_latest": is_latest,
            }
        )

    return ok(
        {
            "total_installs": total,
            "active_7d": active_7d,
            "by_platform": by_platform,
            "versions": versions,
            "latest": [
                {
                    "platform": row.platform,
                    "channel": row.channel,
                    "version": row.version,
                    "build_number": row.build_number,
                    "force_update": row.force_update,
                    "rollout_percent": row.rollout_percent,
                    "published_at": to_ms(row.published_at),
                }
                for row in published
            ],
            "outdated_installs": outdated,
            "generated_at": int(_now().timestamp() * 1000),
        }
    )


@router.get("/app-installs")
def list_app_installs(
    platform: str | None = Query(default=None),
    channel: str | None = Query(default=None),
    version: str | None = Query(default=None),
    outdated: bool = Query(default=False, description="只看低于当前发布版本的安装"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    user=Depends(require_roles(*APP_READ_ROLES)),
    db: Session = Depends(get_db),
):
    """安装明细：按平台 / 渠道 / 版本或「待更新」筛选，带归属账号，供控制台排查。"""
    if platform and platform not in PLATFORMS:
        raise AppError(422, "INVALID_PLATFORM", "平台取值非法")
    if channel and channel not in CHANNELS:
        raise AppError(422, "INVALID_CHANNEL", "渠道取值非法")

    query = db.query(models.AppInstall, models.User).outerjoin(
        models.User, models.User.user_id == models.AppInstall.user_id
    )
    scope = visible_organization(user)
    if scope:
        query = query.filter(models.User.organization_id == scope)
    if platform:
        query = query.filter(models.AppInstall.platform == platform)
    if channel:
        query = query.filter(models.AppInstall.channel == channel)
    if version:
        query = query.filter(models.AppInstall.app_version == version)

    if outdated:
        published = db.query(models.AppRelease).filter(
            models.AppRelease.status == "PUBLISHED"
        )
        if platform:
            published = published.filter(models.AppRelease.platform == platform)
        if channel:
            published = published.filter(models.AppRelease.channel == channel)
        conditions = [
            and_(
                models.AppInstall.platform == row.platform,
                models.AppInstall.channel == row.channel,
                or_(
                    models.AppInstall.app_version != row.version,
                    models.AppInstall.build_number != row.build_number,
                ),
            )
            for row in published.all()
        ]
        if not conditions:
            return ok({"items": [], "total": 0, "page": page, "page_size": page_size})
        query = query.filter(or_(*conditions))

    total = query.count()
    rows = (
        query.order_by(models.AppInstall.last_seen_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return ok(
        {
            "items": [app_install_dict(install, owner) for install, owner in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }
    )


@router.get("/app-installs/trend")
def app_install_trend(
    days: int = Query(7, ge=1, le=30),
    platform: str | None = Query(default=None),
    user=Depends(require_roles(*APP_READ_ROLES)),
    db: Session = Depends(get_db),
):
    """近 N 天版本上报趋势：按天聚合当日上报过的安装数，并给出各版本构成。"""
    if platform and platform not in PLATFORMS:
        raise AppError(422, "INVALID_PLATFORM", "平台取值非法")

    today = notification_service.local_now().date()
    dates = [
        (today - timedelta(days=offset)).strftime("%Y-%m-%d")
        for offset in range(days - 1, -1, -1)
    ]
    query = db.query(models.AppInstallDaily).filter(
        models.AppInstallDaily.stat_date.in_(dates)
    )
    scope = visible_organization(user)
    if scope:
        query = query.filter(models.AppInstallDaily.organization_id == scope)
    if platform:
        query = query.filter(models.AppInstallDaily.platform == platform)

    buckets = {
        date: {"date": date, "devices": 0, "versions": []} for date in dates
    }
    for row in query.all():
        bucket = buckets.get(row.stat_date)
        if bucket is None:
            continue
        bucket["devices"] += row.devices
        bucket["versions"].append(
            {
                "platform": row.platform,
                "channel": row.channel,
                "version": row.app_version,
                "build_number": row.build_number,
                "devices": row.devices,
            }
        )
    day_items = list(buckets.values())
    for item in day_items:
        item["versions"].sort(key=lambda v: v["devices"], reverse=True)
    return ok(
        {
            "days": day_items,
            "total_devices": sum(item["devices"] for item in day_items),
            "generated_at": int(_now().timestamp() * 1000),
        }
    )
