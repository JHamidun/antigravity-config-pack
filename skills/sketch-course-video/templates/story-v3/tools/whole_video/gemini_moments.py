"""Step 2 of the whole-video route: Gemini WATCHES every chunk and proposes story moments (times = RECORDING clock).

    python tools/whole_video/gemini_moments.py <job>/whole_video.json [--models pro,flash] [c00 c01 ...]

Needs: <job>/gemini/chunks/cNN.mp4 (make_chunks.py), GOOGLE_API_KEY (GEMINI_API_KEY is popped: it conflicts in the SDK), `pip install google-genai`.
Every chunk is uploaded once (File API; a cache in gemini/uploads.json), each model answers independently, thinking HIGH, media_resolution HIGH.
The prompt carries the chunk's slice of the transcript and the slide list, and asks for 3-8 moments per chunk with hook_quote / payoff_quote VERBATIM,
a type, a 1-10 score, what is on screen, sketch ideas and risks. Raw answers: gemini/raw/<model>_<chunk>.json (skip-if-done, safe to re-run).
~1 min and ~220k input tokens per chunk and model (2 h of video = 8 chunks x 2 models ≈ 16 calls, a few minutes with 4 threads).
Model times drift by tens of seconds even with the burned-in clock: next step anchors every moment to the words by its QUOTES.
Distribution of kinds is part of the brief: number / myth / metaphor / steps / personal story / tool / call to action, so the series does not repeat.
"""
import json
import math
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv(Path.home() / '.claude' / '.credentials.master.env')
except ImportError:
    pass
os.environ.pop('GEMINI_API_KEY', None)
from google import genai  # noqa: E402
from google.genai import types  # noqa: E402

sys.stdout.reconfigure(encoding='utf-8')  # type: ignore[attr-defined]

CFG_PATH = Path(sys.argv[1]).resolve()
CFG = json.loads(CFG_PATH.read_text(encoding='utf-8'))
JOB = CFG_PATH.parent
G = JOB / 'gemini'
OFFSET = float(CFG.get('offset_s', 0))
DUR = float(CFG['duration_s'])
NCH = max(1, math.ceil(DUR / float(CFG.get('chunk_s', 800))))
STEP = math.ceil(DUR / NCH)
os.environ['TEMP'] = os.environ['TMP'] = str(JOB / 'work/_tmp')
(JOB / 'work/_tmp').mkdir(parents=True, exist_ok=True)
client = genai.Client(api_key=os.environ['GOOGLE_API_KEY'])
MODELS = CFG.get('models') or {'pro': 'gemini-3.1-pro-preview', 'flash': 'gemini-3.8-flash'}

