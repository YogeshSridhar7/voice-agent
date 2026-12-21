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
  let callStartAt = null;
  let activeTurn = null;
  let recorder = null;
  let recorderDone = null;
  let recorderError = null;
  let chunks = [];
  const turns = [];
  const userTranscriptions = [];
  const observedChannels = new WeakSet();
  const peers = [];
  const errors = [];
  const RMS_THRESHOLD = 0.006;
  const WAIT_SILENCE_MS = 1800;

  function observeDataChannel(channel) {
    if (observedChannels.has(channel)) return channel;
    observedChannels.add(channel);
    channel.addEventListener("message", event => {
      if (typeof event.data !== "string") return;
      try {
        const message = JSON.parse(event.data);
        if (message.label !== "rtvi-ai" || message.type !== "user-input") return;
        if (message.data?.input_type !== "transcription" ||
            message.data?.final !== true ||
            typeof message.data?.text !== "string") return;
        userTranscriptions.push({
          text: message.data.text,
          receivedAt: performance.now()
        });
      } catch (error) {
        errors.push(`RTVI data-channel message: ${String(error)}`);
      }
    });
    return channel;
  }

  const nativeCreateDataChannel = NativeRTC.prototype.createDataChannel;
  NativeRTC.prototype.createDataChannel = function(...args) {
    return observeDataChannel(Reflect.apply(nativeCreateDataChannel, this, args));
  };

  function responseFinished(turn) {
    return Boolean(turn && turn.questionEndAt !== null &&
      turn.firstRemoteAudioAt !== null && turn.lastRemoteAudioAt !== null &&
      performance.now() - turn.lastRemoteAudioAt >= WAIT_SILENCE_MS);
  }

  function relativeToCallStart(timestamp) {
    if (timestamp === null || callStartAt === null) return null;
    return Math.max(0, Math.round(timestamp - callStartAt));
  }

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
      if (activeTurn) {
        if (activeTurn.questionEndAt === null || now < activeTurn.questionEndAt) return;
        if (activeTurn.firstRemoteAudioAt === null) activeTurn.firstRemoteAudioAt = now;
        activeTurn.lastRemoteAudioAt = now;
        activeTurn.maxRms = Math.max(activeTurn.maxRms, rms);
      } else {
        if (greeting.first === null) greeting.first = now;
        greeting.last = now;
      }
    }, 20);
  }

  // Observe native WebRTC tracks and data without changing signalling or media.
  window.RTCPeerConnection = new Proxy(NativeRTC, {
    construct(target, args, newTarget) {
      const pc = Reflect.construct(target, args, newTarget);
      peers.push(pc);
      pc.addEventListener("track", observeTrack);
      pc.addEventListener("datachannel", event => observeDataChannel(event.channel));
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
    responseHeard: Boolean(activeTurn && activeTurn.questionEndAt !== null &&
      activeTurn.firstRemoteAudioAt !== null &&
      activeTurn.firstRemoteAudioAt >= activeTurn.questionEndAt),
    questionEnded: Boolean(activeTurn && activeTurn.questionEndAt !== null),
    responseFinished: responseFinished(activeTurn),
    turns: turns.map((turn, index) => ({
      index,
      questionEnded: turn.questionEndAt !== null,
      responseHeard: turn.firstRemoteAudioAt !== null,
      responseFinished: responseFinished(turn),
      userTranscriptions: userTranscriptions
        .slice(turn.transcriptionStartIndex)
        .map(event => event.text)
    })),
    peers: peers.map(pc => ({
      connectionState: pc.connectionState,
      iceConnectionState: pc.iceConnectionState,
      signalingState: pc.signalingState,
      senders: pc.getSenders().map(sender => sender.track?.kind || null)
    })),
    errors: [...errors],
    recorderError
  });

  async function startQuestion(wavBase64) {
    if (!remote) throw new Error("No remote WebRTC audio track.");
    if (activeTurn && !responseFinished(activeTurn)) {
      throw new Error("Wait for the current agent response before sending another turn.");
    }
    if (recorder && recorder.state !== "inactive") {
      throw new Error("Stop recording the current agent response before the next turn.");
    }
    if (ctx.state !== "running") await ctx.resume();

    const bytes = Uint8Array.from(atob(wavBase64), character => character.charCodeAt(0));
    const buffer = await ctx.decodeAudioData(bytes.buffer);
    const turn = {
      audioDurationMs: buffer.duration * 1000,
      questionStartAt: null,
      questionEndAt: null,
      firstRemoteAudioAt: null,
      lastRemoteAudioAt: null,
      recordingStartAt: null,
      maxRms: 0,
      transcriptionStartIndex: userTranscriptions.length
    };
    turns.push(turn);
    activeTurn = turn;

    chunks = [];
    recorderError = null;
    const options = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
      ? {mimeType: "audio/webm;codecs=opus"} : {};
    recorder = new MediaRecorder(remote, options);
    recorderDone = new Promise(resolve => {
      recorder.addEventListener("stop", resolve, {once: true});
    });
    recorder.addEventListener("dataavailable", event => {
      if (event.data.size > 0) chunks.push(event.data);
    });
    recorder.addEventListener("error", event => {
      recorderError = String(event.error || event);
    });
    recorder.start(250);
    turn.recordingStartAt = performance.now();

    const clip = ctx.createBufferSource();
    clip.buffer = buffer;
    clip.connect(virtualMic);
    const startAt = ctx.currentTime + 0.10;
    turn.questionStartAt = performance.now() + (startAt - ctx.currentTime) * 1000;
    // Use scheduled Web Audio buffer end, not when Playwright issued its command.
    const end = turn.questionStartAt + buffer.duration * 1000;
    clip.onended = () => {
      turn.questionEndAt = end;
      clip.disconnect();
    };
    clip.start(startAt);
    return {index: turns.length - 1, audioDurationMs: turn.audioDurationMs};
  }

  async function stopRecording() {
    if (!recorder) return null;
    const currentRecorder = recorder;
    if (currentRecorder.state !== "inactive") currentRecorder.stop();
    await Promise.race([
      recorderDone,
      new Promise((_, reject) => setTimeout(
        () => reject(new Error("MediaRecorder stop timed out")), 10000))
    ]);
    const blob = new Blob(chunks, {type: currentRecorder.mimeType || "audio/webm"});
    const base64 = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(",")[1]);
      reader.onerror = reject;
      reader.readAsDataURL(blob);
    });
    const turn = activeTurn;
    recorder = null;
    recorderDone = null;
    return {
      base64,
      mimeType: blob.type,
      bytes: blob.size,
      timing: turn ? {
        inputAudioDurationMs: turn.audioDurationMs,
        recordingStartMs: relativeToCallStart(turn.recordingStartAt),
        questionStartMs: relativeToCallStart(turn.questionStartAt),
        questionEndMs: relativeToCallStart(turn.questionEndAt),
        responseStartMs: relativeToCallStart(turn.firstRemoteAudioAt),
        responseEndMs: relativeToCallStart(turn.lastRemoteAudioAt),
        responseLatencyMs: turn.firstRemoteAudioAt !== null &&
          turn.questionEndAt !== null
          ? Math.round(turn.firstRemoteAudioAt - turn.questionEndAt) : null,
        maxRms: turn.maxRms
      } : null
    };
  }

  window.__voiceE2E = {
    snapshot,
    startQuestion,
    stopRecording,
    markCallStart: () => { callStartAt = performance.now(); }
  };
})();
