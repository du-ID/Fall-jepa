"""Clean the probe install record created during App-install-report verification.

Default dry-run; add --apply to delete. Removes app_installs row with
install_key=probe-install-0001 and decrements the matching app_install_daily
device counter (deleting the row when it reaches zero).
"""
import sys

from app import models, notification_service
from app.db import SessionLocal

KEY = "probe-install-0001"
APPLY = "--apply" in sys.argv

db = SessionLocal()
install = db.query(models.AppInstall).filter(models.AppInstall.install_key == KEY).first()
if install is None:
    print("NO_PROBE_INSTALL（没有待清理的探针记录）")
    raise SystemExit(0)

user = db.query(models.User).filter(models.User.user_id == install.user_id).first()
org = (user.organization_id or "") if user else ""
stat_date = notification_service.local_date_of(install.last_seen_at) if install.last_seen_at else None
print(
    f"probe: install_id={install.install_id} user={install.user_id} org={org} "
    f"version={install.app_version} build={install.build_number} date={stat_date}"
)

daily = None
if stat_date:
    daily = (
        db.query(models.AppInstallDaily)
        .filter(
            models.AppInstallDaily.organization_id == org,
            models.AppInstallDaily.platform == install.platform,
            models.AppInstallDaily.channel == install.channel,
            models.AppInstallDaily.app_version == install.app_version,
            models.AppInstallDaily.build_number == install.build_number,
            models.AppInstallDaily.stat_date == stat_date,
        )
        .first()
    )
print("daily_devices_before", daily.devices if daily else None)

if not APPLY:
    print("(dry-run) 加 --apply 执行：删除该 install；daily.devices -= 1（归零则删行）")
    raise SystemExit(0)

db.delete(install)
if daily is not None:
    daily.devices = max(0, daily.devices - 1)
    if daily.devices == 0:
        db.delete(daily)
db.commit()
print(
    "APPLIED; remaining_installs",
    db.query(models.AppInstall).count(),
    "remaining_daily",
    db.query(models.AppInstallDaily).count(),
)