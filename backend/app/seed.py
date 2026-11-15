"""本地演示数据初始化。

仅当用户表为空且 bootstrap_demo_users 开启时创建，用于本地联调与权限验证。
生产环境通过运维脚本建号，不依赖此模块。
"""
from sqlalchemy.orm import Session

from .config import settings
from .models import AlarmRule, Organization, Room, User
from .security import hash_password

DEMO_USERS = [
    ("admin", "系统管理员", "SYSTEM_ADMIN", None),
    ("orgadmin", "机构管理员", "ORGANIZATION_ADMIN", settings.bootstrap_organization_id),
    ("staff", "护理人员", "CARE_STAFF", settings.bootstrap_organization_id),
    ("family", "家属", "FAMILY", settings.bootstrap_organization_id),
    ("viewer", "观察者", "VIEWER", settings.bootstrap_organization_id),
]


def seed_demo_organization(db: Session) -> None:
    """演示机构与两个房间：保证房间主数据在控制台有可选项。"""
    organization_id = settings.bootstrap_organization_id
    if not organization_id:
        return
    if db.get(Organization, organization_id) is None:
        db.add(Organization(organization_id=organization_id, code="DEMO", name="演示养老机构"))
    if db.query(Room).filter(Room.organization_id == organization_id).count() == 0:
        db.add_all(
            [
                Room(organization_id=organization_id, name="301", floor_no=3),
                Room(organization_id=organization_id, name="302", floor_no=3),
            ]
        )
    if db.query(AlarmRule).filter(AlarmRule.organization_id == organization_id).count() == 0:
        # 演示规则：危急事件立即建单，同设备 60s 内不重复，2 分钟未确认升级给机构管理员
        db.add(
            AlarmRule(
                organization_id=organization_id,
                name="危急事件默认规则",
                risk_level="CRITICAL",
                min_risk=0.8,
                cooldown_seconds=60,
                escalate_after_seconds=120,
                escalate_to_role="ORGANIZATION_ADMIN",
            )
        )
    db.commit()


def seed_demo_users(db: Session) -> None:
    if not settings.bootstrap_demo_users:
        return
    if db.query(User).count() > 0:
        return

    for username, display_name, role, organization_id in DEMO_USERS:
        password = (
            settings.bootstrap_admin_password if role == "SYSTEM_ADMIN" else "Demo@12345"
        )
        db.add(
            User(
                username=username,
                password_hash=hash_password(password),
                display_name=display_name,
                role=role,
                organization_id=organization_id,
            )
        )
    db.commit()
