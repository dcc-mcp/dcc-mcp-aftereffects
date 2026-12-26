import importlib.util
import json
from pathlib import Path

import pytest
from adobe.core.errors import CapabilityError, HostScriptError
from dcc_mcp_core import parse_skill_md
from jsonschema import validate

from dcc_mcp_aftereffects.operations import get_transform_keyframes, set_transform_keyframes

SKILL = (
    Path(__file__).parents[1] / "src" / "dcc_mcp_aftereffects" / "skills" / "aftereffects-layers"
)


class Broker:
    """Exercise the real AdobePy facade, including its choice of write RPC."""

    def __init__(self):
        self.methods = ["getKeyframes", "setKeyframes", "setKeyframesWithOptions"]
        self.layer = {"id": 42, "compId": 17, "locked": False}
        self.keys = [{"index": 1, "time": 0, "value": 100, "outInterpolation": "HOLD"}]
        self.calls = []

    def capabilities(self):
        return [
            {
                "capabilities": {
                    "host": "after-effects",
                    "namespaces": ["layer"],
                    "methods": {"layer": self.methods},
                }
            }
        ]

    def call(self, host, namespace, method, *, args, **kwargs):
        assert host == "after-effects"
        self.calls.append((method, args))
        if namespace == "project":
            if method == "getActive":
                return {"name": "Test"}
            assert method == "getCompositions"
            return [{"id": 17, "index": 1, "name": "2"}]
        assert namespace == "layer"
        if method == "getKeyframes":
            if self.keys is None:
                raise HostScriptError("Read failed")
            return self.keys
        assert method in ("getById", "setKeyframes", "setKeyframesWithOptions")
        return self.layer

    @property
    def writes(self):
        return [(method, args) for method, args in self.calls if method.startswith("set")]


@pytest.fixture
def broker(monkeypatch):
    broker = Broker()
    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kwargs: broker)
    return broker


