---
name: "publora-post"
description: "Publora — только эксклюзивы: LinkedIn-аналитика, реакции/комментарии, Telegram-доставка. Триггеры: «реакции linkedin». Дефолт публикации→postiz; текст коммента→comment-replies"
---


# Publora Post — единый скилл публикации и аналитики

Публикация, планирование и аналитика постов через Publora (MCP + REST). **Платформа — это параметр**: механика одна для всех, различаются только лимиты и platformSettings.

## Разграничение (не перепутай)

**КАНОН: дефолт публикации = postiz.** publora-post используется ТОЛЬКО для эксклюзивов Publora, которых нет в postiz:

1. **LinkedIn-аналитика** — `linkedin_post_stats`, `linkedin_account_stats`, `linkedin_followers`, `linkedin_profile_summary` (+ REST `/linkedin-post-statistics`).
2. **LinkedIn-реакции и комментарии** — `linkedin_create_reaction`, `linkedin_create_comment` (+ REST `/linkedin-comments`, `/linkedin-reactions`).
3. **Telegram-доставка через Publora** — в postiz платформы Telegram нет вообще (но для своего канала канон = `tg_client.py send`).

Обычную публикацию (X, LinkedIn, Instagram, TikTok, Threads, Bluesky, YouTube, Facebook, Mastodon) и всё, чего в Publora нет (Reddit, Pinterest, Slack, Discord, LinkedIn Pages), — делай через **postiz**.

- **publora-post (этот скилл)** — механика доставки через Publora на любую платформу.
- **tg-post** — пишет посты ГОЛОСОМ владелец для @your_handle. Контент — там, доставка — здесь.
- **postiz** — ДЕФОЛТНАЯ self-hosted система публикации (14 платформ). Отдельный стек, не смешивать.
- **linkedin-post-creator / linkedin-comment-drafter (режимы REPLY HANDLER и THREAD ENGAGEMENT — бывшие linkedin-reply-handler / linkedin-thread-engagement)** — контент и стратегия LinkedIn; сюда приходят только за доставкой/статистикой.

## Как пользоваться (общая механика)

1. **MCP**: сервер `publora` (`https://mcp.publora.com`, `Authorization: Bearer $PUBLORA_API_KEY`).
2. **REST fallback** (если MCP недоступен или нужны `platformSettings`): `https://api.publora.com/api/v1`, заголовок `x-publora-key: sk_...` (НЕ `Authorization: Bearer`).
3. **Подключённые аккаунты**: `GET /platform-connections` → берёшь platform ID нужной платформы.
4. **Публикация**: `create_post` c `platforms: ["<platform-id>", ...]` (можно несколько платформ разом), `content`, `scheduledTime` (ISO 8601, ОБЯЗАТЕЛЕН — для «сейчас» ставь now + 1 мин).
5. **Медиа**: `get_upload_url` (`postGroupId`, `fileName`, `contentType`, `type: image|video`) → PUT файла по presigned URL.
6. **Управление**: `list_posts` / `update_post` / `delete_post`.
7. **LinkedIn аналитика и engagement**: `linkedin_post_stats`, `linkedin_account_stats`, `linkedin_followers`, `linkedin_profile_summary`, `linkedin_create_reaction`, `linkedin_create_comment` (+ REST `/linkedin-comments`, `/linkedin-reactions`, `/linkedin-post-statistics`).
8. **Платформо-специфика** (лимиты, форматы, настройки, troubleshooting) — в references ниже.

### Platform ID форматы

| Платформа | ID | Пример |
|---|---|---|
| X/Twitter | `twitter-{id}` | `twitter-123456789` |
| Threads | `threads-{id}` | `threads-12345` |
| Instagram | `instagram-{id}` | `instagram-11223344` |
| TikTok | `tiktok-{id}` | `tiktok-99887766` |
| Bluesky | `bluesky-{did}` | `bluesky-did:plc:abc123xyz` |
| Telegram | `telegram-{chat_id}` | `telegram-1001234567890` |
| LinkedIn | `linkedin-{id}` | `linkedin-Tz9W5i6ZYG` |
| YouTube | `youtube-{channel_id}` | `youtube-UCxxx` |
| Facebook | `facebook-{page_id}` | `facebook-112233445566` |
| Mastodon | `mastodon-{id}` | `mastodon-456` |

### Ключевые лимиты-грабли (полные таблицы в references)

- X: 280 симв (emoji = 2), авто-треддинг, ручной разрыв `---`, видео ≤ 2 мин, нужен платный Pro-план.
- Threads: 500 симв, максимум 1 хэштег, карусель 2-10 картинок.
- Instagram: **только JPEG** (PNG упадёт), только Business-аккаунт, текст-only постов нет.
- TikTok: только видео, ≥ 23 FPS, неаудированное приложение = только `SELF_ONLY` (приватные).
- Bluesky: 300 симв, картинки ~1 МБ, app password (не основной пароль).
- Telegram (Bot API): caption ≤ 1 024 симв при медиа, видео ≤ 50 МБ, бот должен быть админом.
- LinkedIn: 3 000 симв (первые 210 видимы), никакого rich text, карусель = PDF-документ.
- Планы Publora: Starter 15 постов/мес (X недоступен), Pro 100, Premium 500.

## References (полные тела бывших скиллов)

| Платформа / задача | Файл |
|---|---|
| X/Twitter | `references/x-post/SKILL.md` |
| Threads | `references/threads-post/SKILL.md` |
| Instagram | `references/instagram-post/SKILL.md` |
| TikTok | `references/tiktok-post/SKILL.md` |
| Bluesky | `references/bluesky-post/SKILL.md` |
| Telegram | `references/telegram-post/SKILL.md` |
| YouTube / Facebook / Mastodon | `references/social-post/SKILL.md` |
| LinkedIn публикация + comments/reactions REST (url_parser, PubloraClient, реакции INTEREST-маппинг) | `references/linkedin-post/SKILL.md` |
| LinkedIn аналитика (post/account stats, followers, thread engagement, Kevin Payne window) | `references/linkedin-analytics/SKILL.md` |

Локальные инструменты LinkedIn: `~/.gemini/config/skills/publora-post/scripts/lib/` (url_parser.py, PubloraClient), CLI `~/.gemini/config/skills/publora-post/scripts/post_comment.py` — описаны в references/linkedin-post.
