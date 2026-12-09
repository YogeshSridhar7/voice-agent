/*
 * Browser-side test instrumentation. Injected only into Playwright's page.
 * Never added to, deployed with, or imported by the agent server.
 */
(() => {
  if (window.top !== window || window.__voiceE2E) return;
  const NativeRTC = window.RTCPeerConnection;
  const media = navigator.mediaDevices;
  if (!NativeRTC || !media || !media.getUserMedia) return;

  const ctx = new AudioContext();
  const virtualMic = ctx.createMediaStreamDestination();
  virtualMic.channelCount = 1;
  const silence = ctx.createConstantSource();
  silence.offset.value = 0;
  silence.connect(virtualMic);
  silence.start();

  // Browser launch uses a synthetic physical device; no real microphone is used.
  // Return generated audio in place of its audio track, preserving requested video.
  const nativeGetUserMedia = media.getUserMedia.bind(media);
  media.getUserMedia = async (constraints) => {
    const stream = await nativeGetUserMedia(constraints);
    if (constraints && constraints.audio) {
      for (const track of stream.getAudioTracks()) {
        stream.removeTrack(track);
        track.stop();
      }
      stream.addTrack(virtualMic.stream.getAudioTracks()[0].clone());
    }
    return stream;
  };

  // Resume Web Audio on a genuine browser gesture.
  document.addEventListener("pointerdown", () => {
    if (ctx.state !== "running") void ctx.resume();
  }, {capture: true});

  let remote = null;
  let source = null;
  let analyser = null;
  let monitor = null;
  let greeting = {first: null, last: null};
  let turn = null;
  let recorder = null;
  let chunks = [];
  let recorderDone = null;
  let recorderError = null;
  const peers = [];
  const errors = [];
  const RMS_THRESHOLD = 0.006;
  const WAIT_SILENCE_MS = 1800;

  function observeTrack(event) {
    if (event.track.kind !== "audio" || remote) return;
    remote = new MediaStream([event.track]);
    source = ctx.createMediaStreamSource(remote);
    analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    const muted = ctx.createGain();
    muted.gain.value = 0;
    source.connect(analyser);
    analyser.connect(muted);
    muted.connect(ctx.destination);
    const data = new Float32Array(analyser.fftSize);

    monitor = setInterval(() => {
      analyser.getFloatTimeDomainData(data);
      let energy = 0;
      for (const value of data) energy += value * value;
      const rms = Math.sqrt(energy / data.length);
      if (rms < RMS_THRESHOLD) return;
      const now = performance.now();
      if (turn) {
        if (turn.questionEnd === null || now < turn.questionEnd) return;
        if (turn.first === null) turn.first = now;
        turn.last = now;
        turn.maxRms = Math.max(turn.maxRms, rms);
      } else {
        if (greeting.first === null) greeting.first = now;
        greeting.last = now;
      }
    }, 20);
  }

  // Observe native WebRTC tracks, without changing signalling or media received
  // from the server. Preserve the original peer connection prototype.
  window.RTCPeerConnection = new Proxy(NativeRTC, {
    construct(target, args, newTarget) {
      const pc = Reflect.construct(target, args, newTarget);
      peers.push(pc);
      pc.addEventListener("track", observeTrack);
      return pc;
    }
  });

  const snapshot = () => ({
    contextState: ctx.state,
    remoteTrack: Boolean(remote),
    micTrackState: virtualMic.stream.getAudioTracks()[0].readyState,
    greetingHeard: greeting.first !== null,
    greetingFinished: greeting.last !== null &&
      performance.now() - greeting.last >= WAIT_SILENCE_MS,
    responseHeard: Boolean(turn && turn.questionEnd !== null &&
      turn.first !== null && turn.first >= turn.questionEnd),
    questionEnded: Boolean(turn && turn.questionEnd !== null),
    responseFinished: Boolean(turn && turn.questionEnd !== null &&
      turn.first !== null && turn.first >= turn.questionEnd &&
      turn.last !== null && turn.last >= turn.questionEnd &&
      performance.now() - turn.last >= WAIT_SILENCE_MS),
    peers: peers.map(pc => ({
      connectionState: pc.connectionState,
      iceConnectionState: pc.iceConnectionState,
      signalingState: pc.signalingState,
      senders: pc.getSenders().map(s => s.track?.kind || null)
    })),
    errors: [...errors],
    recorderError
  });

  async function startQuestion(wavBase64) {
    if (!remote) throw new Error("No remote WebRTC audio track.");
    if (turn) throw new Error("This smoke test supports only one question per session.");
    if (ctx.state !== "running") await ctx.resume();
    const bytes = Uint8Array.from(atob(wavBase64), c => c.charCodeAt(0));
    const buffer = await ctx.decodeAudioData(bytes.buffer);
    const clip = ctx.createBufferSource();
    clip.buffer = buffer;
    clip.connect(virtualMic);

    chunks = [];
    const options = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
      ? {mimeType: "audio/webm;codecs=opus"} : {};
    recorder = new MediaRecorder(remote, options);
    recorderDone = new Promise(resolve => {
      recorder.addEventListener("stop", resolve, {once:true});
    });
    recorder.addEventListener("dataavailable", e => {
      if (e.data.size > 0) chunks.push(e.data);
    });
    recorder.addEventListener("error", e => {
      recorderError = String(e.error || e);
    });
    recorder.start(250);

    turn = {
      audioDurationMs: buffer.duration * 1000,
      questionStart: null,
      questionEnd: null,
      first: null,
      last: null,
      maxRms: 0
    };
    const startAt = ctx.currentTime + 0.10;
    turn.questionStart = performance.now() + (startAt - ctx.currentTime) * 1000;
    // Use scheduled Web Audio buffer end, not when Playwright issued its command.
    const end = turn.questionStart + buffer.duration * 1000;
    clip.onended = () => {
      turn.questionEnd = end;
      clip.disconnect();
    };
    clip.start(startAt);
    return {audioDurationMs: turn.audioDurationMs};
  }

  async function stopRecording() {
    if (!recorder) return null;
    if (recorder.state !== "inactive") recorder.stop();
    await Promise.race([
      recorderDone,
      new Promise((_, reject) => setTimeout(
        () => reject(new Error("MediaRecorder stop timed out")), 10000))
    ]);
    const blob = new Blob(chunks, {type: recorder.mimeType || "audio/webm"});
    const base64 = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(",")[1]);
      reader.onerror = reject;
      reader.readAsDataURL(blob);
    });
    return {
      base64,
      mimeType: blob.type,
      bytes: blob.size,
      timing: turn ? {
        inputAudioDurationMs: turn.audioDurationMs,
        firstRemoteAudioAfterFixtureEndMs:
          turn.first !== null && turn.questionEnd !== null ?
          Math.round(turn.first - turn.questionEnd) : null,
        lastRemoteAudioAfterFixtureEndMs:
          turn.last !== null && turn.questionEnd !== null ?
          Math.round(turn.last - turn.questionEnd) : null,
        maxRms: turn.maxRms
      } : null
    };
  }

  window.__voiceE2E = {snapshot, startQuestion, stopRecording};
})();
