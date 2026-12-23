from adobe.dcc_mcp import action_result
from dcc_mcp_core.skill import skill_entry

from dcc_mcp_aftereffects.operations import configure_render_queue_item


@skill_entry
def main(**kwargs):
    return action_result(
        "After Effects render queue item configured.", lambda: configure_render_queue_item(**kwargs)
    )


if __name__ == "__main__":
    from dcc_mcp_core.skill import run_main

    run_main(main)
