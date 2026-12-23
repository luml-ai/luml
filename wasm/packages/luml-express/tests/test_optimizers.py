import asyncio
import json
from typing import Any

import optuna
import pytest

from luml_express.prompt_optimization.dataclasses import Example, Field, LLMExample
from luml_express.prompt_optimization.graph import Graph
from luml_express.prompt_optimization.llm import LLM, InvalidLLMResponseError
from luml_express.prompt_optimization.nodes.gate import Gate
from luml_express.prompt_optimization.nodes.io import InputNode, OutputNode
from luml_express.prompt_optimization.nodes.processor import Processor
from luml_express.prompt_optimization.optimizers._base import BaseOptimizer
from luml_express.prompt_optimization.optimizers._eval import (
    BaseMetric,
    ExactMatch,
    LLMJudge,
)
from luml_express.prompt_optimization.optimizers._instruction_proposal import (
    propose_instructions,
)
from luml_express.prompt_optimization.optimizers.few_shot import RandomFewShotOptimizer
from luml_express.prompt_optimization.optimizers.jedi import JEDIOptimizer


class DummyLLM(LLM):
    async def generate(self, messages: list[dict[str, str]], out_schema: Any) -> str:
        return "{}"

    async def batch_generate(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        n_responses: int = 1,
    ) -> list[str]:
        return ["{}" for _ in range(n_responses)]


class DummyOptimizer(BaseOptimizer):
    async def optimize(self, examples: list[Example]) -> None:
        return None


class TraceGraph(Graph):
    def __init__(self, node: Processor) -> None:
        super().__init__()
        self.add_node(node, "node")
        self.node = node

    async def run(
        self, inputs: dict[str, Any], llm: LLM, trace: Any = None
    ) -> dict[str, Any]:
        if trace is not None:
            trace.add_example(self.node, str(inputs["id"]), str(inputs["id"]))
        return {"id": inputs["id"]}


class EvalGraph(Graph):
    async def run(
        self, inputs: dict[str, Any], llm: LLM, trace: Any = None
    ) -> dict[str, Any]:
        return {"prediction": inputs["value"] * 10}


class RecordingMetric(BaseMetric):
    def __init__(self) -> None:
        self.predictions: list[dict[str, Any]] = []
        self.targets: list[dict[str, Any]] = []

    async def score(
        self,
        predictions: list[dict[str, Any]],
        targets: list[dict[str, Any]],
        **kwargs: Any,
    ) -> float:
        self.predictions.extend(predictions)
        self.targets.extend(targets)
        return 1.0


def test_base_optimizer_sets_graph_attribute() -> None:
    graph = Graph()
    optimizer = DummyOptimizer(graph=graph)
    assert optimizer.graph is graph


def test_exact_match_metric_is_awaitable() -> None:
    score = asyncio.run(ExactMatch().score([{"x": 1}], [{"x": 1}]))
    assert score == 1.0


def test_random_few_shot_limits_examples_per_node() -> None:
    node = Processor([], [])
    graph = TraceGraph(node=node)
    optimizer = RandomFewShotOptimizer(
        graph=graph,
        max_training_examples=20,
        max_examples_per_node=2,
        llm=DummyLLM(),
    )

    examples = [Example(input={"id": idx}, output={"id": idx}) for idx in range(6)]

    asyncio.run(optimizer.optimize(examples))

    assert node._examples is not None and len(node._examples) == 2


def test_jedi_evaluate_passes_predictions_before_targets() -> None:
    metric = RecordingMetric()
    graph = EvalGraph()
    optimizer = JEDIOptimizer(
        graph=graph,
        student=DummyLLM(),
        teacher=DummyLLM(),
        metrics=[metric],
    )

    val = [
        Example(input={"value": 2}, output={"target": 4}),
        Example(input={"value": 3}, output={"target": 6}),
    ]

    score = asyncio.run(optimizer._evaluate(val=val, graph=graph))

    assert score == 1.0
    assert metric.predictions == [{"prediction": 20}, {"prediction": 30}]
    assert metric.targets == [{"target": 4}, {"target": 6}]


def processor_graph() -> tuple[Graph, Processor]:
    graph = Graph()
    entry = InputNode([Field("text", "str")])
    processor = Processor([Field("text", "str")], [Field("summary", "str")])
    exit_node = OutputNode([Field("summary", "str")])
    graph.add_node(entry, "input")
    graph.add_node(processor, "summarizer")
    graph.add_node(exit_node, "output")
    graph.connect(entry, "text", processor, "text")
    graph.connect(processor, "summary", exit_node, "summary")
    return graph, processor


