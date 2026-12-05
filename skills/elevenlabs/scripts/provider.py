"""Guarded ElevenLabs helper: read-only preflight, one authorized speech synthesis, one authorized music request.

  preflight  GET /v1/models and /v1/voices/<id>; writes a receipt; spends nothing.
  tts        one POST .../with-timestamps (needs --paid-generation-authorized); saves native.mp3 + alignment.json.
  music      one POST /v1/music (needs --paid-generation-authorized); saves music.mp3.

No default voice, model or music model. The key is read from the process environment (ELEVENLABS_API_KEY);
only if --env-file is given is that ONE variable read from that dotenv-style file. It never enters a
receipt, an error message or a log. Output folders are single-use and the attempt state is written BEFORE
the request, so a timeout or a connection error is an unknown outcome to reconcile in the account history,
never something to retry automatically. Every check that can fail runs before a folder is created.
Redirects are refused, so the key header can only ever reach api.elevenlabs.io.
Origin: Codex pack (13.10.2026), reviewed and adapted for this machine (see references/provider-contract.md).
"""
import argparse
import base64
import datetime
import hashlib
import http.client
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = 'https://api.elevenlabs.io'
KEY_NAME = 'ELEVENLABS_API_KEY'
USER_AGENT = 'elevenlabs-skill-helper/1.0'
TIMEOUT = 120                 # seconds; a paid request that times out has an UNKNOWN outcome (see request())
OWNER_CONFIRMED = 'owner_confirmed'
MUSIC_KEYS = {'prompt', 'composition_plan', 'music_length_ms', 'model_id', 'seed', 'force_instrumental',
              'finetune_id', 'respect_sections_durations', 'store_for_inpainting', 'sign_with_c2pa', 'output_format'}
_ENV_FILE = None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The key travels in a header and urllib would forward it to wherever a redirect points: refuse instead."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def read_env_file_key(path):
    """ELEVENLABS_API_KEY from a dotenv-style file; every other line is ignored."""
    pattern = re.compile(r'^\s*(?:export\s+)?' + KEY_NAME + r'\s*=\s*(.*?)\s*$')
    with pathlib.Path(path).open('r', encoding='utf-8-sig') as handle:
        for line in handle:
            match = pattern.match(line.rstrip('\r\n'))
            if not match:
                continue
            value = match.group(1)
            if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
                return value[1:-1]
            return value.split(' #', 1)[0].rstrip()
    return None


def api_key():
    key = read_env_file_key(_ENV_FILE) if _ENV_FILE is not None else None
    key = key or os.environ.get(KEY_NAME)
    if not key:
        raise RuntimeError('Set ' + KEY_NAME + ' in the process environment or pass --env-file <dotenv file that '
                           'defines it>; never paste the key into prompts or receipts')
    return key


def excerpt(error, key, limit=300):
    """Short, key-free excerpt of an HTTP error body: enough to see which field was rejected."""
    try:
        body = error.read(2000).decode('utf-8', 'replace')
    except Exception:
        return 'no response body'
    return ' '.join(body.replace(key, '***').split())[:limit]


def request(method, path, payload=None):
    key = api_key()
    headers = {'xi-api-key': key, 'Accept': '*/*', 'User-Agent': USER_AGENT}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with _OPENER.open(req, timeout=TIMEOUT) as response:
            return response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        raise RuntimeError('Provider HTTP ' + str(error.code) + ': ' + excerpt(error, key)
                           + ' | do not automatically retry paid operations') from None
    except (OSError, http.client.HTTPException):
        raise RuntimeError('Provider connection outcome uncertain; reconcile before a new paid attempt') from None


def check_model(models, model_id, settings):
    model = next((m for m in models if m.get('model_id') == model_id), None)
    if model is None or model.get('can_do_text_to_speech') is not True:
        raise ValueError('Selected model unavailable or TTS capability not confirmed')
    for option, capability in [('style', 'can_use_style'), ('use_speaker_boost', 'can_use_speaker_boost')]:
        if option in settings and model.get(capability) is not True:
            raise ValueError('Requested ' + option + ' capability not confirmed for this model')
    return model


