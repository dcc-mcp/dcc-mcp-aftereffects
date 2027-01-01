from types import SimpleNamespace
from typing import Optional
from unittest import mock

import pytest
from adobe.core.dom import DomObject
from adobe.core.errors import HostScriptError

from dcc_mcp_aftereffects.operations import (
    TOOL_NAMESPACE_COVERAGE,
    configure_output_module,
    configure_render_queue_item,
    control_render_queue,
    create_composition,
    create_layer,
    evaluate_extend_script,
    inspect_composition,
    inspect_layer,
    inspect_project,
    inspect_render_queue,
    list_project_items,
    official_dom,
    queue_composition,
    save_project,
    update_layer,
)
from dcc_mcp_aftereffects.runtime import REQUIRED_METHODS


def item(**overrides):
    values = {
        "id": 1,
        "index": 1,
        "name": "Main",
        "item_type": "composition",
        "type_name": "CompItem",
        "parent_folder_id": None,
        "parent_folder_name": None,
        "selected": False,
        "width": 1920,
        "height": 1080,
        "duration": 5.0,
        "frame_rate": 24.0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def layer(**overrides):
    values = {
        "id": 10,
        "index": 1,
        "name": "Title",
        "layer_type": "text",
        "type_name": "TextLayer",
        "comp_id": 1,
        "source_id": None,
        "source_name": None,
        "selected": True,
        "enabled": True,
        "solo": False,
        "locked": False,
        "shy": False,
        "is_text": True,
        "three_d_layer": False,
        "null_layer": False,
        "parent_id": None,
        "parent_name": None,
        "start_time": 0.0,
        "in_point": 0.0,
        "out_point": 5.0,
        "stretch": 100.0,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def render_item(**overrides):
    values = {
        "id": 20,
        "index": 1,
        "comp_id": 1,
        "comp_name": "Main",
        "status": "QUEUED",
        "elapsed_seconds": 0.0,
        "render": True,
        "skip_frames": 0,
        "queue_item_notify": False,
        "time_span_start": 0.0,
        "time_span_duration": 5.0,
        "num_output_modules": 1,
        "templates": ["Best Settings"],
        "settings": {},
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def output_module(**overrides):
    values = {
        "item_index": 1,
        "index": 1,
        "name": "Lossless",
        "output_path": "output.mov",
        "include_source_xmp": False,
        "post_render_action": "NONE",
        "templates": ["Lossless"],
        "settings": {},
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_tools_cover_every_advertised_bridge_namespace():
    assert set(TOOL_NAMESPACE_COVERAGE) == set(REQUIRED_METHODS)
    assert all(tools for tools in TOOL_NAMESPACE_COVERAGE.values())


@pytest.mark.parametrize(
    ("duration", "frame_rate", "field"),
    [(0, 24, "duration"), (-1, 24, "duration"), (1, 0, "frame_rate"), (1, -1, "frame_rate")],
)
def test_create_composition_rejects_nonpositive_timing_before_host_access(
    duration, frame_rate, field
):
    app_factory = mock.Mock()
    with pytest.raises(ValueError, match=field):
        create_composition("Intro", 160, 90, duration, frame_rate, app_factory=app_factory)
    app_factory.assert_not_called()


def test_project_listing_and_composition_creation_use_typed_facade():
    composition = item(
        num_layers=0,
        work_area_start=0.0,
        work_area_duration=5.0,
        layers=[],
        selected_layers=[],
    )
    project = SimpleNamespace(
        items=[composition],
        compositions=[composition],
        footage_items=[],
        folders=[],
        selected_items=[],
        get_item_by_id=mock.Mock(return_value=composition),
        get_items_by_name=mock.Mock(return_value=[composition]),
        create_composition=mock.Mock(return_value=composition),
    )
    app_factory = mock.Mock(return_value=SimpleNamespace(project=project))

    assert list_project_items(item_id=1, app_factory=app_factory)["count"] == 1
    result = create_composition("Main", 1920, 1080, 5.0, 24.0, app_factory=app_factory)

    assert result["created"] is True
    project.create_composition.assert_called_once_with(
        "Main",
        width=1920,
        height=1080,
        duration=5.0,
        frame_rate=24.0,
        pixel_aspect=1.0,
    )


def test_layer_tools_cover_details_creation_transform_keyframes_and_order():
    source_text = SimpleNamespace(
        text="Hello",
        font="Arial",
        font_size=48,
        fill_color=[1, 1, 1],
        stroke_color=[0, 0, 0],
        tracking=0,
        justification="CENTER_JUSTIFY",
    )
    effect = SimpleNamespace(
        id=1, index=1, name="Glow", match_name="ADBE Glo2", enabled=True, active=True
    )
    mask = SimpleNamespace(
        id=2,
        index=1,
        name="Mask 1",
        mask_mode="ADD",
        inverted=False,
        locked=False,
        opacity=100,
        feather=[0, 0],
        expansion=0,
    )
    updated = layer(name="Updated")
    text_layer = layer(source_text=source_text, effects=[effect], masks=[mask])
    text_layer.set_source_text = mock.Mock()
    text_layer.set_transform = mock.Mock(return_value=updated)
    updated.set_keyframes = mock.Mock(return_value=updated)
    updated.move_to_end = mock.Mock(return_value=updated)
    solid = layer(id=11, name="Solid", layer_type="solid", is_text=False)
    composition = item(
        num_layers=1,
        work_area_start=0.0,
        work_area_duration=5.0,
        layers=[text_layer],
        selected_layers=[text_layer],
        get_layer_by_id=mock.Mock(return_value=text_layer),
        add_solid_layer=mock.Mock(return_value=solid),
    )
    project = SimpleNamespace(compositions=[composition])
    app_factory = mock.Mock(return_value=SimpleNamespace(project=project))

    assert inspect_composition(1, app_factory=app_factory)["layers"][0]["name"] == "Title"
    explicit = inspect_composition(1, app_factory=app_factory)
    assert explicit["resolved_via"] == "explicit"
    details = inspect_layer(1, 10, app_factory=app_factory)
    assert details["source_text"]["text"] == "Hello"
    assert details["effects"][0]["name"] == "Glow"
    assert details["masks"][0]["name"] == "Mask 1"
    assert details["resolved_via"] == {"composition": "explicit", "layer": "explicit"}

    created = create_layer(1, "solid", color=[1, 0, 0], app_factory=app_factory)
    assert created["layer"]["name"] == "Solid"
    assert created["resolved_via"] == "explicit"
    composition.add_solid_layer.assert_called_once()

    result = update_layer(
        1,
        10,
        text="Updated",
        position=[100, 200],
        property_name="opacity",
        keyframes=[{"time": 0, "value": 0}, {"time": 1, "value": 100}],
        move="end",
        app_factory=app_factory,
    )
    assert result["layer"]["name"] == "Updated"
    assert result["resolved_via"] == {"composition": "explicit", "layer": "explicit"}
    text_layer.set_source_text.assert_called_once_with("Updated")
    text_layer.set_transform.assert_called_once_with(
        position=[100, 200], scale=None, rotation=None, opacity=None, anchor_point=None
    )
    updated.set_keyframes.assert_called_once()
    updated.move_to_end.assert_called_once_with()


@pytest.mark.parametrize(
    "extra", [{}, {"rotation": 30, "move": "end", "property_name": "opacity", "keyframes": []}]
)
def test_update_layer_style_rejection_precedes_other_writes(extra):
    text_layer = layer(
        id=13, set_source_text=mock.Mock(side_effect=HostScriptError("Style refused"))
    )
    for name in ("set_transform", "set_keyframes", "move_to_end"):
        setattr(text_layer, name, mock.Mock(return_value=text_layer))
    composition = item(layers=[text_layer], get_layer_by_id=mock.Mock(return_value=text_layer))
    app_factory = mock.Mock(
        return_value=SimpleNamespace(project=SimpleNamespace(compositions=[composition]))
    )
    with pytest.raises(HostScriptError, match="Style refused"):
        update_layer(1, 13, text_properties={"fontSize": 42}, app_factory=app_factory, **extra)
    text_layer.set_source_text.assert_called_once_with(None, fontSize=42)
    text_layer.set_transform.assert_not_called()
    text_layer.set_keyframes.assert_not_called()
    text_layer.move_to_end.assert_not_called()


@pytest.mark.parametrize("text", ["OAT style-only", ""])
def test_update_layer_accepts_explicit_text_and_style_including_empty_text(text):
    text_layer = layer(id=13, set_source_text=mock.Mock())
    composition = item(layers=[text_layer], get_layer_by_id=mock.Mock(return_value=text_layer))
    app_factory = mock.Mock(
        return_value=SimpleNamespace(project=SimpleNamespace(compositions=[composition]))
    )
    result = update_layer(
        1, 13, text=text, text_properties={"fontSize": 48}, app_factory=app_factory
    )
    assert result["updated"] is True
    text_layer.set_source_text.assert_called_once_with(text, fontSize=48)


def test_update_layer_empty_style_dict_does_not_prevent_transform():
    text_layer = layer(id=13, set_source_text=mock.Mock())
    text_layer.set_transform = mock.Mock(return_value=text_layer)
    composition = item(layers=[text_layer], get_layer_by_id=mock.Mock(return_value=text_layer))
    app_factory = mock.Mock(
        return_value=SimpleNamespace(project=SimpleNamespace(compositions=[composition]))
    )
    result = update_layer(1, 13, text_properties={}, rotation=30, app_factory=app_factory)
    assert result["updated"] is True
    text_layer.set_source_text.assert_not_called()
    text_layer.set_transform.assert_called_once_with(
        position=None, scale=None, rotation=30, opacity=None, anchor_point=None
    )


@pytest.mark.parametrize(
    ("extra", "match"),
    [
        ({"property_name": "opacity"}, "provided together"),
        ({"keyframes": [{"time": 0, "value": 100}]}, "provided together"),
        ({"property_name": "   ", "keyframes": []}, "non-empty string"),
        ({"property_name": "opacity", "keyframes": "bad"}, "must be a list"),
        ({"property_name": "opacity", "keyframes": [123]}, "must be an object"),
        ({"move": "invalid"}, "Unsupported layer move"),
        ({"move": "before"}, "relative_to is required"),
        ({"move": "after"}, "relative_to is required"),
        ({"move": "end", "relative_to": 11}, "only valid for before/after"),
        ({"relative_to": 11}, "only valid for before/after"),
        ({"text_properties": {"text": "inject"}}, "style fields"),
        ({"text_properties": {"command_name": "x"}}, "style fields"),
        ({"text_properties": {"timeout_ms": 10}}, "style fields"),
        ({"text_properties": ["bad"]}, "must be an object"),
        ({"text": 123}, "must be a string"),
        ({"rotation": float("nan")}, "finite number"),
        ({"opacity": True}, "finite number"),
        ({"position": [100]}, "2- or 3-element"),
        ({"scale": [100, 100, 100, 100]}, "2- or 3-element"),
        ({"anchor_point": ["x", 0]}, "finite number"),
    ],
)
def test_update_layer_rejects_invalid_composite_inputs_before_host_access(extra, match):
    app_factory = mock.Mock()
    kwargs = {"text": "Updated", "rotation": 30, **extra}
    with pytest.raises(ValueError, match=match):
        update_layer(1, 13, app_factory=app_factory, **kwargs)
    app_factory.assert_not_called()


def test_update_layer_resolves_missing_move_target_before_any_write():
    text_layer = layer(id=13)
    for method in ("set_source_text", "set_transform", "set_keyframes", "move_before"):
        setattr(text_layer, method, mock.Mock(return_value=text_layer))
    composition = item(layers=[text_layer], get_layer_by_id=mock.Mock(return_value=None))
    composition.get_layer_by_id.side_effect = lambda key: text_layer if key == 13 else None
    app_factory = mock.Mock(
        return_value=SimpleNamespace(project=SimpleNamespace(compositions=[composition]))
    )
    with pytest.raises(HostScriptError, match="999"):
        update_layer(
            1,
            13,
            text="Updated",
            position=[100, 200],
            property_name="opacity",
            keyframes=[{"time": 0, "value": 50}],
            move="before",
            relative_to=999,
            app_factory=app_factory,
        )
    text_layer.set_source_text.assert_not_called()
    text_layer.set_transform.assert_not_called()
    text_layer.set_keyframes.assert_not_called()
    text_layer.move_before.assert_not_called()


def test_update_layer_style_only_with_missing_move_target_performs_zero_writes():
    text_layer = layer(id=13)
    for method in ("set_source_text", "set_transform", "set_keyframes", "move_after"):
        setattr(text_layer, method, mock.Mock(return_value=text_layer))
    composition = item(layers=[text_layer])
    composition.get_layer_by_id = mock.Mock(
        side_effect=lambda key: text_layer if key == 13 else None
    )
    app_factory = mock.Mock(
        return_value=SimpleNamespace(project=SimpleNamespace(compositions=[composition]))
    )
    with pytest.raises(HostScriptError, match="Missing"):
        update_layer(
            1,
            13,
            text_properties={"fontSize": 42},
            move="after",
            relative_to="Missing",
            app_factory=app_factory,
        )
    text_layer.set_source_text.assert_not_called()
    text_layer.set_transform.assert_not_called()
    text_layer.set_keyframes.assert_not_called()
    text_layer.move_after.assert_not_called()


def test_update_layer_composite_edit_with_valid_move_before_runs_in_order():
    call_order = []
    text_layer = layer(id=10, name="Title")
    target_layer = layer(id=11, name="Anchor")
    text_layer.set_source_text = mock.Mock(side_effect=lambda *a, **kw: call_order.append("text"))
    text_layer.set_transform = mock.Mock(
        side_effect=lambda *a, **kw: (call_order.append("transform"), text_layer)[1]
    )
    text_layer.set_keyframes = mock.Mock(
        side_effect=lambda *a, **kw: (call_order.append("keyframes"), text_layer)[1]
    )
    text_layer.move_before = mock.Mock(
        side_effect=lambda target: (call_order.append(("move_before", target.id)), text_layer)[1]
    )
    composition = item(layers=[text_layer, target_layer])
    composition.get_layer_by_id = mock.Mock(
        side_effect=lambda key: {10: text_layer, 11: target_layer}.get(key)
    )
    app_factory = mock.Mock(
        return_value=SimpleNamespace(project=SimpleNamespace(compositions=[composition]))
    )
    result = update_layer(
        1,
        10,
        text="Updated",
        position=[100, 200],
        property_name="opacity",
        keyframes=[{"time": 0, "value": 50}],
        move="before",
        relative_to=11,
        app_factory=app_factory,
    )
    assert result["updated"] is True
    assert call_order == ["text", "transform", "keyframes", ("move_before", 11)]


@pytest.mark.parametrize(
    ("property_name", "keyframes", "match"),
    [
        ("opacity", [{}], r"keyframes\[0\]\.time is required"),
        ("opacity", [{"time": 0, "value": 10}, {}], r"keyframes\[1\]\.time is required"),
        ("opacity", [{"time": True, "value": 10}], "finite number"),
        ("opacity", [{"time": "0", "value": 10}], "finite number"),
        ("opacity", [{"time": float("nan"), "value": 10}], "finite number"),
        (
            "opacity",
            [{"time": 0, "value": 10, "interpolation": "bogus"}],
            "LINEAR, BEZIER, or HOLD",
        ),
        (
            "opacity",
            [{"time": 0, "value": 10, "outInterpolation": "step"}],
            "LINEAR, BEZIER, or HOLD",
        ),
        ("opacity", [{"time": 0, "value": 10, "in_interpolation": 123}], "LINEAR, BEZIER, or HOLD"),
        (
            "opacity",
            [{"time": 0, "value": 10, "inInterpolation": "bogus", "in_interpolation": "HOLD"}],
            "LINEAR, BEZIER, or HOLD",
        ),
        (
            "opacity",
            [{"time": 0, "value": 10, "inInterpolation": None, "in_interpolation": "bogus"}],
            "LINEAR, BEZIER, or HOLD",
        ),
        ("opacity", [{"time": 0, "inEase": {"influence": 0}}], "0.1 and 100"),
        ("opacity", [{"time": 0, "inEase": {"influence": -5}}], "0.1 and 100"),
        ("opacity", [{"time": 0, "out_ease": {"influence": 101}}], "0.1 and 100"),
        ("opacity", [{"time": 0, "inEase": {"influence": 50, "speed": "fast"}}], "finite number"),
        ("opacity", [{"time": 0, "inEase": {"influence": 50, "speed": None}}], "finite number"),
        ("opacity", [{"time": 0, "inEase": {}}], "influence is required"),
        ("opacity", [{"time": 0, "inEase": "bad"}], "ease object"),
        ("opacity", [{"time": 0, "inEase": []}], "dimensions"),
        (
            "opacity",
            [{"time": 0, "inEase": [{"influence": 50}, {"influence": 50}]}],
            "dimensions",
        ),
        ("opacity", [{"time": 0, "value": [10, 20]}], "finite number"),
        ("opacity", [{"time": 0, "value": None}], "finite number"),
        ("position", [{"time": 0, "value": 50}], "2- or 3-element"),
        ("position", [{"time": 0, "value": [10]}], "2- or 3-element"),
        (
            "scale",
            [
                {
                    "time": 0,
                    "inEase": [{"influence": 50}, {"influence": 50}],
                    "outEase": [{"influence": 50}, {"influence": 50}, {"influence": 50}],
                }
            ],
            "Conflicting ease array dimensions",
        ),
        (
            "ADBE Scale",
            [
                {"time": 0, "in_ease": [{"influence": 50}, {"influence": 50}]},
                {
                    "time": 1,
                    "outEase": None,
                    "out_ease": [{"influence": 50}, {"influence": 50}, {"influence": 50}],
                },
            ],
            "Conflicting ease array dimensions",
        ),
        (
            "ADBE Custom",
            [
                {"time": 0, "inEase": [{"influence": 50}]},
                {"time": 1, "outEase": [{"influence": 50}, {"influence": 50}]},
            ],
            "Conflicting ease array dimensions",
        ),
    ],
)
def test_update_layer_rejects_invalid_keyframe_entries_before_host_access(
    property_name, keyframes, match
):
    app_factory = mock.Mock()
    with pytest.raises(ValueError, match=match):
        update_layer(
            1,
            13,
            text="NEW",
            rotation=12,
            property_name=property_name,
            keyframes=keyframes,
            app_factory=app_factory,
        )
    app_factory.assert_not_called()


@pytest.mark.parametrize(
    ("property_name", "keyframes"),
    [
        ("opacity", [{"time": 0, "value": 50, "interpolation": "hold"}]),
        ("opacity", [{"time": 0, "value": 50, "inInterpolation": "Bezier"}]),
        ("opacity", [{"time": 0, "inInterpolation": None, "in_interpolation": "HOLD"}]),
        ("opacity", [{"time": 0, "inInterpolation": "HOLD", "in_interpolation": "bogus"}]),
        ("opacity", [{"time": 0, "value": 50, "index": 1}, {"time": 0, "value": 60}]),
        ("opacity", []),
        ("opacity", [{"time": 0}]),
        ("ADBE Rotate X", [{"time": 0, "value": 45, "inEase": {"influence": 60}}]),
        (
            "scale",
            [
                {
                    "time": 0,
                    "value": (100, 100, 100),
                    "inEase": [
                        {"speed": 0, "influence": 33},
                        {"influence": 50},
                        {"speed": 1, "influence": 70},
                    ],
                }
            ],
        ),
        (
            "scale",
            [
                {
                    "time": 0,
                    "inEase": [{"influence": 40}, {"influence": 50}],
                    "outEase": [{"influence": 60}, {"influence": 70}],
                },
                {"time": 1, "in_ease": [{"influence": 45}, {"influence": 55}]},
            ],
        ),
        (
            "scale",
            [
                {
                    "time": 0,
                    "inEase": [{"influence": 40}, {"influence": 50}, {"influence": 60}],
                },
                {
                    "time": 1,
                    "outEase": [{"influence": 45}, {"influence": 55}, {"influence": 65}],
                },
            ],
        ),
        (
            "scale",
            [
                {"time": 0, "inEase": {"influence": 50}},
                {"time": 1, "outEase": [{"influence": 40}, {"influence": 60}]},
            ],
        ),
        (
            "scale",
            [
                {"time": 0, "inEase": [{"influence": 40}, {"influence": 60}]},
                {"time": 1, "outEase": {"influence": 50}},
            ],
        ),
        (
            "ADBE Scale",
            [
                {
                    "time": 0,
                    "inEase": [{"influence": 40}, {"influence": 50}],
                    "in_ease": [{"influence": 1}, {"influence": 2}, {"influence": 3}],
                },
                {
                    "time": 1,
                    "outEase": {"influence": 50},
                    "out_ease": [{"influence": 1}, {"influence": 2}, {"influence": 3}],
                },
            ],
        ),
    ],
)
def test_update_layer_preserves_legacy_valid_keyframe_shapes(property_name, keyframes):
    text_layer = layer(id=13)
    text_layer.set_keyframes = mock.Mock(return_value=text_layer)
    composition = item(layers=[text_layer], get_layer_by_id=mock.Mock(return_value=text_layer))
    app = SimpleNamespace(
        project=SimpleNamespace(compositions=[composition]),
        require_method=mock.Mock(),
    )
    result = update_layer(
        1,
        13,
        property_name=property_name,
        keyframes=keyframes,
        app_factory=lambda: app,
    )
    assert result["updated"] is True
    text_layer.set_keyframes.assert_called_once_with(property_name, keyframes)


@pytest.mark.parametrize("bad_selector", [True, False, [43], {"id": 43}, 1.5])
@pytest.mark.parametrize("target", ["composition", "layer", "relative_to"])
def test_update_layer_rejects_invalid_selector_types_before_host_access(bad_selector, target):
    app_factory = mock.Mock()
    kwargs = {
        "composition": 1,
        "layer": 13,
        "text": "NEW",
        "rotation": 12,
    }
    if target == "relative_to":
        kwargs["move"] = "before"
        kwargs["relative_to"] = bad_selector
    else:
        kwargs[target] = bad_selector
    with pytest.raises(ValueError, match=target):
        update_layer(app_factory=app_factory, **kwargs)
    app_factory.assert_not_called()


@pytest.mark.parametrize("selector", [13, "13", "Title", None])
def test_update_layer_allows_valid_layer_selector_types(selector):
    target_layer = layer(id=13, name="Title", selected=True)
    target_layer.set_transform = mock.Mock(return_value=target_layer)
    composition = item(
        layers=[target_layer],
        selected_layers=[target_layer],
        get_layer_by_id=mock.Mock(return_value=target_layer if selector in (13, "13") else None),
    )
    app_factory = mock.Mock(
        return_value=SimpleNamespace(project=SimpleNamespace(compositions=[composition]))
    )
    result = update_layer(1, selector, rotation=15, app_factory=app_factory)
    assert result["updated"] is True
    target_layer.set_transform.assert_called_once()


def test_render_queue_tools_cover_queue_control_items_and_output_modules(tmp_path):
    module = output_module()
    module.set_output_path = mock.Mock(return_value=module)
    queued = render_item()
    queued.set_render = mock.Mock(return_value=queued)
    queued.output_module = mock.Mock(return_value=module)
    composition = item(
        num_layers=0,
        work_area_start=0.0,
        work_area_duration=5.0,
        add_to_render_queue=mock.Mock(return_value=queued),
    )
    queue = SimpleNamespace(
        item_count=1,
        can_queue_in_ame=True,
        queue_notify=False,
        rendering=False,
        items=[queued],
        refresh=mock.Mock(),
        render_queue=mock.Mock(),
        get_item_by_index=mock.Mock(return_value=queued),
    )
    queue.refresh.return_value = queue
    queue.render_queue.return_value = queue
    project = SimpleNamespace(compositions=[composition])
    app_factory = mock.Mock(return_value=SimpleNamespace(project=project, render_queue=queue))

    assert inspect_render_queue(app_factory=app_factory)["item_count"] == 1
    output = tmp_path / "main.mov"
    assert queue_composition(1, output_path=str(output), app_factory=app_factory)["queued"] is True
    assert control_render_queue("render", app_factory=app_factory)["operation"] == "render"
    assert configure_render_queue_item(1, render=False, app_factory=app_factory)["updated"] is True
    configured = configure_output_module(1, output_path=str(output), app_factory=app_factory)
    assert configured["output_module"]["name"] == "Lossless"
    module.set_output_path.assert_called_once_with(str(output))


class FakeDom:
    def root(self, name):
        return DomObject(self, name, "Application")

    def get(self, receiver, member):
        assert receiver.reference == "app"
        return {"member": member, "child": DomObject(self, "project", "Project")}


def test_official_dom_round_trips_opaque_refs_and_raw_fallback():
    dom = FakeDom()
    raw = SimpleNamespace(eval_extend_script=mock.Mock(return_value={"ok": True}))
    app_factory = mock.Mock(return_value=SimpleNamespace(dom=dom, raw=raw))

    root = official_dom("root", app_factory=app_factory)
    assert root["result"] == {"$ref": "app", "$type": "Application"}
    result = official_dom(
        "get",
        receiver=root["result"],
        member="project",
        app_factory=app_factory,
    )
    assert result["result"]["child"] == {"$ref": "project", "$type": "Project"}

    assert evaluate_extend_script("1 + 1", app_factory=app_factory) == {"result": {"ok": True}}
    raw.eval_extend_script.assert_called_once_with("1 + 1", timeout_ms=None)


def _app_with(compositions, active_item=None):
    project = SimpleNamespace(
        items=list(compositions),
        compositions=list(compositions),
        footage_items=[],
        folders=[],
        selected_items=[],
    )
    return mock.Mock(
        return_value=SimpleNamespace(project=project, active_item=active_item, selected_items=[])
    )


def _resolvable_composition(**overrides):
    values = {
        "num_layers": 1,
        "work_area_start": 0.0,
        "work_area_duration": 5.0,
        "layers": [],
        "selected_layers": [],
        "get_layer_by_id": mock.Mock(return_value=None),
    }
    values.update(overrides)
    return item(**values)


def test_composition_resolution_falls_back_to_active_then_selected_then_first():
    active = _resolvable_composition(id=1, name="Active")
    second = _resolvable_composition(id=2, name="Second", selected=True)

    active_app = _app_with([second, active], active_item=active)
    result = inspect_composition(app_factory=active_app)
    assert result["composition"]["name"] == "Active"
    assert result["resolved_via"] == "active_item"

    selected_app = _app_with([second, active])
    result = inspect_composition(app_factory=selected_app)
    assert result["composition"]["name"] == "Second"
    assert result["resolved_via"] == "selected"

    first_app = _app_with([active, _resolvable_composition(id=2, name="Later")])
    result = inspect_composition(app_factory=first_app)
    assert result["composition"]["name"] == "Active"
    assert result["resolved_via"] == "first"


def test_composition_resolution_without_candidates_reports_a_host_error():
    app_factory = _app_with([])
    with pytest.raises(HostScriptError, match="no composition to resolve"):
        inspect_composition(app_factory=app_factory)


def test_layer_resolution_uses_the_single_selected_layer():
    selected = layer(
        id=10,
        name="Selected",
        selected=True,
        source_text=None,
        effects=[],
        masks=[],
    )
    other = layer(id=11, name="Other", selected=False)
    composition = _resolvable_composition(
        id=1, name="Main", layers=[other, selected], selected_layers=[selected]
    )
    app_factory = _app_with([composition], active_item=composition)

    result = inspect_layer(app_factory=app_factory)
    assert result["layer"]["name"] == "Selected"
    assert result["resolved_via"] == {"composition": "active_item", "layer": "selected"}


def test_layer_resolution_rejects_ambiguous_selection_and_empty_selection():
    first = layer(id=10, name="First", selected=True)
    second = layer(id=11, name="Second", selected=True)
    multiple = _resolvable_composition(
        id=1, name="Multiple", layers=[first, second], selected_layers=[first, second]
    )
    with pytest.raises(HostScriptError, match="2 selected layers"):
        inspect_layer(1, app_factory=_app_with([multiple], active_item=multiple))

    unselected = layer(id=12, name="Unselected", selected=False)
    none = _resolvable_composition(id=2, name="None", layers=[unselected], selected_layers=[])
    with pytest.raises(HostScriptError, match="no selected layer"):
        inspect_layer(2, app_factory=_app_with([none], active_item=none))


def test_mutation_and_render_tools_inherit_composition_resolution():
    solid = layer(id=11, name="Solid", layer_type="solid", is_text=False)
    composition = _resolvable_composition(
        id=1,
        name="Main",
        layers=[layer(id=10, name="Title", selected=True)],
        selected_layers=[layer(id=10, name="Title", selected=True)],
        add_solid_layer=mock.Mock(return_value=solid),
        add_to_render_queue=mock.Mock(return_value=render_item()),
    )
    app_factory = _app_with([composition], active_item=composition)

    created = create_layer(layer_type="solid", color=[1, 0, 0], app_factory=app_factory)
    assert created["resolved_via"] == "active_item"
    composition.add_solid_layer.assert_called_once()

    queued = queue_composition(app_factory=app_factory)
    assert queued["resolved_via"] == "active_item"
    composition.add_to_render_queue.assert_called_once()


@pytest.mark.parametrize(
    ("path", "dirty", "expected_path", "expected_dirty"),
    [
        (None, True, None, True),
        ("C:/proj/demo.aep", False, "C:/proj/demo.aep", False),
        ("", None, None, None),
    ],
)
def test_inspect_project_exposes_path_and_dirty_without_guessing(
    path, dirty, expected_path, expected_dirty
):
    project = SimpleNamespace(name="demo.aep", path=path, dirty=dirty, item_count=3)
    app = SimpleNamespace(version="25.6.4", project=project, active_item=None, selected_items=[])
    result = inspect_project(app_factory=lambda: app)
    assert result["project_name"] == "demo.aep"
    assert result["path"] == expected_path
    assert result["dirty"] is expected_dirty
    assert result["item_count"] == 3


@pytest.mark.parametrize(
    ("saved_name", "returned_name", "dirty", "save_verified", "expected_saved", "expected_status"),
    [
        ("out.aep", "out.aep", False, True, True, "verified"),
        ("old.aep", "old.aep", True, False, False, "failed"),
        ("out.aep", None, None, None, False, "unknown"),
    ],
)
def test_save_project_reports_fresh_save_verification_states(
    tmp_path,
    saved_name,
    returned_name,
    dirty,
    save_verified,
    expected_saved,
    expected_status,
):
    requested = str(tmp_path / "out.aep")
    expected_path = str(tmp_path / returned_name) if returned_name is not None else None
    saved_payload = SimpleNamespace(
        name=saved_name, path=expected_path, dirty=dirty, save_verified=save_verified
    )
    project = SimpleNamespace(name="old.aep", save=mock.Mock(return_value=saved_payload))
    app = SimpleNamespace(project=project)
    result = save_project(requested, app_factory=lambda: app)
    assert result["saved"] is expected_saved
    assert result["save_verified"] is save_verified
    assert result["save_status"] == expected_status
    assert result["path"] == expected_path
    assert result["dirty"] is dirty
    project.save.assert_called_once_with(requested)


def test_save_project_posix_path_semantics(monkeypatch):
    from pathlib import PurePosixPath

    from dcc_mcp_aftereffects import operations

    class _FakePosixPath(PurePosixPath):
        def expanduser(self):
            return self

    monkeypatch.setattr(operations, "Path", _FakePosixPath)
    requested = "/tmp/proj/out.aep"
    saved = SimpleNamespace(name="out.aep", path=requested, dirty=False, save_verified=True)
    project = SimpleNamespace(name="old.aep", save=mock.Mock(return_value=saved))
    app = SimpleNamespace(project=project)

    result = save_project(requested, app_factory=lambda: app)
    assert result["saved"] is True
    assert result["path"] == requested
    project.save.assert_called_once_with(requested)

    with pytest.raises(ValueError, match="Expected an absolute path"):
        save_project("C:/proj/out.aep", app_factory=lambda: app)
    project.save.assert_called_once_with(requested)


class _RealSdkBroker:
    def __init__(self, methods, handler):
        self._methods = methods
        self._handler = handler
        self.calls = []

    def capabilities(self):
        return [
            {
                "capabilities": {
                    "host": "after-effects",
                    "namespaces": list(self._methods),
                    "methods": self._methods,
                }
            }
        ]

    def call(self, host, namespace, method, *, args, **kwargs):
        assert host == "after-effects"
        self.calls.append((namespace, method, args))
        return self._handler(namespace, method, args)


@pytest.mark.parametrize(
    (
        "case",
        "expected_name",
        "expected_path_kind",
        "expected_dirty",
        "expected_verified",
        "expected_status",
    ),
    [
        ("null", None, None, None, None, "unknown"),
        ("empty", None, None, None, None, "unknown"),
        ("path_only", "out.aep", "target", None, None, "unknown"),
        ("verified", "out.aep", "target", False, True, "verified"),
        ("failed", "old.aep", "old", True, False, "failed"),
    ],
)
def test_save_project_real_sdk_handles_stale_fallback_and_verification(
    tmp_path,
    monkeypatch,
    case,
    expected_name,
    expected_path_kind,
    expected_dirty,
    expected_verified,
    expected_status,
):
    from adobe.after_effects import AfterEffects

    old_path = str(tmp_path / "old.aep")
    target = str(tmp_path / "out.aep")
    initial_project = {"name": "old.aep", "path": old_path, "dirty": True, "itemCount": 2}
    responses = {
        "null": None,
        "empty": {},
        "path_only": {"name": "out.aep", "path": target},
        "verified": {"name": "out.aep", "path": target, "dirty": False, "saveVerified": True},
        "failed": {"name": "old.aep", "path": old_path, "dirty": True, "saveVerified": False},
    }

    def handle(namespace, method, args):
        if (namespace, method) == ("project", "getActive"):
            return dict(initial_project)
        if (namespace, method) == ("project", "save"):
            assert list(args) == [target]
            return responses[case]
        raise AssertionError(f"unexpected RPC {namespace}.{method}")

    broker = _RealSdkBroker({"project": ["getActive", "save"]}, handle)
    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: broker)
    result = save_project(target, app_factory=AfterEffects)

    expected_path = {"target": target, "old": old_path, None: None}[expected_path_kind]
    assert result["name"] == expected_name
    assert result["path"] == expected_path
    assert result["dirty"] is expected_dirty
    assert result["saved"] is (expected_verified is True)
    assert result["save_verified"] is expected_verified
    assert result["save_status"] == expected_status
    assert [(ns, m) for ns, m, _ in broker.calls] == [("project", "getActive"), ("project", "save")]


@pytest.mark.parametrize(
    ("exc_factory", "expected_code"),
    [
        (lambda: HostScriptError("app.project became unavailable after save"), -32004),
        (
            lambda: __import__("adobe.core.errors", fromlist=["TimeoutError"]).TimeoutError(
                "RPC timed out"
            ),
            -32007,
        ),
    ],
)
def test_save_project_post_dispatch_error_returns_unknown_without_retry(
    tmp_path, monkeypatch, exc_factory, expected_code
):
    from adobe.after_effects import AfterEffects

    old_path = str(tmp_path / "old.aep")
    target = str(tmp_path / "out.aep")

    def handle(namespace, method, args):
        if (namespace, method) == ("project", "getActive"):
            return {"name": "old.aep", "path": old_path, "dirty": True, "itemCount": 1}
        if (namespace, method) == ("project", "save"):
            raise exc_factory()
        raise AssertionError(f"unexpected RPC {namespace}.{method}")

    broker = _RealSdkBroker({"project": ["getActive", "save"]}, handle)
    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: broker)
    result = save_project(target, app_factory=AfterEffects)

    assert [(ns, m) for ns, m, _ in broker.calls] == [("project", "getActive"), ("project", "save")]
    assert result["saved"] is False
    assert result["save_verified"] is None
    assert result["save_status"] == "unknown"
    assert result["name"] is None
    assert result["path"] is None
    assert result["dirty"] is None
    assert result["requested_path"] == target
    assert result["save_error_code"] == expected_code
    assert result["adobepy"]["retryable"] is False


def test_save_project_preflight_no_active_project_fails_without_save_call(tmp_path, monkeypatch):
    from adobe.after_effects import AfterEffects

    target = str(tmp_path / "out.aep")

    def handle(namespace, method, args):
        if (namespace, method) == ("project", "getActive"):
            return None
        raise AssertionError(f"unexpected RPC {namespace}.{method}")

    broker = _RealSdkBroker({"project": ["getActive", "save"]}, handle)
    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: broker)
    with pytest.raises(HostScriptError, match="no active project"):
        save_project(target, app_factory=AfterEffects)
    assert [(ns, m) for ns, m, _ in broker.calls] == [("project", "getActive")]


def _raw_http_response(body: bytes, *, content_length: Optional[int] = None):
    import http.client
    import io

    headers = ["HTTP/1.1 200 OK", "Content-Type: application/json"]
    if content_length is not None:
        headers.append(f"Content-Length: {content_length}")
    raw = ("\r\n".join(headers) + "\r\n\r\n").encode("ascii") + body

    class _FakeSocket:
        def makefile(self, _mode):
            return io.BytesIO(raw)

    resp = http.client.HTTPResponse(_FakeSocket())
    resp.begin()
    return resp


def _install_real_http_broker(monkeypatch, handler):
    import json
    import urllib.request

    calls = []

    def fake_urlopen(request, timeout=None):
        if request.full_url.endswith("/v1/capabilities"):
            caps = [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": ["project"],
                        "methods": {"project": ["getActive", "save"]},
                    }
                }
            ]
            body = json.dumps(caps).encode("utf-8")
            return _raw_http_response(body, content_length=len(body))
        payload = json.loads(request.data.decode("utf-8"))
        calls.append((payload["namespace"], payload["method"], payload["args"]))
        return handler(payload["namespace"], payload["method"], payload["args"])

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return calls


