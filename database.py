import aiosqlite
from datetime import datetime
from pydantic import BaseModel, ConfigDict
from enum import Enum
from typing import Optional, List
import asyncio

DB_NAME = "chat.db"

class Direction(str, Enum):
    WEB_TO_TG = "web_to_tg"
    TG_TO_WEB = "tg_to_web"

class MessageModel(BaseModel):
    id: int
    session_id: str
    chat_id: int
    thread_id: str
    direction: Direction
    text: str
    created_at: datetime
    
    model_config = ConfigDict(from_attributes=True)

class SessionModel(BaseModel):
    session_id: str
    chat_id: int
    thread_id: str
    created_at: datetime
    last_active: datetime

async def init_db():
    async with aiosqlite.connect(DB_NAME) as db:
        # For MVP, drop tables to apply schema changes - REMOVED for persistence
        # await db.execute("DROP TABLE IF EXISTS messages")
        # await db.execute("DROP TABLE IF EXISTS sessions")
        
        await db.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                chat_id INTEGER NOT NULL,
                thread_id TEXT NOT NULL,
                direction TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("CREATE INDEX IF NOT EXISTS idx_thread_id ON messages(thread_id);")
        
        await db.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                chat_id INTEGER NOT NULL,
                thread_id TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("CREATE INDEX IF NOT EXISTS idx_sessions_thread_id ON sessions(thread_id);")
        await db.execute("""
            CREATE TABLE IF NOT EXISTS thread_secrets (
                thread_id TEXT PRIMARY KEY,
                secret_b64 TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.commit()

async def create_session(session_id: str, chat_id: int, thread_id: str):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "INSERT OR IGNORE INTO sessions (session_id, chat_id, thread_id, last_active) VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
            (session_id, chat_id, thread_id)
        )
        await db.commit()

async def update_session_activity(session_id: str):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "UPDATE sessions SET last_active = CURRENT_TIMESTAMP WHERE session_id = ?",
            (session_id,)
        )
        await db.commit()

async def get_active_session(thread_id: str) -> Optional[str]:
    """Get the most recently active session for a thread_id."""
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT session_id FROM sessions WHERE thread_id = ? ORDER BY last_active DESC LIMIT 1",
            (thread_id,)
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else None

async def upsert_thread_secret(thread_id: str, secret_b64: str):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            """
            INSERT INTO thread_secrets (thread_id, secret_b64)
            VALUES (?, ?)
            ON CONFLICT(thread_id) DO UPDATE SET secret_b64=excluded.secret_b64
            """,
            (thread_id, secret_b64),
        )
        await db.commit()

async def get_thread_secret(thread_id: str) -> Optional[str]:
    async with aiosqlite.connect(DB_NAME) as db:
        async with db.execute(
            "SELECT secret_b64 FROM thread_secrets WHERE thread_id = ? LIMIT 1",
            (thread_id,),
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else None

async def add_message(session_id: str, chat_id: int, thread_id: str, direction: Direction, text: str):
    async with aiosqlite.connect(DB_NAME) as db:
        await db.execute(
            "INSERT INTO messages (session_id, chat_id, thread_id, direction, text) VALUES (?, ?, ?, ?, ?)",
            (session_id, chat_id, thread_id, direction.value, text)
        )
        if direction == Direction.WEB_TO_TG:
             # Upsert session to ensure it exists (e.g. after restart) and update last_active
             await db.execute(
                """
                INSERT INTO sessions (session_id, chat_id, thread_id, last_active) 
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(session_id) DO UPDATE SET last_active=CURRENT_TIMESTAMP
                """,
                (session_id, chat_id, thread_id)
            )
        await db.commit()

async def get_messages(thread_id: str) -> List[MessageModel]:
    async with aiosqlite.connect(DB_NAME) as db:
        db.row_factory = aiosqlite.Row
        # Filter by thread_id, not session_id, so all sessions on this thread see history
        async with db.execute("SELECT * FROM messages WHERE thread_id = ? ORDER BY created_at ASC", (thread_id,)) as cursor:
            rows = await cursor.fetchall()
            messages = []
            for row in rows:
                created_at = row['created_at']
                if isinstance(created_at, str):
                    try:
                        created_at = datetime.fromisoformat(created_at)
                    except ValueError:
                        try:
                            created_at = datetime.strptime(created_at, "%Y-%m-%d %H:%M:%S")
                        except:
                            pass
                
                messages.append(MessageModel(
                    id=row['id'],
                    session_id=row['session_id'],
                    chat_id=row['chat_id'],
                    thread_id=row['thread_id'],
                    direction=Direction(row['direction']),
                    text=row['text'],
                    created_at=created_at
                ))
            return messages
