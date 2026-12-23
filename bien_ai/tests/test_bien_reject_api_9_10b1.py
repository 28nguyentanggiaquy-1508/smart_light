"""Regression for bounded rejection of unread HTTP bodies."""
import http.client
import json
import socket
import threading
import unittest
from http.server import ThreadingHTTPServer
from app.web.bien_preview_api import ORIGIN, MAX_BODY, MAX_REJECT_DRAIN
from app.web.bien_audio_api import AudioPreview, audio_handler, MAX_BYTES

class Tests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        def forbidden(*args):
            self.calls.append('model')
            raise AssertionError('rejected input reached model')
        self.preview = AudioPreview(forbidden, forbidden, forbidden)
        self.server = ThreadingHTTPServer(('127.0.0.1',0),audio_handler(self.preview,'test-token'))
        self.port = self.server.server_port
        self.host = f'127.0.0.1:{self.port}'
        self.server.RequestHandlerClass = audio_handler(self.preview,'test-token',host=self.host)
        self.thread = threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True)
        self.thread.start()
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
    def request(self,path,body,content_type,token='test-token'):
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=3)
        try:
            c.request('POST',path,body=body,headers={'Origin':ORIGIN,'Authorization':'Bearer '+token,'Content-Type':content_type})
            r=c.getresponse(); result=r.status,json.loads(r.read()); self.assertEqual(r.getheader('Connection'),'close'); return result
        finally: c.close()
    def test_oversize_text(self):
        self.assertEqual(self.request('/bien/chat',b'a'*(MAX_BODY+1),'application/json'),(400,{'error':'invalid_input'})); self.assertEqual(self.calls,[])
    def test_oversize_audio(self):
        self.assertEqual(self.request('/bien/transcribe',bytes(MAX_BYTES+2),'application/octet-stream'),(400,{'error':'invalid_audio_length'})); self.assertEqual(self.calls,[])
    def test_bad_token_audio(self):
        self.assertEqual(self.request('/bien/transcribe',bytes(MAX_BYTES),'application/octet-stream','bad'),(401,{'error':'unauthorized'})); self.assertEqual(self.calls,[])
    def test_wrong_type_audio(self):
        self.assertEqual(self.request('/bien/transcribe',bytes(MAX_BYTES),'audio/wav'),(415,{'error':'invalid_content_type'})); self.assertEqual(self.calls,[])
    def test_bounded_incomplete_rejected_body(self):
        with socket.create_connection(('127.0.0.1',self.port),timeout=3) as s:
            s.sendall(f'POST /bien/chat HTTP/1.1\r\nHost: {self.host}\r\nOrigin: {ORIGIN}\r\nAuthorization: Bearer test-token\r\nContent-Type: application/json\r\nContent-Length: {MAX_BODY+1}\r\n\r\n'.encode('ascii')+b'a')
            r=http.client.HTTPResponse(s); r.begin(); self.assertEqual(r.status,400); self.assertEqual(json.loads(r.read()),{'error':'invalid_input'}); r.close()
        self.assertEqual(self.calls,[])
    def test_huge_declared_length_not_drained(self):
        with socket.create_connection(('127.0.0.1',self.port),timeout=3) as s:
            s.sendall(f'POST /bien/chat HTTP/1.1\r\nHost: {self.host}\r\nOrigin: {ORIGIN}\r\nAuthorization: Bearer test-token\r\nContent-Type: application/json\r\nContent-Length: {MAX_REJECT_DRAIN+1}\r\n\r\n'.encode('ascii'))
            r=http.client.HTTPResponse(s); r.begin(); self.assertEqual(r.status,400); r.read(); r.close()
        self.assertEqual(self.calls,[])
