"""Offline display/spoken alignment, one tempo transform, and PCM-safe CTA mix.

  prepare  split a script with {display|spoken} pairs into spoken.txt (for the voice) and display.txt (for captions)
  finish   one ffmpeg atempo pass over native audio -> voice.wav (48 kHz stereo PCM16) + timing.json word times
  stitch   append a CTA tail (voice, optional music/foley) to an approved 48 kHz stereo PCM16 body without changing it
No network, no keys. Output folders are single-use and are created only after the inputs validated.
Origin: Codex pack (13.10.2026); functions are the original ones, only main() and the ffmpeg flags were adapted.
"""
import argparse, array, difflib, hashlib, json, math, pathlib, re, subprocess, unicodedata, wave

PAIR_RE=re.compile(r'\{([^{}|]*)\|([^{}]+)\}')

def parse(script):
    parts=[];offset=0
    for m in PAIR_RE.finditer(script):
        plain=script[offset:m.start()]
        if any(c in plain for c in '{}|[]'):raise ValueError('Malformed markup or unsupported audio tag')
        if plain:parts.append((plain,plain,True))
        display,said=m.group(1),m.group(2)
        if not display or any(c in display+said for c in '[]{}|'):raise ValueError('Pairs require visible display and plain spoken text; audio tags need a separate verified model workflow')
        parts.append((display,said,False));offset=m.end()
    tail=script[offset:]
    if any(c in tail for c in '{}|[]'):raise ValueError('Malformed trailing markup')
    if tail:parts.append((tail,tail,True))
    return parts,''.join(x[0] for x in parts),''.join(x[1] for x in parts)

def character_times(spoken,alignment):
    chars=alignment.get('characters',[]);starts=alignment.get('character_start_times_seconds',[]);ends=alignment.get('character_end_times_seconds',[])
    observed=''.join(chars)
    if any(len(c)!=1 for c in chars) or len(observed)!=len(starts) or len(starts)!=len(ends):raise ValueError('Invalid native character arrays')
    if not all(isinstance(a,(int,float)) and math.isfinite(a) and 0<=a<=b for a,b in zip(starts,ends)):raise ValueError('Invalid character interval')
    if any(starts[i]>starts[i+1] or ends[i]>starts[i+1]+.005 for i in range(len(starts)-1)):raise ValueError('Overlapping or unordered alignment')
    if observed==spoken:return starts,ends
    norm=lambda s:''.join(c for c in unicodedata.normalize('NFD',s) if c.isalnum())
    if norm(observed)!=norm(spoken):raise ValueError('Alignment text differs from submitted spoken script')
    mapped_a=[None]*len(spoken);mapped_b=[None]*len(spoken)
    for a,b,count in difflib.SequenceMatcher(a=spoken,b=observed,autojunk=False).get_matching_blocks():
        for step in range(count):mapped_a[a+step],mapped_b[a+step]=starts[b+step],ends[b+step]
    previous=0
    for i in range(len(spoken)):
        if mapped_a[i] is None:
            if spoken[i].isalnum():raise ValueError('Unmapped spoken letter; do not fabricate alignment')
            mapped_a[i]=mapped_b[i]=previous
        previous=mapped_b[i]
    return mapped_a,mapped_b

def word_times(parts,spoken,alignment,tempo,duration):
    if not .5<=tempo<=2 or not math.isfinite(duration) or duration<=0:raise ValueError('Invalid tempo or WAV duration')
    starts,ends=character_times(spoken,alignment);a=[];b=[];offset=0
    for display,said,same in parts:
        if same:a.extend(starts[offset:offset+len(said)]);b.extend(ends[offset:offset+len(said)])
        else:
            ii=[offset+i for i,c in enumerate(said) if not c.isspace()]
            if not ii:raise ValueError('Pair has no spoken content')
            begin,finish=starts[ii[0]],ends[ii[-1]]
            a.extend(begin+(finish-begin)*i/len(display) for i in range(len(display)))
            b.extend(begin+(finish-begin)*(i+1)/len(display) for i in range(len(display)))
        offset+=len(said)
    display=''.join(x[0] for x in parts);matches=[m for m in re.finditer(r'\S+',display) if any(c.isalnum() for c in m.group())];words=[]
    for index,m in enumerate(matches):
        start=a[m.start()]/tempo;end=b[m.end()-1]/tempo
        if end>duration:
            last=max(i for i in range(m.start(),m.end()) if display[i].isalnum())
            if b[last]/tempo>duration or index!=len(matches)-1 or last==m.end()-1:raise ValueError('Spoken material exceeds actual WAV; only final punctuation padding may be bounded')
            end=duration
        if start>end:raise ValueError('Invalid display interval')
        words.append({'word':m.group(),'start':round(start,6),'end':round(end,6)})
    if any(words[i]['end']>words[i+1]['start']+.005 for i in range(len(words)-1)):raise ValueError('Display word intervals overlap')
    return display,words

