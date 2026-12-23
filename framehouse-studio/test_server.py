import json
import os
import subprocess
import unittest
from unittest.mock import patch

import server


@patch.dict(os.environ, {'HEYGEN_API_KEY':'fake','OPENAI_API_KEY':'fake'})
class ProviderTests(unittest.TestCase):
    @patch('server.request_json')
    def test_consent(self,call):
        for request in ({}, {'authorized':True}, {'release':'ref'}):
            with self.assertRaises(ValueError):
                server.avatar(request)
        call.assert_not_called()

    @patch('server.request_json')
    def test_portrait(self,call):
        call.side_effect=[{'data':{'asset_id':i}} for i in ('pic','voice')]+[
            {'data':{'video_id':'v123'}},{'data':{'status':'completed','video_url':'https://example.org/file'}}]
        data=dict(authorized=True,release='Release 1',format='1280',
            image='data:image/png;base64,QQ==', audio='data:audio/mpeg;base64,Qg==')
        job=server.avatar(data)
        self.assertEqual(job,{'job':'v123'})
        payload=call.call_args.args[2]
        self.assertEqual(payload['audio_asset_id'],'voice')
        self.assertEqual(payload['image']['asset_id'],'pic')
        self.assertNotIn('release',payload)
        self.assertEqual(server.avatar(job)['status'],'completed')

    @patch('server.request_json')
    def test_writer(self,call):
        brief=dict.fromkeys('brand field place aud offer fact cta goal duration language direction'.split(),'demo')
        ad={'text':['a','b','c','d'],'caption':'post'}
        call.return_value={'output':[{'content':[{'type':'output_text','text':json.dumps({'ads':[ad]})}]}]}
        self.assertEqual(server.writer(dict(brief,count=1,contact='secret'))['ads'],[ad])
        self.assertNotIn('secret',call.call_args.args[2]['input'])
        with self.assertRaises(ValueError):
            server.writer(dict(brief,count=2))

    def test_block_foreign_requests(self):
        handler=object.__new__(server.Handler)
        handler.headers={'Host':server.HOST,'Origin':'https://example.org','X-Studio':server.TOKEN}
        with patch.object(handler,'send_error') as err:
            handler.do_POST()
            err.assert_called_once_with(403)

    def test_extract(self):
        import io
        import wave
        command = ['ffmpeg','-v','error','-f','lavfi','-i','color=green:size=160x120:duration=2']
        out = ['-c:v','libx264','-movflags','frag_keyframe+empty_moov','-f','mp4','-']
        silent = subprocess.check_output(command + out)
        with self.assertRaises(ValueError):
            server.extract(silent)
        clip = subprocess.check_output(command + ['-f','lavfi','-i','anullsrc=d=2','-c:a','aac'] + out)
        with wave.open(io.BytesIO(server.extract(clip))) as track:
            self.assertEqual(track.getnchannels(),1)
            self.assertEqual(track.getframerate(),44100)
            self.assertAlmostEqual(track.getnframes()/44100,2,delta=.1)

    @patch('server.urlopen')
    @patch('server.request_json')
    def test_voice(self,call,network):
        auth = dict(consent=True,release='local-only')
        for action in ('create','speak'):
            with self.assertRaises(ValueError):
                server.voice(dict(action=action))
        call.assert_not_called()
        call.side_effect=[{'data':{'asset_id':'sample'}},{'data':{'voice_id':'v42'}},
                          {'data':{'status':'PENDING'}},{'data':{'status':'ACTIVE'}},
                          {'data':{'status':'ACTIVE'}}]
        result=server.voice(dict(auth,action='create',sample='data:audio/wav;base64,QQ==',name='Test'))
        self.assertEqual(result['id'],'v42')
        self.assertNotIn('release',call.call_args.args[2])
        request=dict(auth,action='speak',id='v42',text='A new script')
        with self.assertRaises(ValueError):
            server.voice(request)
        network.assert_not_called()
        self.assertEqual(server.voice(dict(action='status',id='v42'))['status'],'ACTIVE')
        response=network.return_value.__enter__.return_value
        response.headers.get_content_type.return_value='audio/mpeg'
        response.read.return_value=b'mocked'
        self.assertEqual(server.voice(request),b'mocked')
        body=json.loads(network.call_args.args[0].data)
        self.assertEqual((body['text'],body['voice_id']),('A new script','v42'))
        self.assertNotIn('release',body)

    @patch('server.request_json')
    def test_workspace_avatar(self,call):
        call.return_value={'data':[{'id':'look_1','name':'Studio','status':'completed',
            'default_voice_id':'voice1','preview_image_url':'private'}],'next_token':'ab+c'}
        page=server.avatar({'list_private':True})
        self.assertIn('ownership=private',call.call_args.args[0])
        self.assertNotIn('preview_image_url',page['looks'][0])
        server.avatar({'list_private':True,'token':page['next']})
        self.assertIn('token=ab%2Bc',call.call_args.args[0])
        call.reset_mock()
        data=dict(avatar_id='look_1',script='Visit us',format='1280',release='local')
        with self.assertRaises(ValueError):
            server.avatar(data)
        call.assert_not_called()
        call.return_value={'data':{'video_id':'video1'}}
        data['authorized']=True
        self.assertEqual(server.avatar(data),{'job':'video1'})
        self.assertEqual(call.call_args.args[2],dict(type='avatar',avatar_id='look_1',
            script='Visit us',aspect_ratio='9:16',resolution='720p'))
        server.avatar(dict(data,voice_id='voice2'))
        self.assertEqual(call.call_args.args[2]['voice_id'],'voice2')

    @patch.object(server,'SESSION_KEY',None)
    @patch('server.request_json')
    def test_verification(self,call):
        with self.assertRaises(ValueError):
            server.verify_key({'key':'••••1234'})
        call.assert_not_called()
        call.return_value={'data':{'name':'private'}}
        self.assertEqual(server.verify_key({'key':'  example-token\n'}),{'verified':True})
        call.assert_called_once_with(server.HEY+'users/me',{'X-Api-Key':'example-token'})
        self.assertEqual(server.current_key(),'example-token')
        for code,phrase in [(401,'Authentication'),(402,'credits'),(403,'permissions')]:
            err=server.HTTPError('https://api.heygen.com',code,'error',{},None)
            call.side_effect=err
            with self.assertRaises(server.HTTPError):
                server.verify_key({'key':'rejected'})
            self.assertIn(phrase,server.provider_error(err))
            err.close()
            self.assertEqual(server.current_key(),'example-token')

    def test_timing(self):
        raw=subprocess.check_output(['ffmpeg','-v','error','-f','lavfi','-i','anullsrc=d=17',
            '-c:a','libmp3lame','-f','mp3','-'])
        for seconds in (15,20):
            adjusted=server.fit_audio(raw,seconds)
            pcm=subprocess.check_output(['ffmpeg','-v','error','-i','-','-ac','1','-ar','8000',
                                        '-f','s16le','-'],input=adjusted)
            self.assertAlmostEqual(len(pcm)/16000,seconds,delta=.15)
        with self.assertRaises(ValueError):
            server.fit_audio(raw,45)

    def test_mp4(self):
        for codec,fmt in [('libvpx','webm'),('libx264','mp4')]:
            command=['ffmpeg','-v','error','-f','lavfi','-i','color=green:size=320x240:duration=1','-c:v',codec]
            if fmt=='mp4':
                command+=['-movflags','frag_keyframe+empty_moov']
            raw=subprocess.check_output(command+['-f',fmt,'-'])
            out=server.convert(raw)
            info=subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=codec_name,width,height','-of','json','-'],input=out)
            self.assertEqual(json.loads(info)['streams'][0],{'codec_name':'h264','width':320,'height':240})


if __name__=='__main__':
    unittest.main()
