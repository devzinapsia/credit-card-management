from .base import BaseStatementReader, ReaderError, ReadResult

API_URL = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"
_BLOCKED = {"SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "RECITATION", "LANGUAGE", "OTHER"}


class GeminiStatementReader(BaseStatementReader):
    """Gemini generateContent: inline PDF + JSON schema output.

    The API key travels in the ``x-goog-api-key`` header, never in the URL,
    so it cannot leak through exception messages or proxy logs.
    """

    provider = "gemini"
    default_model = "gemini-3.8-flash"

    def _build_request(self, pdf_b64, prompt, schema):
        headers = {"content-type": "application/json", "x-goog-api-key": self.api_key}
        body = {
            "contents": [{
                "role": "user",
                "parts": [
                    {"inline_data": {"mime_type": "application/pdf", "data": pdf_b64}},
                    {"text": prompt},
                ],
            }],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "maxOutputTokens": self.max_output_tokens,
            },
        }
        return API_URL % self.model, headers, body

    def _parse_response(self, data):
        feedback = data.get("promptFeedback") or {}
        if feedback.get("blockReason"):
            raise ReaderError("refused", "The AI provider blocked the document (%s)." % feedback["blockReason"])
        candidates = data.get("candidates") or []
        if not candidates:
            raise ReaderError("invalid_response", "The AI provider returned no answer.")
        candidate = candidates[0]
        reason = candidate.get("finishReason")
        if reason == "MAX_TOKENS":
            raise ReaderError("truncated", "The AI answer was cut off (output token limit reached).")
        if reason in _BLOCKED:
            raise ReaderError("refused", "The AI provider stopped the answer (%s)." % reason)
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        usage = data.get("usageMetadata") or {}
        return ReadResult(
            payload=self._loads(text),
            raw_text=text,
            model=data.get("modelVersion") or self.model,
            input_tokens=usage.get("promptTokenCount"),
            output_tokens=usage.get("candidatesTokenCount"),
        )
