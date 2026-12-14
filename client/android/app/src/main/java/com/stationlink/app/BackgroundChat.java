package com.stationlink.app;

import android.content.Context;
import android.content.SharedPreferences;

/**
 * 原生后台聊天连接的进程内单例，供前台服务与通知插件共用。
 */
final class BackgroundChat {

    private static StationLinkChatClient client;

    private BackgroundChat() {
    }

    static synchronized void start(Context context) {
        if (client == null) {
            client = new StationLinkChatClient(context.getApplicationContext());
        }
        client.start();
    }

    static synchronized void updateSession(Context context, String server, String station,
                                           String name, boolean notice) {
        if (client == null) {
            client = new StationLinkChatClient(context.getApplicationContext());
        }
        client.updateSession(server, station, name, notice);
    }

    static synchronized void clear(Context context) {
        if (client != null) {
            client.clearSession();
        }
    }

    static synchronized void stop() {
        if (client != null) {
            client.stop();
            client = null;
        }
    }
}
