import hashlib
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Optional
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
    target = str(tmp_path / "intro.aep")
    comp = SimpleNamespace(name="Intro", width=1920, height=1080, duration=5.0)
    saved = SimpleNamespace(name="intro.aep", path=target, dirty=False, save_verified=True)
    project = SimpleNamespace(
        name="Demo",
        path=None,
        dirty=True,
        item_count=1,
        compositions=[comp],
        save=mock.Mock(return_value=saved),
    )
    app = SimpleNamespace(project=project, active_item=comp)
    cases = (
        (
            "inspect_project",
            (),
            {
                "project_name": "Demo",
                "path": None,
                "dirty": True,
                "item_count": 1,
                "active_item": "Intro",
            },
        ),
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
            (target,),
            {
                "name": "intro.aep",
                "path": target,
                "requested_path": target,
                "dirty": False,
                "saved": True,
                "save_verified": True,
                "save_status": "verified",
            },
        ),
    )
    for name, args, expected in cases:
        module = load_script(name)
        with mock.patch.object(module, "AfterEffects", return_value=app):
            assert getattr(module, name)(*args) == expected
    project.save.assert_called_once_with(target)


@pytest.mark.parametrize(
    ("save_verified", "dirty", "returned_path", "expect_success", "expected_status"),
    [
        (True, False, "saved.aep", True, "verified"),
        (False, True, "old.aep", False, "failed"),
        (None, None, None, False, "unknown"),
    ],
)
def test_save_project_skill_entrypoint_surfaces_verification_states(
    tmp_path, save_verified, dirty, returned_path, expect_success, expected_status
):
    requested = str(tmp_path / "target.aep")
    actual_path = str(tmp_path / returned_path) if returned_path else None
    saved = SimpleNamespace(
        name="target.aep", path=actual_path, dirty=dirty, save_verified=save_verified
    )
    project = SimpleNamespace(name="old.aep", save=mock.Mock(return_value=saved))
    app = SimpleNamespace(project=project)
    module = load_script("save_project")
    with mock.patch.object(module, "AfterEffects", return_value=app):
        result = module.main(path=requested)
    assert result["success"] is expect_success
    assert result["context"]["save_verified"] is save_verified
    assert result["context"]["saved"] is (save_verified is True)
    assert result["context"]["save_status"] == expected_status
    assert result["context"]["path"] == actual_path
    assert result["context"]["requested_path"] == requested
    if save_verified is None:
        assert "try again" not in result["prompt"].lower()
        assert "read-only" in result["prompt"].lower()


@pytest.mark.parametrize(
    ("outcome", "expected_code"),
    [
        ("readback_error", -32004),
        ("timeout", -32007),
    ],
)
def test_save_project_skill_post_dispatch_error_forbids_blind_retry(
    tmp_path, monkeypatch, outcome, expected_code
):
    from adobe.core.errors import HostScriptError
    from adobe.core.errors import TimeoutError as AdobeTimeoutError

    requested = str(tmp_path / "target.aep")
    old_path = str(tmp_path / "old.aep")
    calls = []

    class Broker:
        def capabilities(self):
            return [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": ["project"],
                        "methods": {"project": ["getActive", "save"]},
                    }
                }
            ]

        def call(self, host, namespace, method, *, args, **kwargs):
            calls.append((namespace, method, args))
            if (namespace, method) == ("project", "getActive"):
                return {"name": "old.aep", "path": old_path, "dirty": True}
            if (namespace, method) == ("project", "save"):
                if outcome == "timeout":
                    raise AdobeTimeoutError("RPC timed out")
                raise HostScriptError("app.project unavailable after save")
            raise AssertionError(f"unexpected RPC {namespace}.{method}")

    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: Broker())
    module = load_script("save_project")
    result = module.main(path=requested)

    assert calls == [("project", "getActive", ()), ("project", "save", (requested,))]
    assert result["success"] is False
    assert result["context"]["saved"] is False
    assert result["context"]["save_verified"] is None
    assert result["context"]["save_status"] == "unknown"
    assert result["context"]["name"] is None
    assert result["context"]["path"] is None
    assert result["context"]["dirty"] is None
    assert result["context"]["requested_path"] == requested
    assert result["context"]["adobepy"]["error_code"] == expected_code
    assert result["context"]["adobepy"]["retryable"] is False
    assert "try again" not in result["prompt"].lower()
    assert "do not retry" in result["prompt"].lower()
    solutions = result["context"].get("possible_solutions", [])
    assert all("retry with a longer timeout" not in s.lower() for s in solutions)


@pytest.mark.parametrize("raw_response", [None, {}])
def test_save_project_skill_empty_response_hides_stale_old_project(
    tmp_path, monkeypatch, raw_response
):
    requested = str(tmp_path / "new.aep")
    old_path = str(tmp_path / "old.aep")
    calls = []

    class Broker:
        def capabilities(self):
            return [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": ["project"],
                        "methods": {"project": ["getActive", "save"]},
                    }
                }
            ]

        def call(self, host, namespace, method, *, args, **kwargs):
            calls.append((namespace, method, args))
            if (namespace, method) == ("project", "getActive"):
                return {"name": "old.aep", "path": old_path, "dirty": True}
            if (namespace, method) == ("project", "save"):
                return raw_response
            raise AssertionError(f"unexpected RPC {namespace}.{method}")

    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: Broker())
    module = load_script("save_project")
    result = module.main(path=requested)

    assert calls == [("project", "getActive", ()), ("project", "save", (requested,))]
    assert result["success"] is False
    assert result["context"]["saved"] is False
    assert result["context"]["save_verified"] is None
    assert result["context"]["save_status"] == "unknown"
    assert result["context"]["name"] is None
    assert result["context"]["path"] is None
    assert result["context"]["dirty"] is None
    assert result["context"]["requested_path"] == requested
    assert "try again" not in result["prompt"].lower()
    assert "read-only" in result["prompt"].lower()