def timeline(display,words,duration,ids):
    paras=re.split(r'\n\s*\n',display.strip())
    if len(paras)!=len(ids) or len(set(ids))!=len(ids):raise ValueError('Segment IDs must match nonempty script paragraphs')
    segments=[];offset=0
    for i,para in enumerate(paras):
        count=sum(1 for m in re.finditer(r'\S+',para) if any(c.isalnum() for c in m.group()))
        if not count:raise ValueError('Empty narrated segment')
        start=0 if i==0 else words[offset]['start']
        if segments:segments[-1]['end']=start
        segments.append({'id':ids[i],'start':start,'end':duration});offset+=count
    if offset!=len(words):raise ValueError('Paragraph/word count mismatch')
    return {'durationSeconds':duration,'segments':segments,'words':words}

def read_pcm(path):
    with wave.open(str(path),'rb') as w:
        if (w.getframerate(),w.getnchannels(),w.getsampwidth())!=(48000,2,2):raise ValueError('Prepare WAV as 48kHz stereo PCM16 before mixing')
        raw=w.readframes(w.getnframes())
    pcm=array.array('h');pcm.frombytes(raw);return pcm,raw

def write_pcm(path,pcm):
    with pathlib.Path(path).open('xb') as f:
        with wave.open(f,'wb') as w:w.setframerate(48000);w.setnchannels(2);w.setsampwidth(2);w.writeframes(pcm.tobytes())

def envelope(at,knots):
    if not knots:return 1
    if at<=knots[0][0]:return knots[0][1]
    for (a,ga),(b,gb) in zip(knots,knots[1:]):
        if at<=b:return ga+(gb-ga)*(at-a)/(b-a)
    return knots[-1][1]

