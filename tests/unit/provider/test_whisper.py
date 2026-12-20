import pytest
from unittest.mock import patch, MagicMock
from app.services.providers.whisper_local import WhisperLocalProvider
from fastapi import HTTPException


def test_whisper_provider_invalid_url_format():
    provider = WhisperLocalProvider(model_size="medium")

    with pytest.raises(
        ValueError,
        match=r"Invalid URL format.",
    ):
        provider.transcribe("invalid")


def test_whisper_provider_invalid_url():
    provider = WhisperLocalProvider(model_size="medium")

    with pytest.raises(
        HTTPException,
        match=r"Failed to fetch audio:.*",
    ):
        provider.transcribe("http://nonexistent.local/audio.mp3")


@patch("app.services.providers.whisper_local.whisper.load_audio")
@patch("app.services.providers.whisper_local.get_whisper_model")
@patch("app.services.providers.whisper_local.requests.get")
def test_whisper_provider_success(mock_get, mock_load_model, mock_load_audio):
    # Fake audio content
    mock_get.return_value.status_code = 200
    mock_get.return_value.content = b"fake-audio-bytes"
    mock_load_audio.return_value = MagicMock(size=16000)

    # Mock the whisper model's transcribe function
    mock_model = MagicMock()
    mock_model.transcribe.return_value = {
        "text": "Hello world",
        "language": "en",
        "segments": [{"start": 0.0, "end": 1.0, "text": "Hello world"}],
        "duration": 1.0,
    }
    mock_load_model.return_value = mock_model

    provider = WhisperLocalProvider(model_size="medium")
    result = provider.transcribe("https://example.com/audio.mp3")

    assert result["transcript"] == "Hello world"
    assert result["language"] == "en"
    assert "segments" in result
    mock_model.transcribe.assert_called_once()
    assert mock_model.transcribe.call_args.kwargs["fp16"] is False


@patch("app.services.providers.whisper_local.get_whisper_model")
@patch("app.services.providers.whisper_local.requests.get")
def test_whisper_provider_empty_download(mock_get, mock_load_model):
    mock_get.return_value.status_code = 200
    mock_get.return_value.content = b""
    mock_load_model.return_value = MagicMock()

    provider = WhisperLocalProvider(model_size="medium")

    with pytest.raises(HTTPException) as exc_info:
        provider.transcribe("https://example.com/audio.mp3")

    assert exc_info.value.status_code == 422
    assert "empty" in exc_info.value.detail.lower()


@patch("app.services.providers.whisper_local.whisper.load_audio")
@patch("app.services.providers.whisper_local.get_whisper_model")
@patch("app.services.providers.whisper_local.requests.get")
def test_whisper_provider_unreadable_audio(mock_get, mock_load_model, mock_load_audio):
    mock_get.return_value.status_code = 200
    mock_get.return_value.content = b"not-audio"
    mock_load_audio.side_effect = RuntimeError("Failed to load audio")
    mock_load_model.return_value = MagicMock()

    provider = WhisperLocalProvider(model_size="medium")

    with pytest.raises(HTTPException) as exc_info:
        provider.transcribe("https://example.com/audio.mp3")

    assert exc_info.value.status_code == 422
    assert "Could not read audio" in exc_info.value.detail


@patch("app.services.providers.whisper_local.whisper.load_audio")
@patch("app.services.providers.whisper_local.get_whisper_model")
@patch("app.services.providers.whisper_local.requests.get")
def test_whisper_provider_empty_waveform(mock_get, mock_load_model, mock_load_audio):
    mock_get.return_value.status_code = 200
    mock_get.return_value.content = b"not-audio"
    mock_load_audio.return_value = MagicMock(size=0)
    mock_load_model.return_value = MagicMock()

    provider = WhisperLocalProvider(model_size="medium")

    with pytest.raises(HTTPException) as exc_info:
        provider.transcribe("https://example.com/audio.mp3")

    assert exc_info.value.status_code == 422
    assert "no samples" in exc_info.value.detail.lower()


@patch("app.services.providers.whisper_local.whisper.load_audio")
@patch("app.services.providers.whisper_local.get_whisper_model")
@patch("app.services.providers.whisper_local.requests.get")
def test_whisper_provider_reshape_error_is_client_error(
    mock_get, mock_load_model, mock_load_audio
):
    mock_get.return_value.status_code = 200
    mock_get.return_value.content = b"fake-audio-bytes"
    mock_load_audio.return_value = MagicMock(size=16000)

    mock_model = MagicMock()
    mock_model.transcribe.side_effect = RuntimeError(
        "cannot reshape tensor of 0 elements into shape [1, 0, 16, -1]"
    )
    mock_load_model.return_value = mock_model

    provider = WhisperLocalProvider(model_size="medium")

    with pytest.raises(HTTPException) as exc_info:
        provider.transcribe("https://example.com/audio.mp3")

    assert exc_info.value.status_code == 422
    assert "could not decode" in exc_info.value.detail.lower()
