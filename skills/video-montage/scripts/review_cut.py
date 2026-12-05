#!/usr/bin/env python3
"""Приёмка готового ролика: посмотреть и послушать, а не поверить на слово.

Зачем нужен отдельный шаг. Ролик собирается по плану, а план проверить нельзя — он
описывает намерение. Проверить можно только то, что реально записалось в файл: там
бывает и чёрный кадр вместо картинки, и голос, ушедший под музыку, и перегруз, и
тишина в конце. Всё это соберётся без единой ошибки в логе и будет выглядеть как
успешная сборка.

Скрипт готовит две вещи, которые человек (или модель) может воспринять напрямую:

    контактный лист  — сетка кадров через равные промежутки, видно весь ролик разом
    замеры звука     — громкость по стандарту вещания, пики, доля тишины, баланс

Оценки скрипт не выносит: он показывает то, что есть, и отмечает места, которые
стоит посмотреть внимательно.

Перед контактным листом печатается ВЕРДИКТ ФАЙЛА: рендер (ffprobe и полный декод,
validate_render.py) и громкость по профилю (audio_loudness_report.py); оба лежат в
video-editor/scripts/delivery_qa/. Вердикт говорит, что файл читается, декодируется и
звучит в допуске профиля; смотреть и слушать всё равно нужно.

    python review_cut.py reel.mp4 -o review/
    python review_cut.py reel.mp4 -o review/ --tiles 20
    python review_cut.py reel.mp4 -o review/ --loudness-profile webinar-house
    python review_cut.py reel.mp4 -o review/ --render-profile story-v3-house --no-decode
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys

# Приёмка файла живёт в соседнем навыке. Модули подключаются по пути (так работает и ~/.claude/skills,
# и любая копия дерева), а bytecode выключен до импорта, иначе в delivery_qa появится __pycache__.
sys.dont_write_bytecode = True
QA_DIR = pathlib.Path(__file__).resolve().parents[2] / "video-editor" / "scripts" / "delivery_qa"
QA_IMPORT_ERROR = ""
try:
    sys.path.insert(0, str(QA_DIR))
    import audio_loudness_report as alr   # check(): громкость по профилю
    import validate_render as vr          # check(): рендер и декодирование
except Exception as _exc:                 # без модулей приёмка файла пропускается, остальной разбор идёт
    alr = vr = None
    QA_IMPORT_ERROR = f"{type(_exc).__name__}: {_exc}"

NOT_RUN = "не выполнен"


def _tool(name: str) -> str:
    """Абсолютный путь к ffmpeg/ffprobe, найденный только по PATH, как у гейтов: на Windows голое имя ищется сначала в рабочей папке,
    и подложенный ffprobe.exe молча подменял бы измерение (review F-08). Без модулей приёмки остаётся голое имя."""
    if alr is not None:
        try:
            return alr.qa.tool_path(name)
        except Exception:
            pass
    return name


def probe(path: pathlib.Path) -> dict:
    # utf-8 явно: ffprobe пишет имена и теги в UTF-8, а кодировка консоли Windows (cp1251) на букве «И» падает.
    out = subprocess.run(
        [_tool("ffprobe"), "-v", "error", "-print_format", "json",
         "-show_format", "-show_streams", str(path)],
        capture_output=True, encoding="utf-8", errors="replace").stdout
    return json.loads(out or "{}")


def contact_sheet(src: pathlib.Path, dst: pathlib.Path, tiles: int,
                  duration: float, cols: int = 5) -> pathlib.Path:
    """Сетка кадров: весь ролик одной картинкой.

    Равные промежутки, а не сцены: в формате без склеек детектор сцен не находит
    ничего, и «по сценам» лист получился бы из одного кадра.
    """
    rows = max(1, -(-tiles // cols))
    step = max(duration / tiles, 0.04)
    out = dst / "contact.jpg"
    subprocess.run(
        [_tool("ffmpeg"), "-v", "error", "-y", "-i", str(src),
         "-vf", f"fps=1/{step:.4f},scale=300:-1,tile={cols}x{rows}:margin=6:padding=4:color=#dddddd",
         "-frames:v", "1", "-q:v", "3", str(out)],
        check=True, capture_output=True)
    return out


def audio_stats(src: pathlib.Path) -> dict:
    """Доля тишины: если её много, где-то потерялась дорожка или остался пустой хвост.

    Громкость здесь больше не меряется: её даёт audio_loudness_report.py по профилю,
    один измеритель на весь навык вместо второго, со своим числом.
    """
    sil = subprocess.run(
        [_tool("ffmpeg"), "-v", "info", "-i", str(src), "-af",
         "silencedetect=noise=-45dB:d=0.35", "-f", "null", "-"],
        capture_output=True, encoding="utf-8", errors="replace").stderr
    quiet = [float(x) for x in re.findall(r"silence_duration: ([\d.]+)", sil)]
    return {"silence_total": round(sum(quiet), 2), "silence_chunks": len(quiet)}


def first_messages(report: dict, limit: int = 2) -> list:
    """Первые поводы из отчёта приёмки: сначала ошибки, потом то, что решает человек."""
    items = list(report.get("errors", [])) + list(report.get("review", []))
    return [str(item.get("message", ""))[:200] for item in items[:limit]]


def gate_render(src: pathlib.Path, args) -> tuple:
    """validate_render: (статус, декодирование, пояснения). Никогда не бросает: сбой шага не должен рвать разбор."""
    if vr is None:
        return NOT_RUN, "пропущено", [f"модули приёмки не загрузились ({QA_IMPORT_ERROR})"], None
    try:
        profile = str(pathlib.Path(args.profiles_dir) / "render-profiles.json") if args.render_profile else None
        report = vr.check(src, decode=not args.no_decode, profile=profile,
                          profile_name=args.render_profile, strict=bool(args.render_profile))
    except Exception as exc:              # неверное имя профиля, нет ffmpeg, битый профиль
        return NOT_RUN, "пропущено", [f"{type(exc).__name__}: {exc}"], None
    decode = report["checks"].get("decode")
    if decode is True:
        shown = "ok"
    elif decode is False:
        shown = "ошибка"
    elif any(item["code"] == "decode_warnings" for item in report["review"]):
        shown = "предупреждения"
    else:
        shown = "пропущено"
    return report["verdict"], shown, first_messages(report), (report.get("media") or {}).get("audio_stream_count")


def gate_sound(src: pathlib.Path, args, has_audio: bool) -> tuple:
    """audio_loudness_report по профилю: (статус, пояснения, отчёт). Никогда не бросает."""
    if not has_audio:
        return "нет звука", [], None
    if alr is None:
        return NOT_RUN, [f"модули приёмки не загрузились ({QA_IMPORT_ERROR})"], None
    try:
        profile = str(pathlib.Path(args.profiles_dir) / "loudness-profiles.json")
        report = alr.check(src, profile=profile, profile_name=args.loudness_profile)
    except Exception as exc:              # неверное имя профиля, нет ffmpeg, битый профиль
        return NOT_RUN, [f"{type(exc).__name__}: {exc}"], None
    return report["verdict"], first_messages(report), report


def overall(render: str, sound: str) -> str:
    """FAIL, если упал хоть один выполненный шаг; НЕ ВЫПОЛНЕНА, если не сработал ни один; иначе по худшему."""
    ran = [s for s in (render, sound) if s in ("pass", "needs_review", "fail")]
    if "fail" in ran:
        return "FAIL"
    if not ran:
        return "НЕ ВЫПОЛНЕНА"
    if render in ("needs_review", NOT_RUN) or sound in ("needs_review", NOT_RUN):
        return "NEEDS_REVIEW"
    return "PASS"      # «нет звука» не портит вердикт: немой ролик и так помечен отдельной строкой


def extract_audio(src: pathlib.Path, dst: pathlib.Path) -> pathlib.Path:
    """Отдельная звуковая дорожка — чтобы её можно было прослушать целиком."""
    out = dst / "audio.mp3"
    subprocess.run([_tool("ffmpeg"), "-v", "error", "-y", "-i", str(src),
                    "-vn", "-b:a", "160k", str(out)], check=True, capture_output=True)
    return out


LISTEN_PROMPT = """Это звуковая дорожка вертикального ролика для ленты. Послушай её и
ответь коротко, по-русски, без вступлений и без похвал.

