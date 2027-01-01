"""Typed After Effects operations shared by bundled MCP skills."""

from __future__ import annotations

import http.client
import logging
import math
import os
import sys
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Iterable

from adobe.after_effects import AfterEffects
from adobe.core.dom import DomObject
from adobe.core.errors import AdobePythonError, HostScriptError
from adobe.dcc_mcp import adobe_error_context

from ._preview_png import (
    PngFormatError,
    PngInfo,
    check_deadline,
    compensate_sdr_preview_png,
    png_file_looks_finished,
    validate_png,
)

TOOL_NAMESPACE_COVERAGE = {
    "app": ("open_project", "list_fonts"),
    "project": ("list_project_items", "import_file", "create_composition", "save_project"),
    "item": ("list_project_items",),
    "layer": (
        "inspect_composition",
        "inspect_layer",
        "create_layer",
        "update_layer",
        "get_transform_keyframes",
        "set_transform_keyframes",
        "create_structure_layer",
        "update_layer_structure",
        "duplicate_layer",
        "remove_layer",
    ),
    "mask": ("inspect_layer",),
    "effect": ("inspect_layer",),
    "text": ("inspect_layer", "update_layer"),
    "renderQueue": ("inspect_render_queue", "queue_composition", "control_render_queue"),
    "renderQueueItem": ("configure_render_queue_item",),
    "outputModule": ("configure_output_module",),
    "dom": ("official_dom",),
    "raw": ("evaluate_extend_script", "save_frame_png"),
}


def _absolute_path(value: str, *, must_exist: bool = False, suffix: str | None = None) -> str:
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError(f"Expected an absolute path: {value}")
    if suffix and path.suffix.lower() != suffix:
        raise ValueError(f"Expected a {suffix} path: {value}")
    if must_exist and not path.is_file():
        raise FileNotFoundError(path)
    return str(path)


def _project(app: Any) -> Any:
    project = app.project
    if project is None:
        raise HostScriptError("After Effects has no active project")
    return project


def _optional_str_attr(obj: Any, name: str) -> str | None:
    value = getattr(obj, name, None)
    return value if isinstance(value, str) and value else None


def _optional_bool_attr(obj: Any, name: str) -> bool | None:
    value = getattr(obj, name, None)
    return value if isinstance(value, bool) else None


def _require_method_if_supported(app: Any, namespace: str, method: str) -> None:
    require = getattr(app, "require_method", None)
    if callable(require):
        require(namespace, method)


def _item_data(item: Any) -> dict[str, Any]:
    return {
        "id": item.id,
        "index": item.index,
        "name": item.name,
        "type": item.item_type or item.type_name,
        "parent_folder_id": item.parent_folder_id,
        "parent_folder_name": item.parent_folder_name,
        "selected": item.selected,
        "width": getattr(item, "width", None),
        "height": getattr(item, "height", None),
        "duration": getattr(item, "duration", None),
        "frame_rate": getattr(item, "frame_rate", None),
        "file_path": _optional_str_attr(item, "file_path"),
        "missing_footage": _optional_bool_attr(item, "missing_footage"),
    }


def _composition_data(composition: Any) -> dict[str, Any]:
    return {
        **_item_data(composition),
        "num_layers": composition.num_layers,
        "work_area_start": composition.work_area_start,
        "work_area_duration": composition.work_area_duration,
    }


def _layer_data(layer: Any) -> dict[str, Any]:
    return {
        "id": layer.id,
        "index": layer.index,
        "name": layer.name,
        "type": layer.layer_type or layer.type_name,
        "composition_id": layer.comp_id,
        "source_id": layer.source_id,
        "source_name": layer.source_name,
        "selected": layer.selected,
        "enabled": layer.enabled,
        "solo": layer.solo,
        "locked": layer.locked,
        "shy": layer.shy,
        "is_text": layer.is_text,
        "three_d_layer": layer.three_d_layer,
        "null_layer": layer.null_layer,
        "parent_id": layer.parent_id,
        "parent_name": layer.parent_name,
        "start_time": layer.start_time,
        "in_point": layer.in_point,
        "out_point": layer.out_point,
        "stretch": layer.stretch,
    }


def _find_by_key(values: Iterable[Any], key: Any, label: str) -> Any:
    for value in values:
        if key in {value.id, value.index, value.name} or str(key) in {
            str(value.id),
            str(value.index),
            str(value.name),
        }:
            return value
    raise HostScriptError(f"After Effects {label} was not found: {key}")


def _composition(project: Any, key: Any) -> Any:
    return _find_by_key(project.compositions, key, "composition")


def _layer(composition: Any, key: Any) -> Any:
    layer = composition.get_layer_by_id(key)
    return layer if layer is not None else _find_by_key(composition.layers, key, "layer")


def _layer_id(layer_id: Any) -> int:
    if isinstance(layer_id, bool) or not isinstance(layer_id, int) or layer_id < 1:
        raise ValueError("layer_id must be a positive integer layer ID")
    return layer_id