PROMPT = """Ты — редактор коротких вертикальных видео (сторис 9:16, до 59 секунд). Перед тобой фрагмент записи <<EVENT>>.
<<PEOPLE>> Фрагмент <<IDX>> из <<N>>, время записи от <<START>> до <<END>>.

ВРЕМЯ: сверху кадра чёрная полоса с таймкодом «REC HH:MM:SS.mmm» — точное время записи. Все таймкоды в ответе давай по этой полосе (формат HH:MM:SS), а не от начала фрагмента. Полоса служебная.

Расшифровка этого фрагмента (время тоже по REC; S0 — ведущий, остальные метки — участники или голоса из роликов):
<<TRANSCRIPT>>

Слайды презентации (номер. заголовок): <<DECK>>
Слайды-ролики, где играет ЧУЖОЕ видео: <<VIDEO_SLIDES>> — такие моменты НЕ брать.

ЗАДАЧА. Посмотри и послушай фрагмент ЦЕЛИКОМ и найди моменты, из которых выйдет сильная сторис. Сторис = <<MIN>>–<<MAX>> секунд речи ведущего (одним связным куском либо двумя-тремя склеенными по границам предложений); на экране слайд, кружок с лицом, субтитры, нарисованные карандашом скетчи. Смотреть её будет <<AUDIENCE>>: досмотрит и захочет сохранить или переслать.

Что делает момент сильным (оценивай честно, 1–10):
- крючок в первые 3 секунды: цифра, неожиданный факт, спорная формулировка, метафора, вопрос, обещание;
- понятен без контекста вебинара: не требует знать предыдущие слайды и термины;
- есть развязка: мысль закончена, ведущий договаривает до конца;
- есть что показать: слайд с цифрой, схемой или иллюстрацией, на которую можно сделать наезд и подсветить шаги; либо идею легко нарисовать скетчем;
- энергия: живая подача, юмор, личная история, жест, реакция зала;
- практическая польза: правило, чек-лист из 3–5 шагов, промпт, предупреждение о граблях.
Ищи РАЗНЫЕ виды: цифра или факт, миф-разоблачение, метафора или образ, шаги или чек-лист, личная история или живая реплика, призыв и «как попасть дальше». Серия не должна повторяться.

<<EXTRA_RULES>>

Верни ТОЛЬКО JSON такого вида:
{
 "moments": [
  {"t_in": "HH:MM:SS", "t_out": "HH:MM:SS",
   "title": "заголовок-крючок до 40 знаков, как для сторис",
   "type": "число | миф | метафора | шаги | история | инструмент | призыв | другое",
   "hook_quote": "точная первая фраза момента, дословно как сказано",
   "payoff_quote": "точная последняя фраза, дословно",
   "slides": "номера и заголовки слайдов на экране",
   "what_on_screen": "что видно: слайд, цифры, схема; куда лучше сделать наезд",
   "sketch_ideas": ["1–2 идеи рисунков карандашом, которые можно показать вместо экрана"],
   "why_cool": "1–2 предложения: почему зацепит",
   "energy": 1-5,
   "score": 1-10,
   "standalone": true,
   "risks": "что нельзя показывать (имена, чужое видео, данные клиентов); иначе пустая строка"}
 ],
 "also_noted": [{"t": "HH:MM:SS", "note": "живой момент, реплика или реакция, не тянущие на сторис, но полезные для тизера"}]
}
Давай от 3 до 8 моментов на фрагмент: только действительно годные; пустой фрагмент — пустой список. Длина момента <<MIN>>–<<MAX>> секунд, границы на концах предложений. Не выдумывай: цитаты — только то, что реально прозвучало."""


def hms(t):
    t = int(round(t))
    return f'{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}'


def load_transcript():
    rows = []
    f = JOB / CFG['transcript_txt']
    for ln in f.read_text(encoding='utf-8').splitlines():
        m = re.match(r'^\[(\d+):(\d\d):(\d\d)\]\s+(S\d+):\s*(.*)$', ln)
        if m:
            rows.append((int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]), m[4], m[5]))
    return rows


def deck_block():
    if not CFG.get('deck_json'):
        return '(нет списка)'
    d = json.loads((JOB / CFG['deck_json']).read_text(encoding='utf-8'))
    return '; '.join(f"{i}. {s['title']}" for i, s in enumerate(d['slides'], 1))


ROWS = load_transcript()
DECKTXT = deck_block()


def chunk_bounds(i):
    return i * STEP + OFFSET, min(DUR, (i + 1) * STEP) + OFFSET


def prompt_for(i):
    a, b = chunk_bounds(i)
    tr = '\n'.join(f'[{hms(t)}] {sp}: {tx}' for t, sp, tx in ROWS if a - 3 <= t <= b + 3)
    rep = {'<<EVENT>>': CFG['event'], '<<PEOPLE>>': CFG.get('people', ''), '<<IDX>>': str(i + 1), '<<N>>': str(NCH), '<<START>>': hms(a), '<<END>>': hms(b),
           '<<TRANSCRIPT>>': tr, '<<DECK>>': DECKTXT, '<<VIDEO_SLIDES>>': ', '.join(map(str, CFG.get('video_slides', []))) or 'нет',
           '<<MIN>>': str(CFG.get('story_min_s', 20)), '<<MAX>>': str(CFG.get('story_max_s', 60)), '<<AUDIENCE>>': CFG.get('audience', 'посторонний человек из ленты'),
           '<<EXTRA_RULES>>': CFG.get('extra_rules', '')}
    p = PROMPT
    for k, v in rep.items():
        p = p.replace(k, v)
    return p


