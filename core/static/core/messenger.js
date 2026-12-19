/* Artibook Messenger: live chat, edit/unsend, typing bubble, and Sent / Delivered / Seen status. */
(function () {
  "use strict";

  // ---- search the chat list (works on every Messages page) ----
  var search = document.getElementById("conv-search");
  if (search) search.addEventListener("input", function () {
    var q = search.value.toLowerCase().trim();
    document.querySelectorAll(".conv-item").forEach(function (a) { a.hidden = q && a.dataset.name.indexOf(q) < 0; });
  });

  var msgs = document.getElementById("msgs");
  if (!msgs) return;                                   // no chat open

  var conv = msgs.dataset.conv, last = Number(msgs.dataset.last) || 0;
  var meta = JSON.parse(document.getElementById("chat-meta").textContent);
  var status = JSON.parse(document.getElementById("chat-status").textContent);
  var serverNow = meta.now, isGroup = meta.group;
  var form = document.getElementById("composer"), input = document.getElementById("msg-input");
  var csrf = form.querySelector("input[name=csrfmiddlewaretoken]").value;
  var typingRow = document.getElementById("typing");
  var busy = false;

  function post(url, data) {
    var fd = new FormData();
    Object.keys(data || {}).forEach(function (k) { fd.append(k, data[k]); });
    return fetch(url, { method: "POST", body: fd, credentials: "same-origin",
      headers: { "X-CSRFToken": csrf, "X-Requested-With": "fetch" } });
  }
  function scrollDown(smooth) { msgs.scrollTo({ top: msgs.scrollHeight, behavior: smooth ? "smooth" : "auto" }); }
  function nearBottom() { return msgs.scrollHeight - msgs.scrollTop - msgs.clientHeight < 160; }
  function fromHtml(html) { var t = document.createElement("div"); t.innerHTML = html; return Array.from(t.children); }

  // ---------------- new / changed messages ----------------
  function addHtml(html, id) {
    if (!html) return;
    var hint = document.getElementById("first-hint"); if (hint) hint.remove();
    var stick = nearBottom();
    fromHtml(html).forEach(function (el) {
      if (msgs.querySelector('.msg-row[data-id="' + el.dataset.id + '"]')) return;
      el.classList.add("pop");
      msgs.insertBefore(el, typingRow);
    });
    last = Math.max(last, id || 0);
    regroup();
    refreshStatus();
    if (stick) scrollDown(true);
  }
  function removeRow(id) {
    var row = msgs.querySelector('.msg-row[data-id="' + id + '"]');
    if (!row) return;
    row.classList.add("unsending");
    setTimeout(function () { row.remove(); regroup(); refreshStatus(); }, 250);
  }
  function replaceMsg(html) {
    fromHtml(html).forEach(function (el) {
      var old = msgs.querySelector('.msg-row[data-id="' + el.dataset.id + '"]');
      if (!old || old.classList.contains("editing")) return;
      el.classList.add("flash-change");
      old.replaceWith(el);
    });
    regroup();
    refreshStatus();
  }

  // consecutive messages from the same person share one avatar and name
  function regroup() {
    var prev = null;
    msgs.querySelectorAll(".msg-row").forEach(function (row) {
      if (row.classList.contains("typing-row")) return;
      var same = prev && !row.classList.contains("system") && !prev.classList.contains("system") &&
                 row.dataset.sender === prev.dataset.sender;
      row.classList.toggle("cont", !!same);
      prev = row;
    });
  }

  // ---------------- status: ticks under my messages + "Seen" label ----------------
  function ago(msAgo) {
    var s = Math.max(0, Math.round(msAgo / 1000));
    if (s < 60) return "just now";
    if (s < 3600) return Math.floor(s / 60) + "m ago";
    if (s < 86400) return Math.floor(s / 3600) + "h ago";
    return Math.floor(s / 86400) + "d ago";
  }
  function stateOf(ts) {
    // DM: seen / delivered / sent.  Group: seen by everyone / delivered to everyone / sent.
    if (!status.length) return { state: "sent" };
    var seen = status.filter(function (o) { return o.read && o.read >= ts; });
    var got = status.filter(function (o) { return o.delivered && o.delivered >= ts; });
    if (seen.length === status.length) return { state: "seen", who: seen };
    if (seen.length) return { state: "delivered", who: seen, partial: true };
    if (got.length === status.length) return { state: "delivered" };
    return { state: "sent" };
  }
  function refreshStatus() {
    var mine = Array.from(msgs.querySelectorAll(".msg-row.me:not(.unsent)"));
    mine.forEach(function (row) {
      var st = stateOf(Number(row.dataset.ts)), ticks = row.querySelector(".ticks");
      if (!ticks) return;
      ticks.dataset.state = st.state;
      var label = st.state === "seen" ? "Seen" : st.state === "delivered" ? "Delivered" : "Sent";
      ticks.setAttribute("aria-label", label); ticks.title = label;
    });
    // one line of text under my newest message, like Instagram
    var old = msgs.querySelector(".seen-label"); if (old) old.remove();
    var lastRow = msgs.querySelectorAll(".msg-row:not(.system):not(.typing-row)");
    lastRow = lastRow[lastRow.length - 1];
    if (!lastRow || !lastRow.classList.contains("me") || lastRow.classList.contains("unsent")) return;
    var st = stateOf(Number(lastRow.dataset.ts)), text;
    if (st.state === "seen") {
      text = isGroup ? "Seen by everyone" : "Seen " + ago(serverNow - st.who[0].read);
    } else if (st.partial) {
      text = "Seen by " + st.who.map(function (o) { return o.name; }).join(", ");
    } else if (st.state === "delivered") {
      text = "Delivered";
    } else {
      var offline = status.filter(function (o) { return o.online === false; });
      text = "Sent" + (!isGroup && offline.length ? " · " + offline[0].name + " is offline, they'll get it when they're back" : "");
    }
    var lbl = document.createElement("div");
    lbl.className = "seen-label " + st.state;
    lbl.textContent = text;
    lastRow.querySelector(".bubble-wrap").appendChild(lbl);
  }

  // header: Active now / Active 5m ago / Offline, or members online in a group
  var presence = document.getElementById("presence");
  function refreshPresence() {
    if (isGroup) {
      var on = status.filter(function (o) { return o.online; }).length;
      presence.innerHTML = (status.length + 1) + " members" + (on ? ' · <span class="online-dot"></span>' + on + " active now" : "");
      return;
    }
    var o = status[0];
    if (!o || o.online === null) { presence.textContent = "Direct message"; return; }
    if (o.online) presence.innerHTML = '<span class="online-dot"></span>Active now';
    else if (o.last_active) presence.textContent = "Active " + ago(serverNow - o.last_active);
    else presence.textContent = "Offline";
    presence.classList.toggle("is-online", !!o.online);
  }

  // typing bubble
  function refreshTyping() {
    var typers = status.filter(function (o) { return o.typing; });
    var show = typers.length > 0, stick = nearBottom();
    if (show) {
      document.getElementById("typing-avatar").textContent = typers[0].name[0].toUpperCase();
      document.getElementById("typing-name").textContent = isGroup
        ? (typers.length === 1 ? typers[0].name + " is typing" : typers.length + " people are typing") : "";
    }
    if (typingRow.hidden === show) {
      typingRow.hidden = !show;
      if (show && stick) scrollDown(true);
    }
  }

  function applyStatus(s, now) {
    status = s; serverNow = now || serverNow;
    refreshStatus(); refreshPresence(); refreshTyping();
  }

  // ---------------- polling ----------------
  var since = serverNow;
  function poll() {
    if (busy) return;
    busy = true;
    var visible = document.visibilityState === "visible" ? 1 : 0;
    fetch("/messages/" + conv + "/poll/?after=" + last + "&since=" + since + "&visible=" + visible, { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        addHtml(d.html, d.last);
        d.changed.forEach(function (c) { if (c.gone) removeRow(c.id); else replaceMsg(c.html); });
        since = d.now;
        applyStatus(d.status, d.now);
      })
      .catch(function () {})
      .then(function () { busy = false; });
  }
  setInterval(function () { if (!document.hidden) poll(); }, 1500);
  setInterval(function () { if (document.hidden) poll(); }, 10000);   // background tab: still mark "delivered"
  document.addEventListener("visibilitychange", poll);
  window.addEventListener("focus", poll);
  regroup();
  applyStatus(status, serverNow);
  scrollDown(false);
  setTimeout(autosize, 0);

  // ---------------- sending ----------------
  function sendForm(extra) {
    var data = new FormData(form);
    Object.keys(extra || {}).forEach(function (k) { data.set(k, extra[k]); });
    if (!data.get("body").trim() && !data.get("project")) return;
    input.value = ""; autosize(); document.getElementById("msg-project").value = "";
    stopTyping();
    fetch(form.action, { method: "POST", body: data, credentials: "same-origin",
      headers: { "X-CSRFToken": csrf, "X-Requested-With": "fetch" } })
      .then(function (r) { return r.ok ? r.json() : Promise.reject(r); })
      .then(function (d) { addHtml(d.html, d.id); scrollDown(true); })
      .catch(function () { input.value = data.get("body"); alert("Message not sent. Please try again."); });
  }
  form.addEventListener("submit", function (e) { e.preventDefault(); sendForm(); });
  input.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendForm(); }
  });
  function autosize() {
    input.style.height = "auto";
    input.style.height = Math.min(input.scrollHeight, 140) + "px";
    input.style.overflowY = input.scrollHeight > 140 ? "auto" : "hidden";   // no scroll arrows on short messages
  }
  input.addEventListener("input", autosize);
  input.focus();

  // ---------------- "is typing" signal ----------------
  var lastPing = 0, typingOn = false, stopTimer = null;
  function pingTyping(on) { post("/messages/" + conv + "/typing/", { typing: on ? 1 : 0 }).catch(function () {}); }
  function stopTyping() { if (typingOn) { typingOn = false; pingTyping(false); } clearTimeout(stopTimer); }
  input.addEventListener("input", function () {
    if (!input.value.trim()) { stopTyping(); return; }
    var now = Date.now();
    if (!typingOn || now - lastPing > 2500) { typingOn = true; lastPing = now; pingTyping(true); }
    clearTimeout(stopTimer);
    stopTimer = setTimeout(stopTyping, 4000);           // stopped typing for a few seconds
  });
  input.addEventListener("blur", stopTyping);

  // ---------------- edit & unsend ----------------
  var openMenu = null;
  function closeMenu() { if (openMenu) { openMenu.remove(); openMenu = null; } }
  document.addEventListener("click", function (e) { if (openMenu && !openMenu.contains(e.target) && !e.target.closest(".msg-more")) closeMenu(); });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") closeMenu(); });

  msgs.addEventListener("click", function (e) {
    var more = e.target.closest(".msg-more");
    if (more) showMenu(more.closest(".msg-row"));
  });
  // right-click on desktop, or press and hold on a phone, also opens the menu
  msgs.addEventListener("contextmenu", function (e) {
    var row = e.target.closest(".msg-row:not(.system):not(.typing-row)");
    if (!row || e.target.closest("a")) return;
    e.preventDefault(); showMenu(row);
  });
  var holdTimer = null;
  msgs.addEventListener("touchstart", function (e) {
    var row = e.target.closest(".msg-row:not(.system):not(.typing-row)");
    if (!row) return;
    holdTimer = setTimeout(function () { showMenu(row); if (navigator.vibrate) navigator.vibrate(15); }, 450);
  }, { passive: true });
  ["touchend", "touchmove", "touchcancel"].forEach(function (ev) {
    msgs.addEventListener(ev, function () { clearTimeout(holdTimer); }, { passive: true });
  });

  function showMenu(row) {
    if (!row || !row.querySelector(".msg-more")) return;
    closeMenu();
    var pop = document.createElement("div");
    pop.className = "msg-menu";
    var mine = row.classList.contains("me"), unsentRow = row.classList.contains("unsent");
    var editable = mine && row.dataset.editable === "1" && Date.now() - Number(row.dataset.ts) < meta.editMinutes * 60000;
    pop.innerHTML = (editable ? '<button type="button" data-act="edit">✏️ Edit</button>' : "") +
      (unsentRow ? "" : '<button type="button" data-act="copy">📋 Copy text</button>') +
      (mine ? '<button type="button" data-act="unsend" class="danger">↩️ Unsend <small>removes it for everyone</small></button>' : "") +
      '<button type="button" data-act="delete" class="danger">🗑️ Delete for you <small>' +
        (mine ? "others still see it" : "only removes it from your chat") + '</small></button>' +
      (mine && !editable ? '<div class="msg-menu-note">Messages can be edited for ' + meta.editMinutes + ' minutes after sending.</div>' : "");
    row.querySelector(".bubble-line").appendChild(pop);
    if (pop.getBoundingClientRect().top < msgs.getBoundingClientRect().top + 4) pop.classList.add("below");
    openMenu = pop;
    pop.addEventListener("click", function (ev) {
      var act = ev.target.closest("button") && ev.target.closest("button").dataset.act;
      if (!act) return;
      closeMenu();
      if (act === "edit") startEdit(row);
      if (act === "copy") { var t = row.querySelector(".bubble-text, .bubble"); navigator.clipboard && navigator.clipboard.writeText(t ? t.innerText : ""); }
      if (act === "unsend") unsend(row);
      if (act === "delete") deleteForMe(row);
    });
  }

  function deleteForMe(row) {
    var mine = row.classList.contains("me");
    if (!confirm(mine ? "Delete this message for you? It disappears from your chat, but others still see it."
                      : "Delete this message for you? It only disappears from your chat.")) return;
    row.classList.add("unsending");
    post("/messages/" + conv + "/m/" + row.dataset.id + "/delete/")
      .then(function (r) { return r.ok ? r.json() : Promise.reject(); })
      .then(function () { removeRow(row.dataset.id); })
      .catch(function () { row.classList.remove("unsending"); alert("Couldn't delete. Please try again."); });
  }

  function unsend(row) {
    if (!confirm("Unsend this message? It's removed for everyone. They'll see that you unsent a message.")) return;
    row.classList.add("unsending");
    post("/messages/" + conv + "/m/" + row.dataset.id + "/unsend/")
      .then(function (r) { return r.ok ? r.json() : Promise.reject(); })
      .then(function () { removeRow(row.dataset.id); })
      .catch(function () { row.classList.remove("unsending"); alert("Couldn't unsend. Please try again."); });
  }

  function startEdit(row) {
    var textEl = row.querySelector(".bubble-text");
    if (!textEl) return;
    var original = textEl.innerText;
    row.classList.add("editing");
    var box = document.createElement("form");
    box.className = "edit-box";
    box.innerHTML = '<textarea rows="1" maxlength="4000" aria-label="Edit message"></textarea>' +
      '<div class="edit-actions"><span class="tiny muted">Enter to save · Esc to cancel</span>' +
      '<button type="button" class="text-btn" data-cancel>Cancel</button><button class="btn sm">Save</button></div>';
    var ta = box.querySelector("textarea");
    ta.value = original;
    row.querySelector(".bubble-line").after(box);
    function size() { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 160) + "px"; }
    size(); ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
    ta.addEventListener("input", size);
    function cancel() { box.remove(); row.classList.remove("editing"); }
    box.querySelector("[data-cancel]").addEventListener("click", cancel);
    ta.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { e.preventDefault(); cancel(); }
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); box.requestSubmit(); }
    });
    box.addEventListener("submit", function (e) {
      e.preventDefault();
      var body = ta.value.trim();
      if (!body || body === original.trim()) return cancel();
      post("/messages/" + conv + "/m/" + row.dataset.id + "/edit/", { body: body })
        .then(function (r) { return r.ok ? r.json() : r.text().then(function (t) { return Promise.reject(t); }); })
        .then(function (d) { box.remove(); row.classList.remove("editing"); replaceMsg(d.html); })
        .catch(function (msg) { alert(typeof msg === "string" && msg.length < 120 ? msg : "Couldn't save the edit."); });
    });
  }

  // ---------------- share a project ----------------
  var pop = document.getElementById("share-pop"), shareBtn = document.getElementById("share-project");
  shareBtn.addEventListener("click", function () { pop.hidden = !pop.hidden; shareBtn.setAttribute("aria-expanded", !pop.hidden); });
  pop.querySelectorAll(".share-pick").forEach(function (b) {
    b.addEventListener("click", function () { pop.hidden = true; sendForm({ project: b.dataset.project }); });
  });

  // ---------------- details panel & group tools ----------------
  var info = document.getElementById("thread-info"), infoBtn = document.getElementById("info-toggle");
  infoBtn.addEventListener("click", function () { info.hidden = !info.hidden; infoBtn.setAttribute("aria-expanded", !info.hidden); });
  document.querySelectorAll("[data-split-to]").forEach(function (inp) {
    inp.form.addEventListener("submit", function () {
      inp.value.split(",").map(function (s) { return s.trim(); }).filter(Boolean).forEach(function (u) {
        var h = document.createElement("input"); h.type = "hidden"; h.name = inp.dataset.splitTo; h.value = u; inp.form.appendChild(h);
      });
    });
  });
})();
