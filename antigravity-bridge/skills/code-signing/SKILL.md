---
name: "code-signing"
description: "Подпись приложений (sign.py): Windows (Certum SimplySign: exe/dll/msi), macOS (Developer ID + нотаризация), Android (apk/aab). Триггеры: «подпиши exe/msi», «SmartScreen», «Gatekeeper», «signtool», «сертум», «нотаризация»"
---


# Подпись приложений: Windows, macOS, Android

У владельца три подписывающих ключа. Какой нужен, определяет тип файла. Ключи не копируются и не
печатаются: Windows-ключ живёт в облаке Certum, Apple и Android лежат в `~/.claude/.credentials.master.env`
и в секретах GitHub. Всё, что можно сделать за агента, делает `scripts/sign.py`.

| Файл | Чем подписывается | Где подписывается | Срок |
|---|---|---|---|
| `.exe` `.dll` `.msi` `.cab` | Certum Code Signing (облако, SimplySign) | только на этом Windows-ПК: `sign.py windows` | сертификат до 05.10.2027 |
| `.app` `.dmg` `.pkg` | Apple Developer ID Application + нотаризация | только в CI на macOS-раннере (Mac не нужен): навык `apple-developer` | сертификат до 09.07.2031, членство до 09.07.2027 |
| `.aab` `.apk` | upload-keystore Nomad (алиас `upload`) | Gradle в `~/projects/mobile-app/android` из `key.properties` | ключ до 08.01.2054 |
| `.vsix`, npm, Docker, PDF, коммиты | не покрыто этим навыком | сначала спроси владельца | |

## Быстрый старт

```
python ~/.gemini/config/skills/code-signing/scripts/sign.py status                      # что доступно сейчас (секреты не печатает)
python ~/.gemini/config/skills/code-signing/scripts/sign.py windows <файл> [<файл> ...]  # войти, подписать, проверить
python ~/.gemini/config/skills/code-signing/scripts/sign.py verify <файл> ...            # наша ли подпись, Valid, есть ли метка времени
python ~/.gemini/config/skills/code-signing/scripts/sign.py login                        # только вход в SimplySign (идемпотентно)
```

Коды выхода: 0 готово; 1 файл не подписан или проверка не прошла; 2 начать нельзя (нет signtool, не вышел
вход, нет файла, чужое расширение). `windows` отказывается подписывать файл с чужой действительной
подписью (вендорские установщики) и пропускает уже подписанный нами; `verify --any` принимает любого издателя.
Проект на electron-builder (creator-installer) подписывает сам: `npm run dist:win` / `dist:win:lite`, руками не надо.

## Правила для любой платформы

1. Подписывай только то, что собрано из кода владельца в этой работе. Скачанное и чужое не подписывай.
2. Секреты (сид TOTP `CERTUM_SIMPLYSIGN_*`, пароли `.p12`, `.jks`, ключ `.p8`, `key.properties`) не печатать,
   не логировать, не класть в репозиторий, в отчёты и в чаты. Файл подписи после выпуска не менять ни на байт.
3. Метка времени обязательна: без неё подпись умирает вместе с сертификатом.
4. Вход в SimplySign общий на все процессы: `--close` у коннектора не вызывать, человека о кодах не просить.
5. Лимит Certum 5000 подписей в месяц. Никогда не жать «Remove Certificate» в SimplySign Desktop.
6. Наружу (публикация, магазин) выкладывает только то, что прошло `verify`. Публиковать без явного слова
   владельца нельзя (общее правило сессий, не только подписи).
7. Три неудачи подряд: остановиться и доложить, что видно в журнале (`Документы\SimplySignLog`), без сидов и кодов.

## Справочники (читать по нужной платформе)

- `references/windows-certum.md`: что такое Certum и SimplySign, как устроен вход, разбор ошибок, перевыпуск.
- `references/macos-apple.md`: реквизиты, секреты GitHub, цепочка подпись → нотаризация → степлинг, что проверять.
- `references/android-nomad.md`: upload-keystore, Gradle, Play App Signing, проверка `.apk`/`.aab`.

## Как расширить

Новая подпись (Chrome Web Store, GPG, MSIX…): добавь секцию в `sign.py status`, подкоманду по образцу `windows`
(проверка до, подпись, проверка после, коды выхода как выше), строку в таблицу и справочник в `references/`.
Не проверенное на деле помечай «не проверялось».
