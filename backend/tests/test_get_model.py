"""The OCR models are fixed versions, and an interrupted download is continued."""
import sys
import types

import pytest

import config
import get_model
import ocr_adapter


@pytest.fixture
def downloads(tmp_path, monkeypatch):
    """A stand-in for the download. Set `downloads.error` to make it fail."""
    made = types.SimpleNamespace(calls=[], folders=[], error=None)

    def snapshot_download(name, revision, local_dir):
        made.calls.append((name, revision))
        made.folders.append(local_dir.name)
        local_dir.mkdir(exist_ok=True)
        if made.error:
            raise made.error

    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(snapshot_download=snapshot_download))
    monkeypatch.setattr(config.settings, "models_dir", tmp_path)
    return made


def test_the_models_are_downloaded_once_and_in_a_fixed_version(downloads):
    get_model.get_models()
    get_model.get_models()
    assert downloads.calls == list(config.OCR_MODELS.values())
    assert downloads.folders == ["glm-ocr", "pp-doclayout-v3"]
    assert all(len(version) == 40 for _, version in downloads.calls), "a version has to be exact, not a branch"


def test_an_interrupted_download_is_continued(downloads):
    downloads.error = ConnectionError("the internet is gone")
    with pytest.raises(SystemExit, match="couldn't be downloaded: the internet is gone"):
        get_model.get_models()
    downloads.error = None
    get_model.get_models()
    assert downloads.folders == ["glm-ocr", "glm-ocr", "pp-doclayout-v3"]


def test_only_the_missing_model_is_downloaded_again(downloads, tmp_path):
    get_model.get_models()
    (tmp_path / "pp-doclayout-v3" / "complete.txt").unlink()
    get_model.get_models()
    assert downloads.folders == ["glm-ocr", "pp-doclayout-v3", "pp-doclayout-v3"]


def test_a_half_downloaded_model_is_not_loaded(downloads, tmp_path, monkeypatch):
    loaded = []
    monkeypatch.setitem(sys.modules, "page_reader", types.SimpleNamespace(PageReader=lambda *_: loaded.append(1) or "model"))
    get_model.get_models()
    (tmp_path / "glm-ocr" / "model.safetensors").touch()  # the largest file is there, but the rest isn't
    (tmp_path / "glm-ocr" / "complete.txt").unlink()
    assert not ocr_adapter.OCRAdapter().load_model() and not loaded
    get_model.get_models()
    assert ocr_adapter.OCRAdapter().load_model() and loaded
