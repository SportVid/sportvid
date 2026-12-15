"""A cancelled analyser job stops its Ray plugin.

Before, abort_plugin() only closed the job's HTTP session, which does not interrupt a request
in flight (requests closes idle connections only): the plugin ran to its end on the GPU and the
analyser worker stayed blocked. Now abort_plugin() sets the job's cancel flag in valkey, and the
Ray deployment stops the plugin at its next progress report (CancelCheck) and answers "cancelled".
"""
import asyncio
import gc
import json
import sys
import threading
import time
import types
import weakref
from concurrent.futures import Future

import pytest

from analyser import server
from analyser.server import Commune
from inference_ray.plugin import CancelCheck, PluginCancelled, PluginJobError, read_plugin_response
from interface import analyser_pb2
from utils import progress_channel


@pytest.fixture
def cancel_flags(monkeypatch):
    """The valkey cancel flags, as a set of job ids; progress is not published."""
    flags = set()
    monkeypatch.setattr(progress_channel, "cancel_requested", lambda job_id: job_id in flags)
    monkeypatch.setattr(progress_channel, "publish_progress", lambda job_id, progress: None)
    return flags


# -- the valkey flag ---------------------------------------------------------------------------------------------

class FakeValkey:
    def __init__(self, fail=False):
        self.keys, self.fail = {}, fail

    def set(self, key, value, ex=None):
        if self.fail:
            raise ConnectionError("valkey down")
        self.keys[key] = (value, ex)

    def exists(self, key):
        if self.fail:
            raise ConnectionError("valkey down")
        return int(key in self.keys)


def test_a_cancel_request_sets_an_expiring_flag_for_the_job(monkeypatch):
    valkey = FakeValkey()
    monkeypatch.setattr(progress_channel, "_get_client", lambda: valkey)

    assert progress_channel.request_cancel("job-1") is True

    assert progress_channel.cancel_requested("job-1") is True
    assert progress_channel.cancel_requested("job-2") is False
    [(_, ttl)] = valkey.keys.values()
    assert ttl > 3600  # outlives a request queued in Ray Serve


def test_without_valkey_nothing_counts_as_cancelled(monkeypatch):
    monkeypatch.setattr(progress_channel, "_get_client", lambda: FakeValkey(fail=True))

    assert progress_channel.request_cancel("job-1") is False
    assert progress_channel.cancel_requested("job-1") is False


# -- CancelCheck -------------------------------------------------------------------------------------------------

def test_a_progress_report_of_a_cancelled_job_raises(cancel_flags):
    check = CancelCheck("job-1", interval=0)
    check.update(progress=0.1)

    cancel_flags.add("job-1")

    with pytest.raises(PluginCancelled):
        check.update(progress=0.2)
    assert check.event.is_set()


def test_valkey_is_asked_at_most_once_per_interval(monkeypatch):
    asked, now = [], [0.0]
    monkeypatch.setattr(progress_channel, "cancel_requested", lambda job_id: asked.append(job_id) or False)
    check = CancelCheck("job-1", interval=1.0, clock=lambda: now[0])

    for t in (0.0, 0.3, 0.9, 1.0, 1.5, 2.1):
        now[0] = t
        check.update(progress=t / 10)

    assert len(asked) == 3  # at 0.0, 1.0 and 2.1


def test_the_event_alone_stops_a_job_without_id(monkeypatch):
    monkeypatch.setattr(progress_channel, "cancel_requested", lambda job_id: pytest.fail("asked valkey"))
    check = CancelCheck(None)
    check.update(progress=0.5)

    check.event.set()

    with pytest.raises(PluginCancelled):
        check.update(progress=0.6)


def test_plugin_code_catching_exception_does_not_swallow_the_cancel(cancel_flags):
    cancel_flags.add("job-1")
    check = CancelCheck("job-1")
    with pytest.raises(PluginCancelled):
        try:
            check.update(progress=0.1)
        except Exception:
            pytest.fail("PluginCancelled was caught as an Exception")


# -- the Ray deployment ------------------------------------------------------------------------------------------

class Request:
    def __init__(self, body):
        self.body = body

    async def json(self):
        return self.body


