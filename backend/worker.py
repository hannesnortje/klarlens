import os
import sys
import redis
from rq import Worker, Queue

# Connection to Redis
redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
redis_conn = redis.from_url(redis_url)

# Queue names to listen to
queues = ["backlog", "default"]

def run_worker():
    print(f"Starting RQ worker listening on queues: {queues}")
    worker = Worker(
        queues=[Queue(name, connection=redis_conn) for name in queues],
        connection=redis_conn
    )
    worker.work()

if __name__ == "__main__":
    run_worker()
