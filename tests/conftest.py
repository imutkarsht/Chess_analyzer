"""
Shared pytest fixtures for Chess Analyzer tests.

Only global safety nets belong here. Domain fixtures live in the package
``conftest.py`` next to their tests.
"""

import pytest

from tests.support.data import load_pgn


# ============ Engine Cache Fixture ============
@pytest.fixture(autouse=True)
def _reset_engine_cache():
    from src.backend.analysis.engine import invalidate_engine_cache
    invalidate_engine_cache()
    yield


# ============ Network Update Check Guard ============
@pytest.fixture(scope="session", autouse=True)
def _no_update_check():
    """Never let a test MainWindow query GitHub for releases.

    Otherwise a shown window can open the real update dialog, whose download
    path runs the installer on the developer's machine. Session-scoped so it is
    already active when module-scoped fixtures build a window.
    """
    from src.gui.main_window import MainWindow
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(MainWindow, "check_for_updates", lambda self: None)
        yield


# ============ Network Explorer Guard ============
@pytest.fixture(autouse=True)
def _no_lichess_explorer_worker(monkeypatch):
    """Keep ExplorerView's book worker offline; no test exercises its network path."""
    from src.gui.views.explorer import LichessExplorerWorker
    monkeypatch.setattr(LichessExplorerWorker, "start", lambda self: None)


@pytest.fixture(autouse=True)
def _no_os_keychain(monkeypatch):
    """Never read/write the developer's real OS credential store during tests."""
    monkeypatch.setattr("src.utils.secrets.KEYRING_AVAILABLE", False)


# ============ Provider Environment Isolation ============
@pytest.fixture(autouse=True)
def _isolated_provider_env(monkeypatch):
    """Stop a developer's .env file from turning unit tests into live LLM calls.

    LichessAPI.__init__ calls load_dotenv(), which persists real keys in
    os.environ for the rest of the session; GroqService then falls back to them
    and attempts a network request instead of reporting "not configured".
    """
    for key in ("GROQ_API_KEY", "GROQ_KEY", "OPENAI_API_KEY", "OPENAI_KEY"):
        monkeypatch.delenv(key, raising=False)


# ============ Isolated User Data ============
@pytest.fixture(scope="session", autouse=True)
def _isolated_user_data(tmp_path_factory):
    """Never let tests read or write the developer's real config/history DB."""
    data_dir = str(tmp_path_factory.mktemp("user_data"))
    targets = (
        "src.utils.path_utils.get_user_data_dir",
        "src.utils.config.get_user_data_dir",
        "src.backend.storage.game_history.get_user_data_dir",
        "src.backend.storage.cache.get_user_data_dir",
        "src.backend.analysis.analyzer.get_user_data_dir",
        "src.gui.views.explorer.view.get_user_data_dir",
        "src.gui.board.piece_themes.get_user_data_dir",
        "src.backend.services.feedback_service.get_user_data_dir",
    )
    with pytest.MonkeyPatch.context() as mp:
        for target in targets:
            mp.setattr(target, lambda: data_dir)
        yield


# ============ Mock Fixtures ============
@pytest.fixture
def mock_engine(mocker):
    """Mocks the chess engine."""
    mock = mocker.Mock()
    mock.analyse.return_value = {"score": mocker.Mock(white=lambda: mocker.Mock(score=lambda: 100))}
    return mock

@pytest.fixture
def mock_requests(mocker):
    """Mocks requests library for API tests."""
    return mocker.patch("requests.get")

# ============ Sample Data Fixtures ============
SAMPLE_PGN_CHESSCOM = load_pgn("chesscom")
SAMPLE_PGN_LICHESS = load_pgn("lichess")
SAMPLE_PGN_FILE = load_pgn("local")

@pytest.fixture
def sample_pgn_chesscom():
    """Sample Chess.com PGN."""
    return SAMPLE_PGN_CHESSCOM

@pytest.fixture
def sample_pgn_lichess():
    """Sample Lichess PGN."""
    return SAMPLE_PGN_LICHESS

@pytest.fixture
def sample_pgn_file():
    """Sample file-based PGN (no recognizable site)."""
    return SAMPLE_PGN_FILE

@pytest.fixture
def sample_game():
    """Creates a sample GameAnalysis object."""
    from tests.support.factories import (
        AFTER_E4_FEN,
        make_game,
        make_metadata,
        make_move,
    )

    metadata = make_metadata(
        white="TestWhite",
        black="TestBlack",
        result="1-0",
        date="2023.10.01",
        event="Test Event",
        white_elo="1500",
        black_elo="1400",
        source="chesscom",
    )
    moves = [
        make_move(move_number=1, ply=1, san="e4", uci="e2e4", classification=""),
        make_move(
            move_number=1,
            ply=2,
            san="e5",
            uci="e7e5",
            fen_before=AFTER_E4_FEN,
            classification="",
        ),
    ]

    return make_game(
        game_id="test_game_id",
        metadata=metadata,
        moves=moves,
        pgn_content=SAMPLE_PGN_CHESSCOM,
    )
