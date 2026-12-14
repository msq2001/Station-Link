package com.stationlink.app;

/**
 * 进程内共享状态：Activity 是否处于前台可见（onResume ~ onPause）。
 * 不可见时（切后台、划掉任务、进程重启）由前台服务里的原生聊天连接负责系统通知。
 */
final class AppState {
    static volatile boolean appVisible = false;

    private AppState() {
    }
}
