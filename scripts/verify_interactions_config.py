#!/usr/bin/env python3
"""Offline regression checks for image resolution, reasoning and grounding.

This checks the JSON produced by the real Interactions client, not model
accuracy or whether the server actually uses a particular setting.
No API key, external image, network request, or paid inference is needed.
"""

import asyncio
import itertools
import json
import unittest

import httpx2
from google import genai

MODEL = "gemini-4-neon"
# Synthetic 1x1 PNG; no personal or external image data.
PIXEL = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8"
    "/x8AAwMCAO+jR1sAAAAASUVORK5CYII="
)
CASES = tuple(itertools.product(
    ("low", "high", "xhigh"), (None, "high"), (False, True)
))


class RequestConfigTest(unittest.TestCase):
    def assert_config(self, request, level, resolution, search):
        self.assertEqual(request.method, "POST")
        self.assertTrue(request.url.path.endswith("/interactions"))
        body = json.loads(request.content)
        self.assertEqual(body["model"], MODEL)
        self.assertEqual(body["generation_config"]["thinking_level"], level)
        self.assertEqual(len(body["input"]), 1)
        self.assertEqual(body["input"][0]["type"], "user_input")
        self.assertEqual(len(body["input"][0]["content"]), 1)
        image = body["input"][0]["content"][0]
        self.assertEqual(image["type"], "image")
        self.assertEqual(image["mime_type"], "image/png")
        self.assertEqual(image["data"], PIXEL)
        if resolution is None:
            self.assertNotIn("resolution", image)
        else:
            self.assertEqual(image["resolution"], resolution)
        if search:
            self.assertEqual(body["tools"], [{"type": "google_search"}])
        else:
            self.assertNotIn("tools", body)

    def verify_matrix(self, asynchronous):
        async def run():
            requests = []

            def handler(request):
                requests.append(request)
                return httpx2.Response(
                    200,
                    json={"id": "interactions/offline-test", "status": "completed"},
                )

            transport = httpx2.MockTransport(handler)
            # Inject both HTTP clients; neither can contact the network.
            with httpx2.Client(transport=transport, trust_env=False) as sync:
                async with httpx2.AsyncClient(
                    transport=transport, trust_env=False
                ) as async_http:
                    with genai.Client(
                        api_key="offline-test-key",
                        vertexai=False,
                        http_options={
                            "httpx_client": sync,
                            "httpx_async_client": async_http,
                        },
                    ) as client:
                        for level, resolution, search in CASES:
                            with self.subTest(
                                thinking=level, resolution=resolution, search=search
                            ):
                                image = {
                                    "type": "image",
                                    "data": PIXEL,
                                    "mime_type": "image/png",
                                }
                                if resolution is not None:
                                    image["resolution"] = resolution
                                kwargs = {
                                    "model": MODEL,
                                    "input": [image],
                                    "generation_config": {"thinking_level": level},
                                }
                                if search:
                                    kwargs["tools"] = [{"type": "google_search"}]
                                before = len(requests)
                                if asynchronous:
                                    await client.aio.interactions.create(**kwargs)
                                else:
                                    client.interactions.create(**kwargs)
                                self.assertEqual(len(requests), before + 1)
                                self.assert_config(
                                    requests[-1], level, resolution, search
                                )
            self.assertEqual(len(requests), len(CASES))

        asyncio.run(run())

    def test_sync(self):
        self.verify_matrix(asynchronous=False)

    def test_async(self):
        self.verify_matrix(asynchronous=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
