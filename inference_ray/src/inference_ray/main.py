import asyncio
import functools
import gc
import logging
import sys
import traceback
from ray import serve
from typing import Dict
from ray.serve import Application
from starlette.responses import JSONResponse

from data import DataManager
from inference_ray.plugin import (
    AnalyserPluginManager,
    AnalyserPlugin,
    CancelCheck,
    PluginCancelled,
    ValkeyProgressCallback,
)


@serve.deployment
class Deployment:
    def __init__(self, plugin: AnalyserPlugin, data_manager: DataManager) -> None:
        self.plugin = plugin
        self.data_manager = data_manager

    async def __call__(self, request) -> Dict[str, str]:
        data = await request.json()
        inputs = data.get("inputs")
        parameters = data.get("parameters")
        job_id = data.get("job_id")
        logging.debug("[Deployment] job %s inputs=%s parameters=%s", job_id, inputs, parameters)

        # A cancelled job stops at the plugin's next progress report (self.update_callbacks()): CancelCheck raises PluginCancelled there. 
        # ValkeyProgressCallback pushes the progress to valkey under job_id; the analyser reads it in GetPluginStatus().
        cancel = CancelCheck(job_id)
        if cancel.cancelled():
            # cancelled while the request waited in Ray Serve's queue
            logging.info("[Deployment] job %s cancelled before the plugin started", job_id)
            return error_response("cancelled", "cancelled before the plugin started", status_code=409)
        callbacks = [cancel, ValkeyProgressCallback(job_id)] if job_id else [cancel]

        plugin_inputs = {}
        for name, id in (inputs or {}).items():
            data = self.data_manager.load(id)
            if data is None:
                logging.error("[Deployment] job %s: input %s (%s) not found", job_id, name, id)
                return error_response("input_not_found", f"input {name} ({id}) not found", status_code=404)
            plugin_inputs[name] = data

        # Blocking plugin call in the default executor. Cancelling the request does not stop the thread by
        # itself; setting the CancelCheck event does, at the next progress report (docs/components/inference/serving.md, Cancellation).
        loop = asyncio.get_running_loop()
        try:
            results = await loop.run_in_executor(
                None,
                functools.partial(
                    self.plugin,
                    plugin_inputs,
                    data_manager=self.data_manager,
                    parameters=parameters,
                    callbacks=callbacks,
                ),
            )
        except asyncio.CancelledError:
            cancel.event.set()
            logging.info("[Deployment] job %s: request cancelled (client disconnected), stopping the plugin", job_id)
            raise
        except PluginCancelled as e:
            logging.info("[Deployment] job %s: plugin stopped, the job was cancelled", job_id)
            # asyncio keeps the exception until the request ends; its frames would keep the plugin's tensors
            traceback.clear_frames(e.__traceback__)
            return error_response("cancelled", "stopped at a progress report", status_code=409)
        except Exception as e:
            # Ray Serve would answer a plain-text 500; this one tells the analyser what happened.
            logging.exception("[Deployment] job %s: plugin failed", job_id)
            traceback.clear_frames(e.__traceback__)
            return error_response("plugin_failed", f"{type(e).__name__}: {e}")
        finally:
            release_gpu_memory(job_id)

        return {x: y.id for x, y in results.items()}


def release_gpu_memory(job_id) -> None:
    """Hand torch's cached GPU memory back to the driver once a request ends (finished, failed or cancelled).

    Plugins build their models per request, so the cache is of no use to the next one. 
    Only acts if this replica already uses CUDA: 
        CPU plugins never import torch, and is_initialized() never creates a context.
    """
    torch = sys.modules.get("torch")
    if torch is None or not torch.cuda.is_initialized():
        return
    gc.collect()  # tensors held in reference cycles are only freed by the cycle collector
    reserved = torch.cuda.memory_reserved()
    torch.cuda.empty_cache()
    logging.info("[Deployment] job %s: released %.0f MiB of cached GPU memory, %.0f MiB still reserved", job_id,
                 (reserved - torch.cuda.memory_reserved()) / 1024**2, torch.cuda.memory_reserved() / 1024**2)


def error_response(error_type: str, message: str, status_code: int = 500) -> JSONResponse:
    """A failed call, as AnalyserPluginManager reads it: {"error": {"type", "message"}}."""
    return JSONResponse({"error": {"type": error_type, "message": message[:2000]}}, status_code=status_code)


def app_builder(args) -> Application:
    logging.warning(args)
    data_manager = DataManager(args.get("data_path"))
    manager = AnalyserPluginManager()
    plugin = manager.build_plugin(args.get("model"), args.get("params", {}))

    return Deployment.bind(plugin, data_manager)
