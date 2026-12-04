# SPDX-License-Identifier: GPL-3.0-only
"""EngineDownloadWorker download and fallback contract."""

from __future__ import annotations

from src.workers.engine_download_worker import EngineDownloadWorker


def _raise_download(*_args, **_kwargs):
    raise RuntimeError("network down")


def test_worker_downloads_and_emits_binary_path(qapp, monkeypatch, tmp_path):
    binary = tmp_path / "stockfish"
    monkeypatch.setattr(
        "src.workers.engine_download_worker.get_download_candidates",
        lambda: ["asset", "fallback"],
    )

    def fake_download(candidate, dest, *, progress_callback, fallback_urls, should_cancel):
        assert candidate == "asset"
        assert dest == str(tmp_path)
        assert fallback_urls == ["fallback"]
        assert should_cancel() is False
        progress_callback(50, 100)
        return str(binary)

    monkeypatch.setattr(
        "src.workers.engine_download_worker.download_and_extract", fake_download
    )
    worker = EngineDownloadWorker(str(tmp_path))
    stages, progress, finished, errors = [], [], [], []
    worker.stage.connect(stages.append)
    worker.progress.connect(progress.append)
    worker.finished.connect(finished.append)
    worker.error.connect(errors.append)

    worker.run()

    assert stages == [
        "Checking for Stockfish releases...",
        "Downloading Stockfish...",
    ]
    assert progress == [50]
    assert finished == [str(binary)]
    assert errors == []


def test_worker_falls_back_to_package_manager(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.workers.engine_download_worker.get_download_candidates", lambda: []
    )
    monkeypatch.setattr(
        "src.workers.engine_download_worker.try_package_manager_install",
        lambda: "/usr/bin/stockfish",
    )
    worker = EngineDownloadWorker(str(tmp_path))
    finished, errors = [], []
    worker.finished.connect(finished.append)
    worker.error.connect(errors.append)

    worker.run()

    assert finished == ["/usr/bin/stockfish"]
    assert errors == []


def test_worker_reports_missing_candidate_and_package_manager(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.workers.engine_download_worker.get_download_candidates", lambda: []
    )
    monkeypatch.setattr(
        "src.workers.engine_download_worker.try_package_manager_install", lambda: None
    )
    worker = EngineDownloadWorker(str(tmp_path))
    errors = []
    worker.error.connect(errors.append)

    worker.run()

    assert errors == ["No compatible Stockfish download was found for this platform"]


def test_worker_reports_download_failure(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.workers.engine_download_worker.get_download_candidates",
        lambda: ["asset"],
    )
    monkeypatch.setattr(
        "src.workers.engine_download_worker.download_and_extract", _raise_download
    )
    worker = EngineDownloadWorker(str(tmp_path))
    finished, errors = [], []
    worker.finished.connect(finished.append)
    worker.error.connect(errors.append)

    worker.run()

    assert finished == []
    assert errors == ["network down"]


def test_cancel_before_run_emits_no_result(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(
        "src.workers.engine_download_worker.get_download_candidates",
        lambda: ["asset"],
    )
    worker = EngineDownloadWorker(str(tmp_path))
    finished, errors = [], []
    worker.finished.connect(finished.append)
    worker.error.connect(errors.append)

    worker.cancel()
    worker.run()

    assert finished == []
    assert errors == []
