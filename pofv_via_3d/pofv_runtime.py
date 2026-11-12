"""Short-lived IPC sessions and safe transaction cleanup for the POFV actions.

Only reads and commit cancellation are retried: a timed-out mutation may already
have reached KiCad. Never replay it. Socket resets retain the action's client name, endpoint and token so
cleanup belongs to this action and cannot select another running editor.
"""

import logging
import os
import sys
import time
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path

from kipy import KiCad
from kipy.common_types import Commit
from kipy.errors import ApiError, ConnectionError
from kipy.proto.common import ApiStatusCode
from kipy.proto.common.types import KIID

API_TIMEOUT_MS = 10_000
READ_ATTEMPTS = 3
LOG = logging.getLogger("pofv")
LOG.addHandler(logging.NullHandler())


def close_connection(kicad):
    """kipy 0.7/0.8 have no public close; close only our own transport."""
    client = kicad._client
    connection = getattr(client, "_conn", None)
    try:
        if connection is not None:
            connection.close()
    finally:
        client._connected = False
        client._conn = None


@contextmanager
def session():
    kicad = KiCad(timeout_ms=API_TIMEOUT_MS)
    try:
        yield kicad
    finally:
        close_connection(kicad)


def read_ready(kicad, operation):
    """Acquire fresh board/selection state after a brief busy period or timeout."""
    for attempt in range(READ_ATTEMPTS):
        try:
            return operation()
        except ApiError as error:
            if error.code == ApiStatusCode.AS_TOKEN_MISMATCH:
                # The URL can belong to a different Windows KiCad process.
                # The launching instance's token is an identity binding, not a
                # disposable handshake hint. Never clear it or probe by writing.
                LOG.error("API endpoint does not match the launching KiCad instance")
                raise
            if error.code != ApiStatusCode.AS_BUSY or attempt + 1 == READ_ATTEMPTS:
                raise
            LOG.info("Editor busy during read; retry %d/%d", attempt + 2, READ_ATTEMPTS)
        except ConnectionError:
            if attempt + 1 == READ_ATTEMPTS:
                raise
            # The old REQ socket may still be waiting for its previous response.
            # Reopening it prevents receiving that stale response for a new call.
            close_connection(kicad)
            LOG.info(
                "Read connection timed out; retry %d/%d", attempt + 2, READ_ATTEMPTS
            )
        time.sleep(0.25 * (attempt + 1))


def commit_changes(kicad, board, operation, message):
    """Run a mutation once, including finalization in the rollback guard."""
    commit = None
    try:
        commit = board.begin_commit()
        operation()
        board.push_commit(commit, message)
    except Exception as error:
        if isinstance(error, ApiError) and error.code == ApiStatusCode.AS_TOKEN_MISMATCH:
            # Even rollback must not be redirected to another editor. Once the
            # endpoint rejects our identity, send no further mutation/cleanup.
            if commit is not None:
                LOG.error("Instance changed during transaction; rollback cannot be confirmed")
                print(
                    "POFV cannot confirm rollback in the originating editor. Check its "
                    "board and Undo history before running the action again.",
                    file=sys.stderr,
                )
            raise
        # A lost BeginCommit response can leave a commit open. KiCad explicitly
        # accepts an empty commit ID for DROP, scoped to this action's client.
        if commit is not None or isinstance(error, ConnectionError):
            if isinstance(error, ConnectionError):
                close_connection(kicad)
            try:
                read_ready(
                    kicad,
                    lambda: board.drop_commit(
                        commit if commit is not None else Commit(KIID())
                    ),
                )
            except Exception:
                LOG.exception("Could not confirm transaction rollback")
                print(
                    "POFV could not confirm rollback. Check the board and its Undo history "
                    "before running the action again; no write was automatically replayed.",
                    file=sys.stderr,
                )
        raise


def open_diagnostics():
    """Bounded local log; no board contents, API tokens or environment dumps."""
    try:
        root = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".cache"))
        path = root / "KiCadPOFV" / "pofv.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            path, maxBytes=128 * 1024, backupCount=2, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        LOG.addHandler(handler)
        LOG.setLevel(logging.INFO)
        return path, handler
    except OSError:
        return None, None


def error_message(error):
    if isinstance(error, ApiError) and error.code == ApiStatusCode.AS_TOKEN_MISMATCH:
        return (
            "POFV reached a different KiCad API instance from the PCB editor that launched it. "
            "Another or stale KiCad instance owns this API endpoint. Close extra KiCad "
            "windows normally, saving your work, then reopen the launching PCB editor "
            "and run POFV from its toolbar. The launch token was preserved and the action "
            "was not automatically replayed."
        )
    if (isinstance(error, ApiError) and error.code == ApiStatusCode.AS_UNHANDLED
            and "GetOpenDocuments" in str(error)):
        return (
            "The connected KiCad API has no PCB editor handler (GetOpenDocuments). "
            "Open the PCB editor for the intended board and run POFV from that editor's "
            "toolbar. If it is already open, close extra KiCad windows normally, saving "
            "your work, then reopen the launching PCB editor. The action did not proceed."
        )
    if isinstance(error, ApiError) and error.code == ApiStatusCode.AS_BUSY:
        return (
            "KiCad is busy with an editing tool or dialog. Finish or cancel that operation "
            "(Esc in the PCB editor), then run POFV again. Reopening the board is unnecessary."
        )
    if isinstance(error, ConnectionError):
        return (
            "KiCad did not reply to POFV. Check that the PCB editor is open and "
            "Preferences > Plugins > Enable KiCad API is enabled. "
            "The action was not automatically replayed. " + str(error)
        )
    return "POFV could not finish: " + str(error)


def notify_plugin_error(message, *, interactive=True):
    """Show a Windows launch failure when KiCad hides its subprocess stderr.

    Only the CLI failure boundary calls this. Terminal runs and --check remain
    noninteractive; no wx/Qt dependency or application event loop is required.
    Notification failure must never replace the original action error.
    """
    if (not interactive or sys.platform != "win32"
            or not (os.environ.get("KICAD_API_TOKEN") or os.environ.get("KICAD_API_SOCKET"))):
        return False
    try:
        import ctypes

        # MB_ICONERROR | MB_SETFOREGROUND. No board windows or processes are
        # manipulated, and closing the notification only acknowledges failure.
        return bool(ctypes.windll.user32.MessageBoxW(None, message, "POFV error", 0x10 | 0x10000))
    except (OSError, AttributeError):
        LOG.warning("Could not display POFV error notification", exc_info=True)
        return False
