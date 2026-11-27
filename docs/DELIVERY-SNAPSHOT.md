# 开源交付快照记录

- **生成时间**：2026-11-27
- **来源**：`git archive HEAD`（截至 `3860642`：`42c4f55` 纳入 `ICT/fall_jepa` 源码、`abbb5a5` 补 README ICT 说明、`8092419` 补 PC 端确认、`3860642` 纳入 audit_logs 迁移脚本，另含 `docs/FCM-REQUIRED-FILES.md`）
- **产物**：`Fall-JEPA-HEAD-snapshot.zip` —— **8.0 MB / 531 条目**
  - 存放于本机仓库外（如 `E:\Android\deliver\`），**不入 git**。
- **剔除内部文档**：`HANDOVER.md`、`Fall-JEPA_B角色完整工作清单_v1.0.md`
- **未纳入（由 `.gitignore` 排除）**：`ICT/models/*.onnx`、`ICT/weights/*.pt`、`edge/dist`、`edge/.build`、`connection.cloud.json`、`*.pem`、`*.key`、`local.properties`、`*.zip`、`.shots/` 等
- **脱敏校验**（2026-11-27）：
  - 公网 IP（`<server-host>` 实际值）在跟踪文件与快照 zip 内扫描：**NONE**；
  - 敏感残留（`*.onnx`/`*.pt`/`edge/dist`/`connection.cloud.json`）：**NONE**；
  - 演示口令仅保留在 `backend/app/seed.py`（按约定为权威来源），其余文档已改「见 seed」。
- **抽检结果**：
  - 根 `README.md`（首行 `# Fall-JEPA`）✅、`LICENSE` ✅；
  - `HANDOVER.md` / 角色清单：**不存在** ✅；
  - 含 `ICT/fall_jepa/video_io.py`，且 `def estimate_motion_states_iter` 存在 ✅；
  - 含 `deploy/audit-export.py` / `deploy/audit-import.py`、`docs/FCM-REQUIRED-FILES.md` ✅。

> 说明：快照**含**算法源码 `ICT/fall_jepa`，但**不含** B41 模型/权重（`ICT/models`、`ICT/weights`，体积大）。克隆者源码运行 Edge 需另行提供模型，获取方式见 `docs/EDGE-MISSING-FILES.md`。上传 zip 到交付位置即可，**不要把 zip 提交进 git**。