from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from fastui import FastUI, AnyComponent, prebuilt_html, components as c
from fastui.events import GoToEvent, PageEvent
from fastui.components.display import DisplayLookup
from fastui.forms import fastui_form
from contextlib import asynccontextmanager
from typing import Annotated, List, Optional
from pydantic import BaseModel, Field
import asyncio
import logging
import uuid

from database import init_db, add_message, get_messages, create_session, get_active_session, Direction, MessageModel
from utils import verify_chat_link, generate_session_id
from bot import start_bot, bot, dp, send_telegram_message

# Setup logging
logging.basicConfig(level=logging.INFO)

# Global background task for bot
bot_task = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    await init_db()
    # Start bot in background
    global bot_task
    # Run bot polling in separate task
    # Note: running bot in same loop is standard for small apps, but polling blocks. 
    # Must use asyncio.create_task for aiogram polling.
    from bot import router
    dp.include_router(router)
    loop = asyncio.get_event_loop()
    bot_task = loop.create_task(dp.start_polling(bot))
    
    yield
    
    # Shutdown
    if bot_task:
        bot_task.cancel()
        try:
            await bot_task
        except asyncio.CancelledError:
            pass
    await bot.session.close()

app = FastAPI(lifespan=lifespan)

# Pydantic models for FastUI Forms
class MessageForm(BaseModel):
    text: str = Field(..., title="Message", description="Type your message...")

# --- API Endpoints ---

@app.get("/api/chat/{chat_id}/{thread_id}/{hash_val}", response_model=FastUI, response_model_exclude_none=True)
async def chat_interface(chat_id: int, thread_id: str, hash_val: str, request: Request, session_id: Optional[str] = None):
    # Verify Hash
    if not verify_chat_link(chat_id, thread_id, hash_val):
        return [c.Page(components=[c.Heading(text="Invalid or expired link.", level=1)])]

    # Handle Session (Check cookie or generated)
    # FastUI calls this endpoint to get UI. Browser handles cookies.
    # We can also pass session_id in query if needed, but cookie is better.
    # If no session cookie, we generate one and set - wait, FastUI endpoint returns JSON components. It cannot set cookie easily?
    # Actually, we can set cookie on the initial HTML load or use middleware.
    # But here we are inside FastUI response.
    # Let's rely on a cookie 'chat_session_id'.
    
    cookie_session_id = request.cookies.get(f"chat_session_{thread_id}")
    if not cookie_session_id:
        # We need to set it. But returning components doesn't set cookie directly in FastUI easily unless we wrap response.
        # Alternatively, we can use a redirect to a setup endpoint?
        # Or just generate it and pass in hidden field, but standard way is cookie.
        # For MVP, let's assume the user has a session or we instruct them to 'Start'.
        # Better: Redirect to a 'init_session' endpoint that sets cookie and redirects back.
        pass # implemented in init_session

    if not cookie_session_id:
         return [c.Page(components=[
             c.Heading(text="Welcome to Anonymous Chat"),
             c.Button(text="Start Chat", on_click=GoToEvent(url=f"/chat/{chat_id}/{thread_id}/{hash_val}/init"))
         ])]

    # Fetch messages
    messages = await get_messages(thread_id)
    
    return [
        c.Page(
            components=[
                c.Heading(text="Anonymous Chat", level=2),
                c.Div(components=[
                    c.Div(components=[
                        c.Text(text=f"{msg.direction}: {msg.text}") 
                        # Better UI: Bubble based on direction
                        # c.Div(text=msg.text, class_name="bubble-left" if msg.direction...)
                    ], class_name="message-line") for msg in messages
                ], class_name="message-list"),
                
                c.ModelForm(model=MessageForm, submit_url=f"/api/chat/{chat_id}/{thread_id}/{hash_val}/send"),
                
                # Polling / Refresh

                c.Button(text="Refresh Messages", on_click=GoToEvent(url=f"/chat/{chat_id}/{thread_id}/{hash_val}?refresh={str(uuid.uuid4())}"), class_name="refresh-btn"),
                
                # Auto-refresh hint (FastUI doesn't support passive polling easily without custom component)
                c.Div(components=[c.Text(text="Click refresh to see new messages.")], class_name="text-muted")
            ]
        )
    ]

@app.get("/api/chat/{chat_id}/{thread_id}/{hash_val}/init", response_model=FastUI, response_model_exclude_none=True)
async def init_session(chat_id: int, thread_id: str, hash_val: str, response: Response):
    if not verify_chat_link(chat_id, thread_id, hash_val):
        # Return error page components
        return [c.Page(components=[c.Heading(text="Invalid link", level=1)])]
    
    session_id = generate_session_id()
    await create_session(session_id, chat_id, thread_id)
    
    response.set_cookie(key=f"chat_session_{thread_id}", value=session_id, max_age=86400) # 1 day
    
    # Return FireEvent to navigate to chat page
    # Since we are setting cookie, next request to /chat/... should succeed
    return [c.FireEvent(event=GoToEvent(url=f"/chat/{chat_id}/{thread_id}/{hash_val}"))]

@app.post("/api/chat/{chat_id}/{thread_id}/{hash_val}/send", response_model=FastUI, response_model_exclude_none=True)
async def send_message(chat_id: int, thread_id: str, hash_val: str, form: Annotated[MessageForm, fastui_form(MessageForm)], request: Request):
    if not verify_chat_link(chat_id, thread_id, hash_val):
          return [c.FireEvent(event=GoToEvent(url=f"/chat/{chat_id}/{thread_id}/{hash_val}"))]

    cookie_session_id = request.cookies.get(f"chat_session_{thread_id}")
    if not cookie_session_id:
        return [c.FireEvent(event=GoToEvent(url=f"/chat/{chat_id}/{thread_id}/{hash_val}"))]

    # Save message
    await add_message(cookie_session_id, chat_id, thread_id, Direction.WEB_TO_TG, form.text)
    
    # Notify Telegram
    await send_telegram_message(chat_id, form.text, thread_id)

    # Return UI update (clears form and refreshes list)
    return [c.FireEvent(event=GoToEvent(url=f"/chat/{chat_id}/{thread_id}/{hash_val}?refresh={str(uuid.uuid4())}"))]

# --- HTML Serving ---
@app.get("/{path:path}")
async def html_landing():
    html = prebuilt_html(title="Anonymous Chat")
    # Inject auto-refresh script
    script = """
    <script>
        setInterval(() => {
            const btn = document.querySelector('.refresh-btn');
            const input = document.querySelector('input');
            const textarea = document.querySelector('textarea');
            const isFocused = (document.activeElement === input) || (document.activeElement === textarea);
            
            if (btn && !isFocused) {
                btn.click();
                console.log("Auto-refreshing...");
            }
        }, 2000);
    </script>
    """
    html = html.replace("</body>", f"{script}</body>")
    return HTMLResponse(html)

