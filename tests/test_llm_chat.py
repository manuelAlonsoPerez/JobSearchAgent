"""Ollama chat retries a CPU load that exceeds the server's wait limit."""

from __future__ import annotations

import unittest

import httpx

from jobsearchagent.llm import chat


class OllamaChatRetryTests(unittest.TestCase):
    def test_retries_when_the_model_load_times_out(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            if calls["count"] < 3:
                return httpx.Response(
                    500,
                    json={
                        "error": "timed out waiting for llama-server to start responding"
                    },
                )
            return httpx.Response(
                200,
                json={
                    "message": {"role": "assistant", "content": "ok"},
                    "done_reason": "stop",
                },
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            text = chat(
                [{"role": "user", "content": "hi"}],
                model="writer",
                client=client,
            )
        self.assertEqual(text, "ok")
        self.assertEqual(calls["count"], 3)

    def test_other_server_errors_are_not_retried(self) -> None:
        calls = {"count": 0}

        def handler(request: httpx.Request) -> httpx.Response:
            calls["count"] += 1
            return httpx.Response(500, json={"error": "model runner crashed"})

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            with self.assertRaises(RuntimeError) as caught:
                chat(
                    [{"role": "user", "content": "hi"}],
                    model="writer",
                    client=client,
                )
        self.assertEqual(calls["count"], 1)
        self.assertIn("model runner crashed", str(caught.exception))
        self.assertNotIn("OLLAMA_LOAD_TIMEOUT", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
