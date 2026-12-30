"""Parked-MCP profile construction and registration (called by the plugin's ``__init__.py``).

Since plugin 0.9.0 the Parked-MCP engine owns the public default surface:
``antigravity-acp`` (with the historical aliases) is the default profile and
``antigravity-acp-mcp`` (alias ``agy-mcp``) remains registered unchanged for
existing opt-in configurations.  The Replay engine is a separate profile
(``antigravity-acp-replay``) registered by the parent package.  Registration is
an explicit call — importing this module has no side effects — so tests can
construct profiles without touching the global registry.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from providers import register_provider
from providers.base import ProviderProfile

from . import plugin_config as _plugin_config
from .client import (
    _capture_turn_env,
    _configured_command,
    _declared_mux_env,
    _default_official_command,
    _profile_raw_env,
)

_DISCOVERY_TTL_DEFAULT_SECONDS = 600.0
_DISCOVERY_TTL_MAX_SECONDS = 86400.0
_LOGIN_TRUE_TTL_SECONDS = 300.0
_PROBE_TIMEOUT_DEFAULT_SECONDS = 60.0
_ACP_AUTH_REQUIRED_ERROR_CODE = -32000
_AUTH_EPOCH_FILENAME = "antigravity-acp-auth-epoch"


def _resolve_launch_command(command: object) -> str | None:
    """Resolve a profile ``process_command`` to an executable, or None."""
    name = str(command or "").strip()
    if not name:
        return None
    found = shutil.which(name)
    if found:
        return found
    candidate = Path.home() / ".local" / "bin" / name
    if candidate.is_file():
        return str(candidate)
    return None


def _auth_epoch_token(owner_home: str, source_env: Mapping[str, str] | None = None) -> str:
    """Read the non-secret auth-epoch marker bumped by ``login.py`` on re-login."""
    env_view = source_env if source_env is not None else os.environ
    resolved_home = str(owner_home or "").strip()
    if not resolved_home:
        hermes_home = str(env_view.get("HERMES_HOME", "") or "").strip()
        if hermes_home:
            resolved_home = os.path.expandvars(os.path.expanduser(hermes_home))
    if resolved_home:
        path = Path(resolved_home) / "cache" / _AUTH_EPOCH_FILENAME
    else:
        xdg_state = str(env_view.get("XDG_STATE_HOME", "") or "").strip()
        state_root = Path(xdg_state).expanduser() if xdg_state else Path.home() / ".local" / "state"
        path = state_root / "hermes-antigravity-acp" / _AUTH_EPOCH_FILENAME
    try:
        if path.is_symlink() or not path.is_file():
            return ""
        return path.read_text(encoding="utf-8")[:64].strip()
    except (OSError, UnicodeError):
        return ""


def _discovery_ttl(source_env: Mapping[str, str] | None = None) -> float:
    """Operator TTL override, read per call; garbage/negative/NaN fall back to the default, never crash."""
    return _plugin_config.resolve_float(
        "discovery_ttl_seconds",
        "HERMES_ANTIGRAVITY_ACP_MCP_DISCOVERY_TTL_SECONDS",
        _DISCOVERY_TTL_DEFAULT_SECONDS,
        minimum=0.0,
        maximum_clamp=_DISCOVERY_TTL_MAX_SECONDS,
        source_env=source_env,
    )


logger = logging.getLogger(__name__)
_FOREIGN_PROVIDER_COMMANDS = frozenset({
    "claude", "claude.cmd", "claude.exe",
    "codex", "codex.cmd", "codex.exe",
    "opencode", "opencode.cmd", "opencode.exe",
})


def _is_foreign_provider_command(command: Any, own_commands: set[str]) -> bool:
    """True when ``command`` belongs to another external-process provider (e.g. stale fallback ``acp_command``)."""
    if not isinstance(command, str):
        return False
    cmd = command.strip()
    if not cmd:
        return False
    own_norm = {c.strip() for c in own_commands if isinstance(c, str) and c.strip()}
    own_bases = {os.path.basename(c).lower() for c in own_norm}
    base = os.path.basename(cmd).lower()
    if cmd in own_norm or base in own_bases:
        return False
    if base in _FOREIGN_PROVIDER_COMMANDS:
        return True
    try:
        from providers import list_providers

        for profile in list_providers():
            pname = str(getattr(profile, "name", "") or "").strip().lower()
            if pname.startswith("antigravity") or pname.startswith("agy"):
                continue
            if getattr(profile, "auth_type", "") != "external_process":
                continue
            pc = str(getattr(profile, "process_command", "") or "").strip()
            if pc and (cmd == pc or base == os.path.basename(pc).lower()):
                return True
    except Exception:  # noqa: BLE001 - best-effort check; fail open to avoid breaking custom wrappers
        pass
    return False


def _is_stale_duplicate_command(command: Any, own_cmd: Any) -> bool:
    """True when ``command`` names the pinned launcher's basename from a different target.

    Issue #214: after an upgrade, an older bundle copy left in another directory
    (same basename as the pinned launcher) can be reconstructed into
    ``create_client()`` metadata and silently override the absolute pin — when
    the stale body predates declared mux runtime support, every turn then hangs
    in a 60s ``initialize`` timeout loop.  A same-basename command is stale
    when it is not the identical literal, is not an explicit absolute path
    (bare basename / relative), or resolves via ``realpath`` to a different
    file than the pin.  Symlinks that resolve to the pin's own ``realpath``
    are legitimate aliases and pass silently; commands with a distinct
    basename (intentional custom wrappers, test stubs) never match.  The guard
    applies only when the pin itself is an explicit absolute path.
    """
    if not isinstance(command, str) or not isinstance(own_cmd, str):
        return False
    cmd = command.strip()
    own = own_cmd.strip()
    if not cmd or not own:
        return False
    if not os.path.isabs(own):
        return False  # the guard only enforces explicit absolute pins
    base = os.path.basename(cmd).lower()
    if not base or base != os.path.basename(own).lower():
        return False
    if cmd == own:
        return False  # identical literal — nothing stale about it
    if not os.path.isabs(cmd):
        return True  # bare basename / relative path naming the pinned launcher
    return os.path.normcase(os.path.realpath(cmd)) != os.path.normcase(os.path.realpath(own))


def _collapse_effort_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Replace each effort sibling group with one base-id row, at the position of its first sibling."""
    from .session import effort_groups

    groups = effort_groups([row["id"] for row in rows])
    base_of = {model_id: base for base, group in groups.items() for model_id in group}
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        base = base_of.get(row["id"])
        if base is None:
            out[row["id"]] = row
            continue
        collapsed = out.setdefault(base, {"id": base})
        level = row["id"].rpartition("-")[2]
        suffix = rf"(?:\s*\(\s*{level}\s*\)|[\s_-]+{level})\s*$"
        label, stripped = re.subn(suffix, "", row.get("label", ""), flags=re.IGNORECASE)
        if stripped and label and label != base:
            collapsed.setdefault("label", label)
    return list(out.values())


