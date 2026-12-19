from luml_express.worker import invoke as invoke, routes

from dfs_webworker.prompt_optimization import (
    prompt_optimization_predict,
    prompt_optimization_train,
)

routes["/prompt_optimization/train"] = prompt_optimization_train
routes["/prompt_optimization/predict"] = prompt_optimization_predict
