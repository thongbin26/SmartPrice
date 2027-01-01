"""The output directory is the handoff boundary."""
import pytest

from experiments import deployment_candidate as candidate


def test_failed_check_leaves_no_partial_release(tmp_path, monkeypatch):
    def broken(folder, name):
        folder.mkdir()
        (folder / "model_release.json").write_text("{}")
        raise ValueError("failed smoke check")

    monkeypatch.setattr(candidate, "_build", broken)
    with pytest.raises(ValueError, match="failed smoke check"):
        candidate.build(tmp_path / "release")
    assert not list(tmp_path.iterdir())


def test_existing_release_is_never_replaced(tmp_path):
    with pytest.raises(FileExistsError):
        candidate.build(tmp_path)
