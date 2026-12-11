import asyncio
import sys
import threading
import weakref
from collections.abc import Mapping

import cloudpickle
from fnnx.utils import to_thread
from fnnx.variants.pyfunc import PyFunc


def _run_until_stopped(loop: asyncio.AbstractEventLoop) -> None:
    try:
        loop.run_forever()
    finally:
        loop.close()


class FunctionFunc(PyFunc):
    def warmup(self) -> None:
        path = self.fnnx_context.get_filepath("_luml_function.pkl")
        if path is None:
            raise ValueError("packaged function not found in fnnx context")
        with open(path, "rb") as file:
            self.predict, self.predict_async, load = cloudpickle.load(file)
        self.state = load(self.fnnx_context) if load is not None else None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_lock = threading.Lock()

    def compute(self, inputs: dict, dynamic_attributes: dict) -> dict:
        if self.predict is not None:
            return self._as_dict(self.predict(inputs, self.state))
        coroutine = self.predict_async(inputs, self.state)
        future = asyncio.run_coroutine_threadsafe(coroutine, self._background_loop())
        return self._as_dict(future.result())

    async def compute_async(self, inputs: dict, dynamic_attributes: dict) -> dict:
        if self.predict_async is None:
            return await to_thread(
                self.fnnx_context.executor, self.compute, inputs, dynamic_attributes
            )
        return self._as_dict(await self.predict_async(inputs, self.state))

    def _background_loop(self) -> asyncio.AbstractEventLoop:
        # One long-lived loop keeps loop-bound clients created by predict usable
        # across sync calls, including calls from threads with a running loop.
        with self._loop_lock:
            if self._loop is None:
                loop = asyncio.new_event_loop()
                threading.Thread(
                    target=_run_until_stopped,
                    args=(loop,),
                    name="luml-function-loop",
                    daemon=True,
                ).start()
                weakref.finalize(self, loop.call_soon_threadsafe, loop.stop)
                self._loop = loop
            return self._loop

    @staticmethod
    def _as_dict(outputs: object) -> dict:
        if not isinstance(outputs, Mapping):
            raise TypeError("predict must return a mapping of output names to values")
        # pydantic is optional in the model environment; an instance implies it
        # is already imported.
        pydantic = sys.modules.get("pydantic")
        if pydantic is None:
            return dict(outputs)
        return {
            name: value.model_dump(mode="json", by_alias=False)
            if isinstance(value, pydantic.BaseModel)
            else value
            for name, value in outputs.items()
        }