@pytest.mark.parametrize("mode", ["full", "incomplete_read", "utf8_truncated", "invalid_json"])
def test_save_project_real_http_response_truncation_cases(tmp_path, monkeypatch, mode):
    import json

    from adobe.after_effects import AfterEffects

    old_path = str(tmp_path / "项目旧.aep")
    target = str(tmp_path / "项目.aep")
    full_body = json.dumps(
        {
            "result": {
                "name": "项目.aep",
                "path": target,
                "dirty": False,
                "saveVerified": True,
            }
        },
        ensure_ascii=False,
    ).encode("utf-8")
    # Cut directly inside the first 3-byte UTF-8 sequence of "项".
    prefix = b'{"result": {"name": "'
    utf8_cut = len(prefix) + 2

    def handle(namespace, method, args):
        if (namespace, method) == ("project", "getActive"):
            body = json.dumps(
                {"result": {"name": "项目旧.aep", "path": old_path, "dirty": True}},
                ensure_ascii=False,
            ).encode("utf-8")
            return _raw_http_response(body, content_length=len(body))
        if (namespace, method) == ("project", "save"):
            if mode == "full":
                return _raw_http_response(full_body, content_length=len(full_body))
            if mode == "incomplete_read":
                return _raw_http_response(full_body[:10], content_length=len(full_body))
            if mode == "utf8_truncated":
                return _raw_http_response(full_body[:utf8_cut], content_length=None)
            return _raw_http_response(b'{"result": {', content_length=12)
        raise AssertionError(f"unexpected RPC {namespace}.{method}")

    calls = _install_real_http_broker(monkeypatch, handle)
    result = save_project(target, app_factory=AfterEffects)

    assert [(ns, m) for ns, m, _ in calls] == [("project", "getActive"), ("project", "save")]
    if mode == "full":
        assert result["saved"] is True
        assert result["save_verified"] is True
        assert result["save_status"] == "verified"
        assert result["path"] == target
        return

    assert result["saved"] is False
    assert result["save_verified"] is None
    assert result["save_status"] == "unknown"
    assert result["name"] is None
    assert result["path"] is None
    assert result["dirty"] is None
    assert result["requested_path"] == target
    assert result["adobepy"]["retryable"] is False
    assert result["save_error"]
    if mode == "incomplete_read":
        assert result["save_error_type"] == "IncompleteRead"
    elif mode == "utf8_truncated":
        assert result["save_error_type"] == "UnicodeDecodeError"
    else:
        assert result["save_error_type"] == "BrokerConnectionError"


