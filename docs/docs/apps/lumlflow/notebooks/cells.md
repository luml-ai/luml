---
sidebar_label: 'Writing cells'
sidebar_position: 3
title: Writing cells
---

# Writing cells

A cell is one Python file in the `cells/` folder of a notebook. The file contains one class. The class tells Flow three things:

- which inputs the cell uses (`consumes`),
- which outputs the cell makes (`produces`),
- how to make the outputs (`materialize`).

```python
# cells/train_model.py


class TrainModel:
    """Train the churn model on the prepared features."""

    consumes = {"train": "features.train_split"}
    produces = {"model": "model", "run": "experiment"}
    params = {"C": 1.0, "seed": 1337}

    def materialize(self, ctx, train):
        from sklearn.linear_model import LogisticRegression

        ctx.seed()
        model = LogisticRegression(C=self.params["C"])
        model.fit(train.drop(columns="churned"), train["churned"])
        ctx.tracker.log_params(self.params)
        return {"model": model, "run": ctx.tracker.record}
```

Flow reads `consumes`, `produces` and `params` without running the file. Write them as plain values, not as code that computes them.

## The name of a cell

The file name is the name of the cell. In the example, the name is `train_model`. Flow, the terminal commands and agents all use this name. Cells have no numbers.

## Inputs

`consumes` connects the cell to outputs of other cells. Write each input as `"<cell>.<output>"`. Each key becomes an argument of `materialize`. In the example, `train` gets the output `train_split` of the cell `features`.

If only one cell makes an output with that name, you can write only the output name, for example `"train_split"`. Flow then changes it to the full name for you.

Cells do not share variables. They share data only through inputs and outputs. So the graph that you see is the graph that Flow runs.

## Outputs

`produces` gives each output a name and a role. `materialize` returns a dict with the same keys. There are four roles:

| Role | Use it for |
| --- | --- |
| `asset` | Any value: a table, a plot, a dict of metrics, text. |
| `dataset` | A data table that other cells use as data. |
| `model` | A trained model that you want to upload to LUML. |
| `experiment` | A record in the Experiments tracker. |

Flow finds out how to save and show a value from the value itself. For example, a pandas DataFrame shows as a table, and a dict of numbers shows as metrics.

### Model outputs

A `model` output is what *Upload to LUML* packages. It must be the fitted model object itself, returned as is, from sklearn, xgboost, lightgbm, catboost or langgraph, or an `onnx.ModelProto`, or the `ModelReference` that `ctx.tracker.log_model` returns. Packaging uses a sample of the model's inputs. sklearn needs the sample. xgboost and lightgbm use it when it is there. catboost, langgraph and onnx do not use it. Flow takes the sample from the first rows of a dataframe the cell consumes, so consume the training frame as an input instead of loading it inside the cell. A torch model takes tensors or arrays, not a dataframe, and Flow recognises only a module built from `torch.nn` classes alone, so package it in the cell with `ctx.tracker.log_model(model, inputs=sample, flavor="torch")` and return that `ModelReference`. A transformers pipeline takes texts, not a dataframe, so package it in the cell with `ctx.tracker.log_model(pipeline, inputs=texts, flavor="transformers")` and return that `ModelReference`. A Keras model takes tensors or arrays too, and a cell that returns one as is fails, so package it in the cell with `ctx.tracker.log_model(model, inputs=sample, flavor="keras")` and return that `ModelReference`. Anything else, such as a dict of weights, numpy arrays, a custom class or metrics, is an `asset`. A cell that declares `model` and returns something else fails, and the error says what it returned.

Logging a model with `ctx.tracker.log_model` links it to the run's experiment. That is a different thing from returning the model as a `model` output.

Some flavors must be packaged in the cell, such as Pydantic AI agents and DSPy programs. LUML rebuilds them from code, so a cell that returns one as is fails. Build the model in a function, package it with `ctx.tracker.log_model` and return the `ModelReference`. `ctx.tracker` needs an `experiment` output:

```python
# cells/support_agent.py


class SupportAgent:
    """Package the support agent."""

    produces = {"model": "model", "run": "experiment"}

    def materialize(self, ctx):
        from pydantic_ai import Agent

        def make_agent():
            return Agent(
                "openai:gpt-4o-mini",
                instructions="Answer briefly.",
                defer_model_check=True,  # the key is read when the agent runs
            )

        model = ctx.tracker.log_model(
            make_agent, flavor="pydantic_ai", env_vars=["OPENAI_API_KEY"]
        )
        return {"model": model, "run": ctx.tracker.record}
```

An agent defined in a module of the project can be passed as it is, or as `"module::agent"`.

DSPy programs are packaged in the cell the same way. Keep a DSPy program in a module of the project, for example `qa_program.py` with `program = dspy.ChainOfThought(QA)`, and package it in the cell while its LM is configured. The LM settings are saved with the program. The API key is not saved: `env_vars` names the variable the deployment must supply.

```python
# cells/optimize_qa.py


class OptimizeQa:
    """Optimize the QA program and package it for LUML."""

    produces = {"model": "model", "run": "experiment"}

    def materialize(self, ctx):
        import dspy

        import qa_program

        trainset = [
            dspy.Example(question="What is 1 + 2?", answer=3).with_inputs("question"),
        ]
        with dspy.context(lm=dspy.LM("openai/gpt-4o-mini")):
            qa_program.program = dspy.LabeledFewShot(k=1).compile(
                qa_program.program, trainset=trainset
            )
            model = ctx.tracker.log_model(
                "qa_program::program", flavor="dspy", env_vars=["OPENAI_API_KEY"]
            )
        return {"model": model, "run": ctx.tracker.record}
```

A zero-argument function defined in the cell that returns the program works in place of `"qa_program::program"`.

### Experiment outputs

An `experiment` output must be `ctx.tracker.record`. `ctx.tracker` writes to the Experiments tracker. Use it to log params, metrics, models, evals, traces and files. The notebook keeps a link to the experiment, and the experiment itself lives only in the tracker. Use **Open in Experiments** in the cell menu to open it.

A cell that declares or consumes an `experiment` output needs `luml-sdk` in the project environment. Add it with `uv add luml-sdk`.

## Params

Put settings in `params`. `ctx.seed()` uses `params["seed"]` to make the run repeatable. When you change `params`, Flow makes a new version of the cell.

## Packages

Add `env_sensitive = True` to a cell class if its result depends on the versions of the installed packages. Flow then marks the cell as out of date when the packages of the project change. See [Python environment](./environment.md).

## Imports

Put imports inside `materialize`, not at the top of the file. The file header that Flow makes for a new cell is the only import a cell needs at the top.

Shared code, such as a `helpers.py` file next to the notebook, works the same way. Import it inside `materialize`. When you change a shared file, Flow marks all cells as out of date and names the file as the cause.

## Files

Read data files through `ctx.workspace_dir` (the project folder) and `ctx.flow_dir` (the notebook folder). Flow cannot see changes inside these files. So Flow does not reuse old results of a cell that reads them.

Each run gets an empty folder to work in. To keep a file, return it as an output.

## Note cells

A class with only a docstring is a note cell. Flow shows it as text. Use note cells to explain the notebook.

```python
class About:
    """This notebook predicts which customers will leave."""
```

## Rules

- **Do not change inputs.** Other cells and lanes use the same value. Make a copy first.
- **Do not ask for input.** `input()` fails at once. Put settings in `params`.
