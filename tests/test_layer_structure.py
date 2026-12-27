"""Exercise structure operations through the published SDK without a running host."""

from unittest.mock import Mock

import pytest
from adobe.after_effects import AfterEffects
from adobe.core.errors import CapabilityError, HostScriptError
from adobe.core.errors import TimeoutError as AdobeTimeoutError
from test_runtime import capability_payload

from dcc_mcp_aftereffects.operations import create_structure_layer, update_layer_structure

COMP = {"id": 7, "index": 1, "name": "42"}
LAYER = {"id": 31, "compId": 7, "index": 2, "name": "3", "layerType": "shapelayer"}
PARENT = {"id": 51, "compId": 7, "name": "Controller", "nullLayer": True}


def session(method, *responses):
    client = Mock(target="default")
    client.capabilities.return_value = capability_payload(methods={"layer": [method]})
    client.call.side_effect = [{"name": "Test"}, [COMP], *responses]
    return AfterEffects(client=client)


def writes(app):
    return [
        (call.args[2], call.kwargs["args"])
        for call in app.client.call.call_args_list
        if call.args[2].startswith(("create", "update"))
    ]


@pytest.mark.parametrize(
    ("kind", "method", "options", "payload", "attributes"),
    [
        (
            "null",
            "createNull",
            {"duration": 2},
            {"duration": 2},
            {"nullLayer": True, "layerType": "avlayer"},
        ),
        (
            "camera",
            "createCamera",
            {"center_point": [10, 20]},
            {"centerPoint": [10, 20]},
            {"layerType": "camera", "threeDLayer": True},
        ),
        (
            "light",
            "createLight",
            {},
            {"centerPoint": None},
            {"layerType": "light", "threeDLayer": True},
        ),
        ("shape", "createShape", {}, {}, {"layerType": "shapelayer"}),
    ],
)
def test_create_by_id_reads_the_inserted_layer(kind, method, options, payload, attributes):
    created = {**LAYER, **attributes, "name": "New"}
    app = session(method, [PARENT], {"id": 31, "compId": 7}, created)
    result = create_structure_layer(7, kind, name="New", **options, app_factory=lambda: app)
    assert writes(app) == [(method, (7, {"name": "New", **payload}))]
    assert result["created"] is True
    layer = result["layer"]
    assert (layer["id"], layer["name"], layer["type"]) == (31, "New", attributes["layerType"])
    assert layer["three_d_layer"] == attributes.get("threeDLayer")
    assert layer["null_layer"] == attributes.get("nullLayer")


@pytest.mark.parametrize(
    ("kind", "options"),
    [
        ("shape", {"duration": 5}),
        ("null", {"duration": float("inf")}),
        ("null", {"duration": True}),
        ("null", {"center_point": [1, 2]}),
        ("camera", {"center_point": [1]}),
        ("light", {"center_point": [0, float("nan")]}),
        ("shape", {"name": ""}),
    ],
)
def test_invalid_creation_options_never_reach_host(kind, options):
    factory = Mock()
    with pytest.raises(ValueError):
        create_structure_layer(7, kind, **options, app_factory=factory)
    factory.assert_not_called()


@pytest.mark.parametrize(
    "result",
    [AdobeTimeoutError("timeout"), TimeoutError("socket"), PARENT, {"id": 31, "compId": 8}],
)
def test_ambiguous_creation_reports_original_ids_without_retry(result):
    app = session("createShape", [PARENT], result)
    with pytest.raises(HostScriptError, match="Inspect layer IDs") as caught:
        create_structure_layer(7, "shape", app_factory=lambda: app)
    assert caught.value.data == {"composition_id": 7, "previous_layer_ids": [51]}
    assert len(writes(app)) == 1


def test_parent_and_3d_are_applied_together_and_read_back():
    current = {**LAYER, "parentId": 51, "parentName": "Controller", "threeDLayer": True}
    app = session("updateLayer", LAYER, PARENT, LAYER, current)
    result = update_layer_structure(
        7, 31, parent_id=51, three_d_layer=True, app_factory=lambda: app
    )
    assert writes(app) == [("updateLayer", (7, 31, {"parent": 51, "threeDLayer": True}))]
    layer = result["layer"]
    assert layer["three_d_layer"] is True
    assert (layer["parent_id"], layer["parent_name"]) == (51, "Controller")


@pytest.mark.parametrize(
    ("options", "payload", "after"),
    [
        ({"parent_id": None}, {"parent": None}, {"parentId": None}),
        ({"three_d_layer": False}, {"threeDLayer": False}, {"parentId": 51, "threeDLayer": False}),
    ],
)
def test_detach_is_distinct_from_omitting_parent(options, payload, after):
    current = {**LAYER, "parentId": 51}
    app = session("updateLayer", current, current, {**current, **after})
    result = update_layer_structure(7, 31, **options, app_factory=lambda: app)
    assert writes(app) == [("updateLayer", (7, 31, payload))]
    assert result["layer"]["parent_id"] == after["parentId"]


@pytest.mark.parametrize("comp_id", [True, "7", 1, 42])
def test_create_never_falls_back_to_composition_name_or_index(comp_id):
    app = session("createShape")
    with pytest.raises((ValueError, HostScriptError)):
        create_structure_layer(comp_id, "shape", app_factory=lambda: app)
    assert not writes(app)


@pytest.mark.parametrize(
    ("layer_id", "options"),
    [
        (2, {"three_d_layer": True}),
        (3, {"parent_id": None}),
        (True, {"parent_id": None}),
        (31, {"parent_id": 51}),
        (31, {"parent_id": 31}),
        (31, {"parent_id": False}),
        (31, {"three_d_layer": 1}),
        (31, {}),
    ],
)
def test_reject_invalid_ids_and_inputs_before_update(layer_id, options):
    app = session("updateLayer", LAYER, {**PARENT, "compId": 8})
    with pytest.raises((ValueError, HostScriptError)):
        update_layer_structure(7, layer_id, **options, app_factory=lambda: app)
    assert not writes(app)


def test_reject_missing_capabilities_before_accessing_project():
    app = session("createText")
    with pytest.raises(CapabilityError, match="createLight"):
        create_structure_layer(7, "light", app_factory=lambda: app)
    with pytest.raises(CapabilityError, match="updateLayer"):
        update_layer_structure(7, 31, parent_id=None, app_factory=lambda: app)
    app.client.call.assert_not_called()


@pytest.mark.parametrize("kind", ["camera", "light"])
def test_3d_switch_on_a_fixed_layer_rejects_the_entire_request(kind):
    app = session("updateLayer", {**LAYER, "layerType": kind})
    with pytest.raises(ValueError, match="always 3D"):
        update_layer_structure(7, 31, three_d_layer=False, parent_id=None, app_factory=lambda: app)
    assert not writes(app)


def test_update_rejects_mismatching_readback():
    app = session("updateLayer", LAYER, {**LAYER, "threeDLayer": True}, LAYER)
    with pytest.raises(HostScriptError, match="readback mismatch"):
        update_layer_structure(7, 31, three_d_layer=True, app_factory=lambda: app)
    assert len(writes(app)) == 1
