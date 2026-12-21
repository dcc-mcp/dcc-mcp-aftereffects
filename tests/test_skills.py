import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

SCRIPTS = (
    Path(__file__).parents[1]
    / "src"
    / "dcc_mcp_aftereffects"
    / "skills"
    / "aftereffects-project"
    / "scripts"
)


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_project_skills_use_typed_aftereffects_facade(tmp_path):
    comp = SimpleNamespace(name="Intro", width=1920, height=1080, duration=5.0)
    project = SimpleNamespace(name="Demo", item_count=1, compositions=[comp], save=mock.Mock())
    app = SimpleNamespace(project=project, active_item=comp)
    cases = (
        ("inspect_project", (), {"project_name": "Demo", "item_count": 1, "active_item": "Intro"}),
        (
            "list_compositions",
            (),
            {
                "compositions": [{"name": "Intro", "width": 1920, "height": 1080, "duration": 5.0}],
                "composition_count": 1,
            },
        ),
        (
            "save_project",
            (str(tmp_path / "intro.aep"),),
            {"path": str(tmp_path / "intro.aep"), "saved": True},
        ),
    )
    for name, args, expected in cases:
        module = load_script(name)
        with mock.patch.object(module, "AfterEffects", return_value=app):
            assert getattr(module, name)(*args) == expected
    project.save.assert_called_once_with(str(tmp_path / "intro.aep"))


def test_motion_intro_uses_typed_template_workflow(tmp_path):
    template = tmp_path / "template.aep"
    footage = tmp_path / "background.mp4"
    music = tmp_path / "music.mp3"
    template.write_bytes(b"aep")
    footage.write_bytes(b"mp4")
    music.write_bytes(b"mp3")
    title = SimpleNamespace(
        source_text=object(), set_source_text=mock.Mock(), set_keyframes=mock.Mock()
    )
    subtitle = SimpleNamespace(source_text=object(), set_source_text=mock.Mock())
    output_module = SimpleNamespace(set_output_path=mock.Mock())
    render_item = SimpleNamespace(output_module=mock.Mock(return_value=output_module))
    background_layer = SimpleNamespace(move_to_end=mock.Mock())
    composition = SimpleNamespace(
        name="Intro",
        layers=[title, subtitle],
        add_footage_layer=mock.Mock(side_effect=[background_layer, SimpleNamespace()]),
        add_to_render_queue=mock.Mock(return_value=render_item),
    )
    project_path = tmp_path / "result.aep"
    output_path = tmp_path / "result.mov"
    render_queue = SimpleNamespace(
        render=mock.Mock(side_effect=lambda: output_path.write_bytes(b"mov"))
    )
    project = SimpleNamespace(
        compositions=[composition],
        import_file=mock.Mock(return_value=SimpleNamespace()),
        save=mock.Mock(),
        render_queue=render_queue,
    )
    app = SimpleNamespace(open_project=mock.Mock(return_value=project))
    module = load_script("create_motion_intro")
    with mock.patch.object(module, "AfterEffects", return_value=app):
        result = module.create_motion_intro(
            str(template),
            str(project_path),
            str(output_path),
            footage_paths=[str(footage)],
            audio_paths=[str(music)],
        )
    assert result["rendered"] is True
    title.set_source_text.assert_called_once_with("DCC-MCP")
    subtitle.set_source_text.assert_called_once()
    title.set_keyframes.assert_called_once()
    assert result["footage_count"] == 1
    assert result["audio_count"] == 1
    assert result["output_size_bytes"] == 3
    assert project.import_file.call_args_list == [mock.call(str(footage)), mock.call(str(music))]
    background_layer.move_to_end.assert_called_once_with()
    project.save.assert_called_once_with(str(project_path))
    render_queue.render.assert_called_once()

    output_path.unlink()
    render_queue.render.side_effect = None
    with mock.patch.object(module, "AfterEffects", return_value=app):
        with pytest.raises(module.HostScriptError, match="render produced no output"):
            module.create_motion_intro(str(template), str(project_path), str(output_path))


SKILLS_ROOT = Path(__file__).parents[1] / "src" / "dcc_mcp_aftereffects" / "skills"


@pytest.mark.parametrize(
    ("rel_path", "operation_name", "kwargs"),
    [
        (
            "aftereffects-advanced/scripts/evaluate_extend_script.py",
            "evaluate_extend_script",
            {"source": "return 1;"},
        ),
        (
            "aftereffects-advanced/scripts/official_dom.py",
            "official_dom",
            {"operation": "root"},
        ),
        (
            "aftereffects-layers/scripts/create_layer.py",
            "create_layer",
            {"layer_type": "text", "text": "Hello"},
        ),
        (
            "aftereffects-layers/scripts/inspect_composition.py",
            "inspect_composition",
            {"composition": "Intro"},
        ),
        (
            "aftereffects-layers/scripts/inspect_layer.py",
            "inspect_layer",
            {"composition": "Intro", "layer": "Title"},
        ),
        (
            "aftereffects-layers/scripts/update_layer.py",
            "update_layer",
            {"composition": "Intro", "layer": "Title", "text": "Updated"},
        ),
        (
            "aftereffects-project/scripts/create_composition.py",
            "create_composition",
            {"name": "Intro", "width": 1280, "height": 720, "duration": 2.0, "frame_rate": 24.0},
        ),
        (
            "aftereffects-project/scripts/create_motion_intro.py",
            "create_motion_intro",
            {"template_path": "a.aep", "project_path": "b.aep", "output_path": "c.mov"},
        ),
        (
            "aftereffects-project/scripts/import_file.py",
            "import_file",
            {"path": "clip.mov"},
        ),
        (
            "aftereffects-project/scripts/list_project_items.py",
            "list_project_items",
            {"kind": "composition"},
        ),
        (
            "aftereffects-project/scripts/open_project.py",
            "open_project",
            {"path": "demo.aep"},
        ),
        (
            "aftereffects-render/scripts/configure_output_module.py",
            "configure_output_module",
            {"item_index": 1, "output_path": "out.mov"},
        ),
        (
            "aftereffects-render/scripts/configure_render_queue_item.py",
            "configure_render_queue_item",
            {"index": 1, "render": True},
        ),
        (
            "aftereffects-render/scripts/control_render_queue.py",
            "control_render_queue",
            {"operation": "stop"},
        ),
        (
            "aftereffects-render/scripts/inspect_render_queue.py",
            "inspect_render_queue",
            {},
        ),
        (
            "aftereffects-render/scripts/queue_composition.py",
            "queue_composition",
            {"composition": "Intro"},
        ),
    ],
)
def test_skill_entrypoints_forward_kwargs_to_operation(rel_path, operation_name, kwargs):
    spec = importlib.util.spec_from_file_location(
        operation_name + "_script", SKILLS_ROOT / rel_path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    operation = mock.create_autospec(
        getattr(module, operation_name), spec_set=True, return_value={"ok": True}
    )
    with mock.patch.object(module, operation_name, operation):
        result = module.main(**kwargs)
    assert result["success"] is True
    assert result["context"] == {"ok": True}
    operation.assert_called_once_with(**kwargs)