class LoopingPlugin:
    """Reports progress every few milliseconds for up to `seconds`, like a frame loop."""

    def __init__(self, seconds=10.0, on_report=None):
        self.seconds, self.on_report = seconds, on_report
        self.reports, self.finished = 0, False
        self.started, self.stopped = threading.Event(), threading.Event()

    def __call__(self, inputs, data_manager=None, parameters=None, callbacks=None):
        self.started.set()
        try:
            end = time.monotonic() + self.seconds
            while time.monotonic() < end:
                self.reports += 1
                if self.on_report:
                    self.on_report(self.reports)
                for callback in callbacks:
                    callback.update(progress=0.5)
                time.sleep(0.005)
            self.finished = True
            return {}
        finally:
            self.stopped.set()


def deployment(plugin):
    from inference_ray.main import Deployment

    return Deployment.func_or_class(plugin, types.SimpleNamespace(load=lambda id: object()))


BODY = {"inputs": {}, "parameters": {}, "job_id": "job-1"}


def test_a_job_cancelled_while_running_stops_at_the_next_progress_report(cancel_flags):
    plugin = LoopingPlugin(on_report=lambda n: n == 5 and cancel_flags.add("job-1"))

    started = time.monotonic()
    response = asyncio.run(deployment(plugin)(Request(BODY)))

    assert (response.status_code, json.loads(response.body)["error"]["type"]) == (409, "cancelled")
    assert not plugin.finished
    assert time.monotonic() - started < 3  # one valkey check interval, not the plugin's 10 s


def test_a_job_cancelled_while_queued_in_ray_does_not_start(cancel_flags):
    cancel_flags.add("job-1")
    plugin = LoopingPlugin()

    response = asyncio.run(deployment(plugin)(Request(BODY)))

    assert (response.status_code, json.loads(response.body)["error"]["type"]) == (409, "cancelled")
    assert not plugin.started.is_set()


def test_a_cancelled_request_stops_the_plugin_thread(cancel_flags):
    """Ray Serve cancels the request when its client disconnects; the executor thread used to run on."""
    plugin = LoopingPlugin()

    async def call_then_disconnect():
        task = asyncio.ensure_future(deployment(plugin)(Request(BODY)))
        while not plugin.started.is_set():
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(call_then_disconnect())

    assert plugin.stopped.wait(2)
    assert not plugin.finished


def test_a_job_nobody_cancels_still_returns_its_outputs(cancel_flags):
    plugin = LoopingPlugin(seconds=0.05)

    assert asyncio.run(deployment(plugin)(Request(BODY))) == {}
    assert plugin.finished


def test_the_analyser_reads_the_answer_as_cancelled():
    from inference_ray.main import error_response

    answer = error_response("cancelled", "stopped at a progress report", status_code=409)
    response = types.SimpleNamespace(ok=False, status_code=409, text=answer.body.decode(),
                                     json=lambda: json.loads(answer.body))

    with pytest.raises(PluginJobError) as failure:
        read_plugin_response(response)
    assert failure.value.type == "cancelled"


# -- GPU memory after a request ----------------------------------------------------------------------------------
# The deployment hands torch's cached GPU memory back once a request ends, however it ends. The fake torch
# below keeps these tests torch-free for CI; the last test checks the same on a real GPU where there is one.

class Tensor:
    pass


class GpuPlugin(LoopingPlugin):
    """A LoopingPlugin whose "GPU tensor" sits in a reference cycle, so only the cycle collector frees it."""

    def __init__(self, fail=False, allocate=Tensor, **kwargs):
        super().__init__(**kwargs)
        self.fail, self.allocate, self.tensor = fail, allocate, None

    def __call__(self, inputs, **kwargs):
        holder: dict = {"tensor": self.allocate()}
        holder["self"] = holder
        self.tensor = weakref.ref(holder["tensor"]) if isinstance(holder["tensor"], Tensor) else None
        result = super().__call__(inputs, **kwargs)
        if self.fail:
            raise RuntimeError("CUDA error: out of memory")
        return result


class FakeCuda:
    """torch.cuda with a context; records whether the plugin's tensor was already freed at each empty_cache()."""

    def __init__(self, plugin, initialized=True):
        self.plugin, self.initialized, self.freed_at_empty_cache = plugin, initialized, []

    def is_initialized(self):
        return self.initialized

    def memory_reserved(self):
        return 0

    def empty_cache(self):
        assert self.initialized, "empty_cache() without a CUDA context creates one"
        self.freed_at_empty_cache.append(self.plugin.tensor is not None and self.plugin.tensor() is None)