def test_instruction_proposals_use_graph_names_and_keep_internal_keys() -> None:
    graph, processor = processor_graph()
    gate = Gate(Field("text", "str"), ["yes", "no"])
    graph.add_node(gate)
    prompts = []

    class CapturingLLM(DummyLLM):
        async def batch_generate(
            self,
            messages: list[dict[str, str]],
            temperature: float = 0.0,
            n_responses: int = 1,
        ) -> list[str]:
            prompts.append(messages[0]["content"])
            return ["instruction"] * n_responses

    proposals = asyncio.run(propose_instructions(graph, CapturingLLM(), 2))

    assert proposals == {
        id(processor): ["instruction"] * 2,
        id(gate): ["instruction"] * 2,
    }
    for prompt, name in zip(prompts, ["summarizer", "gate_3"], strict=True):
        assert graph.llm_repr() in prompt
        assert f"You are generating the instruction for node {name}." in prompt


class PartiallyMalformedLLM(DummyLLM):
    async def generate(self, messages: list[dict[str, str]], out_schema: Any) -> str:
        if json.loads(messages[-1]["content"])["text"] == "bad":
            return "Sure! Here is the JSON: {}"
        return '{"summary": "valid"}'


@pytest.mark.parametrize("texts", [["bad", "good"], ["bad", "bad"]])
def test_jedi_collect_examples_skips_exhausted_responses(texts: list[str]) -> None:
    graph, node = processor_graph()
    llm = PartiallyMalformedLLM()
    examples = [
        Example(input={"text": text}, output={"summary": "valid"}) for text in texts
    ]
    optimizer = JEDIOptimizer(graph, llm, llm, [ExactMatch()])

    trace = asyncio.run(optimizer._collect_examples(examples))

    assert [example.output for example in trace._examples.get(id(node), [])] == [
        '{"summary": "valid"}'
    ] * texts.count("good")


def test_few_shot_skips_exhausted_responses() -> None:
    graph, node = processor_graph()
    llm = PartiallyMalformedLLM()
    examples = [
        Example(input={"text": text}, output={"summary": "valid"})
        for text in ["bad", "good"]
    ]

    asyncio.run(RandomFewShotOptimizer(graph, 10, 2, llm).optimize(examples))

    assert node._examples is not None
    assert [example.output for example in node._examples] == ['{"summary": "valid"}']


def test_few_shot_raises_when_every_example_is_exhausted() -> None:
    graph, node = processor_graph()
    original = [LLMExample('{"text": "original"}', '{"summary": "original"}')]
    node.set_examples(original)
    llm = PartiallyMalformedLLM()
    examples = [
        Example(input={"text": "bad"}, output={"summary": "valid"}) for _ in range(2)
    ]

    with pytest.raises(InvalidLLMResponseError, match="any training example"):
        asyncio.run(RandomFewShotOptimizer(graph, 10, 2, llm).optimize(examples))

    assert node._examples == original


def test_few_shot_without_examples_keeps_the_graph() -> None:
    graph, node = processor_graph()
    original = [LLMExample('{"text": "original"}', '{"summary": "original"}')]
    node.set_examples(original)

    asyncio.run(RandomFewShotOptimizer(graph, 10, 2, DummyLLM()).optimize([]))

    assert node._examples == original


@pytest.mark.parametrize("optimizer_kind", ["few_shot", "jedi"])
def test_collect_examples_raises_unrelated_errors_without_waiting_for_other_rows(
    optimizer_kind: str,
) -> None:
    class FailsThenHangsLLM(DummyLLM):
        def __init__(self) -> None:
            self.calls = 0

        async def generate(
            self, messages: list[dict[str, str]], out_schema: Any
        ) -> str:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("provider unavailable")
            await asyncio.Event().wait()
            return "{}"

    graph, _ = processor_graph()
    llm = FailsThenHangsLLM()
    examples = [Example(input={"text": str(row)}, output={}) for row in range(3)]
    if optimizer_kind == "few_shot":
        optimizer = RandomFewShotOptimizer(graph, 10, 2, llm)
        operation = optimizer.optimize(examples)
    else:
        optimizer = JEDIOptimizer(graph, llm, llm, [ExactMatch()])
        operation = optimizer._collect_examples(examples)

    with pytest.raises(RuntimeError, match="provider unavailable"):
        asyncio.run(asyncio.wait_for(operation, timeout=1))


