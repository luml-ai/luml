const MESSAGES = {
    LOAD_PYODIDE: "LOAD_PYODIDE",
};

const activeRequests = new Set();
const nativeFetch = self.fetch;

self.fetch = (input, init = {}) => {
    const request = new AbortController();
    const signal = init.signal ? AbortSignal.any([init.signal, request.signal]) : request.signal;
    activeRequests.add(request);
    return nativeFetch
        .call(self, input, { ...init, signal })
        .finally(() => activeRequests.delete(request));
};

async function initPyWorker() {
    importScripts("https://cdn.jsdelivr.net/pyodide/v0.29.5/full/pyodide.js");
    const pyodide = await loadPyodide();
    await pyodide.loadPackage(
        [
            "micropip", "ssl", "scikit-learn", "statsmodels", "protobuf", "ml-dtypes",
            "pydantic", "pyyaml", "sqlalchemy", "tqdm",
            "./luml_sdk-0.7.0-py3-none-any.whl",
            "./luml_express-0.1.0-py3-none-any.whl",
            "./dfs_webworker-0.1.0-py3-none-any.whl",
            "./promptopt-0.1.0-py3-none-any.whl",
        ],
        {
            errorCallback(message) {
                throw new Error(message);
            },
        }
    );

    const micropip = pyodide.pyimport("micropip");
    await micropip.install([
        "onnx==1.22.0",
        "falcon-ml==1.0.1",
        "fnnx[extras]==0.2.0",
        "cloudpickle>=3.1.2,<4",
        "sqlparse>=0.4.4,<1",
        "httpx2==2.16.0",
        "optuna==4.2.1",
    ]);

    self.pyodide = pyodide;
    return true;
}

self.pyodideReadyPromise = initPyWorker().catch((error) => ({
    error: error instanceof Error ? error.message : String(error),
}));

async function invokeRoute(route, data) {
    const worker = self.pyodide.pyimport(
        route.startsWith("/prompt_optimization/") ? "dfs_webworker" : "luml_express.worker"
    );
    try {
        const response = await worker.invoke(route, data);
        // store deletion returns none on success
        const res = response == null ? null : response.toJs();
        return JSON.parse(JSON.stringify(res));
    } catch (error) {
        if (error.type !== "CancelledError") throw error;
        return {
            status: "error",
            error_type: "KeyboardInterrupt",
            error_message: "Execution interrupted by user",
        };
    }
}


// LEGACY ROUTES HANDLED DIRECTLY IN THE WORKER

async function tabularTrain(task, data, target) {

    // TODO: groups
    const payload = { "data": data, "target": target, "task": task };
    return await invokeRoute("/tabular/train", payload)
}

async function tabularPredict(model_id, data) {
    const payload = { "model_id": model_id, "data": data };
    return await invokeRoute("/tabular/predict", payload);
}

async function tabularDeallocate(model_id) {
    const payload = { "model_id": model_id };
    return await invokeRoute("/tabular/deallocate", payload);
}

self.onmessage = async (event) => {
    const m = event.data;
    try {
        const pyodideReady = await self.pyodideReadyPromise;
        if (pyodideReady !== true) {
            throw new Error(pyodideReady?.error || "Pyodide failed to initialize");
        }
        switch (m.message) {
            case MESSAGES.LOAD_PYODIDE:
                self.postMessage({ message: m.message, id: m.id, payload: true });
                break;
            case "tabular_train":
                const tabularResult = await tabularTrain(m.payload.task, m.payload.data, m.payload.target, m.payload.groups);
                self.postMessage({ message: m.message, id: m.id, payload: tabularResult });
                break;
            case "tabular_predict":
                const tabularPredictResult = await tabularPredict(m.payload.model_id, m.payload.data);
                self.postMessage({ message: m.message, id: m.id, payload: tabularPredictResult });
                break;
            case "tabular_deallocate":
                const tabularDeallocateResult = await tabularDeallocate(m.payload.model_id);
                self.postMessage({ message: m.message, id: m.id, payload: tabularDeallocateResult });
                break;
            case "invokeRoute":
                const result = await invokeRoute(m.payload.route, m.payload.data);
                self.postMessage({ message: m.message, id: m.id, payload: result });
                break;
            case "interrupt":
                for (const task of self.pyodide.pyimport("asyncio").all_tasks()) task.cancel();
                for (const request of [...activeRequests].reverse()) request.abort();
                self.postMessage({ message: m.message, id: m.id, payload: true });
                break;
            default:
                throw new Error(`Unknown webworker message: ${m.message}`);
        }
    } catch (error) {
        self.postMessage({
            message: m.message,
            id: m.id,
            error: error instanceof Error ? error.message : String(error),
        });
    }
};
