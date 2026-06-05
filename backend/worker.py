import logging
import redis
from rq import Worker, Queue

from config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Connection to Redis
redis_conn = redis.from_url(settings.redis_url)

# Queue names to listen to
queues = ["backlog", "default"]


def run_worker():
    logger.info("Starting RQ worker listening on queues: %s", queues)
    worker = Worker(
        queues=[Queue(name, connection=redis_conn) for name in queues],
        connection=redis_conn,
    )
    worker.work()


if __name__ == "__main__":
    run_worker()