UP = G / 'uploads.json'


def upload(i):
    path = G / 'chunks' / f'c{i:02d}.mp4'
    cache = json.loads(UP.read_text(encoding='utf-8')) if UP.exists() else {}
    if cache.get(path.name, {}).get('size') == path.stat().st_size:
        try:
            f = client.files.get(name=cache[path.name]['name'])
            if 'ACTIVE' in str(f.state):
                return f
        except Exception:
            pass
    f = client.files.upload(file=str(path), config={'mime_type': 'video/mp4', 'display_name': path.name})
    for _ in range(180):
        f = client.files.get(name=f.name)
        if 'ACTIVE' in str(f.state):
            break
        if 'FAILED' in str(f.state):
            raise RuntimeError(f'file processing failed: {f}')
        time.sleep(5)
    else:
        raise TimeoutError('file never became ACTIVE')
    cache = json.loads(UP.read_text(encoding='utf-8')) if UP.exists() else {}
    cache[path.name] = {'name': f.name, 'uri': f.uri, 'size': path.stat().st_size}
    UP.write_text(json.dumps(cache, indent=1), encoding='utf-8')
    return f


def parse_json(txt):
    txt = txt.strip()
    if txt.startswith('```'):
        txt = txt.split('\n', 1)[1].rsplit('```', 1)[0]
    return json.loads(txt)


def run(job):
    mk, i = job
    raw = G / 'raw' / f'{mk}_c{i:02d}.json'
    if raw.exists():
        try:
            json.loads(raw.read_text(encoding='utf-8'))['result']
            print(mk, i, 'skip (done)', flush=True)
            return
        except Exception:
            pass
    f = upload(i)
    prompt = prompt_for(i)
    last, txt = None, ''
    for attempt in range(4):
        try:
            t0 = time.time()
            resp = client.models.generate_content(
                model=MODELS[mk],
                contents=[types.Part.from_uri(file_uri=f.uri, mime_type='video/mp4'), prompt],       # type: ignore[arg-type]
                config=types.GenerateContentConfig(
                    response_mime_type='application/json', temperature=0.3, max_output_tokens=32768,
                    media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH,
                    thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.HIGH)))
            txt = resp.text or ''
            data = parse_json(txt)
            usage = resp.usage_metadata.model_dump() if resp.usage_metadata else None
            raw.write_text(json.dumps({'model': MODELS[mk], 'chunk': i, 'rec': chunk_bounds(i), 'elapsed': round(time.time() - t0, 1), 'usage': usage, 'result': data},
                                      ensure_ascii=False, indent=1), encoding='utf-8')
            print(mk, i, 'OK moments', len(data.get('moments', [])), 't', round(time.time() - t0), flush=True)
            return
        except Exception as ex:
            last = ex
            print(mk, i, 'attempt', attempt, 'failed:', repr(ex)[:300], flush=True)
            (G / 'raw' / f'{mk}_c{i:02d}.err.txt').write_text(repr(ex) + '\n\n' + txt, encoding='utf-8')
            time.sleep(30 * (attempt + 1))
    print(mk, i, 'GAVE UP', repr(last)[:300], flush=True)


if __name__ == '__main__':
    args = sys.argv[2:]
    mks = list(MODELS)
    if '--models' in args:
        k = args.index('--models')
        mks = args[k + 1].split(',')
        del args[k:k + 2]
    sel = [int(a[1:]) for a in args] if args else list(range(NCH))
    (G / 'raw').mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as ex:
        list(ex.map(run, [(m, i) for i in sel for m in mks]))
    print('ALL DONE', flush=True)