def pvc_compatibility(model, voice, model_id):
    """True only when the API itself says this model serves this professional voice; otherwise None (unknown, not 'no')."""
    fine = (voice.get('fine_tuning') or {}).get('state') or {}
    base = voice.get('high_quality_base_model_ids') or []
    if model.get('serves_pro_voices') is True and (fine.get(model_id) == 'fine_tuned' or model_id in base):
        return True
    return None


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def check_music_spec(body):
    """Raise before any paid call; returns the output_format to send as a QUERY parameter (or None)."""
    unknown = sorted(set(body) - MUSIC_KEYS)
    if unknown:
        raise ValueError('Unknown music field(s): ' + ', '.join(unknown) + ' (the length field is music_length_ms)')
    if bool(body.get('prompt')) == bool(body.get('composition_plan')):
        raise ValueError('Music prompt XOR composition_plan required')
    if not body.get('model_id'):
        raise ValueError('Explicit current supported music model_id required')
    if body.get('prompt'):
        length = body.get('music_length_ms')
        if isinstance(length, bool) or not isinstance(length, int) or not 3000 <= length <= 600000:
            raise ValueError('Prompt mode needs an explicit music_length_ms between 3000 and 600000')
        if 'seed' in body:
            raise ValueError('Music seed is not supported with prompt')
    else:
        if 'music_length_ms' in body:
            raise ValueError('music_length_ms belongs to prompt mode; a composition_plan carries its own durations')
        if 'force_instrumental' in body:
            raise ValueError('force_instrumental only applies to the prompt path')
    fmt = body.get('output_format')
    if fmt is not None and not (isinstance(fmt, str) and (fmt == 'auto' or fmt.startswith('mp3_'))):
        raise ValueError('This helper writes music.mp3; request output_format "auto" or mp3_*')
    return fmt


def start_attempt(root, **details):
    root.mkdir(parents=True, exist_ok=False)
    state = root / 'attempt.json'
    record = {'status': 'pending_unknown', 'automatic_retry_allowed': False, 'started_at_utc': now_utc(), **details}
    state.write_text(json.dumps(record, indent=2), 'utf-8')
    return state, record


def finish_attempt(state, record, **details):
    state.write_text(json.dumps({**record, **details, 'finished_at_utc': now_utc()}, indent=2), 'utf-8')


def preflight(args):
    settings = json.loads(args.settings.read_text('utf-8')) if args.settings else {}
    if not args.output_format.startswith('mp3_'):
        raise ValueError('This helper writes native.mp3; use an mp3_* output format')
    models = json.loads(request('GET', '/v1/models')[0])
    model = check_model(models, args.model_id, settings)
    voice = json.loads(request('GET', '/v1/voices/' + urllib.parse.quote(args.voice_id, safe=''))[0])
    observed = pvc_compatibility(model, voice, args.model_id)
    if observed is None and args.confirm_pvc_compatible:
        observed = OWNER_CONFIRMED
    capabilities = {k: model.get(k) for k in ['can_do_text_to_speech', 'can_use_style', 'can_use_speaker_boost',
                                              'serves_pro_voices', 'requires_alpha_access', 'maximum_text_length_per_request']}
    report = {'voice_id': args.voice_id, 'model_id': args.model_id, 'voice_settings': settings,
              'capabilities': capabilities, 'pvc_compatibility_observed': observed,
              'voice_category': voice.get('category'), 'language_code': args.language_code,
              'output_format': args.output_format, 'checked_at_utc': now_utc(), 'tts_generated': False}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(report, handle, indent=2)
    print('Read-only preflight saved; no synthesis performed.')
    if observed is None and voice.get('category') == 'professional':
        print('Note: the API does not confirm this professional voice for this model; tts will refuse unless '
              'you re-run preflight with --confirm-pvc-compatible (an owner decision, recorded in the receipt).')


def require_authorization(args):
    if not args.paid_generation_authorized:
        raise RuntimeError('Paid generation requires explicit user authorization; prepare script/spec first')


