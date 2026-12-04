"""Offline tests for the Windows LLM text tokenizer."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tokenizers import Tokenizer as HuggingFaceTokenizer
from tokenizers.models import BPE
from tokenizers.pre_tokenizers import ByteLevel
from tokenizers.processors import TemplateProcessing

from viya_cron.windows_llm.tokenizer.protocols import Tokenizer
from viya_cron.windows_llm.tokenizer.qwen import QwenTokenizer


class QwenTokenizerTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self._path = Path(directory.name) / "tokenizer.json"

        encoder = HuggingFaceTokenizer(
            BPE(vocab={"A": 0, "Ġ": 1, "Ċ": 2, "[BOS]": 3}, merges=[])
        )
        encoder.pre_tokenizer = ByteLevel(add_prefix_space=False)
        encoder.post_processor = TemplateProcessing(
            single="[BOS] $A", special_tokens=[("[BOS]", 3)]
        )
        encoder.save(str(self._path))

    def test_counts_original_text_without_adding_special_tokens(self) -> None:
        tokenizer: Tokenizer = QwenTokenizer(self._path)

        for text, expected in (("", 0), ("A", 1), (" A\n", 3), ("A", 1)):
            with self.subTest(text=text):
                count = tokenizer.count_tokens(text)
                self.assertIs(type(count), int)
                self.assertEqual(count, expected)

    def test_reuses_the_loaded_encoder(self) -> None:
        tokenizer = QwenTokenizer(str(self._path))
        self._path.unlink()

        self.assertEqual(tokenizer.count_tokens("A"), 1)
        self.assertEqual(tokenizer.count_tokens("A A"), 3)

    def test_propagates_missing_and_invalid_file_errors(self) -> None:
        invalid_path = self._path.with_name("invalid.json")
        invalid_path.write_text("not JSON", encoding="utf-8")

        for path in (self._path.with_name("missing.json"), invalid_path):
            with self.subTest(path=path.name):
                with self.assertRaises(Exception) as reference:
                    HuggingFaceTokenizer.from_file(str(path))
                with self.assertRaises(type(reference.exception)) as actual:
                    QwenTokenizer(path)
                self.assertEqual(str(actual.exception), str(reference.exception))