class AntigravityAcpMcpProfile(ProviderProfile):
    # Declared launch-config mux env from the installer pin (issue #212); set by
    # register_parked_profiles, empty for directly constructed profiles.
    _declared_launch_env: Mapping[str, str] = {}

    def fetch_account_usage(self, *, base_url: str | None = None, api_key: str | None = None) -> Any:
        """Issue #220 quota hook: the bundled unified CLI lane queries behind the declared pins.

        Active-backend gate lives in the owner module (standalone runtime → None with zero
        subprocesses); dispatch runs under Core's shared plugin deadline and fails open there.
        """
        from .account_usage_fetch import plugin_usage_snapshot

        return plugin_usage_snapshot(
            self._declared_launch_env,
            provider_slug=self.name,
            process_command=self.process_command,
        )

    def account_usage_policy(self) -> dict[str, str] | None:
        """On-demand reads only — never background polling that spawns the vendor CLI."""
        return {"fetch_mode": "on_demand", "display_mode": "low_only"}

    def create_client(self, **client_kwargs: Any) -> Any:
        from .client import AntigravityAcpMcpClient

        own_cmd = _configured_command() or self.process_command
        own_commands = {c for c in (_configured_command(), self.process_command, _default_official_command()) if c}
        # Issue #214: a stale same-basename duplicate from another directory must
        # never silently override the absolute pin — enforce the pin with a warning.
        if _is_stale_duplicate_command(client_kwargs.get("acp_command"), own_cmd):
            logger.warning(
                "antigravity-acp: ignoring stale duplicate acp_command=%r; same basename as pinned %r but resolves elsewhere",
                client_kwargs.get("acp_command"),
                own_cmd,
            )
            client_kwargs.pop("acp_command", None)
            client_kwargs.pop("acp_args", None)
        if _is_stale_duplicate_command(client_kwargs.get("command"), own_cmd):
            logger.warning(
                "antigravity-acp: ignoring stale duplicate command=%r; same basename as pinned %r but resolves elsewhere",
                client_kwargs.get("command"),
                own_cmd,
            )
            client_kwargs["command"] = own_cmd
            client_kwargs["args"] = list(self.process_args)
        if _is_foreign_provider_command(client_kwargs.get("acp_command"), own_commands):
            logger.warning(
                "antigravity-acp: ignoring foreign provider acp_command=%r; using %r",
                client_kwargs.get("acp_command"),
                own_cmd,
            )
            client_kwargs.pop("acp_command", None)
            client_kwargs.pop("acp_args", None)
        if _is_foreign_provider_command(client_kwargs.get("command"), own_commands):
            logger.warning(
                "antigravity-acp: ignoring foreign provider command=%r; using %r",
                client_kwargs.get("command"),
                own_cmd,
            )
            client_kwargs["command"] = own_cmd
            client_kwargs["args"] = list(self.process_args)
        if not client_kwargs.get("command"):
            client_kwargs["command"] = own_cmd
        if not client_kwargs.get("args"):
            client_kwargs["args"] = list(self.process_args)
        if not client_kwargs.get("base_url"):
            client_kwargs["base_url"] = self.base_url
        client_kwargs.setdefault("launch_env", dict(self._declared_launch_env))
        return AntigravityAcpMcpClient(**client_kwargs)

    def invalidate_caches(self) -> None:
        """Clear in-memory model discovery and login-probe caches (e.g. after account switch)."""
        cache_lock = getattr(self, "_models_cache_lock", None)
        if cache_lock is not None:
            with cache_lock:
                self._models_cache = {}
                self._login_probe_cache = {}
        else:
            self._models_cache = {}
            self._login_probe_cache = {}

    def _login_command(self) -> list[str]:
        cmd = [
            sys.executable,
            str(Path(__file__).resolve().parents[1] / "login.py"),
            "--method",
            "oauth-personal",
        ]
        own_cmd = _configured_command() or self.process_command
        base = os.path.basename(str(own_cmd or "").strip()).lower()
        if base.startswith("antigravity-acp-official"):
            cmd.extend(["--runtime", "standalone"])
        return cmd

    def _probe_session_models(
        self,
        *,
        launcher: tuple[str, tuple[str, ...]],
        child_env: dict[str, str],
        timeout_seconds: float = 90.0,
    ) -> list[dict[str, Any]]:
        from .acp_connection import AcpConnection

        # Discovery spawns carry the declared mux env too, so the picker
        # surface comes from the same runtime selection as traffic (issue #212).
        declared_mux_env = (
            _declared_mux_env(launcher[0], list(launcher[1]), self._declared_launch_env) or None
        )
        init_timeout = min(60.0, max(1.0, float(timeout_seconds)))
        with tempfile.TemporaryDirectory(prefix="hermes-acp-discover-") as discover_cwd:
            conn = AcpConnection(
                launcher[0],
                list(launcher[1]),
                discover_cwd,
                base_env=child_env,
                mux_env=declared_mux_env,
            )
            conn.start()
            try:
                conn.initialize(timeout=init_timeout)
                sess = conn.request(
                    "session/new",
                    {"cwd": conn.cwd, "mcpServers": []},
                    timeout=float(timeout_seconds),
                )
                sid = str(sess.get("sessionId") or "") if isinstance(sess, dict) else ""
                if sid:
                    conn.close_session(sid)  # ACP v1 courtesy before the process teardown
            finally:
                conn.close()
        models = sess.get("models") if isinstance(sess, dict) else None
        entries = models.get("availableModels") if isinstance(models, dict) else None
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, dict):
                continue
            raw_id = entry.get("modelId")
            model_id = raw_id.strip() if isinstance(raw_id, str) else ""
            if not model_id or model_id in seen:
                continue
            seen.add(model_id)
            row: dict[str, Any] = {"id": model_id}
            raw_name = entry.get("name")
            label = raw_name.strip() if isinstance(raw_name, str) else ""
            if label and label != model_id:
                row["label"] = label
            rows.append(row)
        return rows

    def _probe_login_state(self, *, timeout_seconds: float | None = None) -> bool:
        """True when a fresh server session opens; False on the auth boundary."""
        raw_env = _profile_raw_env()
        launcher_command = _configured_command(raw_env) or self.process_command
        raw_env, owner_home, isolated_home, child_env = _capture_turn_env(
            command=launcher_command, args=tuple(self.process_args), raw_env=raw_env
        )
        launcher = (launcher_command, tuple(self.process_args))
        auth_epoch = _auth_epoch_token(owner_home, raw_env)
        cache_key = (owner_home, isolated_home, launcher, auth_epoch)
        cache_lock = getattr(self, "_models_cache_lock", None)
        if cache_lock is None:
            cache_lock = threading.Lock()
            self._models_cache_lock = cache_lock
        with cache_lock:
            probe_map = getattr(self, "_login_probe_cache", None)
            if not isinstance(probe_map, dict):
                probe_map = {}
                self._login_probe_cache = probe_map
            cached = probe_map.get(cache_key)
            if cached is not None and time.monotonic() < cached[0]:
                return cached[1]
        if timeout_seconds is None:
            timeout_seconds = _plugin_config.resolve_float(
                "probe_timeout_seconds",
                "HERMES_ANTIGRAVITY_ACP_PROBE_TIMEOUT_SECONDS",
                _PROBE_TIMEOUT_DEFAULT_SECONDS,
                exclusive_minimum=0.0,
                source_env=raw_env,
            )
        try:
            rows = self._probe_session_models(
                launcher=launcher,
                child_env=child_env,
                timeout_seconds=timeout_seconds,
            )
        except Exception as exc:  # noqa: BLE001 — classify the auth boundary only
            code = getattr(exc, "code", None)
            message = str(exc)
            if (
                code == _ACP_AUTH_REQUIRED_ERROR_CODE
                or f"code={_ACP_AUTH_REQUIRED_ERROR_CODE}" in message
                or "Authentication required" in message
            ):
                return False
            raise
        with cache_lock:
            probe_map = getattr(self, "_login_probe_cache", None)
            if not isinstance(probe_map, dict):
                probe_map = {}
                self._login_probe_cache = probe_map
            probe_map[cache_key] = (time.monotonic() + _LOGIN_TRUE_TTL_SECONDS, True)
            if rows:
                cache_map = getattr(self, "_models_cache", None)
                if not isinstance(cache_map, dict):
                    cache_map = {}
                    self._models_cache = cache_map
                cache_map[cache_key] = (time.monotonic() + _discovery_ttl(raw_env), list(rows))
        return True

    def setup_status(self, **kwargs: Any) -> dict[str, Any] | None:
        """Generic plugin-flow status: official server presence + live login state."""
        own_cmd = _configured_command() or self.process_command
        launcher = _resolve_launch_command(own_cmd)
        available = launcher is not None or str(self.base_url or "").startswith("acp+tcp://")
        detail = (
            "The official Antigravity ACP server has not been installed yet; "
            "run the hermes-antigravity-acp installer first."
            if not available
            else ""
        )
        logged_in = False
        if available:
            try:
                logged_in = self._probe_login_state()
            except Exception:
                return {
                    "available": True,
                    "logged_in": False,
                    "plan": "",
                    "detail": (
                        "The official ACP server did not answer a status probe; "
                        "inspect the server installation manually before retrying."
                    ),
                    "login_command": self._login_command(),
                }
            if not logged_in:
                detail = (
                    "Not signed in to Google through the official Antigravity ACP "
                    "server; run the login command once to sign in to the isolated "
                    "home (existing credentials are never copied)"
                )
        return {
            "available": available,
            "logged_in": logged_in,
            "plan": "",
            "detail": detail,
            "login_command": self._login_command(),
        }

    def discover_models(self, **kwargs: Any) -> list[dict[str, Any]] | None:
        """The bound account's live ``models.availableModels`` from one ``session/new`` — no inference.

        Mirrors the standalone antigravity-acp profile's contract: server rows only, ``None`` on any
        failure (the picker then shows ``fallback_models``, which is intentionally empty — an
        unverified model is never offered). A fresh cached listing answers without spawning the server;
        the cache is keyed by the resolved launcher and auth epoch, so repointing the launcher or
        re-authenticating invalidates it.
        With ``collapse_effort_models`` on, effort sibling ids are listed as one base-id row.
        """
        rows = self._server_model_rows()
        if rows and _plugin_config.collapse_effort_models():
            return _collapse_effort_rows(rows)
        return rows

    def _server_model_rows(self) -> list[dict[str, Any]] | None:
        try:
            raw_env = _profile_raw_env()
            launcher_command = _configured_command(raw_env) or self.process_command
            raw_env, owner_home, isolated_home, child_env = _capture_turn_env(
                command=launcher_command, args=tuple(self.process_args), raw_env=raw_env
            )
        except Exception:  # noqa: BLE001 - discovery must fail closed on broken profile policy
            return None
        launcher = (launcher_command, tuple(self.process_args))
        auth_epoch = _auth_epoch_token(owner_home, raw_env)
        cache_key = (owner_home, isolated_home, launcher, auth_epoch)
        cache_lock = getattr(self, "_models_cache_lock", None)
        if cache_lock is None:
            cache_lock = threading.Lock()
            self._models_cache_lock = cache_lock
        with cache_lock:
            cache_map = getattr(self, "_models_cache", None)
            if not isinstance(cache_map, dict):
                cache_map = {}
                self._models_cache = cache_map
            cached = cache_map.get(cache_key)
            if cached is not None and time.monotonic() < cached[0]:
                return list(cached[1])
        try:
            rows = self._probe_session_models(
                launcher=launcher,
                child_env=child_env,
                timeout_seconds=90.0,
            )
        except Exception:  # noqa: BLE001 - discovery failure must fail closed, never fake a picker
            return None
        if not rows:
            return None
        with cache_lock:
            cache_map[cache_key] = (time.monotonic() + _discovery_ttl(raw_env), list(rows))
        return rows

    def fetch_models(self, *, api_key: str | None = None, base_url: str | None = None,
                     timeout: float = 8.0) -> list[str] | None:
        rows = self.discover_models()
        if not rows:
            return None
        return [str(row["id"]) for row in rows if row.get("id")] or None

    def _setup_reasoning_efforts(self, model: str) -> tuple[str, ...] | None:
        """Live thinking effort levels for *model* in Hermes ``setup`` / ``model`` pickers."""
        from .session import THINKING_LEVELS, effort_groups

        target = str(model or "").strip()
        if not target:
            return None
        rows = self._server_model_rows()
        if not rows:
            return None
        groups = effort_groups([row["id"] for row in rows])
        siblings = groups.get(target)
        if siblings is None:
            base, _, _suffix = target.rpartition("-")
            siblings = groups.get(base) if base else None
        if not siblings:
            return None
        offered = {s.rpartition("-")[2] for s in siblings if "-" in s}
        levels = tuple(lv for lv in THINKING_LEVELS if lv in offered)
        return levels or None

    def build_api_kwargs_extras(self, *, reasoning_config: dict | None = None, **_: Any) -> tuple[dict, dict]:
        """Hermes' reasoning effort reaches the client as ``reasoning_effort`` (mapped to agy's thinking level)."""
        if not isinstance(reasoning_config, dict):
            return {}, {}
        effort = "none" if reasoning_config.get("enabled") is False else str(reasoning_config.get("effort") or "")
        return {}, ({"reasoning_effort": effort} if effort else {})


