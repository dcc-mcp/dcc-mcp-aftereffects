"""Exercise structure operations through the published SDK without a running host."""

from typing import Optional
from unittest.mock import Mock

import pytest
from adobe.after_effects import AfterEffects
from adobe.core.errors import CapabilityError, HostScriptError
from adobe.core.errors import TimeoutError as AdobeTimeoutError
from test_runtime import capability_payload

from dcc_mcp_aftereffects.operations import (
    create_structure_layer,
    duplicate_layer,
    remove_layer,
    update_layer_structure,
)

COMP = {"id": 7, "index": 1, "name": "42", "frameRate": 24.0}
LAYER = {
    "id": 31,
    "compId": 7,
    "index": 2,
    "name": "3",
    "layerType": "shapelayer",
    "startTime": 0.0,
    "inPoint": 0.0,
    "outPoint": 5.0,
    "enabled": True,
    "locked": False,
}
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


def _all_layer_writes(app):
    return [
        (call.args[2], call.kwargs["args"])
        for call in app.client.call.call_args_list
        if call.args[2] in ("updateLayer", "duplicate", "remove")
    ]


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


def _install_http_broker(monkeypatch, methods, handler):
    import json
    import urllib.request

    calls = []

    def fake_urlopen(request, timeout=None):
        if request.full_url.endswith("/v1/capabilities"):
            caps = [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": ["project", "layer"],
                        "methods": {"project": ["getActive", "getCompositions"], "layer": methods},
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


def test_update_layer_timing_and_switches_read_back(tmp_path):
    project_path = str(tmp_path / "shot.aep")
    updated = {
        **LAYER,
        "startTime": 1.0,
        "inPoint": 1.5,
        "outPoint": 4.0 + 0.01,  # within 0.5 / 24 + 1e-4 ~= 0.0209s tolerance
        "enabled": False,
        "locked": True,
    }
    client = Mock(target="default")
    client.capabilities.return_value = capability_payload(methods={"layer": ["updateLayer"]})
    client.call.side_effect = [
        {"name": "shot.aep", "path": project_path},
        [COMP],
        LAYER,
        updated,
        updated,
    ]
    app = AfterEffects(client=client)

    result = update_layer_structure(
        7,
        31,
        start_time=1.0,
        in_point=1.5,
        out_point=4.0,
        enabled=False,
        locked=True,
        expected_project_path=project_path,
        app_factory=lambda: app,
    )
    assert result["updated"] is True
    assert _all_layer_writes(app) == [
        (
            "updateLayer",
            (
                7,
                31,
                {
                    "enabled": False,
                    "locked": True,
                    "inPoint": 1.5,
                    "outPoint": 4.0,
                    "startTime": 1.0,
                },
            ),
        )
    ]
    assert result["layer"]["enabled"] is False
    assert result["layer"]["locked"] is True


@pytest.mark.parametrize(
    "options",
    [
        {"in_point": True},
        {"out_point": None},
        {"start_time": float("nan")},
        {"in_point": float("inf")},
        {"out_point": 10801},
        {"in_point": -10801},
        {"in_point": 3.0, "out_point": 3.0},
        {"in_point": 4.0, "out_point": 2.0},
        {"enabled": 1},
        {"locked": "true"},
        {"expected_project_path": ""},
        {"expected_project_path": "relative.aep"},
    ],
)
def test_update_layer_invalid_timing_switches_or_project_path_never_call_host(options):
    factory = Mock()
    with pytest.raises(ValueError):
        update_layer_structure(7, 31, **options, app_factory=factory)
    factory.assert_not_called()


def test_update_layer_projected_timing_and_missing_host_timing_preflight(tmp_path):
    project_path = str(tmp_path / "shot.aep")
    # Moving in_point to 5.0 with existing out_point 5.0 must fail preflight.
    client = Mock(target="default")
    client.capabilities.return_value = capability_payload(methods={"layer": ["updateLayer"]})
    client.call.side_effect = [{"name": "shot.aep", "path": project_path}, [COMP], LAYER]
    app = AfterEffects(client=client)
    with pytest.raises(ValueError, match="in_point must be less than out_point"):
        update_layer_structure(
            7, 31, in_point=5.0, expected_project_path=project_path, app_factory=lambda: app
        )
    assert not _all_layer_writes(app)

    # Non-finite host timing prevents safe preflight projection.
    client_bad = Mock(target="default")
    client_bad.capabilities.return_value = capability_payload(methods={"layer": ["updateLayer"]})
    client_bad.call.side_effect = [
        {"name": "shot.aep", "path": project_path},
        [COMP],
        {**LAYER, "outPoint": None},
    ]
    app_bad_host = AfterEffects(client=client_bad)
    with pytest.raises(HostScriptError, match="not a finite number"):
        update_layer_structure(
            7,
            31,
            start_time=1.0,
            expected_project_path=project_path,
            app_factory=lambda: app_bad_host,
        )
    assert not _all_layer_writes(app_bad_host)


@pytest.mark.parametrize(
    "locked_state", [True, None, "missing", "false", "False", 0, 0.0, 1, "true"]
)
def test_update_layer_locked_or_unknown_refuses_other_changes_unless_unlocked_together(
    tmp_path, locked_state
):
    project_path = str(tmp_path / "shot.aep")
    layer_payload = dict(LAYER)
    if locked_state == "missing":
        layer_payload.pop("locked")
    else:
        layer_payload["locked"] = locked_state
    client = Mock(target="default")
    client.capabilities.return_value = capability_payload(methods={"layer": ["updateLayer"]})
    client.call.side_effect = [{"name": "shot.aep", "path": project_path}, [COMP], layer_payload]
    app = AfterEffects(client=client)
    with pytest.raises(HostScriptError, match="lock"):
        update_layer_structure(
            7, 31, enabled=False, expected_project_path=project_path, app_factory=lambda: app
        )
    assert not _all_layer_writes(app)

    after = {**layer_payload, "locked": False, "enabled": False}
    client_unlock = Mock(target="default")
    client_unlock.capabilities.return_value = capability_payload(methods={"layer": ["updateLayer"]})
    client_unlock.call.side_effect = [
        {"name": "shot.aep", "path": project_path},
        [COMP],
        layer_payload,
        after,
        after,
    ]
    app_unlock = AfterEffects(client=client_unlock)
    result = update_layer_structure(
        7,
        31,
        locked=False,
        enabled=False,
        expected_project_path=project_path,
        app_factory=lambda: app_unlock,
    )
    assert result["updated"] is True
    assert _all_layer_writes(app_unlock) == [
        ("updateLayer", (7, 31, {"enabled": False, "locked": False}))
    ]


@pytest.mark.parametrize(
    "after_overrides",
    [
        {"enabled": True},
        {"locked": False},
        {"inPoint": 2.0},
        {"outPoint": 1.0, "inPoint": 1.5},
        {"outPoint": None},
    ],
)
def test_update_layer_new_field_readback_mismatch_fails(tmp_path, after_overrides):
    project_path = str(tmp_path / "shot.aep")
    after = {**LAYER, **after_overrides}
    client = Mock(target="default")
    client.capabilities.return_value = capability_payload(methods={"layer": ["updateLayer"]})
    client.call.side_effect = [
        {"name": "shot.aep", "path": project_path},
        [COMP],
        LAYER,
        after,
        after,
    ]
    app = AfterEffects(client=client)
    with pytest.raises(HostScriptError, match="readback mismatch") as caught:
        update_layer_structure(
            7,
            31,
            in_point=1.0,
            out_point=4.0,
            enabled=False,
            locked=True,
            expected_project_path=project_path,
            app_factory=lambda: app,
        )
    assert caught.value.data["write_dispatched"] is True
    assert len(_all_layer_writes(app)) == 1


def test_expected_project_path_checks_saved_matching_and_posix_semantics(tmp_path, monkeypatch):
    from pathlib import PurePosixPath

    from dcc_mcp_aftereffects import operations

    expected = str(tmp_path / "shot.aep")
    other = str(tmp_path / "other.aep")

    # Unsaved project rejected before any write.
    client_unsaved = Mock(target="default")
    client_unsaved.capabilities.return_value = capability_payload(
        methods={"layer": ["updateLayer"]}
    )
    client_unsaved.call.side_effect = [{"name": "Untitled", "path": None}]
    app_unsaved = AfterEffects(client=client_unsaved)
    with pytest.raises(HostScriptError, match="unsaved"):
        update_layer_structure(
            7, 31, enabled=False, expected_project_path=expected, app_factory=lambda: app_unsaved
        )
    assert not _all_layer_writes(app_unsaved)

    # Mismatched saved project rejected before any write.
    client_wrong = Mock(target="default")
    client_wrong.capabilities.return_value = capability_payload(methods={"layer": ["duplicate"]})
    client_wrong.call.side_effect = [{"name": "other.aep", "path": other}]
    app_wrong = AfterEffects(client=client_wrong)
    with pytest.raises(HostScriptError, match="path mismatch"):
        duplicate_layer(7, 31, expected_project_path=expected, app_factory=lambda: app_wrong)
    assert not _all_layer_writes(app_wrong)

    # POSIX normalization check.
    class _FakePosixPath(PurePosixPath):
        def expanduser(self):
            return self

    monkeypatch.setattr(operations, "Path", _FakePosixPath)
    monkeypatch.setattr(operations.os, "name", "posix")
    client_posix = Mock(target="default")
    client_posix.capabilities.return_value = capability_payload(methods={"layer": ["updateLayer"]})
    after = {**LAYER, "enabled": False}
    client_posix.call.side_effect = [
        {"name": "shot.aep", "path": "/work/proj/shot.aep"},
        [COMP],
        LAYER,
        after,
        after,
    ]
    app_posix = AfterEffects(client=client_posix)
    res = update_layer_structure(
        7,
        31,
        enabled=False,
        expected_project_path="/work/proj/../proj/shot.aep",
        app_factory=lambda: app_posix,
    )
    assert res["updated"] is True


def test_duplicate_layer_confirms_new_stable_id(tmp_path):
    project_path = str(tmp_path / "shot.aep")
    copy_layer = {**LAYER, "id": 62, "index": 1, "name": "3 2"}
    client = Mock(target="default")
    client.capabilities.return_value = capability_payload(methods={"layer": ["duplicate"]})
    client.call.side_effect = [
        {"name": "shot.aep", "path": project_path},
        [COMP],
        LAYER,
        [LAYER, PARENT],
        copy_layer,
        copy_layer,
    ]
    app = AfterEffects(client=client)
    result = duplicate_layer(7, 31, expected_project_path=project_path, app_factory=lambda: app)
    assert _all_layer_writes(app) == [("duplicate", (7, 31))]
    assert result["duplicated"] is True
    assert result["source_layer_id"] == 31
    assert result["composition_id"] == 7
    assert result["layer"]["id"] == 62


@pytest.mark.parametrize(
    "dup_result",
    [
        None,
        True,
        {},
        {**LAYER, "id": 31},
        {**LAYER, "id": 51},
        {**LAYER, "id": 62, "compId": 8},
        AdobeTimeoutError("timeout"),
        TimeoutError("socket"),
    ],
)
def test_duplicate_layer_rejects_bad_identity_or_dispatch_error(tmp_path, dup_result):
    project_path = str(tmp_path / "shot.aep")
    client = Mock(target="default")
    client.capabilities.return_value = capability_payload(methods={"layer": ["duplicate"]})
    client.call.side_effect = [
        {"name": "shot.aep", "path": project_path},
        [COMP],
        LAYER,
        [LAYER, PARENT],
        dup_result,
    ]
    app = AfterEffects(client=client)
    with pytest.raises(HostScriptError, match="Inspect layer IDs") as caught:
        duplicate_layer(7, 31, expected_project_path=project_path, app_factory=lambda: app)
    assert caught.value.data["composition_id"] == 7
    assert caught.value.data["source_layer_id"] == 31
    assert caught.value.data["previous_layer_ids"] == [31, 51]
    assert caught.value.data["write_dispatched"] is True
    assert len(_all_layer_writes(app)) == 1


def test_duplicate_and_remove_require_capabilities_before_project_access(tmp_path):
    project_path = str(tmp_path / "shot.aep")
    app = session("updateLayer")
    with pytest.raises(CapabilityError, match="duplicate"):
        duplicate_layer(7, 31, expected_project_path=project_path, app_factory=lambda: app)
    with pytest.raises(CapabilityError, match="remove"):
        remove_layer(7, 31, expected_project_path=project_path, app_factory=lambda: app)
    app.client.call.assert_not_called()


@pytest.mark.parametrize(
    ("tool_fn", "extra_kwargs"),
    [
        (update_layer_structure, {"in_point": 1.0}),
        (update_layer_structure, {"out_point": 4.0}),
        (update_layer_structure, {"start_time": 0.5}),
        (update_layer_structure, {"enabled": False}),
        (update_layer_structure, {"locked": False}),
        (update_layer_structure, {"three_d_layer": True, "enabled": False}),
        (duplicate_layer, {}),
        (remove_layer, {}),
    ],
)
@pytest.mark.parametrize("bad_project_path", [None, "", "relative.aep"])
def test_m1b_requires_expected_project_path_before_host_access(
    tool_fn, extra_kwargs, bad_project_path
):
    factory = Mock()
    kwargs = dict(extra_kwargs)
    if bad_project_path is not None:
        kwargs["expected_project_path"] = bad_project_path
    with pytest.raises(ValueError, match="expected_project_path|absolute path"):
        tool_fn(7, 31, **kwargs, app_factory=factory)
    factory.assert_not_called()


def test_tools_yaml_schema_enforces_expected_project_path_contract():
    import json
    from pathlib import Path

    from dcc_mcp_core import parse_skill_md
    from jsonschema import ValidationError, validate

    skill_dir = Path(__file__).parents[1] / "src/dcc_mcp_aftereffects/skills/aftereffects-layers"
    tools = {t.name: json.loads(t.input_schema) for t in parse_skill_md(str(skill_dir)).tools}

    # Legacy pure three_d_layer / parent_id remains valid without expected_project_path.
    validate(
        {"composition_id": 7, "layer_id": 31, "three_d_layer": True},
        tools["update_layer_structure"],
    )
    validate(
        {"composition_id": 7, "layer_id": 31, "parent_id": None},
        tools["update_layer_structure"],
    )

    # Any new field or mixed request requires expected_project_path.
    for new_field in (
        {"in_point": 1.0},
        {"out_point": 4.0},
        {"start_time": 0.0},
        {"enabled": False},
        {"locked": True},
        {"three_d_layer": True, "enabled": False},
    ):
        with pytest.raises(ValidationError):
            validate(
                {"composition_id": 7, "layer_id": 31, **new_field},
                tools["update_layer_structure"],
            )
        validate(
            {
                "composition_id": 7,
                "layer_id": 31,
                "expected_project_path": "/proj/shot.aep",
                **new_field,
            },
            tools["update_layer_structure"],
        )

    for tool_name in ("duplicate_layer", "remove_layer"):
        with pytest.raises(ValidationError):
            validate({"composition_id": 7, "layer_id": 31}, tools[tool_name])
        validate(
            {"composition_id": 7, "layer_id": 31, "expected_project_path": "/proj/shot.aep"},
            tools[tool_name],
        )


def test_remove_layer_confirms_absence_by_id_even_when_remaining_shifts_index(tmp_path):
    project_path = str(tmp_path / "shot.aep")
    comp_before = {**COMP, "numLayers": 2}
    comp_after = {**COMP, "numLayers": 1}
    shifted = {**PARENT, "index": 2}
    client = Mock(target="default")
    client.capabilities.return_value = capability_payload(methods={"layer": ["remove"]})
    client.call.side_effect = [
        {"name": "shot.aep", "path": project_path},
        [comp_before],
        LAYER,
        [LAYER, PARENT],
        True,
        [comp_after],
        [shifted],
    ]
    app = AfterEffects(client=client)
    result = remove_layer(7, 31, expected_project_path=project_path, app_factory=lambda: app)
    assert _all_layer_writes(app) == [("remove", (7, 31))]
    assert result == {
        "composition_id": 7,
        "layer_id": 31,
        "removed": True,
        "remaining_layer_count": 1,
    }


def test_remove_last_layer_succeeds_only_with_zero_count_and_empty_list(tmp_path):
    project_path = str(tmp_path / "shot.aep")
    client = Mock(target="default")
    client.capabilities.return_value = capability_payload(methods={"layer": ["remove"]})
    client.call.side_effect = [
        {"name": "shot.aep", "path": project_path},
        [{**COMP, "numLayers": 1}],
        LAYER,
        [LAYER],
        True,
        [{**COMP, "numLayers": 0}],
        [],
    ]
    app = AfterEffects(client=client)
    result = remove_layer(7, 31, expected_project_path=project_path, app_factory=lambda: app)
    assert result == {
        "composition_id": 7,
        "layer_id": 31,
        "removed": True,
        "remaining_layer_count": 0,
    }


@pytest.mark.parametrize(
    "locked_state", [True, None, "missing", "false", "False", 0, 0.0, 1, "true"]
)
def test_remove_layer_refuses_locked_or_unknown_lock_zero_write(tmp_path, locked_state):
    project_path = str(tmp_path / "shot.aep")
    layer_payload = dict(LAYER)
    if locked_state == "missing":
        layer_payload.pop("locked")
    else:
        layer_payload["locked"] = locked_state
    client = Mock(target="default")
    client.capabilities.return_value = capability_payload(methods={"layer": ["remove"]})
    client.call.side_effect = [
        {"name": "shot.aep", "path": project_path},
        [{**COMP, "numLayers": 1}],
        layer_payload,
    ]
    app = AfterEffects(client=client)
    with pytest.raises(HostScriptError, match="lock"):
        remove_layer(7, 31, expected_project_path=project_path, app_factory=lambda: app)
    assert not _all_layer_writes(app)


@pytest.mark.parametrize("bad_count", [True, False, "2", 2.0, 2.9, -1, None])
def test_remove_layer_rejects_non_int_raw_num_layers_before_write(tmp_path, bad_count):
    project_path = str(tmp_path / "shot.aep")
    client = Mock(target="default")
    client.capabilities.return_value = capability_payload(methods={"layer": ["remove"]})
    client.call.side_effect = [
        {"name": "shot.aep", "path": project_path},
        [{**COMP, "numLayers": bad_count}],
        LAYER,
        [LAYER, PARENT],
    ]
    app = AfterEffects(client=client)
    with pytest.raises(HostScriptError, match="layer count"):
        remove_layer(7, 31, expected_project_path=project_path, app_factory=lambda: app)
    assert not _all_layer_writes(app)


@pytest.mark.parametrize(
    ("remove_result", "fresh_count", "remaining", "expected_match"),
    [
        (False, None, None, "boolean true"),
        ("false", None, None, "boolean true"),
        ({"ok": False}, None, None, "boolean true"),
        (1, None, None, "boolean true"),
        (None, None, None, "boolean true"),
        (True, 2, [PARENT], "layer count"),
        (True, True, [PARENT], "layer count"),
        (True, False, [PARENT], "layer count"),
        (True, "1", [PARENT], "layer count"),
        (True, 1.0, [PARENT], "layer count"),
        (True, 1.9, [PARENT], "layer count"),
        (True, -1, [PARENT], "layer count"),
        (True, None, [PARENT], "layer count"),
        (True, 1, None, "Inspect layer IDs"),
        (True, 1, [LAYER], "still exists"),
        (True, 1, [], "did not match"),
        (True, 1, [{"id": 0, "compId": 7}], "Inspect layer IDs"),
        (True, 1, [PARENT, {**PARENT}], "Inspect layer IDs"),
        (AdobeTimeoutError("timeout"), None, None, "Inspect layer IDs"),
        (TimeoutError("socket"), None, None, "Inspect layer IDs"),
    ],
)
def test_remove_layer_failure_paths_never_report_success(
    tmp_path, remove_result, fresh_count, remaining, expected_match
):
    project_path = str(tmp_path / "shot.aep")
    responses = [
        {"name": "shot.aep", "path": project_path},
        [{**COMP, "numLayers": 2}],
        LAYER,
        [LAYER, PARENT],
        remove_result,
    ]
    if remove_result is True:
        responses.append([{**COMP, "numLayers": fresh_count}])
        if remaining is not None or fresh_count == 1:
            responses.append(remaining)
    client = Mock(target="default")
    client.capabilities.return_value = capability_payload(methods={"layer": ["remove"]})
    client.call.side_effect = responses
    app = AfterEffects(client=client)
    with pytest.raises(HostScriptError, match=expected_match) as caught:
        remove_layer(7, 31, expected_project_path=project_path, app_factory=lambda: app)
    assert caught.value.data["composition_id"] == 7
    assert caught.value.data["layer_id"] == 31
    assert caught.value.data["write_dispatched"] is True
    assert len(_all_layer_writes(app)) == 1


@pytest.mark.parametrize(
    ("operation_name", "method", "corrupt_stage"),
    [
        ("update", "updateLayer", "write_null"),
        ("update", "updateLayer", "readback_true"),
        ("update", "updateLayer", "readback_bad_in_point"),
        ("update", "updateLayer", "readback_overflow"),
        ("duplicate", "duplicate", "write_null"),
        ("duplicate", "duplicate", "readback_true"),
        ("duplicate", "duplicate", "readback_bad_index"),
        ("duplicate", "duplicate", "readback_overflow"),
        ("remove", "remove", "readback_getlayers_null"),
        ("remove", "remove", "readback_getlayers_scalar"),
        ("remove", "remove", "readback_overflow"),
    ],
)
def test_m1b_post_dispatch_corrupt_payloads_stay_non_retryable(
    tmp_path, monkeypatch, operation_name, method, corrupt_stage
):
    import json

    project_path = str(tmp_path / "shot.aep")
    comp = {**COMP, "numLayers": 2}
    copy_layer = {**LAYER, "id": 62, "index": 1}
    get_by_id_calls = 0
    get_layers_calls = 0
    huge_int = "1" + ("0" * 400)

    def handle(namespace, req_method, args):
        nonlocal get_by_id_calls, get_layers_calls
        if (namespace, req_method) == ("project", "getActive"):
            body = json.dumps({"result": {"name": "shot.aep", "path": project_path}}).encode(
                "utf-8"
            )
            return _raw_http_response(body, content_length=len(body))
        if (namespace, req_method) == ("project", "getCompositions"):
            count = 1 if (operation_name == "remove" and get_layers_calls >= 1) else 2
            body = json.dumps({"result": [{**comp, "numLayers": count}]}).encode("utf-8")
            return _raw_http_response(body, content_length=len(body))
        if (namespace, req_method) == ("layer", "getById"):
            get_by_id_calls += 1
            if get_by_id_calls == 1:
                body = json.dumps({"result": LAYER}).encode("utf-8")
            elif corrupt_stage == "readback_true":
                body = b'{"result": true}'
            elif corrupt_stage == "readback_bad_in_point":
                body = json.dumps({"result": {**LAYER, "enabled": False, "inPoint": "bad"}}).encode(
                    "utf-8"
                )
            elif corrupt_stage == "readback_bad_index":
                body = json.dumps({"result": {**copy_layer, "index": "bad"}}).encode("utf-8")
            elif corrupt_stage == "readback_overflow":
                base = copy_layer if operation_name == "duplicate" else {**LAYER, "enabled": False}
                body = (
                    json.dumps({"result": base})
                    .encode("utf-8")
                    .replace(b'"inPoint": 0.0', f'"inPoint": {huge_int}'.encode("ascii"))
                )
            else:
                body = json.dumps({"result": copy_layer}).encode("utf-8")
            return _raw_http_response(body, content_length=len(body))
        if (namespace, req_method) == ("layer", "getLayers"):
            get_layers_calls += 1
            if get_layers_calls == 1:
                body = json.dumps({"result": [LAYER, PARENT]}).encode("utf-8")
            elif corrupt_stage == "readback_getlayers_null":
                body = b'{"result": [null]}'
            elif corrupt_stage == "readback_overflow":
                raise OverflowError("simulated overflow during post-remove readback")
            else:
                body = b'{"result": [true]}'
            return _raw_http_response(body, content_length=len(body))
        if (namespace, req_method) == ("layer", method):
            if corrupt_stage == "write_null":
                body = b"null"
            elif method == "updateLayer":
                body = json.dumps({"result": {**LAYER, "enabled": False}}).encode("utf-8")
            elif method == "duplicate":
                body = json.dumps({"result": copy_layer}).encode("utf-8")
            else:
                body = b'{"result": true}'
            return _raw_http_response(body, content_length=len(body))
        raise AssertionError(f"unexpected RPC {namespace}.{req_method}")

    calls = _install_http_broker(monkeypatch, ["getById", "getLayers", method], handle)
    with pytest.raises(HostScriptError) as caught:
        if operation_name == "update":
            update_layer_structure(
                7, 31, enabled=False, expected_project_path=project_path, app_factory=AfterEffects
            )
        elif operation_name == "duplicate":
            duplicate_layer(7, 31, expected_project_path=project_path, app_factory=AfterEffects)
        else:
            remove_layer(7, 31, expected_project_path=project_path, app_factory=AfterEffects)
    assert [m for ns, m, _ in calls if m == method] == [method]
    assert caught.value.data["write_dispatched"] is True
    if operation_name == "duplicate":
        assert caught.value.data["previous_layer_ids"] == [31, 51]


@pytest.mark.parametrize(
    ("operation_name", "method", "mode"),
    [
        ("update", "updateLayer", "incomplete_read"),
        ("update", "updateLayer", "utf8_truncated"),
        ("duplicate", "duplicate", "incomplete_read"),
        ("duplicate", "duplicate", "utf8_truncated"),
        ("remove", "remove", "incomplete_read"),
        ("remove", "remove", "utf8_truncated"),
    ],
)
def test_m1b_post_dispatch_http_truncation_is_single_write(
    tmp_path, monkeypatch, operation_name, method, mode
):
    import json

    project_path = str(tmp_path / "项目.aep")
    comp_with_count = {**COMP, "numLayers": 2}
    full_body = json.dumps(
        {"result": {**LAYER, "name": "项目层", "enabled": False}}, ensure_ascii=False
    ).encode("utf-8")
    utf8_cut = full_body.index("项目层".encode("utf-8")) + 2

    def handle(namespace, req_method, args):
        if (namespace, req_method) == ("project", "getActive"):
            body = json.dumps({"result": {"name": "项目.aep", "path": project_path}}).encode(
                "utf-8"
            )
            return _raw_http_response(body, content_length=len(body))
        if (namespace, req_method) == ("project", "getCompositions"):
            body = json.dumps({"result": [comp_with_count]}).encode("utf-8")
            return _raw_http_response(body, content_length=len(body))
        if (namespace, req_method) == ("layer", "getById"):
            body = json.dumps({"result": LAYER}).encode("utf-8")
            return _raw_http_response(body, content_length=len(body))
        if (namespace, req_method) == ("layer", "getLayers"):
            body = json.dumps({"result": [LAYER, PARENT]}).encode("utf-8")
            return _raw_http_response(body, content_length=len(body))
        if (namespace, req_method) == ("layer", method):
            if mode == "incomplete_read":
                return _raw_http_response(full_body[:10], content_length=len(full_body))
            return _raw_http_response(full_body[:utf8_cut], content_length=None)
        raise AssertionError(f"unexpected RPC {namespace}.{req_method}")

    calls = _install_http_broker(monkeypatch, ["getById", "getLayers", method], handle)
    with pytest.raises(HostScriptError) as caught:
        if operation_name == "update":
            update_layer_structure(
                7, 31, enabled=False, expected_project_path=project_path, app_factory=AfterEffects
            )
        elif operation_name == "duplicate":
            duplicate_layer(7, 31, expected_project_path=project_path, app_factory=AfterEffects)
        else:
            remove_layer(7, 31, expected_project_path=project_path, app_factory=AfterEffects)
    assert caught.value.data["write_dispatched"] is True
    assert [m for ns, m, _ in calls if m == method] == [method]


@pytest.mark.parametrize(
    ("field", "expected", "raw_readback"),
    [
        ("enabled", False, 0),
        ("enabled", False, 0.0),
        ("enabled", False, "false"),
        ("enabled", False, "False"),
        ("enabled", False, None),
        ("enabled", True, 1),
        ("enabled", True, "true"),
        ("locked", False, 0),
        ("locked", False, 0.0),
        ("locked", False, "false"),
        ("locked", False, None),
        ("locked", True, 1),
        ("locked", True, "true"),
    ],
)
def test_update_layer_structure_rejects_coercible_raw_switch_readback(
    tmp_path, monkeypatch, field, expected, raw_readback
):
    import json

    project_path = str(tmp_path / "shot.aep")
    before = dict(LAYER)
    if field == "locked" and expected is False:
        before["locked"] = True
    elif field == "enabled" and expected is True:
        before["enabled"] = False
    after = {**before, field: raw_readback}
    get_by_id_calls = 0

    def handle(namespace, req_method, args):
        nonlocal get_by_id_calls
        if (namespace, req_method) == ("project", "getActive"):
            body = json.dumps({"result": {"name": "shot.aep", "path": project_path}}).encode(
                "utf-8"
            )
        elif (namespace, req_method) == ("project", "getCompositions"):
            body = json.dumps({"result": [{**COMP, "numLayers": 1}]}).encode("utf-8")
        elif (namespace, req_method) == ("layer", "getById"):
            get_by_id_calls += 1
            payload = before if get_by_id_calls == 1 else after
            body = json.dumps({"result": payload}).encode("utf-8")
        elif (namespace, req_method) == ("layer", "updateLayer"):
            body = json.dumps({"result": {**before, field: expected}}).encode("utf-8")
        else:
            raise AssertionError(f"unexpected RPC {namespace}.{req_method}")
        return _raw_http_response(body, content_length=len(body))

    calls = _install_http_broker(monkeypatch, ["getById", "updateLayer"], handle)
    with pytest.raises(HostScriptError, match="readback mismatch") as caught:
        update_layer_structure(
            7,
            31,
            expected_project_path=project_path,
            app_factory=AfterEffects,
            **{field: expected},
        )
    assert [m for _ns, m, _ in calls if m == "updateLayer"] == ["updateLayer"]
    assert caught.value.data == {
        "composition_id": 7,
        "layer_id": 31,
        "write_dispatched": True,
    }


@pytest.mark.parametrize(
    ("before_switches", "updates"),
    [
        ({"enabled": True, "locked": False}, {"enabled": False, "locked": True}),
        ({"enabled": False, "locked": True}, {"enabled": True, "locked": False}),
    ],
)
def test_update_layer_structure_accepts_strict_boolean_switch_readback(
    tmp_path, monkeypatch, before_switches, updates
):
    import json

    project_path = str(tmp_path / "shot.aep")
    before = {**LAYER, **before_switches}
    after = {**before, **updates}
    get_by_id_calls = 0

    def handle(namespace, req_method, args):
        nonlocal get_by_id_calls
        if (namespace, req_method) == ("project", "getActive"):
            body = json.dumps({"result": {"name": "shot.aep", "path": project_path}}).encode(
                "utf-8"
            )
        elif (namespace, req_method) == ("project", "getCompositions"):
            body = json.dumps({"result": [{**COMP, "numLayers": 1}]}).encode("utf-8")
        elif (namespace, req_method) == ("layer", "getById"):
            get_by_id_calls += 1
            payload = before if get_by_id_calls == 1 else after
            body = json.dumps({"result": payload}).encode("utf-8")
        elif (namespace, req_method) == ("layer", "updateLayer"):
            body = json.dumps({"result": after}).encode("utf-8")
        else:
            raise AssertionError(f"unexpected RPC {namespace}.{req_method}")
        return _raw_http_response(body, content_length=len(body))

    calls = _install_http_broker(monkeypatch, ["getById", "updateLayer"], handle)
    result = update_layer_structure(
        7,
        31,
        expected_project_path=project_path,
        app_factory=AfterEffects,
        **updates,
    )
    assert [m for _ns, m, _ in calls if m == "updateLayer"] == ["updateLayer"]
    assert result["updated"] is True
    for key, value in updates.items():
        assert result["layer"][key] is value
