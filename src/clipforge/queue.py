from __future__ import annotations

from datetime import timedelta
from typing import Any
from redis import Redis
from rq import Queue, SimpleWorker

from clipforge.config import Settings, load_settings


QUEUE_NAME = "clipforge"


def get_redis_connection(redis_url: str | None = None) -> Redis:
    url = redis_url or load_settings().redis_url
    return Redis.from_url(url)


def get_queue(connection: Any = None, name: str = QUEUE_NAME) -> Queue:
    conn = connection if connection is not None else get_redis_connection()
    return Queue(name, connection=conn, default_timeout=3600)


def enqueue_video_job(job_id: str, queue: Queue | None = None) -> Any:
    q = queue or get_queue()
    return q.enqueue("clipforge.worker.process_video_job", job_id)


def requeue_video_job(job_id: str, delay_sec: float, queue: Queue | None = None) -> Any:
    q = queue or get_queue()
    delay = max(1, int(round(delay_sec)))
    return q.enqueue_in(
        timedelta(seconds=delay),
        "clipforge.worker.process_video_job",
        job_id,
    )


def enqueue_publish_job(
    clip_id: str,
    platforms: list[str],
    queue: Queue | None = None,
) -> Any:
    q = queue or get_queue()
    return q.enqueue("clipforge.worker.publish_clip_task", clip_id, platforms)


def run_windows_worker(settings: Settings | None = None) -> None:
    """Run a Windows-safe RQ SimpleWorker process (no POSIX os.fork required)."""
    cfg = settings or load_settings()
    conn = get_redis_connection(cfg.redis_url)
    queue = Queue(QUEUE_NAME, connection=conn)
    worker = SimpleWorker([queue], connection=conn)
    worker.work(with_scheduler=True)


if __name__ == "__main__":  # pragma: no cover
    run_windows_worker()
