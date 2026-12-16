"""AURON must not start a local model server unless the user picked a local model."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.providers import ollama as ollama_mod  # noqa: E402
from core.providers.local_gguf import LocalGGUFProvider  # noqa: E402
from core.providers.ollama import OllamaProvider, local_model_selected  # noqa: E402

CLOUD = "gemini,xkiro,ollama,aimlapi,openrouter,local_gguf"
LOCAL = "ollama,local_gguf,gemini,aimlapi,xkiro,openrouter"


class LocalModelGateTests(unittest.TestCase):
    def setUp(self):
        OllamaProvider._start_attempted = False
        OllamaProvider._process = None

    def test_mode_follows_first_provider(self):
        with mock.patch.dict(os.environ, {"AI_PROVIDER_ORDER": CLOUD}):
            self.assertFalse(local_model_selected())
        with mock.patch.dict(os.environ, {"AI_PROVIDER_ORDER": LOCAL}):
            self.assertTrue(local_model_selected())

    def test_no_autostart_behind_cloud_models(self):
        env = {"AI_PROVIDER_ORDER": CLOUD, "OLLAMA_AUTOSTART": "1"}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(ollama_mod.subprocess, "Popen") as popen, \
                mock.patch.object(OllamaProvider, "_fetch_tags", return_value=None):
            self.assertFalse(OllamaProvider().available())
        popen.assert_not_called()

    def test_autostart_when_ollama_is_chosen(self):
        env = {"AI_PROVIDER_ORDER": LOCAL, "OLLAMA_AUTOSTART": "1",
               "OLLAMA_EXE": "ollama", "OLLAMA_MODEL": "qwen3:4b-instruct"}
        tags = iter([None, {"qwen3:4b-instruct"}, {"qwen3:4b-instruct"}])
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(ollama_mod.subprocess, "Popen") as popen, \
                mock.patch.object(ollama_mod.atexit, "register"), \
                mock.patch.object(OllamaProvider, "_fetch_tags", side_effect=lambda *a, **k: next(tags)):
            self.assertTrue(OllamaProvider().available())
        popen.assert_called_once()

    def test_short_keep_alive_as_fallback(self):
        with mock.patch.dict(os.environ, {"AI_PROVIDER_ORDER": CLOUD, "OLLAMA_KEEP_ALIVE": "30m"}):
            self.assertEqual(OllamaProvider().keep_alive(), "2m")
        with mock.patch.dict(os.environ, {"AI_PROVIDER_ORDER": LOCAL, "OLLAMA_KEEP_ALIVE": "30m"}):
            self.assertEqual(OllamaProvider().keep_alive(), "30m")

    def test_llama_server_not_launched_behind_cloud_models(self):
        import requests
        with mock.patch.dict(os.environ, {"AI_PROVIDER_ORDER": CLOUD}), \
                mock.patch("core.providers.local_gguf.requests.get",
                           side_effect=requests.RequestException), \
                mock.patch("core.providers.local_gguf.subprocess.Popen") as popen:
            self.assertFalse(LocalGGUFProvider().available())
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