@pytest.fixture
def no_automatic_gc():
    """Only an explicit gc.collect() frees the plugin's tensor, so a test can't pass by luck."""
    gc.disable()
    yield
    gc.enable()


def fake_torch(monkeypatch, plugin, initialized=True):
    cuda = FakeCuda(plugin, initialized)
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(cuda=cuda))
    return cuda


def test_a_cancelled_job_hands_its_gpu_memory_back(cancel_flags, monkeypatch, no_automatic_gc):
    plugin = GpuPlugin(on_report=lambda n: n == 5 and cancel_flags.add("job-1"))
    cuda = fake_torch(monkeypatch, plugin)

    response = asyncio.run(deployment(plugin)(Request(BODY)))

    assert response.status_code == 409
    assert cuda.freed_at_empty_cache == [True]  # emptied once, after the tensor was freed


def test_a_failed_job_hands_its_gpu_memory_back(cancel_flags, monkeypatch, no_automatic_gc):
    plugin = GpuPlugin(seconds=0.05, fail=True)
    cuda = fake_torch(monkeypatch, plugin)

    response = asyncio.run(deployment(plugin)(Request(BODY)))

    assert json.loads(response.body)["error"]["type"] == "plugin_failed"
    assert cuda.freed_at_empty_cache == [True]


def test_a_finished_job_hands_its_gpu_memory_back(cancel_flags, monkeypatch, no_automatic_gc):
    plugin = GpuPlugin(seconds=0.05)
    cuda = fake_torch(monkeypatch, plugin)

    assert asyncio.run(deployment(plugin)(Request(BODY))) == {}
    assert cuda.freed_at_empty_cache == [True]


def test_a_replica_without_a_cuda_context_never_creates_one(cancel_flags, monkeypatch):
    plugin = GpuPlugin(seconds=0.05)
    fake_torch(monkeypatch, plugin, initialized=False)  # empty_cache() would fail the test

    assert asyncio.run(deployment(plugin)(Request(BODY))) == {}


def test_a_replica_without_torch_still_answers(cancel_flags, monkeypatch):
    monkeypatch.delitem(sys.modules, "torch", raising=False)

    assert asyncio.run(deployment(GpuPlugin(seconds=0.05))(Request(BODY))) == {}


def test_a_cancelled_job_leaves_no_cached_memory_on_a_real_gpu(cancel_flags):
    torch = pytest.importorskip("torch")
    if not torch.cuda.is_available():
        pytest.skip("no GPU")
    torch.cuda.empty_cache()
    reserved_before = torch.cuda.memory_reserved()
    plugin = GpuPlugin(allocate=lambda: torch.empty(256 * 1024**2, dtype=torch.uint8, device="cuda"),
                       on_report=lambda n: n == 5 and cancel_flags.add("job-1"))

    response = asyncio.run(deployment(plugin)(Request(BODY)))

    assert response.status_code == 409
    assert torch.cuda.memory_reserved() <= reserved_before  # the 256 MiB went back to the driver


# -- analyser abort_plugin ---------------------------------------------------------------------------------------

@pytest.fixture
def commune():
    commune = Commune.__new__(Commune)
    commune.futures, commune.cancel_events, commune.sessions = [], {}, {}
    commune._cancel_lock = threading.Lock()
    return commune


def add_job(commune, future):
    event = threading.Event()
    commune.futures.append({"id": "job-1", "future": future, "shared": {}})
    commune.cancel_events["job-1"] = event
    commune.sessions["job-1"] = {}
    return event


def test_aborting_a_running_job_sets_its_cancel_flag(commune, monkeypatch):
    requested = []
    monkeypatch.setattr(server, "request_cancel", lambda job_id: requested.append(job_id) or True)
    future = Future()
    future.set_running_or_notify_cancel()  # running: Future.cancel() can no longer stop it
    event = add_job(commune, future)

    response = commune.abort_plugin(analyser_pb2.AbortPluginRequest(id="job-1"), None)

    assert response.success
    assert event.is_set()
    assert requested == ["job-1"]


def test_aborting_a_queued_job_needs_no_flag(commune, monkeypatch):
    monkeypatch.setattr(server, "request_cancel", lambda job_id: pytest.fail("flag set for a job Ray never saw"))
    add_job(commune, Future())

    assert commune.abort_plugin(analyser_pb2.AbortPluginRequest(id="job-1"), None).success
