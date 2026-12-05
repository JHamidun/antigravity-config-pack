"""Independent word timing + text oracle for a story's captions: CTC forced alignment of words.json against voice.wav.

    python tools/ctc_align.py <clip id> [--wav path] [--top 25]

Model: wav2vec2-large-xlsr-53-russian (jonatasgrosman; Cyrillic letters, from the Hugging Face cache or downloaded once), run on CUDA when available.
No torchaudio (it is broken on this machine): own Viterbi. For every caption word it prints where the ACOUSTICS puts it versus where the caption has it:
    d_start = caption start - ctc start   (median ~0, |d| > 0.25 s = a caption that is early/late or a word that is not said)
The score of a word that is not in the audio is far below the others: ask for `--top` rows sorted by |d_start| and read the low-likelihood ones by ear.
Why it exists: Deepgram-vs-Deepgram checks are circular (the same engine, the same filler handling): on 02.10 «Есть» 0.45 s early and a «то есть» that is
not audible (silence + a voiceless hiss) passed them; the CTC aligner and a Whisper large-v3 pass (words_from_voice.py --whisper) caught both.
Digits and Latin letters are skipped (no letters in the model's vocabulary): write numbers as words in words_fix.json only if you want them aligned.
Output: work/ctc/<id>_words.json = [{w, cap_s, cap_e, ctc_s, ctc_e, d_start}] and the printed table.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import torch
from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor

sys.stdout.reconfigure(encoding='utf-8')  # type: ignore[attr-defined]
PROJ = Path(__file__).resolve().parents[1]
JOB = PROJ.parent
SR = 16000
NAME = 'jonatasgrosman/wav2vec2-large-xlsr-53-russian'


def norm_word(w):
    core = re.sub(r'[,.?!—«»:;()"…]', '', w.replace('⁠', ''))
    return core.lower().replace('ё', 'е').replace('-', ' ')


def load_audio(path):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'], capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def viterbi_ctc(logp, tokens, blank=0):
    """logp (T, V) log-probs; tokens = target ids; returns [(first_frame, last_frame)] per target token and the final score."""
    T, S = logp.shape[0], 2 * len(tokens) + 1
    ext = [blank] * S
    for i, t in enumerate(tokens):
        ext[2 * i + 1] = t
    NEG = -1e30
    dp = np.full((T, S), NEG, dtype=np.float64)
    bp = np.zeros((T, S), dtype=np.int32)
    dp[0, 0] = logp[0, ext[0]]
    if S > 1:
        dp[0, 1] = logp[0, ext[1]]
    for t in range(1, T):
        prev = dp[t - 1]
        for s in range(S):
            best, arg = prev[s], s
            if s >= 1 and prev[s - 1] > best:
                best, arg = prev[s - 1], s - 1
            if s >= 2 and ext[s] != blank and ext[s] != ext[s - 2] and prev[s - 2] > best:
                best, arg = prev[s - 2], s - 2
            dp[t, s] = best + logp[t, ext[s]]
            bp[t, s] = arg
    s = S - 1 if dp[T - 1, S - 1] >= dp[T - 1, S - 2] else S - 2
    path = [0] * T
    for t in range(T - 1, -1, -1):
        path[t] = s
        s = bp[t, s]
    spans = {}
    for t, s in enumerate(path):
        if s % 2 == 1:
            i = s // 2
            a, b = spans.get(i, (t, t))
            spans[i] = (min(a, t), max(b, t))
    return [spans[i] for i in range(len(tokens))], float(dp[T - 1, max(S - 2, 0)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('clip')
    ap.add_argument('--wav')
    ap.add_argument('--top', type=int, default=25)
    a = ap.parse_args()
    cdir = PROJ / 'public/clips' / a.clip
    cap = json.loads((cdir / 'words.json').read_text(encoding='utf-8'))
    x = load_audio(a.wav or cdir / 'voice.wav')
    dev = 'cuda' if torch.cuda.is_available() else 'cpu'
    proc = Wav2Vec2Processor.from_pretrained(NAME)
    model = Wav2Vec2ForCTC.from_pretrained(NAME).to(dev).eval()          # type: ignore[arg-type]
    inp = proc(x, sampling_rate=SR, return_tensors='pt', padding=False)
    with torch.no_grad():
        logits = model(inp.input_values.to(dev)).logits[0].float()
    logp = torch.log_softmax(logits, -1).cpu().numpy()
    fps = logp.shape[0] / (len(x) / SR)
    vocab = proc.tokenizer.get_vocab()                                    # type: ignore[attr-defined]
    toks, owner = [], []
    for wi, c in enumerate(cap):
        for ch in norm_word(c['w']):
            if ch == ' ' or ch not in vocab:
                continue
            toks.append(vocab[ch])
            owner.append(wi)
    spans, _ = viterbi_ctc(logp, toks, blank=vocab[proc.tokenizer.pad_token])   # type: ignore[attr-defined]
    ws = {}
    for (s, e), wi in zip(spans, owner):
        a0, b0 = ws.get(wi, (s, e))
        ws[wi] = (min(a0, s), max(b0, e))
    rows = []
    for wi, c in enumerate(cap):
        if wi in ws:
            s, e = ws[wi]
            rows.append({'w': c['w'], 'cap_s': c['s'], 'cap_e': c['e'], 'ctc_s': round(s / fps, 3), 'ctc_e': round((e + 1) / fps, 3), 'd_start': round(c['s'] - s / fps, 3)})
    out = JOB / 'work/ctc'
    out.mkdir(parents=True, exist_ok=True)
    (out / f'{a.clip}_words.json').write_text(json.dumps(rows, ensure_ascii=False, indent=0), encoding='utf-8')
    d = np.array([r['d_start'] for r in rows])
    print(f'{len(rows)} words aligned; d_start (caption - ctc): median {np.median(d):+.3f}  mean {d.mean():+.3f}  min {d.min():+.3f}  max {d.max():+.3f}')
    print('|d|>0.10: %d   >0.15: %d   >0.25: %d' % ((abs(d) > 0.10).sum(), (abs(d) > 0.15).sum(), (abs(d) > 0.25).sum()))
    for r in sorted(rows, key=lambda r: -abs(r['d_start']))[:a.top]:
        print('  %-18s cap %6.2f-%6.2f  ctc %6.2f-%6.2f  d_start %+.3f' % (r['w'], r['cap_s'], r['cap_e'], r['ctc_s'], r['ctc_e'], r['d_start']))


if __name__ == '__main__':
    main()
