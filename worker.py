import json
import os
import time

import psycopg2
import redis
from azure.servicebus import ServiceBusClient

DATABASE_URL = os.getenv("DATABASE_URL")
SB_CONN = os.getenv("SERVICEBUS_CONNECTION_STRING")
SB_QUEUE = os.getenv("SERVICEBUS_QUEUE_NAME", "tasks-queue")
REDIS_URL = os.getenv("REDIS_URL")

r = redis.Redis.from_url(REDIS_URL, decode_responses=True) if REDIS_URL else None


def init_worker_schema():
    with psycopg2.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS job_id TEXT UNIQUE")
        conn.commit()


def process_message(data: dict):
    
    time.sleep(0.5)

    with psycopg2.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO tasks (user_id, title, description, completed, job_id)
                VALUES (%s, %s, %s, FALSE, %s)
                ON CONFLICT (job_id) DO NOTHING
                RETURNING id
                """,
                (data["user_id"], data["title"], data.get("description", ""), data["job_id"]),
            )
            row = cur.fetchone()
        conn.commit()

    if r:
        result = {
            "job_id": data["job_id"],
            "user_id": data["user_id"],
            "status": "done",
            "task_id": row[0] if row else None,
        }
        r.setex(f"job:{data['job_id']}", 3600, json.dumps(result))


def main():
    init_worker_schema()
    print(f"Worker started, listening on {SB_QUEUE}", flush=True)
    sb_client = ServiceBusClient.from_connection_string(SB_CONN)
    with sb_client:
        receiver = sb_client.get_queue_receiver(queue_name=SB_QUEUE)
        with receiver:
            while True:
                messages = receiver.receive_messages(max_message_count=5, max_wait_time=5)
                for msg in messages:
                    try:
                        data = json.loads(str(msg))
                        process_message(data)
                        receiver.complete_message(msg)
                    except Exception as e:
                        print(f"Worker error: {e}", flush=True)
                        receiver.abandon_message(msg)


if __name__ == "__main__":
    main()
