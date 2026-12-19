from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.conftest import LocalProject


@pytest.fixture
def tiny_pipeline(tmp_path: Path, local_project: LocalProject) -> Callable[..., Any]:
    import torch
    from transformers import (
        BertConfig,
        BertForMaskedLM,
        BertForQuestionAnswering,
        BertForSequenceClassification,
        BertForTokenClassification,
        BertModel,
        BertTokenizerFast,
        GPT2Config,
        GPT2LMHeadModel,
        T5Config,
        T5ForConditionalGeneration,
        pipeline,
    )

    torch.set_num_threads(1)
    vocab = [
        "[PAD]",
        "[UNK]",
        "[CLS]",
        "[SEP]",
        "[MASK]",
        "hello",
        "world",
        "good",
        "bad",
        ".",
    ]
    vocab_path = tmp_path / "vocab.txt"
    vocab_path.write_text("\n".join(vocab))
    tokenizer = BertTokenizerFast(vocab_file=str(vocab_path))
    tokenizer.chat_template = (
        "{% for message in messages %}{{ message['content'] }} {% endfor %}"
    )

    def make(task: str, *, half: bool = False, device: str = "cpu") -> Any:  # noqa: ANN401
        torch.manual_seed(42)
        config = BertConfig(
            vocab_size=len(vocab),
            hidden_size=8,
            num_hidden_layers=1,
            num_attention_heads=2,
            intermediate_size=16,
            max_position_embeddings=64,
        )
        classes = {
            "text-classification": BertForSequenceClassification,
            "zero-shot-classification": BertForSequenceClassification,
            "feature-extraction": BertModel,
            "token-classification": BertForTokenClassification,
            "question-answering": BertForQuestionAnswering,
            "fill-mask": BertForMaskedLM,
        }
        if task == "text-generation":
            model = GPT2LMHeadModel(
                GPT2Config(
                    vocab_size=len(vocab),
                    n_embd=8,
                    n_layer=1,
                    n_head=2,
                    n_positions=64,
                    bos_token_id=2,
                    eos_token_id=3,
                    pad_token_id=0,
                )
            )
        elif task in ("summarization", "translation"):
            model = T5ForConditionalGeneration(
                T5Config(
                    vocab_size=len(vocab),
                    d_model=8,
                    d_ff=16,
                    num_layers=1,
                    num_decoder_layers=1,
                    num_heads=2,
                    decoder_start_token_id=0,
                    eos_token_id=3,
                    pad_token_id=0,
                )
            )
            tokenizer.model_input_names = ["input_ids", "attention_mask"]
        else:
            model = classes[task](config)
        model.eval().to(device=device, dtype=torch.float16 if half else torch.float32)
        return pipeline(task, model=model, tokenizer=tokenizer, device=device)

    return make
