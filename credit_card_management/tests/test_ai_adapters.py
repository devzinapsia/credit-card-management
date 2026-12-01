import json

import requests

from odoo.tests import BaseCase, tagged

from ..services.ai import ReaderError, get_reader
from ..services.statement_schema import STATEMENT_JSON_SCHEMA, validate_and_normalize
from .common import FAKE_KEY, PAYLOAD

PDF = b"%PDF-1.4 fake"


class FakeResponse:
    def __init__(self, status, data=None, headers=None):
        self.status_code = status
        self._data = data
        self.headers = headers or {}
        self.text = json.dumps(data) if data is not None else ""

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


class FakeHttp:
    """Records the requests; answers with the queued responses. No network."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers, "json": json, "timeout": timeout})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def reader(provider, *responses, **kwargs):
    http = FakeHttp(*responses)
    sleeps = []
    return get_reader(provider, api_key=FAKE_KEY, http=http, sleep=sleeps.append, **kwargs), http, sleeps


@tagged("post_install", "-at_install")
class TestAiAdapters(BaseCase):

    def test_claude_request_and_response(self):
        answer = {"model": "claude-sonnet-5-5", "stop_reason": "end_turn",
                  "content": [{"type": "text", "text": json.dumps(PAYLOAD)}],
                  "usage": {"input_tokens": 10, "output_tokens": 20}}
        adapter, http, _sleeps = reader("claude", FakeResponse(200, answer))
        result = adapter.read(PDF, "prompt", STATEMENT_JSON_SCHEMA)
        call = http.calls[0]
        self.assertEqual(call["url"], "https://api.anthropic.com/v1/messages")
        self.assertEqual(call["headers"]["x-api-key"], FAKE_KEY)
        self.assertIn("anthropic-version", call["headers"])
        document = call["json"]["messages"][0]["content"][0]
        self.assertEqual(document["type"], "document")
        self.assertEqual(document["source"]["media_type"], "application/pdf")
        self.assertEqual(call["json"]["output_config"]["format"]["type"], "json_schema")
        self.assertNotIn("tool_choice", call["json"])
        self.assertNotIn("thinking", call["json"])
        self.assertEqual(call["json"]["model"], "claude-sonnet-5-5")
        self.assertEqual(result.payload, PAYLOAD)
        self.assertEqual((result.input_tokens, result.output_tokens), (10, 20))

    def test_claude_truncated_and_refused(self):
        adapter, _http, _sleeps = reader("claude", FakeResponse(200, {"stop_reason": "max_tokens", "content": []}))
        with self.assertRaises(ReaderError) as ctx:
            adapter.read(PDF, "p", {})
        self.assertEqual(ctx.exception.kind, "truncated")
        adapter, _http, _sleeps = reader("claude", FakeResponse(200, {"stop_reason": "refusal", "content": []}))
        with self.assertRaises(ReaderError) as ctx:
            adapter.read(PDF, "p", {})
        self.assertEqual(ctx.exception.kind, "refused")

    def test_gemini_key_in_header_not_url(self):
        answer = {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": json.dumps(PAYLOAD)}]}}],
                  "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 6}}
        adapter, http, _sleeps = reader("gemini", FakeResponse(200, answer))
        result = adapter.read(PDF, "prompt", STATEMENT_JSON_SCHEMA)
        call = http.calls[0]
        self.assertNotIn(FAKE_KEY, call["url"])
        self.assertIn("gemini-3.8-flash:generateContent", call["url"])
        self.assertEqual(call["headers"]["x-goog-api-key"], FAKE_KEY)
        self.assertEqual(call["json"]["contents"][0]["parts"][0]["inline_data"]["mime_type"], "application/pdf")
        self.assertEqual(call["json"]["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(result.payload, PAYLOAD)
        self.assertEqual(result.input_tokens, 5)

    def test_gemini_max_tokens(self):
        answer = {"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "{"}]}}]}
        adapter, _http, _sleeps = reader("gemini", FakeResponse(200, answer))
        with self.assertRaises(ReaderError) as ctx:
            adapter.read(PDF, "p", {})
        self.assertEqual(ctx.exception.kind, "truncated")

    def test_openai_request_and_incomplete(self):
        answer = {"status": "completed", "model": "gpt-6.2-sol", "output": [
            {"type": "message", "content": [{"type": "output_text", "text": json.dumps(PAYLOAD)}]},
        ], "usage": {"input_tokens": 3, "output_tokens": 4}}
        adapter, http, _sleeps = reader("openai", FakeResponse(200, answer))
        result = adapter.read(PDF, "prompt", STATEMENT_JSON_SCHEMA)
        call = http.calls[0]
        self.assertEqual(call["headers"]["authorization"], "Bearer %s" % FAKE_KEY)
        file_part = call["json"]["input"][0]["content"][0]
        self.assertTrue(file_part["file_data"].startswith("data:application/pdf;base64,"))
        self.assertTrue(call["json"]["text"]["format"]["strict"])
        self.assertEqual(result.payload, PAYLOAD)
        adapter, _http, _sleeps = reader("openai", FakeResponse(200, {
            "status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"},
        }))
        with self.assertRaises(ReaderError) as ctx:
            adapter.read(PDF, "p", {})
        self.assertEqual(ctx.exception.kind, "truncated")

    def test_retry_on_overload_then_success(self):
        answer = {"stop_reason": "end_turn", "content": [{"type": "text", "text": "{\"a\": 1}"}]}
        adapter, http, sleeps = reader(
            "claude", FakeResponse(529, {"error": {"message": "overloaded"}}), FakeResponse(200, answer),
        )
        self.assertEqual(adapter.read(PDF, "p", {}).payload, {"a": 1})
        self.assertEqual(len(http.calls), 2)
        self.assertEqual(len(sleeps), 1)

    def test_no_retry_on_auth_and_secret_masked(self):
        adapter, http, sleeps = reader(
            "claude", FakeResponse(401, {"error": {"message": "invalid x-api-key %s" % FAKE_KEY}}),
        )
        with self.assertRaises(ReaderError) as ctx:
            adapter.read(PDF, "p", {})
        self.assertEqual(ctx.exception.kind, "auth")
        self.assertEqual(len(http.calls), 1)
        self.assertFalse(sleeps)
        self.assertNotIn(FAKE_KEY, ctx.exception.message)

    def test_network_error_does_not_leak_url(self):
        error = requests.ConnectionError("https://x/?key=%s" % FAKE_KEY)
        adapter, http, _sleeps = reader("gemini", error, error, error)
        with self.assertRaises(ReaderError) as ctx:
            adapter.read(PDF, "p", {})
        self.assertEqual(len(http.calls), 3)
        self.assertNotIn(FAKE_KEY, str(ctx.exception))
        self.assertIsNone(ctx.exception.__cause__)

    def test_timeout_is_not_retried(self):
        adapter, http, sleeps = reader("claude", requests.Timeout("slow"), FakeResponse(200, {}))
        with self.assertRaises(ReaderError) as ctx:
            adapter.read(PDF, "p", {})
        self.assertEqual(ctx.exception.kind, "network")
        self.assertEqual(len(http.calls), 1)
        self.assertFalse(sleeps)

    def test_missing_key(self):
        with self.assertRaises(ReaderError) as ctx:
            get_reader("claude", api_key="")
        self.assertEqual(ctx.exception.kind, "config")

    def test_schema_objects_are_strict(self):
        def walk(node):
            if isinstance(node, dict):
                if node.get("type") == "object":
                    self.assertIs(node["additionalProperties"], False)
                    self.assertEqual(sorted(node["required"]), sorted(node["properties"]))
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)
        walk(STATEMENT_JSON_SCHEMA)

    def test_request_has_only_pdf_prompt_and_schema(self):
        """The AI only reads the PDF: no tools, nothing it could call back."""
        expected = {
            "claude": {"model", "max_tokens", "messages", "output_config"},
            "gemini": {"contents", "generationConfig"},
            "openai": {"model", "input", "text", "max_output_tokens"},
        }
        for provider, keys in expected.items():
            adapter, http, _sleeps = reader(provider, FakeResponse(200, {}))
            try:
                adapter.read(PDF, "prompt", STATEMENT_JSON_SCHEMA)
            except ReaderError:
                pass  # the empty answer is irrelevant here
            body = http.calls[0]["json"]
            self.assertFalse({"tools", "tool_choice", "functions", "mcp_servers"} & set(body), provider)
            self.assertLessEqual(set(body), keys | {"system", "temperature", "store"}, provider)

    def test_schema_within_claude_union_limit(self):
        """Claude rejects schemas with more than 16 nullable (union) properties."""
        def unions(node):
            if isinstance(node, dict):
                own = 1 if ("anyOf" in node or isinstance(node.get("type"), list)) else 0
                return own + sum(unions(value) for value in node.values())
            if isinstance(node, list):
                return sum(unions(value) for value in node)
            return 0
        self.assertLessEqual(unions(STATEMENT_JSON_SCHEMA), 16)

    def test_empty_values_mean_no_value(self):
        payload = json.loads(json.dumps(PAYLOAD))
        line = payload["transactions"][0]
        line.update({"reference": "", "notes": " ", "converted_currency": "",
                     "installment_number": 0, "installment_total": 0})
        data, issues = validate_and_normalize(payload)
        result = data["transactions"][0]
        for field in ("reference", "notes", "converted_currency", "installment_number", "installment_total"):
            self.assertIsNone(result[field], field)
        self.assertFalse(result["issues"])

    def test_validation_normalizes(self):
        payload = json.loads(json.dumps(PAYLOAD))
        payload["transactions"][2]["currency"] = "U$S"
        payload["transactions"][3]["installment_number"] = 7  # 7/6 is inconsistent
        payload["transactions"][4]["amount"] = "1,99"  # not a number: line skipped
        data, issues = validate_and_normalize(payload)
        self.assertEqual(data["transactions"][2]["currency"], "USD")
        self.assertIsNone(data["transactions"][3]["installment_number"])
        self.assertTrue(data["transactions"][3]["issues"])
        self.assertEqual(len(data["transactions"]), 7)
        self.assertTrue(any(issue.index == 4 for issue in issues))
