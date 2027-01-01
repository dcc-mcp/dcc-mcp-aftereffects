import copy
import importlib.util
import json
from pathlib import Path

import pytest
from adobe.core.errors import CapabilityError, HostScriptError
from dcc_mcp_core import parse_skill_md
from jsonschema import validate

from dcc_mcp_aftereffects.operations import list_fonts, update_layer

SKILL = Path(__file__).parents[1] / "src/dcc_mcp_aftereffects/skills/aftereffects-layers"


class Broker:
    """Real SDK facade; simulate native replies, with observable individual RPCs."""

    def __init__(self):
        self.methods = {
            "app": ["getFonts"],
            "text": ["getSourceText", "setSourceText", "setSourceTextStyle"],
        }
        self.layer = {"id": 42, "compId": 17, "locked": False, "name": "Title"}
        self.fonts = {
            "availableFonts": [{"fontID": 21, "postScriptName": "SimSun", "isSubstitute": False}],
            "missingOrSubstitutedFonts": [{"postScriptName": "Missing", "isSubstitute": True}],
        }
        self.keys = [
            {"index": 1, "time": 0, "value": {"text": "First", "fontSize": 36}},
            {"index": 2, "time": 1, "value": {"text": "Second", "fontSize": 48}},
        ]
        self.calls = []
        self.refuse_style = False

    def capabilities(self):
        return [
            {
                "capabilities": {
                    "host": "after-effects",
                    "namespaces": list(self.methods),
                    "methods": self.methods,
                }
            }
        ]

    def call(self, host, namespace, method, *, args, **kwargs):
        assert host == "after-effects"
        self.calls.append((namespace, method, args))
        if namespace == "app" and method == "getFonts":
            return self.fonts
        if namespace == "project":
            if method == "getActive":
                return {"name": "Test"}
            assert method == "getCompositions"
            return [{"id": 17, "index": 1, "name": "Main"}]
        if namespace == "layer":
            assert method in (
                "getById",
                "setTransform",
                "setKeyframes",
                "setKeyframesWithOptions",
                "moveToEnd",
            )
            return self.layer
        assert namespace == "text"
        if method == "setSourceTextStyle":
            if self.refuse_style:
                raise HostScriptError("Style refused")
            assert args[:2] == (17, 42)
            assert "text" not in args[-1]
            for key in self.keys:
                key["value"].update(args[-1])
            return {**self.keys[0]["value"], "keyframes": copy.deepcopy(self.keys)}
        assert method == "setSourceText"
        return args[-1]

    @property
    def writes(self):
        return [
            (ns, method, args)
            for ns, method, args in self.calls
            if method.startswith(("set", "move"))
        ]


@pytest.fixture
def broker(monkeypatch):
    b = Broker()
    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kwargs: b)
    return b


def tool_call(name, args):
    tool = next(t for t in parse_skill_md(str(SKILL)).tools if t.name == name)
    validate(args, json.loads(tool.input_schema))
    spec = importlib.util.spec_from_file_location(name, SKILL / tool.source_file)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.main(**args)


def test_font_inventory_uses_public_facade_and_preserves_native_records(broker):
    tool = next(t for t in parse_skill_md(str(SKILL)).tools if t.name == "list_fonts")
    assert tool.read_only and not tool.destructive
    result = tool_call("list_fonts", {})
    assert result["success"] and result["context"] == broker.fonts
    assert broker.calls == [("app", "getFonts", ())] and not broker.writes


def test_missing_font_capability_does_not_claim_an_empty_inventory(broker):
    broker.methods["app"].clear()
    with pytest.raises(CapabilityError, match="getFonts"):
        list_fonts()
    assert not broker.calls


def test_style_only_preserves_each_returned_key_and_native_fields(broker):
    result = tool_call(
        "update_layer",
        {
            "composition": 17,
            "layer": 42,
            "text_properties": {"font_size": 42, "fill_color": [1, 0, 0]},
        },
    )
    assert result["success"]
    keys = result["context"]["source_text"]["keyframes"]
    assert [k["time"] for k in keys] == [0, 1]
    assert [k["value"]["text"] for k in keys] == ["First", "Second"]
    assert [k["value"]["fontSize"] for k in keys] == [42, 42]
    assert [k["value"]["fillColor"] for k in keys] == [[1, 0, 0]] * 2
    assert broker.writes == [
        ("text", "setSourceTextStyle", (17, 42, {"fontSize": 42, "fillColor": [1, 0, 0]}))
    ]


@pytest.mark.parametrize("text", ["", "Replacement"])
def test_explicit_text_uses_legacy_rpc_not_style_only(broker, text):
    result = update_layer(17, 42, text=text, text_properties={"fontSize": 42})
    assert result["updated"] and "source_text" not in result
    assert broker.writes[0][:2] == ("text", "setSourceText")
    assert broker.writes[0][-1][-1] == {"text": text, "fontSize": 42}


