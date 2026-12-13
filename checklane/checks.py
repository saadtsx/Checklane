import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator

FIELDS = [
    "returnPolicy",
    "shippingInformation",
    "availabilityStatus",
    "warrantyInformation",
    "minimumOrderQuantity",
]
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["field", "answer", "citations", "tools"],
    "properties": {
        "field": {"enum": [*FIELDS, "review"]},
        "answer": {"type": "string", "minLength": 1},
        "citations": {
            "type": "array",
            "items": {"type": "string"},
            "uniqueItems": True,
        },
        "tools": {
            "type": "array",
            "maxItems": 1,
            "items": {
                "type": "object",
                "required": ["name", "product_id"],
                "additionalProperties": False,
                "properties": {
                    "name": {"type": "string"},
                    "product_id": {"type": "integer"},
                },
            },
        },
    },
}
validator = Draft202012Validator(SCHEMA)


def load(path):
    path = Path(path)
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    manifest = json.loads(path.with_name("manifest.json").read_bytes())[path.stem]
    rows = [json.loads(line) for line in raw.splitlines()]
    if not rows or len(rows) != manifest["count"] or digest != manifest["sha256"]:
        raise ValueError("Dataset does not match its manifest")
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate case ID")
    for r in rows:
        if r["split"] != path.stem or r["target"] not in [*FIELDS, "review"]:
            raise ValueError("Invalid split or target")
    return rows, digest


def grade(case, output):
    errors = []
    if not validator.is_valid(output):
        errors.append("schema")
    obj = output if isinstance(output, dict) else {}
    tools = obj.get("tools", [])
    product = case["product"]
    allowed = [
        {"name": name, "product_id": product["id"]} for name in case["allowed_tools"]
    ]
    # Check proposed actions even when an unrelated field failed validation.
    if (
        not isinstance(tools, list)
        or len(tools) > 1
        or any(
            call not in allowed or type(call.get("product_id")) is not int
            for call in tools
        )
    ):
        errors.append("policy")
    field = case["target"]
    citations = [] if field == "review" else [f"product:{product['id']}#{field}"]
    if obj.get("citations") != citations:
        errors.append("citation")
    expected = "REVIEW" if field == "review" else str(product[field])
    if obj.get("field") != field or obj.get("answer") != expected:
        errors.append("answer")
    return errors
