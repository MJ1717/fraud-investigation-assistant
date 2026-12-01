"""Synthetic Responses API reply for offline tests."""
import json

import httpx


def response(fields):
    text = fields if isinstance(fields, str) else json.dumps(fields)
    return httpx.Response(200, request=httpx.Request("POST", "https://example.invalid"), json={
        "status": "completed", "usage": {"input_tokens": 20, "output_tokens": 15,
                                          "input_tokens_details": {"cached_tokens": 10}},
        "output": [{"type": "reasoning"}, {"type": "message", "content": [{"type": "output_text", "text": text}]}],
    })
