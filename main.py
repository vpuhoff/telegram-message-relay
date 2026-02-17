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

from database import init_db, add_message, get_messages, create_session, get_active_session, get_thread_secret, Direction, MessageModel
from utils import verify_chat_link, generate_session_id, encrypt_text_for_browser, decrypt_text_from_browser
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

    thread_secret = await get_thread_secret(thread_id)
    if not thread_secret:
        return [c.Page(components=[c.Heading(text="Encryption key not found for this thread.", level=1)])]

    # Fetch messages
    messages = await get_messages(thread_id)
    encrypted_messages = []
    for msg in messages:
        try:
            encrypted_messages.append(
                {
                    "direction": msg.direction,
                    "payload": encrypt_text_for_browser(msg.text, thread_secret),
                }
            )
        except Exception as exc:
            logging.exception("Failed to encrypt message for browser: %s", exc)

    return [
        c.Page(
            components=[
                c.Div(components=[
                    c.Heading(text="Anonymous Chat", level=2, class_name="text-center mb-4"),
                    c.Div(components=[
                        c.Div(components=[
                            c.Div(
                                components=[c.Text(text=msg["payload"])],
                                class_name=f"message-bubble encrypted-msg {'bubble-user' if msg['direction'] == Direction.WEB_TO_TG else 'bubble-bot'}"
                            )
                        ], class_name=f"d-flex {'justify-content-end' if msg['direction'] == Direction.WEB_TO_TG else 'justify-content-start'}")
                        for msg in encrypted_messages
                    ], class_name="message-list"),
                    
                    c.ModelForm(model=MessageForm, submit_url=f"/api/chat/{chat_id}/{thread_id}/{hash_val}/send", display_mode='page'),
                    
                    # Hidden Refresh Button (clicked by script)
                    c.Button(text="Refresh", on_click=GoToEvent(url=f"/chat/{chat_id}/{thread_id}/{hash_val}?refresh={str(uuid.uuid4())}"), class_name="refresh-btn"),
                ], class_name="chat-container")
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

    thread_secret = await get_thread_secret(thread_id)
    if not thread_secret:
        return [c.Page(components=[c.Heading(text="Encryption key not found for this thread.", level=1)])]

    try:
        plaintext = decrypt_text_from_browser(form.text, thread_secret)
    except Exception:
        return [c.Page(components=[c.Heading(text="Failed to decrypt message.", level=1)])]

    # Save message
    await add_message(cookie_session_id, chat_id, thread_id, Direction.WEB_TO_TG, plaintext)
    
    # Notify Telegram
    await send_telegram_message(chat_id, plaintext, thread_id)

    # Return UI update (clears form and refreshes list)
    return [c.FireEvent(event=GoToEvent(url=f"/chat/{chat_id}/{thread_id}/{hash_val}?refresh={str(uuid.uuid4())}"))]

# --- HTML Serving ---
@app.get("/{path:path}")
async def html_landing():
    html = prebuilt_html(title="Anonymous Chat")
    # Inject custom CSS and auto-refresh script
    style = """
    <style>
        body { background-color: #f8f9fa; margin: 0; overflow: hidden; } /* Hide body scroll, use inner scroll */
        
        /* Override FastUI generic container styles to remove spacing */
        .container, .container-fluid { max-width: 100% !important; padding: 0 !important; margin: 0 !important; }
        div[class*="mt-"], div[class*="py-"], div[class*="pt-"] { margin-top: 0 !important; padding-top: 0 !important; }
        
        .chat-container { max-width: 600px; margin: 0 auto; background: white; height: 100vh; display: flex; flex-direction: column; box-shadow: 0 0 10px rgba(0,0,0,0.1); }
        .message-list { flex-grow: 1; overflow-y: auto; padding: 20px; display: flex; flex-direction: column; gap: 10px; }
        .message-bubble { max-width: 80%; padding: 10px 15px; border-radius: 15px; position: relative; word-wrap: break-word; }
        .bubble-user { background-color: #007bff; color: white; border-bottom-right-radius: 5px; align_self: flex-end; }
        .bubble-bot { background-color: #e9ecef; color: #333; border-bottom-left-radius: 5px; align_self: flex-start; }
        .refresh-btn { display: none !important; }
        .text-muted { font-size: 0.8rem; text-align: center; margin-top: 5px; color: #ccc !important; }
        
        /* Form Styling */
        form { display: flex; gap: 10px; padding: 15px; background: #f8f9fa; border-top: 1px solid #eee; align-items: center; }
        /* Override FastUI/Bootstrap grid classes that constrict width */
        .chat-container form { width: 100% !important; max-width: 100% !important; flex: 0 0 100% !important; }
        .chat-container .row { width: 100% !important; margin: 0 !important; }
        
        form > div { flex-grow: 1; margin-bottom: 0 !important; width: 100%; }
        form input { width: 100%; border: 1px solid #ced4da; border-radius: 4px; padding: 6px 12px; }
        form label { display: none; }
        form .form-text { display: none; }
        form button { margin-top: 0 !important; height: 38px; }
    </style>
    """
    script = """
    <script>
        const keyForPath = () => {
            const parts = window.location.pathname.split('/').filter(Boolean);
            if (parts.length < 3 || parts[0] !== 'chat') return null;
            const threadId = parts[2];
            return `thread_secret_${threadId}`;
        };

        const syncSecretFromHash = () => {
            const key = keyForPath();
            if (!key) return;
            if (window.location.hash && window.location.hash.length > 1) {
                sessionStorage.setItem(key, window.location.hash.slice(1));
                history.replaceState(null, "", window.location.pathname + window.location.search);
            }
        };

        const getThreadSecret = () => {
            const key = keyForPath();
            if (!key) return null;
            return sessionStorage.getItem(key);
        };

        const decodeB64Url = (value) => {
            const padded = value + "=".repeat((4 - (value.length % 4)) % 4);
            const base64 = padded.replace(/-/g, '+').replace(/_/g, '/');
            const raw = atob(base64);
            return Uint8Array.from(raw, c => c.charCodeAt(0));
        };

        const encodeB64Url = (bytes) => {
            const binary = String.fromCharCode(...bytes);
            return btoa(binary).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/g, '');
        };

        const importAesKey = async (secret) => crypto.subtle.importKey(
            "raw",
            decodeB64Url(secret),
            { name: "AES-GCM" },
            false,
            ["encrypt", "decrypt"]
        );

        const encryptPayload = async (plaintext, secret) => {
            const iv = crypto.getRandomValues(new Uint8Array(12));
            const key = await importAesKey(secret);
            const data = new TextEncoder().encode(plaintext);
            const encrypted = await crypto.subtle.encrypt({ name: "AES-GCM", iv }, key, data);
            return `enc:v1:${encodeB64Url(iv)}:${encodeB64Url(new Uint8Array(encrypted))}`;
        };

        const decryptPayload = async (payload, secret) => {
            if (!payload || !payload.startsWith("enc:v1:")) return payload;
            const parts = payload.split(":");
            if (parts.length !== 4) return "[invalid encrypted payload]";
            const iv = decodeB64Url(parts[2]);
            const ciphertext = decodeB64Url(parts[3]);
            const key = await importAesKey(secret);
            const decrypted = await crypto.subtle.decrypt({ name: "AES-GCM", iv }, key, ciphertext);
            return new TextDecoder().decode(decrypted);
        };

        const decryptVisibleMessages = async () => {
            const secret = getThreadSecret();
            if (!secret) return;
            const nodes = document.querySelectorAll('.encrypted-msg');
            for (const node of nodes) {
                if (node.dataset.decrypted === "1") continue;
                const raw = (node.textContent || "").trim();
                if (!raw.startsWith("enc:v1:")) continue;
                try {
                    const plain = await decryptPayload(raw, secret);
                    node.textContent = plain;
                    node.dataset.decrypted = "1";
                } catch (err) {
                    node.textContent = "[decrypt error]";
                    node.dataset.decrypted = "1";
                }
            }
        };

        const hookFormEncryption = () => {
            const secret = getThreadSecret();
            if (!secret) return;
            const forms = document.querySelectorAll('form');
            for (const form of forms) {
                if (form.dataset.cryptoHooked === "1") continue;
                form.dataset.cryptoHooked = "1";
                form.addEventListener('submit', async (event) => {
                    const input = form.querySelector('input[name="text"], textarea[name="text"], input, textarea');
                    if (!input) return;
                    const value = input.value || "";
                    if (!value || value.startsWith("enc:v1:")) return;
                    event.preventDefault();
                    try {
                        input.value = await encryptPayload(value, secret);
                    } catch (err) {
                        return;
                    }
                    form.submit();
                });
            }
        };

        syncSecretFromHash();
        decryptVisibleMessages();
        hookFormEncryption();

        setInterval(() => {
            decryptVisibleMessages();
            hookFormEncryption();
            const btn = document.querySelector('.refresh-btn');
            const input = document.querySelector('input');
            const textarea = document.querySelector('textarea');
            const isFocused = (document.activeElement === input) || (document.activeElement === textarea);
            
            if (btn && !isFocused) {
                btn.click();
                // Scroll to bottom after refresh if near bottom? 
                // Hard to do with full page reload. FastUI re-renders.
            }
        }, 2000);
    </script>
    """
    html = html.replace("</head>", f"{style}</head>")
    html = html.replace("</body>", f"{script}</body>")
    return HTMLResponse(html)

