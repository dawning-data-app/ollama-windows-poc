"""Count text tokens using a local Qwen tokenizer definition."""

from pathlib import Path

from tokenizers import Tokenizer as HuggingFaceTokenizer

from viya_cron.windows_llm.tokenizer.protocols import Tokenizer


class QwenTokenizer(Tokenizer):
    """Load the caller-provided tokenizer once for repeated text counts."""

    def __init__(self, tokenizer_path: str | Path) -> None:
        self._tokenizer = HuggingFaceTokenizer.from_file(str(tokenizer_path))

    def count_tokens(self, text: str) -> int:
        return len(self._tokenizer.encode(text, add_special_tokens=False).ids)
