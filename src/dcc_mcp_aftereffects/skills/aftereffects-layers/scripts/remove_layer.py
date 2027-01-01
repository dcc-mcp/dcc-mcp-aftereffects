from adobe.core.errors import AdobePythonError
from adobe.dcc_mcp import adobe_error_context, adobe_exception, adobe_success
from dcc_mcp_core.skill import skill_entry

from dcc_mcp_aftereffects.operations import remove_layer

_WRITE_DISPATCHED_PROMPT = (
    "Do not retry remove_layer blindly; the removal request may already have been "
    "dispatched. Inspect the composition layer IDs read-only before deciding whether to retry."
)
_WRITE_DISPATCHED_SOLUTIONS = [
    "Run inspect_composition (read-only) to verify whether the target layer_id still exists."
]


@skill_entry
def main(**kwargs):
    try:
        payload = remove_layer(**kwargs)
    except AdobePythonError as exc:
        if isinstance(exc.data, dict) and exc.data.get("write_dispatched") is True:
            diagnostics = {**adobe_error_context(exc), "retryable": False}
            return adobe_exception(
                exc,
                message="After Effects layer removal failed after dispatch.",
                prompt=_WRITE_DISPATCHED_PROMPT,
                possible_solutions=_WRITE_DISPATCHED_SOLUTIONS,
                include_traceback=False,
                adobepy=diagnostics,
                **exc.data,
            )
        return adobe_exception(
            exc,
            message="After Effects layer removal failed.",
            include_traceback=False,
        )
    return adobe_success("After Effects layer removed.", **payload)


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
