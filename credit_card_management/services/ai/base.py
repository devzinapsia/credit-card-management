import base64
import json
import logging
import re
import time

import requests

from ..sanitize import mask_secret

_logger = logging.getLogger(__name__)

RETRY_STATUSES = {408, 409, 429, 500, 502, 503, 504, 529}


# Plain model names only (letters, digits, ".", "_", ":" and "-").
MODEL_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,99}")

class ReaderError(Exception):
    """Error while reading a statement.

    ``kind`` is one of: config, auth, rate_limit, too_large, bad_request,
    temporary, network, refused, truncated, invalid_response.
    The message never contains the credential.
    """

    def __init__(self, kind, message, status=None):
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status = status


class ReadResult:
    def __init__(self, payload, raw_text, model, input_tokens=None, output_tokens=None):
        self.payload = payload
        self.raw_text = raw_text
        self.model = model
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


class BaseStatementReader:
    """Send a PDF statement to an AI provider and get the structured payload.

    Subclasses implement :meth:`_build_request` and :meth:`_parse_response`.
    """

    provider = None
    default_model = None

    def __init__(self, api_key, model=None, timeout=300, max_retries=2,
                 max_output_tokens=32000, http=None, sleep=time.sleep):
        if not api_key:
            raise ReaderError("config", "The AI provider has no API key configured.")
        self.api_key = api_key
        self.model = model or self.default_model
        # The model name goes into the request (and into the Gemini URL), and
        # the parameter can be set without the settings screen.
        if not MODEL_NAME_RE.fullmatch(self.model or ""):
            raise ReaderError("config", "The AI model name is not valid.")
        self.timeout = timeout
        self.max_retries = max(int(max_retries or 0), 0)
        self.max_output_tokens = max_output_tokens
        self.http = http or requests
        self.sleep = sleep

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def read(self, pdf_bytes, prompt, schema):
        pdf_b64 = base64.b64encode(pdf_bytes).decode()
        url, headers, body = self._build_request(pdf_b64, prompt, schema)
        data = self._post(url, headers, body)
        return self._parse_response(data)

    # ------------------------------------------------------------------
    # To implement
    # ------------------------------------------------------------------
    def _build_request(self, pdf_b64, prompt, schema):
        raise NotImplementedError

    def _parse_response(self, data):
        raise NotImplementedError

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _mask(self, text):
        return mask_secret(text, secrets=(self.api_key,))

    def _error_detail(self, response):
        try:
            data = response.json()
        except ValueError:
            return self._mask((response.text or "")[:300])
        error = data.get("error") if isinstance(data, dict) else None
        if isinstance(error, dict):
            return self._mask(str(error.get("message") or error)[:300])
        return self._mask(str(error or data)[:300])

    def _post(self, url, headers, body):
        attempt = 0
        while True:
            attempt += 1
            try:
                response = self.http.post(url, headers=headers, json=body, timeout=self.timeout)
            except requests.Timeout:
                # Not retried: the provider may still be processing (and
                # billing) the request; the user decides to read again.
                raise ReaderError("network", "The AI provider did not answer in time.") from None
            except requests.RequestException as err:
                if attempt <= self.max_retries:
                    self._backoff(attempt)
                    continue
                # Never chain the original exception: it may contain the URL.
                raise ReaderError(
                    "network", "Could not reach the AI provider (%s)." % type(err).__name__,
                ) from None
            status = response.status_code
            if 200 <= status < 300:
                try:
                    return response.json()
                except ValueError:
                    raise ReaderError(
                        "invalid_response", "The AI provider answered with invalid JSON.", status,
                    ) from None
            detail = self._error_detail(response)
            if status in RETRY_STATUSES and attempt <= self.max_retries:
                _logger.info("AI provider %s returned %s, retrying (attempt %s)", self.provider, status, attempt)
                self._backoff(attempt, response.headers.get("retry-after"))
                continue
            if status in (401, 403):
                raise ReaderError("auth", "Authentication with the AI provider failed: %s" % detail, status)
            if status == 413:
                raise ReaderError("too_large", "The PDF is too large for the AI provider: %s" % detail, status)
            if status == 429:
                raise ReaderError("rate_limit", "The AI provider rate limit was reached: %s" % detail, status)
            if status in RETRY_STATUSES:
                raise ReaderError("temporary", "The AI provider is not available: %s" % detail, status)
            raise ReaderError("bad_request", "The AI provider rejected the request (%s): %s" % (status, detail), status)

    def _backoff(self, attempt, retry_after=None):
        try:
            delay = float(retry_after)
        except (TypeError, ValueError):
            delay = 2 ** attempt
        self.sleep(min(delay, 30))

    @staticmethod
    def _loads(text):
        text = (text or "").strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
        try:
            return json.loads(text)
        except ValueError:
            raise ReaderError("invalid_response", "The AI answer is not valid JSON.") from None
