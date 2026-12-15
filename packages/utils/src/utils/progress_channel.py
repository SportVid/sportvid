"""Cross-service channel per analyser job (``job_id``) in valkey.

Progress: Ray plugins publish it, the analyser reads it. Cancellation: the analyser sets the
job's cancel flag (abort_plugin), the Ray deployment checks it while the plugin runs
(inference_ray.plugin.CancelCheck).
"""
import os
import logging

logger = logging.getLogger(__name__)

_KEY_PREFIX = "analyser:progress"
_TTL_SECONDS = 3600
_CANCEL_KEY_PREFIX = "analyser:cancel"
# Outlives a request that waits in Ray Serve's queue before its plugin starts.
_CANCEL_TTL_SECONDS = 24 * 3600

_client = None


def _get_client():
    global _client
    if _client is not None:
        return _client
    import valkey

    host = (
        os.environ.get("VALKEY_CLIENT_HOST")
        or os.environ.get("VALKEY_INTERNAL_HOST")
        or "valkey"
    )
    port = int(os.environ.get("VALKEY_INTERNAL_PORT", 6380))
    _client = valkey.Valkey(
        host=host, port=port, password=os.environ.get("VALKEY_PASSWD") or None,
        socket_timeout=2.0, socket_connect_timeout=2.0,
        socket_keepalive=True,
    )
    return _client

def progress_key(job_id: str) -> str:
    return f"{_KEY_PREFIX}:{job_id}"

def publish_progress(job_id: str, progress) -> None:
    """Store 0..1 progress for ``job_id`` (with a TTL so stale keys expire)."""
    if not job_id:
        return
    try:
        value = max(0.0, min(1.0, float(progress)))
        _get_client().set(progress_key(job_id), repr(value), ex=_TTL_SECONDS)
    except Exception:
        logger.debug("progress publish failed for %s", job_id, exc_info=True)

def read_progress(job_id: str):
    """Return stored progress as a 0..1 float, or ``None`` if unknown/unavailable."""
    if not job_id:
        return None
    try:
        raw = _get_client().get(progress_key(job_id))
        if raw is None:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return max(0.0, min(1.0, float(raw)))
    except Exception:
        logger.debug("progress read failed for %s", job_id, exc_info=True)
        return None

def clear_progress(job_id: str) -> None:
    if not job_id:
        return
    try:
        _get_client().delete(progress_key(job_id))
    except Exception:
        logger.debug("progress clear failed for %s", job_id, exc_info=True)


def cancel_key(job_id: str) -> str:
    return f"{_CANCEL_KEY_PREFIX}:{job_id}"


def request_cancel(job_id: str) -> bool:
    """Set the cancel flag of ``job_id``; False if valkey could not be reached."""
    if not job_id:
        return False
    try:
        _get_client().set(cancel_key(job_id), "1", ex=_CANCEL_TTL_SECONDS)
        return True
    except Exception:
        logger.warning("cancel request failed for %s", job_id, exc_info=True)
        return False


def cancel_requested(job_id: str) -> bool:
    """Whether ``job_id`` was cancelled; False if unknown or valkey is unavailable."""
    if not job_id:
        return False
    try:
        return bool(_get_client().exists(cancel_key(job_id)))
    except Exception:
        logger.debug("cancel check failed for %s", job_id, exc_info=True)
        return False