def stitch(body,voice,body_seconds,cta_seconds,voice_offset,music=None,music_offset=0,voice_gain_db=0,music_gain_db=0,duck=None,foley=None):
    if not all(math.isfinite(v) and v>=0 for v in [body_seconds,cta_seconds,voice_offset,music_offset]):raise ValueError('Invalid mix timings')
    bn=round(body_seconds*48000)*2;cn=round(cta_seconds*48000)*2;vn=round(voice_offset*48000)*2
    if len(body)<bn:raise ValueError('Approved body shorter than boundary')
    if vn+len(voice)>cn:raise ValueError('CTA narration or breath tail overflows; extend CTA rather than trim speech')
    knots=duck or [[0,1],[cta_seconds,1]]
    if any(len(x)!=2 or not all(math.isfinite(v) for v in x) or x[0]<0 or x[1]<0 for x in knots) or any(knots[i][0]>=knots[i+1][0] for i in range(len(knots)-1)):raise ValueError('Invalid duck envelope')
    tail=[0.0]*cn;vg=10**(voice_gain_db/20);mg=10**(music_gain_db/20)
    for i,x in enumerate(voice):tail[vn+i]+=x*vg
    if music is not None:
        mn=round(music_offset*48000)*2
        if mn+cn>len(music):raise ValueError('Music source ends before CTA tail')
        for i in range(cn):tail[i]+=music[mn+i]*mg*envelope((i//2)/48000,knots)
    for item in foley or []:
        sound=item['pcm'];at=round(item['at']*48000)*2;g=10**(item.get('gain_db',0)/20)
        if at<0 or at+len(sound)>cn:raise ValueError('Foley event outside CTA')
        for i,x in enumerate(sound):tail[at+i]+=x*g
    peak=max([abs(x) for x in tail] or [0])/32768
    if peak>=.96:raise ValueError('CTA mix peak exceeds .96; adjust gains, do not silently clip or normalize approved body')
    result=array.array('h',body[:bn]);result.extend(round(x) for x in tail)
    if result[:bn].tobytes()!=body[:bn].tobytes():raise ValueError('Approved PCM body changed')
    return result,{'body_pcm_sha256':hashlib.sha256(result[:bn].tobytes()).hexdigest(),'body_bit_identical':True,'cta_peak':peak,'frames':len(result)//2,'voice_tail_preserved':True}

def main():
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter);sub=p.add_subparsers(dest='action',required=True)
    q=sub.add_parser('prepare',help='split {display|spoken} pairs');q.add_argument('--script',required=True,type=pathlib.Path);q.add_argument('--output-root',required=True,type=pathlib.Path)
    f=sub.add_parser('finish',help='one atempo pass + word timings');f.add_argument('--input',required=True,type=pathlib.Path);f.add_argument('--script',required=True,type=pathlib.Path);f.add_argument('--alignment',required=True,type=pathlib.Path);f.add_argument('--tempo',type=float,default=1);f.add_argument('--segments',required=True,help='comma-separated segment IDs, one per blank-line-separated paragraph');f.add_argument('--output-root',required=True,type=pathlib.Path);f.add_argument('--ffmpeg',default='ffmpeg')
    c=sub.add_parser('stitch',help='approved body + CTA tail');c.add_argument('--body',required=True,type=pathlib.Path);c.add_argument('--voice',required=True,type=pathlib.Path);c.add_argument('--plan',required=True,type=pathlib.Path);c.add_argument('--output-root',required=True,type=pathlib.Path)
    a=p.parse_args()
    if a.output_root.exists():raise FileExistsError('Output folder already exists (folders are single-use): '+str(a.output_root))
    if a.action=='prepare':
        parts,display,spoken=parse(a.script.read_text('utf-8'))
        report={'script_sha256':hashlib.sha256(a.script.read_bytes()).hexdigest(),'spoken_sha256':hashlib.sha256(spoken.encode()).hexdigest(),'provider_called':False,'display_spoken_pairs':sum(not x[2] for x in parts)}
        a.output_root.mkdir(parents=True,exist_ok=False)
        (a.output_root/'spoken.txt').write_text(spoken,'utf-8');(a.output_root/'display.txt').write_text(display,'utf-8')
    elif a.action=='finish':
        if not .5<=a.tempo<=2:raise ValueError('Tempo must be .5..2 for one atempo pass')
        parts,display,spoken=parse(a.script.read_text('utf-8'));payload=json.loads(a.alignment.read_text('utf-8'));alignment=payload.get('alignment') or payload.get('normalized_alignment') or payload
        character_times(spoken,alignment)
        a.output_root.mkdir(parents=True,exist_ok=False)
        out=a.output_root/'voice.wav';subprocess.run([a.ffmpeg,'-nostdin','-hide_banner','-loglevel','error','-n','-i',str(a.input),'-af',f'atempo={a.tempo}','-ar','48000','-ac','2','-c:a','pcm_s16le',str(out)],check=True)
        pcm,raw=read_pcm(out);duration=len(pcm)/2/48000;_,words=word_times(parts,spoken,alignment,a.tempo,duration)
        (a.output_root/'timing.json').write_text(json.dumps(timeline(display,words,duration,a.segments.split(',')),ensure_ascii=False,indent=2),'utf-8')
        report={'tempo_applied_once':a.tempo,'duration':duration,'peak':max(abs(x) for x in pcm)/32768,'clipped_samples':sum(abs(x)>=32767 for x in pcm),'input_sha256':hashlib.sha256(a.input.read_bytes()).hexdigest(),'human_listening':'not performed by this script','word_mapping':'display/spoken pair times are projections, not phoneme or lip sync proof'}
    else:
        plan=json.loads(a.plan.read_text('utf-8'));body,_=read_pcm(a.body);voice,_=read_pcm(a.voice)
        music=None
        if plan.get('music'):music,_=read_pcm(a.plan.parent/plan.pop('music'))
        events=[]
        for event in plan.pop('foley',[]):
            pcm,_=read_pcm(a.plan.parent/event.pop('source'));events.append({**event,'pcm':pcm})
        result,report=stitch(body,voice,music=music,foley=events,**plan)
        a.output_root.mkdir(parents=True,exist_ok=False);write_pcm(a.output_root/'mix.wav',result)
    (a.output_root/'receipt.json').write_text(json.dumps(report,indent=2),'utf-8');print(json.dumps(report))

if __name__=='__main__':
    try:main()
    except (ValueError,OSError,subprocess.CalledProcessError) as error:raise SystemExit('error: '+str(error)) from None
