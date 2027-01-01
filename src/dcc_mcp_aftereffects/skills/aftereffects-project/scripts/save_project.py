from pathlib import Path

from adobe.after_effects import AfterEffects
from adobe.core.errors import AdobePythonError, HostScriptError
from adobe.dcc_mcp import adobe_error, adobe_exception, adobe_success
from dcc_mcp_core.skill import skill_entry

from dcc_mcp_aftereffects.operations import save_project as _save_project


def save_project(path: str):
    output = Path(path)
    if not output.is_absolute() or output.suffix.lower() != ".aep":
        raise HostScriptError("path must be absolute and end with .aep")
    payload = _save_project(str(output), app_factory=AfterEffects)
    return {**payload, "requested_path": str(output)}


@skill_entry
def main(path: str, **_kwargs):
    try:
        payload = save_project(path)
    except AdobePythonError as exc:
        return adobe_exception(exc, message="After Effects project save failed.")
    verified = payload.get("save_verified")
    if verified is True:
        return adobe_success("After Effects project saved and verified.", **payload)
    if verified is False:
        return adobe_error(
            "After Effects project save was not verified.",
            "After Effects reported save_verified=False; inspect project state before retrying.",
            **payload,
        )
    return adobe_error(
        "After Effects project save verification is unavailable.",
        "After Effects did not report save_verified; inspect project state before assuming it was saved.",
        **payload,
    )


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