def tts(args):
    require_authorization(args)
    try:
        cfg = json.loads(args.preflight.read_text('utf-8'))
        voice_id, model_id = cfg['voice_id'], cfg['model_id']
    except (ValueError, KeyError, TypeError):
        raise ValueError('Invalid preflight receipt') from None
    text = args.text.read_text('utf-8')
    cap = cfg.get('capabilities', {})
    if cap.get('can_do_text_to_speech') is not True:
        raise ValueError('Unconfirmed preflight')
    if cfg.get('voice_category') == 'professional' and cfg.get('pvc_compatibility_observed') not in (True, OWNER_CONFIRMED):
        raise ValueError('Professional voice/model compatibility unconfirmed; resolve before any paid attempt '
                         '(preflight --confirm-pvc-compatible records an owner decision)')
    if not text.strip():
        raise ValueError('Empty text')
    maxlen = cap.get('maximum_text_length_per_request')
    if maxlen is not None and len(text) > maxlen:
        raise ValueError('Text exceeds model request length; author phrase chunks first')
    if args.seed is not None and not 0 <= args.seed <= 4294967295:
        raise ValueError('seed must be 0..4294967295')
    output_format = cfg.get('output_format', 'mp3_44100_192')
    if not output_format.startswith('mp3_'):
        raise ValueError('This helper writes native.mp3; the receipt asks for ' + output_format)
    body = {'text': text, 'model_id': model_id, 'voice_settings': cfg.get('voice_settings', {}),
            'language_code': cfg.get('language_code', 'ru')}
    if args.seed is not None:
        body['seed'] = args.seed
    state, record = start_attempt(args.output_root, action='tts', voice_id=voice_id, model_id=model_id, seed=args.seed,
                                  text_sha256=hashlib.sha256(text.encode('utf-8')).hexdigest(), text_chars=len(text))
    raw, _ = request('POST', '/v1/text-to-speech/' + urllib.parse.quote(voice_id, safe='') + '/with-timestamps?output_format='
                     + urllib.parse.quote(output_format), body)
    try:
        result = json.loads(raw)
        audio = base64.b64decode(result['audio_base64'], validate=True)
    except (ValueError, KeyError, TypeError):
        (args.output_root / 'response.raw').write_bytes(raw)
        finish_attempt(state, record, status='response_unparsed')
        raise RuntimeError('Paid response could not be parsed; raw body saved as response.raw; read it before any retry') from None
    (args.output_root / 'native.mp3').write_bytes(audio)
    alignment = {k: result[k] for k in ['alignment', 'normalized_alignment'] if k in result}
    (args.output_root / 'alignment.json').write_text(json.dumps(alignment, ensure_ascii=False), 'utf-8')
    finish_attempt(state, record, status='completed', audio_sha256=hashlib.sha256(audio).hexdigest(),
                   audio_bytes=len(audio), alignment_keys=sorted(alignment))
    print('One authorized synthesis saved; inspect, decode and listen before delivery.')


def music(args):
    require_authorization(args)
    body = json.loads(args.spec.read_text('utf-8'))
    fmt = check_music_spec(body)
    query = '?output_format=' + urllib.parse.quote(fmt) if fmt else ''
    payload = {k: v for k, v in body.items() if k != 'output_format'}
    state, record = start_attempt(args.output_root, action='music', model_id=body['model_id'],
                                  mode='prompt' if body.get('prompt') else 'composition_plan', output_format=fmt or 'api default')
    audio, _ = request('POST', '/v1/music' + query, payload)
    if not audio:
        finish_attempt(state, record, status='response_unparsed')
        raise RuntimeError('Paid response was empty; read the account history before any retry')
    (args.output_root / 'music.mp3').write_bytes(audio)
    finish_attempt(state, record, status='completed', audio_sha256=hashlib.sha256(audio).hexdigest(), audio_bytes=len(audio))
    print('One authorized synthesis saved; inspect, decode and listen before delivery.')


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--env-file', type=pathlib.Path,
                        help='dotenv-style file; ONLY ' + KEY_NAME + ' is read from it (otherwise the process environment is used)')
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='action', required=True)
    a = sub.add_parser('preflight', parents=[common], help='read-only: check model and voice, write a receipt')
    a.add_argument('--voice-id', required=True)
    a.add_argument('--model-id', required=True)
    a.add_argument('--settings', type=pathlib.Path, help='JSON file with voice_settings (style/speaker boost are capability-checked)')
    a.add_argument('--language-code', default='ru')
    a.add_argument('--output-format', default='mp3_44100_192', help='must be mp3_*; the helper writes native.mp3')
    a.add_argument('--confirm-pvc-compatible', action='store_true',
                   help='owner decision: use this professional voice on this model although the API does not confirm it')
    a.add_argument('--output', required=True, type=pathlib.Path)
    a = sub.add_parser('tts', parents=[common], help='ONE paid synthesis with timestamps, from a preflight receipt')
    a.add_argument('--preflight', required=True, type=pathlib.Path)
    a.add_argument('--text', required=True, type=pathlib.Path, help='the SPOKEN text file (alignment_audio.py prepare writes spoken.txt)')
    a.add_argument('--output-root', required=True, type=pathlib.Path, help='new folder; refused if it exists')
    a.add_argument('--seed', type=int, help='optional; best effort repeatability, no default')
    a.add_argument('--paid-generation-authorized', action='store_true')
    a = sub.add_parser('music', parents=[common], help='ONE paid music request from a JSON spec')
    a.add_argument('--spec', required=True, type=pathlib.Path)
    a.add_argument('--output-root', required=True, type=pathlib.Path, help='new folder; refused if it exists')
    a.add_argument('--paid-generation-authorized', action='store_true')
    return parser


def main(argv=None):
    global _ENV_FILE
    for stream in (sys.stdout, sys.stderr):          # paths with Cyrillic must not crash a cp1251 console or pipe
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    _ENV_FILE = args.env_file
    try:
        {'preflight': preflight, 'tts': tts, 'music': music}[args.action](args)
    except (ValueError, RuntimeError, OSError) as exc:
        print('error: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
