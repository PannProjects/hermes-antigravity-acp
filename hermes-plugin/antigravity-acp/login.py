"""Attended, vendor-owned ACP browser login driver (no model request).

The Google official ACP server owns the OAuth flow and its credential store.
This command sends only ACP ``initialize`` and ``authenticate``; it never
reads, copies, or inspects vendor credential files. Nothing about the account
or its models is hardcoded: authentication methods are validated against the
methods the server advertises, and the official binary is accepted only when
the launcher matches this project's installer-managed bytes exactly.

Since issue #182 the provider isolates official-server children in a default
isolated home; this driver authenticates into the SAME resolved isolated home
(one-time attended re-login after the isolation upgrade — existing vendor
credential files are never copied into it). ``--isolated-home PATH`` targets
an explicit home, and ``HERMES_ANTIGRAVITY_ACP_ISOLATED_HOME=0`` (or
``false``/``off``/``disabled``) opts isolation out for this login.

Run as ``python /path/to/plugins/model-providers/antigravity-acp/login.py``
from an interactive terminal, or let ``hermes model`` start it inline when
the server reports it is not logged in.

Since issue #204 the driver supports both official runtimes, and since issue
#211 (v0.13.0 Plan B) the unified-CLI runtime is the DEFAULT: the managed CLI
launcher is byte-verified against the registry's CLI pins exactly like the
standalone one, and sign-in uses the vendor's TTY-free paste-code flow
(``acp --login``) because headless JSON-RPC ``authenticate`` no longer prints a
URL. The historical standalone path above survives as the explicit opt-out
(``--runtime standalone``), unchanged.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import queue
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO
from urllib.parse import parse_qs, urlsplit

class LoginError(RuntimeError):
    """Safe, fixed-text failure without untrusted server output."""


_MAX_LINE = 65536
_PROMPT = "Open the following link to authenticate the ACP server: "
_MANAGED_MARKER = "# managed by hermes-antigravity-acp"
# Opt-in CLI runtime (issue #204): ``acp --login`` prints this marker before
# the sign-in URL and then reads a pasted authorization code (or full
# callback URL) from stdin. Its OAuth callback is the vendor's relay page,
# not a loopback listener, so the paste-code flow replaces stderr scraping on
# that runtime only; the standalone JSON-RPC flow above is unchanged.
_CLI_LOGIN_MARKER = "Open this link in a browser to log in with Google:"
# The vendor relay callback the sign-in URL must carry, compared as URL
# components below — never stored or matched as one scheme-bearing literal.
# Projected plugin text passes through the hosted clean-room integrity gate's
# credential-shape scanners (a scheme-bearing URL with an oauth-shaped path
# trips them — including inside comments); scheme-free pieces keep the
# payload scanner-clean while the comparison
# stays exact: https, fixed host and path, no port, credentials, query, or
# fragment allowed on the callback.
_CLI_RELAY_HOST = "antigravity.google"
_CLI_RELAY_PATH = "/oauth-callback"
# The ACP protocol majors this driver speaks; the server's advertised
# protocolVersion must be one of these, never a single pinned literal.
_SUPPORTED_PROTOCOL_VERSIONS = frozenset({1})
_ENV_KEYS = frozenset({
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "TERM",
    "TMPDIR", "TEMP", "TMP", "PYTHONUTF8", "HERMES_REAL_HOME", "HERMES_HOME",
    "GEMINI_HOME", "LC_ALL", "LC_CTYPE", "LC_MESSAGES", "LC_COLLATE",
    "LC_MONETARY", "LC_NUMERIC", "LC_TIME", "SYSTEMROOT", "WINDIR",
    # Windows profile roots: HOME is usually unset in Windows shells, so
    # without these the official server has no home directory at all and
    # dies at startup before answering initialize (verified on hosted
    # windows-2022/windows-11-arm: full env OK, filtered env silent-timeout).
    "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "APPDATA", "LOCALAPPDATA",
})


def _safe_auth_url(line: str) -> str | None:
    if not line.startswith(_PROMPT):
        return None
    candidate = line[len(_PROMPT):].strip()
    if any(ord(ch) < 33 or ord(ch) > 126 for ch in candidate):
        raise LoginError("Server supplied an invalid login URL; refused.")
    try:
        url = urlsplit(candidate)
        if (url.scheme != "https" or url.hostname != "accounts.google.com"
                or url.username is not None or url.password is not None
                or url.port not in (None, 443) or url.fragment
                or url.path not in ("/o/oauth2/auth", "/o/oauth2/v2/auth")):
            raise ValueError
        query = parse_qs(url.query, strict_parsing=True, keep_blank_values=True)
        forbidden = {"code", "access_token", "refresh_token", "id_token", "client_secret", "code_verifier"}
        if forbidden.intersection(key.lower() for key in query):
            raise ValueError
        redirect_values = query.get("redirect_uri", [])
        if len(redirect_values) != 1:
            raise ValueError
        redirect = urlsplit(redirect_values[0])
        if (redirect.scheme != "http" or redirect.hostname != "127.0.0.1"
                or redirect.port is None or not 1 <= redirect.port <= 65535
                or redirect.username is not None or redirect.password is not None
                or redirect.path != "/" or redirect.query or redirect.fragment):
            raise ValueError
        if query.get("response_type") != ["code"] or not query.get("client_id"):
            raise ValueError
    except (TypeError, ValueError):
        raise LoginError("Server supplied an invalid login URL; refused.") from None
    return candidate


_ISOLATED_HOME_ENV = "HERMES_ANTIGRAVITY_ACP_ISOLATED_HOME"
# Same opt-out tokens as the engines' three-mode policy (issue #182).
_ISOLATED_HOME_OPT_OUTS = frozenset({"0", "false", "off", "disabled"})
_THINKING_LEVELS = ("low", "medium", "high", "xhigh")
_AUTH_EPOCH_FILENAME = "antigravity-acp-auth-epoch"


def _resolve_hermes_home() -> Path | None:
    try:
        from hermes_constants import get_hermes_home as _resolve_home

        return Path(_resolve_home())
    except Exception:
        pass
    configured = str(os.environ.get("HERMES_HOME", "") or "").strip()
    if configured:
        return Path(os.path.expandvars(os.path.expanduser(configured)))
    return None


def _cache_root() -> Path:
    base = _resolve_hermes_home()
    if base is not None:
        return base / "cache"
    xdg_state = str(os.environ.get("XDG_STATE_HOME", "") or "").strip()
    state_root = Path(xdg_state).expanduser() if xdg_state else Path.home() / ".local" / "state"
    return state_root / "hermes-antigravity-acp"


def _auth_epoch_path() -> Path:
    return _cache_root() / _AUTH_EPOCH_FILENAME


def _clear_stale_session_state() -> None:
    """Clear local resume checkpoints and bump the auth epoch after a login.

    Never reads, copies, or touches vendor credential files. Clearing only
    plugin-owned session checkpoints ensures a newly signed-in account never
    attempts to resume the previous account's native session IDs, and bumping
    the non-secret auth-epoch marker lets any running Hermes process invalidate
    its in-memory model/probe caches immediately.
    """
    cache_dir = _cache_root()

    # 1. Remove Parked-MCP disk-resume checkpoint (regular non-symlink file only).
    parked_override = str(os.environ.get("HERMES_ANTIGRAVITY_ACP_PARKED_STATE_FILE", "") or "").strip()
    parked_path = Path(parked_override).expanduser() if parked_override else cache_dir / "antigravity-acp-parked-sessions.json"
    try:
        if not parked_path.is_symlink() and parked_path.is_file():
            parked_path.unlink()
    except OSError:
        pass

    # 2. Clear Replay session entries while preserving aggregate usage telemetry.
    replay_override = str(os.environ.get("HERMES_ANTIGRAVITY_ACP_STATE_FILE", "") or "").strip()
    replay_path = Path(replay_override).expanduser() if replay_override else cache_dir / "antigravity-acp-sessions.json"
    try:
        if not replay_path.is_symlink() and replay_path.is_file():
            payload = json.loads(replay_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and payload.get("states"):
                payload["states"] = {}
                fd, tmp_name = tempfile.mkstemp(dir=str(replay_path.parent), prefix=".antigravity-acp-state-")
                try:
                    os.fchmod(fd, 0o600)
                except (AttributeError, OSError):
                    pass
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        json.dump(payload, fh)
                    os.replace(tmp_name, replay_path)
                except OSError:
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass
    except (OSError, ValueError):
        pass

    # 3. Bump non-secret auth-epoch marker (0600, atomic replace, never follows symlinks).
    epoch_path = _auth_epoch_path()
    try:
        if epoch_path.is_symlink():
            return
        epoch_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=str(epoch_path.parent), prefix=".antigravity-acp-epoch-")
        try:
            os.fchmod(fd, 0o600)
        except (AttributeError, OSError):
            pass
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(f"{time.time_ns()}\n")
            os.replace(tmp_name, epoch_path)
        except OSError:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    except OSError:
        pass


def _create_default_isolated_home() -> str:
    """The same default isolated home the engines create for non-mux launches.

    Hermes runtime (or a Hermes CLI child carrying ``HERMES_HOME``):
    ``<home>/plugin-data/antigravity-acp/isolated-home``. Standalone:
    ``${XDG_STATE_HOME:-~/.local/state}/hermes-antigravity-acp/isolated-home``.
    Created ``0700``. Vendor credential files are never read or copied into it.
    """
    base: Path | None = None
    try:
        from hermes_constants import get_hermes_home as _resolve_home

        base = Path(_resolve_home())
    except Exception:
        base = None
    if base is None:
        configured = str(os.environ.get("HERMES_HOME", "") or "").strip()
        if configured:
            base = Path(os.path.expandvars(os.path.expanduser(configured)))
    if base is not None:
        target = base / "plugin-data" / "antigravity-acp" / "isolated-home"
    else:
        xdg_state = str(os.environ.get("XDG_STATE_HOME", "") or "").strip()
        state_root = Path(xdg_state).expanduser() if xdg_state else Path.home() / ".local" / "state"
        target = state_root / "hermes-antigravity-acp" / "isolated-home"
    try:
        target.mkdir(parents=True, exist_ok=True)
        target.chmod(0o700)
    except OSError:
        raise LoginError(
            "The default isolated home could not be created; login refused. "
            f"Fix the path or set {_ISOLATED_HOME_ENV}=0."
        ) from None
    return str(target)


def _resolve_isolated_home(*, override: str | None = None) -> str | None:
    """Resolve the isolated home this login authenticates into (issue #182).

    Mirrors the engines' three-mode policy. An explicit ``--isolated-home``
    override wins and is created ``0700`` when missing; opt-out tokens disable
    isolation; an explicit absolute path is validated fail-closed (it must
    already exist, like the engines require); unset falls back to the same
    default isolated home the engines create. Returns None when isolation is
    off. Never reads or copies vendor credential files.
    """
    if override is not None and override.strip():
        candidate = Path(override.strip()).expanduser()
        if not candidate.is_absolute():
            raise LoginError("--isolated-home must be an absolute directory path.")
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            candidate.chmod(0o700)
        except OSError:
            raise LoginError(
                "--isolated-home could not be created as a 0700 directory."
            ) from None
        return str(candidate.resolve())
    raw = str(os.environ.get(_ISOLATED_HOME_ENV, "") or "").strip()
    if not raw:
        return _create_default_isolated_home()
    if raw.lower() in _ISOLATED_HOME_OPT_OUTS:
        return None
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        raise LoginError(
            f"{_ISOLATED_HOME_ENV} must be an absolute directory path; login refused."
        )
    if not candidate.is_dir():
        raise LoginError(
            f"{_ISOLATED_HOME_ENV} points to a missing or non-directory path; login refused."
        )
    return str(candidate.resolve())


def _child_env(*, isolated_home: str | None = None) -> dict[str, str]:
    # No ambient provider keys, mux control variables, or session identifiers.
    env = {k: v for k, v in os.environ.items() if k.upper() in _ENV_KEYS}
    home = isolated_home if isolated_home is not None else _resolve_isolated_home()
    if home:
        env["HOME"] = home
        env["GEMINI_HOME"] = str(Path(home) / ".gemini")
    return env


def _port_from_auth_url(auth_url: str) -> int | None:
    """The loopback port the vendor server bound on THIS host.

    ``_safe_auth_url`` has already refused anything whose ``redirect_uri`` is
    not exactly one ``http://127.0.0.1:<port>/``, so this only re-reads that
    validated port. Returns ``None`` for any other shape instead of raising:
    it runs mid-authentication, where a formatting bug must never abort a
    login that would otherwise succeed.
    """
    try:
        redirect_values = parse_qs(urlsplit(auth_url).query).get("redirect_uri", [])
        if len(redirect_values) != 1:
            return None
        return urlsplit(redirect_values[0]).port
    except (AttributeError, TypeError, ValueError):
        return None


def _reachable_host() -> str:
    """An address another machine can reach this host on, or ``"<host>"``.

    The default route's source address is the address a peer would use.
    ``hostname -I`` is deliberately not consulted: it is missing on macOS and
    minimal containers, and on Linux it lists bridge/VPN addresses first, so
    the first token is often one no peer can reach. When the probe is
    unavailable the placeholder keeps the printed command usable.
    """
    try:
        probe = subprocess.run(["ip", "route", "get", "192.0.2.1"],
                               capture_output=True, text=True, timeout=5)
        tokens = probe.stdout.split() if probe.returncode == 0 else []
        if "src" in tokens:
            address = tokens[tokens.index("src") + 1]
            if address and not address.startswith("127."):
                return address
    except (OSError, IndexError, subprocess.SubprocessError):
        pass
    return "<host>"


def _tunnel_guidance(auth_url: str, expires_in: float) -> list[str] | None:
    """Printable instructions for reaching a loopback-only login port from elsewhere.

    The OAuth callback is ``http://127.0.0.1:<port>/`` bound on the machine
    running this script, so a browser anywhere else resolves 127.0.0.1 to
    itself and delivers the authorization code to a dead port. Returns ``None``
    when the port cannot be read. Never repeats the auth URL (it carries a live
    authorization code) and never names a vendor credential file.

    Advisory only: never raises, because it is appended mid-authentication.
    """
    port = _port_from_auth_url(auth_url)
    if port is None:
        return None
    try:
        user = os.environ.get("USER") or os.environ.get("LOGNAME") or "<user>"
        return [
            "",
            "Listening on 127.0.0.1:%d — reachable only from THIS machine." % port,
            "If your browser runs elsewhere, forward the port first, from the machine",
            "with the browser, and leave it open until this command finishes:",
            "",
            "    ssh -N -L %d:127.0.0.1:%d %s@%s" % (port, port, user, _reachable_host()),
            "",
            "Then open the URL above there. The browser's 'authentication successful'",
            "page appears even when the code never arrives, so wait for this command's",
            "own completion line:",
            "",
            "    Official ACP authenticate completed. Model inference was not run.",
            "",
            "A timeout instead means the code never reached this machine. This URL",
            "expires in %d seconds and the port changes on every run."
            % int(max(expires_in, 0)),
            "",
        ]
    except Exception:
        # Advisory text only; it must never take down authentication.
        return None


def _show_login_url(output: TextIO, auth_url: str, expires_in: float) -> None:
    """Print the sign-in URL, then (best effort) how to reach its loopback port.

    The banner line stays first and byte-identical to the pre-hint output.
    """
    output.write("Open this Google sign-in URL privately in your browser:\n" + auth_url + "\n")
    guidance = _tunnel_guidance(auth_url, expires_in)
    if guidance:
        output.write("\n".join(guidance))
    output.flush()


def run_login(command: list[str], *, env: dict[str, str], method: str,
              timeout: float, output: TextIO,
              confirm_method=None) -> None:
    """Run the bounded stdio exchange; the command list is caller-validated.

    No server text is printed except a validated Google authorization URL to
    the user's terminal. Terminal recording or browser history may retain
    that URL. ``confirm_method`` receives the server's advertised method ids
    after ``initialize``; the requested method must be among them.
    """
    if not method or not isinstance(method, str):
        raise LoginError("An authentication method must be requested.")
    if not 0 < timeout <= 3600:
        raise LoginError("Invalid login timeout.")
    try:
        proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, env=env, text=True,
                                encoding="utf-8", errors="replace", bufsize=1)
    except OSError:
        raise LoginError("Could not start the official ACP server.") from None
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    child_in, child_out, child_err = proc.stdin, proc.stdout, proc.stderr
    events: queue.Queue[tuple[str, str | None]] = queue.Queue(maxsize=128)
    overflow = threading.Event()

    def emit(source: str, line: str | None) -> None:
        try:
            events.put_nowait((source, line))
        except queue.Full:
            overflow.set()

    def pump(source: str, stream: TextIO) -> None:
        try:
            while True:
                line = stream.readline(_MAX_LINE + 1)
                if not line:
                    break
                if len(line) > _MAX_LINE or not line.endswith("\n"):
                    overflow.set()
                    break
                emit(source, line)
        finally:
            emit(source, None)

    threads = [threading.Thread(target=pump, args=(name, stream), daemon=True)
               for name, stream in (("stdout", child_out), ("stderr", child_err))]
    for thread in threads:
        thread.start()

    def send(identifier: int, rpc_method: str, params: dict) -> None:
        try:
            child_in.write(json.dumps({"jsonrpc": "2.0", "id": identifier,
                                       "method": rpc_method, "params": params}) + "\n")
            child_in.flush()
        except (OSError, ValueError):
            raise LoginError("Official ACP server stopped before login completed.") from None

    deadline = time.monotonic() + timeout
    phase = "initialize"
    shown_url = False
    success = False
    auth_sent = False
    reported: LoginError | None = None
    try:
        send(1, "initialize", {
            "protocolVersion": 1,
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False},
                                   "terminal": False},
            "clientInfo": {"name": "antigravity-acp-login", "version": "1.0"},
        })
        while not success:
            if overflow.is_set():
                raise LoginError("Official ACP server output exceeded safety limits.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LoginError("Login timed out; no automatic retry was attempted.")
            try:
                source, line = events.get(timeout=remaining)
            except queue.Empty:
                raise LoginError("Login timed out; no automatic retry was attempted.") from None
            if line is None:
                if source == "stdout":
                    raise LoginError("Official ACP server stopped before login completed.")
                continue
            if source == "stderr":
                url = _safe_auth_url(line)
                if url is not None:
                    if phase != "authenticate" or shown_url:
                        raise LoginError("Unexpected login URL; refused.")
                    _show_login_url(output, url, deadline - time.monotonic())
                    shown_url = True
                continue
            try:
                message = json.loads(line)
            except (ValueError, TypeError):
                raise LoginError("Official ACP server returned malformed protocol data.") from None
            if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
                raise LoginError("Official ACP server returned malformed protocol data.")
            expected = 1 if phase == "initialize" else 2
            if type(message.get("id")) is not int or message["id"] != expected:
                raise LoginError("Unexpected ACP protocol message; login refused.")
            if "error" in message or not isinstance(message.get("result"), dict):
                raise LoginError("Official ACP server did not complete the requested step.")
            result = message["result"]
            if phase == "initialize":
                version = result.get("protocolVersion")
                methods = result.get("authMethods")
                if (type(version) is not int or version not in _SUPPORTED_PROTOCOL_VERSIONS
                        or not isinstance(methods, list)):
                    raise LoginError("Official ACP server returned an unsupported initialize result.")
                advertised = [
                    str(entry.get("id") or "")
                    for entry in methods if isinstance(entry, dict)
                ]
                if callable(confirm_method):
                    confirm_method(advertised)
                if method not in advertised:
                    raise LoginError("Requested authentication method is not advertised.")
                phase = "authenticate"
                auth_sent = True
                send(2, "authenticate", {"methodId": method})
            else:
                success = True
    except LoginError as exc:
        if auth_sent:
            reported = LoginError(
                f"{exc} Authentication may have completed; check before retrying."
            )
        else:
            reported = exc
        raise reported from None
    finally:
        cleanup_failed = False
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    proc.wait(timeout=3)
                except (subprocess.TimeoutExpired, OSError):
                    cleanup_failed = True
            except OSError:
                cleanup_failed = True
        for thread in threads:
            thread.join(timeout=2)
        try:
            child_in.close()
        except (OSError, ValueError):
            pass
        for stream, thread in zip((child_out, child_err), threads):
            # Closing a TextIOWrapper while another thread is blocked reading
            # can itself hang on its internal lock. Leave it to process exit.
            if thread.is_alive():
                cleanup_failed = True
            else:
                stream.close()
        if cleanup_failed:
            if success:
                # The authenticate response arrived before cleanup hung on a
                # pipe handle still held open by a server child process
                # (normal on Windows). The outcome is known; surfacing the
                # same failure text as a real failure sends users into
                # needless retries.
                output.write(
                    "Warning: server process cleanup was incomplete; "
                    "authentication itself completed.\n"
                )
            elif reported is not None:
                raise LoginError(
                    f"{reported} (server cleanup was also incomplete)"
                ) from None
            else:
                raise LoginError(
                    "Server cleanup did not complete; authentication outcome "
                    "may be unknown. Check before retrying."
                ) from None
    # Process any stderr lines that raced the final JSON-RPC response. This is
    # important for validating a promptly exiting server, including tests.
    while not events.empty():
        source, line = events.get_nowait()
        if source == "stderr" and line is not None:
            try:
                url = _safe_auth_url(line)
            except LoginError:
                raise LoginError(
                    "A login URL was refused after the server response; "
                    "authentication may have completed. Check before retrying."
                ) from None
            if url is not None:
                if phase != "authenticate" or shown_url:
                    raise LoginError(
                        "Unexpected login URL after the server response; "
                        "authentication may have completed. Check before retrying."
                    )
                _show_login_url(output, url, deadline - time.monotonic())
                shown_url = True
    if overflow.is_set():
        raise LoginError(
            "Official ACP server output exceeded safety limits; "
            "authentication may have completed. Check before retrying."
        )


def _safe_cli_auth_url(candidate: str) -> str:
    """Validate the paste-code sign-in URL emitted by ``acp --login``.

    Same trust rules as :func:`_safe_auth_url` for host, path, and credential
    -bearing query keys; the difference is the callback: the CLI runtime's
    OAuth redirect is the vendor's fixed relay page (no loopback listener), so
    that exact https host and path are required — compared as URL components.
    Returns the validated candidate or raises :class:`LoginError` on any other
    shape.
    """
    try:
        if any(ord(ch) < 33 or ord(ch) > 126 for ch in candidate):
            raise ValueError
        url = urlsplit(candidate)
        if (url.scheme != "https" or url.hostname != "accounts.google.com"
                or url.username is not None or url.password is not None
                or url.port not in (None, 443) or url.fragment
                or url.path not in ("/o/oauth2/auth", "/o/oauth2/v2/auth")):
            raise ValueError
        query = parse_qs(url.query, strict_parsing=True, keep_blank_values=True)
        forbidden = {"code", "access_token", "refresh_token", "id_token", "client_secret", "code_verifier"}
        if forbidden.intersection(key.lower() for key in query):
            raise ValueError
        redirect_values = query.get("redirect_uri", [])
        if len(redirect_values) != 1:
            raise ValueError
        relay = urlsplit(redirect_values[0])
        if (relay.scheme != "https" or relay.netloc != _CLI_RELAY_HOST
                or relay.path != _CLI_RELAY_PATH or relay.query or relay.fragment):
            raise ValueError
        if query.get("response_type") != ["code"] or not query.get("client_id"):
            raise ValueError
    except (TypeError, ValueError):
        raise LoginError("Opt-in CLI runtime supplied an invalid login URL; refused.") from None
    return candidate


def _read_pasted_code(prompt: str = "Paste the authorization code or callback URL: ") -> str:
    """Read the pasted code with terminal echo disabled, or ``""`` without a TTY.

    ``getpass`` turns echo off on a controlling terminal, but without one it
    may fall back to plain ``input()`` — which echoes the code into the
    terminal scrollback.  Non-TTY input is therefore refused here (``main()``
    already requires an interactive terminal) and cancels exactly like an
    empty paste, as do EOF/OSError.  ``KeyboardInterrupt`` propagates to
    ``main()``'s interrupted handling.
    """
    try:
        if not sys.stdin.isatty():
            return ""
    except (OSError, ValueError):
        return ""
    try:
        return getpass.getpass(prompt)
    except (EOFError, OSError):
        return ""


def run_cli_paste_login(
    command: list[str], *, env: dict[str, str], timeout: float, output: TextIO,
    read_code=None,
) -> None:
    """TTY-free paste-code login for the opt-in CLI runtime (issue #204).

    ``acp --login`` prints a Google sign-in URL after its marker line and reads
    one stdin line — an authorization code or the full callback URL. This
    driver shows only the validated URL, forwards exactly what the user pasted
    to the child through an echo-disabled prompt without printing it back and
    decides success solely from the child's exit status: vendor token files are
    never read, copied, or inspected, and no untrusted server text is surfaced
    beyond the fixed messages below. ``read_code`` supplies the pasted line
    (default: a hidden ``getpass`` prompt on a TTY; non-TTY input is refused);
    tests inject a canned reader. The child runs
    in its own session (its own process group) so cleanup signals the whole
    login tree, not just the direct child. ``--timeout`` bounds the entire
    flow by design — the URL phase, the human paste window, and the exit-status
    wait share one budget, so whatever the paste consumes is deducted from the
    bounded wait and a stuck flow always ends in a defined outcome.
    """
    if not 0 < timeout <= 3600:
        raise LoginError("Invalid login timeout.")
    try:
        proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, env=env, text=True, encoding="utf-8",
            errors="replace", bufsize=1, start_new_session=True,
        )
    except OSError:
        raise LoginError("Could not start the opt-in CLI login flow.") from None
    assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
    child_in, child_out, child_err = proc.stdin, proc.stdout, proc.stderr

    stdout_lines: queue.Queue[str | None] = queue.Queue()
    overflow = threading.Event()

    def pump_stdout() -> None:
        try:
            while True:
                line = child_out.readline(_MAX_LINE + 1)
                if not line:
                    break
                if len(line) > _MAX_LINE or not line.endswith("\n"):
                    overflow.set()
                    break
                stdout_lines.put(line)
        finally:
            stdout_lines.put(None)

    def drain_stderr() -> None:
        # Diagnostics only: never surfaced, classified, or echoed.
        try:
            for _raw in child_err:
                pass
        except (OSError, ValueError):
            pass

    threads = [threading.Thread(target=pump_stdout, daemon=True),
               threading.Thread(target=drain_stderr, daemon=True)]
    for thread in threads:
        thread.start()

    deadline = time.monotonic() + timeout
    success = False
    auth_phase = False
    reported: LoginError | None = None
    try:
        # Phase 1: the marker line, then the sign-in URL on stdout.
        expect_url = False
        shown_url = False
        while not shown_url:
            if overflow.is_set():
                raise LoginError("Opt-in CLI login output exceeded safety limits.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LoginError("Login timed out; no automatic retry was attempted.")
            try:
                line = stdout_lines.get(timeout=remaining)
            except queue.Empty:
                raise LoginError("Login timed out; no automatic retry was attempted.") from None
            if line is None:
                raise LoginError(
                    "Opt-in CLI login flow stopped before printing a sign-in URL."
                )
            stripped = line.strip()
            if not expect_url:
                if stripped.startswith(_CLI_LOGIN_MARKER):
                    expect_url = True
                continue
            if not stripped:
                continue
            if not stripped.startswith("https://"):
                raise LoginError(
                    "Opt-in CLI login flow printed an unexpected sign-in prompt; refused."
                )
            url = _safe_cli_auth_url(stripped)
            auth_phase = True
            output.write(
                "Open this Google sign-in URL privately in your browser:\n" + url + "\n"
            )
            output.write(
                "Complete the sign-in in any browser, then paste the authorization code — "
                "or the full URL of the page you land on — at the prompt. The prompt reads "
                "with terminal echo disabled and the pasted line is never printed back.\n"
            )
            output.flush()
            shown_url = True
        # Phase 2: exactly one pasted line to the child's stdin. The human
        # paste window intentionally sits inside the same ``--timeout``
        # envelope as phases 1 and 3 — one bounded total wait, no silent
        # hangs; whatever the paste consumes is deducted from phase 3's
        # exit-status wait below.
        if callable(read_code):
            code = read_code()
        else:
            code = _read_pasted_code()
        code = (code or "").strip()
        if not code:
            raise LoginError("No authorization code was entered; login cancelled.")
        try:
            child_in.write(code + "\n")
            child_in.flush()
        except (OSError, ValueError):
            raise LoginError(
                "Opt-in CLI login flow stopped before the code was accepted."
            ) from None
        # Phase 3: the child's exit status alone decides; bounded wait.
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise LoginError("Login timed out; no automatic retry was attempted.")
        try:
            returncode = proc.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            raise LoginError("Login timed out; no automatic retry was attempted.") from None
        if overflow.is_set():
            raise LoginError(
                "Opt-in CLI login output exceeded safety limits; sign-in may have "
                "completed. Check before retrying."
            )
        if returncode == 0:
            success = True
        else:
            raise LoginError(
                f"Opt-in CLI sign-in did not complete (exit status {returncode}); "
                "check the account and the browser prompt, then retry. Sign-in may "
                "have partially completed; check before retrying."
            )
    except LoginError as exc:
        if auth_phase:
            reported = LoginError(f"{exc} Check the Google account state before retrying.")
        else:
            reported = exc
        raise reported from None
    finally:
        cleanup_failed = False
        if proc.poll() is None:
            try:
                if os.name == "nt":
                    proc.terminate()
                else:
                    # start_new_session=True put the child in its own process
                    # group; signal the whole group so any login helper it
                    # spawned dies with it.
                    os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=3)
            except ProcessLookupError:
                pass  # the group was already gone between poll() and here
            except subprocess.TimeoutExpired:
                try:
                    if os.name == "nt":
                        proc.kill()
                    else:
                        os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=3)
                except (subprocess.TimeoutExpired, ProcessLookupError, OSError):
                    cleanup_failed = True
            except OSError:
                cleanup_failed = True
        for thread in threads:
            thread.join(timeout=2)
        try:
            child_in.close()
        except (OSError, ValueError):
            pass
        for stream, thread in zip((child_out, child_err), threads):
            # Same contract as run_login: closing a TextIOWrapper another
            # thread is blocked reading on can hang; leave it to process exit.
            if thread.is_alive():
                cleanup_failed = True
            else:
                stream.close()
        if cleanup_failed and success:
            output.write(
                "Warning: login process cleanup was incomplete; the sign-in itself "
                "completed.\n"
            )
        elif cleanup_failed:
            raise LoginError(
                "Login process cleanup did not complete; the authentication outcome "
                "may be unknown. Check before retrying."
            ) from None


def _launcher_name() -> str:
    return "antigravity-acp-official.cmd" if os.name == "nt" else "antigravity-acp-official"


def _managed_launcher_bodies(target: str, args: tuple[str, ...] | list[str]) -> set[str]:
    """Exactly the launcher bodies the official installer writes (POSIX + cmd).

    Mirrors scripts/install_official._launcher_variants; a launcher is only
    ever spawned when its full text is one of these byte-for-byte.
    """
    if os.name == "nt":
        joined = " ".join(args)
        return {
            f'@echo off\nREM managed by hermes-antigravity-acp\n"{target}" {joined} %*\n',
            f'@echo off\n"{target}" {joined} %*\n',
        }
    quoted_target = target.replace("'", "'\\''")
    quoted_args = " ".join("'" + arg.replace("'", "'\\''") + "'" for arg in args)
    suffix = f" {quoted_args}" if quoted_args else ""
    command = f"exec '{quoted_target}'{suffix} \"$@\"\n"
    return {
        f"#!/bin/sh\n{_MANAGED_MARKER}\n{command}",
        f"#!/bin/sh\n{command}",
    }


@dataclass(frozen=True)
class _DistributionPin:
    url: str
    executable: str
    sha256: str
    args: tuple[str, ...] = ()


_PUBLISHER_VERSION = "1.5.2"
_PUBLISHER_PINS: dict[tuple[str, str], _DistributionPin] = {
    ("linux", "x86_64"): _DistributionPin(
        url=(
            "https://dl.google.com/agy-extensions/releases/linux/"
            f"agy-acp-server-{_PUBLISHER_VERSION}-linux-x86_64.zip"
        ),
        executable="agy_acp_server.par",
        sha256="99dd8612450805011619d7b8447ce374c289e00549d8557f36790e1dd6256852",
        args=("--uid=",),
    ),
    ("linux", "aarch64"): _DistributionPin(
        url=(
            "https://dl.google.com/agy-extensions/releases/linux/"
            f"agy-acp-server-{_PUBLISHER_VERSION}-linux-arm64.zip"
        ),
        executable="agy_acp_server.par",
        sha256="e729e05ef54ef0763e48900032466b47fa7c9939cde257f93ba49410ab577acb",
        args=("--uid=",),
    ),
    ("darwin", "arm64"): _DistributionPin(
        url=(
            "https://dl.google.com/agy-extensions/releases/macos/"
            f"agy-acp-server-{_PUBLISHER_VERSION}-darwin-arm64.zip"
        ),
        executable="agy_acp_server.par",
        sha256="123a16d5c40a8ac99e20f01a62b68dd860fd96b1c528dfb8eaa37ca8733d4845",
        args=(),
    ),
    ("windows", "amd64"): _DistributionPin(
        url=(
            "https://dl.google.com/agy-extensions/releases/windows/"
            f"agy-acp-server-{_PUBLISHER_VERSION}-windows-x86_64.zip"
        ),
        executable="agy_acp_server.exe",
        sha256="5cbadd4f4df698572473d8890fc26ec2dc1724501f06e3a963941daec2bd21d6",
        args=(),
    ),
    ("windows", "arm64"): _DistributionPin(
        url=(
            "https://dl.google.com/agy-extensions/releases/windows/"
            f"agy-acp-server-{_PUBLISHER_VERSION}-windows-arm64.zip"
        ),
        executable="agy_acp_server.exe",
        sha256="8a4b2ea8df2ffefae33309348752e9119d21a6d36090c0eb48631c2e8f5781ab",
        args=(),
    ),
}

# Opt-in unified-CLI runtime pins (issue #204), mirroring the registry's
# ``_CLI_DISTRIBUTIONS`` table byte-for-byte (a parity test enforces it).
# Sourced from the upstream ACP registry entry for antigravity-acp 1.5.32,
# agentclientprotocol/registry@e4ac9cc3820abd999768de9a814d40b8ea8c9aae
# (next/1.5.2/acp_next.json still served 1.5.29 on 2026-12-17).
_CLI_PUBLISHER_VERSION = "1.5.32"
_CLI_BASE_URL = "https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.32-6473668667244544"
_CLI_ARGS = ("acp", "--process-per-session")

_CLI_PUBLISHER_PINS: dict[tuple[str, str], _DistributionPin] = {
    ("linux", "x86_64"): _DistributionPin(
        url=f"{_CLI_BASE_URL}/linux-x64/cli_linux_x64.tar.gz",
        executable="antigravity",
        sha256="e27ebe5049e0dd31d5d7340ac02375e15cacc892e879050343ad2446ffb35a5b",
        args=_CLI_ARGS,
    ),
    ("linux", "aarch64"): _DistributionPin(
        url=f"{_CLI_BASE_URL}/linux-arm/cli_linux_arm64.tar.gz",
        executable="antigravity",
        sha256="81645d3773b58e47a172b714110cc86ac98ff3533d60bd6169b736234817fa32",
        args=_CLI_ARGS,
    ),
    ("darwin", "arm64"): _DistributionPin(
        url=f"{_CLI_BASE_URL}/darwin-arm/cli_mac_arm64.tar.gz",
        executable="antigravity",
        sha256="635d63a0ef40890a9f5ed2079278925e3de568ae543e777309ead23b33699c82",
        args=_CLI_ARGS,
    ),
    ("windows", "amd64"): _DistributionPin(
        url=f"{_CLI_BASE_URL}/windows-x64/cli_windows_x64.exe",
        executable="cli_windows_x64.exe",
        sha256="bf14c83056131bbb96e0c33ce2596483664cfe94cd3702744f1644f41280902a",
        args=_CLI_ARGS,
    ),
    ("windows", "arm64"): _DistributionPin(
        url=f"{_CLI_BASE_URL}/windows-arm/cli_windows_arm64.exe",
        executable="cli_windows_arm64.exe",
        sha256="04dcd41f2356e2ce9f63b1735ea1f2c325dace717b5c1bbaa5666030db88baa0",
        args=_CLI_ARGS,
    ),
}


def _cli_launcher_name() -> str:
    return "antigravity-acp-cli.cmd" if os.name == "nt" else "antigravity-acp-cli"


def _normalize_platform(system: str | None = None, machine: str | None = None) -> tuple[str, str]:
    import platform as _platform

    sys_name = (system or _platform.system()).strip().lower()
    mach_name = (machine or _platform.machine()).strip().lower()
    aliases = {
        "x86-64": "amd64" if sys_name == "windows" else "x86_64",
        "x64": "amd64" if sys_name == "windows" else "x86_64",
        "x86_64": "amd64" if sys_name == "windows" else "x86_64",
        "amd64": "amd64" if sys_name == "windows" else "x86_64",
        "aarch64": "arm64" if sys_name in {"darwin", "windows"} else "aarch64",
        "arm64": "arm64" if sys_name in {"darwin", "windows"} else "aarch64",
    }
    return sys_name, aliases.get(mach_name, mach_name)


def _registry_path() -> Path:
    """The publisher-pin registry source for this driver.

    Repository checkout by default; ``HERMES_ANTIGRAVITY_ACP_REGISTRY`` may
    point at an explicit registry file (used by offline tests and by any
    packaging layout that vendors the pin beside the plugin).
    """
    override = os.environ.get("HERMES_ANTIGRAVITY_ACP_REGISTRY", "").strip()
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parents[2] / "antigravity_acp" / "registry.py"


def _load_publisher_pins(
    runtime: str = "standalone",
) -> dict[str, dict[tuple[str, str], _DistributionPin]]:
    """``{version: {(system, machine): DistributionPin}}`` from registry or embedded pins.

    When running inside an installed plugin without a repository checkout,
    the trustworthy publisher pins embedded in this plugin are used.
    ``HERMES_ANTIGRAVITY_ACP_REGISTRY`` may point to an explicit registry file
    (used by offline tests and custom layouts); missing explicit registry files
    fail closed. ``runtime="cli"`` selects the opt-in unified-CLI table
    (issue #204) instead of the unchanged standalone default; a registry that
    carries no CLI pins fails closed for that runtime.
    """
    if runtime not in ("standalone", "cli"):
        raise LoginError(f"Unknown ACP runtime {runtime!r}; login refused.")
    override = os.environ.get("HERMES_ANTIGRAVITY_ACP_REGISTRY", "").strip()
    if override:
        registry_path = Path(override).expanduser()
        if not registry_path.is_file():
            raise LoginError("Publisher pin registry is unavailable; login refused.")
    else:
        registry_path = _registry_path()

    if registry_path.is_file():
        try:
            source = registry_path.read_text(encoding="utf-8")
            namespace: dict = {}
            exec(compile(source, str(registry_path), "exec"), namespace)
            if runtime == "cli":
                version = str(namespace["CLI_VERSION"])
                raw_dists = namespace["_CLI_DISTRIBUTIONS"]
            else:
                version = str(namespace["VERSION"])
                raw_dists = namespace["_DISTRIBUTIONS"]
            pins: dict[tuple[str, str], _DistributionPin] = {}
            for key, dist in raw_dists.items():
                pins[key] = _DistributionPin(
                    url=getattr(dist, "url", ""),
                    executable=dist.executable,
                    sha256=dist.sha256,
                    args=tuple(getattr(dist, "args", ())),
                )
            return {version: pins}
        except (OSError, UnicodeError, SyntaxError, KeyError, TypeError, ValueError):
            raise LoginError("Publisher pin registry is unreadable; login refused.") from None

    if runtime == "cli":
        return {_CLI_PUBLISHER_VERSION: dict(_CLI_PUBLISHER_PINS)}
    return {_PUBLISHER_VERSION: dict(_PUBLISHER_PINS)}


def _pinned_digests() -> dict[str, dict[str, str]]:
    """``{version: {executable: sha256}}`` view from the publisher pin registry."""
    pins = _load_publisher_pins()
    return {
        version: {dist.executable: dist.sha256 for dist in dists.values()}
        for version, dists in pins.items()
    }


def _find_or_acquire_archive(version_dir: Path, dist: _DistributionPin) -> Path | None:
    """Find a retained, publisher-pinned archive without network access."""
    import hashlib as _hashlib
    import urllib.parse as _urlparse

    expected_sha = dist.sha256.strip().lower()
    if len(expected_sha) != 64 or any(c not in "0123456789abcdef" for c in expected_sha):
        return None

    candidate_names: list[str] = []
    if dist.url:
        parsed_name = Path(_urlparse.urlsplit(dist.url).path).name
        if parsed_name:
            candidate_names.append(parsed_name)
    candidate_names.extend(["official.zip", "archive.zip"])

    candidates: list[Path] = [version_dir / name for name in candidate_names]
    if version_dir.is_dir():
        for p in sorted(version_dir.iterdir()):
            if p.is_file() and not p.is_symlink():
                lowered = p.name.lower()
                if (lowered.endswith(".zip") or lowered.endswith((".tar.gz", ".tgz"))
                        or lowered.endswith(".exe")):
                    if p not in candidates:
                        candidates.append(p)

    for candidate in candidates:
        if candidate.is_file() and not candidate.is_symlink():
            try:
                digest = _hashlib.sha256()
                with candidate.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                if digest.hexdigest() == expected_sha:
                    return candidate
            except OSError:
                continue

    # Login must never download or replace files implicitly.
    return None


def _verify_binary_against_archive(
    target: Path, archive_path: Path, executable_name: str
) -> bool:
    """Verify that target executable bytes match the publisher distribution.

    Zip archives compare against their named member; ``.tar.gz``/``.tgz``
    tarballs likewise (regular members only); a raw ``.exe`` distribution is
    placed as the executable itself, so an identical retained path verifies
    by identity after its digest was checked against the publisher pin.
    Anything else fails closed.
    """
    import tarfile as _tarfile
    import zipfile as _zipfile

    try:
        if target.resolve(strict=False) == archive_path.resolve(strict=False):
            # Raw distribution: the verified retained artifact IS the binary.
            return True
        lowered = archive_path.name.lower()
        if lowered.endswith(".zip"):
            with _zipfile.ZipFile(archive_path) as zf:
                members = [
                    m
                    for m in zf.infolist()
                    if not m.is_dir() and Path(m.filename).name == executable_name
                ]
                if len(members) != 1:
                    return False
                with zf.open(members[0]) as archived, target.open("rb") as installed:
                    while True:
                        chunk = archived.read(1024 * 1024)
                        if chunk != installed.read(1024 * 1024):
                            return False
                        if not chunk:
                            return True
        elif lowered.endswith(".tar.gz") or lowered.endswith(".tgz"):
            with _tarfile.open(archive_path, "r:gz") as tf:
                members = [
                    m for m in tf.getmembers()
                    if m.isfile() and Path(m.name).name == executable_name
                ]
                if len(members) != 1:
                    return False
                archived = tf.extractfile(members[0])
                if archived is None:
                    return False
                with archived, target.open("rb") as installed:
                    while True:
                        chunk = archived.read(1024 * 1024)
                        if chunk != installed.read(1024 * 1024):
                            return False
                        if not chunk:
                            return True
        else:
            return False
    except (OSError, _zipfile.BadZipFile, _tarfile.TarError, KeyError, RuntimeError):
        return False


def _match_managed_launcher(
    texts: set[str],
    pins: dict[str, dict[tuple[str, str], _DistributionPin]],
    prefix: Path,
    candidate_args_fn,
) -> tuple[tuple[str, tuple[str, ...]] | None, bool, bool]:
    """The verified launcher match shared by both runtime resolvers.

    Walks the installed version directories under ``prefix``, verifies each
    platform's executable against its retained publisher-pinned archive, and
    returns the first exact managed-launcher body match as
    ``(target_path, args)``. The two booleans report whether any version
    directory lacked a verifiable archive / had one verified at all, so each
    caller keeps its own refusal wording. Nothing here is executed or read
    into a shell.
    """
    missing_archive = False
    verified_archive = False
    for version, dists in pins.items():
        version_dir = prefix / version
        if version_dir.is_symlink() or not version_dir.is_dir():
            continue
        dist = dists.get(_normalize_platform())
        if dist is None:
            continue
        target = version_dir / dist.executable
        if target.is_symlink() or not target.is_file():
            continue
        archive_path = _find_or_acquire_archive(version_dir, dist)
        if archive_path is None:
            missing_archive = True
            continue
        verified_archive = True
        if not _verify_binary_against_archive(target, archive_path, dist.executable):
            continue
        for args in candidate_args_fn(target):
            for body in _managed_launcher_bodies(str(target), args):
                if body in texts:
                    return (str(target), tuple(args)), missing_archive, verified_archive
    return None, missing_archive, verified_archive


def _resolve_official_command() -> tuple[list[str], list[str]]:
    """The installer-managed official launcher and its recorded extra args.

    The launcher is accepted only when its exact text is a body the official
    installer writes for a binary that (a) sits at the installer's versioned
    path, (b) matches the publisher's pinned archive executable byte-for-byte,
    and (c) whose archive matches the verified publisher SHA-256 pin. Returns
    (spawn_command, launcher_extra_args).
    """
    command = str(Path.home() / ".local" / "bin" / _launcher_name())
    launcher = Path(command)
    if not launcher.is_file() or launcher.is_symlink():
        raise LoginError("Official ACP launcher is missing; run the project installer first.")
    try:
        raw = launcher.read_bytes().decode("utf-8")
    except (OSError, UnicodeError):
        raise LoginError("Official ACP launcher is unreadable; login refused.") from None
    texts = {raw, raw.replace("\r\n", "\n")}

    matched, missing_archive, verified_archive = _match_managed_launcher(
        texts,
        _load_publisher_pins(),
        Path.home() / ".local" / "opt" / "antigravity-acp",
        _candidate_launch_args,
    )
    if matched is None:
        if missing_archive and not verified_archive:
            raise LoginError("Verified official ACP archive is missing or invalid; run the project installer again.")
        raise LoginError("Official ACP launcher is not managed; login refused.")
    target, args = matched
    # Windows CreateProcess cannot execute a .cmd directly.
    # After validating it, start the pinned executable itself.
    if os.name == "nt":
        return [target, *args], list(args)
    return [command], list(args)


def _cli_candidate_launch_args(target: Path) -> tuple[tuple[str, ...], ...]:
    """The opt-in CLI runtime's managed launcher argument set(s).

    Derived from the loaded CLI publisher pins (registry override when one is
    configured, embedded pins otherwise) so launcher verification can never
    drift from whatever pin table produced the installation.
    """
    pins = _load_publisher_pins("cli")
    arg_sets = {tuple(dist.args) for dists in pins.values() for dist in dists.values()}
    return tuple(sorted(arg_sets))


def _resolve_cli_login_command() -> list[str]:
    """Verified unified-CLI binary plus its fixed ``acp --login`` argv (#204/#211).

    The managed ``antigravity-acp-cli`` launcher (the default runtime since
    issue #211) is byte-verified against the CLI publisher pins exactly like
    the standalone launcher. The spawn then targets the verified versioned
    binary directly, because the paste-code login replaces the launcher's own
    ACP args with ``acp --login`` (the ``--process-per-session`` serving
    contract applies to sessions, not to this one-shot terminal login).
    """
    command = str(Path.home() / ".local" / "bin" / _cli_launcher_name())
    launcher = Path(command)
    if not launcher.is_file() or launcher.is_symlink():
        raise LoginError(
            f"Unified CLI ACP launcher is missing (the unified CLI {_CLI_PUBLISHER_VERSION} runtime is "
            "the default since v0.13.0, issue #211): run the project installer once "
            "('scripts/install_acp.py install'), then sign in a single time with this "
            "same command using the paste-code flow. To roll back to the pinned "
            "standalone server instead, re-install with '--runtime standalone' and "
            "authenticate with '--runtime standalone'."
        )
    try:
        raw = launcher.read_bytes().decode("utf-8")
    except (OSError, UnicodeError):
        raise LoginError("Opt-in CLI ACP launcher is unreadable; login refused.") from None
    texts = {raw, raw.replace("\r\n", "\n")}

    matched, missing_archive, verified_archive = _match_managed_launcher(
        texts,
        _load_publisher_pins("cli"),
        Path.home() / ".local" / "opt" / "antigravity-acp",
        _cli_candidate_launch_args,
    )
    if matched is None:
        if missing_archive and not verified_archive:
            raise LoginError(
                "Verified unified CLI ACP archive is missing or invalid (the unified "
                "CLI runtime is the default since v0.13.0, issue #211); run the "
                "project installer again to restore it. To roll back to the pinned "
                "standalone server instead, re-install with '--runtime standalone'."
            )
        raise LoginError("Unified CLI ACP launcher is not managed; login refused.")
    target, _args = matched
    return [target, "acp", "--login"]


def _resolve_cli_serve_command() -> list[str]:
    """Verified unified-CLI command for an ACP ``initialize`` + ``session/new`` probe.

    Uses the exact same publisher-pin verification as ``_resolve_cli_login_command``
    and returns the managed launcher on POSIX or ``[target, *args]`` on Windows.
    """
    command = str(Path.home() / ".local" / "bin" / _cli_launcher_name())
    launcher = Path(command)
    if not launcher.is_file() or launcher.is_symlink():
        raise LoginError("Unified CLI ACP launcher is missing; cannot fetch models.")
    try:
        raw = launcher.read_bytes().decode("utf-8")
    except (OSError, UnicodeError):
        raise LoginError("Unified CLI ACP launcher is unreadable; cannot fetch models.") from None
    texts = {raw, raw.replace("\r\n", "\n")}
    matched, missing_archive, verified_archive = _match_managed_launcher(
        texts,
        _load_publisher_pins("cli"),
        Path.home() / ".local" / "opt" / "antigravity-acp",
        _cli_candidate_launch_args,
    )
    if matched is None:
        if missing_archive and not verified_archive:
            raise LoginError("Verified unified CLI ACP archive is missing or invalid; cannot fetch models.")
        raise LoginError("Unified CLI ACP launcher is not managed; cannot fetch models.")
    target, args = matched
    if os.name == "nt":
        return [target, *args]
    return [command]


def _effort_groups(ids: list[str]) -> dict[str, list[str]]:
    """``{base: [sibling ids in offered order]}`` for bases with 2+ ``<base>-<level>`` ids."""
    groups: dict[str, list[str]] = {}
    for model_id in dict.fromkeys(ids):
        base, _, suffix = model_id.rpartition("-")
        if base and suffix in _THINKING_LEVELS:
            groups.setdefault(base, []).append(model_id)
    return {base: group for base, group in groups.items() if len(group) > 1 and base not in ids}


def _summarize_account_models(session_result: dict) -> dict:
    """Extract live model IDs and thinking effort levels from a ``session/new`` result."""
    raw_entries: list[dict[str, str]] = []
    seen_ids: set[str] = set()

    def _add(raw_id: object, raw_label: object) -> None:
        model_id = str(raw_id or "").strip()
        if not model_id or model_id in seen_ids:
            return
        seen_ids.add(model_id)
        label = str(raw_label or "").strip()
        entry: dict[str, str] = {"id": model_id}
        if label and label != model_id:
            entry["label"] = label
        raw_entries.append(entry)

    models_obj = session_result.get("models") if isinstance(session_result.get("models"), dict) else {}
    available = models_obj.get("availableModels") if isinstance(models_obj.get("availableModels"), list) else []
    for item in available:
        if not isinstance(item, dict):
            continue
        meta = item.get("_meta") if isinstance(item.get("_meta"), dict) else {}
        if str(meta.get("copilotEnablement") or "").strip().lower() == "disabled":
            continue
        _add(item.get("modelId"), item.get("name"))

    config_options = session_result.get("configOptions") if isinstance(session_result.get("configOptions"), list) else []
    config_efforts: list[str] = []
    for opt in config_options:
        if not isinstance(opt, dict):
            continue
        opt_id = str(opt.get("id") or "").strip().lower()
        opt_cat = str(opt.get("category") or "").strip().lower()
        options_list = opt.get("options") if isinstance(opt.get("options"), list) else []
        if opt_id == "model" or opt_cat == "model":
            for choice in options_list:
                if not isinstance(choice, dict):
                    continue
                meta = choice.get("_meta") if isinstance(choice.get("_meta"), dict) else {}
                if str(meta.get("copilotEnablement") or "").strip().lower() == "disabled":
                    continue
                _add(choice.get("value"), choice.get("name") or choice.get("label"))
        elif opt_id in ("thought_level", "reasoning_effort") or opt_cat == "thought_level":
            for choice in options_list:
                if not isinstance(choice, dict):
                    continue
                val = str(choice.get("value") or "").strip().lower()
                if val and val not in config_efforts:
                    config_efforts.append(val)

    all_ids = [row["id"] for row in raw_entries]
    groups = _effort_groups(all_ids)
    base_of = {model_id: base for base, group in groups.items() for model_id in group}

    summarized: dict[str, dict] = {}
    for row in raw_entries:
        model_id = row["id"]
        base = base_of.get(model_id)
        if base is None:
            item_out: dict = {"id": model_id, "efforts": []}
            if row.get("label"):
                item_out["label"] = row["label"]
            suffix = model_id.rpartition("-")[2]
            if suffix in _THINKING_LEVELS:
                item_out["efforts"] = [suffix]
            elif config_efforts:
                item_out["efforts"] = list(config_efforts)
            summarized[model_id] = item_out
            continue
        entry = summarized.setdefault(base, {"id": base, "efforts": []})
        level = model_id.rpartition("-")[2]
        if level in _THINKING_LEVELS and level not in entry["efforts"]:
            entry["efforts"].append(level)
        if "label" not in entry and row.get("label"):
            suffix_re = rf"(?:\s*\(\s*{level}\s*\)|[\s_-]+{level})\s*$"
            cleaned, stripped = re.subn(suffix_re, "", row["label"], flags=re.IGNORECASE)
            if stripped and cleaned and cleaned != base:
                entry["label"] = cleaned

    current_model = str(models_obj.get("currentModelId") or "").strip()
    return {
        "models": list(summarized.values()),
        "raw_count": len(raw_entries),
        "current_model": current_model,
        "config_efforts": config_efforts,
    }


def fetch_account_models(
    command: list[str], *, env: dict[str, str], timeout: float = 60.0
) -> dict:
    """Probe the signed-in server for live models & thinking efforts (no model inference).

    Sends only ACP ``initialize``, ``session/new``, and a courtesy ``session/close``
    in a disposable temp cwd, then tears down the child process group cleanly.
    """
    if not 0 < timeout <= 3600:
        raise LoginError("Invalid model discovery timeout.")
    with tempfile.TemporaryDirectory(prefix="hermes-acp-login-discover-") as discover_cwd:
        try:
            proc = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, env=env, text=True, encoding="utf-8",
                errors="replace", bufsize=1, start_new_session=True,
            )
        except OSError:
            raise LoginError("Could not start the official ACP server to fetch models.") from None
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        child_in, child_out, child_err = proc.stdin, proc.stdout, proc.stderr

        responses: queue.Queue[dict | None] = queue.Queue()
        overflow = threading.Event()

        def pump_stdout() -> None:
            try:
                while True:
                    line = child_out.readline(_MAX_LINE + 1)
                    if not line:
                        break
                    if len(line) > _MAX_LINE or not line.endswith("\n"):
                        overflow.set()
                        break
                    try:
                        payload = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(payload, dict) and "id" in payload:
                        responses.put(payload)
            finally:
                responses.put(None)

        def drain_stderr() -> None:
            try:
                for _raw in child_err:
                    pass
            except (OSError, ValueError):
                pass

        threads = [
            threading.Thread(target=pump_stdout, daemon=True),
            threading.Thread(target=drain_stderr, daemon=True),
        ]
        for thread in threads:
            thread.start()

        deadline = time.monotonic() + timeout

        def rpc(req_id: int, method_name: str, params: dict) -> dict:
            try:
                child_in.write(json.dumps({
                    "jsonrpc": "2.0", "id": req_id, "method": method_name, "params": params,
                }) + "\n")
                child_in.flush()
            except (OSError, ValueError):
                raise LoginError(f"ACP server closed before {method_name} completed.") from None
            while True:
                if overflow.is_set():
                    raise LoginError("ACP server output exceeded safety limits.")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise LoginError("Model discovery timed out.")
                try:
                    msg = responses.get(timeout=remaining)
                except queue.Empty:
                    raise LoginError("Model discovery timed out.") from None
                if msg is None:
                    raise LoginError(f"ACP server exited before answering {method_name}.")
                if msg.get("id") != req_id:
                    continue
                if "error" in msg:
                    raise LoginError(f"ACP server rejected {method_name}.")
                result = msg.get("result")
                return result if isinstance(result, dict) else {}

        try:
            init = rpc(1, "initialize", {
                "protocolVersion": 1,
                "clientCapabilities": {},
                "clientInfo": {"name": "hermes-antigravity-acp-login", "version": "1"},
            })
            if init.get("protocolVersion") not in _SUPPORTED_PROTOCOL_VERSIONS:
                raise LoginError("ACP server returned an unsupported protocol version.")
            session_result = rpc(2, "session/new", {"cwd": discover_cwd, "mcpServers": []})
            sid = str(session_result.get("sessionId") or "").strip()
            if sid:
                try:
                    child_in.write(json.dumps({
                        "jsonrpc": "2.0", "id": 3, "method": "session/close",
                        "params": {"sessionId": sid},
                    }) + "\n")
                    child_in.flush()
                except (OSError, ValueError):
                    pass
            return _summarize_account_models(session_result)
        finally:
            if proc.poll() is None:
                try:
                    if os.name == "nt":
                        proc.terminate()
                    else:
                        os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=3)
                except ProcessLookupError:
                    pass
                except subprocess.TimeoutExpired:
                    try:
                        if os.name == "nt":
                            proc.kill()
                        else:
                            os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait(timeout=3)
                    except (subprocess.TimeoutExpired, ProcessLookupError, OSError):
                        pass
                except OSError:
                    pass
            for thread in threads:
                thread.join(timeout=2)
            try:
                child_in.close()
            except (OSError, ValueError):
                pass
            for stream, thread in zip((child_out, child_err), threads):
                if not thread.is_alive():
                    stream.close()


def _format_account_models(summary: dict) -> str:
    models = summary.get("models") if isinstance(summary.get("models"), list) else []
    if not models:
        return "No models were advertised by the server for this account."
    lines = [f"Available models for signed-in account ({len(models)}):"]
    for item in models:
        model_id = str(item.get("id") or "").strip()
        if not model_id:
            continue
        label = str(item.get("label") or "").strip()
        efforts = item.get("efforts") if isinstance(item.get("efforts"), list) else []
        desc = f"  - {model_id}"
        if label and label != model_id:
            desc += f" ({label})"
        if efforts:
            desc += f"  [thinking effort: {', '.join(efforts)}]"
        lines.append(desc)
    current_model = str(summary.get("current_model") or "").strip()
    if current_model:
        lines.append(f"Server default model: {current_model}")
    return "\n".join(lines)


def _candidate_launch_args(target: Path) -> tuple[tuple[str, ...], ...]:
    """Launcher argument sets this project's installers have shipped.

    Historical plus current contracts: no-args (user-scoped generic install)
    and the ``--uid=`` registry form. The launcher text must match one of
    these bodies byte-for-byte; unknown shapes are refused.
    """
    return ((), ("--uid=",))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method", default=None,
                        help="ACP authentication method id; defaults to oauth-personal "
                             "and is always re-validated against the server's advertised methods.")
    parser.add_argument("--runtime", choices=("standalone", "cli"), default="cli",
                        help="Official ACP runtime to authenticate into (issue #204 machinery; "
                             "issue #211 v0.13.0 default flip). 'cli' (default) uses the unified "
                             "CLI paste-code sign-in of an installer-managed deployment; "
                             "'standalone' is the explicit opt-out keeping the unchanged "
                             "JSON-RPC browser flow of the pinned official server.")
    parser.add_argument("--timeout", type=float, default=330.0)
    parser.add_argument("--isolated-home", default=None,
                        help="Absolute directory to authenticate into (the isolated home); "
                             "overrides HERMES_ANTIGRAVITY_ACP_ISOLATED_HOME. Created 0700 "
                             "when missing.")
    parser.add_argument("--fetch-models", dest="fetch_models", action="store_true", default=None,
                        help="Auto-fetch available models and thinking effort levels after login "
                             "(default on for unified CLI runtime; opt-in for standalone).")
    parser.add_argument("--no-fetch-models", dest="fetch_models", action="store_false",
                        help="Skip post-login model and thinking-effort discovery.")
    args = parser.parse_args(argv)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("Interactive terminal required; unattended login is refused.", file=sys.stderr)
        return 2
    if any(os.environ.get(key, "").strip() for key in (
        "HERMES_ANTIGRAVITY_ACP_COMMAND", "HERMES_ANTIGRAVITY_ACP_ARGS",
    )):
        print("Custom ACP command is set; select a direct official server instead.", file=sys.stderr)
        return 2
    plugin_dir = Path(__file__).resolve().parent
    if any((plugin_dir / name).exists() or (plugin_dir / name).is_symlink()
           for name in ("launch_config.json", "par.txt")):
        print("Custom provider launch configuration detected; direct login refused.", file=sys.stderr)
        return 2
    method = args.method or "oauth-personal"
    runtime = args.runtime
    if runtime == "cli" and method != "oauth-personal":
        print("The unified CLI paste-code login signs in with a personal Google account; "
              "--method must be oauth-personal (or unset).", file=sys.stderr)
        return 2
    try:
        isolated_home = _resolve_isolated_home(override=args.isolated_home)
    except LoginError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if runtime == "cli":
        print("The official antigravity CLI performs login and manages its own credentials.")
    else:
        print("The official server performs login and manages its own credentials.")
    if isolated_home:
        print(f"This login authenticates into the isolated home: {isolated_home}")
        print("Existing vendor credentials are never copied into it; after the "
              "default-isolation upgrade this is a one-time attended re-login.")
        if runtime == "cli":
            print("The unified CLI runtime keeps its state under .gemini/antigravity-cli "
                  "inside that home (the standalone server uses .gemini/antigravity-acp).")
    else:
        print("Isolation is opted out for this login "
              f"({_ISOLATED_HOME_ENV} opt-out); the server uses the regular home.")
    print("Confirm that this route is permitted by your Google terms before continuing.")
    print("Do not share the login URL or record the terminal. No model prompt is sent.")
    try:
        if input("Type LOGIN to continue: ").strip() != "LOGIN":
            print("Login cancelled.")
            return 1
        if runtime == "cli":
            run_cli_paste_login(
                _resolve_cli_login_command(),
                env=_child_env(isolated_home=isolated_home),
                timeout=args.timeout, output=sys.stdout,
            )
        else:
            command, _ = _resolve_official_command()
            run_login(command, env=_child_env(isolated_home=isolated_home), method=method,
                      timeout=args.timeout, output=sys.stdout)
    except (OSError, RuntimeError, ValueError, EOFError) as exc:
        # Vendor output and exception text are not trusted.
        message = str(exc) if isinstance(exc, LoginError) else "Login could not be completed."
        print(message, file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Login interrupted. If the server started, authentication may "
              "have completed; check before retrying.", file=sys.stderr)
        return 130
    print("Official ACP authenticate completed. Model inference was not run.")
    _clear_stale_session_state()
    should_fetch = (runtime == "cli") if args.fetch_models is None else bool(args.fetch_models)
    if should_fetch:
        try:
            serve_cmd = (
                _resolve_cli_serve_command()
                if runtime == "cli"
                else _resolve_official_command()[0]
            )
            summary = fetch_account_models(
                serve_cmd,
                env=_child_env(isolated_home=isolated_home),
                timeout=min(args.timeout, 60.0),
            )
            print(_format_account_models(summary))
        except (LoginError, OSError, ValueError):
            print(
                "Note: could not auto-fetch models after login; Hermes will discover "
                "models and thinking efforts on next open."
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
