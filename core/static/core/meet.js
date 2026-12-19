/* Artibook Meetings — group video calls (WebRTC mesh).
 *
 * Every participant connects directly to every other participant.
 * Whoever joins last sends the offers, so two people never call each other at the same time.
 * Each connection always has one audio and one video slot, so turning the camera on/off or
 * sharing the screen just swaps the track in that slot — no renegotiation needed.
 */
(function () {
  "use strict";
  var root = document.getElementById("meet");
  var CODE = root.dataset.code, IS_HOST = root.dataset.host === "1";
  var API = "/meet/" + CODE + "/api/";
  var CSRF = root.querySelector("input[name=csrfmiddlewaretoken]").value;
  var ICE = { iceServers: [{ urls: "stun:stun.l.google.com:19302" }, { urls: "stun:stun1.l.google.com:19302" }] };
  var $ = function (id) { return document.getElementById(id); };

  var local = null;            // camera + mic stream
  var screen = null;           // screen share stream
  var micOn = true, camOn = true, handUp = false;
  var me = null;               // my peer key
  var peers = {};              // key -> {pc, tile, video, stream, pendingIce, name}
  var lastSignal = 0, lastChat = 0, pollTimer = null, polling = false, joinedAt = 0;
  var ended = root.dataset.ended === "1";
  var PREF = { muted: root.dataset.joinMuted === "1", camOff: root.dataset.joinCamOff === "1",
               hd: root.dataset.hd !== "0", noise: root.dataset.noise !== "0", sound: root.dataset.sound !== "0" };

  // ---------- helpers ----------
  function post(path, data, keepalive) {
    return fetch(API + path, {
      method: "POST", credentials: "same-origin", keepalive: !!keepalive,
      headers: { "Content-Type": "application/json", "X-CSRFToken": CSRF },
      body: JSON.stringify(data || {})
    }).then(function (r) { return r.ok ? r.json() : Promise.reject(r.status); });
  }
  function toast(text) {
    var t = $("toast"); t.textContent = text; t.hidden = false;
    t.classList.remove("show"); void t.offsetWidth; t.classList.add("show");
    clearTimeout(toast.t); toast.t = setTimeout(function () { t.hidden = true; }, 2600);
  }
  function esc(s) { var d = document.createElement("div"); d.textContent = s; return d.innerHTML; }
  function setToggle(btn, off) { btn.classList.toggle("off", off); btn.setAttribute("aria-pressed", off); }

  // copy invite link (several buttons)
  document.querySelectorAll("[data-copy-link]").forEach(function (b) {
    b.addEventListener("click", function () {
      var link = root.dataset.link;
      (navigator.clipboard ? navigator.clipboard.writeText(link) : Promise.reject())
        .then(function () { toast("Invite link copied"); })
        .catch(function () { $("link-input") && $("link-input").select(); toast(link); });
    });
  });

  // ---------- lobby ----------
  var localSeq = 0, localReady = Promise.resolve();
  function startLocal() {
    var mine = ++localSeq;           // only the newest attempt is allowed to change `local`
    if (!navigator.mediaDevices) {
      $("lobby-msg").textContent = "Camera needs http://127.0.0.1:8000, localhost or https. You can still join to listen and chat.";
      return localReady = Promise.resolve();
    }
    $("join-btn").disabled = true; $("join-btn").textContent = "Starting camera…";
    localReady = navigator.mediaDevices.getUserMedia({
      video: PREF.hd ? { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: "user" }
                     : { width: { ideal: 640 }, height: { ideal: 360 }, facingMode: "user" },
      audio: { echoCancellation: true, noiseSuppression: PREF.noise, autoGainControl: true }
    }).catch(function () {
      return navigator.mediaDevices.getUserMedia({ audio: true }).catch(function () { return null; });
    }).then(function (s) {
      if (mine !== localSeq) { if (s) s.getTracks().forEach(function (t) { t.stop(); }); return; }
      if (local && local !== s) local.getTracks().forEach(function (t) { t.stop(); });
      local = s;
      if (!s) { $("lobby-msg").hidden = false; $("lobby-msg").textContent = "No camera or microphone found. You can still join to watch and chat."; camOn = micOn = false; }
      else {
        micOn = s.getAudioTracks().length > 0 && !PREF.muted;    // your Settings > Meetings choices
        camOn = s.getVideoTracks().length > 0 && !PREF.camOff;
        $("lobby-video").srcObject = s;
        $("lobby-msg").hidden = true;
        if (!s.getVideoTracks().length) { camOn = false; $("lobby-msg").hidden = false; $("lobby-msg").textContent = "No camera found — joining with audio only."; }
      }
      if (me) pushLocalTracks();     // camera arrived after joining: send it to everyone now
      refreshSelf();
    }).then(function () {
      if (mine === localSeq) { $("join-btn").disabled = false; $("join-btn").textContent = "Join now"; }
    });
    return localReady;
  }
  function pushLocalTracks() {
    Object.keys(peers).forEach(function (k) {
      peers[k].pc.getTransceivers().forEach(function (t) {
        var tr = currentTrack(t.receiver.track.kind);
        if (tr && t.sender.track !== tr) t.sender.replaceTrack(tr).catch(function () {});
      });
    });
    $("me-video").srcObject = screen || local;
  }
  function refreshSelf() {
    [$("lobby-tile"), $("tile-me")].forEach(function (t) { t.classList.toggle("cam-off", !camOn || !local || !local.getVideoTracks().length) ; });
    if (screen) $("tile-me").classList.remove("cam-off");
    $("tile-me").querySelector(".mic-off-ico").hidden = micOn;
    setToggle($("lobby-mic"), !micOn); setToggle($("btn-mic"), !micOn);
    setToggle($("lobby-cam"), !camOn); setToggle($("btn-cam"), !camOn);
    if (local) {
      local.getAudioTracks().forEach(function (t) { t.enabled = micOn; });
      local.getVideoTracks().forEach(function (t) { t.enabled = camOn; });
    }
  }
  function toggleMic() { if (!local || !local.getAudioTracks().length) { toast("No microphone available"); return; } micOn = !micOn; refreshSelf(); }
  function toggleCam() { if (!local || !local.getVideoTracks().length) { toast("No camera available"); return; } camOn = !camOn; refreshSelf(); }
  $("lobby-mic").addEventListener("click", toggleMic);
  $("lobby-cam").addEventListener("click", toggleCam);
  $("btn-mic").addEventListener("click", toggleMic);
  $("btn-cam").addEventListener("click", toggleCam);

  if (!ended) startLocal();

  // ---------- join / leave ----------
  $("join-btn").addEventListener("click", join);
  $("rejoin").addEventListener("click", function () { startLocal().then(join); });

  function join() {
    var btn = $("join-btn"); btn.disabled = true; btn.textContent = "Joining…";
    localReady.then(function () { return post("join/", { mic: micOn, cam: camOn }); }).then(function (d) {
      btn.disabled = false; btn.textContent = "Join now";
      if (d.ended) return showAfter(true);
      if (d.full) { toast("This meeting is full"); return; }
      me = d.peer; lastSignal = 0; lastChat = 0;
      $("lobby").hidden = true; $("after").hidden = true; $("call").hidden = false;
      $("me-video").srcObject = local;
      refreshSelf();
      joinedAt = Date.now(); tickTimer();
      d.peers.forEach(function (key) { connect(key, true); });
      pollTimer = setInterval(poll, 1000); poll();
    }).catch(function () { btn.disabled = false; btn.textContent = "Join now"; toast("Couldn't join. Check your connection."); });
  }

  function leave(sendLeave) {
    clearInterval(pollTimer); pollTimer = null;
    if (sendLeave !== false && me) post("leave/", { peer: me }, true).catch(function () {});
    Object.keys(peers).forEach(removePeer);
    stopScreen(true);
    if (local) local.getTracks().forEach(function (t) { t.stop(); });
    local = null; me = null;
  }
  $("btn-leave").addEventListener("click", function () { leave(); showAfter(false); });
  if ($("btn-end")) $("btn-end").addEventListener("click", function () {
    if (!confirm("End this meeting for everyone?")) return;
    fetch("/meet/" + CODE + "/end/", { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": CSRF, "X-Requested-With": "fetch" } })
      .then(function () { leave(); showAfter(true); });
  });
  addEventListener("pagehide", function () { if (me) post("leave/", { peer: me }, true).catch(function () {}); });

  function showAfter(isEnded) {
    $("call").hidden = true; $("lobby").hidden = true; $("after").hidden = false;
    $("after-title").textContent = isEnded ? "This meeting has ended" : "You left the meeting";
    $("after-text").textContent = isEnded ? "The host ended this meeting." : "Want to go back in?";
    $("rejoin").hidden = !!isEnded;
    if (isEnded) { ended = true; leave(false); }
  }

  function tickTimer() {
    if (!me) return;
    var s = Math.floor((Date.now() - joinedAt) / 1000);
    $("call-timer").textContent = String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0");
    setTimeout(tickTimer, 1000);
  }

  // ---------- peer connections ----------
  function currentTrack(kind) {
    if (kind === "video" && screen) return screen.getVideoTracks()[0];
    return local ? local.getTracks().filter(function (t) { return t.kind === kind; })[0] || null : null;
  }

  function makeTile(key, name) {
    var tile = document.createElement("div");
    tile.className = "tile-video cam-off joining";
    tile.innerHTML = '<video autoplay playsinline></video>' +
      '<div class="tile-avatar"><span>' + esc((name || "?")[0].toUpperCase()) + '</span></div>' +
      '<div class="tile-name"><span class="mic-off-ico" hidden>🔇</span><span class="nm">' + esc(name || "Joining…") + '</span></div>' +
      '<div class="tile-hand" hidden>✋</div><div class="tile-status">Connecting…</div>';
    $("grid").appendChild(tile);
    layout();
    return tile;
  }

  function ensurePeer(key, name) {
    var p = peers[key];
    if (p) return p;
    var pc = new RTCPeerConnection(ICE);
    var tile = makeTile(key, name);
    p = peers[key] = { pc: pc, tile: tile, video: tile.querySelector("video"), stream: new MediaStream(), pendingIce: [], name: name, born: Date.now() };
    p.video.srcObject = p.stream;
    pc.ontrack = function (e) {
      p.stream.addTrack(e.track);
      e.track.onunmute = function () { p.video.play().catch(function () {}); };
      if (e.track.kind === "audio") watchVoice(p);
    };
    pc.onicecandidate = function (e) {
      if (e.candidate && me) post("signal/", { from: me, to: key, kind: "ice", payload: e.candidate.toJSON() }).catch(function () {});
    };
    pc.onconnectionstatechange = function () {
      var st = pc.connectionState;
      tile.classList.toggle("joining", st !== "connected");
      tile.querySelector(".tile-status").textContent = st === "failed" ? "Connection failed" : "Connecting…";
      if (st === "failed") { removePeer(key); }
    };
    return p;
  }

  function connect(key, initiator) {
    var p = ensurePeer(key);
    if (!initiator) return p;
    ["audio", "video"].forEach(function (kind) {
      var tr = currentTrack(kind);
      p.pc.addTransceiver(tr || kind, { direction: "sendrecv" });
    });
    p.pc.createOffer()
      .then(function (o) { return p.pc.setLocalDescription(o); })
      .then(function () { return post("signal/", { from: me, to: key, kind: "offer", payload: { type: "offer", sdp: p.pc.localDescription.sdp } }); })
      .catch(function () {});
    return p;
  }

  function onSignal(s) {
    var p;
    if (s.kind === "offer") {
      if (peers[s.from]) removePeer(s.from);          // they rejoined: start fresh
      p = ensurePeer(s.from);
      p.pc.setRemoteDescription(s.payload).then(function () {
        p.pc.getTransceivers().forEach(function (t) {
          var kind = t.receiver.track.kind, tr = currentTrack(kind);
          t.direction = "sendrecv";
          if (tr) t.sender.replaceTrack(tr);
        });
        p.pendingIce.splice(0).forEach(function (c) { p.pc.addIceCandidate(c).catch(function () {}); });
        return p.pc.createAnswer();
      }).then(function (a) { return p.pc.setLocalDescription(a); })
        .then(function () { return post("signal/", { from: me, to: s.from, kind: "answer", payload: { type: "answer", sdp: p.pc.localDescription.sdp } }); })
        .catch(function () {});
    } else if (s.kind === "answer" && (p = peers[s.from])) {
      p.pc.setRemoteDescription(s.payload).then(function () {
        p.pendingIce.splice(0).forEach(function (c) { p.pc.addIceCandidate(c).catch(function () {}); });
      }).catch(function () {});
    } else if (s.kind === "ice" && (p = peers[s.from])) {
      if (p.pc.remoteDescription) p.pc.addIceCandidate(s.payload).catch(function () {});
      else p.pendingIce.push(s.payload);
    }
  }

  function removePeer(key) {
    var p = peers[key];
    if (!p) return;
    try { p.pc.close(); } catch (e) {}
    if (p.voice) clearInterval(p.voice);
    p.tile.classList.add("leaving");
    setTimeout(function () { p.tile.remove(); layout(); }, 250);
    delete peers[key];
  }

  function swapVideoTrack() {
    var tr = currentTrack("video");
    Object.keys(peers).forEach(function (k) {
      peers[k].pc.getTransceivers().forEach(function (t) {
        if (t.receiver.track.kind === "video") t.sender.replaceTrack(tr).catch(function () {});
      });
    });
    $("me-video").srcObject = screen || local;
    $("tile-me").classList.toggle("sharing", !!screen);
    refreshSelf();
  }

  // ---------- screen share ----------
  $("btn-share").addEventListener("click", function () {
    if (screen) return stopScreen();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) { toast("Screen sharing isn't supported in this browser"); return; }
    navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 24 } }).then(function (s) {
      screen = s;
      s.getVideoTracks()[0].addEventListener("ended", function () { stopScreen(); });
      setToggle($("btn-share"), true); $("btn-share").classList.add("active");
      swapVideoTrack();
      toast("You're sharing your screen");
    }).catch(function () {});
  });
  function stopScreen(silent) {
    if (!screen) return;
    screen.getTracks().forEach(function (t) { t.stop(); });
    screen = null;
    setToggle($("btn-share"), false); $("btn-share").classList.remove("active");
    if (!silent) { swapVideoTrack(); toast("Screen sharing stopped"); }
  }

  // ---------- raise hand ----------
  $("btn-hand").addEventListener("click", function () {
    handUp = !handUp;
    $("btn-hand").classList.toggle("active", handUp); $("btn-hand").setAttribute("aria-pressed", handUp);
    $("tile-me").querySelector(".tile-hand").hidden = !handUp;
    if (handUp) toast("Hand raised ✋");
  });

  // ---------- who's talking ----------
  var audioCtx = null;
  function watchVoice(p) {
    try {
      audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
      var src = audioCtx.createMediaStreamSource(new MediaStream(p.stream.getAudioTracks()));
      var an = audioCtx.createAnalyser(); an.fftSize = 512; src.connect(an);
      var buf = new Uint8Array(an.frequencyBinCount);
      p.voice = setInterval(function () {
        an.getByteFrequencyData(buf);
        var sum = 0; for (var i = 0; i < buf.length; i++) sum += buf[i];
        p.tile.classList.toggle("speaking", sum / buf.length > 18);
      }, 200);
    } catch (e) {}
  }

  // ---------- polling ----------
  var seen = {};
  function poll() {
    if (polling || !me) return;
    polling = true;
    var q = "?peer=" + me + "&after=" + lastSignal + "&chat_after=" + lastChat +
      "&mic=" + (micOn ? 1 : 0) + "&cam=" + (camOn || screen ? 1 : 0) + "&share=" + (screen ? 1 : 0) + "&hand=" + (handUp ? 1 : 0);
    fetch(API + "poll/" + q, { credentials: "same-origin" })
      .then(function (r) { if (r.status === 404) throw "gone"; return r.json(); })
      .then(function (d) {
        if (d.ended) { showAfter(true); return; }
        d.signals.forEach(function (s) { lastSignal = Math.max(lastSignal, s.id); onSignal(s); });
        var present = {};
        d.peers.forEach(function (info) {
          present[info.key] = true;
          var p = peers[info.key];
          if (!p) return;              // they will call us (or we already called them)
          if (!seen[info.key]) { seen[info.key] = true; toast(info.name + " joined"); chime(true); }
          p.name = info.name;
          p.tile.querySelector(".nm").textContent = info.name + (info.host ? " · host" : "") + (info.share ? " · presenting" : "");
          p.tile.querySelector(".tile-avatar span").textContent = info.name[0].toUpperCase();
          p.tile.querySelector(".mic-off-ico").hidden = info.mic;
          p.tile.querySelector(".tile-hand").hidden = !info.hand;
          p.tile.classList.toggle("cam-off", !info.cam);
          p.tile.classList.toggle("sharing", info.share);
        });
        Object.keys(peers).forEach(function (k) {
          // drop people who left (give brand-new connections a few seconds to show up in the list)
          var st = peers[k].pc.connectionState, young = Date.now() - peers[k].born < 10000;
          if (!present[k] && !((st === "new" || st === "connecting") && young)) {
            toast((peers[k].name || "Someone") + " left"); chime(false); removePeer(k);
          }
        });
        renderPeople(d.peers);
        d.chat.forEach(function (m) { lastChat = Math.max(lastChat, m.id); addChat(m); });
      })
      .catch(function (e) { if (e === "gone") { leave(false); showAfter(false); } })
      .then(function () { polling = false; });
  }

  // soft two-note chime when people join (up) or leave (down)
  function chime(up) {
    if (!PREF.sound) return;
    try {
      audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)();
      [0, 0.12].forEach(function (delay, i) {
        var o = audioCtx.createOscillator(), g = audioCtx.createGain(), t = audioCtx.currentTime + delay;
        o.frequency.value = (up ? [660, 880] : [880, 660])[i];
        g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.08, t + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.25);
        o.connect(g); g.connect(audioCtx.destination); o.start(t); o.stop(t + 0.3);
      });
    } catch (e) {}
  }

  // ---------- layout ----------
  function layout() {
    var n = $("grid").children.length;
    $("grid").dataset.count = Math.min(n, 9);
    $("people-count").textContent = n;
  }
  function renderPeople(list) {
    var html = '<div class="person-row"><span class="avatar sm">' + esc(root.dataset.me[0].toUpperCase()) + '</span><span class="grow strong">' +
      esc(root.dataset.me) + ' (you)' + (IS_HOST ? ' · host' : '') + '</span>' + (micOn ? '' : '🔇') + (handUp ? ' ✋' : '') + '</div>';
    list.forEach(function (p) {
      html += '<div class="person-row"><span class="avatar sm">' + esc(p.name[0].toUpperCase()) + '</span><span class="grow strong">' +
        esc(p.name) + (p.host ? ' · host' : '') + '</span>' + (p.mic ? '' : '🔇') + (p.hand ? ' ✋' : '') + '</div>';
    });
    $("people-list").innerHTML = html;
  }

  // ---------- side panel: chat + people ----------
  var panel = $("panel");
  function openPanel(tab) {
    panel.hidden = false;
    document.querySelectorAll(".panel-tabs [data-tab]").forEach(function (b) { b.classList.toggle("active", b.dataset.tab === tab); });
    document.querySelectorAll(".panel-body").forEach(function (p) { p.hidden = p.dataset.pane !== tab; });
    if (tab === "chat") { $("chat-dot").hidden = true; $("meet-chat-input").focus(); }
  }
  $("btn-chat").addEventListener("click", function () {
    var chatOpen = !panel.hidden && !panel.querySelector("[data-pane=chat]").hidden;
    if (chatOpen) panel.hidden = true; else openPanel("chat");
  });
  $("btn-people").addEventListener("click", function () { openPanel("people"); });
  $("panel-close").addEventListener("click", function () { panel.hidden = true; });
  document.querySelectorAll(".panel-tabs [data-tab]").forEach(function (b) { b.addEventListener("click", function () { openPanel(b.dataset.tab); }); });

  function addChat(m) {
    var div = document.createElement("div");
    div.className = "chat-msg new";
    div.innerHTML = "<b>" + esc(m.user) + "</b> " + esc(m.body);
    $("meet-chat").appendChild(div);
    $("meet-chat").scrollTop = $("meet-chat").scrollHeight;
    if (panel.hidden || panel.querySelector('[data-pane=chat]').hidden) {
      $("chat-dot").hidden = false;
      if (m.user !== root.dataset.me) toast(m.user + ": " + m.body.slice(0, 60));
    }
  }
  $("meet-chat-form").addEventListener("submit", function (e) {
    e.preventDefault();
    var inp = $("meet-chat-input"), body = inp.value.trim();
    if (!body) return;
    inp.value = "";
    post("chat/", { body: body }).then(poll).catch(function () { inp.value = body; });
  });

  // keyboard shortcuts: M = mic, V = camera
  addEventListener("keydown", function (e) {
    if (!me || e.target.matches("input, textarea")) return;
    if (e.key === "m" || e.key === "M") toggleMic();
    if (e.key === "v" || e.key === "V") toggleCam();
  });
})();
