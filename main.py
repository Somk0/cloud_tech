import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import psycopg2
import redis
from azure.servicebus import ServiceBusClient, ServiceBusMessage
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg2.extras import RealDictCursor
from pydantic import BaseModel

app = FastAPI(title="Cloud Demo REST API", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = Path(__file__).resolve().parent
DATABASE_URL = os.getenv("DATABASE_URL")
JWT_SECRET = os.getenv("JWT_SECRET", "dev-jwt-secret-change-in-production")
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_HOURS = 24
APP_VERSION = os.getenv("APP_VERSION", "v2.0")
DB_MAX_CONNECTIONS = int(os.getenv("DB_MAX_CONNECTIONS", "5"))
db_slots = threading.BoundedSemaphore(DB_MAX_CONNECTIONS)

REDIS_URL = os.getenv("REDIS_URL", "")
CACHE_ENABLED = os.getenv("CACHE_ENABLED", "false").lower() == "true"
CACHE_TTL = int(os.getenv("CACHE_TTL", "45"))
IDEMPOTENCY_TTL = 24 * 60 * 60

SB_CONN = os.getenv("SERVICEBUS_CONNECTION_STRING", "")
SB_QUEUE = os.getenv("SERVICEBUS_QUEUE_NAME", "tasks-queue")

security = HTTPBearer()

redis_client = None
if REDIS_URL:
    redis_client = redis.Redis.from_url(
        REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=1,
    )

sb_client = ServiceBusClient.from_connection_string(SB_CONN) if SB_CONN else None


def cache_get(key: str):
    if not CACHE_ENABLED or not redis_client:
        return None
    try:
        raw = redis_client.get(key)
        if raw is not None:
            print(f"CACHE_HIT key={key}", flush=True)
            return json.loads(raw)
        print(f"CACHE_MISS key={key}", flush=True)
    except Exception as e:
        print(f"CACHE_ERROR op=get err={e}", flush=True)
    return None


def cache_set(key: str, value, ttl: int = CACHE_TTL):
    if not CACHE_ENABLED or not redis_client:
        return
    try:
        redis_client.setex(key, ttl, json.dumps(value))
    except Exception as e:
        print(f"CACHE_ERROR op=set err={e}", flush=True)


@contextmanager
def get_db():
    with db_slots:
        conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
        try:
            with conn:
                yield conn
        finally:
            conn.close()


def init_db():
    last_error = None
    for attempt in range(10):
        try:
            with get_db() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS users (
                            id SERIAL PRIMARY KEY,
                            username TEXT UNIQUE NOT NULL,
                            password_hash TEXT NOT NULL,
                            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                    """)
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS tasks (
                            id SERIAL PRIMARY KEY,
                            user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                            title TEXT NOT NULL,
                            description TEXT DEFAULT '',
                            completed BOOLEAN NOT NULL DEFAULT FALSE,
                            job_id TEXT UNIQUE
                        )
                    """)
                    cur.execute("""
                        ALTER TABLE tasks
                        ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id) ON DELETE CASCADE
                    """)
                    cur.execute("""
                        ALTER TABLE tasks
                        ADD COLUMN IF NOT EXISTS job_id TEXT UNIQUE
                    """)
                conn.commit()
            return
        except Exception as e:
            print(f"Waiting for database (attempt {attempt + 1}/10): {e}")
            last_error = e
            time.sleep(2)
    raise RuntimeError(f"Could not connect to database: {last_error}")


init_db()


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"{salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, hash_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return hmac.compare_digest(dk.hex(), hash_hex)


def create_access_token(user_id: int, username: str) -> str:
    payload = {
        "sub": str(user_id),
        "username": username,
        "exp": datetime.now(timezone.utc) + timedelta(hours=JWT_EXPIRE_HOURS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user_id = int(payload["sub"])
    except (jwt.ExpiredSignatureError, jwt.InvalidTokenError, KeyError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Недійсний або протермінований токен",
        )

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, username FROM users WHERE id = %s", (user_id,))
            user = cur.fetchone()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Користувача не знайдено",
        )
    return user


class UserAuth(BaseModel):
    username: str
    password: str


class TaskCreate(BaseModel):
    title: str
    description: str = ""


class TaskUpdate(BaseModel):
    completed: bool


@app.get("/", include_in_schema=False)
def read_root():
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/api/health", tags=["System"])
def health_check():
    try:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        return {"status": "healthy", "database": "connected", "version": APP_VERSION}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/cache/stats", tags=["System"])
def cache_stats():
    if not CACHE_ENABLED or not redis_client:
        return {"enabled": False}
    info = redis_client.info("stats")
    hits = info.get("keyspace_hits", 0)
    misses = info.get("keyspace_misses", 0)
    total = hits + misses
    hit_rate = round((hits / total) * 100, 2) if total > 0 else 0.0
    return {
        "enabled": True,
        "ttl_seconds": CACHE_TTL,
        "hits": hits,
        "misses": misses,
        "hit_rate_percent": hit_rate,
    }


@app.post("/api/auth/register", status_code=201, tags=["Auth"])
def register(data: UserAuth):
    username = data.username.strip()
    if len(username) < 3:
        raise HTTPException(status_code=400, detail="Логін має містити мінімум 3 символи")
    if len(data.password) < 4:
        raise HTTPException(status_code=400, detail="Пароль має містити мінімум 4 символи")

    pw_hash = hash_password(data.password)
    try:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO users (username, password_hash) VALUES (%s, %s) RETURNING id, username",
                    (username, pw_hash),
                )
                user = cur.fetchone()
            conn.commit()
    except psycopg2.IntegrityError:
        raise HTTPException(status_code=409, detail="Користувач із таким логіном уже існує")

    token = create_access_token(user["id"], user["username"])
    return {"access_token": token, "token_type": "bearer", "username": user["username"]}


@app.post("/api/auth/login", tags=["Auth"])
def login(data: UserAuth):
    username = data.username.strip()
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, password_hash FROM users WHERE username = %s",
                (username,),
            )
            user = cur.fetchone()

    if not user or not verify_password(data.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Невірний логін або пароль")

    token = create_access_token(user["id"], user["username"])
    return {"access_token": token, "token_type": "bearer", "username": user["username"]}


@app.get("/api/auth/me", tags=["Auth"])
def get_me(current_user=Depends(get_current_user)):
    return current_user


@app.get("/api/tasks", tags=["Tasks"])
def get_tasks(current_user=Depends(get_current_user)):
    cache_key = f"tasks:user:{current_user['id']}"
    cached = cache_get(cache_key)
    if cached is not None:
        return cached

    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, title, description, completed FROM tasks WHERE user_id = %s ORDER BY id DESC",
                (current_user["id"],),
            )
            tasks = [dict(row) for row in cur.fetchall()]

    cache_set(cache_key, tasks)
    return tasks