class TrialLLM(DummyLLM):
    def __init__(self, malformed_calls: float) -> None:
        self.calls = 0
        self.malformed_calls = malformed_calls

    async def generate(self, messages: list[dict[str, str]], out_schema: Any) -> str:
        self.calls += 1
        if self.calls <= self.malformed_calls:
            return "malformed"
        return '{"summary": "valid"}'

    async def batch_generate(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        n_responses: int = 1,
    ) -> list[str]:
        return ["candidate", "alternative"][:n_responses]


def test_jedi_continues_after_malformed_trial() -> None:
    graph, node = processor_graph()
    node.set_instruction("original")
    llm = TrialLLM(malformed_calls=3)
    optimizer = JEDIOptimizer(
        graph, llm, llm, [ExactMatch()], n_instructions_to_propose=1
    )
    val = [Example(input={"text": "example"}, output={"summary": "valid"})]

    asyncio.run(optimizer.optimize(val))

    assert node._instruction == "candidate"
    assert llm.calls == 5


def test_jedi_raises_when_no_trial_completes() -> None:
    graph, node = processor_graph()
    node.set_instruction("original")
    llm = TrialLLM(malformed_calls=float("inf"))
    optimizer = JEDIOptimizer(
        graph, llm, llm, [ExactMatch()], n_instructions_to_propose=1
    )
    val = [Example(input={"text": "example"}, output={"summary": "valid"})]

    with pytest.raises(InvalidLLMResponseError, match="any trial"):
        asyncio.run(optimizer.optimize(val))

    assert node._instruction == "original"
    assert llm.calls == 6


def test_jedi_raises_when_the_judge_never_returns_a_valid_score() -> None:
    class BrokenJudge(DummyLLM):
        async def generate(
            self, messages: list[dict[str, str]], out_schema: Any
        ) -> str:
            return "malformed"

    graph, node = processor_graph()
    node.set_instruction("original")
    optimizer = JEDIOptimizer(
        graph,
        TrialLLM(malformed_calls=0),
        BrokenJudge(),
        [LLMJudge("accuracy")],
    )
    val = [Example(input={"text": "example"}, output={"summary": "valid"})]

    with pytest.raises(InvalidLLMResponseError, match="any trial"):
        asyncio.run(optimizer.optimize(val))

    assert node._instruction == "original"


def row(text: str) -> Example:
    return Example(input={"text": text}, output={"summary": "valid"})


def test_jedi_evaluate_counts_exhausted_rows_as_zero_without_judging_them() -> None:
    graph, _ = processor_graph()
    llm = PartiallyMalformedLLM()
    metric = RecordingMetric()
    val = [row("bad"), row("good")]

    exact = JEDIOptimizer(graph, llm, llm, [ExactMatch()])
    score = asyncio.run(exact._evaluate(val, graph))
    recording = JEDIOptimizer(graph, llm, llm, [metric])
    asyncio.run(recording._evaluate(val, graph))

    assert score == 0.5
    assert metric.predictions == [{"summary": "valid"}]


def test_jedi_evaluate_raises_when_every_row_is_exhausted() -> None:
    graph, _ = processor_graph()
    llm = PartiallyMalformedLLM()
    optimizer = JEDIOptimizer(graph, llm, llm, [ExactMatch()])

    with pytest.raises(InvalidLLMResponseError, match="any validation example"):
        asyncio.run(optimizer._evaluate([row("bad"), row("bad")], graph))


def test_jedi_applies_candidate_despite_persistently_malformed_row() -> None:
    class Student(PartiallyMalformedLLM):
        async def generate(
            self, messages: list[dict[str, str]], out_schema: Any
        ) -> str:
            answer = await super().generate(messages, out_schema)
            if "original" in messages[0]["content"]:
                return answer.replace("valid", "wrong")
            return answer

    graph, node = processor_graph()
    node.set_instruction("original")
    optimizer = JEDIOptimizer(
        graph, Student(), TrialLLM(0), [ExactMatch()], train_fraction=0
    )
    asyncio.run(optimizer.optimize([row("bad"), row("good")]))

    assert node._instruction == "candidate"


