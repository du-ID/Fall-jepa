#!/usr/bin/env python3
"""从 common/contracts 生成 Python SDK/DTO（Pydantic v2）。

单一数据源：
  - common/contracts/enums/enums.yaml           -> falljepa_contracts/enums.py
  - common/contracts/json-schema/*.schema.json  -> falljepa_contracts/models.py

生成产物不手改；改契约后重跑本脚本即可。
用法：python generate.py
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

SDK_DIR = pathlib.Path(__file__).resolve().parent
CONTRACTS = (SDK_DIR / ".." / ".." / "contracts").resolve()
SCHEMA_DIR = CONTRACTS / "json-schema"
ENUMS_FILE = CONTRACTS / "enums" / "enums.yaml"
OUT_PKG = SDK_DIR / "falljepa_contracts"

# $defs 名 -> Python 类型表达式（标量与枚举）
REF_MAP = {
    "uuid": "UUID",
    "timestamp_ms": "int",
    "protocol_version": "str",
    "semver": "str",
    "risk": "float",
    "risk_level": "RiskLevel",
    "device_status": "DeviceStatus",
    "alarm_status": "AlarmStatus",
    "event_result": "EventResult",
    "message_type": "MessageType",
    "execution_result": "ExecutionResult",
    "error_code": "str",
}


def snake_to_pascal(name: str) -> str:
    return "".join(part.capitalize() for part in name.split("_"))


def load_enums() -> dict[str, list[str]]:
    """返回 { PascalCase类名: [枚举值...] }，同时记录 value-set -> 类名 映射。"""
    import yaml

    data = yaml.safe_load(ENUMS_FILE.read_text(encoding="utf-8"))
    result: dict[str, list[str]] = {}
    for key, body in data.items():
        if isinstance(body, dict) and "values" in body:
            result[snake_to_pascal(key)] = body["values"]
    return result


def gen_enums(enums: dict[str, list[str]]) -> str:
    lines = [
        '"""自动生成，勿手改。来源：common/contracts/enums/enums.yaml。"""',
        "from enum import Enum",
        "",
        "",
    ]
    for class_name in sorted(enums):
        values = enums[class_name]
        lines.append(f"class {class_name}(str, Enum):")
        for v in values:
            lines.append(f'    {v} = "{v}"')
        lines.append("")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def ref_name(ref: str) -> str:
    return ref.split("/")[-1]


def constraints(node: dict) -> str:
    """从 minimum/maximum/pattern/minLength/maxLength 生成 Field 参数片段。"""
    args = []
    if "minimum" in node:
        args.append(f"ge={node['minimum']}")
    if "maximum" in node:
        args.append(f"le={node['maximum']}")
    if "minLength" in node:
        args.append(f"min_length={node['minLength']}")
    if "maxLength" in node:
        args.append(f"max_length={node['maxLength']}")
    if "pattern" in node:
        args.append(f"pattern={node['pattern']!r}")
    return ", ".join(args)


class ModelGenerator:
    def __init__(self, enums: dict[str, list[str]]):
        self.enums = enums
        self.enum_by_values = {frozenset(v): k for k, v in enums.items()}
        self.used_enums: set[str] = set()
        self.used_extra_imports: set[str] = set()
        self.common = json.loads((SCHEMA_DIR / "_common.schema.json").read_text(encoding="utf-8"))
        self.common_defs = self.common["$defs"]

    def enum_for_values(self, values: list[str]) -> str | None:
        return self.enum_by_values.get(frozenset(values))

    def annotation(self, node: dict) -> str:
        """返回字段的 Python 类型注解；同时登记用到的枚举/额外 import。"""
        if "$ref" in node:
            name = ref_name(node["$ref"])
            base = REF_MAP[name]
            if name in ("risk_level", "device_status", "alarm_status",
                        "event_result", "message_type", "execution_result"):
                self.used_enums.add(base)
            return base

        t = node.get("type")
        if t == "string":
            if "enum" in node:
                cls = self.enum_for_values(node["enum"])
                if cls:
                    self.used_enums.add(cls)
                    return cls
                values = ", ".join(repr(value) for value in node["enum"])
                return f"Literal[{values}]"
            if node.get("format") == "uuid":
                return "UUID"
            return "str"
        if t == "integer":
            return "int"
        if t == "number":
            return "float"
        if t == "boolean":
            return "bool"
        if t == "array":
            item = self.annotation(node.get("items", {"type": "string"}))
            return f"list[{item}]"
        if t == "object":
            return "dict[str, Any]"
        if "const" in node:
            return f'Literal[{node["const"]!r}]'
        return "Any"

    def field(self, name: str, node: dict, required: bool) -> str:
        ann = self.annotation(node)
        args = ""
        # $ref 字段的约束从目标 $defs 取
        if "$ref" in node:
            target = self.common_defs.get(ref_name(node["$ref"]), {})
            args = constraints(target)
        else:
            args = constraints(node)
        # UUID 类型本身已保证格式，无需 pattern 约束
        if ann == "UUID":
            args = ""
        if not required:
            if args:
                return f"    {name}: {ann} | None = Field(default=None, {args})"
            return f"    {name}: {ann} | None = None"
        if args:
            return f"    {name}: {ann} = Field({args})"
        return f"    {name}: {ann}"

    def payload_class(self, schema: dict, class_prefix: str) -> str:
        payload = schema.get("$defs", {}).get("payload", {})
        props = payload.get("properties", {})
        required = set(payload.get("required", []))
        lines = [
            f"class {class_prefix}Payload(BaseModel):",
            '    model_config = ConfigDict(extra="forbid")',
        ]
        for name, node in props.items():
            description = node.get("description")
            if description:
                lines.append(f"    # {description}")
            lines.append(self.field(name, node, name in required))
        return "\n".join(lines)

    def message_class(self, schema: dict, class_prefix: str, msg_type: str) -> str:
        return "\n".join(
            [
                f"class {class_prefix}Message(MessageEnvelope):",
                f'    message_type: Literal["{msg_type}"]',
                f"    payload: {class_prefix}Payload",
            ]
        )

    def gen_models(self) -> str:
        header = [
            '"""自动生成，勿手改。来源：common/contracts/json-schema/*.schema.json。"""',
            "from __future__ import annotations",
            "",
            "from enum import Enum",
            "from typing import Any, Literal",
            "from uuid import UUID",
            "",
            "from pydantic import BaseModel, ConfigDict, Field",
        ]
        # 信封基类字段来自 _common.schema.json 的 envelope $defs
        envelope = self.common_defs["envelope"]
        envelope_props = envelope["properties"]
        header.append("")
        header.append("")
        header.append("class MessageEnvelope(BaseModel):")
        header.append('    model_config = ConfigDict(extra="forbid")')
        for name, node in envelope_props.items():
            if name == "payload":
                header.append("    payload: dict[str, Any]")
                continue
            header.append(self.field(name, node, True))
        header.append("")
        header.append("")

        body: list[str] = []
        for schema_file in sorted(SCHEMA_DIR.glob("*.schema.json")):
            if schema_file.name == "_common.schema.json":
                continue
            schema = json.loads(schema_file.read_text(encoding="utf-8"))
            # 从 allOf 找到 message_type const
            msg_type = None
            for part in schema.get("allOf", []):
                props = part.get("properties", {})
                if "message_type" in props and "const" in props["message_type"]:
                    msg_type = props["message_type"]["const"]
            if not msg_type:
                continue
            prefix = snake_to_pascal(msg_type)
            body.append(self.payload_class(schema, prefix))
            body.append("")
            body.append("")
            body.append(self.message_class(schema, prefix, msg_type))
            body.append("")
            body.append("")

        # 组装 import 段（在 header 中插入枚举 import）
        if self.used_enums:
            names = ", ".join(sorted(self.used_enums))
            header.insert(header.index('from pydantic import BaseModel, ConfigDict, Field'),
                          f"from .enums import {names}")

        return "\n".join(header + body).rstrip() + "\n"


def gen_init(model_class_names: list[str], enum_class_names: list[str]) -> str:
    lines = [
        '"""Fall-JEPA 跨端契约 SDK（自动生成，勿手改）。"""',
        "",
    ]
    if enum_class_names:
        lines.append(f"from .enums import {', '.join(sorted(enum_class_names))}")
    if model_class_names:
        lines.append(f"from .models import {', '.join(sorted(model_class_names))}")
    lines.append("")
    all_names = sorted(enum_class_names + model_class_names)
    lines.append("__all__ = [")
    for n in all_names:
        lines.append(f'    "{n}",')
    lines.append("]")
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    enums = load_enums()
    OUT_PKG.mkdir(parents=True, exist_ok=True)

    (OUT_PKG / "enums.py").write_text(gen_enums(enums), encoding="utf-8", newline="\n")

    gen = ModelGenerator(enums)
    models_text = gen.gen_models()
    (OUT_PKG / "models.py").write_text(models_text, encoding="utf-8", newline="\n")

    # 从 models.py 收集类名
    model_class_names = re.findall(r"^class (\w+)", models_text, flags=re.M)
    enum_class_names = list(enums.keys())
    (OUT_PKG / "__init__.py").write_text(
        gen_init(model_class_names, enum_class_names), encoding="utf-8", newline="\n"
    )

    print(f"生成完成 -> {OUT_PKG}")
    print(f"  枚举 {len(enum_class_names)} 个，模型类 {len(model_class_names)} 个")
    return 0


if __name__ == "__main__":
    sys.exit(main())