def register_parked_profiles(
    *,
    stored_process_command: str | None = None,
    stored_process_args: tuple[str, ...] = (),
    stored_launch_env: Mapping[str, str] | None = None,
) -> AntigravityAcpMcpProfile:
    """Register the single default ``antigravity-acp`` Parked-MCP profile.

    A default install creates exactly one provider profile.  The
    historical compatibility ids ``antigravity-acp-mcp``/``agy-mcp`` are plain
    aliases on this profile: they resolve for existing configs but are never
    created as separate providers and never appear in a picker.  Hermes core
    does not match config ``base_url`` against profile ``base_url``, and the
    ``acp://`` marker plays no routing role, so aliasing is resolution-safe.
    ``stored_process_command``/``stored_process_args`` carry the
    installer-preserved launch config so a host pinned by
    ``deploy_hermes_profiles.py`` keeps its launch target across the engine
    switch.  ``stored_launch_env`` carries the declared mux runtime selection
    (issue #212) that both engines merge into mux child environments after
    narrowing.  Returns the default profile for test introspection.
    """
    default = AntigravityAcpMcpProfile(
        name="antigravity-acp",
        aliases=(
            "antigravity-cli",
            "agy",
            "antigravity",
            "agy-acp",
            "antigravity-official-acp",
            # Compatibility ids (pre-0.9.0 Parked-MCP identity): aliases only,
            # never separately-created providers.
            "antigravity-acp-mcp",
            "agy-mcp",
        ),
        display_name="Antigravity ACP",
        description=(
            "Google Antigravity through Google's official ACP server; Hermes tools over a "
            "parked loopback MCP endpoint (default engine since 0.9.0)"
        ),
        api_mode="chat_completions",
        env_vars=(),
        base_url="acp://antigravity",
        auth_type="external_process",
        supports_vision=True,
        process_command=stored_process_command or _default_official_command(),
        process_args=tuple(stored_process_args),
        process_command_env_vars=(
            "HERMES_ANTIGRAVITY_ACP_MCP_COMMAND",
            "HERMES_ANTIGRAVITY_ACP_COMMAND",
        ),
        process_args_env_var="HERMES_ANTIGRAVITY_ACP_ARGS",
        fallback_models=(),
    )
    default._declared_launch_env = dict(stored_launch_env or {})
    default.setup_reasoning_efforts = default._setup_reasoning_efforts
    register_provider(default)
    _install_acp_prompt_suggestion_hook()
    return default


