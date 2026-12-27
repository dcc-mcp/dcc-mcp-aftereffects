from adobe.dcc_mcp import action_result
from dcc_mcp_core.skill import skill_entry

from dcc_mcp_aftereffects.operations import update_layer_structure


@skill_entry
def main(**kwargs):
    return action_result(
        "After Effects layer structure updated.", lambda: update_layer_structure(**kwargs)
    )


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
