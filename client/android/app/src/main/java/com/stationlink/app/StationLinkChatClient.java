package com.stationlink.app;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;

import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.content.ContextCompat;

import org.java_websocket.client.WebSocketClient;
import org.java_websocket.handshake.ServerHandshake;
import org.json.JSONArray;
import org.json.JSONObject;

import java.net.URI;
import java.util.LinkedHashSet;
import java.util.Set;

/**
 * 原生后台聊天连接：服务被保留时维持 /ws/chat，划掉 App 后仍能收私聊与告警通知。
 * App 页面存活时通知由页面负责，这里不重复发。
 */
final class StationLinkChatClient {

    private static final String PREFS = "sl_native_chat";
    private static final String K_SERVER = "server";
    private static final String K_STATION = "station";
    private static final String K_NAME = "name";
    private static final String K_NOTICE = "notice";

    private static final String CHANNEL_ID = "station_link_message";
    // 与 StationLinkNotifyPlugin 相同的 (tag, id)：页面与原生同时提醒时后者覆盖前者，不会出现两条
    private static final int NOTIFICATION_ID = 2001;

    private static final long PING_INTERVAL = 20000;
    private static final long DEAD_TIMEOUT = 90000;
    private static final long RETRY_MIN = 3000;
    private static final long RETRY_MAX = 30000;

    private final Context context;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Set<String> seen = new LinkedHashSet<>();

    private WebSocketClient ws;
    private String server = "";
    private String station = "";
    private String name = "";
    private boolean running = false;
    private boolean notifyEnabled = true;
    private boolean reconnectScheduled = false;
    private boolean heartbeatScheduled = false;
    private long retryDelay = RETRY_MIN;
    private long lastReceivedAt = 0;

    StationLinkChatClient(Context context) {
        this.context = context;
    }

    synchronized void start() {
        if (running) {
            return;
        }
        SharedPreferences sp = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        server = sp.getString(K_SERVER, "");
        station = sp.getString(K_STATION, "");
        name = sp.getString(K_NAME, "");
        notifyEnabled = sp.getBoolean(K_NOTICE, true);
        if (server.isEmpty() || station.isEmpty()) {
            return;
        }
        running = true;
        retryDelay = RETRY_MIN;
        connectNow();
        scheduleHeartbeat();
    }

    synchronized void updateSession(String server, String station, String name, boolean notice) {
        String s = normalizeServer(server);
        if (s.isEmpty() || station == null || station.isEmpty()) {
            return;
        }
        String n = name == null ? "" : name;
        notifyEnabled = notice;
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit()
                .putString(K_SERVER, s)
                .putString(K_STATION, station)
                .putString(K_NAME, n)
                .putBoolean(K_NOTICE, notice)
                .apply();

        if (running && s.equals(this.server) && station.equals(this.station) && n.equals(this.name)) {
            return;
        }
        this.server = s;
        this.station = station;
        this.name = n;

        running = false;
        closeQuietly();
        running = true;
        retryDelay = RETRY_MIN;
        connectNow();
        scheduleHeartbeat();
    }

    static void clearPrefs(Context context) {
        context.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().clear().apply();
    }

    synchronized void clearSession() {
        clearPrefs(context);
        stop();
    }

    synchronized void stop() {
        running = false;
        handler.removeCallbacksAndMessages(null);
        reconnectScheduled = false;
        heartbeatScheduled = false;
        closeQuietly();
    }

    private void connectNow() {
        if (!running) {
            return;
        }
        reconnectScheduled = false;
        try {
            String uri = toWsBase(server)
                    + "/ws/chat?station=" + Uri.encode(station)
                    + "&name=" + Uri.encode(name);
            ws = new WebSocketClient(URI.create(uri)) {
                // 连接被替换后，旧连接的异步回调不再影响新连接
                private final WebSocketClient self = this;

                @Override
                public void onOpen(ServerHandshake handshake) {
                    if (self != ws) {
                        return;
                    }
                    synchronized (StationLinkChatClient.this) {
                        retryDelay = RETRY_MIN;
                        lastReceivedAt = System.currentTimeMillis();
                    }
                }

                @Override
                public void onMessage(String message) {
                    if (self != ws) {
                        return;
                    }
                    synchronized (StationLinkChatClient.this) {
                        lastReceivedAt = System.currentTimeMillis();
                    }
                    handleMessage(message);
                }

                @Override
                public void onClose(int code, String reason, boolean remote) {
                    if (self != ws) {
                        return;
                    }
                    scheduleReconnect();
                }

                @Override
                public void onError(Exception ex) {
                    if (self != ws) {
                        return;
                    }
                    scheduleReconnect();
                }
            };
            ws.setConnectionLostTimeout(0);
            ws.connect();
        } catch (Exception e) {
            scheduleReconnect();
        }
    }

    private synchronized void scheduleReconnect() {
        if (!running || reconnectScheduled) {
            return;
        }
        reconnectScheduled = true;
        handler.postDelayed(() -> {
            synchronized (StationLinkChatClient.this) {
                reconnectScheduled = false;
            }
            closeQuietly();
            connectNow();
        }, retryDelay);
        retryDelay = Math.min(RETRY_MAX, retryDelay * 3 / 2);
    }

