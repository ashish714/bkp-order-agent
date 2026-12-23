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