@pytest.mark.parametrize("failure_mode", ["relative_path", "no_active", "missing_capability"])
def test_save_project_skill_preflight_failures_are_deterministic_zero_write(
    tmp_path, monkeypatch, failure_mode
):
    calls = []
    methods = ["getActive"] if failure_mode == "missing_capability" else ["getActive", "save"]

    class Broker:
        def capabilities(self):
            return [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": ["project"],
                        "methods": {"project": methods},
                    }
                }
            ]

        def call(self, host, namespace, method, *, args, **kwargs):
            calls.append((namespace, method, args))
            if (namespace, method) == ("project", "getActive"):
                return None
            raise AssertionError(f"unexpected RPC {namespace}.{method}")

    monkeypatch.setattr("adobe.after_effects.session.BrokerClient", lambda **kw: Broker())
    module = load_script("save_project")
    target = "relative.aep" if failure_mode == "relative_path" else str(tmp_path / "target.aep")
    result = module.main(path=target)

    assert result["success"] is False
    assert "save_status" not in result["context"]
    assert all(method != "save" for _ns, method, _args in calls)


def _skill_raw_http_response(body: bytes, *, content_length: Optional[int] = None):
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


@pytest.mark.parametrize("mode", ["full", "incomplete_read", "utf8_truncated", "invalid_json"])
def test_save_project_skill_real_http_truncation_forbids_blind_retry(tmp_path, monkeypatch, mode):
    import json
    import urllib.request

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
    prefix = b'{"result": {"name": "'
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
            return _skill_raw_http_response(body, content_length=len(body))
        payload = json.loads(request.data.decode("utf-8"))
        calls.append((payload["namespace"], payload["method"], payload["args"]))
        if (payload["namespace"], payload["method"]) == ("project", "getActive"):
            body = json.dumps(
                {"result": {"name": "项目旧.aep", "path": old_path, "dirty": True}},
                ensure_ascii=False,
            ).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        if (payload["namespace"], payload["method"]) == ("project", "save"):
            if mode == "full":
                return _skill_raw_http_response(full_body, content_length=len(full_body))
            if mode == "incomplete_read":
                return _skill_raw_http_response(full_body[:10], content_length=len(full_body))
            if mode == "utf8_truncated":
                return _skill_raw_http_response(full_body[: len(prefix) + 2], content_length=None)
            return _skill_raw_http_response(b'{"result": {', content_length=12)
        raise AssertionError(f"unexpected RPC {payload['namespace']}.{payload['method']}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    module = load_script("save_project")
    result = module.main(path=target)

    assert [(ns, m) for ns, m, _ in calls] == [("project", "getActive"), ("project", "save")]
    if mode == "full":
        assert result["success"] is True
        assert result["context"]["saved"] is True
        assert result["context"]["save_status"] == "verified"
        assert result["context"]["path"] == target
        return

    assert result["success"] is False
    assert result["context"]["saved"] is False
    assert result["context"]["save_verified"] is None
    assert result["context"]["save_status"] == "unknown"
    assert result["context"]["name"] is None
    assert result["context"]["path"] is None
    assert result["context"]["dirty"] is None
    assert result["context"]["requested_path"] == target
    assert result["context"]["adobepy"]["retryable"] is False
    assert "try again" not in result["prompt"].lower()
    assert "do not retry" in result["prompt"].lower()
    assert "read-only" in result["prompt"].lower()


@pytest.mark.parametrize("mode", ["incomplete_read", "utf8_truncated"])
def test_save_project_skill_preflight_http_truncation_is_zero_save(tmp_path, monkeypatch, mode):
    import json
    import urllib.request

    target = str(tmp_path / "项目.aep")
    active_body = json.dumps(
        {"result": {"name": "项目旧.aep", "path": str(tmp_path / "项目旧.aep"), "dirty": True}},
        ensure_ascii=False,
    ).encode("utf-8")
    prefix = b'{"result": {"name": "'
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
            return _skill_raw_http_response(body, content_length=len(body))
        payload = json.loads(request.data.decode("utf-8"))
        calls.append((payload["namespace"], payload["method"], payload["args"]))
        if (payload["namespace"], payload["method"]) == ("project", "getActive"):
            if mode == "incomplete_read":
                return _skill_raw_http_response(active_body[:10], content_length=len(active_body))
            return _skill_raw_http_response(active_body[: len(prefix) + 2], content_length=None)
        raise AssertionError(f"unexpected RPC {payload['namespace']}.{payload['method']}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    module = load_script("save_project")
    result = module.main(path=target)

    assert [(ns, m) for ns, m, _ in calls] == [("project", "getActive")]
    assert result["success"] is False
    assert "save_status" not in result["context"]


class _MotionIntroQueue:
    def __init__(
        self, output_path, *, status="3019", rendering=False, write_output=True, item_index=1
    ):
        self.output_path = Path(output_path)
        self.item = SimpleNamespace(index=item_index, status=status)
        self.other_items = []
        self.rendering = rendering
        self.write_output = write_output
        self.render_calls = []

    def render(self, **kwargs):
        self.render_calls.append(kwargs)
        if self.write_output:
            self.output_path.write_bytes(b"mov")
        return self

    def get_item_by_index(self, index):
        items = list(self.other_items)
        if self.item is not None:
            items.append(self.item)
        return next((item for item in items if item.index == index), None)


def _motion_intro_stub(
    tmp_path, *, status="3019", rendering=False, write_output=True, item_index=1
):
    template = tmp_path / "template.aep"
    template.write_bytes(b"aep")
    project_path = tmp_path / "result.aep"
    output_path = tmp_path / "result.mov"
    queue = _MotionIntroQueue(
        output_path,
        status=status,
        rendering=rendering,
        write_output=write_output,
        item_index=item_index,
    )
    title = SimpleNamespace(set_keyframes=mock.Mock(), set_transform=mock.Mock())
    subtitle = SimpleNamespace(set_transform=mock.Mock())
    output_module = SimpleNamespace(set_output_path=mock.Mock())
    render_item = SimpleNamespace(
        index=item_index, output_module=mock.Mock(return_value=output_module)
    )
    composition = SimpleNamespace(
        name="Intro",
        width=480,
        height=270,
        layers=[],
        add_text_layer=mock.Mock(side_effect=[title, subtitle]),
        add_to_render_queue=mock.Mock(return_value=render_item),
    )
    project = SimpleNamespace(
        compositions=[composition],
        save=mock.Mock(),
        import_file=mock.Mock(),
        render_queue=queue,
    )
    app = SimpleNamespace(open_project=mock.Mock(return_value=project), render_queue=queue)
    return template, project_path, output_path, queue, app


@pytest.mark.parametrize("existing", [0, 1, 2])
def test_motion_intro_positions_only_new_text_layers(tmp_path, existing):
    template, project_path, output_path, _, app = _motion_intro_stub(tmp_path)
    comp = app.open_project.return_value.compositions[0]
    title, subtitle = mock.Mock(), mock.Mock()
    comp.layers = [title, subtitle][:existing]
    comp.add_text_layer.side_effect = [title, subtitle][existing:]

    module = load_script("create_motion_intro")
    with mock.patch.object(module, "AfterEffects", return_value=app):
        module.create_motion_intro(str(template), str(project_path), str(output_path))

    assert comp.add_text_layer.call_count == 2 - existing
    if existing == 0:
        title.set_transform.assert_called_once_with(position=[240, 108])
    else:
        title.set_transform.assert_not_called()
    if existing < 2:
        subtitle.set_transform.assert_called_once_with(position=[240, 162])
    else:
        subtitle.set_transform.assert_not_called()
    title.set_keyframes.assert_called_once_with(
        "scale", [{"time": 0, "value": [0, 0]}, {"time": 0.8, "value": [100, 100]}]
    )
    subtitle.set_keyframes.assert_not_called()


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
    render_item = SimpleNamespace(index=1, output_module=mock.Mock(return_value=output_module))
    background_layer = SimpleNamespace(move_to_end=mock.Mock())
    composition = SimpleNamespace(
        name="Intro",
        layers=[title, subtitle],
        add_footage_layer=mock.Mock(side_effect=[background_layer, SimpleNamespace()]),
        add_to_render_queue=mock.Mock(return_value=render_item),
    )
    project_path = tmp_path / "result.aep"
    output_path = tmp_path / "result.mov"
    queue = _MotionIntroQueue(output_path)
    project = SimpleNamespace(
        compositions=[composition],
        import_file=mock.Mock(return_value=SimpleNamespace()),
        save=mock.Mock(),
        render_queue=queue,
    )
    app = SimpleNamespace(open_project=mock.Mock(return_value=project), render_queue=queue)
    module = load_script("create_motion_intro")
    with mock.patch.object(module, "AfterEffects", return_value=app) as factory:
        result = module.create_motion_intro(
            str(template),
            str(project_path),
            str(output_path),
            footage_paths=[str(footage)],
            audio_paths=[str(music)],
        )
    factory.assert_called_once_with(timeout=600.0)
    assert queue.render_calls == [{"timeout_ms": 600_000}]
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
    render_item.output_module.assert_called_once_with(1)
    output_module.set_output_path.assert_called_once_with(str(output_path))

    output_path.unlink()
    queue.write_output = False
    with mock.patch.object(module, "AfterEffects", return_value=app):
        with pytest.raises(module.HostScriptError, match="render produced no output"):
            module.create_motion_intro(str(template), str(project_path), str(output_path))


def test_save_frame_png_entrypoint_forwards_kwargs_without_leaking_context():
    path = (
        Path(__file__).parents[1]
        / "src"
        / "dcc_mcp_aftereffects"
        / "skills"
        / "aftereffects-render"
        / "scripts"
        / "save_frame_png.py"
    )
    spec = importlib.util.spec_from_file_location("save_frame_png_script", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    operation = mock.create_autospec(
        module.save_frame_png, spec_set=True, return_value={"saved": True}
    )
    with mock.patch.object(module, "save_frame_png", operation):
        result = module.main(
            composition_id=14,
            frame=24,
            output_path="C:/renders/frame.png",
            timeout_seconds=12.5,
        )
    assert result["success"] is True
    assert result["context"] == {"saved": True}
    operation.assert_called_once_with(
        composition_id=14,
        frame=24,
        output_path="C:/renders/frame.png",
        timeout_seconds=12.5,
    )


@pytest.mark.parametrize("alias_kind", ["normalized", "hardlink"])
def test_motion_intro_rejects_project_path_that_is_template(tmp_path, alias_kind):
    template = tmp_path / "template.aep"
    original = b"template contents"
    template.write_bytes(original)
    digest = hashlib.sha256(template.read_bytes()).hexdigest()
    if alias_kind == "normalized":
        (tmp_path / "nested").mkdir()
        alias = tmp_path / "nested" / ".." / "template.aep"
    else:
        alias = tmp_path / "alias.aep"
        try:
            os.link(template, alias)
        except OSError:
            pytest.skip("hard links are unavailable on this filesystem")
    module = load_script("create_motion_intro")
    with mock.patch.object(module, "AfterEffects") as factory:
        with pytest.raises(ValueError, match="must differ from template_path"):
            module.create_motion_intro(str(template), str(alias), str(tmp_path / "out.mov"))
    factory.assert_not_called()
    assert hashlib.sha256(template.read_bytes()).hexdigest() == digest
    assert template.read_bytes() == original


def test_motion_intro_rejects_output_path_that_is_project_path(tmp_path):
    template = tmp_path / "template.aep"
    template.write_bytes(b"aep")
    shared = tmp_path / "shared.aep"
    (tmp_path / "nested").mkdir()
    module = load_script("create_motion_intro")
    with mock.patch.object(module, "AfterEffects") as factory:
        for output_path in (shared, tmp_path / "nested" / ".." / "shared.aep"):
            with pytest.raises(ValueError, match="must differ from output_path"):
                module.create_motion_intro(str(template), str(shared), str(output_path))
    factory.assert_not_called()
    assert not shared.exists()


@pytest.mark.parametrize("error_type", [PermissionError, OSError])
def test_motion_intro_propagates_file_identity_errors(tmp_path, monkeypatch, error_type):
    template = tmp_path / "template.aep"
    template.write_bytes(b"aep")

    def fail_samefile(*args, **kwargs):
        raise error_type("identity check failed")

    module = load_script("create_motion_intro")
    monkeypatch.setattr(module.os.path, "samefile", fail_samefile)
    with mock.patch.object(module, "AfterEffects") as factory:
        with pytest.raises(error_type):
            module.create_motion_intro(
                str(template), str(tmp_path / "result.aep"), str(tmp_path / "result.mov")
            )
    factory.assert_not_called()


def test_path_exists_propagates_permission_errors(tmp_path, monkeypatch):
    module = load_script("create_motion_intro")

    def fail_lstat(path):
        raise PermissionError("lstat failed")

    monkeypatch.setattr(module.os, "lstat", fail_lstat)
    with pytest.raises(PermissionError):
        module._path_exists(str(tmp_path / "out.mov"))


def test_motion_intro_rejects_existing_output_without_deleting_it(tmp_path):
    template = tmp_path / "template.aep"
    template.write_bytes(b"aep")
    output_path = tmp_path / "existing.mov"
    previous = b"previous render output"
    output_path.write_bytes(previous)
    previous_mtime = output_path.stat().st_mtime_ns
    module = load_script("create_motion_intro")
    with mock.patch.object(module, "AfterEffects") as factory:
        with pytest.raises(FileExistsError, match="already exists"):
            module.create_motion_intro(
                str(template), str(tmp_path / "result.aep"), str(output_path)
            )
    factory.assert_not_called()
    assert output_path.read_bytes() == previous
    assert output_path.stat().st_mtime_ns == previous_mtime
    assert template.read_bytes() == b"aep"


@pytest.mark.parametrize(
    ("status", "rendering"),
    [("3017", False), ("3018", False), ("3016", False), ("3019", True)],
    ids=["user-stopped", "error-stopped", "rendering", "queue-still-rendering"],
)
def test_motion_intro_rejects_incomplete_render_status(tmp_path, status, rendering):
    template, project_path, output_path, queue, app = _motion_intro_stub(
        tmp_path, status=status, rendering=rendering
    )
    module = load_script("create_motion_intro")
    with mock.patch.object(module, "AfterEffects", return_value=app):
        with pytest.raises(module.HostScriptError, match="did not finish successfully"):
            module.create_motion_intro(str(template), str(project_path), str(output_path))
    assert queue.render_calls == [{"timeout_ms": 600_000}]
    assert output_path.stat().st_size > 0


def test_motion_intro_rejects_missing_completed_render_item(tmp_path):
    template, project_path, output_path, queue, app = _motion_intro_stub(tmp_path)
    queue.item = None
    module = load_script("create_motion_intro")
    with mock.patch.object(module, "AfterEffects", return_value=app):
        with pytest.raises(module.HostScriptError, match="did not finish successfully"):
            module.create_motion_intro(str(template), str(project_path), str(output_path))


def test_motion_intro_reads_the_item_created_for_this_render(tmp_path):
    template, project_path, output_path, queue, app = _motion_intro_stub(
        tmp_path, status="3017", item_index=5
    )
    queue.other_items.append(SimpleNamespace(index=1, status="3019"))
    module = load_script("create_motion_intro")
    with mock.patch.object(module, "AfterEffects", return_value=app):
        with pytest.raises(module.HostScriptError, match="item 5 status='3017'"):
            module.create_motion_intro(str(template), str(project_path), str(output_path))
    assert queue.render_calls == [{"timeout_ms": 600_000}]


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
            "aftereffects-layers/scripts/get_transform_keyframes.py",
            "get_transform_keyframes",
            {"composition_id": 1, "layer_id": 10, "property_name": "opacity"},
        ),
        (
            "aftereffects-layers/scripts/set_transform_keyframes.py",
            "set_transform_keyframes",
            {
                "composition_id": 1,
                "layer_id": 10,
                "property_name": "opacity",
                "keyframes": [{"time": 0, "outEase": {"influence": 65}}],
            },
        ),
        (
            "aftereffects-layers/scripts/create_structure_layer.py",
            "create_structure_layer",
            {"composition_id": 15, "layer_type": "null", "duration": 3},
        ),
        (
            "aftereffects-layers/scripts/update_layer_structure.py",
            "update_layer_structure",
            {"composition_id": 15, "layer_id": 25, "parent_id": None},
        ),
        (
            "aftereffects-layers/scripts/duplicate_layer.py",
            "duplicate_layer",
            {"composition_id": 15, "layer_id": 25},
        ),
        (
            "aftereffects-layers/scripts/remove_layer.py",
            "remove_layer",
            {"composition_id": 15, "layer_id": 25},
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


@pytest.mark.parametrize(
    ("rel_path", "method", "kwargs"),
    [
        (
            "aftereffects-layers/scripts/update_layer_structure.py",
            "updateLayer",
            {"composition_id": 7, "layer_id": 31, "enabled": False},
        ),
        (
            "aftereffects-layers/scripts/duplicate_layer.py",
            "duplicate",
            {"composition_id": 7, "layer_id": 31},
        ),
        (
            "aftereffects-layers/scripts/remove_layer.py",
            "remove",
            {"composition_id": 7, "layer_id": 31},
        ),
    ],
)
def test_m1b_skill_post_dispatch_http_truncation_forbids_blind_retry(
    tmp_path, monkeypatch, rel_path, method, kwargs
):
    import json
    import urllib.request

    project_path = str(tmp_path / "shot.aep")
    comp = {"id": 7, "index": 1, "name": "Main", "frameRate": 24.0, "numLayers": 1}
    layer = {
        "id": 31,
        "compId": 7,
        "index": 1,
        "name": "Layer",
        "layerType": "shapelayer",
        "enabled": True,
        "locked": False,
    }
    full_body = json.dumps({"result": {**layer, "enabled": False}}).encode("utf-8")
    calls = []

    def fake_urlopen(request, timeout=None):
        if request.full_url.endswith("/v1/capabilities"):
            caps = [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": ["project", "layer"],
                        "methods": {
                            "project": ["getActive", "getCompositions"],
                            "layer": ["getById", "getLayers", method],
                        },
                    }
                }
            ]
            body = json.dumps(caps).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        payload = json.loads(request.data.decode("utf-8"))
        calls.append((payload["namespace"], payload["method"]))
        key = (payload["namespace"], payload["method"])
        if key == ("project", "getActive"):
            body = json.dumps({"result": {"name": "shot.aep", "path": project_path}}).encode(
                "utf-8"
            )
            return _skill_raw_http_response(body, content_length=len(body))
        if key == ("project", "getCompositions"):
            body = json.dumps({"result": [comp]}).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        if key == ("layer", "getById"):
            body = json.dumps({"result": layer}).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        if key == ("layer", "getLayers"):
            body = json.dumps({"result": [layer]}).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        if key == ("layer", method):
            return _skill_raw_http_response(full_body[:10], content_length=len(full_body))
        raise AssertionError(f"unexpected RPC {key}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    spec = importlib.util.spec_from_file_location("m1b_skill_test", SKILLS_ROOT / rel_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.main(expected_project_path=project_path, **kwargs)

    assert [m for ns, m in calls if m == method] == [method]
    assert result["success"] is False
    assert result["context"]["write_dispatched"] is True
    assert result["context"]["adobepy"]["retryable"] is False
    assert "do not retry" in result["prompt"].lower()
    assert "try again" not in result["prompt"].lower()
    assert "read-only" in result["prompt"].lower()


@pytest.mark.parametrize(
    ("rel_path", "method", "kwargs", "corrupt_stage"),
    [
        (
            "aftereffects-layers/scripts/update_layer_structure.py",
            "updateLayer",
            {"composition_id": 7, "layer_id": 31, "enabled": False},
            "write_null",
        ),
        (
            "aftereffects-layers/scripts/update_layer_structure.py",
            "updateLayer",
            {"composition_id": 7, "layer_id": 31, "enabled": False},
            "readback_true",
        ),
        (
            "aftereffects-layers/scripts/update_layer_structure.py",
            "updateLayer",
            {"composition_id": 7, "layer_id": 31, "enabled": False},
            "readback_bad_in_point",
        ),
        (
            "aftereffects-layers/scripts/update_layer_structure.py",
            "updateLayer",
            {"composition_id": 7, "layer_id": 31, "enabled": False},
            "readback_overflow",
        ),
        (
            "aftereffects-layers/scripts/duplicate_layer.py",
            "duplicate",
            {"composition_id": 7, "layer_id": 31},
            "write_null",
        ),
        (
            "aftereffects-layers/scripts/duplicate_layer.py",
            "duplicate",
            {"composition_id": 7, "layer_id": 31},
            "readback_bad_index",
        ),
        (
            "aftereffects-layers/scripts/duplicate_layer.py",
            "duplicate",
            {"composition_id": 7, "layer_id": 31},
            "readback_overflow",
        ),
        (
            "aftereffects-layers/scripts/remove_layer.py",
            "remove",
            {"composition_id": 7, "layer_id": 31},
            "readback_getlayers_null",
        ),
        (
            "aftereffects-layers/scripts/remove_layer.py",
            "remove",
            {"composition_id": 7, "layer_id": 31},
            "readback_overflow",
        ),
    ],
)
def test_m1b_skill_corrupt_post_write_response_preserves_context(
    tmp_path, monkeypatch, rel_path, method, kwargs, corrupt_stage
):
    import json
    import urllib.request

    project_path = str(tmp_path / "shot.aep")
    comp = {"id": 7, "index": 1, "name": "Main", "frameRate": 24.0, "numLayers": 1}
    layer = {
        "id": 31,
        "compId": 7,
        "index": 1,
        "name": "Layer",
        "layerType": "shapelayer",
        "enabled": True,
        "locked": False,
        "inPoint": 0.0,
    }
    copy_layer = {**layer, "id": 62, "index": 1}
    calls = []
    get_by_id_calls = 0
    get_layers_calls = 0
    huge_int = "1" + ("0" * 400)

    def fake_urlopen(request, timeout=None):
        nonlocal get_by_id_calls, get_layers_calls
        if request.full_url.endswith("/v1/capabilities"):
            caps = [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": ["project", "layer"],
                        "methods": {
                            "project": ["getActive", "getCompositions"],
                            "layer": ["getById", "getLayers", method],
                        },
                    }
                }
            ]
            body = json.dumps(caps).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        payload = json.loads(request.data.decode("utf-8"))
        key = (payload["namespace"], payload["method"])
        calls.append(key)
        if key == ("project", "getActive"):
            body = json.dumps({"result": {"name": "shot.aep", "path": project_path}}).encode(
                "utf-8"
            )
            return _skill_raw_http_response(body, content_length=len(body))
        if key == ("project", "getCompositions"):
            count = 0 if (method == "remove" and get_layers_calls >= 1) else 1
            body = json.dumps({"result": [{**comp, "numLayers": count}]}).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        if key == ("layer", "getById"):
            get_by_id_calls += 1
            if get_by_id_calls == 1:
                body = json.dumps({"result": layer}).encode("utf-8")
            elif corrupt_stage == "readback_true":
                body = b'{"result": true}'
            elif corrupt_stage == "readback_bad_in_point":
                body = json.dumps({"result": {**layer, "enabled": False, "inPoint": "bad"}}).encode(
                    "utf-8"
                )
            elif corrupt_stage == "readback_overflow":
                base = copy_layer if method == "duplicate" else {**layer, "enabled": False}
                body = (
                    json.dumps({"result": base})
                    .encode("utf-8")
                    .replace(b'"inPoint": 0.0', f'"inPoint": {huge_int}'.encode("ascii"))
                )
            else:
                body = json.dumps({"result": {**copy_layer, "index": "bad"}}).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        if key == ("layer", "getLayers"):
            get_layers_calls += 1
            if get_layers_calls == 1:
                body = json.dumps({"result": [layer]}).encode("utf-8")
            elif corrupt_stage == "readback_overflow":
                raise OverflowError("simulated overflow during post-remove readback")
            else:
                body = b'{"result": [null]}'
            return _skill_raw_http_response(body, content_length=len(body))
        if key == ("layer", method):
            if corrupt_stage == "write_null":
                body = b"null"
            elif method == "updateLayer":
                body = json.dumps({"result": {**layer, "enabled": False}}).encode("utf-8")
            elif method == "duplicate":
                body = json.dumps({"result": copy_layer}).encode("utf-8")
            else:
                body = b'{"result": true}'
            return _skill_raw_http_response(body, content_length=len(body))
        raise AssertionError(f"unexpected RPC {key}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    spec = importlib.util.spec_from_file_location("m1b_corrupt_test", SKILLS_ROOT / rel_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.main(expected_project_path=project_path, **kwargs)

    assert [m for ns, m in calls if m == method] == [method]
    assert result["success"] is False
    assert result["context"]["write_dispatched"] is True
    assert result["context"]["composition_id"] == 7
    assert result["context"]["adobepy"]["retryable"] is False
    assert "do not retry" in result["prompt"].lower()
    assert "try again" not in result["prompt"].lower()
    if method == "duplicate":
        assert result["context"]["source_layer_id"] == 31
        assert result["context"]["previous_layer_ids"] == [31]
    else:
        assert result["context"]["layer_id"] == 31


@pytest.mark.parametrize(
    ("rel_path", "method", "kwargs", "raw_locked"),
    [
        (
            "aftereffects-layers/scripts/update_layer_structure.py",
            "updateLayer",
            {"composition_id": 7, "layer_id": 31, "enabled": False},
            "false",
        ),
        (
            "aftereffects-layers/scripts/update_layer_structure.py",
            "updateLayer",
            {"composition_id": 7, "layer_id": 31, "enabled": False},
            0,
        ),
        (
            "aftereffects-layers/scripts/remove_layer.py",
            "remove",
            {"composition_id": 7, "layer_id": 31},
            "false",
        ),
        (
            "aftereffects-layers/scripts/remove_layer.py",
            "remove",
            {"composition_id": 7, "layer_id": 31},
            0,
        ),
    ],
)
def test_m1b_skill_coercible_locked_values_are_zero_write(
    tmp_path, monkeypatch, rel_path, method, kwargs, raw_locked
):
    import json
    import urllib.request

    project_path = str(tmp_path / "shot.aep")
    comp = {"id": 7, "index": 1, "name": "Main", "frameRate": 24.0, "numLayers": 1}
    layer = {
        "id": 31,
        "compId": 7,
        "index": 1,
        "name": "Layer",
        "layerType": "shapelayer",
        "enabled": True,
        "locked": raw_locked,
    }
    calls = []

    def fake_urlopen(request, timeout=None):
        if request.full_url.endswith("/v1/capabilities"):
            caps = [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": ["project", "layer"],
                        "methods": {
                            "project": ["getActive", "getCompositions"],
                            "layer": ["getById", "getLayers", method],
                        },
                    }
                }
            ]
            body = json.dumps(caps).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        payload = json.loads(request.data.decode("utf-8"))
        key = (payload["namespace"], payload["method"])
        calls.append(key)
        if key == ("project", "getActive"):
            body = json.dumps({"result": {"name": "shot.aep", "path": project_path}}).encode(
                "utf-8"
            )
        elif key == ("project", "getCompositions"):
            body = json.dumps({"result": [comp]}).encode("utf-8")
        elif key == ("layer", "getById"):
            body = json.dumps({"result": layer}).encode("utf-8")
        elif key == ("layer", "getLayers"):
            body = json.dumps({"result": [layer]}).encode("utf-8")
        else:
            raise AssertionError(f"unexpected write RPC {key}")
        return _skill_raw_http_response(body, content_length=len(body))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    spec = importlib.util.spec_from_file_location("m1b_locked_test", SKILLS_ROOT / rel_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.main(expected_project_path=project_path, **kwargs)

    assert all(m != method for _ns, m in calls)
    assert result["success"] is False
    assert "lock" in result["_meta"]["dcc.error"]["message"].lower()


@pytest.mark.parametrize(
    ("stage", "bad_count"),
    [
        ("before", True),
        ("before", "1"),
        ("before", 1.5),
        ("after", False),
        ("after", "0"),
        ("after", 0.5),
    ],
)
def test_remove_layer_skill_rejects_coercible_raw_num_layers(
    tmp_path, monkeypatch, stage, bad_count
):
    import json
    import urllib.request

    project_path = str(tmp_path / "shot.aep")
    layer = {
        "id": 31,
        "compId": 7,
        "index": 1,
        "name": "Layer",
        "layerType": "shapelayer",
        "enabled": True,
        "locked": False,
    }
    calls = []
    comp_reads = 0

    def fake_urlopen(request, timeout=None):
        nonlocal comp_reads
        if request.full_url.endswith("/v1/capabilities"):
            caps = [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": ["project", "layer"],
                        "methods": {
                            "project": ["getActive", "getCompositions"],
                            "layer": ["getById", "getLayers", "remove"],
                        },
                    }
                }
            ]
            body = json.dumps(caps).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        payload = json.loads(request.data.decode("utf-8"))
        key = (payload["namespace"], payload["method"])
        calls.append(key)
        if key == ("project", "getActive"):
            body = json.dumps({"result": {"name": "shot.aep", "path": project_path}}).encode(
                "utf-8"
            )
        elif key == ("project", "getCompositions"):
            comp_reads += 1
            count = bad_count if (stage == "before" or comp_reads >= 2) else 1
            body = json.dumps(
                {
                    "result": [
                        {"id": 7, "index": 1, "name": "Main", "frameRate": 24.0, "numLayers": count}
                    ]
                }
            ).encode("utf-8")
        elif key == ("layer", "getById"):
            body = json.dumps({"result": layer}).encode("utf-8")
        elif key == ("layer", "getLayers"):
            body = json.dumps({"result": [layer] if comp_reads == 1 else []}).encode("utf-8")
        elif key == ("layer", "remove"):
            body = b'{"result": true}'
        else:
            raise AssertionError(f"unexpected RPC {key}")
        return _skill_raw_http_response(body, content_length=len(body))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    spec = importlib.util.spec_from_file_location(
        "m1b_count_test", SKILLS_ROOT / "aftereffects-layers/scripts/remove_layer.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.main(composition_id=7, layer_id=31, expected_project_path=project_path)

    assert result["success"] is False
    if stage == "before":
        assert all(m != "remove" for _ns, m in calls)
        assert "layer count" in result["_meta"]["dcc.error"]["message"].lower()
    else:
        assert [m for _ns, m in calls if m == "remove"] == ["remove"]
        assert result["context"]["write_dispatched"] is True
        assert result["context"]["layer_id"] == 31
        assert result["context"]["adobepy"]["retryable"] is False
        assert "do not retry" in result["prompt"].lower()
        assert "try again" not in result["prompt"].lower()


@pytest.mark.parametrize(
    ("rel_path", "method", "kwargs"),
    [
        (
            "aftereffects-layers/scripts/update_layer_structure.py",
            "updateLayer",
            {"composition_id": 7, "layer_id": 31, "enabled": False},
        ),
        (
            "aftereffects-layers/scripts/duplicate_layer.py",
            "duplicate",
            {"composition_id": 7, "layer_id": 31},
        ),
        (
            "aftereffects-layers/scripts/remove_layer.py",
            "remove",
            {"composition_id": 7, "layer_id": 31},
        ),
    ],
)
def test_m1b_skill_preflight_wrong_project_is_zero_write(
    tmp_path, monkeypatch, rel_path, method, kwargs
):
    import json
    import urllib.request

    expected = str(tmp_path / "expected.aep")
    actual = str(tmp_path / "other.aep")
    calls = []

    def fake_urlopen(request, timeout=None):
        if request.full_url.endswith("/v1/capabilities"):
            caps = [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": ["project", "layer"],
                        "methods": {"project": ["getActive"], "layer": [method]},
                    }
                }
            ]
            body = json.dumps(caps).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        payload = json.loads(request.data.decode("utf-8"))
        calls.append((payload["namespace"], payload["method"]))
        body = json.dumps({"result": {"name": "other.aep", "path": actual}}).encode("utf-8")
        return _skill_raw_http_response(body, content_length=len(body))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    spec = importlib.util.spec_from_file_location("m1b_preflight_test", SKILLS_ROOT / rel_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.main(expected_project_path=expected, **kwargs)

    assert calls == [("project", "getActive")]
    assert result["success"] is False
    assert result["error"] == "HostScriptError"
    assert "path mismatch" in result["_meta"]["dcc.error"]["message"].lower()


@pytest.mark.parametrize(
    ("field", "expected", "raw_readback"),
    [
        ("enabled", False, 0),
        ("enabled", False, "false"),
        ("enabled", True, 1),
        ("enabled", True, "true"),
        ("locked", False, 0),
        ("locked", False, "false"),
        ("locked", True, 1),
        ("locked", True, "true"),
    ],
)
def test_update_layer_structure_skill_rejects_coercible_raw_switch_readback(
    tmp_path, monkeypatch, field, expected, raw_readback
):
    import json
    import urllib.request

    project_path = str(tmp_path / "shot.aep")
    comp = {"id": 7, "index": 1, "name": "Main", "frameRate": 24.0, "numLayers": 1}
    before = {
        "id": 31,
        "compId": 7,
        "index": 1,
        "name": "Layer",
        "layerType": "shapelayer",
        "enabled": False if (field == "enabled" and expected is True) else True,
        "locked": True if (field == "locked" and expected is False) else False,
    }
    after = {**before, field: raw_readback}
    calls = []
    get_by_id_calls = 0

    def fake_urlopen(request, timeout=None):
        nonlocal get_by_id_calls
        if request.full_url.endswith("/v1/capabilities"):
            caps = [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": ["project", "layer"],
                        "methods": {
                            "project": ["getActive", "getCompositions"],
                            "layer": ["getById", "updateLayer"],
                        },
                    }
                }
            ]
            body = json.dumps(caps).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        payload = json.loads(request.data.decode("utf-8"))
        key = (payload["namespace"], payload["method"])
        calls.append(key)
        if key == ("project", "getActive"):
            body = json.dumps({"result": {"name": "shot.aep", "path": project_path}}).encode(
                "utf-8"
            )
        elif key == ("project", "getCompositions"):
            body = json.dumps({"result": [comp]}).encode("utf-8")
        elif key == ("layer", "getById"):
            get_by_id_calls += 1
            body = json.dumps({"result": before if get_by_id_calls == 1 else after}).encode("utf-8")
        elif key == ("layer", "updateLayer"):
            body = json.dumps({"result": {**before, field: expected}}).encode("utf-8")
        else:
            raise AssertionError(f"unexpected RPC {key}")
        return _skill_raw_http_response(body, content_length=len(body))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    spec = importlib.util.spec_from_file_location(
        "m1b_switch_readback_test",
        SKILLS_ROOT / "aftereffects-layers/scripts/update_layer_structure.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.main(
        composition_id=7,
        layer_id=31,
        expected_project_path=project_path,
        **{field: expected},
    )

    assert [m for _ns, m in calls if m == "updateLayer"] == ["updateLayer"]
    assert result["success"] is False
    assert result["context"]["composition_id"] == 7
    assert result["context"]["layer_id"] == 31
    assert result["context"]["write_dispatched"] is True
    assert result["context"]["adobepy"]["retryable"] is False
    assert "readback mismatch" in result["_meta"]["dcc.error"]["message"].lower()
    assert "do not retry" in result["prompt"].lower()
    assert "read-only" in result["prompt"].lower()
    assert "try again" not in result["prompt"].lower()