def test_save_project_in_place_incomplete_read_returns_unknown(tmp_path, monkeypatch):
    import json

    from adobe.after_effects import AfterEffects

    old_path = str(tmp_path / "old.aep")
    full_body = json.dumps(
        {"result": {"name": "old.aep", "path": old_path, "dirty": False, "saveVerified": True}}
    ).encode("utf-8")

    def handle(namespace, method, args):
        if (namespace, method) == ("project", "getActive"):
            body = json.dumps(
                {"result": {"name": "old.aep", "path": old_path, "dirty": True}}
            ).encode("utf-8")
            return _raw_http_response(body, content_length=len(body))
        if (namespace, method) == ("project", "save"):
            return _raw_http_response(full_body[:10], content_length=len(full_body))
        raise AssertionError(f"unexpected RPC {namespace}.{method}")

    calls = _install_real_http_broker(monkeypatch, handle)
    result = save_project(None, app_factory=AfterEffects)

    assert [(ns, m) for ns, m, _ in calls] == [("project", "getActive"), ("project", "save")]
    assert result["saved"] is False
    assert result["save_verified"] is None
    assert result["save_status"] == "unknown"
    assert result["requested_path"] is None
    assert result["name"] is None
    assert result["path"] is None
    assert result["dirty"] is None
    assert result["save_error_type"] == "IncompleteRead"
    assert result["adobepy"]["retryable"] is False


