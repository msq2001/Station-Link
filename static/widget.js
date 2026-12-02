/**
 * 台站互联 · 嵌入式聊天组件
 * 用法（加到告警系统 5001 页面模板 </body> 前，一行即可）：
 *   <script src="http://192.168.1.105:8010/static/widget.js" data-station="宁波中波台"></script>
 * data-station 可不填，不填时组件内提供台站下拉选择。
 */
(function () {
  var s = document.currentScript;
  var SERVER = (s && s.dataset.server) || s.src.replace(/\/static\/widget\.js.*$/, "");
  var STATION = s && s.dataset.station;
  var AV = ["#0ea5e9", "#8b5cf6", "#f59e0b", "#10b981", "#ef4444", "#6366f1", "#14b8a6", "#d946ef"];
  var stations = [], me = STATION, room = "广播", ws = null, open = false, unread = 0;
  var store = {};

  var css = [
    "#slw-btn{position:fixed;right:22px;bottom:22px;width:56px;height:56px;border-radius:50%;border:none;",
    "background:linear-gradient(135deg,#38bdf8,#6366f1);color:#fff;font-size:24px;cursor:pointer;z-index:99998;",
    "box-shadow:0 8px 26px rgba(56,189,248,.45)}",
    "#slw-btn b{position:absolute;top:-4px;right:-4px;background:#ef4444;border-radius:99px;font-size:11px;",
    "padding:2px 6px;display:none}",
    "#slw-p{position:fixed;right:22px;bottom:90px;width:360px;height:520px;max-height:72vh;display:none;",
    "flex-direction:column;background:rgba(11,18,34,.96);color:#e6edf7;border:1px solid rgba(120,160,220,.18);",
    "border-radius:16px;box-shadow:0 24px 60px rgba(0,0,0,.5);z-index:99999;overflow:hidden;",
    "font-family:'PingFang SC','Microsoft YaHei',sans-serif;backdrop-filter:blur(12px)}",
    "#slw-p.on{display:flex}",
    "#slw-p *{box-sizing:border-box;margin:0;font-family:inherit}",
    ".slw-hd{display:flex;align-items:center;gap:8px;padding:12px 14px;border-bottom:1px solid rgba(120,160,220,.14)}",
    ".slw-hd b{font-size:14px;flex:1}",
    ".slw-hd select,.slw-hd button{background:rgba(7,11,20,.6);color:#e6edf7;border:1px solid rgba(120,160,220,.2);",
    "border-radius:7px;padding:4px 8px;font-size:12px;cursor:pointer}",
    ".slw-tabs{display:flex;gap:6px;padding:10px 12px;flex-wrap:wrap;border-bottom:1px solid rgba(120,160,220,.12)}",
    ".slw-tabs button{border:1px solid rgba(120,160,220,.2);background:transparent;color:#8b9bb4;border-radius:99px;",
    "padding:4px 11px;font-size:12px;cursor:pointer}",
    ".slw-tabs button.on{background:linear-gradient(135deg,#38bdf8,#6366f1);border-color:transparent;color:#fff}",
    ".slw-msgs{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:10px}",
    ".slw-msgs::-webkit-scrollbar{width:6px}.slw-msgs::-webkit-scrollbar-thumb{background:rgba(120,160,220,.25);border-radius:3px}",
    ".slw-m{display:flex;gap:8px;max-width:85%}",
    ".slw-m .av{width:28px;height:28px;border-radius:9px;flex:none;display:flex;align-items:center;",
    "justify-content:center;font-size:10px;font-weight:600;color:#fff}",
    ".slw-m .b{background:rgba(20,30,52,.9);border:1px solid rgba(120,160,220,.14);border-radius:3px 11px 11px 11px;",
    "padding:7px 10px;font-size:13px;line-height:1.5;word-break:break-word}",
    ".slw-m .t{font-size:10px;color:#8b9bb4;margin-bottom:3px}",
    ".slw-m .body{display:flex;flex-direction:column;align-items:flex-start;min-width:0}",
    ".slw-m.me .body{align-items:flex-end}",
    ".slw-m.me{align-self:flex-end;flex-direction:row-reverse}",
    ".slw-m.me .b{background:rgba(56,189,248,.18);border-color:rgba(56,189,248,.35);border-radius:11px 3px 11px 11px}",
    ".slw-m.sys{align-self:center;max-width:100%}.slw-m.sys .b{background:none;border:none;color:#8b9bb4;font-size:11px;padding:0}",
    ".slw-in{display:flex;gap:8px;padding:10px 12px;border-top:1px solid rgba(120,160,220,.14)}",
    ".slw-in input{flex:1;background:rgba(7,11,20,.6);border:1px solid rgba(120,160,220,.2);border-radius:9px;",
    "padding:8px 12px;color:#e6edf7;font-size:13px;outline:none}",
    ".slw-in button{border:none;border-radius:9px;padding:8px 16px;color:#fff;font-size:13px;cursor:pointer;",
    "background:linear-gradient(135deg,#38bdf8,#6366f1)}",
    ".slw-dot{width:8px;height:8px;border-radius:50%;background:#f87171;display:inline-block}",
    ".slw-dot.on{background:#34d399;box-shadow:0 0 8px #34d399}"
  ].join("");

  var style = document.createElement("style"); style.textContent = css;
  document.head.appendChild(style);

  var btn = document.createElement("button"); btn.id = "slw-btn";
  btn.innerHTML = "💬<b id='slw-badge'></b>";
  var panel = document.createElement("div"); panel.id = "slw-p";
  panel.innerHTML =
    "<div class='slw-hd'><span class='slw-dot' id='slw-dot'></span><b>台站互联聊天</b>" +
    "<select id='slw-st'></select><button id='slw-close'>✕</button></div>" +
    "<div class='slw-tabs' id='slw-tabs'></div>" +
    "<div class='slw-msgs' id='slw-msgs'></div>" +
    "<div class='slw-in'><input id='slw-input' placeholder='输入消息，回车发送'><button id='slw-send'>发送</button></div>";
  document.body.appendChild(btn); document.body.appendChild(panel);

  function $(id) { return document.getElementById(id); }
  function avc(x) { var a = 0; for (var i = 0; i < x.length; i++) a += x.charCodeAt(i); return AV[a % AV.length]; }
  function conn() {
    if (ws) { try { ws.close(); } catch (e) {} }
    ws = new WebSocket(SERVER.replace(/^http/, "ws") + "/ws/chat?station=" + encodeURIComponent(me) + "&name=web页面");
    ws.onopen = function () { $("slw-dot").className = "slw-dot on"; };
    ws.onclose = function () { $("slw-dot").className = "slw-dot"; setTimeout(conn, 3000); };
    ws.onmessage = function (e) {
      var m = JSON.parse(e.data);
      if (m.type === "stations") {
        stations = m.stations;
        if (!STATION) {
          $("slw-st").innerHTML = stations.map(function (x) {
            return "<option" + (x === me ? " selected" : "") + ">" + x + "</option>";
          }).join("");
          $("slw-st").style.display = "";
        } else $("slw-st").style.display = "none";
        renderTabs();
      } else if (m.type === "history") { store[m.room] = m.messages; if (m.room === room) renderMsgs(); }
      else {
        var rooms = m.to === "广播" ? ["广播", m.from] : [m.to, m.from];
        rooms.forEach(function (r) { (store[r] = store[r] || []).push(m); });
        if (rooms.indexOf(room) >= 0 && open) renderMsgs();
        if (!open && m.type === "msg") { unread++; $("slw-badge").style.display = ""; $("slw-badge").textContent = unread; }
      }
    };
  }
  function renderTabs() {
    var rooms = ["广播"].concat(stations.filter(function (x) { return x !== me; }));
    $("slw-tabs").innerHTML = rooms.map(function (r) {
      return "<button data-r='" + r + "' class='" + (r === room ? "on" : "") + "'>" + r + "</button>";
    }).join("");
    Array.prototype.forEach.call($("slw-tabs").children, function (b) {
      b.onclick = function () { room = b.dataset.r; renderTabs(); renderMsgs(); };
    });
  }
  function renderMsgs() {
    $("slw-msgs").innerHTML = (store[room] || []).map(function (m) {
      if (m.type === "sys") return "<div class='slw-m sys'><div class='b'>" + m.text + "</div></div>";
      var mine = m.from === me;
      return "<div class='slw-m" + (mine ? " me" : "") + "'><div class='av' style='background:" + avc(m.from) + "'>" +
        m.from.slice(0, 2) + "</div><div class='body'><div class='t'>" + m.from + (m.to === "广播" ? " → 广播" : "") + " · " + m.time +
        "</div><div class='b'>" + m.text + "</div></div></div>";
    }).join("");
    $("slw-msgs").scrollTop = 1e9;
  }
  function send() {
    var t = $("slw-input").value.trim();
    if (!t || !ws || ws.readyState !== 1) return;
    ws.send(JSON.stringify({ type: "msg", to: room, text: t }));
    $("slw-input").value = "";
  }
  btn.onclick = function () {
    open = !open; panel.classList.toggle("on", open);
    if (open) { unread = 0; $("slw-badge").style.display = "none"; renderMsgs(); $("slw-input").focus(); }
  };
  $("slw-close").onclick = function () { open = false; panel.classList.remove("on"); };
  $("slw-send").onclick = send;
  $("slw-input").onkeydown = function (e) { if (e.key === "Enter") send(); };
  $("slw-st").onchange = function () { me = this.value; room = "广播"; store = {}; renderTabs(); renderMsgs(); conn(); };

  if (!STATION) me = "未选台站";

  renderTabs();
  conn();
})();