@pytest.mark.parametrize(
    ("before_switches", "updates"),
    [
        ({"enabled": True, "locked": False}, {"enabled": False, "locked": True}),
        ({"enabled": False, "locked": True}, {"enabled": True, "locked": False}),
    ],
)
def test_update_layer_structure_skill_accepts_strict_boolean_switches(
    tmp_path, monkeypatch, before_switches, updates
):
    import json
    import urllib.request

    project_path = str(tmp_path / "shot.aep")
    comp = {"id": 7, "index": 1, "name": "Main", "frameRate": 24.0, "numLayers": 1}
    before = {
        "id": 31,
        "compId": 7,
        "index": 1,
        "name": "Layer",
        "layerType": "shapelayer",
        **before_switches,
    }
    after = {**before, **updates}
    calls = []
    get_by_id_calls = 0

    def fake_urlopen(request, timeout=None):
        nonlocal get_by_id_calls
        if request.full_url.endswith("/v1/capabilities"):
            caps = [
                {
                    "capabilities": {
                        "host": "after-effects",
                        "namespaces": ["project", "layer"],
                        "methods": {
                            "project": ["getActive", "getCompositions"],
                            "layer": ["getById", "updateLayer"],
                        },
                    }
                }
            ]
            body = json.dumps(caps).encode("utf-8")
            return _skill_raw_http_response(body, content_length=len(body))
        payload = json.loads(request.data.decode("utf-8"))
        key = (payload["namespace"], payload["method"])
        calls.append(key)
        if key == ("project", "getActive"):
            body = json.dumps({"result": {"name": "shot.aep", "path": project_path}}).encode(
                "utf-8"
            )
        elif key == ("project", "getCompositions"):
            body = json.dumps({"result": [comp]}).encode("utf-8")
        elif key == ("layer", "getById"):
            get_by_id_calls += 1
            body = json.dumps({"result": before if get_by_id_calls == 1 else after}).encode("utf-8")
        elif key == ("layer", "updateLayer"):
            body = json.dumps({"result": after}).encode("utf-8")
        else:
            raise AssertionError(f"unexpected RPC {key}")
        return _skill_raw_http_response(body, content_length=len(body))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    spec = importlib.util.spec_from_file_location(
        "m1b_switch_ok_test",
        SKILLS_ROOT / "aftereffects-layers/scripts/update_layer_structure.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    result = module.main(
        composition_id=7,
        layer_id=31,
        expected_project_path=project_path,
        **updates,
    )

    assert [m for _ns, m in calls if m == "updateLayer"] == ["updateLayer"]
    assert result["success"] is True
    assert result["context"]["updated"] is True
    for key, value in updates.items():
        assert result["context"]["layer"][key] is value