@app.get("/api/tasks/{task_id}", tags=["Tasks"])
def get_task(task_id: int, current_user=Depends(get_current_user)):
    with get_db() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, title, description, completed FROM tasks WHERE id=%s AND user_id=%s",
            (task_id, current_user["id"]),
        )
        task = cur.fetchone()
    if not task:
        raise HTTPException(404, "Завдання не знайдено")
    return task


@app.post("/api/tasks", status_code=201, tags=["Tasks"])
def create_task(
    task: TaskCreate,
    current_user=Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    if not task.title.strip():
        raise HTTPException(status_code=400, detail="Назва не може бути порожньою")

    cache_key = None
    lock_key = None
    if idempotency_key and redis_client:
        cache_key = f"idemp:sync:{current_user['id']}:{idempotency_key}"
        lock_key = f"{cache_key}:lock"

        saved = redis_client.get(cache_key)
        if saved:
            data = json.loads(saved)
            return JSONResponse(status_code=data["status_code"], content=data["body"])

        if not redis_client.set(lock_key, "1", nx=True, ex=30):
            raise HTTPException(status_code=409, detail="Запит із цим Idempotency-Key уже виконується")

    try:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO tasks (user_id, title, description, completed)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, title, description, completed
                    """,
                    (current_user["id"], task.title.strip(), task.description.strip(), False),
                )
                new_task = dict(cur.fetchone())
            conn.commit()

        if cache_key and redis_client:
            redis_client.setex(
                cache_key,
                IDEMPOTENCY_TTL,
                json.dumps({"status_code": 201, "body": new_task}),
            )
        return new_task
    finally:
        if lock_key and redis_client:
            redis_client.delete(lock_key)


@app.post("/api/tasks/async", status_code=202, tags=["Tasks"])
def create_task_async(
    task: TaskCreate,
    current_user=Depends(get_current_user),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    if not task.title.strip():
        raise HTTPException(status_code=400, detail="Назва не може бути порожньою")
    if not sb_client:
        raise HTTPException(status_code=503, detail="Черга повідомлень не налаштована")

    cache_key = None
    lock_key = None
    if idempotency_key and redis_client:
        cache_key = f"idemp:async:{current_user['id']}:{idempotency_key}"
        lock_key = f"{cache_key}:lock"

        saved = redis_client.get(cache_key)
        if saved:
            data = json.loads(saved)
            return JSONResponse(status_code=data["status_code"], content=data["body"])

        if not redis_client.set(lock_key, "1", nx=True, ex=30):
            raise HTTPException(status_code=409, detail="Запит із цим Idempotency-Key уже виконується")

    try:
        job_id = str(uuid.uuid4())
        payload = {
            "job_id": job_id,
            "user_id": current_user["id"],
            "title": task.title.strip(),
            "description": task.description.strip(),
        }

        if redis_client:
            redis_client.setex(
                f"job:{job_id}",
                3600,
                json.dumps({"job_id": job_id, "user_id": current_user["id"], "status": "queued"}),
            )

        with sb_client.get_queue_sender(queue_name=SB_QUEUE) as sender:
            sender.send_messages(ServiceBusMessage(json.dumps(payload)))

        resp_body = {"job_id": job_id, "status": "queued"}
        if cache_key and redis_client:
            redis_client.setex(
                cache_key,
                IDEMPOTENCY_TTL,
                json.dumps({"status_code": 202, "body": resp_body}),
            )
        return resp_body
    finally:
        if lock_key and redis_client:
            redis_client.delete(lock_key)


@app.get("/api/jobs/{job_id}", tags=["Tasks"])
def get_job_status(job_id: str, current_user=Depends(get_current_user)):
    if not redis_client:
        raise HTTPException(status_code=503, detail="Redis недоступний")
    raw = redis_client.get(f"job:{job_id}")
    if not raw:
        raise HTTPException(status_code=404, detail="Задачу не знайдено")
    job = json.loads(raw)
    if job.get("user_id") != current_user["id"]:
        raise HTTPException(status_code=404, detail="Задачу не знайдено")
    return {"job_id": job["job_id"], "status": job["status"], "task_id": job.get("task_id")}


@app.put("/api/tasks/{task_id}", tags=["Tasks"])
def update_task(task_id: int, task: TaskUpdate, current_user=Depends(get_current_user)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE tasks SET completed = %s
                WHERE id = %s AND user_id = %s
                RETURNING id, completed
                """,
                (task.completed, task_id, current_user["id"]),
            )
            updated = cur.fetchone()
        conn.commit()
        if not updated:
            raise HTTPException(status_code=404, detail="Завдання не знайдено")
        return updated


@app.delete("/api/tasks/{task_id}", tags=["Tasks"])
def delete_task(task_id: int, current_user=Depends(get_current_user)):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM tasks WHERE id = %s AND user_id = %s",
                (task_id, current_user["id"]),
            )
            deleted_count = cur.rowcount
        conn.commit()
        if deleted_count == 0:
            raise HTTPException(status_code=404, detail="Завдання не знайдено")
        return {"message": "Завдання видалено"}