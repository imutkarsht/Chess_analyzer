# SPDX-License-Identifier: GPL-3.0-only
"""StockfishDownloadWorker platform strategy contract."""

from __future__ import annotations

from types import SimpleNamespace

from src.workers.stockfish_download_worker import StockfishDownloadWorker


def _raise_download(*_args, **_kwargs):
    raise RuntimeError("network down")


def test_linux_download_emits_binary(qapp, monkeypatch, tmp_path):
    binary = tmp_path / "stockfish"
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.sys.platform", "linux"
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.get_download_candidates",
        lambda: ["asset"],
    )

    def fake_download(candidate, dest, *, progress_callback, fallback_urls, should_cancel):
        assert candidate == "asset"
        assert dest == str(tmp_path)
        progress_callback(25, 100)
        return str(binary)

    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.download_and_extract", fake_download
    )
    worker = StockfishDownloadWorker(str(tmp_path))
    stages, progress, finished, errors = [], [], [], []
    worker.stage.connect(stages.append)
    worker.progress.connect(progress.append)
    worker.finished.connect(finished.append)
    worker.error.connect(errors.append)

    worker.run()

    assert stages == [
        "Resolving latest release candidate...",
        "Downloading Stockfish binary...",
        "Verifying engine binary...",
    ]
    assert progress == [25]
    assert finished == [str(binary)]
    assert errors == []


def test_homebrew_success_short_circuits_download(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.sys.platform", "darwin"
    )
    monkeypatch.setattr(
        "shutil.which",
        lambda name: "/opt/homebrew/bin/brew" if name == "brew" else None,
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.subprocess.run",
        lambda *_args, **_kwargs: SimpleNamespace(returncode=0, stderr=""),
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.os.path.isfile", lambda _path: True
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.os.access", lambda *_args: True
    )
    worker = StockfishDownloadWorker(str(tmp_path))
    progress, finished, errors = [], [], []
    worker.progress.connect(progress.append)
    worker.finished.connect(finished.append)
    worker.error.connect(errors.append)

    worker.run()

    assert progress == [15, 100]
    assert finished == ["/opt/homebrew/bin/stockfish"]
    assert errors == []


def test_download_failure_falls_back_to_package_manager(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.sys.platform", "linux"
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.get_download_candidates",
        lambda: ["asset"],
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.download_and_extract", _raise_download
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.try_package_manager_install",
        lambda: "/usr/bin/stockfish",
    )
    worker = StockfishDownloadWorker(str(tmp_path))
    finished, errors = [], []
    worker.finished.connect(finished.append)
    worker.error.connect(errors.append)

    worker.run()

    assert finished == ["/usr/bin/stockfish"]
    assert errors == []


def test_all_strategies_fail_emits_download_error(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.sys.platform", "linux"
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.get_download_candidates",
        lambda: ["asset"],
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.download_and_extract", _raise_download
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.try_package_manager_install",
        lambda: None,
    )
    worker = StockfishDownloadWorker(str(tmp_path))
    finished, errors = [], []
    worker.finished.connect(finished.append)
    worker.error.connect(errors.append)

    worker.run()

    assert finished == []
    assert errors == ["network down"]


def test_empty_candidates_fall_back_to_package_manager(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.sys.platform", "linux"
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.get_download_candidates", lambda: []
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.try_package_manager_install",
        lambda: "/usr/bin/stockfish",
    )
    worker = StockfishDownloadWorker(str(tmp_path))
    finished, errors = [], []
    worker.finished.connect(finished.append)
    worker.error.connect(errors.append)

    worker.run()

    assert finished == ["/usr/bin/stockfish"]
    assert errors == []


def test_empty_candidates_and_no_package_manager_reports_error(
    qapp, monkeypatch, tmp_path
):
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.sys.platform", "linux"
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.get_download_candidates", lambda: []
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.try_package_manager_install",
        lambda: None,
    )
    worker = StockfishDownloadWorker(str(tmp_path))
    errors = []
    worker.error.connect(errors.append)

    worker.run()

    assert errors == ["No compatible Stockfish download was found for this platform"]


def test_cancel_during_progress_stops_silently(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.sys.platform", "linux"
    )
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.get_download_candidates",
        lambda: ["asset"],
    )
    worker = StockfishDownloadWorker(str(tmp_path))

    def fake_download(_candidate, _dest, *, progress_callback, **_kwargs):
        worker.cancel()
        progress_callback(1, 100)
        return str(tmp_path / "stockfish")

    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.download_and_extract", fake_download
    )
    finished, errors = [], []
    worker.finished.connect(finished.append)
    worker.error.connect(errors.append)

    worker.run()

    assert finished == []
    assert errors == []


def test_cancel_stops_before_download(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.workers.stockfish_download_worker.sys.platform", "linux"
    )
    worker = StockfishDownloadWorker(str(tmp_path))
    finished, errors = [], []
    worker.finished.connect(finished.append)
    worker.error.connect(errors.append)

    worker.cancel()
    worker.run()

    assert finished == []
    assert errors == []