def _validate_layer_time(value: Any, field: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be a finite number")
    number = float(value)
    if number < -10800.0 or number > 10800.0:
        raise ValueError(f"{field} must be within [-10800, 10800]")
    return number


def _validate_expected_project_path(expected_project_path: Any) -> str:
    if not isinstance(expected_project_path, str) or not expected_project_path.strip():
        raise ValueError("expected_project_path must be a non-empty absolute path")
    return _absolute_path(expected_project_path)


def _normalize_compare_path(path: str) -> str:
    text = str(Path(path).expanduser())
    if os.name == "nt" and text.startswith("\\\\?\\") and len(text) > 6 and text[5] == ":":
        text = text[4:]
    normalized = os.path.normpath(text)
    return os.path.normcase(normalized) if os.name == "nt" else normalized


def _require_expected_project(project: Any, expected_project_path: str) -> None:
    actual = _optional_str_attr(project, "path")
    if actual is None:
        raise HostScriptError(
            "Active After Effects project is unsaved; expected saved project path does not match"
        )
    if _normalize_compare_path(actual) != _normalize_compare_path(expected_project_path):
        raise HostScriptError(
            f"Active After Effects project path mismatch: expected {expected_project_path}, got {actual}"
        )


def _composition_by_id_from_project(project: Any, composition_id: int) -> Any:
    _composition_id(composition_id)
    for comp in project.compositions:
        if type(comp.id) is int and comp.id == composition_id:
            return comp
    raise HostScriptError(f"After Effects composition ID {composition_id} was not found")


def _composition_by_id(app: Any, composition_id: int) -> Any:
    _composition_id(composition_id)
    return _composition_by_id_from_project(_project(app), composition_id)


def _layer_by_id(comp: Any, layer_id: int) -> Any:
    _layer_id(layer_id)
    # Legacy getById can fall back to a matching index or name.
    layer = comp.get_layer_by_id(layer_id)
    if (
        layer is None
        or (hasattr(layer, "_payload") and not isinstance(layer._payload, Mapping))
        or type(layer.id) is not int
        or layer.id != layer_id
        or type(layer.comp_id) is not int
        or layer.comp_id != comp.id
    ):
        raise HostScriptError(
            f"After Effects layer ID {layer_id} was not found in composition {comp.id}"
        )
    return layer


def _timing_tolerance(comp: Any) -> float:
    frame_rate = getattr(comp, "frame_rate", None)
    if (
        type(frame_rate) in (int, float)
        and math.isfinite(float(frame_rate))
        and float(frame_rate) > 0
    ):
        return max(1e-4, 0.5 / float(frame_rate) + 1e-4)
    return 1e-4


def _read_strict_comp_layer_ids(app: Any, comp: Any, *, error_message: str) -> list[int]:
    ids: list[int] = []
    seen: set[int] = set()
    invoke = getattr(app, "invoke", None)
    if callable(invoke):
        raw = invoke("layer", "getLayers", comp.id)
        if not isinstance(raw, list):
            raise HostScriptError(error_message)
        for entry in raw:
            if not isinstance(entry, Mapping):
                raise HostScriptError(error_message)
            entry_id = entry.get("id")
            entry_comp_id = entry.get("compId") if "compId" in entry else entry.get("comp_id")
            if (
                type(entry_id) is not int
                or entry_id < 1
                or type(entry_comp_id) is not int
                or entry_comp_id != comp.id
                or entry_id in seen
            ):
                raise HostScriptError(error_message)
            seen.add(entry_id)
            ids.append(entry_id)
        return ids
    for item in comp.layers:
        if (
            (hasattr(item, "_payload") and not isinstance(item._payload, Mapping))
            or type(item.id) is not int
            or item.id < 1
            or type(item.comp_id) is not int
            or item.comp_id != comp.id
            or item.id in seen
        ):
            raise HostScriptError(error_message)
        seen.add(item.id)
        ids.append(item.id)
    return ids


def _resolve_composition(app: Any, key: Any) -> tuple[Any, str]:
    """Resolve a composition explicitly, or fall back to active, selected, first."""
    project = _project(app)
    if key is not None:
        return _composition(project, key), "explicit"
    compositions = list(project.compositions)
    active = app.active_item
    if active is not None:
        for composition in compositions:
            if composition.id == active.id:
                return composition, "active_item"
    for composition in compositions:
        if getattr(composition, "selected", False):
            return composition, "selected"
    if compositions:
        return compositions[0], "first"
    raise HostScriptError("After Effects has no composition to resolve")


def _resolve_layer(composition: Any, key: Any) -> tuple[Any, str]:
    """Resolve a layer explicitly, or fall back to the composition's selected layer."""
    if key is not None:
        return _layer(composition, key), "explicit"
    layers = list(composition.layers)
    selected = [value for value in layers if getattr(value, "selected", False)]
    if len(selected) == 1:
        return selected[0], "selected"
    if len(selected) > 1:
        raise HostScriptError(
            f"After Effects composition has {len(selected)} selected layers; pass layer explicitly"
        )
    raise HostScriptError("After Effects has no selected layer to resolve")


def inspect_project(*, app_factory=AfterEffects) -> dict[str, Any]:
    app = app_factory()
    _require_method_if_supported(app, "app", "getVersion")
    _require_method_if_supported(app, "project", "getActive")
    _require_method_if_supported(app, "project", "getActiveItem")
    _require_method_if_supported(app, "project", "getSelectedItems")
    project = _project(app)
    active = app.active_item
    return {
        "version": app.version,
        "project_name": project.name,
        "path": _optional_str_attr(project, "path"),
        "dirty": _optional_bool_attr(project, "dirty"),
        "item_count": project.item_count,
        "active_item": _item_data(active) if active else None,
        "selected_items": [_item_data(item) for item in app.selected_items],
    }


def open_project(path: str, *, app_factory=AfterEffects) -> dict[str, Any]:
    project = app_factory().open_project(_absolute_path(path, must_exist=True, suffix=".aep"))
    return {"name": project.name, "item_count": project.item_count, "opened": True}


def _is_stale_save_fallback(project: Any, saved: Any) -> bool:
    """Detect adobepy ProjectProxy.save returning stale self._payload on empty response."""
    if saved is None:
        return True
    if hasattr(saved, "_payload") and not isinstance(saved._payload, Mapping):
        return True
    saved_payload = getattr(saved, "_payload", None)
    project_payload = getattr(project, "_payload", None)
    if isinstance(saved_payload, Mapping) and isinstance(project_payload, Mapping):
        return saved_payload == {**project_payload, "saveVerified": None, "dirty": None}
    return False


def save_project(path: str | None = None, *, app_factory=AfterEffects) -> dict[str, Any]:
    target_path = _absolute_path(path, suffix=".aep") if path else None
    app = app_factory()
    _require_method_if_supported(app, "project", "getActive")
    _require_method_if_supported(app, "project", "save")
    project = _project(app)
    try:
        saved = project.save(target_path)
    except (
        AdobePythonError,
        TimeoutError,
        OSError,
        http.client.HTTPException,
        UnicodeDecodeError,
    ) as exc:
        diagnostics = {**adobe_error_context(exc), "retryable": False}
        return {
            "name": None,
            "path": None,
            "dirty": None,
            "saved": False,
            "save_verified": None,
            "save_status": "unknown",
            "requested_path": target_path,
            "save_error": str(exc) or type(exc).__name__,
            "save_error_type": type(exc).__name__,
            "save_error_code": exc.code if isinstance(exc, AdobePythonError) else None,
            "adobepy": diagnostics,
        }
    if _is_stale_save_fallback(project, saved):
        return {
            "name": None,
            "path": None,
            "dirty": None,
            "saved": False,
            "save_verified": None,
            "save_status": "unknown",
        }
    save_verified = _optional_bool_attr(saved, "save_verified")
    if save_verified is True:
        save_status = "verified"
    elif save_verified is False:
        save_status = "failed"
    else:
        save_status = "unknown"
    return {
        "name": _optional_str_attr(saved, "name"),
        "path": _optional_str_attr(saved, "path"),
        "dirty": _optional_bool_attr(saved, "dirty"),
        "saved": save_verified is True,
        "save_verified": save_verified,
        "save_status": save_status,
    }


def list_project_items(
    kind: str = "all",
    *,
    item_id: Any = None,
    name: str | None = None,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    kind_specs = {
        "all": ("project", "getItems", "items"),
        "composition": ("project", "getCompositions", "compositions"),
        "footage": ("project", "getFootageItems", "footage_items"),
        "folder": ("project", "getFolders", "folders"),
        "selected": ("project", "getSelectedItems", "selected_items"),
    }
    if item_id is None and name is None and kind not in kind_specs:
        raise ValueError(f"Unsupported item kind: {kind}")
    app = app_factory()
    _require_method_if_supported(app, "project", "getActive")
    if item_id is not None:
        _require_method_if_supported(app, "item", "getById")
        project = _project(app)
        item = project.get_item_by_id(item_id)
        values = [item] if item is not None else []
    elif name is not None:
        _require_method_if_supported(app, "item", "getByName")
        project = _project(app)
        values = project.get_items_by_name(name)
    else:
        namespace, method, attr_name = kind_specs[kind]
        _require_method_if_supported(app, namespace, method)
        project = _project(app)
        values = getattr(project, attr_name)
    return {"items": [_item_data(item) for item in values], "count": len(values)}


def import_file(
    path: str,
    *,
    sequence: bool = False,
    force_alphabetical: bool = False,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    project = _project(app_factory())
    item = project.import_file(
        _absolute_path(path, must_exist=True),
        sequence=sequence,
        force_alphabetical=force_alphabetical,
    )
    return {"item": _item_data(item), "imported": True}


def create_composition(
    name: str,
    width: int,
    height: int,
    duration: float,
    frame_rate: float,
    *,
    pixel_aspect: float = 1.0,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    for field, value in (("duration", duration), ("frame_rate", frame_rate)):
        _finite_number(value, field)
        if value <= 0:
            raise ValueError(f"{field} must be positive")
    composition = _project(app_factory()).create_composition(
        name,
        width=width,
        height=height,
        duration=duration,
        frame_rate=frame_rate,
        pixel_aspect=pixel_aspect,
    )
    return {"composition": _composition_data(composition), "created": True}


def inspect_composition(composition: Any = None, *, app_factory=AfterEffects) -> dict[str, Any]:
    app = app_factory()
    value, resolved_via = _resolve_composition(app, composition)
    return {
        "composition": _composition_data(value),
        "resolved_via": resolved_via,
        "layers": [_layer_data(layer) for layer in value.layers],
        "selected_layers": [_layer_data(layer) for layer in value.selected_layers],
    }


def inspect_layer(
    composition: Any = None,
    layer: Any = None,
    *,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    app = app_factory()
    comp, composition_resolved_via = _resolve_composition(app, composition)
    value, layer_resolved_via = _resolve_layer(comp, layer)
    source_text = value.source_text
    return {
        "layer": _layer_data(value),
        "resolved_via": {
            "composition": composition_resolved_via,
            "layer": layer_resolved_via,
        },
        "source_text": {
            "text": source_text.text,
            "font": source_text.font,
            "font_size": source_text.font_size,
            "fill_color": source_text.fill_color,
            "stroke_color": source_text.stroke_color,
            "tracking": source_text.tracking,
            "justification": source_text.justification,
        }
        if source_text
        else None,
        "effects": [
            {
                "id": effect.id,
                "index": effect.index,
                "name": effect.name,
                "match_name": effect.match_name,
                "enabled": effect.enabled,
                "active": effect.active,
            }
            for effect in value.effects
        ],
        "masks": [
            {
                "id": mask.id,
                "index": mask.index,
                "name": mask.name,
                "mode": mask.mask_mode,
                "inverted": mask.inverted,
                "locked": mask.locked,
                "opacity": mask.opacity,
                "feather": mask.feather,
                "expansion": mask.expansion,
            }
            for mask in value.masks
        ],
    }


def create_layer(
    composition: Any = None,
    layer_type: str = "",
    *,
    text: str | None = None,
    name: str | None = None,
    color: list[float] | None = None,
    width: int | None = None,
    height: int | None = None,
    pixel_aspect: float = 1.0,
    duration: float | None = None,
    footage_item: Any = None,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    app = app_factory()
    project = _project(app)
    comp, resolved_via = _resolve_composition(app, composition)
    if layer_type == "text":
        if text is None:
            raise ValueError("text is required for a text layer")
        value = comp.add_text_layer(text, name=name)
    elif layer_type == "solid":
        if color is None:
            raise ValueError("color is required for a solid layer")
        value = comp.add_solid_layer(
            color,
            name=name or "Solid",
            width=width,
            height=height,
            pixel_aspect=pixel_aspect,
            duration=duration,
        )
    elif layer_type == "footage":
        if footage_item is None:
            raise ValueError("footage_item is required for a footage layer")
        item = project.get_item_by_id(footage_item)
        if item is None:
            item = _find_by_key(project.footage_items, footage_item, "footage item")
        value = comp.add_footage_layer(item, duration=duration)
    else:
        raise ValueError(f"Unsupported layer type: {layer_type}")
    return {"layer": _layer_data(value), "resolved_via": resolved_via, "created": True}


def create_structure_layer(
    composition_id: int,
    layer_type: str,
    *,
    name: str | None = None,
    duration: float | None = None,
    center_point: list[float] | None = None,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    """Create a null, camera, light or empty shape by composition ID."""
    methods = {
        "null": "createNull",
        "camera": "createCamera",
        "light": "createLight",
        "shape": "createShape",
    }
    if not isinstance(layer_type, str) or layer_type not in methods:
        raise ValueError(f"Unsupported structure layer type: {layer_type}")
    if name is not None and (not isinstance(name, str) or not name):
        raise ValueError("name must be a non-empty string")
    if duration is not None and (
        layer_type != "null"
        or type(duration) not in (int, float)
        or not math.isfinite(duration)
        or duration <= 0
    ):
        raise ValueError("duration must be positive and finite and only applies to null layers")
    if center_point is not None and (
        layer_type not in ("camera", "light")
        or not isinstance(center_point, list)
        or len(center_point) != 2
        or any(type(v) not in (int, float) or not math.isfinite(v) for v in center_point)
    ):
        raise ValueError("center_point must be a finite [x, y] pair for a camera or light")

    app = app_factory()
    app.require_method("layer", methods[layer_type])
    comp = _composition_by_id(app, composition_id)
    # Naming may fail after insertion, and broker timeouts do not cancel the host call.
    before = set()
    for layer in comp.layers:
        if (
            type(layer.id) is not int
            or layer.id < 1
            or type(layer.comp_id) is not int
            or layer.comp_id != comp.id
        ):
            raise HostScriptError("Cannot establish stable layer IDs before creation")
        before.add(layer.id)
    try:
        if layer_type == "null":
            value = comp.add_null_layer(name=name, duration=duration)
        elif layer_type == "camera":
            value = comp.add_camera_layer(name=name, center_point=center_point)
        elif layer_type == "light":
            value = comp.add_light_layer(name=name, center_point=center_point)
        else:
            value = comp.add_shape_layer(name=name)
        if (
            type(value.id) is not int
            or value.id < 1
            or value.id in before
            or type(value.comp_id) is not int
            or value.comp_id != comp.id
        ):
            raise HostScriptError("Unexpected layer identity in creation result")
        layer = _layer_by_id(comp, value.id)
        if layer_type == "null":
            matches = layer.null_layer is True
        else:
            matches = layer.layer_type == ("shapelayer" if layer_type == "shape" else layer_type)
        if not matches or (name is not None and layer.name != name):
            raise HostScriptError("Created layer type or name did not match")
    except (AdobePythonError, OSError) as exc:
        raise HostScriptError(
            f"{exc}. A new layer may remain. Inspect layer IDs before retrying.",
            data={"composition_id": comp.id, "previous_layer_ids": sorted(before)},
        ) from exc
    return {"layer": _layer_data(layer), "created": True}


_UNSET = object()


_LAYER_WRITE_ERRORS = (
    AdobePythonError,
    TimeoutError,
    OSError,
    http.client.HTTPException,
    UnicodeDecodeError,
    TypeError,
    ValueError,
    AttributeError,
    KeyError,
    OverflowError,
)


def _raw_layer_bool(layer: Any, key: str, attr: str) -> Any:
    """Read raw boolean before LayerProxy._optional_bool coerces strings or numbers."""
    payload = getattr(layer, "_payload", None)
    if isinstance(payload, Mapping):
        return payload.get(key)
    return getattr(layer, attr, None)


def _raw_layer_locked(layer: Any) -> Any:
    """Read raw locked before LayerProxy._optional_bool coerces strings or numbers."""
    return _raw_layer_bool(layer, "locked", "locked")


def _raw_comp_num_layers(comp: Any) -> int | None:
    """Read strict non-negative int numLayers before CompProxy._optional_int coercion."""
    payload = getattr(comp, "_payload", None)
    if isinstance(payload, Mapping):
        if "numLayers" in payload:
            raw = payload["numLayers"]
        elif "num_layers" in payload:
            raw = payload["num_layers"]
        else:
            raw = None
    else:
        raw = getattr(comp, "num_layers", None)
    if type(raw) is int and raw >= 0:
        return raw
    return None


def update_layer_structure(
    composition_id: int,
    layer_id: int,
    *,
    three_d_layer: Any = _UNSET,
    parent_id: Any = _UNSET,
    in_point: Any = _UNSET,
    out_point: Any = _UNSET,
    start_time: Any = _UNSET,
    enabled: Any = _UNSET,
    locked: Any = _UNSET,
    expected_project_path: str | None = None,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    """Update layer structure or timing by stable ID and read back the result.

    Omit parent_id to preserve the current parent, or pass null to detach.
    expected_project_path is required when updating in_point, out_point,
    start_time, enabled, or locked (pure three_d_layer/parent_id calls remain
    compatible). It is a pre-write check via project.getActive; adobepy 0.23.0
    layer.updateLayer does not accept a host-side expectedProjectPath lock.
    """
    _composition_id(composition_id)
    _layer_id(layer_id)
    mutable = (three_d_layer, parent_id, in_point, out_point, start_time, enabled, locked)
    if all(value is _UNSET for value in mutable):
        raise ValueError(
            "Provide at least one of three_d_layer, parent_id, in_point, out_point, "
            "start_time, enabled, or locked"
        )
    uses_new_fields = any(
        value is not _UNSET for value in (in_point, out_point, start_time, enabled, locked)
    )
    if uses_new_fields and expected_project_path is None:
        raise ValueError(
            "expected_project_path is required when updating timing, enabled, or locked"
        )
    expected_path = (
        _validate_expected_project_path(expected_project_path)
        if expected_project_path is not None
        else None
    )
    for field, value in (
        ("three_d_layer", three_d_layer),
        ("enabled", enabled),
        ("locked", locked),
    ):
        if value is not _UNSET and type(value) is not bool:
            raise ValueError(f"{field} must be a boolean")
    if parent_id is not _UNSET and parent_id is not None:
        _layer_id(parent_id)
        if parent_id == layer_id:
            raise ValueError("A layer cannot be its own parent")
    planned_time_inputs: dict[str, float] = {}
    for field, value in (
        ("in_point", in_point),
        ("out_point", out_point),
        ("start_time", start_time),
    ):
        if value is not _UNSET:
            planned_time_inputs[field] = _validate_layer_time(value, field)
    if "in_point" in planned_time_inputs and "out_point" in planned_time_inputs:
        if planned_time_inputs["in_point"] >= planned_time_inputs["out_point"]:
            raise ValueError("in_point must be less than out_point")

    app = app_factory()
    app.require_method("layer", "updateLayer")
    project = _project(app)
    if expected_path is not None:
        _require_expected_project(project, expected_path)
    comp = _composition_by_id_from_project(project, composition_id)
    layer = _layer_by_id(comp, layer_id)

    changes: dict[str, Any] = {}
    if three_d_layer is not _UNSET:
        if layer.layer_type in ("camera", "light"):
            raise ValueError("Camera and light layers are always 3D")
        changes["three_d_layer"] = three_d_layer
    if enabled is not _UNSET:
        changes["enabled"] = enabled
    if locked is not _UNSET:
        changes["locked"] = locked
    if parent_id is not _UNSET:
        changes["parent"] = None if parent_id is None else _layer_by_id(comp, parent_id)
    changes.update(planned_time_inputs)

    other_changes = any(key != "locked" for key in changes)
    if other_changes and locked is not False:
        raw_locked = _raw_layer_locked(layer)
        if raw_locked is True:
            raise HostScriptError(
                "Layer is locked; pass locked=False in the same update to change other properties"
            )
        if raw_locked is not False:
            raise HostScriptError(
                "Cannot verify layer lock state (locked must be boolean false); "
                "pass locked=False explicitly before updating other properties"
            )
    if planned_time_inputs:
        current_start = getattr(layer, "start_time", None)
        current_in = getattr(layer, "in_point", None)
        current_out = getattr(layer, "out_point", None)
        for field, raw_value in (
            ("start_time", current_start),
            ("in_point", current_in),
            ("out_point", current_out),
        ):
            if type(raw_value) not in (int, float) or not math.isfinite(float(raw_value)):
                raise HostScriptError(
                    f"After Effects layer {field} is not a finite number; cannot preflight timing update"
                )
        delta = (
            planned_time_inputs["start_time"] - float(current_start)
            if "start_time" in planned_time_inputs
            else 0.0
        )
        projected_in = (
            planned_time_inputs["in_point"]
            if "in_point" in planned_time_inputs
            else float(current_in) + delta
        )
        projected_out = (
            planned_time_inputs["out_point"]
            if "out_point" in planned_time_inputs
            else float(current_out) + delta
        )
        if not math.isfinite(projected_in) or not math.isfinite(projected_out):
            raise HostScriptError(
                "Projected layer endpoints are not finite; cannot preflight timing update"
            )
        if projected_in >= projected_out:
            raise ValueError(
                f"in_point must be less than out_point ({projected_in} >= {projected_out})"
            )

    # The bridge also checks cycles and locks before applying changes.
    try:
        layer.update_layer(**changes)
        current = _layer_by_id(comp, layer_id)
        mismatch = (
            (three_d_layer is not _UNSET and current.three_d_layer is not three_d_layer)
            or (
                enabled is not _UNSET
                and _raw_layer_bool(current, "enabled", "enabled") is not enabled
            )
            or (locked is not _UNSET and _raw_layer_bool(current, "locked", "locked") is not locked)
            or (
                parent_id is not _UNSET
                and (
                    type(current.parent_id) is not type(parent_id) or current.parent_id != parent_id
                )
            )
        )
        if not mismatch and planned_time_inputs:
            tolerance = _timing_tolerance(comp)
            for field, expected_value in planned_time_inputs.items():
                actual_value = getattr(current, field, None)
                if (
                    type(actual_value) not in (int, float)
                    or not math.isfinite(float(actual_value))
                    or abs(float(actual_value) - expected_value) > tolerance
                ):
                    mismatch = True
                    break
            if not mismatch:
                actual_in = getattr(current, "in_point", None)
                actual_out = getattr(current, "out_point", None)
                if (
                    type(actual_in) not in (int, float)
                    or type(actual_out) not in (int, float)
                    or not math.isfinite(float(actual_in))
                    or not math.isfinite(float(actual_out))
                    or float(actual_in) >= float(actual_out)
                ):
                    mismatch = True
        if mismatch:
            raise HostScriptError(
                "Layer structure readback mismatch. Inspect the layer before retrying."
            )
        return {"layer": _layer_data(current), "updated": True}
    except _LAYER_WRITE_ERRORS as exc:
        raise HostScriptError(
            f"{exc}. Inspect the layer before retrying.",
            data={"composition_id": comp.id, "layer_id": layer_id, "write_dispatched": True},
        ) from exc


def duplicate_layer(
    composition_id: int,
    layer_id: int,
    *,
    expected_project_path: str | None = None,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    """Duplicate a layer by stable ID and confirm the new layer ID by readback.

    expected_project_path is required as a pre-write check via project.getActive;
    adobepy 0.23.0 layer.duplicate does not accept a host-side expectedProjectPath lock.
    """
    _composition_id(composition_id)
    _layer_id(layer_id)
    expected_path = _validate_expected_project_path(expected_project_path)
    app = app_factory()
    app.require_method("layer", "duplicate")
    project = _project(app)
    _require_expected_project(project, expected_path)
    comp = _composition_by_id_from_project(project, composition_id)
    layer = _layer_by_id(comp, layer_id)
    before = _read_strict_comp_layer_ids(
        app, comp, error_message="Cannot establish stable layer IDs before duplication"
    )
    if layer_id not in before:
        raise HostScriptError(
            f"After Effects layer ID {layer_id} was not found in composition {comp.id}"
        )
    before_set = set(before)
    try:
        created = layer.duplicate()
        if (
            created is None
            or (hasattr(created, "_payload") and not isinstance(created._payload, Mapping))
            or type(created.id) is not int
            or created.id < 1
            or created.id == layer_id
            or created.id in before_set
            or type(created.comp_id) is not int
            or created.comp_id != comp.id
        ):
            raise HostScriptError("Unexpected layer identity in duplication result")
        duplicated = _layer_by_id(comp, created.id)
        return {
            "layer": _layer_data(duplicated),
            "source_layer_id": layer_id,
            "composition_id": comp.id,
            "duplicated": True,
        }
    except _LAYER_WRITE_ERRORS as exc:
        raise HostScriptError(
            f"{exc}. A duplicated layer may remain. Inspect layer IDs before retrying.",
            data={
                "composition_id": comp.id,
                "source_layer_id": layer_id,
                "previous_layer_ids": sorted(before_set),
                "write_dispatched": True,
            },
        ) from exc


def remove_layer(
    composition_id: int,
    layer_id: int,
    *,
    expected_project_path: str | None = None,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    """Remove an unlocked layer by stable ID and confirm its absence by readback.

    expected_project_path is required as a pre-write check via project.getActive;
    adobepy 0.23.0 layer.remove does not accept a host-side expectedProjectPath lock.
    """
    _composition_id(composition_id)
    _layer_id(layer_id)
    expected_path = _validate_expected_project_path(expected_project_path)
    app = app_factory()
    app.require_method("layer", "remove")
    project = _project(app)
    _require_expected_project(project, expected_path)
    comp = _composition_by_id_from_project(project, composition_id)
    layer = _layer_by_id(comp, layer_id)
    raw_locked = _raw_layer_locked(layer)
    if raw_locked is True:
        raise HostScriptError("Cannot remove a locked layer; unlock it explicitly first")
    if raw_locked is not False:
        raise HostScriptError(
            "Cannot verify layer lock state (locked must be boolean false); refusing to remove layer"
        )
    before_ids = _read_strict_comp_layer_ids(
        app, comp, error_message="Cannot establish stable layer IDs before removal"
    )
    if layer_id not in before_ids:
        raise HostScriptError(
            f"After Effects layer ID {layer_id} was not found in composition {comp.id}"
        )
    before_count = _raw_comp_num_layers(comp)
    if before_count is None or before_count != len(before_ids):
        raise HostScriptError(
            "Cannot verify composition layer count before removal; refusing to remove layer"
        )
    expected_remaining_count = len(before_ids) - 1
    try:
        invoke = getattr(app, "invoke", None)
        if callable(invoke):
            raw_removed = invoke("layer", "remove", comp.id, layer_id, options={"modal": True})
        else:
            raw_removed = layer.remove()
        if type(raw_removed) is not bool or raw_removed is not True:
            raise HostScriptError("After Effects layer removal did not return boolean true")
        fresh_comp = _composition_by_id_from_project(project, composition_id)
        fresh_count = _raw_comp_num_layers(fresh_comp)
        if fresh_count is None or fresh_count != expected_remaining_count:
            raise HostScriptError(
                "Composition layer count readback did not match expected count after removal"
            )
        remaining_ids = _read_strict_comp_layer_ids(
            app, comp, error_message="Cannot verify remaining layer IDs after removal"
        )
        if layer_id in remaining_ids:
            raise HostScriptError(f"After Effects layer ID {layer_id} still exists after removal")
        if len(remaining_ids) != expected_remaining_count:
            raise HostScriptError(
                "Remaining layer ID count did not match composition count after removal"
            )
        return {
            "composition_id": comp.id,
            "layer_id": layer_id,
            "removed": True,
            "remaining_layer_count": len(remaining_ids),
        }
    except _LAYER_WRITE_ERRORS as exc:
        raise HostScriptError(
            f"{exc}. The layer may already have been removed. Inspect layer IDs before retrying.",
            data={"composition_id": comp.id, "layer_id": layer_id, "write_dispatched": True},
        ) from exc


def list_fonts(*, app_factory=AfterEffects) -> dict[str, Any]:
    """Return AE's native installed and missing/substituted font inventory."""
    return app_factory().fonts


_KEYFRAME_CURVE_FIELDS = (
    "interpolation",
    "inInterpolation",
    "in_interpolation",
    "outInterpolation",
    "out_interpolation",
    "inEase",
    "in_ease",
    "outEase",
    "out_ease",
)
_KEYFRAME_SCALAR_PROPERTIES = frozenset({"rotation", "ADBE Rotate Z", "opacity", "ADBE Opacity"})
_KEYFRAME_VECTOR_PROPERTIES = frozenset(
    {"position", "ADBE Position", "scale", "ADBE Scale", "anchor_point", "ADBE Anchor Point"}
)
_KEYFRAME_SINGLE_EASE_PROPERTIES = frozenset(
    {
        "rotation",
        "ADBE Rotate Z",
        "opacity",
        "ADBE Opacity",
        "position",
        "ADBE Position",
        "anchor_point",
        "ADBE Anchor Point",
    }
)
_KEYFRAME_INTERPOLATIONS = frozenset({"LINEAR", "BEZIER", "HOLD"})


def _validate_layer_selector(selector: Any, field: str) -> None:
    if selector is None:
        return
    if isinstance(selector, bool) or not isinstance(selector, (int, str)):
        raise ValueError(f"{field} must be an integer ID/index or exact name string")


def _first_defined(entry: dict[str, Any], camel: str, snake: str | None = None) -> Any:
    value = entry.get(camel)
    if value is not None:
        return value
    if snake is not None:
        snake_value = entry.get(snake)
        if snake_value is not None:
            return snake_value
    return None


def _validate_update_layer_keyframes(property_name: str, keyframes: list[dict[str, Any]]) -> None:
    ease_array_len: int | None = None
    for index, entry in enumerate(keyframes):
        if not isinstance(entry, dict):
            raise ValueError("Each keyframe must be an object")
        if "time" not in entry:
            raise ValueError(f"keyframes[{index}].time is required")
        _finite_number(entry["time"], f"keyframes[{index}].time")
        if "value" in entry:
            value = entry["value"]
            if property_name in _KEYFRAME_SCALAR_PROPERTIES:
                _finite_number(value, f"keyframes[{index}].value")
            elif property_name in _KEYFRAME_VECTOR_PROPERTIES:
                if not isinstance(value, (list, tuple)) or len(value) not in (2, 3):
                    raise ValueError(
                        f"keyframes[{index}].value must be a 2- or 3-element numeric sequence"
                    )
                for component in value:
                    _finite_number(component, f"keyframes[{index}].value")
        interp_checks = (
            ("interpolation", entry.get("interpolation")),
            ("inInterpolation", _first_defined(entry, "inInterpolation", "in_interpolation")),
            ("outInterpolation", _first_defined(entry, "outInterpolation", "out_interpolation")),
        )
        for field, raw_interp in interp_checks:
            if raw_interp is not None:
                if (
                    not isinstance(raw_interp, str)
                    or raw_interp.upper() not in _KEYFRAME_INTERPOLATIONS
                ):
                    raise ValueError(
                        f"Invalid keyframes[{index}].{field}: expected LINEAR, BEZIER, or HOLD"
                    )
        ease_checks = (
            ("inEase", _first_defined(entry, "inEase", "in_ease")),
            ("outEase", _first_defined(entry, "outEase", "out_ease")),
        )
        for field, raw_ease in ease_checks:
            if raw_ease is None:
                continue
            if isinstance(raw_ease, dict):
                ease_entries = [raw_ease]
            elif isinstance(raw_ease, list):
                valid_counts = (
                    (1,) if property_name in _KEYFRAME_SINGLE_EASE_PROPERTIES else (1, 2, 3)
                )
                if len(raw_ease) not in valid_counts:
                    raise ValueError(
                        f"Invalid keyframes[{index}].{field} dimensions for {property_name}"
                    )
                if ease_array_len is None:
                    ease_array_len = len(raw_ease)
                elif len(raw_ease) != ease_array_len:
                    raise ValueError(
                        f"Conflicting ease array dimensions at keyframes[{index}].{field}: "
                        f"expected {ease_array_len}, got {len(raw_ease)}"
                    )
                ease_entries = raw_ease
            else:
                raise ValueError(
                    f"keyframes[{index}].{field} must be an ease object or array of ease objects"
                )
            for spec in ease_entries:
                if not isinstance(spec, dict):
                    raise ValueError(f"keyframes[{index}].{field} entries must be ease objects")
                if "speed" in spec:
                    _finite_number(spec["speed"], f"keyframes[{index}].{field}.speed")
                if "influence" not in spec:
                    raise ValueError(f"keyframes[{index}].{field}.influence is required")
                _finite_number(spec["influence"], f"keyframes[{index}].{field}.influence")
                if not 0.1 <= spec["influence"] <= 100:
                    raise ValueError(
                        f"keyframes[{index}].{field}.influence must be between 0.1 and 100"
                    )


def _validate_update_layer_inputs(
    *,
    composition: Any,
    layer: Any,
    text: str | None,
    text_properties: dict[str, Any] | None,
    position: list[float] | None,
    scale: list[float] | None,
    rotation: float | None,
    opacity: float | None,
    anchor_point: list[float] | None,
    property_name: str | None,
    keyframes: list[dict[str, Any]] | None,
    move: str | None,
    relative_to: Any,
) -> None:
    _validate_layer_selector(composition, "composition")
    _validate_layer_selector(layer, "layer")
    _validate_layer_selector(relative_to, "relative_to")
    if text is not None and not isinstance(text, str):
        raise ValueError("text must be a string")
    if text_properties is not None:
        if not isinstance(text_properties, dict):
            raise ValueError("text_properties must be an object")
        if text_properties.keys() & {"text", "command_name", "timeout_ms"}:
            raise ValueError("text_properties must contain style fields, not text or SDK controls")
    for field, number in (("rotation", rotation), ("opacity", opacity)):
        if number is not None:
            _finite_number(number, field)
    for field, vector in (
        ("position", position),
        ("scale", scale),
        ("anchor_point", anchor_point),
    ):
        if vector is not None:
            if not isinstance(vector, (list, tuple)) or len(vector) not in (2, 3):
                raise ValueError(f"{field} must be a 2- or 3-element numeric sequence")
            for element in vector:
                _finite_number(element, field)
    if (property_name is None) != (keyframes is None):
        raise ValueError("property_name and keyframes must be provided together")
    if property_name is not None:
        if not isinstance(property_name, str) or not property_name.strip():
            raise ValueError("property_name must be a non-empty string")
        if not isinstance(keyframes, list):
            raise ValueError("keyframes must be a list")
        _validate_update_layer_keyframes(property_name, keyframes)
    if move is not None and move not in {"beginning", "end", "before", "after"}:
        raise ValueError(f"Unsupported layer move: {move}")
    if move in {"before", "after"} and relative_to is None:
        raise ValueError("relative_to is required for before/after moves")
    if relative_to is not None and move not in {"before", "after"}:
        raise ValueError("relative_to is only valid for before/after moves")


def update_layer(
    composition: Any = None,
    layer: Any = None,
    *,
    text: str | None = None,
    text_properties: dict[str, Any] | None = None,
    position: list[float] | None = None,
    scale: list[float] | None = None,
    rotation: float | None = None,
    opacity: float | None = None,
    anchor_point: list[float] | None = None,
    property_name: str | None = None,
    keyframes: list[dict[str, Any]] | None = None,
    move: str | None = None,
    relative_to: Any = None,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    _validate_update_layer_inputs(
        composition=composition,
        layer=layer,
        text=text,
        text_properties=text_properties,
        position=position,
        scale=scale,
        rotation=rotation,
        opacity=opacity,
        anchor_point=anchor_point,
        property_name=property_name,
        keyframes=keyframes,
        move=move,
        relative_to=relative_to,
    )
    app = app_factory()
    if keyframes and any(
        entry.get(field) is not None for entry in keyframes for field in _KEYFRAME_CURVE_FIELDS
    ):
        app.require_method("layer", "setKeyframesWithOptions")
    comp, composition_resolved_via = _resolve_composition(app, composition)
    value, layer_resolved_via = _resolve_layer(comp, layer)
    move_target = _layer(comp, relative_to) if move in {"before", "after"} else None
    style_readback = None
    if text is not None:
        value.set_source_text(text, **(text_properties or {}))
    elif text_properties:
        # The published SDK validates the bridge capability and uses its
        # stable-layer style-only write, preserving words at every key.
        # Run it before any transform/stacking edit so refusal is zero-write.
        source = value.set_source_text(None, **text_properties)
        style_readback = {
            "text": source.text,
            "font": source.font,
            "font_size": source.font_size,
            "fill_color": source.fill_color,
            "stroke_color": source.stroke_color,
            "tracking": source.tracking,
            "justification": source.justification,
            "keyframes": source.keyframes,
        }
    if any(item is not None for item in (position, scale, rotation, opacity, anchor_point)):
        value = value.set_transform(
            position=position,
            scale=scale,
            rotation=rotation,
            opacity=opacity,
            anchor_point=anchor_point,
        )
    if property_name is not None:
        value = value.set_keyframes(property_name, keyframes)
    if move == "beginning":
        value = value.move_to_beginning()
    elif move == "end":
        value = value.move_to_end()
    elif move == "before":
        value = value.move_before(move_target)
    elif move == "after":
        value = value.move_after(move_target)
    return {
        "layer": _layer_data(value),
        "resolved_via": {
            "composition": composition_resolved_via,
            "layer": layer_resolved_via,
        },
        "updated": True,
        **({"source_text": style_readback} if style_readback is not None else {}),
    }


_TRANSFORM_PROPERTIES = ("anchor_point", "position", "scale", "rotation", "opacity")
_INTERPOLATION_FIELDS = {"interpolation", "inInterpolation", "outInterpolation"}
_EASE_FIELDS = {"inEase", "outEase"}


def _finite_number(value: Any, field: str) -> None:
    if type(value) not in (int, float) or not -sys.float_info.max <= value <= sys.float_info.max:
        raise ValueError(f"{field} must be a finite number")


def _validate_keyframes(property_name: str, keyframes: list[dict[str, Any]]) -> None:
    if not isinstance(keyframes, list) or not keyframes:
        raise ValueError("keyframes must be a non-empty array")
    fields = {"time", "value"} | _INTERPOLATION_FIELDS | _EASE_FIELDS
    times = set()
    dimensions = None
    for key in keyframes:
        if not isinstance(key, dict) or key.keys() - fields or "time" not in key or len(key) < 2:
            raise ValueError("Each keyframe needs a time and a supported value or curve edit")
        time = key["time"]
        _finite_number(time, "time")
        if time in times:
            raise ValueError("Combine edits at the same time into one keyframe")
        times.add(time)
        if "value" in key:
            value = key["value"]
            if property_name in ("rotation", "opacity"):
                _finite_number(value, "value")
            else:
                if not isinstance(value, list) or len(value) not in (2, 3):
                    raise ValueError(f"{property_name} requires a two- or three-component value")
                if dimensions is not None and len(value) != dimensions:
                    raise ValueError("All keyframe values must have the same dimensions")
                dimensions = len(value)
                for component in value:
                    _finite_number(component, "value component")
        for field in key.keys() & _INTERPOLATION_FIELDS:
            if key[field] not in ("LINEAR", "BEZIER", "HOLD"):
                raise ValueError(f"Invalid {field}: expected LINEAR, BEZIER, or HOLD")
        for field in key.keys() & _EASE_FIELDS:
            ease = key[field]
            if isinstance(ease, list):
                # CEP checks the exact scale dimensions against the property type.
                valid_counts = (2, 3) if property_name == "scale" else (1,)
                if len(ease) not in valid_counts:
                    raise ValueError(f"Invalid {field} dimensions for {property_name}")
            for entry in ease if isinstance(ease, list) else [ease]:
                if not isinstance(entry, dict) or entry.keys() - {"speed", "influence"}:
                    raise ValueError(f"{field} requires an ease object or array of ease objects")
                _finite_number(entry.get("speed", 0), "speed")
                _finite_number(entry.get("influence"), "influence")
                if not 0.1 <= entry["influence"] <= 100:
                    raise ValueError("Ease influence must be between 0.1 and 100")


def _keyframe_layer(app: Any, composition_id: int, layer_id: int, property_name: str) -> Any:
    if property_name not in _TRANSFORM_PROPERTIES:
        raise ValueError(f"Unsupported transform property: {property_name}")
    app.require_method("layer", "getKeyframes")
    return _layer_by_id(_composition_by_id(app, composition_id), layer_id)


def _keyframe_data(layer: Any, property_name: str) -> dict[str, Any]:
    return {
        "composition_id": layer.comp_id,
        "layer_id": layer.id,
        "property_name": property_name,
        "keyframes": layer.get_keyframes(property_name),
    }


def get_transform_keyframes(
    composition_id: int, layer_id: int, property_name: str, *, app_factory=AfterEffects
) -> dict[str, Any]:
    layer = _keyframe_layer(app_factory(), composition_id, layer_id, property_name)
    return _keyframe_data(layer, property_name)


def set_transform_keyframes(
    composition_id: int,
    layer_id: int,
    property_name: str,
    keyframes: list[dict[str, Any]],
    *,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    _validate_keyframes(property_name, keyframes)
    app = app_factory()
    # AdobePy checks setKeyframesWithOptions for any curve fields. Plain
    # time/value edits use the legacy method without an SDK capability check.
    if all(key.keys() == {"time", "value"} for key in keyframes):
        app.require_method("layer", "setKeyframes")
    layer = _keyframe_layer(app, composition_id, layer_id, property_name)
    if layer.locked:
        raise HostScriptError("Cannot edit keyframes on a locked layer")
    updated = layer.set_keyframes(property_name, keyframes)
    if updated.id != layer_id or updated.comp_id != composition_id:
        raise HostScriptError("Layer identity changed during the write. Inspect before retrying")
    try:
        result = _keyframe_data(updated, property_name)
    except AdobePythonError as exc:
        raise HostScriptError(
            f"Keyframes were written but readback failed. Inspect before retrying. {exc}"
        ) from exc
    if not result["keyframes"]:
        raise HostScriptError("No keys returned after the write. Inspect before retrying")
    return result


def _render_item_data(item: Any) -> dict[str, Any]:
    return {
        "id": item.id,
        "index": item.index,
        "composition_id": item.comp_id,
        "composition_name": item.comp_name,
        "status": item.status,
        "elapsed_seconds": item.elapsed_seconds,
        "render": item.render,
        "skip_frames": item.skip_frames,
        "notify": item.queue_item_notify,
        "time_span_start": item.time_span_start,
        "time_span_duration": item.time_span_duration,
        "num_output_modules": item.num_output_modules,
        "templates": item.templates,
        "settings": item.settings,
    }


def _output_module_data(module: Any) -> dict[str, Any]:
    return {
        "item_index": module.item_index,
        "index": module.index,
        "name": module.name,
        "output_path": module.output_path,
        "include_source_xmp": module.include_source_xmp,
        "post_render_action": module.post_render_action,
        "templates": module.templates,
        "settings": module.settings,
    }


def inspect_render_queue(*, app_factory=AfterEffects) -> dict[str, Any]:
    queue = app_factory().render_queue.refresh()
    return {
        "item_count": queue.item_count,
        "can_queue_in_ame": queue.can_queue_in_ame,
        "queue_notify": queue.queue_notify,
        "rendering": queue.rendering,
        "items": [_render_item_data(item) for item in queue.items],
    }


def queue_composition(
    composition: Any = None,
    *,
    render_settings_template: str | None = None,
    output_module_template: str | None = None,
    output_path: str | None = None,
    settings: dict[str, Any] | None = None,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    app = app_factory()
    comp, resolved_via = _resolve_composition(app, composition)
    item = comp.add_to_render_queue(
        render_settings_template=render_settings_template,
        output_module_template=output_module_template,
        output_path=_absolute_path(output_path) if output_path else None,
        **(settings or {}),
    )
    return {"item": _render_item_data(item), "resolved_via": resolved_via, "queued": True}


def control_render_queue(
    operation: str,
    *,
    enabled: bool = True,
    queue_in_ame_start: bool = False,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    queue = app_factory().render_queue
    if operation == "render":
        queue = queue.render_queue()
    elif operation == "pause":
        queue = queue.pause_rendering(enabled)
    elif operation == "stop":
        queue = queue.stop_rendering()
    elif operation == "show":
        queue = queue.show_window(enabled)
    elif operation == "queue_in_ame":
        queue = queue.queue_in_ame(queue_in_ame_start)
    elif operation == "notify":
        queue = queue.set_queue_notify(enabled)
    else:
        raise ValueError(f"Unsupported render queue operation: {operation}")
    return {"operation": operation, "item_count": queue.item_count, "rendering": queue.rendering}


def configure_render_queue_item(
    index: int,
    *,
    template: str | None = None,
    settings: dict[str, Any] | None = None,
    render: bool | None = None,
    notify: bool | None = None,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    item = app_factory().render_queue.get_item_by_index(index)
    if item is None:
        raise HostScriptError(f"After Effects render queue item was not found: {index}")
    if template is not None:
        item = item.apply_template(template)
    if settings is not None:
        item = item.set_settings(settings)
    if render is not None:
        item = item.set_render(render)
    if notify is not None:
        item = item.set_queue_item_notify(notify)
    return {"item": _render_item_data(item), "updated": True}


def configure_output_module(
    item_index: int,
    module_index: int = 1,
    *,
    template: str | None = None,
    settings: dict[str, Any] | None = None,
    output_path: str | None = None,
    save_template: str | None = None,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    item = app_factory().render_queue.get_item_by_index(item_index)
    if item is None:
        raise HostScriptError(f"After Effects render queue item was not found: {item_index}")
    module = item.output_module(module_index)
    if module is None:
        raise HostScriptError(
            f"After Effects output module was not found: item {item_index}, module {module_index}"
        )
    if template is not None:
        module = module.apply_template(template)
    if settings is not None:
        module = module.set_settings(settings)
    if output_path is not None:
        module = module.set_output_path(_absolute_path(output_path))
    if save_template is not None:
        module = module.save_as_template(save_template)
    return {"output_module": _output_module_data(module), "updated": True}


def _decode_dom_input(value: Any, namespace: Any) -> Any:
    if isinstance(value, list):
        return [_decode_dom_input(item, namespace) for item in value]
    if isinstance(value, dict):
        reference = value.get("$ref")
        if isinstance(reference, str):
            return DomObject(namespace, reference, value.get("$type"))
        return {key: _decode_dom_input(item, namespace) for key, item in value.items()}
    return value


def _encode_dom_output(value: Any) -> Any:
    if isinstance(value, DomObject):
        result = {"$ref": value.reference}
        if value.type_name:
            result["$type"] = value.type_name
        return result
    if isinstance(value, list):
        return [_encode_dom_output(item) for item in value]
    if isinstance(value, dict):
        return {key: _encode_dom_output(item) for key, item in value.items()}
    return value


def official_dom(
    operation: str,
    *,
    receiver: dict[str, Any] | None = None,
    member: str | int | None = None,
    value: Any = None,
    args: list[Any] | None = None,
    members: list[str | int] | None = None,
    root: str = "app",
    command_name: str | None = None,
    mutating: bool = False,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    namespace = app_factory().dom
    if operation == "root":
        result = namespace.root(root)
    else:
        if receiver is None:
            raise ValueError("receiver is required for this DOM operation")
        target = _decode_dom_input(receiver, namespace)
        if not isinstance(target, DomObject):
            raise ValueError("receiver must contain a $ref")
        decoded_args = _decode_dom_input(args or [], namespace)
        if operation == "get":
            result = namespace.get(target, member)
        elif operation == "set":
            result = namespace.set(
                target, member, _decode_dom_input(value, namespace), command_name=command_name
            )
        elif operation == "call":
            result = namespace.call(
                target,
                member,
                *decoded_args,
                command_name=command_name,
                mutating=mutating,
            )
        elif operation == "construct":
            result = namespace.construct(
                target, str(member), *decoded_args, command_name=command_name
            )
        elif operation == "keys":
            result = namespace.keys(target)
        elif operation == "snapshot":
            result = namespace.snapshot(target, *(members or []))
        elif operation == "release":
            result = namespace.release(target)
        else:
            raise ValueError(f"Unsupported DOM operation: {operation}")
    return {"operation": operation, "result": _encode_dom_output(result)}


def evaluate_extend_script(
    source: str,
    *,
    args: list[Any] | None = None,
    timeout_ms: int | None = None,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    result = app_factory().raw.eval_extend_script(source, *(args or []), timeout_ms=timeout_ms)
    return {"result": result}


_DEFAULT_FRAME_TIMEOUT_SECONDS = 30.0
_MAX_FRAME_TIMEOUT_SECONDS = 120.0
_HOST_TOTAL_BUDGET_FRACTION = 0.5
_FILE_WAIT_BUDGET_FRACTION = 0.75
_PNG_POLL_INTERVAL_SECONDS = 0.05
_PUBLISH_WITH_WINDOWS_RENAME = os.name == "nt"
_SDR_PREVIEW_BITS_PER_CHANNEL = 32
_SDR_PREVIEW_WORKING_SPACE = "Rec.709 Gamma 2.4"

# Both calls are fixed, argument-only ExtendScript. Avoiding structured DOM here makes repeated
# exports independent of host DOM reference lifetime after project open/reopen and never enters
# the undo-group wrapper used by DomNamespace.construct.
_READ_FRAME_SETTINGS_SCRIPT = """(function (compId) {
  var project = app.project;
  if (!project) throw new Error("After Effects has no active project");
  var comp = project.itemByID(compId);
  if (!comp) throw new Error("After Effects composition was not found: " + compId);
  if (typeof comp.numLayers !== "number" || typeof comp.frameDuration !== "number") {
    throw new Error("After Effects item is not a composition: " + compId);
  }
  return {
    bitsPerChannel: Number(project.bitsPerChannel),
    workingSpace: String(project.workingSpace || ""),
    linearizeWorkingSpace: Boolean(project.linearizeWorkingSpace),
    frameDuration: Number(comp.frameDuration),
    duration: Number(comp.duration),
    width: Number(comp.width),
    height: Number(comp.height)
  };
})(arguments[0])"""

_SAVE_FRAME_PNG_SCRIPT = """(function (compId, timeSeconds, outputPath) {
  var project = app.project;
  if (!project) throw new Error("After Effects has no active project");
  var comp = project.itemByID(compId);
  if (!comp) throw new Error("After Effects composition was not found: " + compId);
  if (typeof comp.saveFrameToPng !== "function") {
    throw new Error("After Effects CompItem.saveFrameToPng is unavailable");
  }
  var output = new File(outputPath);
  if (!output.parent.exists) throw new Error("Frame export staging directory no longer exists");
  comp.saveFrameToPng(timeSeconds, output);
})(arguments[0], arguments[1], arguments[2])"""


def _frame_timeout(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("timeout_seconds must be a finite number")
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0 or seconds > _MAX_FRAME_TIMEOUT_SECONDS:
        raise ValueError(f"timeout_seconds must be within (0, {_MAX_FRAME_TIMEOUT_SECONDS:g}]")
    return seconds


def _non_negative_frame(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("frame must be a non-negative integer")
    return value


def _composition_id(value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("composition_id must be a positive integer item ID")
    return value


def _new_png_target(value: str) -> Path:
    target = Path(value).expanduser()
    if not target.is_absolute():
        raise ValueError(f"Expected an absolute output path: {value}")
    if target.suffix.lower() != ".png":
        raise ValueError(f"Expected a .png output path: {value}")
    if not target.parent.is_dir():
        raise FileNotFoundError(f"Output directory does not exist: {target.parent}")
    if os.path.lexists(target):
        raise FileExistsError(f"Output path already exists; refusing to overwrite: {target}")
    return target


def _cleanup_frame_stage(staging: Path) -> None:
    # Removing the private directory also prevents a late native writer from
    # creating its PNG after timeout. Windows may briefly lock an open file.
    for delay in (0.02, 0.05, 0.1, 0.2, 0):
        try:
            staging.unlink(missing_ok=True)
            staging.parent.rmdir()
            return
        except OSError as exc:
            if not delay:
                logging.getLogger(__name__).warning("Could not clean up frame export: %s", exc)
                return
            time.sleep(delay)


def _host_timeout_ms(deadline: float) -> int:
    check_deadline(deadline)
    remaining = deadline - time.monotonic()
    return max(1, int(remaining * 1000))


def _frame_settings(app: Any, composition_id: int, *, deadline: float) -> dict[str, Any]:
    value = app.raw.eval_extend_script(
        _READ_FRAME_SETTINGS_SCRIPT, composition_id, timeout_ms=_host_timeout_ms(deadline)
    )
    if not isinstance(value, dict):
        raise HostScriptError("After Effects returned no frame export settings")
    try:
        bits = int(value["bitsPerChannel"])
        frame_duration = float(value["frameDuration"])
        duration = float(value["duration"])
        width = int(value["width"])
        height = int(value["height"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HostScriptError("After Effects returned invalid frame export settings") from exc
    linearize_working_space = value.get("linearizeWorkingSpace")
    if type(linearize_working_space) is not bool:
        raise HostScriptError("After Effects returned invalid linearizeWorkingSpace metadata")
    if not math.isfinite(frame_duration) or frame_duration <= 0:
        raise HostScriptError("After Effects returned an invalid composition frame duration")
    if not math.isfinite(duration) or duration <= 0:
        raise HostScriptError("After Effects returned an invalid composition duration")
    if width <= 0 or height <= 0:
        raise HostScriptError("After Effects returned invalid composition dimensions")
    return {
        "bits_per_channel": bits,
        "working_space": str(value.get("workingSpace") or ""),
        "linearize_working_space": linearize_working_space,
        "frame_duration": frame_duration,
        "duration": duration,
        "width": width,
        "height": height,
    }


def _require_supported_sdr_preview(settings: dict[str, Any]) -> None:
    if (
        settings["bits_per_channel"] == _SDR_PREVIEW_BITS_PER_CHANNEL
        and settings["working_space"] == _SDR_PREVIEW_WORKING_SPACE
        and settings["linearize_working_space"] is False
    ):
        return
    raise ValueError(
        "compensate_sdr_preview only supports the verified 32 bpc, "
        f"{_SDR_PREVIEW_WORKING_SPACE!r}, non-linearized configuration; project has "
        f"bitsPerChannel={settings['bits_per_channel']}, "
        f"workingSpace={settings['working_space']!r}, "
        f"linearizeWorkingSpace={settings['linearize_working_space']}. "
        "Omit compensate_sdr_preview to export the original PNG."
    )


def _wait_for_finished_png(path: Path, *, deadline: float, poll_interval: float) -> bytes:
    """Wait for a stable PNG end marker without repeatedly decoding the whole image."""
    previous: tuple[int, int] | None = None
    last_error: OSError | None = None
    while True:
        try:
            if png_file_looks_finished(path):
                status = path.stat()
                fingerprint = (status.st_size, status.st_mtime_ns)
                if fingerprint == previous:
                    return path.read_bytes()
                previous = fingerprint
            else:
                previous = None
        except OSError as exc:
            previous = None
            last_error = exc
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            detail = f": {last_error}" if last_error else ""
            raise TimeoutError(
                f"Timed out waiting for a complete PNG in the export staging file{detail}"
            )
        time.sleep(min(poll_interval, remaining))


def _publish_without_overwrite(staging: Path, target: Path) -> None:
    """Atomically publish a finished stage without ever replacing an existing path."""
    try:
        if _PUBLISH_WITH_WINDOWS_RENAME:
            # Windows os.rename refuses to replace an existing destination and exposes the
            # completed file atomically. POSIX rename may overwrite, so it is not used there.
            os.rename(staging, target)
        else:
            # A hard link publishes the fully written staging inode without replacing a target.
            os.link(staging, target)
    except FileExistsError:
        raise FileExistsError(
            f"Output path already exists; refusing to overwrite: {target}"
        ) from None
    except OSError as exc:
        detail = exc.strerror or str(exc)
        raise OSError(
            exc.errno, f"Atomic PNG publish without overwriting failed for {target}: {detail}"
        ) from exc


def save_frame_png(
    composition_id: int,
    frame: int,
    output_path: str,
    *,
    compensate_sdr_preview: bool = False,
    timeout_seconds: float = _DEFAULT_FRAME_TIMEOUT_SECONDS,
    app_factory=AfterEffects,
) -> dict[str, Any]:
    """Export one zero-based frame as a complete PNG; opt in only for lossy SDR preview compensation."""
    composition_id = _composition_id(composition_id)
    frame = _non_negative_frame(frame)
    if not isinstance(compensate_sdr_preview, bool):
        raise ValueError("compensate_sdr_preview must be a boolean")
    timeout = _frame_timeout(timeout_seconds)
    target = _new_png_target(output_path)
    started = time.monotonic()

    app = app_factory()
    host_deadline = started + timeout * _HOST_TOTAL_BUDGET_FRACTION
    settings = _frame_settings(app, composition_id, deadline=host_deadline)
    if compensate_sdr_preview:
        _require_supported_sdr_preview(settings)
    total_frames = settings["duration"] / settings["frame_duration"]
    nearest_frame = round(total_frames)
    if math.isclose(total_frames, nearest_frame, rel_tol=1e-9, abs_tol=1e-9):
        frame_count = nearest_frame
    else:
        frame_count = math.ceil(total_frames)
    if frame >= frame_count:
        raise ValueError(
            f"frame {frame} is outside the composition duration ({settings['duration']:g} s)"
        )
    time_seconds = frame * settings["frame_duration"]

    staging = Path(tempfile.mkdtemp(dir=target.parent, prefix=".ae3-")) / "frame.png"
    try:
        app.raw.eval_extend_script(
            _SAVE_FRAME_PNG_SCRIPT,
            composition_id,
            time_seconds,
            str(staging),
            timeout_ms=_host_timeout_ms(host_deadline),
        )
        deadline = started + timeout * _FILE_WAIT_BUDGET_FRACTION
        raw_bytes = _wait_for_finished_png(
            staging,
            deadline=deadline,
            poll_interval=_PNG_POLL_INTERVAL_SECONDS,
        )
        process_deadline = started + timeout
        expected_size = (settings["width"], settings["height"])
        clipped: bool | None = None
        if compensate_sdr_preview:
            corrected = compensate_sdr_preview_png(
                raw_bytes, deadline=process_deadline, expected_size=expected_size
            )
            info: PngInfo = corrected.info
            output_bytes = corrected.data
            clipped = corrected.highlights_clipped
        else:
            info = validate_png(raw_bytes, deadline=process_deadline, expected_size=expected_size)
            output_bytes = raw_bytes
        if (info.width, info.height) != expected_size:
            raise PngFormatError(
                f"PNG dimensions {info.width}x{info.height} do not match composition "
                f"{expected_size[0]}x{expected_size[1]}"
            )
        check_deadline(process_deadline)
        if output_bytes is not raw_bytes:
            staging.write_bytes(output_bytes)
            check_deadline(process_deadline)
        _publish_without_overwrite(staging, target)
    finally:
        _cleanup_frame_stage(staging)

    return {
        "saved": True,
        "output_path": str(target),
        "composition_id": composition_id,
        "frame": frame,
        "time_seconds": time_seconds,
        "width": info.width,
        "height": info.height,
        "bytes": len(output_bytes),
        "bits_per_channel": settings["bits_per_channel"],
        "compensated": compensate_sdr_preview,
        "highlights_clipped": clipped,
    }


__all__ = [
    "TOOL_NAMESPACE_COVERAGE",
    "configure_output_module",
    "configure_render_queue_item",
    "control_render_queue",
    "create_composition",
    "create_layer",
    "create_structure_layer",
    "duplicate_layer",
    "evaluate_extend_script",
    "get_transform_keyframes",
    "import_file",
    "inspect_composition",
    "inspect_layer",
    "inspect_project",
    "inspect_render_queue",
    "list_fonts",
    "list_project_items",
    "official_dom",
    "open_project",
    "queue_composition",
    "remove_layer",
    "save_frame_png",
    "save_project",
    "set_transform_keyframes",
    "update_layer",
    "update_layer_structure",
]
