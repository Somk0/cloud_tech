import hashlib
import hmac
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import psycopg2
import threading
import json
import redis
from contextlib import contextmanager
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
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



def cache_get(key: str):
    if not redis_client:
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
    if not redis_client:
        return
    try:
        redis_client.setex(key, ttl, json.dumps(value))
    except Exception as e:
        print(f"CACHE_ERROR op=set err={e}", flush=True)

security = HTTPBearer()

redis_client = None
if CACHE_ENABLED and REDIS_URL:
    redis_client = redis.Redis.from_url(
        REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=1,
    )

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
                            completed BOOLEAN NOT NULL DEFAULT FALSE
                        )
                    """)
                    # На випадок, якщо таблиця tasks вже існувала без user_id
                    cur.execute("""
                        ALTER TABLE tasks
                        ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id) ON DELETE CASCADE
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
            tasks = cur.fetchall()

    cache_set(cache_key, tasks)
    return tasks

@app.get("/api/tasks/{task_id}", tags=["Tasks"])
def get_task(task_id: int, current_user=Depends(get_current_user)):
    with get_db() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, title, description, completed FROM tasks WHERE id=%s AND user_id=%s",
                    (task_id, current_user["id"]))
        task = cur.fetchone()
    if not task:
        raise HTTPException(404, "Завдання не знайдено")
    return task

@app.post("/api/tasks", status_code=201, tags=["Tasks"])
def create_task(task: TaskCreate, current_user=Depends(get_current_user)):
    if not task.title.strip():
        raise HTTPException(status_code=400, detail="Назва не може бути порожньою")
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
            new_task = cur.fetchone()
        conn.commit()
        return new_task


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


@app.get("/api/cache/stats", tags=["System"])
def cache_stats():
    if not redis_client:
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