@pytest.mark.parametrize("mode", ["incomplete_read", "utf8_truncated"])
def test_save_project_preflight_http_truncation_fails_with_zero_save(tmp_path, monkeypatch, mode):
    import http.client
    import json

    from adobe.after_effects import AfterEffects

    target = str(tmp_path / "项目.aep")
    active_body = json.dumps(
        {"result": {"name": "项目旧.aep", "path": str(tmp_path / "项目旧.aep"), "dirty": True}},
        ensure_ascii=False,
    ).encode("utf-8")
    prefix = b'{"result": {"name": "'

    def handle(namespace, method, args):
        if (namespace, method) == ("project", "getActive"):
            if mode == "incomplete_read":
                return _raw_http_response(active_body[:10], content_length=len(active_body))
            return _raw_http_response(active_body[: len(prefix) + 2], content_length=None)
        raise AssertionError(f"unexpected RPC {namespace}.{method}")

    calls = _install_real_http_broker(monkeypatch, handle)
    expected_exc = http.client.IncompleteRead if mode == "incomplete_read" else UnicodeDecodeError
    with pytest.raises(expected_exc):
        save_project(target, app_factory=AfterEffects)
    assert [(ns, m) for ns, m, _ in calls] == [("project", "getActive")]


def test_save_project_non_mapping_proxy_payload_is_conservative_unknown(tmp_path, monkeypatch):
    from adobe.after_effects import AfterEffects

    old_path = str(tmp_path / "old.aep")
    target = str(tmp_path / "out.aep")

    def handle(namespace, method, args):
        if (namespace, method) == ("project", "getActive"):
            return {"name": "old.aep", "path": old_path, "dirty": True}
        if (namespace, method) == ("project", "save"):
            return True
        raise AssertionError(f"unexpected RPC {namespace}.{method}")

    broker = _RealSdkBroker({"project": ["getActive", "save"]}, handle)
    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: broker)
    result = save_project(target, app_factory=AfterEffects)

    assert result["saved"] is False
    assert result["save_verified"] is None
    assert result["save_status"] == "unknown"
    assert result["name"] is None
    assert result["path"] is None
    assert result["dirty"] is None


