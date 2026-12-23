import logging
import math
import random
from collections.abc import Sequence
from copy import deepcopy
from itertools import batched
from statistics import fmean

import optuna
from optuna.distributions import BaseDistribution, CategoricalDistribution
from optuna.trial import TrialState

from luml_express.prompt_optimization.dataclasses import Example, LLMExample
from luml_express.prompt_optimization.graph import Graph
from luml_express.prompt_optimization.llm import (
    DEFAULT_CALL_BUDGET,
    LLM,
    CallBudget,
    CallBudgetExceeded,
    InvalidLLMResponseError,
    gather,
    training_budget,
)
from luml_express.prompt_optimization.nodes.io import IONode
from luml_express.prompt_optimization.optimizers._base import BaseOptimizer
from luml_express.prompt_optimization.optimizers._eval import BaseMetric, LLMJudge
from luml_express.prompt_optimization.optimizers._instruction_proposal import (
    propose_instructions,
)
from luml_express.prompt_optimization.optimizers._utils import run_examples
from luml_express.prompt_optimization.trace import Trace

logger = logging.getLogger(__name__)

_CHUNK_SIZE = 4
_FINALISTS = 2


class JEDIOptimizer(BaseOptimizer):
    "Joint Examples and DIrectives Optimizer"

    def __init__(
        self,
        graph: Graph,
        student: LLM,
        teacher: LLM,
        metrics: Sequence[BaseMetric],
        train_fraction: float = 0.75,
        max_training_examples: int = 32,
        max_examples_per_node: int = 8,
        max_validation_batch_size: int = 64,
        n_instructions_to_propose: int = 2,
        n_demo_sets: int = 8,
        call_budget: int = DEFAULT_CALL_BUDGET,
        task_description: str | None = None,
    ) -> None:
        if not metrics:
            raise ValueError("At least one metric is required for optimization.")
        if not 0 <= train_fraction < 1:
            raise ValueError("train_fraction must leave rows for validation.")

        self.graph = graph
        self.student = student
        self.teacher = teacher
        self.metrics = metrics
        self.train_fraction = train_fraction
        self.max_training_examples = max_training_examples
        self.max_examples_per_node = max_examples_per_node
        self.max_validation_batch_size = max_validation_batch_size
        self.n_instructions_to_propose = n_instructions_to_propose
        self.task_description = task_description
        self.n_demo_sets = n_demo_sets
        self.call_budget = call_budget

    async def _collect_examples(self, training_examples: list[Example]) -> Trace:
        trace = Trace()
        await run_examples(
            self.graph, training_examples, self.teacher, trace, self.metrics
        )
        return trace

    async def optimize(self, examples: list[Example]) -> None:
        if not examples:
            raise ValueError("Optimization requires validation examples.")
        rng = random.Random(42)
        rows = rng.sample(examples, len(examples))
        split = int(len(rows) * self.train_fraction)
        nodes = sum(not isinstance(node, IONode) for node in self.graph.nodes.values())
        row_cost = nodes + sum(isinstance(m, LLMJudge) for m in self.metrics)
        if not nodes:
            return

        with training_budget(self.student, self.teacher, self.call_budget) as budget:
            proposal_cost = nodes * self.n_instructions_to_propose
            available = (budget.remaining - proposal_cost) // row_cost
            # At minimum, score the baseline and a candidate, then verify the candidate.
            if available < (4 if split else 3):
                raise ValueError(
                    "Insufficient call budget for search and re-evaluation"
                )
            train_size = min(split, self.max_training_examples, max(1, available // 4))
            train = rows[:train_size]
            trace = await self._collect_examples(train)
            instructions = await propose_instructions(
                graph=self.graph,
                llm=self.teacher,
                n_instructions=self.n_instructions_to_propose,
                task_description=self.task_description,
                examples=train,
            )
            instructions = {
                key: list(dict.fromkeys(values)) for key, values in instructions.items()
            }
            demos: dict[int, list[list[LLMExample]]] = {}
            for node in self.graph.nodes.values():
                pool = trace._examples.get(id(node), [])
                if not pool:
                    continue
                sets = []
                for _ in range(self.n_demo_sets):
                    sample = rng.sample(
                        pool, min(len(pool), self.max_examples_per_node)
                    )
                    if sample not in sets:
                        sets.append(sample)
                demos[id(node)] = sets

            # Leave room for the baseline, TPE search and two full re-evaluations.
            size = min(
                self.max_validation_batch_size,
                max(1, budget.remaining // ((4 + _FINALISTS) * row_cost)),
            )
            val = rows[split : split + size]
            baseline, finalists = await self._optimize_optuna(
                val, instructions, demos, budget, row_cost
            )

            best_score = baseline
            best_params = None
            for params in finalists:
                candidate = deepcopy(self.graph)
                self._select_params(candidate, params, instructions, demos)
                try:
                    score = await self._evaluate(val, candidate)
                except InvalidLLMResponseError:
                    continue
                except CallBudgetExceeded:
                    break
                if score > best_score:
                    best_score = score
                    best_params = params
            if best_score == -math.inf:
                raise InvalidLLMResponseError(
                    "Optimization failed: the LLM returned no valid structured response "
                    "in any trial."
                )
            if best_params is not None:
                self._select_params(self.graph, best_params, instructions, demos)
            logger.info(
                "Selected score %.4f with %d calls left", best_score, budget.remaining
            )

    def _select_params(
        self,
        graph: Graph,
        params: dict[str, int],
        instructions: dict[int, list[str]],
        demos: dict[int, list[list[LLMExample]]],
    ) -> None:
        for name, original in self.graph.nodes.items():
            if index := params.get(f"{name}:instruction"):
                graph.nodes[name].set_instruction(instructions[id(original)][index - 1])
            if index := params.get(f"{name}:examples"):
                graph.nodes[name].set_examples(demos[id(original)][index - 1])

    async def _evaluate(
        self, val: list[Example], graph: Graph, trial: optuna.Trial | None = None
    ) -> float:
        async def score_row(row: Example) -> float | None:
            try:
                prediction = await graph.run(row.input, self.student)
                scores = [
                    await metric.score([prediction], [row.output], llm=self.teacher)
                    for metric in self.metrics
                ]
                return fmean(scores)
            except InvalidLLMResponseError:
                return None

        scores: list[float | None] = []
        for chunk in batched(val, _CHUNK_SIZE):
            results = await gather(*(score_row(row) for row in chunk))
            for score in results:
                if trial is not None:
                    trial.report(score or 0.0, len(scores))
                scores.append(score)
            if trial is not None and len(scores) < len(val) and trial.should_prune():
                raise optuna.TrialPruned
        if all(score is None for score in scores):
            raise InvalidLLMResponseError(
                "The LLM returned no valid structured response "
                "for any validation example."
            )
        return fmean(score or 0.0 for score in scores)

    async def _optimize_optuna(
        self,
        val: list[Example],
        instructions: dict[int, list[str]],
        demos: dict[int, list[list[LLMExample]]],
        budget: CallBudget,
        row_cost: int,
    ) -> tuple[float, list[dict[str, int]]]:
        space: dict[str, BaseDistribution] = {}
        combinations = 1
        for name, node in self.graph.nodes.items():
            for kind, choices in (("instruction", instructions), ("examples", demos)):
                if options := choices.get(id(node)):
                    count = len(options) + 1
                    combinations *= count
                    space[f"{name}:{kind}"] = CategoricalDistribution(range(count))

        study = optuna.create_study(
            sampler=optuna.samplers.TPESampler(
                seed=42, multivariate=True, n_startup_trials=2
            ),
            pruner=optuna.pruners.WilcoxonPruner(n_startup_steps=_CHUNK_SIZE),
            direction="maximize",
        )
        # Zero keeps the node's original instructions and examples in every dimension.
        study.enqueue_trial(dict.fromkeys(space, 0))
        study.enqueue_trial(dict.fromkeys(space, 1))
        cost = len(val) * row_cost
        if not cost or budget.remaining < 3 * cost:
            raise ValueError("Insufficient call budget for search and re-evaluation")
        budget.reserved = min(_FINALISTS, budget.remaining // cost - 2) * cost
        seen: set[tuple[int, ...]] = set()
        duplicates = 0
        baseline = -math.inf
        candidates: list[tuple[float, dict[str, int]]] = []
        while len(seen) < combinations and budget.remaining - budget.reserved >= cost:
            trial = study.ask(space)
            key = tuple(trial.params.values())
            if key in seen:
                study.tell(trial, state=TrialState.PRUNED)
                duplicates += 1
                if duplicates >= 10:
                    break
                continue
            seen.add(key)
            duplicates = 0
            graph = deepcopy(self.graph)
            self._select_params(graph, trial.params, instructions, demos)
            try:
                score = await self._evaluate(val, graph, trial)
            except optuna.TrialPruned:
                study.tell(trial, state=TrialState.PRUNED)
                continue
            except InvalidLLMResponseError:
                study.tell(trial, state=TrialState.FAIL)
                continue
            except CallBudgetExceeded:
                study.tell(trial, state=TrialState.FAIL)
                break
            study.tell(trial, score)
            logger.info(
                "Trial %d scored %.4f on %d rows", trial.number, score, len(val)
            )
            if trial.number == 0:
                baseline = score
            elif score > baseline:
                candidates.append((score, trial.params))

        budget.reserved = 0
        candidates.sort(key=lambda result: result[0], reverse=True)
        return baseline, [params for _, params in candidates[:_FINALISTS]]
