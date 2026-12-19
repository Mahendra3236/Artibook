/* Artibook Live — WebRTC broadcaster and viewer.
 *
 * Video travels browser-to-browser. The host's page opens one RTCPeerConnection per viewer.
 * Django only relays the handshake (hello / offer / answer / ice / bye) and the chat, which
 * both pages fetch about once a second from /live/<id>/api/poll/.
 */
(function () {
  "use strict";
  var root = document.getElementById("live");
  if (!root) return;

  var STREAM = root.dataset.stream;
  var IS_HOST = root.dataset.host === "1";
  var API = "/live/" + STREAM + "/api/";
  var CSRF = root.querySelector("input[name=csrfmiddlewaretoken]").value;
  var ICE = { iceServers: [{ urls: "stun:stun.l.google.com:19302" }, { urls: "stun:stun1.l.google.com:19302" }] };
  var SPARK = "::spark::";

  var video = document.getElementById("video");
  var stage = document.getElementById("stage");
  var state = document.getElementById("state");
  var lastSignal = 0;
  var lastChat = Number(JSON.parse(document.getElementById("last-chat").textContent || "0"));
  var ended = root.dataset.ended === "1";
  var polling = false;

  // ---------------- helpers ----------------
  function post(path, data, keepalive) {
    return fetch(API + path, {
      method: "POST", keepalive: !!keepalive, credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF },
      body: JSON.stringify(data || {})
    }).then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); });
  }
  function send(viewer, kind, payload) {
    return post("signal/", { viewer: viewer, kind: kind, payload: payload }).catch(function () {});
  }
  function showState(html) {
    if (!state) return;
    if (html === null) { state.hidden = true; return; }
    state.hidden = false; state.innerHTML = html;
  }
  function esc(s) { var d = document.createElement("div"); d.textContent = s; return d.innerHTML; }

  // ---------------- chat + sparks ----------------
  var chatList = document.getElementById("chat-list");
  var chatEmpty = document.getElementById("chat-empty");
  function addChat(m) {
    if (m.body === SPARK) { burstSpark(); return; }
    if (chatEmpty) chatEmpty.hidden = true;
    var div = document.createElement("div");
    div.className = "chat-msg new";
    div.innerHTML = "<b>" + esc(m.user) + "</b> " + esc(m.body);
    chatList.appendChild(div);
    while (chatList.children.length > 120) chatList.removeChild(chatList.children[1]);
    chatList.scrollTop = chatList.scrollHeight;
  }
  chatList.scrollTop = chatList.scrollHeight;
  var chatForm = document.getElementById("chat-form");
  if (chatForm) chatForm.addEventListener("submit", function (e) {
    e.preventDefault();
    var input = document.getElementById("chat-input");
    var body = input.value.trim();
    if (!body) return;
    input.value = "";
    post("chat/", { body: body }).then(poll).catch(function () { input.value = body; });
  });
  var sparkBtn = document.getElementById("send-spark");
  if (sparkBtn) sparkBtn.addEventListener("click", function () {
    burstSpark();
    sparkBtn.classList.remove("bursting"); void sparkBtn.offsetWidth; sparkBtn.classList.add("bursting");
    post("chat/", { body: SPARK }).catch(function () {});
  });
  var sparks = document.getElementById("sparks");
  function burstSpark() {
    var s = document.createElement("span");
    s.className = "fly-spark";
    s.style.left = (70 + Math.random() * 22) + "%";
    s.style.setProperty("--drift", (Math.random() * 60 - 30) + "px");
    s.style.setProperty("--hue", Math.floor(Math.random() * 360));
    s.textContent = "✦";
    sparks.appendChild(s);
    setTimeout(function () { s.remove(); }, 2600);
  }

  // ---------------- full screen ----------------
  document.getElementById("fullscreen").addEventListener("click", function () {
    if (document.fullscreenElement) document.exitFullscreen();
    else if (stage.requestFullscreen) stage.requestFullscreen();
  });

  // ---------------- polling ----------------
  var myViewerKey = null;
  function poll() {
    if (polling || ended) return Promise.resolve();
    polling = true;
    var q = "?after=" + lastSignal + "&chat_after=" + lastChat + (myViewerKey ? "&viewer=" + myViewerKey : "");
    return fetch(API + "poll/" + q, { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        d.signals.forEach(function (s) { lastSignal = Math.max(lastSignal, s.id); onSignal(s); });
        d.chat.forEach(function (m) { lastChat = Math.max(lastChat, m.id); addChat(m); });
        document.getElementById("watching").textContent = d.watching;
        if (d.ended) onEnded();
        else if (!IS_HOST && !d.live) showState('<div class="state-box"><div class="spinner"></div><p>The host seems to be offline. Waiting for them to come back…</p></div>');
      })
      .catch(function () {})
      .then(function () { polling = false; });
  }
  setInterval(poll, 1000);

  function onEnded() {
    if (ended) return;
    ended = true;
    var badge = document.getElementById("live-badge");
    if (badge) badge.hidden = true;
    if (IS_HOST) return;
    if (viewerPc) viewerPc.close();
    video.srcObject = null;
    showState('<div class="state-box"><h2>This live has ended</h2><p class="muted">Thanks for watching.</p><a class="btn" href="/live/">See who\'s live</a></div>');
    if (chatForm) chatForm.remove();
  }

  var onSignal = IS_HOST ? hostSignal : viewerSignal;

  // =========================================================
  //  HOST
  // =========================================================
  var media = null;          // the MediaStream being broadcast
  var source = null;         // "camera" | "screen"
  var peers = {};            // viewerKey -> RTCPeerConnection
  var waiting = [];          // viewers who said hello before the camera was on

  function getMedia(kind) {
    if (kind === "screen") {
      return navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 30 }, audio: true }).then(function (screen) {
        // add the microphone so viewers hear you talk over your screen
        return navigator.mediaDevices.getUserMedia({ audio: true }).then(function (mic) {
          if (!screen.getAudioTracks().length) screen.addTrack(mic.getAudioTracks()[0]);
          return screen;
        }).catch(function () { return screen; });
      });
    }
    return navigator.mediaDevices.getUserMedia({
      video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: "user" },
      audio: { echoCancellation: true, noiseSuppression: true }
    });
  }

  function startBroadcast(kind) {
    var err = document.getElementById("media-error");
    if (!navigator.mediaDevices) {
      err.hidden = false;
      err.textContent = "Your browser blocks the camera on this address. Open Artibook at http://127.0.0.1:8000 or over https.";
      return;
    }
    getMedia(kind).then(function (m) {
      var old = media;
      media = m; source = kind;
      video.srcObject = m;
      video.classList.toggle("mirror", kind === "camera");
      showState(null);
      document.getElementById("studio-bar").hidden = false;
      stage.classList.add("on-air");
      // when the user stops sharing from the browser's own "Stop sharing" bar
      m.getVideoTracks()[0].addEventListener("ended", function () { if (media === m && source === "screen") startBroadcast("camera"); });
      if (old) {
        // switching source: swap tracks on every open connection, no reconnect needed
        Object.keys(peers).forEach(function (k) {
          peers[k].getSenders().forEach(function (s) {
            var t = s.track && m.getTracks().filter(function (x) { return x.kind === s.track.kind; })[0];
            if (t) s.replaceTrack(t);
          });
        });
        old.getTracks().forEach(function (t) { t.stop(); });
        applyToggles();
      } else {
        waiting.splice(0).forEach(connectViewer);
      }
    }).catch(function (e) {
      err.hidden = false;
      err.textContent = e && e.name === "NotAllowedError"
        ? "Permission was denied. Allow camera/screen access in your browser and try again."
        : "Couldn't start " + kind + ": " + (e && e.message ? e.message : e);
    });
  }

  function connectViewer(key) {
    if (!media) { if (waiting.indexOf(key) < 0) waiting.push(key); return; }
    if (peers[key]) peers[key].close();
    var pc = new RTCPeerConnection(ICE);
    peers[key] = pc;
    media.getTracks().forEach(function (t) { pc.addTrack(t, media); });
    pc.onicecandidate = function (e) { if (e.candidate) send(key, "ice", e.candidate.toJSON()); };
    pc.onconnectionstatechange = function () {
      if (pc.connectionState === "failed" || pc.connectionState === "closed") {
        pc.close(); if (peers[key] === pc) delete peers[key];
      }
    };
    pc.createOffer()
      .then(function (o) { return pc.setLocalDescription(o); })
      .then(function () { send(key, "offer", { type: pc.localDescription.type, sdp: pc.localDescription.sdp }); });
  }

  function hostSignal(s) {
    var pc = peers[s.viewer];
    if (s.kind === "hello") connectViewer(s.viewer);
    else if (s.kind === "answer" && pc) pc.setRemoteDescription(s.payload).catch(function () {});
    else if (s.kind === "ice" && pc) pc.addIceCandidate(s.payload).catch(function () {});
    else if (s.kind === "bye") {
      if (pc) { pc.close(); delete peers[s.viewer]; }
      waiting = waiting.filter(function (k) { return k !== s.viewer; });
    }
  }

  var micOff = false, camOff = false;
  function applyToggles() {
    if (!media) return;
    media.getAudioTracks().forEach(function (t) { t.enabled = !micOff; });
    media.getVideoTracks().forEach(function (t) { t.enabled = !camOff; });
  }
  function toggleBtn(id, get, set) {
    var b = document.getElementById(id);
    if (!b) return;
    b.addEventListener("click", function () {
      set(!get());
      b.classList.toggle("off", get());
      b.setAttribute("aria-pressed", get());
      applyToggles();
    });
  }

  if (IS_HOST && !ended) {
    document.getElementById("use-camera").addEventListener("click", function () { startBroadcast("camera"); });
    document.getElementById("use-screen").addEventListener("click", function () { startBroadcast("screen"); });
    toggleBtn("toggle-mic", function () { return micOff; }, function (v) { micOff = v; });
    toggleBtn("toggle-cam", function () { return camOff; }, function (v) { camOff = v; stage.classList.toggle("cam-off", v); });
    document.getElementById("switch-source").addEventListener("click", function () {
      startBroadcast(source === "screen" ? "camera" : "screen");
    });
    addEventListener("beforeunload", function (e) {
      if (media) { e.preventDefault(); e.returnValue = ""; }
    });
    poll();
  }

  // =========================================================
  //  VIEWER
  // =========================================================
  var viewerPc = null;
  var pendingIce = [];
  var retryTimer = null;

  function join() {
    if (ended) return;
    post("join/", {}).then(function (d) {
      if (d.ended) { onEnded(); return; }
      myViewerKey = d.viewer;
      lastSignal = 0;
      poll();
    }).catch(function () { setTimeout(join, 3000); });
  }

  function viewerSignal(s) {
    if (s.viewer !== myViewerKey) return;
    if (s.kind === "offer") {
      if (viewerPc) viewerPc.close();
      pendingIce = [];
      var pc = viewerPc = new RTCPeerConnection(ICE);
      pc.ontrack = function (e) {
        if (video.srcObject !== e.streams[0]) {
          video.srcObject = e.streams[0];
          video.muted = false;
          video.play().catch(function () {
            // autoplay with sound was blocked: play muted and offer an unmute button
            video.muted = true; video.play();
            document.getElementById("unmute").hidden = false;
          });
        }
        showState(null);
        stage.classList.add("on-air");
      };
      pc.onicecandidate = function (e) { if (e.candidate) send(myViewerKey, "ice", e.candidate.toJSON()); };
      pc.onconnectionstatechange = function () {
        if (pc !== viewerPc) return;
        if (pc.connectionState === "failed") reconnect();
        if (pc.connectionState === "disconnected") {
          clearTimeout(retryTimer);
          retryTimer = setTimeout(function () { if (pc.connectionState !== "connected") reconnect(); }, 6000);
        }
      };
      pc.setRemoteDescription(s.payload)
        .then(function () { pendingIce.splice(0).forEach(function (c) { pc.addIceCandidate(c).catch(function () {}); }); })
        .then(function () { return pc.createAnswer(); })
        .then(function (a) { return pc.setLocalDescription(a); })
        .then(function () { send(myViewerKey, "answer", { type: pc.localDescription.type, sdp: pc.localDescription.sdp }); });
    } else if (s.kind === "ice") {
      if (viewerPc && viewerPc.remoteDescription) viewerPc.addIceCandidate(s.payload).catch(function () {});
      else pendingIce.push(s.payload);
    }
  }

  function reconnect() {
    if (ended) return;
    if (viewerPc) { viewerPc.close(); viewerPc = null; }
    stage.classList.remove("on-air");
    showState('<div class="state-box"><div class="spinner"></div><p>Reconnecting…</p></div>');
    if (myViewerKey) send(myViewerKey, "bye", null);
    myViewerKey = null;
    setTimeout(join, 1500);
  }

  if (!IS_HOST && !ended) {
    document.getElementById("unmute").addEventListener("click", function () {
      video.muted = false; video.play(); this.hidden = true;
    });
    addEventListener("pagehide", function () {
      if (myViewerKey) post("signal/", { viewer: myViewerKey, kind: "bye", payload: null }, true).catch(function () {});
    });
    // if the host's camera isn't on yet, tell the viewer what's happening
    setTimeout(function () {
      if (!viewerPc && !ended) showState('<div class="state-box"><div class="spinner"></div><p>Waiting for the host to turn on their camera…</p></div>');
    }, 4000);
    join();
  }
})();