@pytest.mark.parametrize(
    ("kind", "target_method"),
    [
        ("all", "getItems"),
        ("composition", "getCompositions"),
        ("footage", "getFootageItems"),
        ("folder", "getFolders"),
        ("selected", "getSelectedItems"),
    ],
)
def test_list_project_items_calls_only_selected_collection_rpc(monkeypatch, kind, target_method):
    from adobe.after_effects import AfterEffects
    from adobe.core.errors import CapabilityError

    all_methods = [
        "getActive",
        "getItems",
        "getCompositions",
        "getFootageItems",
        "getFolders",
        "getSelectedItems",
    ]
    entry = {
        "id": 7,
        "index": 1,
        "name": f"{kind}-item",
        "typeName": "FootageItem" if kind == "footage" else "CompItem",
        "itemType": "footage" if kind == "footage" else "composition",
        "filePath": "C:/media/clip.mov" if kind == "footage" else "",
        "missingFootage": False if kind == "footage" else None,
    }

    def handle(namespace, method, args):
        if (namespace, method) == ("project", "getActive"):
            return {"name": "demo.aep", "itemCount": 1}
        if (namespace, method) == ("project", target_method):
            return [entry]
        raise AssertionError(f"unexpected RPC {namespace}.{method}")

    only_target = _RealSdkBroker({"project": ["getActive", target_method]}, handle)
    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: only_target)
    result = list_project_items(kind, app_factory=AfterEffects)
    assert [(ns, m) for ns, m, _ in only_target.calls] == [
        ("project", "getActive"),
        ("project", target_method),
    ]
    assert result["count"] == 1
    assert result["items"][0]["name"] == f"{kind}-item"
    if kind == "footage":
        assert result["items"][0]["file_path"] == "C:/media/clip.mov"
        assert result["items"][0]["missing_footage"] is False

    missing_target = [m for m in all_methods if m != target_method]
    without_target = _RealSdkBroker({"project": missing_target}, handle)
    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: without_target)
    with pytest.raises(CapabilityError, match=target_method):
        list_project_items(kind, app_factory=AfterEffects)
    assert without_target.calls == []


