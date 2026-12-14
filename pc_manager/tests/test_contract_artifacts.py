"""Validate the shared OpenAPI document and WebSocket golden fixtures."""

import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012


COMMON = Path(__file__).resolve().parents[2] / "common"
CONTRACTS = COMMON / "contracts"
GOLDEN = COMMON / "examples" / "golden_messages"


def read_json(path):
    import yaml
    return yaml.safe_load(path.read_text(encoding="utf-8"))


class ContractArtifactsTest(unittest.TestCase):
    def test_openapi_31_document(self):
        path = CONTRACTS / "openapi" / "openapi.yaml"
        validate(read_json(path), base_uri=path.as_uri())

    @classmethod
    def setUpClass(cls):
        schema_dir = CONTRACTS / "json-schema"
        paths = sorted(schema_dir.glob("*.schema.json")) + [CONTRACTS / "enums" / "enums.yaml"]
        resources = []
        for path in paths:
            document = read_json(path)
            Draft202012Validator.check_schema(document)
            resources.append((
                path.as_uri(),
                Resource.from_contents(document, default_specification=DRAFT202012),
            ))
        cls.ws_validator = Draft202012Validator(
            {"$ref": (schema_dir / "envelope.schema.json").as_uri()},
            registry=Registry().with_resources(resources),
            format_checker=FormatChecker(),
        )

    def test_golden_websocket_messages(self):
        paths = sorted(GOLDEN.glob("*.json"))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(file=path.name):
                self.ws_validator.validate(read_json(path))

    def test_rejects_incompatible_wire_frames(self):
        example = read_json(GOLDEN / "risk_critical.json")
        payload = example["payload"]
        mutations = (
            {"protocol_version": "2.0"},
            {"message_id": "not-a-uuid"},
            {"payload": {**payload, "risk": 1.1}},
            {"payload": {**payload, "risk_level": "OFFLINE"}},
        )
        for mutation in mutations:
            with self.subTest(mutation=mutation):
                self.assertFalse(self.ws_validator.is_valid({**example, **mutation}))


if __name__ == "__main__":
    unittest.main()
