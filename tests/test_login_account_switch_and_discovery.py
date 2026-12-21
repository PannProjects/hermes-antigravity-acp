"""Tests for re-login account switch, post-login model/effort discovery, and Parked setup_status."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_DIR = ROOT / "hermes-plugin" / "antigravity-acp"
LOGIN_PATH = PLUGIN_DIR / "login.py"


def _load_login_module():
    spec = importlib.util.spec_from_file_location("test_login_switch_driver", LOGIN_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_plugin_package(monkeypatch):
    registered = []

    class FakeProviderProfile:
        def __init__(self, **kwargs):
            for key, value in kwargs.items():
                setattr(self, key, value)

    providers_mod = types.ModuleType("providers")
    providers_mod.register_provider = lambda profile: registered.append(profile)
    providers_mod.list_providers = lambda: list(registered)
    providers_base = types.ModuleType("providers.base")
    providers_base.ProviderProfile = FakeProviderProfile
    monkeypatch.setitem(sys.modules, "providers", providers_mod)
    monkeypatch.setitem(sys.modules, "providers.base", providers_base)

    pkg_name = "_test_agy_login_switch_pkg"
    for name in list(sys.modules):
        if name == pkg_name or name.startswith(pkg_name + "."):
            monkeypatch.delitem(sys.modules, name, raising=False)

    spec = importlib.util.spec_from_file_location(
        pkg_name,
        PLUGIN_DIR / "__init__.py",
        submodule_search_locations=[str(PLUGIN_DIR)],
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, pkg_name, mod)
    spec.loader.exec_module(mod)
    return mod, registered


def test_summarize_account_models_groups_efforts_and_filters_disabled():
    login = _load_login_module()
    summary = login._summarize_account_models(
        {
            "models": {
                "currentModelId": "fake-model-a-medium",
                "availableModels": [
                    {"modelId": "fake-model-a-low", "name": "Fake Model A (Low)"},
                    {"modelId": "fake-model-a-medium", "name": "Fake Model A (Medium)"},
                    {"modelId": "fake-model-a-high", "name": "Fake Model A (High)"},
                    {"modelId": "fake-model-a-xhigh", "name": "Fake Model A (XHigh)"},
                    {"modelId": "fake-model-b", "name": "Fake Model B"},
                    {
                        "modelId": "fake-model-disabled",
                        "name": "Disabled",
                        "_meta": {"copilotEnablement": "disabled"},
                    },
                ],
            },
            "configOptions": [
                {
                    "id": "thought_level",
                    "options": [{"value": "low"}, {"value": "high"}],
                }
            ],
        }
    )
    assert summary["current_model"] == "fake-model-a-medium"
    assert summary["raw_count"] == 5
    models = {m["id"]: m for m in summary["models"]}
    assert set(models) == {"fake-model-a", "fake-model-b"}
    assert models["fake-model-a"]["label"] == "Fake Model A"
    assert models["fake-model-a"]["efforts"] == ["low", "medium", "high", "xhigh"]
    assert models["fake-model-b"]["efforts"] == ["low", "high"]
    rendered = login._format_account_models(summary)
    assert "fake-model-a (Fake Model A)" in rendered
    assert "thinking effort: low, medium, high, xhigh" in rendered
    assert "Server default model: fake-model-a-medium" in rendered


def test_fetch_account_models_with_fake_acp_subprocess(tmp_path):
    login = _load_login_module()
    fake_server = tmp_path / "fake_acp_models.py"
    fake_server.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    msg = json.loads(line)\n"
        "    mid = msg.get('id')\n"
        "    method = msg.get('method')\n"
        "    if method == 'initialize':\n"
        "        print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {'protocolVersion': 1}}), flush=True)\n"
        "    elif method == 'session/new':\n"
        "        print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {\n"
        "            'sessionId': 'sess-1',\n"
        "            'models': {\n"
        "                'currentModelId': 'fake-model-a-high',\n"
        "                'availableModels': [\n"
        "                    {'modelId': 'fake-model-a-low', 'name': 'Fake A (Low)'},\n"
        "                    {'modelId': 'fake-model-a-high', 'name': 'Fake A (High)'},\n"
        "                    {'modelId': 'fake-model-b', 'name': 'Fake B'},\n"
        "                ],\n"
        "            },\n"
        "        }}), flush=True)\n"
        "    elif method == 'session/close':\n"
        "        print(json.dumps({'jsonrpc': '2.0', 'id': mid, 'result': {}}), flush=True)\n"
        "        break\n",
        encoding="utf-8",
    )
    summary = login.fetch_account_models(
        [sys.executable, str(fake_server)],
        env=dict(os.environ),
        timeout=15.0,
    )
    models = {m["id"]: m for m in summary["models"]}
    assert set(models) == {"fake-model-a", "fake-model-b"}
    assert models["fake-model-a"]["efforts"] == ["low", "high"]


def test_clear_stale_session_state_clears_checkpoints_and_bumps_epoch(tmp_path, monkeypatch):
    login = _load_login_module()
    hermes_home = tmp_path / ".hermes"
    cache_dir = hermes_home / "cache"
    cache_dir.mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    monkeypatch.delenv("HERMES_ANTIGRAVITY_ACP_PARKED_STATE_FILE", raising=False)
    monkeypatch.delenv("HERMES_ANTIGRAVITY_ACP_STATE_FILE", raising=False)

    parked_file = cache_dir / "antigravity-acp-parked-sessions.json"
    parked_file.write_text('{"version": 1, "entries": {"k": {"session_id": "old"}}}', encoding="utf-8")
    replay_file = cache_dir / "antigravity-acp-sessions.json"
    replay_file.write_text(
        json.dumps({"version": 1, "states": {"c1": {"session_id": "old"}}, "usage_totals": {"m": 42}}),
        encoding="utf-8",
    )

    login._clear_stale_session_state()

    assert not parked_file.exists()
    replay_data = json.loads(replay_file.read_text(encoding="utf-8"))
    assert replay_data["states"] == {}
    assert replay_data["usage_totals"] == {"m": 42}
    epoch_file = cache_dir / "antigravity-acp-auth-epoch"
    assert epoch_file.is_file()
    assert epoch_file.read_text(encoding="utf-8").strip().isdigit()


def test_main_cli_auto_fetches_models_and_supports_no_fetch_flag(tmp_path, monkeypatch, capsys):
    login = _load_login_module()
    hermes_home = tmp_path / ".hermes"
    isolated = tmp_path / "iso"
    isolated.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    monkeypatch.delenv("HERMES_ANTIGRAVITY_ACP_COMMAND", raising=False)
    monkeypatch.delenv("HERMES_ANTIGRAVITY_ACP_ARGS", raising=False)
    monkeypatch.setattr(login.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(login.sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _prompt="": "LOGIN")
    monkeypatch.setattr(login, "_resolve_cli_login_command", lambda: ["fake-cli", "acp", "--login"])
    monkeypatch.setattr(login, "_resolve_cli_serve_command", lambda: ["fake-cli", "acp"])
    monkeypatch.setattr(login, "run_cli_paste_login", lambda *a, **kw: None)

    fetched = []

    def fake_fetch(cmd, *, env, timeout):
        fetched.append(cmd)
        return {
            "models": [{"id": "fake-model-a", "label": "Fake Model A", "efforts": ["low", "high"]}],
            "raw_count": 2,
            "current_model": "fake-model-a-high",
            "config_efforts": [],
        }

    monkeypatch.setattr(login, "fetch_account_models", fake_fetch)

    rc = login.main(["--runtime", "cli", "--isolated-home", str(isolated)])
    assert rc == 0
    assert len(fetched) == 1
    out = capsys.readouterr().out
    assert "Official ACP authenticate completed. Model inference was not run." in out
    assert "fake-model-a (Fake Model A)" in out
    assert "thinking effort: low, high" in out
    assert (hermes_home / "cache" / "antigravity-acp-auth-epoch").is_file()

    # --no-fetch-models skips post-login discovery
    fetched.clear()
    rc2 = login.main(["--runtime", "cli", "--isolated-home", str(isolated), "--no-fetch-models"])
    assert rc2 == 0
    assert fetched == []


def test_parked_profile_setup_status_and_epoch_cache_invalidation(tmp_path, monkeypatch):
    login = _load_login_module()
    _mod, registered = _load_plugin_package(monkeypatch)
    profile = next(p for p in registered if p.name == "antigravity-acp")

    hermes_home = tmp_path / ".hermes"
    hermes_home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))

    # Missing launcher -> unavailable
    monkeypatch.setattr(profile, "process_command", "/nonexistent/antigravity-acp-cli")
    status = profile.setup_status()
    assert status["available"] is False
    assert status["logged_in"] is False

    # Installed launcher + auth boundary -> logged_in=False with login_command
    launcher = tmp_path / "antigravity-acp-cli"
    launcher.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr(profile, "process_command", str(launcher))

    class FakeAuthError(RuntimeError):
        code = -32000

    monkeypatch.setattr(
        profile,
        "_probe_session_models",
        lambda **kw: (_ for _ in ()).throw(FakeAuthError("Authentication required")),
    )
    status = profile.setup_status()
    assert status["available"] is True
    assert status["logged_in"] is False
    assert status["login_command"][1].endswith("login.py")

    # Account 1 signed in -> setup_status caches logged_in=True AND populates model cache
    calls = {"n": 0}
    account_models = [
        [
            {"id": "fake-model-a-low", "label": "Fake A (Low)"},
            {"id": "fake-model-a-high", "label": "Fake A (High)"},
        ],
        [
            {"id": "fake-model-b-medium", "label": "Fake B (Medium)"},
            {"id": "fake-model-b-xhigh", "label": "Fake B (XHigh)"},
        ],
    ]

    def fake_probe(**kw):
        idx = min(calls["n"], len(account_models) - 1)
        calls["n"] += 1
        return list(account_models[idx])

    monkeypatch.setattr(profile, "_probe_session_models", fake_probe)
    status1 = profile.setup_status()
    assert status1["logged_in"] is True
    assert calls["n"] == 1
    # Immediate discover_models reuses cache populated by setup_status (no extra spawn)
    rows1 = profile.discover_models()
    assert [r["id"] for r in rows1] == ["fake-model-a"]
    assert profile.setup_reasoning_efforts("fake-model-a") == ("low", "high")
    assert calls["n"] == 1

    # Re-login bumps auth-epoch -> cache immediately invalidated, new account's models fetched
    login._clear_stale_session_state()
    rows2 = profile.discover_models()
    assert [r["id"] for r in rows2] == ["fake-model-b"]
    assert profile.setup_reasoning_efforts("fake-model-b") == ("medium", "xhigh")
    assert calls["n"] == 2


def test_default_official_command_prefers_unified_cli_when_installed(tmp_path, monkeypatch):
    mod, _registered = _load_plugin_package(monkeypatch)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    local_bin = tmp_path / ".local" / "bin"
    local_bin.mkdir(parents=True)
    cli_name = "antigravity-acp-cli.cmd" if os.name == "nt" else "antigravity-acp-cli"
    off_name = "antigravity-acp-official.cmd" if os.name == "nt" else "antigravity-acp-official"
    (local_bin / off_name).write_text("#!/bin/sh\n", encoding="utf-8")
    assert mod._default_official_command() == str(local_bin / off_name)
    (local_bin / cli_name).write_text("#!/bin/sh\n", encoding="utf-8")
    assert mod._default_official_command() == str(local_bin / cli_name)