    private synchronized void scheduleHeartbeat() {
        if (heartbeatScheduled) {
            return;
        }
        heartbeatScheduled = true;
        handler.postDelayed(new Runnable() {
            @Override
            public void run() {
                synchronized (StationLinkChatClient.this) {
                    if (!running) {
                        heartbeatScheduled = false;
                        return;
                    }
                }
                long now = System.currentTimeMillis();
                WebSocketClient c = ws;
                if (c != null && c.isOpen()) {
                    if (now - lastReceivedAt > DEAD_TIMEOUT) {
                        closeQuietly();
                        scheduleReconnect();
                    } else {
                        try {
                            c.send("{\"type\":\"ping\"}");
                        } catch (Exception ignored) {
                        }
                    }
                }
                handler.postDelayed(this, PING_INTERVAL);
            }
        }, PING_INTERVAL);
    }

    private void handleMessage(String raw) {
        try {
            JSONObject o = new JSONObject(raw);
            String type = o.optString("type", "");
            if ("msg".equals(type)) {
                int id = o.optInt("id", 0);
                String from = o.optString("from", "");
                String text = o.optString("text", "");
                if (from.isEmpty() || from.equals(station) || !markSeen("m:" + id)) {
                    return;
                }
                notifyIfBackground("msg-" + from, from + " 发来消息", text);
            } else if ("alert".equals(type)) {
                JSONArray alerts = o.optJSONArray("alerts");
                if (alerts == null) {
                    return;
                }
                for (int i = 0; i < alerts.length(); i++) {
                    JSONObject a = alerts.optJSONObject(i);
                    if (a == null) {
                        continue;
                    }
                    String aid = a.optString("id", "");
                    if (!markSeen("a:" + aid)) {
                        continue;
                    }
                    String line = buildAlertLine(a);
                    notifyIfBackground("alert-" + aid, "🚨 新告警", line);
                }
            }
        } catch (Exception ignored) {
        }
    }

    private String buildAlertLine(JSONObject a) {
        String st = a.optString("station", "");
        String src = a.optString("source", "");
        String type = a.optString("type", "");
        String desc = a.optString("description", "");
        StringBuilder sb = new StringBuilder();
        if (!st.isEmpty()) {
            sb.append(st).append(' ');
        }
        if (!src.isEmpty()) {
            sb.append(src).append(' ');
        }
        if (!type.isEmpty()) {
            sb.append(type);
        }
        if (!desc.isEmpty()) {
            if (sb.length() > 0) {
                sb.append("：");
            }
            sb.append(desc);
        }
        return sb.toString();
    }

    private synchronized boolean markSeen(String key) {
        if (!seen.add(key)) {
            return false;
        }
        if (seen.size() > 300) {
            String first = seen.iterator().next();
            seen.remove(first);
        }
        return true;
    }

    private void notifyIfBackground(String tag, String title, String body) {
        // App 前台可见时由页面提示；后台/划掉后由这里发系统通知
        if (AppState.appVisible || !notifyEnabled) {
            return;
        }
        if (body == null || body.isEmpty()) {
            body = "收到一条新消息";
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                && ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        try {
            ensureChannel();
            Notification notification = new NotificationCompat.Builder(context, CHANNEL_ID)
                    .setSmallIcon(R.drawable.ic_stat_station)
                    .setContentTitle(title)
                    .setContentText(body)
                    .setStyle(new NotificationCompat.BigTextStyle().bigText(body))
                    .setPriority(NotificationCompat.PRIORITY_HIGH)
                    .setCategory(NotificationCompat.CATEGORY_MESSAGE)
                    .setAutoCancel(true)
                    .setSilent(true)
                    .setContentIntent(contentIntent())
                    .build();
            NotificationManagerCompat.from(context).notify(tag, NOTIFICATION_ID, notification);
        } catch (Exception ignored) {
        }
    }

    private PendingIntent contentIntent() {
        Intent intent = new Intent(context, MainActivity.class);
        intent.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        return PendingIntent.getActivity(
                context,
                0,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }

    private void ensureChannel() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            return;
        }
        NotificationChannel channel = new NotificationChannel(
                CHANNEL_ID,
                "消息提醒",
                NotificationManager.IMPORTANCE_HIGH);
        channel.setDescription("聊天消息与告警的后台提醒");
        channel.setShowBadge(true);
        channel.enableVibration(false);
        channel.setSound(null, null);
        NotificationManager manager = context.getSystemService(NotificationManager.class);
        if (manager != null) {
            manager.createNotificationChannel(channel);
        }
    }

    private void closeQuietly() {
        WebSocketClient c = ws;
        ws = null;
        if (c != null) {
            try {
                c.close();
            } catch (Exception ignored) {
            }
        }
    }

    private static String normalizeServer(String value) {
        if (value == null) {
            return "";
        }
        String s = value.trim();
        while (s.endsWith("/")) {
            s = s.substring(0, s.length() - 1);
        }
        return s;
    }

    private static String toWsBase(String httpBase) {
        if (httpBase.startsWith("https://")) {
            return "wss://" + httpBase.substring("https://".length());
        }
        if (httpBase.startsWith("http://")) {
            return "ws://" + httpBase.substring("http://".length());
        }
        return httpBase;
    }
}
