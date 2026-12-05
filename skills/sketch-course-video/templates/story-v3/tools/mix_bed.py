"""Mix a music bed under a finished story/demo video with the loudness stated in dB against the VOICE, not as a magic gain.
The video stream is copied (no re-render). Replaces add_music.py (kept for the record: its --gain was an absolute number on a
bed of unknown loudness, which is how a bed 15 dB under the voice passed every check and the owner heard nothing, 01.10).

    python mix_bed.py <in.mp4> <bed.wav|mp3> <out.mp4> [--gain -5] [--duck 5] [--start 0] [--fade-in 0.25] [--fade-out 2.0]
                      [--eq-cut 3] [--report-json PATH]

 --gain  bed level in the PAUSES (hook, gaps between phrases, under the end card), dB relative to the voice's speech level (RMS of speech frames)
 --duck  how far the bed sinks while the voice speaks, dB  ->  bed under speech = gain - duck (default -5 - 5 = -10 dB under the voice)
 --eq-cut dB of a wide dip at 1.6 kHz on the bed so it does not fight the words (0 = off)

Chain: voice envelope (10 ms RMS, speech = within 22 dB of the 95th percentile and above -50 dBFS; gaps shorter than 250 ms are bridged) ->
smoothed duck curve (attack 40 ms, release 400 ms, 60 ms lookahead) -> bed scaled by its OWN measured RMS so that the numbers above
hold -> sum with the voice -> loudnorm two-pass LINEAR to -16 LUFS / TP -1.5 (the story standard; a single-pass loudnorm goes dynamic and
pumps) -> AAC 192k. Prints and (optionally) writes a report with the ratios actually measured on the stems and the final LUFS/TP.
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

SR = 48000
LOW = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)


def decode(path, ch=2):
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-vn', '-ac', str(ch), '-ar', str(SR), '-f', 'f32le', '-'],
                         capture_output=True, check=True, stdin=subprocess.DEVNULL, creationflags=LOW).stdout
    x = np.frombuffer(raw, np.float32)
    return x.reshape(-1, ch)


def probe_duration(path):
    return float(subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(path)],
                                capture_output=True, text=True).stdout.strip())


def db(p):
    return 10 * np.log10(p + 1e-12)


def dilate(b, n):
    k = np.ones(2 * n + 1)
    return np.convolve(b.astype(float), k, 'same') > 0


def erode(b, n):
    return ~dilate(~b, n)


def duck_curve(voice, depth_db):
    """per-sample linear gain (0..1) for the bed from the voice track; also returns the speech mask per 10 ms frame."""
    hop = SR // 100
    mono = voice.mean(1)
    n = len(mono) // hop
    p = (mono[: n * hop].reshape(n, hop) ** 2).mean(1)
    lvl = db(p)
    p95 = np.percentile(lvl, 95)
    sp = (lvl > p95 - 22) & (lvl > -50 + 3)
    sp = erode(dilate(sp, 12), 12)          # bridge gaps up to ~250 ms between words
    sp = dilate(sp, 6)                      # 60 ms lookahead / tail
    tgt = np.where(sp, -depth_db, 0.0)
    att, rel = np.exp(-0.01 / 0.040), np.exp(-0.01 / 0.400)
    cur = np.empty(n)
    c = 0.0
    for i in range(n):
        a = att if tgt[i] < c else rel      # going down = attack, going up = release
        c = a * c + (1 - a) * tgt[i]
        cur[i] = c
    t = (np.arange(n) + 0.5) * 0.01
    full = np.interp(np.arange(len(mono)) / SR, t, cur)
    return (10 ** (full / 20)).astype(np.float32), sp, p


def loudnorm_json(wav_or_video, extra=''):
    r = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', str(wav_or_video), '-af',
                        f'loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json{extra}', '-f', 'null', '-'],
                       capture_output=True, text=True, encoding='utf-8', errors='replace', creationflags=LOW)
    m = re.search(r'\{[^{}]*"input_i"[^{}]*\}', r.stderr, re.S)
    if not m:
        raise SystemExit('loudnorm gave no stats: ' + r.stderr[-400:])
    return json.loads(m.group(0))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src'); ap.add_argument('bed'); ap.add_argument('out')
    ap.add_argument('--gain', type=float, default=-5.0)
    ap.add_argument('--duck', type=float, default=5.0)
    ap.add_argument('--start', type=float, default=0.0)
    ap.add_argument('--fade-in', type=float, default=0.25)
    ap.add_argument('--fade-out', type=float, default=2.0)
    ap.add_argument('--eq-cut', type=float, default=3.0)
    ap.add_argument('--report-json')
    a = ap.parse_args()

    dur = probe_duration(a.src)
    voice = decode(a.src)
    N = len(voice)
    bed = decode(a.bed)
    s0 = int(a.start * SR)
    if len(bed) - s0 < N:
        sys.exit(f'bed is shorter than the video ({(len(bed) - s0) / SR:.1f}s < {N / SR:.1f}s): build a longer one (make_bed_story.py)')
    bed = bed[s0: s0 + N].copy()

    if a.eq_cut:
        tmp = Path(tempfile.mkdtemp())
        raw = tmp / 'bed.f32'
        raw.write_bytes(bed.tobytes())
        r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'f32le', '-ar', str(SR), '-ac', '2', '-i', str(raw), '-af',
                            f'equalizer=f=1600:t=q:w=0.7:g=-{a.eq_cut}', '-f', 'f32le', '-'],
                           capture_output=True, check=True, creationflags=LOW)
        bed = np.frombuffer(r.stdout, np.float32).reshape(-1, 2)[:N].copy()

    gain, speech, vpow = duck_curve(voice, a.duck)
    gain = gain[:N]
    # speech level of the voice = power mean over speech frames (10 ms)
    Lv = db(vpow[speech].mean())
    Lb = db((bed ** 2).mean())
    pause_gain_db = Lv + a.gain - Lb           # bed RMS in pauses lands at Lv + a.gain
    bed *= 10 ** (pause_gain_db / 20)
    fi, fo = int(a.fade_in * SR), int(a.fade_out * SR)
    env = np.ones(N, np.float32)
    env[:fi] = np.sin(np.linspace(0, np.pi / 2, fi, dtype=np.float32))
    env[-fo:] *= np.cos(np.linspace(0, np.pi / 2, fo, dtype=np.float32))
    bed_g = bed * (gain * env)[:, None]
    mix = voice + bed_g

    # what is actually in the mix, measured on the stems (before the final loudnorm, which is a single linear gain)
    hop = SR // 100
    n = len(speech)
    bp = (bed_g.mean(1)[: n * hop].reshape(n, hop) ** 2).mean(1)
    bp_full = ((bed * env[:, None]).mean(1)[: n * hop].reshape(n, hop) ** 2).mean(1)
    under = db(bp[speech].mean()) - Lv
    in_pause = db(bp_full[~speech & (np.arange(n) * 0.01 > a.fade_in + 0.2) & (np.arange(n) * 0.01 < dur - a.fade_out)].mean()) - Lv \
        if (~speech).sum() > 20 else float('nan')

    tmpd = Path(tempfile.mkdtemp())
    wav = tmpd / 'mix.wav'
    pcm = mix.astype('<f4')
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'f32le', '-ar', str(SR), '-ac', '2', '-i', '-', str(wav)],
                   input=pcm.tobytes(), check=True, creationflags=LOW)
    st = loudnorm_json(wav)
    extra = (f':measured_I={st["input_i"]}:measured_TP={st["input_tp"]}:measured_LRA={st["input_lra"]}:'
             f'measured_thresh={st["input_thresh"]}:offset={st["target_offset"]}:linear=true')
    cmd = ['ffmpeg', '-v', 'error', '-y', '-i', str(a.src), '-i', str(wav), '-map', '0:v', '-map', '1:a', '-c:v', 'copy',
           '-af', f'loudnorm=I=-16:TP=-1.5:LRA=11{extra}', '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-t', f'{dur:.3f}',
           '-movflags', '+faststart', str(a.out)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', creationflags=LOW)
    if r.returncode:
        sys.exit(r.stderr[-800:])
    fin = loudnorm_json(a.out)
    rep = {'out': str(a.out), 'duration_s': round(dur, 2), 'voice_speech_rms_db': round(float(Lv), 1),
           'bed_under_speech_vs_voice_db': round(float(under), 1), 'bed_in_pauses_vs_voice_db': round(float(in_pause), 1),
           'speech_share': round(float(speech.mean()), 2), 'final_lufs': float(fin['input_i']), 'final_tp': float(fin['input_tp']),
           'final_lra': float(fin['input_lra']), 'args': {'gain': a.gain, 'duck': a.duck, 'eq_cut': a.eq_cut, 'start': a.start}}
    print(json.dumps(rep, ensure_ascii=False))
    if a.report_json:
        Path(a.report_json).write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
