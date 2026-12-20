from functools import lru_cache
import os
import tempfile
import threading

import whisper
import requests

from fastapi import HTTPException

from app.core.config import settings

# Base Provider
from app.services.providers.base import BaseProvider

# The cached Whisper model keeps decoder hooks on the module. Overlapping
# transcriptions corrupt that cache and crash inside qkv_attention.
_transcribe_lock = threading.Lock()


@lru_cache(maxsize=1)  # Cache the "medium" model
def get_whisper_model(model_size: str):
    print(f"🔁 Loading Whisper model: {model_size} to {settings.device}")
    return whisper.load_model(model_size).to(settings.device)


def _clear_leaked_hooks(model) -> None:
    """Drop decoder hooks left behind when a previous decode raised."""
    if not isinstance(model, whisper.Whisper):
        return

    for module in model.modules():
        module._forward_hooks.clear()


class WhisperLocalProvider(BaseProvider):
    def __init__(self, model_size: str):
        """
        Initialize the WhisperLocalProvider with a specific model size.
        :param model_size: Size of the Whisper model to load (e.g., "medium").
        """
        print(f"⚙️ Instantiating WhisperLocalProvider with: {model_size}")
        self.model = get_whisper_model(model_size)

    def transcribe(self, audio_url: str) -> dict:
        # Download audio file
        try:
            response = requests.get(audio_url, timeout=60)
            response.raise_for_status()
        except requests.exceptions.MissingSchema:
            raise ValueError("Invalid URL format.")
        except requests.exceptions.RequestException as e:
            raise HTTPException(
                status_code=422, detail=f"Failed to fetch audio: {str(e)}"
            )

        if not response.content:
            raise HTTPException(
                status_code=422, detail="Downloaded audio file is empty."
            )

        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
                tmp.write(response.content)
                tmp_path = tmp.name

            try:
                audio = whisper.load_audio(tmp_path)
            except RuntimeError as exc:
                raise HTTPException(
                    status_code=422,
                    detail=f"Could not read audio from URL: {exc}",
                ) from exc

            if getattr(audio, "size", 0) == 0:
                raise HTTPException(
                    status_code=422,
                    detail="Audio file has no samples. Check that the URL points to a valid audio file.",
                )

            use_fp16 = str(settings.device).startswith("cuda")
            with _transcribe_lock:
                _clear_leaked_hooks(self.model)
                try:
                    result = self.model.transcribe(audio, fp16=use_fp16)
                except RuntimeError as exc:
                    if "cannot reshape tensor of 0 elements" in str(exc):
                        raise HTTPException(
                            status_code=422,
                            detail=(
                                "Whisper could not decode this audio. "
                                "The file may be too short, silent, or not a valid audio stream."
                            ),
                        ) from exc
                    raise
        finally:
            if tmp_path and os.path.exists(tmp_path):
                os.remove(tmp_path)

        return {
            "transcript": result["text"],
            "language": result.get("language"),
            "segments": result.get("segments"),
        }