def test_list_project_items_item_id_and_name_precedence_preserved(monkeypatch):
    from adobe.after_effects import AfterEffects

    def handle(namespace, method, args):
        if (namespace, method) == ("project", "getActive"):
            return {"name": "demo.aep", "itemCount": 2}
        if (namespace, method) == ("item", "getById"):
            assert list(args) == [42]
            return {
                "id": 42,
                "index": 1,
                "name": "by-id",
                "itemType": "footage",
                "missingFootage": True,
            }
        if (namespace, method) == ("item", "getByName"):
            assert list(args) == ["by-name"]
            return [{"id": 9, "index": 2, "name": "by-name", "itemType": "folder"}]
        raise AssertionError(f"unexpected RPC {namespace}.{method}")

    broker = _RealSdkBroker(
        {"project": ["getActive"], "item": ["getById", "getByName"]},
        handle,
    )
    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: broker)
    by_id = list_project_items("footage", item_id=42, name="by-name", app_factory=AfterEffects)
    assert by_id["items"][0]["id"] == 42
    assert by_id["items"][0]["missing_footage"] is True
    assert [(ns, m) for ns, m, _ in broker.calls] == [("project", "getActive"), ("item", "getById")]

    broker.calls.clear()
    by_name = list_project_items("footage", name="by-name", app_factory=AfterEffects)
    assert by_name["items"][0]["id"] == 9
    assert [(ns, m) for ns, m, _ in broker.calls] == [
        ("project", "getActive"),
        ("item", "getByName"),
    ]


