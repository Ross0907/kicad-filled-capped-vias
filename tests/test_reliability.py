"""Mocked IPC lifecycle checks. Never contacts KiCad or opens a board."""

import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from kipy.board_types import Via
from kipy.errors import ApiError, ConnectionError
from kipy.proto.common import ApiStatusCode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pofv_via_3d"))

import pofv
import pofv_runtime as runtime


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(runtime.time, "sleep", Mock())
    # A test runner itself may have been started by KiCad. Never allow a real
    # notification or inherit a real instance binding in these offline tests.
    monkeypatch.delenv("KICAD_API_TOKEN", raising=False)
    monkeypatch.delenv("KICAD_API_SOCKET", raising=False)


def client():
    return SimpleNamespace(_client=SimpleNamespace(_conn=Mock(), _connected=True))


def busy():
    return ApiError("KiCad is busy", code=ApiStatusCode.AS_BUSY)


def test_selection_is_filtered_before_sdk_deserialization():
    via = Via()
    board = Mock()
    board.get_selection.return_value = [via]
    assert pofv.target_vias(board, False) == [via]
    board.get_selection.assert_called_once_with(types=pofv.KiCadObjectType.KOT_PCB_VIA)
    board.get_vias.assert_not_called()


def test_selection_error_cannot_silently_expand_to_whole_board():
    board = Mock()
    board.get_selection.side_effect = busy()
    with pytest.raises(ApiError):
        pofv.target_vias(board, False)
    board.get_vias.assert_not_called()


def test_brief_busy_read_is_retried():
    operation = Mock(side_effect=[busy(), "ready"])
    assert runtime.read_ready(client(), operation) == "ready"
    assert operation.call_count == 2


def test_busy_wait_is_bounded():
    operation = Mock(side_effect=busy())
    with pytest.raises(ApiError):
        runtime.read_ready(client(), operation)
    assert operation.call_count == runtime.READ_ATTEMPTS
    assert runtime.time.sleep.call_count == runtime.READ_ATTEMPTS - 1


def test_unrelated_api_error_is_not_retried():
    operation = Mock(side_effect=ApiError("item not found"))
    with pytest.raises(ApiError):
        runtime.read_ready(client(), operation)
    operation.assert_called_once()


def test_read_timeout_discards_old_socket_before_retry():
    kicad = client()
    socket = kicad._client._conn
    operation = Mock(side_effect=[ConnectionError("timeout"), "fresh"])
    assert runtime.read_ready(kicad, operation) == "fresh"
    socket.close.assert_called_once()
    assert not kicad._client._connected
    assert kicad._client._conn is None


def test_session_uses_longer_timeout_and_closes_on_failure(monkeypatch):
    kicad = client()
    socket = kicad._client._conn
    constructor = Mock(return_value=kicad)
    monkeypatch.setattr(runtime, "KiCad", constructor)
    with pytest.raises(ValueError), runtime.session():
        raise ValueError("unrelated")
    constructor.assert_called_once_with(timeout_ms=10_000)
    socket.close.assert_called_once()


def test_success_has_one_undo_commit_and_no_rollback():
    board, operation = Mock(), Mock()
    runtime.commit_changes(client(), board, operation, "POFV")
    board.begin_commit.assert_called_once()
    operation.assert_called_once()
    board.push_commit.assert_called_once_with(board.begin_commit.return_value, "POFV")
    board.drop_commit.assert_not_called()


@pytest.mark.parametrize("phase", ["update", "push"])
def test_write_timeout_is_not_replayed_and_rolls_back(phase):
    board, operation = Mock(), Mock()
    kicad = client()
    socket = kicad._client._conn
    if phase == "update":
        operation.side_effect = ConnectionError("reply lost")
    else:
        board.push_commit.side_effect = ConnectionError("reply lost")
    with pytest.raises(ConnectionError):
        runtime.commit_changes(kicad, board, operation, "POFV")
    operation.assert_called_once()
    assert board.push_commit.call_count <= 1
    board.drop_commit.assert_called_once_with(board.begin_commit.return_value)
    socket.close.assert_called_once()


def test_push_failure_is_inside_rollback_guard():
    board, operation = Mock(), Mock()
    board.push_commit.side_effect = busy()
    with pytest.raises(ApiError):
        runtime.commit_changes(client(), board, operation, "POFV")
    operation.assert_called_once()
    board.drop_commit.assert_called_once_with(board.begin_commit.return_value)


def test_lost_begin_response_cancels_only_this_clients_commit():
    board, operation = Mock(), Mock()
    board.begin_commit.side_effect = ConnectionError("reply lost")
    with pytest.raises(ConnectionError):
        runtime.commit_changes(client(), board, operation, "POFV")
    operation.assert_not_called()
    board.push_commit.assert_not_called()
    board.drop_commit.assert_called_once()
    assert board.drop_commit.call_args.args[0].id.value == ""


