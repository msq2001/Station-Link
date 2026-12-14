package com.stationlink.app;

import android.Manifest;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Build;

import androidx.core.app.NotificationCompat;
import androidx.core.app.NotificationManagerCompat;
import androidx.core.content.ContextCompat;

import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/**
 * 原生通知桥：WebView 不支持 Web Notification，由 JS 调用此插件在通知栏发提醒。
 */
@CapacitorPlugin(name = "StationLinkNotify")
public class StationLinkNotifyPlugin extends Plugin {

    private static final String CHANNEL_ID = "station_link_message";
    private static final int NOTIFICATION_ID = 2001;

    @PluginMethod
    public void notify(PluginCall call) {
        Context context = getContext();
        String title = call.getString("title", "台站互联");
        String body = call.getString("body", "");
        String tag = call.getString("tag", "station-link");

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                && ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            call.reject("通知权限未授权");
            return;
        }

        try {
            ensureChannel(context);
            NotificationCompat.Builder builder = new NotificationCompat.Builder(context, CHANNEL_ID)
                    .setSmallIcon(R.drawable.ic_stat_station)
                    .setContentTitle(title)
                    .setContentText(body)
                    .setStyle(new NotificationCompat.BigTextStyle().bigText(body))
                    .setPriority(NotificationCompat.PRIORITY_HIGH)
                    .setCategory(NotificationCompat.CATEGORY_MESSAGE)
                    .setAutoCancel(true)
                    .setSilent(true)
                    .setContentIntent(contentIntent(context));
            NotificationManagerCompat.from(context).notify(tag, NOTIFICATION_ID, builder.build());
            call.resolve();
        } catch (Exception e) {
            call.reject("发送通知失败: " + e.getMessage());
        }
    }

    /**
     * 页面登录后同步会话给原生后台连接：划掉 App 后由原生维持连接并提醒。
     */
    @PluginMethod
    public void setChatSession(PluginCall call) {
        String server = call.getString("server", "");
        String station = call.getString("station", "");
        String name = call.getString("name", "");
        boolean notice = call.getBoolean("notice", true);
        if (server == null || server.isEmpty() || station == null || station.isEmpty()) {
            call.reject("缺少服务器或台站标识");
            return;
        }
        try {
            BackgroundChat.updateSession(getContext(), server, station, name, notice);
            call.resolve();
        } catch (Exception e) {
            call.reject("同步会话失败: " + e.getMessage());
        }
    }

    @PluginMethod
    public void clearChatSession(PluginCall call) {
        try {
            BackgroundChat.clear(getContext());
            call.resolve();
        } catch (Exception e) {
            call.reject("清除会话失败: " + e.getMessage());
        }
    }

    private void ensureChannel(Context context) {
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

    private PendingIntent contentIntent(Context context) {
        Intent intent = new Intent(context, MainActivity.class);
        intent.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        return PendingIntent.getActivity(
                context,
                0,
                intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }
}