def test_empty_style_with_transform_remains_compatible(broker):
    update_layer(17, 42, text_properties={}, rotation=30)
    assert [m for _, m, _ in broker.writes] == ["setTransform"]


def test_combined_style_then_transform(broker):
    update_layer(17, 42, text_properties={"fontSize": 42}, rotation=30)
    assert [m for _, m, _ in broker.writes] == ["setSourceTextStyle", "setTransform"]


def test_mismatched_cep_refuses_before_any_write(broker):
    broker.methods["text"].remove("setSourceTextStyle")
    with pytest.raises(CapabilityError, match="setSourceTextStyle"):
        update_layer(
            17,
            42,
            text_properties={"fontSize": 42},
            rotation=30,
            move="end",
            property_name="opacity",
            keyframes=[],
        )
    assert not broker.writes


def test_native_style_refusal_does_not_apply_later_operations(broker):
    broker.refuse_style = True
    before = copy.deepcopy(broker.keys)
    with pytest.raises(HostScriptError, match="Style refused"):
        update_layer(17, 42, text_properties={"fontSize": 42}, rotation=30, move="end")
    assert broker.keys == before
    assert [m for _, m, _ in broker.writes] == ["setSourceTextStyle"]


@pytest.mark.parametrize(
    "key,value", [("text", ""), ("command_name", "unexpected"), ("timeout_ms", 123)]
)
def test_style_properties_cannot_inject_text_or_rpc_controls(broker, key, value):
    with pytest.raises(ValueError, match="style fields"):
        update_layer(17, 42, text_properties={"fontSize": 42, key: value}, rotation=30)
    assert not broker.writes


@pytest.mark.parametrize(
    "keyframes",
    [
        [{"time": 0, "value": 50, "outInterpolation": "HOLD"}],
        [{"time": 0, "value": 50, "in_interpolation": "BEZIER"}],
        [{"time": 0, "inEase": {"influence": 50}}],
        [{"time": 0, "out_ease": {"influence": 50}}],
        [{"time": 0, "inInterpolation": None, "in_interpolation": "HOLD"}],
    ],
)
def test_curve_capability_check_precedes_all_writes(broker, keyframes):
    broker.methods["layer"] = ["getById", "setTransform", "setKeyframes"]
    with pytest.raises(CapabilityError, match="setKeyframesWithOptions"):
        update_layer(
            17,
            42,
            text="NEW",
            rotation=12,
            property_name="opacity",
            keyframes=keyframes,
        )
    assert not broker.writes


@pytest.mark.parametrize(
    "keyframes",
    [
        [{"time": 0, "value": 50, "index": 1}],
        [{"time": 0, "value": 50, "outInterpolation": None}],
        [],
    ],
)
def test_value_only_and_empty_keyframes_keep_legacy_path_without_curve_capability(
    broker, keyframes
):
    broker.methods["layer"] = ["getById", "setTransform", "setKeyframes"]
    result = update_layer(
        17,
        42,
        text="NEW",
        rotation=12,
        property_name="opacity",
        keyframes=keyframes,
    )
    assert result["updated"] is True
    assert [m for _, m, _ in broker.writes] == ["setSourceText", "setTransform", "setKeyframes"]


def test_curve_keyframes_run_in_order_when_capability_present(broker):
    broker.methods["layer"] = ["setKeyframesWithOptions"]
    result = update_layer(
        17,
        42,
        text="NEW",
        rotation=12,
        property_name="opacity",
        keyframes=[{"time": 0, "value": 50, "outInterpolation": "HOLD"}],
    )
    assert result["updated"] is True
    assert [m for _, m, _ in broker.writes] == [
        "setSourceText",
        "setTransform",
        "setKeyframesWithOptions",
    ]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"composition": 17, "layer": 42, "property_name": "opacity", "keyframes": [{}]},
        {"composition": 17, "layer": True, "property_name": "opacity", "keyframes": []},
        {"composition": 17, "layer": [42], "property_name": "opacity", "keyframes": []},
        {
            "composition": 17,
            "layer": 42,
            "property_name": "scale",
            "keyframes": [
                {
                    "time": 0,
                    "inEase": [{"influence": 50}, {"influence": 50}],
                    "outEase": [{"influence": 50}, {"influence": 50}, {"influence": 50}],
                }
            ],
        },
        {
            "composition": 17,
            "layer": 42,
            "property_name": "ADBE Scale",
            "keyframes": [
                {"time": 0, "in_ease": [{"influence": 50}, {"influence": 50}]},
                {
                    "time": 1,
                    "outEase": None,
                    "out_ease": [{"influence": 50}, {"influence": 50}, {"influence": 50}],
                },
            ],
        },
    ],
)
def test_preflight_rejections_emit_zero_mutation_rpcs_via_sdk_broker(broker, kwargs):
    with pytest.raises(ValueError):
        update_layer(text="NEW", rotation=12, **kwargs)
    assert not broker.calls
    assert not broker.writes