_ACP_PROVIDER_NAMES = frozenset({
    "antigravity-acp",
    "antigravity-cli",
    "agy",
    "antigravity",
    "agy-acp",
    "antigravity-official-acp",
    "antigravity-acp-mcp",
    "agy-mcp",
    "antigravity-acp-replay",
    "agy-replay",
    "antigravity-replay",
})
_SUGGESTION_TAIL_TURNS = 6
_SUGGESTION_MAX_MSG_CHARS = 1500
_SUGGESTION_TIMEOUT_S = 20.0


def _is_acp_agent(agent: Any) -> bool:
    provider = str(getattr(agent, "provider", "") or "").strip().lower()
    base_url = str(getattr(agent, "base_url", "") or "").strip().lower()
    return provider in _ACP_PROVIDER_NAMES or base_url.startswith("acp://antigravity")


def _build_suggestion_messages(
    messages: list[dict[str, Any]], prompt_text: str, msg_text_fn: Any,
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role not in ("user", "assistant"):
            continue
        text = str(msg_text_fn(msg) or "").strip()
        if not text:
            continue
        if len(text) > _SUGGESTION_MAX_MSG_CHARS:
            text = text[:_SUGGESTION_MAX_MSG_CHARS] + "…"
        if merged and merged[-1]["role"] == role:
            combined = f"{merged[-1]['content']}\n\n{text}"
            merged[-1]["content"] = combined[-_SUGGESTION_MAX_MSG_CHARS:]
        else:
            merged.append({"role": role, "content": text})
    tail = merged[-_SUGGESTION_TAIL_TURNS:]
    if tail and tail[0]["role"] == "assistant":
        tail = tail[1:]
    return [
        {
            "role": "system",
            "content": (
                "Predict the user's next message in their own voice and language. "
                "Reply with one short plain-text line only, no tools, no quotes, no preamble."
            ),
        },
        *tail,
        {"role": "user", "content": prompt_text},
    ]


def _predict_via_acp(capture: Any, ps: Any) -> str | None:
    from .client import _default_command, _registry

    parent = capture.parent_ref()
    if parent is None:
        return None
    if capture.turn_id != getattr(parent, "_current_turn_id", None):
        return None
    client = getattr(parent, "client", None)
    raw_env = _profile_raw_env()
    default_cmd, default_args = _default_command(raw_env)
    command = _configured_command(raw_env) or getattr(client, "_command", None) or default_cmd
    args = list(getattr(client, "_args", None) or default_args)
    launch_env = dict(getattr(client, "_launch_env", None) or {})
    raw_env, owner_home, isolated_home, child_env = _capture_turn_env(
        command=command, args=args, raw_env=raw_env,
    )
    reg = _registry(
        command,
        args,
        owner_home=owner_home,
        isolated_home=isolated_home,
        base_env=child_env,
        source_env=raw_env,
        launch_env=launch_env,
    )
    # shortcut: spawns a stateless ACP child per turn (~2-5s) because parked sessions cannot fork; route to auxiliary_client if latency or quota matters.
    guest = reg.guest()
    guest.max_failovers = 0
    token = threading.Event()
    timer = threading.Timer(_SUGGESTION_TIMEOUT_S, lambda: guest.cancel(token))
    timer.daemon = True
    timer.start()
    try:
        model = str(getattr(parent, "model", "") or "").strip() or None
        req_messages = _build_suggestion_messages(capture.messages, ps.PROMPT, ps._message_text)
        result = guest.run(req_messages, None, model, token, thinking="low")
        raw_text = str(result.get("text") or "").strip() or None
    except Exception:
        logger.debug("acp prompt suggestion failed", exc_info=True)
        return None
    finally:
        timer.cancel()
        guest.close()
    suggestion, why = ps._rejection(raw_text, capture.messages)
    if why:
        logger.info("prompt suggestion dropped (%s, %d chars)", why, len(raw_text or ""))
    return suggestion


def _sync_gateway_predict_ref(ps: Any) -> None:
    sps = sys.modules.get("gateway.session_prompt_suggestion")
    if sps is not None and getattr(sps, "predict", None) is getattr(ps, "_acp_orig_predict", None):
        sps.predict = ps.predict


def _install_acp_prompt_suggestion_hook() -> bool:
    """Enable Hermes next-prompt suggestions on Antigravity ACP via stateless tail prediction."""
    try:
        import agent.prompt_suggestion as ps
    except Exception:
        return False
    if getattr(ps, "_acp_prompt_suggestion_patched", False):
        _sync_gateway_predict_ref(ps)
        return True
    orig_worth = getattr(ps, "_worth_predicting", None)
    orig_predict = getattr(ps, "predict", None)
    if not callable(orig_worth) or not callable(orig_predict):
        return False

    def _worth_predicting_acp(agent: Any, messages: list[dict[str, Any]]) -> bool:
        if _is_acp_agent(agent):
            if not messages:
                return False
            last = messages[-1]
            if not isinstance(last, dict) or last.get("role") != "assistant" or last.get("tool_calls"):
                return False
            return bool(ps._message_text(last))
        return orig_worth(agent, messages)

    def _predict_acp(capture: Any) -> str | None:
        parent = capture.parent_ref()
        if parent is not None and _is_acp_agent(parent):
            return _predict_via_acp(capture, ps)
        return orig_predict(capture)

    ps._acp_orig_worth_predicting = orig_worth
    ps._acp_orig_predict = orig_predict
    ps._worth_predicting = _worth_predicting_acp
    ps.predict = _predict_acp
    ps._acp_prompt_suggestion_patched = True
    _sync_gateway_predict_ref(ps)
    return True
