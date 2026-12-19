# Proposals

Express tasks (tabular classification and regression, forecasting, prompt optimization) train in the browser. A web worker runs Pyodide and loads two in-repo packages, `dfs_webworker` and `promptopt`, as wheels committed to the frontend. Together with them it loads a hand-built onnx wheel and packages from two different Pyodide releases. Saved prompt optimization models can be opened on the Runtime page, where the worker runs them; their code is flattened into the artifact at save time. Every task type has its own model card component in the app.

Problems:

- Upgrading Pyodide requires compiling onnx for it by hand. The process is fragile, so Pyodide stays old.
- Express tasks run only in the browser. Agents and users cannot train the same models from Python.
- Deployed express tabular models get no drift monitoring. Their artifacts contain a reference profile, but it carries a tag the satellite does not accept and has no probability data.
- The per-task model cards duplicate what the native model card does and need their own maintenance. The native card is unreadable in dark mode.
- Tabular training always runs one fixed configuration. The UI has an option to mark columns as groups, but it is disabled and training ignores groups, so related rows can end up in both the train and the test part.
- Prompt optimization supports only OpenAI and Ollama. Its optimizer barely searches: the Optuna sampler never leaves its random warm-up, trials are scored on different rows, and wrong answers become examples. One network error aborts a run.

Solution: move all express task code into one PyPI package, `luml-express`, that runs both in CPython and in Pyodide. The browser worker and Python code use the same package and produce the same artifacts. Capabilities:

- Pyodide 0.29.5 with the onnx wheels published on PyPI. No hand-built wheels.
- Training every express task from Python, with an artifact identical to the one the UI produces.
- Working monitoring for new express tabular deployments, and for existing ones that already carry a profile.
- Native model cards for tabular and forecasting artifacts, with dark and light themes that follow the app.
- Tabular training presets Fast, Balanced and Best, and group columns that keep related rows together in every split.
- Prompt optimization providers OpenAI, Anthropic and Custom; Ollama is removed.
- A better prompt optimizer that keeps its current design and uses Optuna properly.
- A reference page on `luml-express` in the luml-sdk agent skill.

# Design

Runtime and packaging

- The worker uses Pyodide 0.29.5 and loads every package from that one release. onnx comes from its official PyPI wheel.
- `luml-express` lives in `wasm/packages/luml-express`, imports as `luml_express`, and is added to the existing tag-triggered publish workflow. It replaces `dfs_webworker` and `promptopt`, which are deleted.
- The public API takes and returns plain Python objects (DataFrames, trained model objects, artifact files). The route table and in-memory model store the worker needs live in a separate subpackage that only the worker imports.
- Extras split dependencies by use: one extra per task for training, a `prompt-opt` extra for running saved prompt optimization models, and one extra with everything for the worker. Running a saved prompt optimization model needs only an HTTP client and fnnx.
- `luml-express` depends on `luml_sdk` for reference profiles and model cards. The profile builder copy in the worker package is deleted. The SDK gains profile embedding that works on artifact bytes in memory.
- `luml-express` and the `luml_sdk` version it needs are not released during this work, and nothing in it may require them on PyPI. The wasm build script builds both wheels from the repo and commits them to the frontend, as with `dfs_webworker` today, and the worker installs them from there. Python tests use the repo SDK through a uv path source, as lumlflow does. The `luml_sdk` requirement names the version that will be released.
- `pyfnx-utils` is deprecated: nothing here uses or installs it. `luml-express` builds every artifact with the builders in `fnnx.extras.builder`, and its artifacts do not list `pyfnx-utils` as a runtime dependency. The worker no longer installs it.
- `luml-express` requires fnnx 0.2, as `luml_sdk` does.
- Tabular training uses falcon-ml 1.0 from PyPI. The committed falcon wheel is removed.
- CI installs the repo-built `luml-express` and SDK wheels in Pyodide 0.29.5 under Node and trains each task type on a small dataset.

Tabular training

- The presets Fast, Balanced and Best are falcon's presets of the same names. Balanced is the default. Best always runs with a time limit the user picks, and the UI says the limit is approximate; Fast and Balanced have no time limit.
- The user can mark one or more columns as groups. Rows with the same values in all group columns stay on one side of every split and fold. Group columns are never features of the model, also when they are selected, so their values go to falcon as explicit group values. Without group columns, falcon's default grouping applies.
- Preset, time limit and group columns are training options of `luml-express` in Python too.

Prompt optimization models

- The Runtime page no longer runs prompt optimization models in the browser. It opens tabular models only; any other model shows a short "not supported in the browser" state. Prediction on the express page right after training stays.
- New prompt optimization artifacts contain no flattened source. They store the graph as data plus the API format, model and base URL, and depend on `luml-express[prompt-opt]` at the exact version that built them.
- Providers in the UI: OpenAI and Anthropic with fixed URLs, and Custom with an API format (OpenAI or Anthropic), a base URL and a model. There are two clients, one per API format. Browser calls to Anthropic send the `anthropic-dangerous-direct-browser-access` header. When a Custom endpoint fails because of CORS, the error tells the user to allow the app origin on their server.
- The model is fixed in the artifact. The API key is a secret dynamic attribute, so a rotated key applies without a redeploy; it may be empty for Custom. For Custom only, the base URL is the env var `LUML_LLM_BASE_URL`, declared with the training URL as its `default_value`; when the env var is not set, the runtime uses the stored URL. How the deployment form shows that default is out of scope.