def test_list_project_items_exposes_native_file_path_and_missing_footage():
    linked = item(
        id=2,
        name="clip.mov",
        item_type="footage",
        file_path="C:/nonexistent/linked.mov",
        missing_footage=False,
    )
    missing = item(
        id=3,
        name="lost.mov",
        item_type="footage",
        file_path="C:/nonexistent/lost.mov",
        missing_footage=True,
    )
    unknown = item(
        id=4,
        name="folder",
        item_type="folder",
        file_path="",
        missing_footage=None,
    )
    project = SimpleNamespace(
        items=[linked, missing, unknown],
        compositions=[],
        footage_items=[linked, missing],
        folders=[unknown],
        selected_items=[],
    )
    app = SimpleNamespace(project=project)
    result = list_project_items(app_factory=lambda: app)
    assert result["count"] == 3
    by_id = {entry["id"]: entry for entry in result["items"]}
    assert by_id[2]["file_path"] == "C:/nonexistent/linked.mov"
    assert by_id[2]["missing_footage"] is False
    assert by_id[3]["file_path"] == "C:/nonexistent/lost.mov"
    assert by_id[3]["missing_footage"] is True
    assert by_id[4]["file_path"] is None
    assert by_id[4]["missing_footage"] is None


def test_project_operations_check_capabilities_via_real_sdk(tmp_path, monkeypatch):
    from adobe.after_effects import AfterEffects
    from adobe.core.errors import CapabilityError

    class OldBroker:
        def __init__(self, methods):
            self._methods = methods
            self.calls = []

        def capabilities(self):
            return [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": list(self._methods),
                        "methods": self._methods,
                    }
                }
            ]

        def call(self, host, namespace, method, *, args, **kwargs):
            self.calls.append((namespace, method, args))
            raise AssertionError(f"unexpected RPC {namespace}.{method}")

    old_save = OldBroker({"project": ["getActive"]})
    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: old_save)
    with pytest.raises(CapabilityError, match="save"):
        save_project(str(tmp_path / "out.aep"), app_factory=AfterEffects)
    assert old_save.calls == []

    old_items = OldBroker({"project": ["getActive"]})
    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: old_items)
    with pytest.raises(CapabilityError, match="getItems"):
        list_project_items(app_factory=AfterEffects)
    assert old_items.calls == []

    old_inspect = OldBroker({"app": ["getVersion"], "project": ["getActive"]})
    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: old_inspect)
    with pytest.raises(CapabilityError, match="getActiveItem"):
        inspect_project(app_factory=AfterEffects)
    assert old_inspect.calls == []