def test_teacher_only_keeps_complete_matching_traces() -> None:
    first = Processor([Field("text", "str")], [Field("summary", "str")])
    final = Processor([Field("summary", "str")], [Field("answer", "str")])
    output = OutputNode([Field("answer", "str")])
    graph = Graph()
    entry = InputNode([Field("text", "str")])
    for node in (entry, first, final, output):
        graph.add_node(node)
    graph.connect(entry, "text", first, "text")
    graph.connect(first, "summary", final, "summary")
    graph.connect(final, "answer", output, "answer")

    class Teacher(DummyLLM):
        async def generate(
            self, messages: list[dict[str, str]], out_schema: Any
        ) -> str:
            inputs = json.loads(messages[-1]["content"])
            if "text" in inputs:
                return json.dumps({"summary": inputs["text"]})
            if inputs["summary"] == "malformed":
                return "bad"
            return json.dumps({"answer": inputs["summary"]})

    examples = [
        Example({"text": text}, {"answer": "correct"})
        for text in ["wrong", "malformed", "correct"]
    ]
    optimizer = JEDIOptimizer(graph, DummyLLM(), Teacher(), [ExactMatch()])
    trace = asyncio.run(optimizer._collect_examples(examples))
    assert [json.loads(e.input) for e in trace._examples[id(first)]] == [
        {"text": "correct"}
    ]
    assert [json.loads(e.output) for e in trace._examples[id(final)]] == [
        {"answer": "correct"}
    ]


def test_few_shot_does_not_keep_wrong_answers() -> None:
    graph, node = processor_graph()
    examples = [row("good"), Example({"text": "wrong"}, {"summary": "other"})]
    asyncio.run(
        RandomFewShotOptimizer(graph, 10, 2, PartiallyMalformedLLM()).optimize(examples)
    )
    assert node._examples is not None
    assert [json.loads(e.input) for e in node._examples] == [{"text": "good"}]


