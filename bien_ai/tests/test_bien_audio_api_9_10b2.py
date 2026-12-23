import unittest
import contextlib
import io
import numpy as np
from app.web.bien_audio_api import AudioPreview

class AudioGateTests(unittest.TestCase):
    def setUp(self):
        self.received = []
        self.preview = AudioPreview(lambda: None, lambda a: True, self.infer)
    def infer(self, audio):
        self.received.append(audio.copy())
        return 'Câu thử nghiệm'
    def call(self, samples):
        with contextlib.redirect_stdout(io.StringIO()):
            return self.preview.transcribe(samples.astype('<i2').tobytes())
    def signal(self):
        return np.full(96000, 3000, dtype=np.int16)
    def test_normal_unchanged(self):
        a = self.signal(); self.assertEqual(self.call(a)[0], 200)
        np.testing.assert_array_equal(self.received[0], a.astype(np.float32)/32768)
    def test_one_peak_positive(self):
        a = self.signal(); a[100] = 32767
        self.assertEqual(self.call(a)[0], 200)
        self.assertAlmostEqual(float(np.max(np.abs(self.received[0]))), .8, places=6)
    def test_one_peak_negative(self):
        a = self.signal(); a[100] = -32768
        self.assertEqual(self.call(a)[0], 200)
        self.assertAlmostEqual(float(np.max(np.abs(self.received[0]))), .8, places=6)
    def test_sparse_peaks(self):
        a = self.signal(); a[::1000] = 32767
        self.assertEqual(self.call(a)[0], 200)
    def test_sustained_peak(self):
        a = self.signal(); a[100:116] = 32767
        self.assertEqual(self.call(a), (422, {'error':'clipping'})); self.assertFalse(self.received)
    def test_many_rail_samples(self):
        a = self.signal(); a[::50] = -32768
        self.assertEqual(self.call(a), (422, {'error':'clipping'})); self.assertFalse(self.received)
    def test_silence_padding_does_not_hide_clipping(self):
        a = np.zeros(96000, dtype=np.int16); a[:1000] = 3000; a[:1000:50] = 32767
        self.assertEqual(self.call(a), (422, {'error':'clipping'})); self.assertFalse(self.received)
    def test_silence(self):
        self.assertEqual(self.call(np.zeros(96000,dtype=np.int16)), (422, {'error':'no_speech'})); self.assertFalse(self.received)
    def test_no_speech_with_peak(self):
        self.preview.detect = lambda a: False
        a = self.signal(); a[100] = 32767
        self.assertEqual(self.call(a), (422, {'error':'no_speech'})); self.assertFalse(self.received)
    def test_log_no_transcript(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out): self.preview.transcribe(self.signal().astype('<i2').tobytes())
        self.assertIn('AUDIO_DIAG',out.getvalue()); self.assertIn('ACCEPTED_PREVIEW',out.getvalue()); self.assertNotIn('Câu thử nghiệm',out.getvalue())