@pytest.mark.parametrize("action", ["get", "set"])
def test_keyframe_skill_schema_script_and_actual_readback(broker, action):
    name = f"{action}_transform_keyframes"
    tool = next(tool for tool in parse_skill_md(str(SKILL)).tools if tool.name == name)
    assert tool.read_only == (action == "get")
    assert tool.destructive == (action == "set")
    arguments = {"composition_id": 17, "layer_id": 42, "property_name": "opacity"}
    edits = [{"time": 0, "inEase": {"influence": 65}, "outInterpolation": "HOLD"}]
    if action == "set":
        arguments["keyframes"] = edits
    validate(arguments, json.loads(tool.input_schema))
    spec = importlib.util.spec_from_file_location(name, SKILL / tool.source_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.main(**arguments)
    assert result["success"] is True
    assert result["context"] == {**arguments, "keyframes": broker.keys}
    assert broker.calls[-1] == ("getKeyframes", (17, 42, "opacity"))
    if action == "set":
        assert broker.writes == [
            ("setKeyframesWithOptions", (17, 42, {"property": "opacity", "keyframes": edits}))
        ]
    else:
        assert not broker.writes


def test_plain_values_do_not_require_curve_support(broker):
    broker.methods.remove("setKeyframesWithOptions")
    keys = [{"time": 0, "value": 100}]
    result = set_transform_keyframes(17, 42, "opacity", keys)
    assert broker.writes == [("setKeyframes", (17, 42, {"property": "opacity", "keyframes": keys}))]
    assert result["keyframes"] == broker.keys


@pytest.mark.parametrize(
    ("missing", "edit"),
    [
        ("getKeyframes", {"value": 10}),
        ("setKeyframes", {"value": 10}),
        ("setKeyframesWithOptions", {"inInterpolation": "LINEAR"}),
        ("setKeyframesWithOptions", {"value": 10, "outEase": {"influence": 30}}),
    ],
)
def test_missing_capability_prevents_entire_write(broker, missing, edit):
    broker.methods.remove(missing)
    with pytest.raises(CapabilityError, match=missing):
        set_transform_keyframes(17, 42, "opacity", [{"time": 0, "value": 0}, {"time": 1, **edit}])
    assert not broker.writes


@pytest.mark.parametrize(
    ("comp_id", "layer_id"),
    [(True, 42), ("17", 42), (0, 42), (17, False), (17, 0), (17, "42")],
)
def test_requires_explicit_positive_integer_ids(broker, comp_id, layer_id):
    with pytest.raises(ValueError, match="positive integer"):
        get_transform_keyframes(comp_id, layer_id, "opacity")
    assert not broker.writes


@pytest.mark.parametrize(
    ("comp_id", "layer_id", "fields"),
    [
        (1, 42, {}),
        (2, 42, {}),
        (17, 1, {"index": 1}),
        (17, 2, {"name": "2"}),
        (17, 42, {"compId": 18}),
        (17, 42, {"locked": True}),
    ],
)
def test_rejects_fallbacks_cross_comp_and_locked_targets(broker, comp_id, layer_id, fields):
    broker.layer.update(fields)
    with pytest.raises(HostScriptError):
        set_transform_keyframes(comp_id, layer_id, "opacity", [{"time": 1, "value": 0}])
    assert not broker.writes


@pytest.mark.parametrize(
    "bad_key",
    [
        {"time": 1},
        {"time": True, "value": 1},
        {"time": 1, "value": None},
        {"time": 1, "value": [1, 2]},
        {"time": 1, "value": float("inf")},
        {"time": 1, "value": 10**500},
        {"time": 1, "outInterpolation": "CUBIC"},
        {"time": 1, "inEase": {"influence": 0}},
        {"time": 1, "outEase": {"influence": 25, "speed": float("nan")}},
        {"time": 1, "outEase": []},
        {"time": 1, "value": 50, "outEaze": {}},
        {"time": 0, "value": 10},
    ],
)
def test_invalid_later_key_blocks_batch(broker, bad_key):
    with pytest.raises(ValueError):
        set_transform_keyframes(17, 42, "opacity", [{"time": 0, "value": 0}, bad_key])
    assert not broker.calls


@pytest.mark.parametrize(
    ("prop", "keys"),
    [
        ("rotation", []),
        ("position", [{"time": 0, "value": [1, 2]}, {"time": 1, "value": [1, 2, 3]}]),
        ("anchor_point", [{"time": 0, "value": [0, False]}]),
        ("scale", [{"time": 0, "inEase": [{"influence": 10}]}]),
        ("unsupported", [{"time": 0, "value": [1, 2]}]),
    ],
)
def test_invalid_property_or_batch_never_writes(broker, prop, keys):
    with pytest.raises(ValueError):
        set_transform_keyframes(17, 42, prop, keys)
    assert not broker.writes


def test_multidimensional_scale_and_spatial_position(broker):
    ease = {"speed": 0, "influence": 65}
    values = [1, 2, 3]
    for prop, entries in (("position", [ease]), ("scale", [ease, ease, ease])):
        key = {"time": 0, "value": values, "inEase": entries, "interpolation": "BEZIER"}
        set_transform_keyframes(17, 42, prop, [key])
        assert broker.writes[-1][1][2] == {"property": prop, "keyframes": [key]}
    with pytest.raises(ValueError, match="dimensions"):
        set_transform_keyframes(17, 42, "position", [{"time": 0, "inEase": [ease, ease]}])
    assert len(broker.writes) == 2


@pytest.mark.parametrize("keys", [None, []])
def test_readback_failure_warns_about_applied_write_without_retry(broker, keys):
    broker.keys = keys
    with pytest.raises(HostScriptError, match="Inspect before retrying"):
        set_transform_keyframes(17, 42, "opacity", [{"time": 0, "value": 100}])
    assert len(broker.writes) == 1
