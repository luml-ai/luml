import lightgbm as lgb
import numpy as np
from fnnx.runtime import Runtime
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import make_pipeline

from luml.integrations.lightgbm import save_lightgbm
from luml.integrations.sklearn import save_sklearn
from tests.conftest import LocalProject
from tests.integrations._utils import _bundled

_TRANSFORMER = (
    "from sklearn.base import BaseEstimator, TransformerMixin\n"
    "class AddOne(TransformerMixin, BaseEstimator):\n"
    "    def fit(self, x, y=None):\n"
    "        return self\n"
    "    def transform(self, x):\n"
    "        return x + 1\n"
)


def test_sklearn_custom_transformer_from_local_package(
    local_project: LocalProject,
) -> None:
    local_project.write(
        {"mypkg/__init__.py": "", "mypkg/transformers.py": _TRANSFORMER}
    )
    transformers = local_project.load("mypkg.transformers")
    x = np.array([[0.0], [1.0], [2.0]])
    pipeline = make_pipeline(transformers.AddOne(), LinearRegression())
    pipeline.fit(x, [2.0, 4.0, 6.0])
    path = str(local_project.root.parent / "sklearn.luml")

    save_sklearn(pipeline, x, path=path, extra_code_modules="auto")
    local_project.remove()

    assert _bundled(path) == {
        "mypkg",
        "mypkg/__init__.py",
        "mypkg/transformers.py",
    }
    result = Runtime(path).compute({"x0": [3.0]}, dynamic_attributes={})
    np.testing.assert_allclose(result["y"], [8.0])


def test_lightgbm_auto_local_modules(local_project: LocalProject) -> None:
    local_project.write({"features.py": "COLUMNS = 2\n"})
    features = local_project.load("features")
    rng = np.random.default_rng(0)
    x = rng.standard_normal((40, features.COLUMNS))
    model = lgb.train(
        {"objective": "regression", "verbose": -1, "min_data_in_leaf": 2},
        lgb.Dataset(x, label=x[:, 0]),
        num_boost_round=3,
    )
    path = str(local_project.root.parent / "lightgbm.luml")

    save_lightgbm(model, x, path=path, extra_code_modules="auto")
    local_project.remove()

    assert _bundled(path) == {"features.py"}
    result = Runtime(path).compute(
        {"x0": x[:2, 0].tolist(), "x1": x[:2, 1].tolist()}, dynamic_attributes={}
    )
    np.testing.assert_allclose(result["y"], model.predict(x[:2]), rtol=1e-6)


def test_sklearn_script_that_imports_itself(local_project: LocalProject) -> None:
    local_project.write(
        {
            "pipeline_script.py": _TRANSFORMER
            + (
                "if __name__ == '__main__':\n"
                "    import numpy as np\n"
                "    from sklearn.linear_model import LinearRegression\n"
                "    from sklearn.pipeline import make_pipeline\n"
                "    from pipeline_script import AddOne as ImportableAddOne\n"
                "    x = np.array([[0.0], [1.0], [2.0]])\n"
                "    pipeline = make_pipeline(ImportableAddOne(), LinearRegression())\n"
                "    pipeline.fit(x, [2.0, 4.0, 6.0])\n"
            )
        }
    )
    script = local_project.run_as_main("pipeline_script.py")
    path = str(local_project.root.parent / "self_import.luml")

    save_sklearn(script.pipeline, script.x, path=path, extra_code_modules="auto")
    local_project.remove()

    assert _bundled(path) == {"pipeline_script.py"}
    result = Runtime(path).compute({"x0": [3.0]}, dynamic_attributes={})
    np.testing.assert_allclose(result["y"], [8.0])
