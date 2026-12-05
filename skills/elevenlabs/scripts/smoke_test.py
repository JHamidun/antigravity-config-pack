"""Offline invariants, no network or paid generation, no real key. Run: python smoke_test.py (or pytest)."""
import argparse, array, base64, codecs, hashlib, importlib.util, io, json, math, os, pathlib, shutil, subprocess, sys, tempfile, unittest, urllib.error, wave
from unittest import mock
HERE=pathlib.Path(__file__).resolve().parent
def load(name):
    spec=importlib.util.spec_from_file_location(name,HERE/(name+'.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
a=load('alignment_audio');p=load('provider')
def alignment(s):return {'characters':list(s),'character_start_times_seconds':[i*.1 for i in range(len(s))],'character_end_times_seconds':[(i+1)*.1 for i in range(len(s))]}
class Invariants(unittest.TestCase):
    def test_pairs(self):
        parts,d,s=a.parse('Доступ {VPN|ви-пи-эн} открыт.');self.assertEqual(d,'Доступ VPN открыт.');_,w=a.word_times(parts,s,alignment(s),1,len(s)*.1);self.assertEqual([x['word'] for x in w],['Доступ','VPN','открыт.'])
    def test_tempo_once(self):
        parts,_,s=a.parse('Один два.');_,w=a.word_times(parts,s,alignment(s),2,len(s)*.05);self.assertAlmostEqual(w[1]['start'],.25);self.assertAlmostEqual(w[-1]['end'],.45)
    def test_mismatch(self):
        with self.assertRaises(ValueError):a.character_times('Да',alignment('Нет'))
    def test_tags_not_assumed(self):
        for s in ['{VPN|','[happy] Привет','{|[happy]}']:
            with self.assertRaises(ValueError):a.parse(s)
    def test_final_punctuation_only(self):
        parts,_,s=a.parse('Да.');_,w=a.word_times(parts,s,alignment(s),1,.21);self.assertEqual(w[-1]['end'],.21)
        with self.assertRaises(ValueError):a.word_times(parts,s,alignment(s),1,.19)
    def test_paragraph_ids(self):
        parts,d,s=a.parse('Да.\n\nНет.');_,w=a.word_times(parts,s,alignment(s),1,len(s)*.1);t=a.timeline(d,w,len(s)*.1,['a','b']);self.assertEqual(t['segments'][0]['end'],t['segments'][1]['start'])
        with self.assertRaises(ValueError):a.timeline(d,w,len(s)*.1,['a'])
    def test_pcm_prefix_tail(self):
        body=array.array('h',[100,-100]*4800);voice=array.array('h',[20,-20]*1000);mixed,r=a.stitch(body,voice,.1,.1,.01);self.assertEqual(mixed[:9600].tobytes(),body.tobytes());self.assertTrue(r['voice_tail_preserved'])
        with self.assertRaises(ValueError):a.stitch(body,voice,.1,.01,.01)
    def test_peak(self):
        with self.assertRaises(ValueError):a.stitch(array.array('h',[1,1]*4800),array.array('h',[32700]*100),.1,.1,0)
    def test_capabilities(self):
        models=[{'model_id':'selected','can_do_text_to_speech':True}];self.assertEqual(p.check_model(models,'selected',{})['model_id'],'selected')
        with self.assertRaises(ValueError):p.check_model(models,'selected',{'style':.5})
        with self.assertRaises(ValueError):p.check_model(models,'absent',{})
    def test_wave_roundtrip(self):
        with tempfile.TemporaryDirectory() as t:
            f=pathlib.Path(t)/'fixture.wav';pcm=array.array('h',[120,-120]*240);a.write_pcm(f,pcm);out,raw=a.read_pcm(f);self.assertEqual(out,pcm)
            with self.assertRaises(FileExistsError):a.write_pcm(f,pcm)

AUDIO=b'ID3fake-mp3-bytes'
def fake_tts_response(text):
    return json.dumps({'audio_base64':base64.b64encode(AUDIO).decode(),'alignment':alignment(text),'normalized_alignment':alignment(text)}).encode(),{}
class Provider(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=pathlib.Path(self.tmp.name);p._ENV_FILE=None
    def tearDown(self):
        p._ENV_FILE=None;self.tmp.cleanup()
    def receipt(self,**over):
        cfg={'voice_id':'VOICE','model_id':'selected','voice_settings':{'stability':.5},'capabilities':{'can_do_text_to_speech':True,'maximum_text_length_per_request':100},
             'pvc_compatibility_observed':True,'voice_category':'professional','language_code':'ru','output_format':'mp3_44100_192'}
        cfg.update(over);f=self.root/'preflight.json';f.write_text(json.dumps(cfg),'utf-8');return f
    def tts_args(self,**over):
        text=self.root/'spoken.txt';text.write_text('Да.','utf-8')
        base=dict(preflight=None,text=text,output_root=self.root/'native',seed=None,paid_generation_authorized=True);base.update(over)
        if base['preflight'] is None:base['preflight']=self.receipt()
        return argparse.Namespace(**base)

    def test_env_file_reads_only_the_key(self):
        f=self.root/'.env';f.write_bytes(codecs.BOM_UTF8+'# note\nOTHER=1\nexport ELEVENLABS_API_KEY="abc 123"\nELEVENLABS_API_KEY_OLD=nope\n'.encode('utf-8'))
        self.assertEqual(p.read_env_file_key(f),'abc 123')
        f.write_text('ELEVENLABS_API_KEY=xyz # comment\n','utf-8');self.assertEqual(p.read_env_file_key(f),'xyz')
        f.write_text('OTHER=1\n','utf-8');self.assertIsNone(p.read_env_file_key(f))
    def test_key_resolution(self):
        with mock.patch.dict(os.environ,{},clear=True):
            with self.assertRaises(RuntimeError) as caught:p.api_key()
            self.assertIn('--env-file',str(caught.exception))
        with mock.patch.dict(os.environ,{'ELEVENLABS_API_KEY':'from-env'},clear=True):
            self.assertEqual(p.api_key(),'from-env')
            f=self.root/'.env';f.write_text('ELEVENLABS_API_KEY=your-domain-test
','utf-8');p._ENV_FILE=f;self.assertEqual(p.api_key(),'your-domain-test')
    def test_http_error_is_key_free(self):
        err=urllib.error.HTTPError('u',422,'Unprocessable',{},io.BytesIO(b'{"detail":"bad field sk_secret_value in body"}'))
        with mock.patch.dict(os.environ,{'ELEVENLABS_API_KEY':'sk_secret_value'},clear=True),mock.patch.object(p._OPENER,'open',side_effect=err):
            with self.assertRaises(RuntimeError) as caught:p.request('GET','/v1/models')
        self.assertIn('422',str(caught.exception));self.assertIn('***',str(caught.exception));self.assertNotIn('sk_secret_value',str(caught.exception))
    def test_connection_error_is_an_unknown_outcome(self):
        with mock.patch.dict(os.environ,{'ELEVENLABS_API_KEY':'k'},clear=True),mock.patch.object(p._OPENER,'open',side_effect=urllib.error.URLError('down')):
            with self.assertRaises(RuntimeError) as caught:p.request('POST','/v1/music',{})
        self.assertIn('uncertain',str(caught.exception))
    def test_redirects_are_refused_so_the_key_never_follows_one(self):
        req=urllib.request.Request('https://api.elevenlabs.io/v1/models',headers={'xi-api-key':'k'})
        with self.assertRaises(urllib.error.HTTPError) as caught:p._OPENER.error('http',req,io.BytesIO(b''),302,'Found',{'location':'https://redirect-target.invalid/x'})
        self.assertEqual(caught.exception.code,302)

    def test_tts_needs_authorization_and_leaves_nothing(self):
        args=self.tts_args(paid_generation_authorized=False)
        with mock.patch.object(p,'request') as net,self.assertRaises(RuntimeError):p.tts(args)
        net.assert_not_called();self.assertFalse(args.output_root.exists())
    def test_unconfirmed_professional_voice_is_refused_before_any_folder(self):
        args=self.tts_args(preflight=self.receipt(pvc_compatibility_observed=None))
        with mock.patch.object(p,'request') as net,self.assertRaises(ValueError) as caught:p.tts(args)
        net.assert_not_called();self.assertFalse(args.output_root.exists());self.assertIn('confirm-pvc-compatible',str(caught.exception))
    def test_owner_confirmation_is_recorded_and_unlocks_tts(self):
        models=[{'model_id':'selected','can_do_text_to_speech':True,'serves_pro_voices':None}]
        voice={'category':'professional','fine_tuning':{'state':{'other_model':'fine_tuned'}},'high_quality_base_model_ids':[]}
        def fake(method,path,payload=None):return (json.dumps(models if path=='/v1/models' else voice).encode(),{})
        out=self.root/'receipt.json'
        ns=dict(voice_id='VOICE',model_id='selected',settings=None,language_code='ru',output_format='mp3_44100_192',output=out,confirm_pvc_compatible=False)
        with mock.patch.object(p,'request',side_effect=fake):
            p.preflight(argparse.Namespace(**ns))
            self.assertIsNone(json.loads(out.read_text('utf-8'))['pvc_compatibility_observed'])
            out.unlink();ns['confirm_pvc_compatible']=True;p.preflight(argparse.Namespace(**ns))
        self.assertEqual(json.loads(out.read_text('utf-8'))['pvc_compatibility_observed'],p.OWNER_CONFIRMED)
        calls=[]
        def fake_tts(method,path,payload=None):calls.append((method,path,payload));return fake_tts_response('Да.')
        args=self.tts_args(preflight=out,seed=1000)
        with mock.patch.object(p,'request',side_effect=fake_tts):p.tts(args)
        self.assertEqual(len(calls),1);method,path,body=calls[0]
        self.assertEqual((method,path),('POST','/v1/text-to-speech/VOICE/with-timestamps?output_format=mp3_44100_192'))
        self.assertEqual(body,{'text':'Да.','model_id':'selected','voice_settings':{},'language_code':'ru','seed':1000})
    def test_api_confirmed_professional_voice_passes(self):
        model={'serves_pro_voices':True};voice={'fine_tuning':{'state':{'selected':'fine_tuned'}}}
        self.assertTrue(p.pvc_compatibility(model,voice,'selected'))
        self.assertTrue(p.pvc_compatibility(model,{'high_quality_base_model_ids':['selected']},'selected'))
        self.assertIsNone(p.pvc_compatibility(model,{'fine_tuning':None},'selected'))
        self.assertIsNone(p.pvc_compatibility({'serves_pro_voices':None},voice,'selected'))
    def test_tts_state_files_and_single_use(self):
        args=self.tts_args()
        with mock.patch.object(p,'request',return_value=fake_tts_response('Да.')):p.tts(args)
        root=args.output_root;state=json.loads((root/'attempt.json').read_text('utf-8'))
        self.assertEqual((root/'native.mp3').read_bytes(),AUDIO);self.assertEqual(json.loads((root/'alignment.json').read_text('utf-8'))['alignment']['characters'],list('Да.'))
        self.assertEqual((state['status'],state['automatic_retry_allowed'],state['audio_sha256']),('completed',False,hashlib.sha256(AUDIO).hexdigest()))
        self.assertEqual(state['alignment_keys'],['alignment','normalized_alignment']);self.assertEqual(state['text_chars'],3)
        with mock.patch.object(p,'request') as net,self.assertRaises(FileExistsError):p.tts(args)
        net.assert_not_called()
    def test_unparsed_paid_response_is_kept(self):
        args=self.tts_args()
        with mock.patch.object(p,'request',return_value=(b'<html>gateway</html>',{})),self.assertRaises(RuntimeError):p.tts(args)
        self.assertEqual((args.output_root/'response.raw').read_bytes(),b'<html>gateway</html>')
        self.assertEqual(json.loads((args.output_root/'attempt.json').read_text('utf-8'))['status'],'response_unparsed')
    def test_text_limits(self):
        for text in ('','  \n','x'*101):
            f=self.root/'t.txt';f.write_text(text,'utf-8')
            with mock.patch.object(p,'request') as net,self.assertRaises(ValueError):p.tts(self.tts_args(text=f))
            net.assert_not_called()
        with self.assertRaises(ValueError):p.tts(self.tts_args(seed=-1))

    def music_args(self,spec):
        f=self.root/'music.json';f.write_text(json.dumps(spec),'utf-8')
        return argparse.Namespace(spec=f,output_root=self.root/'music',paid_generation_authorized=True)
    def test_music_spec_rules(self):
        ok={'prompt':'calm piano','music_length_ms':30000,'model_id':'m'}
        self.assertIsNone(p.check_music_spec(dict(ok)));self.assertEqual(p.check_music_spec({**ok,'output_format':'mp3_44100_128','force_instrumental':True}),'mp3_44100_128')
        plan={'composition_plan':{'chunks':[]},'model_id':'m'}
        self.assertIsNone(p.check_music_spec({**plan,'seed':7}))
        bad=[{**ok,'length_ms':1},{**ok,'music_length_ms':2999},{**ok,'music_length_ms':600001},{**ok,'music_length_ms':True},{k:v for k,v in ok.items() if k!='music_length_ms'},
             {**ok,'seed':1},{**ok,'model_id':''},{**ok,'composition_plan':{'chunks':[]}},{'model_id':'m'},{**plan,'music_length_ms':30000},{**plan,'force_instrumental':True},
             {**ok,'output_format':'pcm_44100'},{**ok,'output_format':5}]
        for spec in bad:
            with self.subTest(spec=spec),self.assertRaises(ValueError):p.check_music_spec(spec)
    def test_music_format_travels_in_the_query_and_never_in_the_body(self):
        calls=[]
        def fake(method,path,payload=None):calls.append((method,path,payload));return b'ID3music',{}
        args=self.music_args({'prompt':'calm piano','music_length_ms':30000,'model_id':'m','force_instrumental':True,'output_format':'mp3_44100_128'})
        with mock.patch.object(p,'request',side_effect=fake):p.music(args)
        self.assertEqual(calls,[('POST','/v1/music?output_format=mp3_44100_128',{'prompt':'calm piano','music_length_ms':30000,'model_id':'m','force_instrumental':True})])
        self.assertEqual((args.output_root/'music.mp3').read_bytes(),b'ID3music');self.assertEqual(json.loads((args.output_root/'attempt.json').read_text('utf-8'))['status'],'completed')
    def test_invalid_music_spec_costs_nothing(self):
        args=self.music_args({'prompt':'x','length_ms':30000,'model_id':'m'})
        with mock.patch.object(p,'request') as net,self.assertRaises(ValueError):p.music(args)
        net.assert_not_called();self.assertFalse(args.output_root.exists())

def tone(path,seconds,rate=44100,channels=1):
    frames=array.array('h',(int(8000*math.sin(i*.05)) for i in range(int(seconds*rate)*channels)))
    with wave.open(str(path),'wb') as w:w.setframerate(rate);w.setnchannels(channels);w.setsampwidth(2);w.writeframes(frames.tobytes())
def run(script,*args):
    return subprocess.run([sys.executable,'-I','-B',str(HERE/script),*map(str,args)],capture_output=True,text=True,encoding='utf-8')
class Cli(unittest.TestCase):
    def test_help_has_no_side_effects(self):
        with tempfile.TemporaryDirectory() as t:
            for script,extra in (('provider.py',['preflight','tts','music']),('alignment_audio.py',['prepare','finish','stitch'])):
                for args in ([['--help']]+[[x,'--help'] for x in extra]):
                    done=subprocess.run([sys.executable,'-I','-B',str(HERE/script),*args],capture_output=True,text=True,encoding='utf-8',cwd=t)
                    self.assertEqual(done.returncode,0,done.stderr);self.assertIn('usage',done.stdout.lower())
            self.assertEqual(list(pathlib.Path(t).iterdir()),[])
    @unittest.skipUnless(shutil.which('ffmpeg'),'ffmpeg is not installed')
    def test_prepare_finish_stitch(self):
        with tempfile.TemporaryDirectory() as t:
            root=pathlib.Path(t);script=root/'script.txt';script.write_text('Доступ {VPN|ви-пи-эн} открыт.\n\nДа.','utf-8')
            done=run('alignment_audio.py','prepare','--script',script,'--output-root',root/'prep');self.assertEqual(done.returncode,0,done.stderr)
            spoken=(root/'prep/spoken.txt').read_text('utf-8');self.assertEqual(spoken,'Доступ ви-пи-эн открыт.\n\nДа.');self.assertEqual((root/'prep/display.txt').read_text('utf-8'),'Доступ VPN открыт.\n\nДа.')
            self.assertEqual(run('alignment_audio.py','prepare','--script',script,'--output-root',root/'prep').returncode,1)
            native=root/'native.wav';tone(native,3.0);align=root/'alignment.json';align.write_text(json.dumps({'alignment':{'characters':list(spoken),'character_start_times_seconds':[i*.1 for i in range(len(spoken))],'character_end_times_seconds':[(i+1)*.1 for i in range(len(spoken))]}}),'utf-8')
            bad=root/'bad.json';bad.write_text(json.dumps({'alignment':alignment('другой текст')}),'utf-8')
            failed=run('alignment_audio.py','finish','--input',native,'--script',script,'--alignment',bad,'--segments','a,b','--output-root',root/'never')
            self.assertEqual(failed.returncode,1);self.assertTrue(failed.stderr.startswith('error:'));self.assertFalse((root/'never').exists())
            done=run('alignment_audio.py','finish','--input',native,'--script',script,'--alignment',align,'--tempo','1.0','--segments','intro,end','--output-root',root/'fin');self.assertEqual(done.returncode,0,done.stderr)
            timing=json.loads((root/'fin/timing.json').read_text('utf-8'));self.assertEqual([w['word'] for w in timing['words']],['Доступ','VPN','открыт.','Да.'])
            self.assertEqual([s['id'] for s in timing['segments']],['intro','end']);self.assertAlmostEqual(timing['durationSeconds'],3.0,places=1)
            self.assertEqual(json.loads((root/'fin/receipt.json').read_text('utf-8'))['tempo_applied_once'],1.0)
            body=array.array('h',[100,-100]*48000);a.write_pcm(root/'body.wav',body);cta=array.array('h',[300,-300]*9600);a.write_pcm(root/'cta.wav',cta)
            (root/'plan.json').write_text(json.dumps({'body_seconds':1.0,'cta_seconds':1.0,'voice_offset':.2}),'utf-8')
            done=run('alignment_audio.py','stitch','--body',root/'body.wav','--voice',root/'cta.wav','--plan',root/'plan.json','--output-root',root/'mix');self.assertEqual(done.returncode,0,done.stderr)
            mixed,_=a.read_pcm(root/'mix/mix.wav');self.assertEqual(mixed[:len(body)].tobytes(),body.tobytes());self.assertEqual(len(mixed),len(body)+96000)
            self.assertTrue(json.loads((root/'mix/receipt.json').read_text('utf-8'))['body_bit_identical'])
if __name__=='__main__':unittest.main(verbosity=2)
