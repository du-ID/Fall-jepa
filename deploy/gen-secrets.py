"""从 .env.docker.example 生成 backend/.env.docker，并填入随机密钥。

只在部署机本地执行；生成的文件已被 .gitignore 排除，切勿提交。
"""
import re
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
template = ROOT / "backend" / ".env.docker.example"
target = ROOT / "backend" / ".env.docker"

if not template.exists():
    raise SystemExit(f"模板不存在: {template}")

text = template.read_text(encoding="utf-8")

replacements = {
    "JWT_SECRET": secrets.token_hex(32),
    "INGEST_AUTH_TOKEN": secrets.token_hex(32),
    "BOOTSTRAP_ADMIN_PASSWORD": "Admin@" + secrets.token_urlsafe(12),
    "STORAGE_SECRET": secrets.token_hex(32),
    "LIVE_SECRET": secrets.token_hex(32),
    "PUSH_SECRET": secrets.token_hex(32),
}

for key, value in replacements.items():
    text = re.sub(rf"^{key}=.*$", f"{key}={value}", text, flags=re.M)

# 清理模板里的"必填"提示，避免和已生成的值混淆
text = text.replace("所有 <必填> 项上线前必须替换。", "密钥已由 deploy/gen-secrets.py 生成，请勿提交。")
text = text.replace("# <必填>", "# 已生成：")
text = re.sub(
    r"^LIVE_STREAM_BASE_URL=.*$",
    "LIVE_STREAM_BASE_URL=https://your-domain.com/edge",
    text,
    flags=re.M,
)

target.write_text(text, encoding="utf-8", newline="\n")
print(f"已生成 {target}")
print("密钥已写入文件，不在终端打印。")
print("提醒：")
print("  1) LIVE_SECRET 必须同步配置到 Edge 设备，否则实时预览 token 校验失败")
print("  2) LIVE_STREAM_BASE_URL 改成 https://<你的域名>/edge")
print("  3) BOOTSTRAP_ADMIN_PASSWORD 请从文件读取，首次登录后尽快更换")