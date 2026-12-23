(() => {
  'use strict';
  let active = null;
  let sessionCtx = null, sessionRequested = false;
  const loaded = new WeakSet();
  const lanAllowed = () => {
    if (location.protocol !== 'https:' || location.port !== '8443' || !window.isSecureContext) return false;
    const parts = location.hostname.split('.');
    if (parts.length !== 4 || parts.some(p => !/^\d{1,3}$/.test(p))) return false;
    const n = parts.map(Number);
    return n.every(v => v >= 0 && v <= 255) && (n[0] === 10 || (n[0] === 172 && n[1] >= 16 && n[1] <= 31) || (n[0] === 192 && n[1] === 168));
  };
  const allowed = () => (location.origin === 'http://127.0.0.1:8092' || lanAllowed()) && !document.hidden;
  const workletUrl = new URL('bien_pcm_worklet_910b.js', document.currentScript.src).href;
  window.bienCancelAudio910b = () => { if (active) active.cancel(); };
  // Explicit foreground session only. Closing the context never restarts capture.
  const closeSession = () => {
    window.bienCancelAudio910b();
    if (typeof window.bienStopPlayback910c === 'function') window.bienStopPlayback910c();
    const c = sessionCtx; sessionCtx = null;
    if (c && c.state !== 'closed') c.close().catch(() => {});
  };
  window.bienEndVoiceAudio910f4 = () => { closeSession(); sessionRequested = false; };
  window.bienVoiceContext910f4 = () => {
    if (!sessionRequested) return null;
    if (!allowed() || !sessionCtx || sessionCtx.state === 'closed') throw new Error('Session inactive');
    return sessionCtx;
  };
  window.bienBeginVoiceAudio910f4 = () => {
    if (!lanAllowed() || !allowed() || active || sessionRequested || !window.AudioContext) return Promise.reject(new Error('Session unavailable'));
    sessionRequested = true;
    let ctx;
    try { ctx = new AudioContext(); sessionCtx = ctx; }
    catch (e) { sessionRequested = false; return Promise.reject(e); }
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => { closeSession(); reject(new Error('Audio unlock timed out')); }, 8000);
      // Called during the button gesture, before any network requests.
      ctx.resume().then(() => {
        clearTimeout(timeout);
        if (!allowed() || sessionCtx !== ctx || ctx.state !== 'running') { closeSession(); reject(new Error('Audio unlock failed')); }
        else resolve(true);
      }).catch(e => { clearTimeout(timeout); closeSession(); reject(e); });
    });
  };
  document.addEventListener('visibilitychange', () => { if (document.hidden) closeSession(); });
  window.addEventListener('pagehide', closeSession);
  window.bienRecordAudio910b = () => {
    if (!allowed() || active || !navigator.mediaDevices?.getUserMedia || !window.AudioContext) {
      return Promise.reject(new Error('Microphone unavailable'));
    }
    return new Promise((resolve, reject) => {
      let stream, ctx, source, node, mute, timer, done = false, released = false, shared = false;
      const release = () => {
        if (released) return; released = true;
        if (stream) stream.getTracks().forEach(t => t.stop());
        for (const n of [source, node, mute]) { try { n?.disconnect(); } catch (_) {} }
        if (node) { node.port.onmessage = null; node.port.close(); }
        if (!shared && ctx && ctx.state !== 'closed') ctx.close().catch(() => {});
      };
      const finish = (err, value) => {
        if (done) return;
        done = true; clearTimeout(timer); release(); active = null;
        if (err) reject(err); else resolve(value);
      };
      active = {cancel: () => finish(new Error('Recording cancelled'))};
      timer = setTimeout(() => finish(new Error('Recording timed out')), 25000);
      (async () => {
        ctx = window.bienVoiceContext910f4(); shared = !!ctx;
        if (!ctx) ctx = new AudioContext();
        // Request resume in the original click handler, before awaiting permission.
        const resumed = ctx.resume();
        resumed.catch(() => {});
        const incoming = await navigator.mediaDevices.getUserMedia({audio:{channelCount:1, echoCancellation:true, noiseSuppression:true},video:false});
        if (done) { incoming.getTracks().forEach(t => t.stop()); return; }
        stream = incoming;
        await resumed;
        if (done) return;
        if (!loaded.has(ctx)) { await ctx.audioWorklet.addModule(workletUrl); loaded.add(ctx); }
        if (done || !allowed()) throw new Error('Inactive page');
        source = ctx.createMediaStreamSource(stream);
        node = new AudioWorkletNode(ctx,'bien-pcm-capture-910b',{channelCount:1,channelCountMode:'explicit'});
        mute = ctx.createGain(); mute.gain.value = 0;
        node.onprocessorerror = () => finish(new Error('Audio capture failed'));
        node.port.onmessage = async e => {
          if (done) return;
          try {
            const raw = e.data, sr = ctx.sampleRate;
            release(); // stop microphone before resampling/upload
            if (!(raw instanceof Float32Array) || raw.length !== Math.round(sr*6)) throw new Error('Invalid capture');
            const offline = new OfflineAudioContext(1,96000,16000);
            const b = offline.createBuffer(1,raw.length,sr); b.copyToChannel(raw,0);
            const s = offline.createBufferSource(); s.buffer=b; s.connect(offline.destination); s.start();
            const rendered = (await offline.startRendering()).getChannelData(0);
            if (done || !allowed()) throw new Error('Inactive page');
            const bytes = new Uint8Array(192000), view = new DataView(bytes.buffer);
            for(let i=0;i<rendered.length;i++) {
              const v=rendered[i]; if(!Number.isFinite(v)) throw new Error('Invalid sample');
              view.setInt16(i*2,Math.max(-32768,Math.min(32767,Math.round(v*32768))),true);
            }
            finish(null, bytes);
          } catch(e) { finish(e); }
        };
        source.connect(node); node.connect(mute); mute.connect(ctx.destination);
      })().catch(e => finish(e));
    });
  };
})();
