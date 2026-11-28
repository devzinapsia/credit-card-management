from .base import BaseStatementReader, ReaderError, ReadResult

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"


class ClaudeStatementReader(BaseStatementReader):
    """Anthropic Messages API: PDF document block + JSON schema output."""

    provider = "claude"
    default_model = "claude-sonnet-5-5"

    def _build_request(self, pdf_b64, prompt, schema):
        headers = {
            "content-type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": API_VERSION,
        }
        body = {
            "model": self.model,
            "max_tokens": self.max_output_tokens,
            "messages": [{
                "role": "user",
                "content": [
                    {
                        "type": "document",
                        "source": {"type": "base64", "media_type": "application/pdf", "data": pdf_b64},
                    },
                    {"type": "text", "text": prompt},
                ],
            }],
            "output_config": {
                "effort": "medium",
                "format": {"type": "json_schema", "schema": schema},
            },
        }
        return API_URL, headers, body

    def _parse_response(self, data):
        stop_reason = data.get("stop_reason")
        if stop_reason == "refusal":
            raise ReaderError("refused", "The AI provider refused to read the document.")
        if stop_reason == "max_tokens":
            raise ReaderError("truncated", "The AI answer was cut off (output token limit reached).")
        text = "".join(
            block.get("text", "") for block in data.get("content") or [] if block.get("type") == "text"
        )
        usage = data.get("usage") or {}
        return ReadResult(
            payload=self._loads(text),
            raw_text=text,
            model=data.get("model") or self.model,
            input_tokens=usage.get("input_tokens"),
            output_tokens=usage.get("output_tokens"),
        )
