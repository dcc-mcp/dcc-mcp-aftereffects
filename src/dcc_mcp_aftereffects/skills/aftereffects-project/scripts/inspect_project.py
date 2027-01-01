from adobe.after_effects import AfterEffects
from adobe.core.errors import HostScriptError
from adobe.dcc_mcp import action_result
from dcc_mcp_core.skill import skill_entry

from dcc_mcp_aftereffects.operations import (
    _optional_bool_attr,
    _optional_str_attr,
    _require_method_if_supported,
)


def inspect_project():
    app = AfterEffects()
    _require_method_if_supported(app, "project", "getActive")
    _require_method_if_supported(app, "project", "getActiveItem")
    project = app.project
    if project is None:
        raise HostScriptError("After Effects has no active project")
    active = app.active_item
    return {
        "project_name": project.name,
        "path": _optional_str_attr(project, "path"),
        "dirty": _optional_bool_attr(project, "dirty"),
        "item_count": project.item_count,
        "active_item": active.name if active else None,
    }


@skill_entry
def main(**_kwargs):
    return action_result("After Effects project inspected.", inspect_project)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