def test_rejected_begin_does_not_drop_other_commits():
    board, operation = Mock(), Mock()
    board.begin_commit.side_effect = busy()
    with pytest.raises(ApiError):
        runtime.commit_changes(client(), board, operation, "POFV")
    operation.assert_not_called()
    board.drop_commit.assert_not_called()


def test_rollback_failure_preserves_original_error_and_reports_uncertainty(capsys):
    board, operation = Mock(), Mock(side_effect=ValueError("original failure"))
    board.drop_commit.side_effect = busy()
    with pytest.raises(ValueError, match="original failure"):
        runtime.commit_changes(client(), board, operation, "POFV")
    assert board.drop_commit.call_count == runtime.READ_ATTEMPTS
    assert "could not confirm rollback" in capsys.readouterr().err


def test_busy_during_selection_reacquires_board_and_version_before_writing():
    first, second = Mock(), Mock()
    first.get_selection.side_effect = busy()
    second.get_selection.return_value = [Via()]
    kicad = Mock()
    kicad.get_board.side_effect = [first, second]
    kicad.get_version.return_value = SimpleNamespace(major=10, minor=0, patch=6)
    assert pofv._run(kicad, "apply", False) == 0
    assert kicad.get_board.call_count == 2
    first.begin_commit.assert_not_called()
    second.update_items.assert_called_once()
    second.push_commit.assert_called_once()


def test_read_only_check_does_not_begin_a_commit(monkeypatch, capsys):
    kicad, board = Mock(), Mock()
    board.get_selection.return_value = [Via()]
    kicad.get_board.return_value = board
    kicad.get_version.return_value = SimpleNamespace(major=10, minor=0, patch=6)

    @contextmanager
    def fake_session():
        yield kicad

    monkeypatch.setattr(pofv, "session", fake_session)
    monkeypatch.setattr(pofv, "open_diagnostics", lambda: (None, None))
    assert pofv.main(["--check"], mode="apply") == 0
    board.begin_commit.assert_not_called()
    board.update_items.assert_not_called()
    assert "No changes made" in capsys.readouterr().out


def test_busy_failure_is_actionable_and_returns_failure_status(monkeypatch, capsys):
    monkeypatch.setattr(pofv, "open_diagnostics", lambda: (None, None))
    monkeypatch.setattr(pofv, "run", Mock(side_effect=busy()))
    assert pofv.main([], mode="apply") == 1
    assert "Esc in the PCB editor" in capsys.readouterr().err


def test_installed_marker_layer_choices_are_preserved():
    assert pofv.MARKER_FRONT == pofv.bt.BL_Eco1_User
    assert pofv.MARKER_BACK == pofv.bt.BL_B_Adhes


def wrong_instance():
    return ApiError("the provided kicad_token did not match this KiCad instance's token",
                    code=ApiStatusCode.AS_TOKEN_MISMATCH)


def no_editor():
    return ApiError("no handler available for request of type kiapi.common.commands.GetOpenDocuments",
                    code=ApiStatusCode.AS_UNHANDLED)


def test_token_mismatch_preserves_binding_without_retry_or_reconnect():
    kicad = client()
    kicad._client._kicad_token = "launching-instance"
    kicad._client._socket_path = "ipc://original-endpoint"
    kicad._client._client_name = "original-client"
    socket = kicad._client._conn
    operation = Mock(side_effect=wrong_instance())
    with pytest.raises(ApiError) as failure:
        runtime.read_ready(kicad, operation)
    assert failure.value.code == ApiStatusCode.AS_TOKEN_MISMATCH
    operation.assert_called_once()
    runtime.time.sleep.assert_not_called()
    socket.close.assert_not_called()
    assert kicad._client._kicad_token == "launching-instance"
    assert kicad._client._socket_path == "ipc://original-endpoint"
    assert kicad._client._client_name == "original-client"


@pytest.mark.parametrize("mode", ["apply", "clear", "mark", "unmark"])
@pytest.mark.parametrize("error", [wrong_instance, no_editor])
def test_wrong_instance_or_missing_editor_never_reaches_board_writes(mode, error):
    kicad = Mock()
    kicad._client = SimpleNamespace(_kicad_token="launching-instance")
    kicad.get_board.side_effect = error()
    run = pofv._run_markers if mode in ("mark", "unmark") else pofv._run
    with pytest.raises(ApiError):
        run(kicad, mode, False)
    assert kicad.mock_calls == [call.get_board()]
    assert kicad._client._kicad_token == "launching-instance"
    runtime.time.sleep.assert_not_called()


