# Multi-tenant LLM-bot: полные реализации паттернов

Правила и причины — в теле навыка. Здесь готовый код.

## 1. Per-user file layout helpers

```text
data/
  users/<tg_user_id>/
    profile.json         # язык UI, режим, current_topic
    secrets.enc          # Fernet-encrypted BYOK creds
    history.jsonl        # conversation memory (rolling window)
    topics/<slug>/       # темы/проекты юзера
      config.json
      candidates.db      # SQLite
      drafts/<ts>.md
```

Хелперы `paths.user_dir(uid)`, `paths.topic_dir(uid, slug)` создают директорию on-demand. Никаких атомарных миграций при росте — каждый юзер мигрирует отдельно при следующем обращении.

## 2. BYOK sidechannel — dispatch и Fernet

```python
def dispatch(message):
    text = message["text"].strip()
    profile = state.load_profile(user_id)

    # Sidechannel FSM имеет приоритет НАД LLM-агентом
    dlg = profile.get("dialog")
    if dlg and dlg.get("flow", "").startswith("byok_") and not text.startswith("/cancel"):
        handle_byok_input(text, dlg)  # пишет в Fernet blob, отвечает "✅ сохранено"
        return

    # Команды-инициаторы тоже не идут в LLM — они только заводят dialog flag
    if text.startswith("/byok"):
        start_byok_wizard(parts[1:])  # → ставит profile["dialog"] = {"flow": "byok_bot"}
        return

    # Всё остальное — нормально в агент
    reply = agent.respond(user_id, chat_id, text)
    api.send_message(chat_id, reply)
```

Секрет валидируется (для tg-токена — `getMe` probe) и шифруется (Fernet, ключ из env `SECRET_KEY`):

```python
import base64, hashlib, json
from cryptography.fernet import Fernet

def _fernet():
    pw = os.environ["SECRET_KEY"]  # random 48-char string per deploy
    key = base64.urlsafe_b64encode(hashlib.sha256(pw.encode()).digest())
    return Fernet(key)

def secret_put(uid: str, key: str, value: str):
    p = paths.user_dir(uid) / "secrets.enc"
    data = json.loads(_fernet().decrypt(p.read_bytes())) if p.exists() else {}
    data[key] = value
    p.write_bytes(_fernet().encrypt(json.dumps(data).encode()))
    p.chmod(0o600)
```

## 3. Persistent reply keyboard

```python
def persistent_menu() -> dict:
    return {
        "keyboard": [
            [{"text": "📋 Темы"}, {"text": "➕ Новая тема"}],
            [{"text": "🔎 Мониторить"}, {"text": "✍️ Черновик"}],
            [{"text": "🗓 План недели"}, {"text": "📊 Статистика"}],
            [{"text": "🔐 BYOK"}, {"text": "⚙️ Настройки"}, {"text": "❓ Помощь"}],
        ],
        "resize_keyboard": True,
        "is_persistent": True,
    }
```

Передавать `reply_markup=persistent_menu()` в каждом ответе агента — клавиатура держится снизу. Юзер тыкает `📋 Темы` → бот получает буквальный текст `"📋 Темы"` → агент через system prompt знает, что это shortcut на `list_topics` tool.

## 6. Telethon channel discovery (`SearchRequest`)

```python
from telethon.tl.functions.contacts import SearchRequest
from telethon.tl.types import Channel

async def discover_channels(query: str, limit: int = 15) -> list[dict]:
    result = await client(SearchRequest(q=query, limit=limit))
    out = []
    for chat in result.chats:
        if not isinstance(chat, Channel):
            continue
        if chat.broadcast or chat.megagroup:
            out.append({
                "ref": f"@{chat.username}" if chat.username else str(chat.id),
                "title": chat.title,
                "participants": getattr(chat, "participants_count", None),
                "verified": bool(getattr(chat, "verified", False)),
                "type": "channel" if chat.broadcast else "group",
            })
    out.sort(key=lambda x: x.get("participants") or 0, reverse=True)
    return out[:limit]
```

Фильтр `chat.broadcast or chat.megagroup` ловит и каналы, и супергруппы; дискриминация — поле `type`.

## 7. FloodWait retry с backoff

```python
from telethon.errors import FloodWaitError

async def with_flood_retry(coro_factory, max_attempts=2):
    for attempt in range(max_attempts):
        try:
            return await coro_factory()
        except FloodWaitError as e:
            if e.seconds <= 20 and attempt < max_attempts - 1:
                log.info("flood wait %ss, retrying", e.seconds)
                await asyncio.sleep(e.seconds + 1)
                continue
            raise RuntimeError(f"Telegram flood-wait: {e.seconds}s — retry later")
```

## 9. Conversation memory (history.jsonl)

```python
def history_load(uid, limit=20):
    p = paths.user_dir(uid) / "history.jsonl"
    if not p.exists():
        return []
    lines = p.read_text(encoding="utf-8").splitlines()
    return [json.loads(l) for l in lines[-limit:] if l.strip()]

def history_append(uid, message):
    p = paths.user_dir(uid) / "history.jsonl"
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(message, ensure_ascii=False) + "\n")
```

Что писать: user message; assistant с tool_calls (`{"role": "assistant", "content": "", "tool_calls": [...]}`); tool результаты (`{"role": "tool", "tool_call_id": ..., "name": ..., "content": json_string}`); финальный assistant reply.

## 10. Whitelist

```python
def is_whitelisted(uid: int) -> bool:
    if os.environ.get("WHITELIST_ON") != "1":
        return True
    wl = paths.whitelist_path()
    if not wl.exists():
        return False
    return str(uid) in {line.strip() for line in wl.read_text().splitlines()}
```

Админ shell: `docker exec mybot bash -c "echo 12345 >> /data/whitelist.txt"`.
В отказе — ссылка на админа: `🚫 Доступ ограничен. Напиши @admin — добавлю.`
