import os
import time
from pathlib import Path
import psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="Cloud Demo REST API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = Path(__file__).resolve().parent
DATABASE_URL = os.getenv("DATABASE_URL")
APP_VERSION = os.getenv("APP_VERSION", "v1.0")


def get_db():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL environment variable is not set")
    return psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)


def init_db():
    for attempt in range(10):
        try:
            with get_db() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS tasks (
                            id SERIAL PRIMARY KEY,
                            title TEXT NOT NULL,
                            description TEXT DEFAULT '',
                            completed BOOLEAN NOT NULL DEFAULT FALSE
                        )
                    """)
                conn.commit()
            return
        except Exception as e:
            print(f"Waiting for database (attempt {attempt + 1}/10): {e}")
            time.sleep(2)
    raise RuntimeError("Could not connect to database")


init_db()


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


@app.get("/api/tasks", tags=["Tasks"])
def get_tasks():
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, title, description, completed FROM tasks ORDER BY id DESC")
            return cur.fetchall()


@app.post("/api/tasks", status_code=201, tags=["Tasks"])
def create_task(task: TaskCreate):
    if not task.title.strip():
        raise HTTPException(status_code=400, detail="Назва не може бути порожньою")
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO tasks (title, description, completed) VALUES (%s, %s, %s) RETURNING id, title, description, completed",
                (task.title.strip(), task.description.strip(), False),
            )
            new_task = cur.fetchone()
        conn.commit()
        return new_task


@app.put("/api/tasks/{task_id}", tags=["Tasks"])
def update_task(task_id: int, task: TaskUpdate):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE tasks SET completed = %s WHERE id = %s RETURNING id, completed",
                (task.completed, task_id),
            )
            updated = cur.fetchone()
        conn.commit()
        if not updated:
            raise HTTPException(status_code=404, detail="Завдання не знайдено")
        return updated


@app.delete("/api/tasks/{task_id}", tags=["Tasks"])
def delete_task(task_id: int):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM tasks WHERE id = %s", (task_id,))
            deleted_count = cur.rowcount
        conn.commit()
        if deleted_count == 0:
            raise HTTPException(status_code=404, detail="Завдання не знайдено")
        return {"message": "Завдання видалено"}