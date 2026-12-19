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


@pytest.fixture
def tiny_biogpt_pipeline(tmp_path: Path, local_project: LocalProject) -> Any:  # noqa: ANN401
    import json

    import torch
    from transformers import BioGptConfig, BioGptForCausalLM, BioGptTokenizer, pipeline

    pytest.importorskip("sacremoses")
    torch.set_num_threads(1)
    tokens = ["<unk>", "<s>", "</s>", "<pad>"]
    tokens += sorted(set("helloworld"))
    tokens += ["o</w>", "d</w>"]
    vocab = {token: index for index, token in enumerate(tokens)}
    vocab_path = tmp_path / "vocab.json"
    vocab_path.write_text(json.dumps(vocab))
    merges_path = tmp_path / "merges.txt"
    merges_path.write_text("\n")
    tokenizer = BioGptTokenizer(str(vocab_path), str(merges_path))
    torch.manual_seed(42)
    model = BioGptForCausalLM(
        BioGptConfig(
            vocab_size=len(vocab),
            hidden_size=8,
            num_hidden_layers=1,
            num_attention_heads=2,
            intermediate_size=16,
            max_position_embeddings=32,
        )
    ).eval()
    return pipeline(
        "text-generation",
        model=model,
        tokenizer=tokenizer,
        device="cpu",
        max_new_tokens=2,
        do_sample=False,
        temperature=1.0,
    )


@pytest.fixture
def tiny_t5_pipeline(tmp_path: Path, local_project: LocalProject) -> Any:  # noqa: ANN401
    import torch
    from transformers import T5Config, T5ForConditionalGeneration, T5Tokenizer, pipeline

    sentencepiece = pytest.importorskip("sentencepiece")
    torch.set_num_threads(1)
    corpus = tmp_path / "corpus.txt"
    corpus.write_text("hello world\ngood morning\nhello good world\n")
    prefix = str(tmp_path / "tokenizer")
    sentencepiece.SentencePieceTrainer.train(
        input=str(corpus),
        model_prefix=prefix,
        vocab_size=24,
        hard_vocab_limit=False,
        bos_id=-1,
        eos_id=1,
        unk_id=2,
        pad_id=0,
    )
    tokenizer = T5Tokenizer(
        vocab_file=prefix + ".model",
        legacy=True,
        extra_ids=0,
        model_max_length=48,
        padding_side="left",
        clean_up_tokenization_spaces=False,
    )
    torch.manual_seed(42)
    model = T5ForConditionalGeneration(
        T5Config(
            vocab_size=len(tokenizer),
            d_model=8,
            d_ff=16,
            num_layers=1,
            num_decoder_layers=1,
            num_heads=2,
            decoder_start_token_id=0,
            eos_token_id=1,
            pad_token_id=0,
        )
    ).eval()
    return pipeline(
        "translation",
        model=model,
        tokenizer=tokenizer,
        device="cpu",
        max_new_tokens=2,
        do_sample=False,
    )


@pytest.fixture
def tiny_marian_pipeline(tmp_path: Path, local_project: LocalProject) -> Any:  # noqa: ANN401
    import json

    import torch
    from transformers import MarianConfig, MarianMTModel, MarianTokenizer, pipeline

    sentencepiece = pytest.importorskip("sentencepiece")
    pytest.importorskip("sacremoses")
    torch.set_num_threads(1)
    corpus = tmp_path / "corpus.txt"
    corpus.write_text("hello world\ngood morning\nhello good world\n")
    prefix = str(tmp_path / "tokenizer")
    sentencepiece.SentencePieceTrainer.train(
        input=str(corpus),
        model_prefix=prefix,
        vocab_size=24,
        hard_vocab_limit=False,
        bos_id=-1,
        eos_id=0,
        unk_id=1,
        pad_id=2,
    )
    processor = sentencepiece.SentencePieceProcessor(model_file=prefix + ".model")
    vocab = {processor.id_to_piece(i): i for i in range(processor.get_piece_size())}
    vocab_path = tmp_path / "vocab.json"
    vocab_path.write_text(json.dumps(vocab))
    tokenizer = MarianTokenizer(
        source_spm=prefix + ".model",
        target_spm=prefix + ".model",
        vocab=str(vocab_path),
        pad_token="<pad>",
    )
    torch.manual_seed(42)
    model = MarianMTModel(
        MarianConfig(
            vocab_size=len(vocab),
            decoder_vocab_size=len(vocab),
            d_model=8,
            encoder_layers=1,
            decoder_layers=1,
            encoder_attention_heads=2,
            decoder_attention_heads=2,
            encoder_ffn_dim=16,
            decoder_ffn_dim=16,
            decoder_start_token_id=2,
            pad_token_id=2,
            eos_token_id=0,
        )
    ).eval()
    return pipeline(
        "translation",
        model=model,
        tokenizer=tokenizer,
        device="cpu",
        max_new_tokens=2,
        do_sample=False,
    )