1. Разборчива ли речь — не глотаются ли окончания, нет ли каши.
2. Не забивает ли музыка голос; не выпирают ли звуковые эффекты.
3. Есть ли провалы: места, где ничего не звучит дольше секунды.
4. Ровная ли громкость или отдельные куски заметно тише либо громче.
5. Звучит ли диктор естественно или слышна машинная интонация — в каких словах.
6. Что бы ты исправил в первую очередь. ОДИН пункт.

Если чего-то не слышно — так и пиши, не додумывай."""


def listen(path: pathlib.Path) -> str:
    """Отдать дорожку модели, которая слышит звук.

    Замеры показывают уровни, но не слышимость: дорожка бывает в норме по числам и
    при этом с кашей в речи, машинной интонацией или музыкой поверх голоса. Числа и
    слух отвечают на разные вопросы, поэтому нужны оба.
    """
    import base64
    import json as _json
    import urllib.request

    env = pathlib.Path.home() / ".claude" / ".credentials.master.env"
    key = ""
    for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("GOOGLE_API_KEY="):
            key = line.split("=", 1)[1].strip()
    if not key:
        return "нет ключа для прослушивания"

    body = {"contents": [{"parts": [
        {"inlineData": {"mimeType": "audio/mpeg",
                        "data": base64.b64encode(path.read_bytes()).decode()}},
        {"text": LISTEN_PROMPT}]}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 2000}}
    req = urllib.request.Request(
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-3-flash-preview:generateContent?key={key}",
        data=_json.dumps(body).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            d = _json.loads(r.read())
    except Exception as e:            # сеть или квота — приёмка не должна падать из-за этого
        return f"прослушать не вышло: {e}"
    return "".join(p.get("text", "")
                   for c in d.get("candidates", [])
                   for p in c.get("content", {}).get("parts", [])).strip()


def main() -> int:
    # Вывод всегда UTF-8: под cp1251 стрелка «←» и «й» в именах роняют print, а родителю нужен чистый UTF-8.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--tiles", type=int, default=20, help="сколько кадров на лист")
    ap.add_argument("--listen", action="store_true",
                    help="прослушать дорожку, а не только измерить её")
    ap.add_argument("--loudness-profile", default="reel-house", metavar="NAME",
                    help="профиль громкости из loudness-profiles.json (по умолчанию reel-house)")
    ap.add_argument("--render-profile", default=None, metavar="NAME",
                    help="профиль рендера из render-profiles.json; с ним проверка строгая")
    ap.add_argument("--profiles-dir", default=str(QA_DIR.parents[1] / "templates" / "delivery_qa"), metavar="PATH",
                    help="где лежат наборы профилей (по умолчанию video-editor/templates/delivery_qa)")
    ap.add_argument("--no-decode", action="store_true",
                    help="не декодировать файл целиком (по умолчанию декодируется: минутный ролик ~1 с)")
    a = ap.parse_args()

    src = pathlib.Path(a.video)
    if not src.exists():
        raise SystemExit(f"нет файла: {src}")
    dst = pathlib.Path(a.out)
    dst.mkdir(parents=True, exist_ok=True)

    info = probe(src)
    fmt = info.get("format", {})
    dur = float(fmt.get("duration", 0) or 0)
    vs = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))

    # Возраст файла в выводе не для красоты: если рендер упал, на диске остаётся
    # прошлая сборка, приёмка проверяет её и рапортует об успехе. Свежесть — первое,
    # что надо увидеть.
    import time
    age_min = (time.time() - src.stat().st_mtime) / 60
    stamp = (f"собран {age_min:.0f} мин назад" if age_min >= 1
             else f"собран {age_min * 60:.0f} с назад")
    print(f"  {src.name}: {vs.get('width')}×{vs.get('height')}, {dur:.1f} с, "
          f"{int(float(fmt.get('size', 0)) / 1024)} КБ, {stamp}")
    if age_min > 10:
        print("  ← файл не свежий: возможно, последняя сборка не дошла до записи")
    if not has_audio:
        print("  ЗВУКОВОЙ ДОРОЖКИ НЕТ — ролик немой")

    # Вердикт файла идёт ДО контактного листа: роли фабрики читают первые строки, а всё остальное — глазами.
    render, decode, render_lines, gate_audio = gate_render(src, a)
    if gate_audio and not has_audio:
        has_audio = True
        print("  (ffprobe самого review_cut звука не показал, а гейт рендера нашёл дорожку: громкость проверяется)")
    sound, sound_lines, sound_report = gate_sound(src, a, has_audio)
    print(f"  приёмка файла: {overall(render, sound)} — рендер {render}, "
          f"декодирование {decode}, звук {sound}")
    for label, status, lines in (("рендер", render, render_lines), ("звук", sound, sound_lines)):
        if status not in ("pass", "нет звука"):
            for line in lines[:2]:
                print(f"    {label}: {line}")

    try:
        sheet = contact_sheet(src, dst, a.tiles, dur)
        print(f"  контактный лист: {sheet}   ← посмотреть глазами")
    except (subprocess.CalledProcessError, OSError) as exc:   # битый файл: вердикт выше уже FAIL, разбор не рвём
        print(f"  контактный лист: не собран ({type(exc).__name__}: ffmpeg не прочитал файл)")

    if has_audio:
        try:
            snd = extract_audio(src, dst)
        except (subprocess.CalledProcessError, OSError):
            snd = None
            print("  звук: дорожку выделить не удалось   ← файл не читается как медиа")
        st = audio_stats(src)
        measured = (sound_report or {}).get("measured") or {}
        loud, peak = measured.get("integrated_lufs"), measured.get("true_peak_dbtp")
        if snd is not None:
            print(f"  звук: {snd}   ← прослушать")
        if loud is not None and peak is not None:
            print(f"    громкость {loud:.1f} LUFS, пик {peak:.1f} dBTP, "
                  f"профиль {a.loudness_profile}: {sound_report['verdict']}")
        else:
            print(f"    громкость не измерена, профиль {a.loudness_profile}: {sound}")
        print(f"    тишина: {st.get('silence_total', 0)} с "
              f"в {st.get('silence_chunks', 0)} местах из {dur:.1f} с")
        # Не вердикт, а поводы посмотреть внимательнее.
        if loud is not None and loud < -18:
            print("    ← тише нормы: в ленте прозвучит глухо рядом с соседними роликами")
        if peak is not None and peak > -0.5:
            print("    ← пики у самого верха: возможен хрип на телефонном динамике")
        if st.get("silence_total", 0) > dur * 0.25:
            print("    ← четверть ролика тишина: проверь, не потерялась ли дорожка")

        if a.listen and snd is not None:
            print("\n  на слух:")
            heard = listen(snd)
            (dst / "listen.md").write_text(heard, encoding="utf-8")
            for ln in heard.splitlines():
                print("    " + ln)

    print("\n  дальше: открыть контактный лист и прослушать дорожку — "
          "сборка без ошибок не значит, что получилось")
    return 0


if __name__ == "__main__":
    sys.exit(main())
