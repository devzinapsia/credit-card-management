"""Provider abstraction for reading statements with an AI service.

Business code only talks to :func:`get_reader` and :class:`BaseStatementReader`;
each provider lives in its own adapter module.
"""

from .base import BaseStatementReader, ReaderError, ReadResult
from .claude import ClaudeStatementReader
from .gemini import GeminiStatementReader
from .openai import OpenAIStatementReader

READERS = {
    reader.provider: reader
    for reader in (ClaudeStatementReader, GeminiStatementReader, OpenAIStatementReader)
}


def get_reader(provider, **kwargs):
    reader_class = READERS.get(provider)
    if not reader_class:
        raise ReaderError("config", "Unknown AI provider %r." % (provider,))
    return reader_class(**kwargs)
