"""Unit tests for the Antigravity ACP next-prompt suggestion hook."""

from __future__ import annotations

import importlib.util
import sys
import unittest
import weakref
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

PLUGIN_ROOT = Path(__file__).resolve().parents[1] / "hermes-plugin" / "antigravity-acp"


def _load_plugin_entry():
    pkg_name = "_test_acp_ps_pkg"
    if pkg_name not in sys.modules:
        pkg = ModuleType(pkg_name)
        pkg.__path__ = [str(PLUGIN_ROOT)]
        sys.modules[pkg_name] = pkg
        parked_pkg = ModuleType(f"{pkg_name}.parked")
        parked_pkg.__path__ = [str(PLUGIN_ROOT / "parked")]
        sys.modules[f"{pkg_name}.parked"] = parked_pkg
    mod_name = f"{pkg_name}.parked._plugin_entry"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    fake_providers = ModuleType("providers")
    fake_providers.register_provider = lambda *_a, **_kw: None
    fake_base = ModuleType("providers.base")
    fake_base.ProviderProfile = type("ProviderProfile", (), {"__init__": lambda self, **kw: self.__dict__.update(kw)})
    injected: dict[str, ModuleType | None] = {}
    for name, mod in (("providers", fake_providers), ("providers.base", fake_base)):
        if name not in sys.modules:
            injected[name] = None
            sys.modules[name] = mod
    try:
        spec = importlib.util.spec_from_file_location(mod_name, PLUGIN_ROOT / "parked" / "_plugin_entry.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        for name, prev in injected.items():
            if prev is None:
                sys.modules.pop(name, None)


def _make_fake_ps() -> ModuleType:
    ps = ModuleType("agent.prompt_suggestion")
    ps.PROMPT = "Predict the next message."
    ps._message_text = lambda m: str(m.get("content") or "").strip()
    ps._rejection = lambda text, _msgs: ((text.strip(), "") if text and text.strip() else (None, "empty"))
    ps._worth_predicting = MagicMock(return_value=False)
    ps.predict = MagicMock(return_value="orig")
    return ps


class _FakeAgent:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class AcpPromptSuggestionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.entry = _load_plugin_entry()

    def test_build_suggestion_messages_trims_merges_and_drops_tools(self) -> None:
        msgs = [
            {"role": "system", "content": "big system"},
            {"role": "user", "content": "u1"},
            {"role": "assistant", "content": "a1"},
            {"role": "tool", "content": "tool dump"},
            {"role": "assistant", "content": "a1-continued"},
            {"role": "user", "content": "u2"},
            {"role": "assistant", "content": "a2"},
        ]
        built = self.entry._build_suggestion_messages(msgs, "Predict next.", lambda m: m.get("content", ""))
        self.assertEqual(built[0]["role"], "system")
        self.assertEqual([m["role"] for m in built[1:]], ["user", "assistant", "user", "assistant", "user"])
        self.assertIn("a1-continued", built[2]["content"])
        self.assertEqual(built[-1]["content"], "Predict next.")

    def test_hook_allows_acp_and_routes_stateless_guest(self) -> None:
        ps = _make_fake_ps()
        orig_worth = ps._worth_predicting
        orig_predict = ps.predict
        sps = ModuleType("gateway.session_prompt_suggestion")
        sps.predict = orig_predict
        agent_pkg = ModuleType("agent")
        agent_pkg.prompt_suggestion = ps

        with patch.dict(sys.modules, {
            "agent": agent_pkg,
            "agent.prompt_suggestion": ps,
            "gateway.session_prompt_suggestion": sps,
        }):
            self.assertTrue(self.entry._install_acp_prompt_suggestion_hook())
            self.assertIs(sps.predict, ps.predict)

            acp_agent = _FakeAgent(
                provider="antigravity-acp",
                base_url="acp://antigravity",
                model="fake-model-a",
                _current_turn_id="t1",
                client=SimpleNamespace(_command="fake-acp", _args=[], _launch_env={}),
            )
            non_acp_agent = _FakeAgent(provider="openai", base_url="https://api.openai.com/v1")

            msgs = [{"role": "user", "content": "halo"}, {"role": "assistant", "content": "hai juga"}]
            self.assertTrue(ps._worth_predicting(acp_agent, msgs))
            self.assertFalse(ps._worth_predicting(acp_agent, [{"role": "assistant", "content": "x", "tool_calls": [1]}]))
            self.assertFalse(ps._worth_predicting(non_acp_agent, msgs))
            orig_worth.assert_called_once()

            fake_guest = MagicMock()
            fake_guest.run.return_value = {"text": "lanjut cek testnya"}
            fake_reg = MagicMock()
            fake_reg.guest.return_value = fake_guest
            capture = SimpleNamespace(parent_ref=weakref.ref(acp_agent), messages=msgs, turn_id="t1")

            with (
                patch.object(self.entry, "_profile_raw_env", return_value={}),
                patch.object(self.entry, "_configured_command", return_value=""),
                patch.object(self.entry, "_capture_turn_env", return_value=({}, "", "", {})),
                patch(f"{self.entry.__package__}.client._registry", return_value=fake_reg),
            ):
                got = ps.predict(capture)

            self.assertEqual(got, "lanjut cek testnya")
            self.assertEqual(fake_guest.max_failovers, 0)
            fake_guest.run.assert_called_once()
            call_args = fake_guest.run.call_args
            self.assertIsNone(call_args.args[1])  # tools=None
            self.assertEqual(call_args.kwargs["thinking"], "low")
            fake_guest.close.assert_called_once()

            other_capture = SimpleNamespace(parent_ref=weakref.ref(non_acp_agent), messages=msgs, turn_id="t1")
            self.assertEqual(ps.predict(other_capture), "orig")
            orig_predict.assert_called_once_with(other_capture)


if __name__ == "__main__":
    unittest.main()