Prompt optimizer

- The design stays: a graph of LLM nodes, a teacher and a student model, proposed instructions and example sets per node, a search over their combinations.
- Optuna stays and drives the search. A trial is scored in small chunks on one fixed validation set, and a pruner that compares per-row scores against the best trial stops weak trials early. The warm-up is short enough that the sampler learns within the run. The unchanged graph is the first trial and every result must beat it. The top trials are re-scored on the whole validation set before the winner is chosen. The run is sized by a budget of LLM calls instead of a fixed trial count.
- A collected example is kept only when its output passes the metric. Small datasets also collect examples with the teacher. The instruction proposer sees a few real rows with their expected outputs. The number of rows the teacher runs on is capped.
- Retries cover rate limits, server errors, timeouts and transport errors, and honor Retry-After; other client errors fail at once. Both models share one concurrency limit. Randomness is seeded. A graph run has a step limit. Logging uses the logging module and never writes dataset rows.

Monitoring

- New express tabular artifacts carry a profile built by the SDK, with prediction probabilities, class names, and feature types taken from falcon. They carry the tags `luml.ai::kind_tabular:v1` and `luml.ai::tabular_monitoring:v1` in addition to the existing ones.
- Existing express artifacts with the tag `reference_profile:v1` and a `dataforce.studio::tabular_classification:v1` or `dataforce.studio::tabular_regression:v1` tag count as tabular monitoring v1 in the satellite, in model kind detection and in the deployment monitoring hint.
- The satellite reads the probability output name from the profile, falling back to the current name, and derives confidence from the highest class probability when the model has no confidence output.
- Express tabular artifacts without a profile get a hint to retrain the model to enable drift monitoring.

Model cards

- New tabular and forecasting artifacts contain a native SDK card built when the model is saved, with the content the current per-task cards show. Prompt optimization keeps its own card component for all artifacts.
- The card page shows the native card whenever the artifact has one, and the per-task component otherwise. The tabular and forecasting components stay only for old artifacts.
- SDK card colors come from CSS variables with light and dark values. The app writes the current theme into the card before showing it and sends theme changes to the card frame by postMessage. A card opened outside the app follows the operating system theme. Cards built before this change are shown on a white background in the app.
- Card charts are inline SVG drawn with the same variables and need no network. The plotly script tag in SDK cards loads with `crossorigin="anonymous"`.

# Scenarios

- An old prompt optimization artifact opened on the Runtime page shows the "not supported in the browser" state, and deploying it works as before.
- An express tabular model deployed before this change from an artifact with a profile shows feature, output and data quality drift without a redeploy, and no probability panels.
- Installing `luml-express[prompt-opt]` and running a saved prompt optimization model neither installs nor imports falcon, pandas or Optuna.
- A Custom provider model deployed without `LUML_LLM_BASE_URL` calls the base URL used in training.
- Training the same data in the UI and with `luml-express` in Python gives artifacts with the same tags, profile and card.
- Toggling the app theme while a native card is open switches the card without a reload.

# Tasks

- [x] feat: upgrade the browser runtime to pyodide 0.29.5
  Express tasks work as before on Pyodide 0.29.5 with onnx from PyPI and falcon-ml 1.0, training with falcon's Fast preset in place of the removed PlainLearner, and the Pyodide smoke test runs in CI.
- [x] feat: remove the browser runtime for prompt optimization models
- [x] fix: enable monitoring for existing express tabular deployments
- [x] feat: theme-aware native model cards
  SDK cards follow the app theme, show before per-task cards, and have SVG chart helpers; the SDK embeds profiles in memory and passes the Pyodide check in CI.
- [x] feat: move tabular and forecasting express tasks into luml-express
  The worker trains tabular and forecasting models through `luml-express`, installed with the SDK from repo-built wheels; new artifacts carry the monitoring tags, the full profile and a native card.
- [x] feat: add presets and groups to express tabular training
  Users pick a preset and mark group columns in the UI and in Python, and training uses them.
- [ ] feat: move prompt optimization into luml-express
  Prompt optimization trains in the UI and from Python through `luml-express` with the current providers; new artifacts store the graph as data; `dfs_webworker` and `promptopt` are gone.
- [ ] feat: add anthropic and custom prompt optimization providers
  OpenAI, Anthropic and Custom work in the UI, from Python and in deployed artifacts; Ollama is gone.
- [ ] feat: improve the prompt optimizer search
  The optimizer works as described in the Prompt optimizer part of Design.
- [ ] docs: add the luml-express reference to the luml-sdk skill
