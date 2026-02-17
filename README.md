# Anonymous Web-to-Telegram Chat

This project implements a secure, anonymous two-way chat bridge between a web interface (FastUI) and a Telegram Bot.

## Features
- **Anonymous Chat**: Users chat via a secure link without registration.
- **Two-Way Communication**: Messages sent from the web go to Telegram; replies in Telegram appear on the web.
- **Session Management**: Browser sessions persist via cookies.
- **Security**: HMAC-signed links prevent unauthorized access.
- **Browser-Server Payload Encryption**: Web messages are AES-GCM encrypted in browser and decrypted on server per `thread_id` secret.

## Prerequisites
- Python 3.10+
- A Telegram Bot Token (from [@BotFather](https://t.me/BotFather))

## Setup

1.  **Clone the repository** (if not already done).


2.  **Install dependencies using Pipenv**:
    Ensure you have `pipenv` installed (`pip install pipenv`).
    ```bash
    pipenv install
    ```

3.  **Configure Environment Variables**:
    - Copy `.env.example` to `.env`:
        ```bash
        cp .env.example .env
        # Windows PowerShell:
        Copy-Item .env.example .env
        ```
    - Edit `.env` and fill in your `BOT_TOKEN`.
    - Set a strong `SECRET_KEY` in `.env` (required for startup; app fails fast if missing or placeholder).
    - You can configure the `BASE_URL` in two ways:
        1. Set `BASE_URL` directly (e.g., `https://my-chat-app.com`).
        2. Set `PROTOCOL` (http/https), `HOST` (domain/ip), and `PORT`.
    - If running locally on port 8001 as suggested below, ensure `PORT=8001` in `.env`.

## Running the Application

1.  **Start the server**:
    ```bash
    pipenv run uvicorn main:app --reload --port 8001
    ```
    The server will start at `http://localhost:8001`.
    (Port `8001` is used here because `8000` is often reserved on Windows. If 8001 is busy, try another port.)
    The Telegram bot will start automatically in the background.

## Usage Guide

1.  **Open Telegram**: Start a chat with your bot and send `/start`.
2.  **Get Link**: The bot returns a link like:
    `http://localhost:8001/chat/{chat_id}/{thread_id}/{signature}#{thread_secret}`
    - `signature` protects link validity (`HMAC(chat_id:thread_id)`).
    - `thread_secret` is in URL fragment and is not sent in HTTP requests.
3.  **Open Link**: Click the link to open the web chat interface.
4.  **Chat**:
    - Type a message in the web interface and click "Submit". Ideally, you will receive it in Telegram.
    - In Telegram, click the **Reply** button on the message to send a response back to the web user.
    - On the web, click **Refresh Messages** to see the reply.

## Security Notes

- This is not "full" end-to-end encryption across Telegram. Server decrypts payloads before forwarding to Telegram.
- This protects message payloads on the browser-server segment from passive interception.
- Use HTTPS in production. Without HTTPS, an active MITM can inject JavaScript and steal secrets.

## Troubleshooting
- **Bot not responding**: Ensure `BOT_TOKEN` is correct in `.env`.
- **Database errors**: Delete `chat.db` to reset the database if schema changes cause issues.
