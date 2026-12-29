import unittest
from unittest.mock import patch

import requests

import ollama_server


class OllamaServerTests(unittest.TestCase):
    def test_refused_connection_starts_server_and_retries(self):
        with (
            patch.object(ollama_server.requests, "post",
                         side_effect=[requests.ConnectionError("refused"), "response"]),
            patch.object(ollama_server.requests, "get") as get,
            patch.object(ollama_server.shutil, "which", return_value="ollama"),
            patch.object(ollama_server.subprocess, "Popen") as popen,
        ):
            get.side_effect = [requests.ConnectionError("refused"), get.return_value]
            self.assertEqual(ollama_server.post("url"), "response")

        self.assertEqual(popen.call_args.args[0], ["ollama", "serve"])

    def test_error_from_a_responding_server_is_not_retried(self):
        with (
            patch.object(ollama_server.requests, "post",
                         side_effect=requests.ConnectionError("reset")) as post,
            patch.object(ollama_server.requests, "get"),
            patch.object(ollama_server.subprocess, "Popen") as popen,
        ):
            with self.assertRaises(requests.ConnectionError):
                ollama_server.post("url")

        post.assert_called_once()
        popen.assert_not_called()
