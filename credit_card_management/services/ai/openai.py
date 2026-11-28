from .base import BaseStatementReader, ReaderError, ReadResult

API_URL = "https://api.openai.com/v1/responses"


class OpenAIStatementReader(BaseStatementReader):
    """OpenAI Responses API: base64 PDF input file + strict JSON schema."""

    provider = "openai"
    default_model = "gpt-6.2-sol"

    def _build_request(self, pdf_b64, prompt, schema):
        headers = {"content-type": "application/json", "authorization": "Bearer %s" % self.api_key}
        body = {
            "model": self.model,
            "input": [{
                "role": "user",
                "content": [
                    {
                        "type": "input_file",
                        "filename": "statement.pdf",
                        "file_data": "data:application/pdf;base64,%s" % pdf_b64,
                    },
                    {"type": "input_text", "text": prompt},
                ],
            }],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "credit_card_statement",
                    "schema": schema,
                    "strict": True,
                },
            },
            "max_output_tokens": self.max_output_tokens,
        }
        return API_URL, headers, body

    def _parse_response(self, data):
        if data.get("status") not in (None, "completed"):
            reason = (data.get("incomplete_details") or {}).get("reason")
            if reason == "max_output_tokens":
                raise ReaderError("truncated", "The AI answer was cut off (output token limit reached).")
            if reason == "content_filter":
                raise ReaderError("refused", "The AI provider filtered the answer.")
            raise ReaderError("invalid_response", "The AI answer is incomplete (%s)." % (reason or data.get("status")))
        texts = []
        for item in data.get("output") or []:
            if item.get("type") != "message":
                continue
            for content in item.get("content") or []:
                if content.get("type") == "refusal":
                    raise ReaderError("refused", "The AI provider refused to read the document.")
                if content.get("type") == "output_text":
                    texts.append(content.get("text", ""))
        text = "".join(texts)
        # Usage field names are read defensively (not verified in the docs).
        usage = data.get("usage") or {}
        return ReadResult(
            payload=self._loads(text),
            raw_text=text,
            model=data.get("model") or self.model,
            input_tokens=usage.get("input_tokens", usage.get("prompt_tokens")),
            output_tokens=usage.get("output_tokens", usage.get("completion_tokens")),
        )
