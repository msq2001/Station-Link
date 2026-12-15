package com.stationlink.app;

import android.Manifest;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.PowerManager;
import android.provider.Settings;

import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;

import com.getcapacitor.BridgeActivity;

import java.util.ArrayList;
import java.util.List;

public class MainActivity extends BridgeActivity {

    private static final int REQUEST_PERMISSIONS = 7601;

    private boolean permissionRequested = false;

    @Override
    public void onCreate(Bundle savedInstanceState) {
        registerPlugin(StationLinkNotifyPlugin.class);
        registerPlugin(StationLinkUpdaterPlugin.class);
        super.onCreate(savedInstanceState);
        ensurePermissionsAndService();
        requestIgnoreBatteryOptimizations();
    }

    @Override
    public void onResume() {
        super.onResume();
        AppState.appVisible = true;
        ensurePermissionsAndService();
    }

    @Override
    public void onPause() {
        AppState.appVisible = false;
        super.onPause();
    }

    @Override
    public void onDestroy() {
        AppState.appVisible = false;
        super.onDestroy();
    }

    /**
     * 返回键只把应用切到后台，不销毁 Activity/WebView；否则退出即断连。
     */
    @Override
    public void onBackPressed() {
        moveTaskToBack(true);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQUEST_PERMISSIONS) {
            startForegroundService();
        }
    }

    /**
     * 保活服务始终启动（媒体播放类型），不依赖麦克风权限；
     * 麦克风/通知权限仍在这里申请，用于语音与系统通知。
     */
    private void ensurePermissionsAndService() {
        startForegroundService();

        if (permissionRequested) {
            return;
        }

        List<String> permissions = new ArrayList<>();
        if (!hasPermission(Manifest.permission.RECORD_AUDIO)) {
            permissions.add(Manifest.permission.RECORD_AUDIO);
        }
        SharedPreferences prefs = getSharedPreferences("sl_prefs", MODE_PRIVATE);
        boolean askNotif = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                && !hasPermission(Manifest.permission.POST_NOTIFICATIONS)
                && !prefs.getBoolean("notif_asked", false);
        if (askNotif) {
            permissions.add(Manifest.permission.POST_NOTIFICATIONS);
        }
        if (permissions.isEmpty()) {
            return;
        }
        if (askNotif) {
            // 通知权限只主动申请一次，避免每次启动都弹窗
            prefs.edit().putBoolean("notif_asked", true).apply();
        }

        permissionRequested = true;
        ActivityCompat.requestPermissions(
                this,
                permissions.toArray(new String[0]),
                REQUEST_PERMISSIONS);
    }

    private void startForegroundService() {
        Intent intent = new Intent(this, StationLinkForegroundService.class);
        ContextCompat.startForegroundService(this, intent);
    }

    /**
     * 申请忽略电池优化，降低锁屏/后台被系统冻结或断网的概率（只提示一次）。
     */
    private void requestIgnoreBatteryOptimizations() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) {
            return;
        }
        try {
            PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
            if (pm == null || pm.isIgnoringBatteryOptimizations(getPackageName())) {
                return;
            }
            SharedPreferences sp = getSharedPreferences("sl_prefs", MODE_PRIVATE);
            if (sp.getBoolean("bo_asked", false)) {
                return;
            }
            sp.edit().putBoolean("bo_asked", true).apply();
            Intent intent = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS);
            intent.setData(Uri.parse("package:" + getPackageName()));
            startActivity(intent);
        } catch (Exception ignored) {
        }
    }

    private boolean hasPermission(String permission) {
        return ContextCompat.checkSelfPermission(this, permission) == PackageManager.PERMISSION_GRANTED;
    }
}