@pytest.mark.parametrize(
    ("scores", "winner"),
    [
        ([0, 0, 0], "original"),
        ([-1, -3, -2], "original"),
        ([-3, -1, -2, -3, -2], "alternative"),
        ([0, 0.5, 0.25, 0, 0], "original"),
        ([0, 0.5, 0.25, 0.6, 0.4], "candidate"),
    ],
)
def test_search_requires_an_improvement_after_full_rescoring(
    scores: list[float], winner: str
) -> None:
    seen: list[tuple[str, str]] = []

    class Student(DummyLLM):
        async def generate(
            self, messages: list[dict[str, str]], out_schema: Any
        ) -> str:
            prompt = messages[0]["content"]
            label = next(
                s for s in ("original", "candidate", "alternative") if s in prompt
            )
            seen.append((label, json.loads(messages[-1]["content"])["text"]))
            return '{"summary":"valid"}'

    class Metric(BaseMetric):
        async def score(
            self,
            predictions: list[dict[str, Any]],
            targets: list[dict[str, Any]],
            *,
            llm: LLM,
        ) -> float:
            return scores[(len(seen) - 1) // 3]

    graph, node = processor_graph()
    node.set_instruction("original")
    node.set_examples([LLMExample("before", "after")])
    optimizer = JEDIOptimizer(
        graph, Student(), TrialLLM(0), [Metric()], train_fraction=0
    )
    asyncio.run(optimizer.optimize([row(str(i)) for i in range(3)]))

    labels = ["original", "candidate", "alternative", "candidate", "alternative"]
    fixed_rows = [text for _, text in seen[:3]]
    assert sorted(fixed_rows) == [str(i) for i in range(3)]
    assert seen == [
        (label, text) for label in labels[: len(scores)] for text in fixed_rows
    ]
    assert node._instruction == winner
    assert node._examples == [LLMExample("before", "after")]


def test_search_prunes_a_weak_trial_against_the_current_best(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, list[str]] = {}
    learned: list[int] = []

    class Sampler(optuna.samplers.TPESampler):
        def sample_relative(
            self,
            study: optuna.Study,
            trial: optuna.trial.FrozenTrial,
            search_space: dict[str, optuna.distributions.BaseDistribution],
        ) -> dict[str, Any]:
            params = super().sample_relative(study, trial, search_space)
            if params:
                learned.append(trial.number)
            return params

    monkeypatch.setattr(optuna.samplers, "TPESampler", Sampler)

    class Student(DummyLLM):
        async def generate(
            self, messages: list[dict[str, str]], out_schema: Any
        ) -> str:
            prompt = messages[0]["content"]
            label = next(
                s for s in ("original", "candidate", "alternative") if s in prompt
            )
            seen.setdefault(label, []).append(
                json.loads(messages[-1]["content"])["text"]
            )
            return (
                '{"summary":"valid"}' if label == "candidate" else '{"summary":"wrong"}'
            )

    graph, node = processor_graph()
    node.set_instruction("original")
    optimizer = JEDIOptimizer(
        graph, Student(), TrialLLM(0), [ExactMatch()], train_fraction=0
    )
    asyncio.run(optimizer.optimize([row(str(i)) for i in range(16)]))

    assert learned
    assert len(seen["original"]) == 16
    assert seen["candidate"] == seen["original"] * 2
    assert 0 < len(seen["alternative"]) < 16
    assert seen["alternative"] == seen["original"][: len(seen["alternative"])]
    assert node._instruction == "candidate"


def test_seeded_search_uses_bounded_training_rows_and_separate_validation(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class Teacher(TrialLLM):
        def __init__(self) -> None:
            super().__init__(0)
            self.rows: list[str] = []
            self.proposal = ""

        async def batch_generate(
            self,
            messages: list[dict[str, str]],
            temperature: float = 0.0,
            n_responses: int = 1,
        ) -> list[str]:
            self.proposal = messages[0]["content"]
            return await super().batch_generate(messages, temperature, n_responses)

        async def generate(
            self, messages: list[dict[str, str]], out_schema: Any
        ) -> str:
            text = json.loads(messages[-1]["content"])["text"]
            self.rows.append(text)
            return json.dumps({"summary": "answer-" + text})

    class Student(DummyLLM):
        def __init__(self) -> None:
            self.calls: list[list[dict[str, str]]] = []

        async def generate(
            self, messages: list[dict[str, str]], out_schema: Any
        ) -> str:
            self.calls.append(messages)
            text = json.loads(messages[-1]["content"])["text"]
            if len(messages) > 2 and "candidate" in messages[0]["content"]:
                return json.dumps({"summary": "answer-" + text})
            return '{"summary":"wrong"}'

    examples = [
        Example({"text": f"private-{i:04}"}, {"summary": f"answer-private-{i:04}"})
        for i in range(500)
    ]
    original = examples[:]
    caplog.set_level("INFO")
    runs = []
    for _ in range(2):
        graph, node = processor_graph()
        student, teacher = Student(), Teacher()
        optimizer = JEDIOptimizer(
            graph,
            student,
            teacher,
            [ExactMatch()],
            max_validation_batch_size=8,
            call_budget=100,
        )
        asyncio.run(optimizer.optimize(examples))
        assert examples == original
        assert node._instruction == "candidate"
        assert node._examples and len(node._examples) == 8
        assert len(teacher.rows) <= 32
        assert 1 <= sum(text in teacher.proposal for text in teacher.rows) <= 3
        for text in teacher.rows:
            if text in teacher.proposal:
                assert "answer-" + text in teacher.proposal
        validation = {
            json.loads(messages[-1]["content"])["text"] for messages in student.calls
        }
        assert len(validation) == 8
        assert validation.isdisjoint(teacher.rows)
        assert all(text not in teacher.proposal for text in validation)
        assert len(student.calls) > 5 * len(validation)
        assert len(student.calls) + len(teacher.rows) + 2 <= 100
        runs.append((teacher.rows, teacher.proposal, student.calls, graph.to_dict()))
    assert runs[0] == runs[1]
    assert "Trial" in caplog.text
    assert "private-" not in caplog.text


@pytest.mark.parametrize("scores", [(5, 3), (3, 5), (4, 4), (5, 5)])
def test_only_examples_passing_every_judge_are_kept(scores: tuple[int, int]) -> None:
    class Teacher(DummyLLM):
        async def generate(
            self, messages: list[dict[str, str]], out_schema: Any
        ) -> str:
            if out_schema.fields[0].name == "score":
                index = 0 if "accuracy" in messages[0]["content"] else 1
                return json.dumps({"score": scores[index]})
            return '{"summary":"valid"}'

    graph, node = processor_graph()
    metrics = [LLMJudge("accuracy"), LLMJudge("clarity")]
    asyncio.run(
        RandomFewShotOptimizer(graph, 10, 2, Teacher(), metrics).optimize([row("good")])
    )
    assert bool(node._examples) == (min(scores) >= 4)
