(() => {
  'use strict';
  let active = null;
  const lanAllowed = () => {
    if (location.protocol !== 'https:' || location.port !== '8443' || !window.isSecureContext) return false;
    const parts = location.hostname.split('.');
    if (parts.length !== 4 || parts.some(p => !/^\d{1,3}$/.test(p))) return false;
    const n = parts.map(Number);
    return n.every(v => v >= 0 && v <= 255) && (n[0] === 10 || (n[0] === 172 && n[1] >= 16 && n[1] <= 31) || (n[0] === 192 && n[1] === 168));
  };
  const allowed = () => (location.origin === 'http://127.0.0.1:8092' || lanAllowed()) && !document.hidden;
  window.bienStopPlayback910c = () => { if (active) active.finish(); };
  window.addEventListener('pagehide', window.bienStopPlayback910c);
  document.addEventListener('visibilitychange', () => { if (document.hidden) window.bienStopPlayback910c(); });
  window.bienPlayWav910c = (bytes) => {
    if (!allowed() || active || !window.AudioContext || !(bytes instanceof Uint8Array) || bytes.length < 44 || bytes.length > 3145728) {
      return Promise.reject(new Error('Playback unavailable'));
    }
    return new Promise((resolve, reject) => {
      let ctx, source, done = false, timer, shared = false;
      const finish = (err) => {
        if (done) return;
        done = true; clearTimeout(timer); active = null;
        if (source) { source.onended = null; try { source.stop(); } catch (_) {} try { source.disconnect(); } catch (_) {} }
        if (!shared && ctx && ctx.state !== 'closed') ctx.close().catch(() => {});
        if (err) reject(err); else resolve(true);
      };
      active = {finish};
      timer = setTimeout(() => finish(new Error('Playback timed out')), 70000);
      (async () => {
        ctx = typeof window.bienVoiceContext910f4 === 'function' ? window.bienVoiceContext910f4() : null;
        shared = !!ctx;
        if (!ctx) ctx = new AudioContext();
        await ctx.resume(); // called from explicit click, before decoding
        if (done) return;
        const buffer = await ctx.decodeAudioData(bytes.slice().buffer);
        if (done) return;
        if (!allowed() || !Number.isFinite(buffer.duration) || buffer.duration <= 0 || buffer.duration > 60) throw new Error('Invalid audio');
        source = ctx.createBufferSource(); source.buffer = buffer;
        source.connect(ctx.destination); source.onended = () => finish(); source.start();
      })().catch(finish);
    });
  };
})();