@pytest.mark.parametrize("phase", ["begin", "update", "push"])
def test_transaction_token_mismatch_never_replays_or_redirects_rollback(phase):
    kicad, board, operation = client(), Mock(), Mock()
    kicad._client._kicad_token = "launching-instance"
    if phase == "begin":
        board.begin_commit.side_effect = wrong_instance()
    elif phase == "update":
        operation.side_effect = wrong_instance()
    else:
        board.push_commit.side_effect = wrong_instance()
    with pytest.raises(ApiError) as failure:
        runtime.commit_changes(kicad, board, operation, "POFV")
    assert failure.value.code == ApiStatusCode.AS_TOKEN_MISMATCH
    board.begin_commit.assert_called_once()
    assert operation.call_count == (0 if phase == "begin" else 1)
    assert board.push_commit.call_count == (1 if phase == "push" else 0)
    board.drop_commit.assert_not_called()
    runtime.time.sleep.assert_not_called()
    assert kicad._client._kicad_token == "launching-instance"


def mock_windows_notification(monkeypatch):
    import ctypes

    box = Mock(return_value=1)
    monkeypatch.setattr(runtime.sys, "platform", "win32")
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(user32=SimpleNamespace(MessageBoxW=box)),
                        raising=False)
    return box


@pytest.mark.parametrize("environment", ["KICAD_API_TOKEN", "KICAD_API_SOCKET"])
def test_windows_plugin_launch_failure_is_visible_and_actionable(monkeypatch, capsys, environment):
    box = mock_windows_notification(monkeypatch)
    monkeypatch.setenv(environment, "test-launch-binding")
    monkeypatch.setattr(pofv, "open_diagnostics", lambda: (Path("mock-pofv.log"), None))
    monkeypatch.setattr(pofv, "run", Mock(side_effect=wrong_instance()))
    assert pofv.main([], mode="apply") == 1
    box.assert_called_once()
    owner, message, title, flags = box.call_args.args
    assert owner is None and title == "POFV error" and flags & 0x10
    assert "different KiCad API instance" in message
    assert "Close extra KiCad windows normally" in message
    assert "reopen the launching PCB editor" in message
    assert "Details: mock-pofv.log" in message
    assert "test-launch-binding" not in message
    assert "launch token was preserved" in capsys.readouterr().err


def test_missing_pcb_handler_failure_is_not_reported_as_success(monkeypatch, capsys):
    notify = Mock()
    monkeypatch.setattr(pofv, "notify_plugin_error", notify)
    monkeypatch.setattr(pofv, "open_diagnostics", lambda: (None, None))
    monkeypatch.setattr(pofv, "run_markers", Mock(side_effect=no_editor()))
    assert pofv.main([], mode="mark") == 1
    message = capsys.readouterr().err
    assert "no PCB editor handler (GetOpenDocuments)" in message
    assert "Open the PCB editor" in message
    assert "action did not proceed" in message


def test_check_failure_never_opens_notification_even_when_launched_by_kicad(monkeypatch, capsys):
    box = mock_windows_notification(monkeypatch)
    monkeypatch.setenv("KICAD_API_TOKEN", "test-launch-binding")
    kicad = Mock()
    kicad.get_board.side_effect = no_editor()

    @contextmanager
    def fake_session():
        yield kicad

    monkeypatch.setattr(pofv, "session", fake_session)
    monkeypatch.setattr(pofv, "open_diagnostics", lambda: (None, None))
    assert pofv.main(["--check"], mode="apply") == 1
    box.assert_not_called()
    kicad.get_board.assert_called_once()
    assert "no PCB editor handler" in capsys.readouterr().err


def test_terminal_failure_remains_noninteractive(monkeypatch):
    box = mock_windows_notification(monkeypatch)
    monkeypatch.setattr(pofv, "open_diagnostics", lambda: (None, None))
    monkeypatch.setattr(pofv, "run", Mock(side_effect=wrong_instance()))
    assert pofv.main([], mode="apply") == 1
    box.assert_not_called()


def test_notification_failure_does_not_hide_original_error(monkeypatch, capsys):
    box = mock_windows_notification(monkeypatch)
    box.side_effect = OSError("no interactive desktop")
    monkeypatch.setenv("KICAD_API_SOCKET", "test-endpoint")
    monkeypatch.setattr(pofv, "open_diagnostics", lambda: (None, None))
    monkeypatch.setattr(pofv, "run", Mock(side_effect=wrong_instance()))
    assert pofv.main([], mode="apply") == 1
    assert "different KiCad API instance" in capsys.readouterr().err
