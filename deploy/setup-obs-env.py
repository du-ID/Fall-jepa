"""把华为云 OBS(S3) 配置写入 backend/.env.docker。

在服务器上运行，凭据从 credentials csv 读取，不打印明文：

    python3 setup-obs-env.py /tmp/cred.csv
"""
import csv
import pathlib
import re
import sys

ENV = pathlib.Path("/opt/falljepa/backend/.env.docker")
BUCKET = "falljepa-recordings-a1b2"
REGION = "cn-north-4"

cred_path = pathlib.Path(sys.argv[1])
rows = list(csv.reader(cred_path.read_text(encoding="utf-8-sig").splitlines()))
header = rows[0]
ak = rows[1][header.index("Access Key Id")]
sk = rows[1][header.index("Secret Access Key")]

conf = {
    "STORAGE_BACKEND": "s3",
    "S3_ENDPOINT_URL": f"https://obs.{REGION}.myhuaweicloud.com",
    "S3_BUCKET": BUCKET,
    "S3_ACCESS_KEY": ak,
    "S3_SECRET_KEY": sk,
    "S3_REGION": REGION,
}

lines = ENV.read_text(encoding="utf-8").splitlines()
seen = set()
out = []
for line in lines:
    match = re.match(r"^([A-Z0-9_]+)=", line)
    if match and match.group(1) in conf:
        key = match.group(1)
        out.append(f"{key}={conf[key]}")
        seen.add(key)
    elif line.lstrip("# ").startswith("S3_"):
        continue
    else:
        out.append(line)
for key, value in conf.items():
    if key not in seen:
        out.append(f"{key}={value}")

ENV.write_text("\n".join(out) + "\n", encoding="utf-8")
print("OBS 配置已写入 backend/.env.docker")
print("已替换:", sorted(seen))
print("新追加:", sorted(set(conf) - seen))