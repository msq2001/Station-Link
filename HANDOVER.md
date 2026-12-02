# 台站互联（station-link）交接文档

> 状态：后端已部署到 PVE 容器 `192.168.1.145`（systemd 托管），含 HTTPS 入口、SQLite 持久化、账号与角色管理；Android APK 已构建，iOS 未构建。
> 文档生成：2026-11-13 ｜ 最后更新：2026-11-25

---

## 0. 过渡期并行约定（2026-11-25）

145 还在建设期，**105 必须保持完整可用**，两边并行：

- **105 原有页面、接口、告警/日报/播报功能继续正常使用**，不做只读限制。
- 145 的推送/日报/频率屏蔽与 105 改的是同一份配置；145 保存前会先读取 105 当前配置，若发现已被 105 改过会提示后再覆盖，避免误覆盖。
- 145 的写入通过 105/135 **现有接口**完成，不修改它们的代码、模板或服务。
- 配置写入需要 **145 管理员账号**；台站账号只读。
- **告警确认 / 删除只在 145 本地生效**：不改 105 的 `alerts.csv`；删除会写入 145 `alert_blacklist`，防止轮询重新入库。
- 空调开关/温度/风档、电池阈值属于设备侧操作，会直接作用于 9090 / 5000，两边操作都生效（以最后一次为准）。
- **切换条件**：145 验收完成、现场确认后，再把配置入口统一收敛到 145；在此之前 105 一直是可用状态。

---

## 1. 项目概览

一个部署在台站内网的统一运维控制台：

| 模块 | 说明 | 技术 |
|---|---|---|
| 总览 | KPI、最新告警、台站状态、快捷入口 | 前端 + 145 本地库 |
| 文字聊天 | 按台站分组（广播 / 单台站私聊），WebSocket 实时推送 | FastAPI WebSocket |
| 实时对讲 | 多人语音，呼叫自动接通，本地提示音播完再接通 | WebRTC 全互联 + 自建信令 |
| 小智 | 侧栏内嵌语音终端，后台常驻；旧 WebView 服务端转码 | iframe + WS 代理 + Opus/PCM |
| 环境与电池 | 8 台传感器、稳压柜/UPS、空调、中波/北仑电池、历史曲线与阈值；单页展示，支持台站切换 | 代理 9090 + 5000 |
| 仪表巡检 | 外嵌「智能仪表识别监控系统」`http://192.168.11.69:5000/`，显示运行状态/相机/队列 | iframe + CORS 接口 |
| 告警中心 | 统计、筛选、确认、删除、检测开关、AI 建议 | 145 本地库 + 105 接口 |
| 配置中心 | 推送 / 日报 / 频率屏蔽 | 代理 105 接口，管理员可写 |
| 工具门户 | 运维工具卡片导航 | 代理 9000 |
| 3D看板 | 宁波中波台 3D 机柜场景 + 全量实时数据（环境/配电/UPS/空调/电池/告警） | Three.js |
| 账号与角色 | 内置角色，管理员可增删账号 | SQLite + Bearer Token |

交付形态有三种，共用同一套前端：

1. **网页端**：浏览器访问 `https://192.168.1.145:8443/`（语音需要 HTTPS）或 `http://192.168.1.145:8010/`
2. **Android App**：Capacitor 封装，APK 已产出
3. **嵌入式组件**：一行 `<script>` 把聊天浮窗挂到已有的告警系统页面

---

## 2. 快速开始

### 2.1 启动后端

**正式环境已部署在 PVE 容器 `192.168.1.145`**，systemd 托管，无需手动启动，访问 `http://192.168.1.145:8010/` 即可（详见第 7 节）。

本机（macOS）仅用于开发调试：

```bash
cd /Users/msq/Projects/station-link
venv/bin/python app.py
```

- 监听 `0.0.0.0:8010`，Python 3.9.6 + venv，依赖见 `requirements.txt`（fastapi / uvicorn[standard] / httpx / websockets / opuslib / pymysql）
- 首次部署：`python3 -m venv venv && venv/bin/pip install -r requirements.txt`
- 服务器端是 Python 3.11.2，两端代码一致，无版本差异

### 2.2 打开网页端

浏览器访问 `https://192.168.1.145:8443/`（网页版语音需要 HTTPS，首次提示证书不受信任 → 继续前往）；只用聊天/看板可走 `http://192.168.1.145:8010/`。

登录页会按当前地址自动填好服务器地址（`location.origin`）→ 选台站 → 进入系统。

### 2.3 安装 Android App

最新 APK：`station-link-debug-20261127d.apk`（5,391,850 字节，md5 `d280a700d83cc325be5957c46f22d65d`，debug 签名，包名 `com.stationlink.app`）。根目录旧文件 `station-link-debug.apk` 是 11-17 的旧包，不要再用。

**下载地址**（同网段可直接安装）：`http://192.168.1.145/dl/station-link.apk`（文件在容器 `/var/www/html/dl/`，由 nginx 80 端口提供；更新 APK 后记得重新覆盖此文件）。

安装后首次打开：在登录页填写 `服务器IP:8010`（正常填 `192.168.1.145:8010`）→ 点「测试」→ 选台站进入。**手机/平板必须与服务器在同一内网（或路由可达）。**

### 2.4 iOS（工程已生成，待有 Xcode 的 Mac 编译）

- 位置 `client/ios`，Capacitor 7.6.10 + Swift Package Manager（不依赖 CocoaPods）
- 已完成：bundle id `com.stationlink.app`、显示名「台站互联」、麦克风/本地网络权限文案、ATS 允许 HTTP、浅色状态栏、`AVAudioSession` 设为 `.playAndRecord` + 外放 + 蓝牙、静态资源已同步
- 本机没有 Xcode，**未编译、未签名**。在装有 Xcode 16+ 的 Mac 上：
  1. `cd client && npm install && npx cap sync ios`
  2. `npx cap open ios`（打开 `ios/App/App.xcodeproj`）
  3. Xcode → App target → Signing & Capabilities 选 Team（免费 Apple ID 可 7 天自签，付费开发者账号 1 年）
  4. 连真机 Run；需要分发时 Product → Archive 导出 IPA / 上传 TestFlight
- App 内服务器填 `192.168.1.145:8010`（HTTP，ATS 已放行）；**不要用 8443 自签 HTTPS**，WSS 证书校验会失败
- 首次打开会弹「麦克风」与「本地网络」权限，需允许，否则对讲/小智不可用
- 限制：锁屏或切后台后 WebView 被系统挂起，自动播报与对讲会中断；图标仍是 Capacitor 默认图，可在 Xcode 的 `Assets.xcassets` 替换

### 2.5 HarmonyOS（工程已生成，待 DevEco Studio 编译）

- 位置 `client/harmony`，Stage 模型 ArkTS，用 ArkWeb `Web` 组件内嵌 145 控制台（不是 Capacitor）
- 已完成：
  - `bundleName=com.stationlink.app`、`versionName=1.0.0`、显示名「台站互联」
  - `module.json5` 声明 `INTERNET` / `MICROPHONE`，`resources/base/profile/network_config.json` 放行明文 HTTP（API 20 起 ArkWeb 默认拦截）
  - `Index.ets`：加载 `http://192.168.1.145:8010/`，`domStorageAccess`、`mediaPlayGestureAccess(false)`（允许自动播报）、`onPermissionRequest` 授予麦克风、加载/失败重试遮罩
  - `EntryAbility.ets`：深色状态栏/导航栏
  - 图标暂用 Android 的 `ic_launcher.png`
- 本机没有 DevEco Studio，**未编译、未签名**。需要：
  1. 安装 DevEco Studio 5.0+（含 HarmonyOS SDK，下载需华为账号登录）
  2. 用 DevEco 打开 `client/harmony`，等待 hvigor/ohpm 同步（首次会联网装构建插件）
  3. File → Project Structure → Signing Configs 勾选自动签名（登录华为开发者账号，个人开发者即可真机调试）
  4. 平板打开开发者模式与 USB 调试，连上后 Run `entry`
  5. 出包：Build → Build Hap(s)/APP(s) → Build Hap(s)；安装可用 `hdc install xxx.hap`
- 注意：HarmonyOS 4.x 及更早兼容 APK，可直接装 Android 包；**HarmonyOS 5/6（纯血鸿蒙）只能装 HAP**
- 若 DevEco 提示 `modelVersion` / `compatibleSdkVersion` 不匹配，按 IDE 提示迁移，或改成已安装 SDK 的版本（如 `5.0.5(17)` / `6.0.0(20)`）
- 限制：锁屏/切后台后 Web 被挂起，自动播报与对讲会中断；首次需允许麦克风；上架应用市场需企业开发者认证

---

## 3. 目录结构

```
station-link/
├── app.py                    # 后端全部逻辑（聊天/语音/看板/持久化）
├── config.py                 # 台站列表、端口、上游接口地址
├── requirements.txt
├── data/
│   └── station-link.db       # SQLite：聊天记录 + 通话记录（自动创建，勿删）
├── venv/                     # Python 虚拟环境（勿提交）
├── static/
│   ├── index.html            # 主控制台单页（深色主题、全部模块 CSS/JS）
│   ├── xiaozhi.html          # 小智语音页（内嵌 / 独立访问）
│   ├── twin.html             # 数字孪生 3D 页面
│   ├── vendor/               # three.module.js、OrbitControls.js
│   ├── announce/             # 呼叫提示音 WAV（4 台站 + 管理员 + 通用）
│   ├── voice-*-processor.js  # 小智录音/播放 AudioWorklet
│   ├── widget.js             # 可嵌入第三方页面的聊天浮窗
│   └── widget-test.html      # 组件演示页
├── client/                   # Capacitor 客户端工程
│   ├── package.json
│   ├── capacitor.config.json # webDir 指向 ../static
│   ├── android/              # Android 原生工程
│   ├── ios/                  # iOS 原生工程（SPM，见 2.4）
│   └── harmony/              # HarmonyOS 工程（ArkTS + ArkWeb，见 2.5）
├── HANDOVER.md / 更新文档-2026-11-17.md
└── station-link-debug-20261126h.apk   # 最新 Android 包
```

---

## 4. 后端说明（app.py）

### 4.1 配置项（config.py）

| 配置 | 当前值 | 说明 |
|---|---|---|
| `STATIONS` | 宁波中波台 / 712台 / 宁海台 / 象山台 | 台站列表，**必须与小智播报的 Station 取值完全一致** |
| `PORT` | 8010 | 服务端口 |
| `UPSTREAM["realtime"]` | `http://192.168.1.105:9090/api/v1/realtime` | 机房环境 |
| `UPSTREAM["alerts"]` | `http://192.168.1.105:5001/api/latest_alerts` | 告警 |
| `UPSTREAM["battery"]` | `http://192.168.1.105:5000/api/status` | 电池 |
| `UPSTREAM["tools"]` | `http://192.168.1.105:9000/api/tools` | 工具接口（前端暂未使用） |
| `UPSTREAM["tts"]` | `http://192.168.1.135:8002/xiaozhi/alarm/` | 小智播报 |
| `UPSTREAM["alarm_push"]` | `https://192.168.1.119:7443/ServerCommand/Alarmnotification` | 上级平台告警推送（自签名证书，`verify=False`） |
| `UPSTREAM["ai_suggest"]` | `http://192.168.1.138:8798/v1/chat/completions` | AI 处置建议（OpenAI 兼容） |
| `UPSTREAM["sensor"]` | `http://192.168.1.105:9090` | 环境监控（设备/历史/空调） |
| `UPSTREAM["battery_base"]` | `http://192.168.1.105:5000` | 电池安装日期/阈值 |
| `UPSTREAM["alert_base"]` | `http://192.168.1.105:5001` | 告警检测/推送/日报/屏蔽配置 |
| `UPSTREAM["portal_base"]` | `http://192.168.1.105:9000` | 工具门户 |
| `UPSTREAM["xiaozhi_ws"]` | `ws://192.168.1.135:8000/xiaozhi/v1/` | 小智 WebSocket 代理 |
| `UPSTREAM["xiaozhi_station"]` | `http://192.168.1.135:8002/xiaozhi/device_station/` | 小智设备台站归属 |
| `AI_MODEL` | `pi-chat` | 138 上的模型名，实测无需 Key |
| `TRANSMITTER_DB` | `192.168.1.124:3309` / `Fszx_HZG` | 发射机实时数据（只读视图），可用 `HZG_DB_*` 环境变量覆盖 |

换网络环境时**只需改 `config.py`**，前端服务器地址由使用者在登录页填写，不写死。

### 4.2 HTTP 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 返回 `static/index.html` |
| GET | `/twin` | Three.js 数字孪生页面；`?embed=1` 为内嵌模式（供主应用 iframe 使用） |
| GET | `/api/stations` | 台站列表 + 当前在线（`voice_online` / `chat_online`） |
| GET | `/api/realtime` | 代理上游环境数据 |
| GET | `/api/alerts` | 代理上游告警 |
| GET | `/api/alerts/center?station=&status=&q=&limit=100` | 告警中心：本库 `alerts` 表，支持台站/状态/关键词过滤 |
| POST | `/api/alerts/suggest?aid=<id>` | 重新获取某条告警的 AI 建议（需登录，`chat` 权限；AI 不可达返回 502） |
| GET | `/api/battery` | 代理上游电池 |
| GET | `/api/tools` | 代理上游工具接口 |
| POST | `/api/tts` | 转发播报，body：`{message, station?}`，`station` 必须是 `STATIONS` 之一；转发时自动加「人工播报：」前缀，与小智原生故障播报区分 |
| GET | `/api/tts/log?limit=10` | 查库：最近的人工播报记录（不含小智原生故障播报） |
| GET | `/api/history?room=广播&limit=100` | 查库：指定会话的历史消息 |
| GET | `/api/history/search?q=&room=&start=&end=&limit=200` | 聊天记录查询（需 `admin`）：关键词 / 台站或广播 / 起止日期 |
| GET | `/api/calls?limit=50` | 查库：最近的对讲记录 |
| GET | `/xiaozhi` | 小智语音页（`?embed=1` 内嵌） |
| WS | `/ws/voice` | 实时对讲信令（join/leave/offer/answer/ice） |
| WS | `/ws/xiaozhi?device-id=&pcm=1` | 小智代理；`pcm=1` 为旧 WebView 兼容转码 |
| GET | `/api/alerts/center?station=&status=&q=&start=&end=&limit=` | 告警列表 + `stats`（total/today/unconfirmed） |
| POST | `/api/alerts/confirm` | 确认告警，`{ids:[]}` |
| POST | `/api/alerts/test` | 本地测试告警：入库 + WS 广播弹窗（需 `admin`；不推 119/105、不触发小智与 AI） |
| POST | `/api/alerts/delete` | 删除告警 + 黑名单（管理员） |
| GET | `/api/alerts/detection` | 105 检测状态 |
| POST | `/api/alerts/detection/{on|off}` | 105 检测开关（管理员） |
| GET | `/api/env/devices` / `power` / `ac` / `ac/scripts` | 环境数据；前三个支持 `?station=台站名`（为 712/宁海/象山预留） |
| GET | `/api/transmitter?station=` | 发射机实时数据：发射功率/反射功率/驻波比/电压/电流（只读 `Fszx_HZG`） |
| GET | `/api/realtime?station=` | 环境汇总；`?station=` 时按「机房」过滤传感器/电力柜 |
| GET | `/api/battery?station=` | 电池；`?station=` 时只返回对应电池组，未接入返回 `status=no_data` |
| POST | `/api/env/ac/control` | 空调控制（管理员） |
| GET | `/api/env/device/{id}/history?hours=` | 传感器历史 |
| GET | `/api/battery/installation` / `threshold` | 电池安装日期 / 默认阈值 |
| POST | `/api/battery/{id}/threshold`、`/api/battery/beilun/{id}/threshold` | 电池阈值（管理员） |
| GET/POST | `/api/config/push` / `daily` / `shielding` | 推送 / 日报 / 屏蔽配置（写需管理员） |
| GET/POST | `/api/battery/installation` | 安装/更换日期（写需管理员） |
| POST | `/api/battery/{id}/update`、`/api/battery/beilun/{id}/update` | 电池别名（管理员） |
| GET/POST | `/api/battery/station-ip` | 台站 IP（写需管理员） |
| GET | `/api/portal/tools` | 工具门户 |
| GET/POST | `/api/device/stations`、`POST /api/device/stations/sync` | 小智台站过滤 |
| POST | `/api/voice/chat`、`GET /api/voice/chat/history`、`/export` | 小智对话历史 |

> 完整参数与返回结构见 `更新文档-2026-11-17.md` 第 10.8 节。
| POST | `/api/login` | 账号密码登录，返回 Bearer token |
| POST | `/api/logout` | 注销当前 token |
| GET | `/api/me` | 当前登录用户与权限 |
| POST | `/api/password` | 修改自己的密码（`{old,new}`） |
| GET | `/api/roles` | 角色列表（需登录） |
| DELETE | `/api/roles/{id}` | 删除角色（内置 / 有用户占用时不可删） |
| GET | `/api/users` | 用户列表（需 `admin`） |
| POST | `/api/users` | 新建用户（需 `admin`） |
| DELETE | `/api/users/{id}` | 删除用户（不能删自己） |
| GET | `/static/*` | 静态资源 |

上游不可达时统一返回 `{"code": -1, "message": "上游不可达: ..."}` 且 HTTP 502。

### 4.3 WebSocket

**`/ws/chat?station=<台站名>&name=<昵称>`**

- 连接后服务端先推 `{"type":"stations"}`，再逐房间推 `{"type":"history"}`
- 推送历史的房间 = `广播` + 除自己外的台站；**台站身份还会额外推「管理员」房间**（管理员不在 `STATIONS` 里，需单独处理）
- 房间历史按「双方往来」过滤：只看自己与该房间之间的私聊，不会看到其他台站的私聊
- 客户端发：`{"type":"msg","to":"广播"|<台站名>,"text":"..."}`（后端截断 2000 字）、`{"type":"read","ids":[消息id...]}`
- 服务端推：`{"type":"msg","id","from","to","text","time","readBy"}`、`{"type":"sys","text"}`、`{"type":"read","ids":[id...],"by":"已读台站"}`

**`/ws/voice?station=<台站名>&name=<昵称>`**

- 信令动作：`peers` / `call` / `accept` / `reject` / `offer` / `answer` / `ice` / `hangup`，均带 `to`，服务端补 `from` 后转发
- 上线/下线广播：`peer-online` / `peer-offline`

### 4.4 允许跨域

App 内 WebView 的页面源是 `http://localhost`，与服务器不同源，因此后端启用了 `CORSMiddleware`（`allow_origins=["*"]`）。**这是为了让客户端能直接调接口，生产环境建议收敛到固定来源。**

### 4.5 持久化（SQLite）

聊天记录与通话记录都落库，服务重启不再丢失。只用标准库 `sqlite3`，无新增依赖。

| 项 | 值 |
|---|---|
| 数据库 | `<项目目录>/data/station-link.db`（145 上为 `/opt/station-link/data/station-link.db`） |
| 日志模式 | WAL（会同时出现 `.db-wal` / `.db-shm` 两个附属文件，属正常） |
| 建表 | 启动时 `init_db()` 自动建，无需手工迁移 |

**messages 表**：`id / ts / sender / target / text`
- 每条消息只存一行（广播 `target='广播'`，私聊 `target=对方台站`）
- 进入系统时按房间查最近 100 条推给前端：
  - 广播房间：`target='广播'`
  - 台站房间 X：`target=X` 或 `sender=X 且 target!='广播'`

**calls 表**：`id / caller / callee / started / ended / status / seconds`
- 实时对讲：`callee` 固定为「对讲频道」，`status` 为 `finished`（正常退出）或 `dropped`（掉线）
- 旧 1 对 1 通话数据中可能还有 `rejected / missed / cancelled` 历史状态

**tts_log 表**：`id / ts / station / text`
- 仅记录本系统推送的**人工播报**（小智自己的故障播报不经过本系统，不会入库）
- `station` 为空表示「全部台站」；只在上游返回 `code=200` 时写入

**alerts 表**：`id / akey / station / source / device_id / type / status / description / reason / suggestion / ts / detected / confirmed`
- 由 `alert_watcher()` 每 10 秒轮询 5001 落库，`akey` 唯一去重（`台站|设备|类型|状态|描述`，不含会变的 DeviceID）
- `ts` 为上游告警时间，`detected` 为本系统入库时间
- `suggestion` 由本系统另调 138 `pi-chat` 生成，失败留空，可在告警中心手动重试
- `confirmed` 为 145 共享确认时间；升级时旧数据一次性标记为已确认

**alert_blacklist 表**：`akey / ts`
- 告警删除后写入，轮询时跳过，防止同一条告警重新入库
- 只影响 145，不改 105 的 `alerts.csv`

**xz_chat 表**：`device_id / session_id / role / text / ts`
- 小智对话历史，来自 `xiaozhi.html` 的问答文本

**xz_device_station 表**：`device_id / stations / updated`
- 每个浏览器小智终端的台站过滤；空数组=全部台站，保存后转发 135

**message_reads 表**：`message_id / reader / ts`（主键 `message_id + reader`）
- 消息已读状态：台站打开会话时前端上报 `read`，后端写入；历史消息会带 `readBy` 返回
- 私聊只有收件人能标记；广播任何台站都可标记；发送方自己不算已读

**常用查询**：

```bash
curl -s "http://192.168.1.145:8010/api/history?room=广播&limit=20"
curl -s "http://192.168.1.145:8010/api/calls?limit=20"
# 或直接查库
sqlite3 /opt/station-link/data/station-link.db "select * from calls order by id desc limit 10;"
```

**备份**：停服务后复制 `data/` 整个目录，或用 `sqlite3 ... ".backup /tmp/sl.db"`（WAL 模式下直接拷主文件可能丢最近事务）。

**注意**：写入失败会被静默忽略（`save_message` / `save_call` 内部 try），不影响消息正常转发；磁盘满时表现为记录缺失但功能可用。

### 4.6 账号与角色

首次启动自动初始化（`seed_accounts()`）：

| 对象 | 内容 |
|---|---|
| 角色「管理员」 | `chat / voice / data / tts / admin`（内置，不可删） |
| 角色「值班员」 | `chat / voice / data / tts`（内置，不可删） |
| 账号 `admin` | 默认密码 `admin123`，可用环境变量 `ADMIN_PASSWORD` 覆盖；创建时打印到日志 |

**权限点**：`chat` 聊天、`voice` 语音、`data` 看板、`tts` 播报、`admin` 用户与角色管理。

**登录**：`POST /api/login` → `{token, user}`，之后请求带 `Authorization: Bearer <token>`。
Token 存在内存，12 小时过期，**服务重启后需重新登录**（不影响匿名进入）。

**密码存储**：PBKDF2-HMAC-SHA256，12 万次迭代 + 每用户随机盐。

**管理员身份**：用 `admin` 登录后，前端身份直接变为「管理员」，可与任意台站私聊、通话；台站端的会话列表和通话列表会多出一个「管理员」项，可主动联系。

**当前执行力度（重要）**：管理类接口（角色/用户）强制校验 token 与 `admin` 权限；`/api/roles` 只要求登录。而**聊天/语音 WebSocket 仍可匿名接入**（保留原来的「选台站直接进入」方式），如需强制登录，需在 WS 接入时校验 token 并给前端加登录拦截。

**改密码**：管理面板「我的密码」，或 `POST /api/password`（任何已登录账号都可调用）。

**重置管理员密码**（忘记时，在容器内执行）：

```bash
cd /opt/station-link && venv/bin/python - <<'PY'
import sqlite3, secrets, hashlib
salt = secrets.token_hex(16)
pwd = "新密码123"
h = hashlib.pbkdf2_hmac("sha256", pwd.encode(), bytes.fromhex(salt), 120000).hex()
c = sqlite3.connect("data/station-link.db")
c.execute("update users set pwd=?,salt=? where username='admin'", (h, salt))
c.commit(); print("已重置 admin 密码")
PY
```

### 4.7 告警中心与 AI 处置建议

**数据来源**：`alert_watcher()` 在服务启动 8 秒后开始，每 10 秒轮询 `http://192.168.1.105:5001/api/latest_alerts`，按 `akey` 去重后写入本库 `alerts` 表；新告警会依次触发 AI 建议、上级平台推送和聊天 WS 广播（`{"type":"alert","alerts":[...]}`）。

**145 自身 AI 建议**：`get_ai_suggestion()` 调 `192.168.1.138:8798/v1/chat/completions`（`pi-chat`，OpenAI 兼容，无需 Key），非流式，`temperature 0.3`、`max_tokens 800`、超时 60 秒（连接 5 秒）；只取 `content`，丢弃 `reasoning_content`，结果截断 1500 字。失败留空，页面可点「获取 AI 建议」调 `POST /api/alerts/suggest?aid=` 手动重试。

**105 侧链路**：105 自己也会在 `monitor_alerts.py` 里调同一个 138 `pi-chat`（超时 `(5,30)s`），把建议放进推给上级平台 119 的 `Suggestion` 字段，119 据此生成处置单；5001 的 Flask 和页面不调用、也不展示 AI 建议。

**延迟（实测）**：

| 环节 | 数值 |
|---|---|
| 138 单次生成 | 3–6 秒 |
| 145 轮询 | 10 秒一次，启动预热 8 秒 |
| 145 告警 → 页面可见 | 正常 3–16 秒；AI 异常时最长 60 秒（逐条串行，多条累加） |
| 105 告警 → 145 入库 | 约 28–39 秒（含 105 自身轮询与 AI、145 的 10 秒轮询） |

> 注意：145 的 `suggestion` 与 105 推给 119 的 `Suggestion` 是两次独立生成，文本可能不同；两侧目前都在向 119 推送同一批告警，重复问题待决策关闭哪一侧。

### 4.8 3D 看板（原数字孪生）

**入口**：`GET /twin` 返回 `static/twin.html`，Three.js 依赖在 `static/vendor/`。`?embed=1` 为内嵌模式：隐藏孪生自己的顶栏，保留底部「视角复位 / 自动旋转 / 告警演练 / 全屏」，供通讯软件 iframe 使用。

**当前范围**：3D 场景**只开放宁波中波台**。其他台站在主应用「数字孪生」面板显示「3D 场景建设中」占位，不加载 iframe；孪生内部台站 tabs 也只有宁波中波台。

**机房布局**：16 台中波发射机分两列，左列 540 / 711 / 1134 / 1521，右列 612 / 1323 / 1251 / 801；每列 4 组，每组主机在左、备机在右。另有蓄电池组、低压配电柜 ×2（都在最左），共 19 个 3D 设备模型；精密空调、温湿度传感器、天馈系统不再建模，其数据仍在右侧环境/空调卡片中显示。

**数据来源（2026-11-27 起接入真实数据，15 秒轮询）**：

| 数据 | 接口 | 用途 |
|---|---|---|
| 环境传感器（8 个） | `/api/env/devices`（失败时用 `/api/realtime`） | 3D 机柜状态/温度、右侧传感器卡片、KPI 温湿度 |
| 发射机（按频率/主备） | `/api/transmitter?station=` | 3D 机柜详情：发射功率、反射功率、驻波比、电压、电流；标签显示 kW |
| 配电柜 / UPS | `/api/env/power` | `pdu1`/`pdu2` 实时相电压/电流；UPS 显示相电压/相电流/负载（不读电池数据） |
| 空调（6 台） | `/api/env/ac` | `ac1`/`ac2` 温度与运行状态，右侧 6 台空调卡片 |
| 电池（中波 + 北仑） | `/api/battery` | `batt` 电压/内阻/温度/健康度，右侧 4 组电池卡片 |
| 告警 | `/api/alerts/center?limit=60` | 3D 设备告警着色、事件流、告警数量 |
| 台站在线 | `/api/stations` | 左侧「台站在线 聊天/语音」 |

- 发射机机柜按「频率 + 主机/备机」匹配对应环境传感器（540 / 1323 / 612 有传感器，其余频率显示 `--`）
- 告警文本含频率时点亮对应主机/备机；含配电/电池/空调/天馈关键词时点亮对应设备
- **已移除自动随机告警**，设备状态只由真实数据推导；底部「告警演练」按钮仍可手动演示，8–15 秒后自动恢复真实状态
- 仍无真实数据的项：发射机输出/反射功率、驻波比、天馈前向功率，界面显示 `--`（不伪造）

**与通讯软件的联动**（`static/index.html`）：
- 侧栏「数字孪生」对应 `#p-twin` 面板；iframe 首次点击才加载 `/twin?embed=1`，切走只隐藏、不销毁
- 父页面通过 `postMessage` 发送：`station`（当前台站）、`alerts`（WS 新告警）、`focus-alert`（点击告警定位）
- 孪生加载完成回发 `twin-ready`；未打开期间新告警缓存最近 20 条，打开后补发
- 告警文本包含频率（540/711/1134/1521/612/1323/1251/801）时点亮对应主机/备机（含「备」字定位备机），不包含时只写入事件流
- 告警中心每行可点击，自动切到孪生面板并定位到对应机柜

**性能与兼容**：
- 约 600+ draw call；桌面和中端手机可跑，低端平板可能掉帧、发热
- 页面使用 `importmap` + ES Module，浏览器 / Android WebView 需 Chrome 89+
- Android 端已开启 `cleartext` 和 `allowMixedContent`，可内嵌 `http://192.168.1.145:8010/twin`
- 低配优化方向：像素比降到 1.25、指示灯减半或合批、标签刷新降到 30Hz、页面隐藏时暂停 rAF
- 离线不可用：孪生页面与数据接口都在 145，设备必须能访问服务器

---

## 5. 前端说明（static/index.html）

单文件，无构建步骤，改完刷新即可生效（App 内需重新打包）。`/` 已返回 `Cache-Control: no-cache`，避免浏览器一直用旧页面。

### 5.1 页面结构

- `#login` 登录页：服务器地址输入 + 测试、台站选择、昵称、**账号/密码（选填）**、进入系统
- `#app` 主界面：左侧按组导航 + 顶栏 + 右侧面板
  - 总览 `#p-home`
  - 通讯：文字聊天 `#p-chat`、实时对讲 `#p-voice`、小智 `#p-xz`
  - 监控：环境与电池 `#p-data`（原「环境监控 + 电池管理」合并为一页，含台站切换）、仪表巡检 `#p-inspect`（外嵌智能仪表识别系统）、3D看板 `#p-twin`、工具门户 `#p-portal`
  - 告警：告警中心 `#p-alerts`
  - 管理：配置中心 `#p-cfg`、聊天记录 `#p-logs`、账号管理 `#adminModal`
- 顶栏 `#topbar`：当前页面、台站在线数、今日告警数、时钟、连接状态
- `#callOverlay` 实时对讲浮层（成员头像、静音、结束）
- `#xzFloat` 小智右下浮窗（105 同款）：标题栏 ⚙ 台站过滤 / – 最小化 / × 关闭；**拖拽标题栏可移动**（位置存 `localStorage["xz_float_pos_v1"]`，自动限制在窗口内），右下角可拖拽缩放并记忆尺寸；侧栏已不再提供「小智」按钮，入口为登录后自动打开、总览快捷卡片和右下角浮标
- `#xzFrame` 浮窗内嵌页；登录 1.2 秒后自动打开并连接；最小化保留连接，关闭则卸载 iframe 并停止播报
- `#xzFab` 浮窗关闭/最小化后的入口，显示连接状态点
- `#toast` 全局提示

人工播报卡片在「环境监控」实时页底部，显示最近人工播报记录，与小智原生故障播报区分。

自己发出的消息带已读状态：私聊显示「已读 / 未读」，广播显示「已读 N/M」（M 为其他台站数）。只有真正打开该会话且页面可见时才会标记已读。

**身份规则**：登录账号且角色含 `admin` → 身份固定为「管理员」（不再选台站），可联系所有台站；不填账号 → 保持原来的选台站进入（匿名）。台站端的会话/通话列表会多出一个「管理员」项。

### 5.2 服务器地址机制

```js
const NATIVE = /^(capacitor|file):/.test(location.protocol) || !!window.Capacitor;
localStorage["sl_server"]   // 使用者填写的地址，优先级最高
```

- **网页端**：默认取 `location.origin`，地址栏已填好；也可手动改
- **App 端**：必须首次填写，保存后自动复用
- 侧栏「服务器设置」可回到登录页重新填写（会断开当前连接）
- 所有请求通过 `api(path)` / `wsUrl(path)` 拼接，**不要在代码里硬编码地址**

### 5.3 响应式断点

| 断点 | 目标设备 | 布局 |
|---|---|---|
| ≥900px | iPad 横屏 / 桌面 | 聊天页双栏：左侧 220px 会话列表（带最后一条消息摘要），右侧消息区 |
| 721–1023px | iPad 竖屏 | 侧栏收为 68px 纯图标 |
| ≤720px | 手机 | 侧栏 60px 纯图标，卡片单列或双列 |
| ≤420px | 小屏手机 | 全部单列 |
| `pointer:coarse` | 触屏 | 输入框字号 16px（防 iOS 缩放）、按钮热区加大 |

### 5.4 消息提醒

收到**别人**发来的消息，且当前没在看着那个会话时，会同时触发以下提醒（自己发的不触发）：

| 提醒 | 实现 | 说明 |
|---|---|---|
| 未读红点 + 数字角标 | `unread{}` 计数 + `.badge` | 会话列表里**每个台站**独立显示；切到该会话、窗口重新聚焦、或切回聊天面板即清零 |
| 屏幕中央气泡 | `#unreadTip` | 有未读时固定在屏幕正中，呼吸式闪烁「你有 N 条未读消息」；**点一下直接跳到第一个未读会话并清零** |
| 提示音 | Web Audio 合成（880/1180Hz 两声短音） | 无音频文件依赖，不会 404；受浏览器自动播放策略限制，需先有一次点击（登录时已初始化） |
| 桌面通知 | `Notification` API | 仅在页面在后台/失焦时弹出；需 HTTPS（8443）或 App 环境 |
| 标题闪烁 | `document.title` 交替 | 后台时在「● 新消息」与「(N) 新消息 · 台站互联」之间切换 |
| 震动 | `navigator.vibrate([60,50,60])` | 仅私聊触发；桌面浏览器不支持则静默跳过 |

- **来电提醒**：收到 `call` 信令时循环播放双音铃声（540/700Hz，每 1.6 秒一轮）+ 震动 + 后台桌面通知「来电：邀请你语音通话」；接听 / 拒接 / 挂断 / 对方离线时立即停止（`ringStart()` / `ringStop()`）
- 主叫侧有回铃音：`ringbackStart()` 每 3 秒播一声 450Hz 短音（约 0.8 秒），收到 `accept` / `reject` / `hangup` / 连接失败时立即停止
- 总开关在侧栏「**提醒：开 / 提醒：关**」（`#btnNotice`），状态存 `localStorage["sl_notice"]`，默认开
- 未读归属：广播消息只计入「广播」会话，私聊计入对方台站会话；渲染时按 `msgsOf(r)` 过滤，避免服务端历史把广播混进台站会话
- 判定「正在看」= 页面可见 + 窗口有焦点 + 当前会话匹配 + 聊天面板处于激活状态；不满足才计数提醒
- 手机端（≤720px）侧栏底部改成图标按钮，提醒开关是 🔔 图标，仍然可用
- **后台/锁屏推送未实现**：需要厂商推送通道（鸿蒙得接华为 Push Kit 或做原生 `.hap`），当前只在页面打开时提醒

### 5.5 嵌入式组件（widget.js）

在已有页面 `</body>` 前加一行：

```html
<script src="http://<服务器IP>:8010/static/widget.js" data-station="宁波中波台"></script>
```

- `data-station` 必填，与台站名精确匹配；不填则组件内提供台站下拉
- 脚本地址即服务地址，组件自己推导 WebSocket 地址
- 本地演示：打开 `http://localhost:8010/static/widget-test.html`

---

## 6. Android 客户端（client/）

### 6.1 工程结构

- `capacitor.config.json`：`appId=com.stationlink.app`、`appName=台站互联`、**`webDir=../static`**（直接复用 Python 的静态目录，不复制副本）
- `android/`：原生工程，`applicationId` 同上
- 已做的原生配置：
  - `AndroidManifest.xml`：`android:usesCleartextTraffic="true"`（允许明文 HTTP 访问内网）
  - 权限：`INTERNET`、`RECORD_AUDIO`、`MODIFY_AUDIO_SETTINGS`
  - `server.androidScheme = "http"`，使 WebView 页面源为 `http://localhost`，属于安全上下文，`getUserMedia` 可用
- `android/local.properties` 已写入本机 SDK 路径（该文件不应提交）

### 6.2 本机构建环境（已装好，免 sudo）

| 组件 | 路径 | 版本 |
|---|---|---|
| JDK | `~/devtools/jdk-21.0.13+9/Contents/Home` | Temurin 21 |
| Android SDK | `~/devtools/android-sdk` | platform 34/35、build-tools 34.0.0/35.0.0、platform-tools |
| Node / npm | 系统安装 | v26.13.0 / 11.20.0 |

**注意**：未安装 Android Studio，全部命令行构建。

为提升国内下载成功率，改过两处（可保留）：

- `android/gradle/wrapper/gradle-wrapper.properties`：Gradle 发行包换成腾讯镜像
- `android/build.gradle`：仓库优先走阿里云 Maven 镜像

### 6.3 构建命令

```bash
export JAVA_HOME="$HOME/devtools/jdk-21.0.13+9/Contents/Home"
export ANDROID_HOME="$HOME/devtools/android-sdk"
cd client
npx cap sync android        # 把最新 static/ 同步进 App（改前端后必须执行）
cd android
./gradlew assembleDebug
```

产物：`client/android/app/build/outputs/apk/debug/app-debug.apk`

当前下载包：`http://192.168.1.145/dl/station-link.apk`（2026-11-20 构建，含数字孪生入口）。孪生页面由 145 远程加载，只改 `twin.html` 不需要重打 APK；改 `index.html` 仍需 `npx cap sync android` + 重新打包。

发布正式包还需要：生成签名密钥 → 配置 `signingConfigs` → `./gradlew assembleRelease`。当前只有 debug 包，可用于内测安装。

### 6.4 iOS 现状

**未构建。** 本机只有 Command Line Tools，没有完整 Xcode。补齐步骤：

1. App Store 安装 Xcode（体积大，需 Apple ID）
2. `sudo xcode-select --switch /Applications/Xcode.app/Contents/Developer`
3. 安装 CocoaPods：`sudo gem install cocoapods`
4. `cd client && npx cap add ios && npx cap open ios`
5. 在 Xcode 中配置签名团队；`Info.plist` 增加：
   - `NSMicrophoneUsageDescription`（麦克风用途说明）
   - `NSAppTransportSecurity → NSAllowsArbitraryLoads = true`（允许内网 HTTP）
6. 真机调试需 Apple 开发者账号或免费签名（7 天有效期）

---

### 6.5 鸿蒙设备说明（重要）

现场平板若为 **HarmonyOS 5 / 6（NEXT 内核）**，系统已移除 AOSP 兼容层，**无法安装 APK**，也不会被 `adb` 识别（鸿蒙用 `hdc`）。三条可选路径：

| 方案 | 说明 | 状态 |
|---|---|---|
| 浏览器 + HTTPS | 打开 `https://192.168.1.145:8443/`，聊天/看板/提醒可用，语音需授权麦克风 | **推荐**，无需改动 |
| 卓易通（兼容层） | 从应用市场装「卓易通」，再装 APK；深层能力（麦克风、后台）兼容性不确定 | 用户侧验证中 |
| 原生 `.hap` | ArkTS + DevEco Studio 重写，接口可复用，语音要重做 | 未开始，工作量大 |

> 结论：鸿蒙平板优先用 HTTPS 网页版；APK 只对 Android 设备有效。

---

## 7. 部署与运维

### 7.1 正式环境（PVE 容器 145）

| 项 | 值 |
|---|---|
| 宿主节点 | PVE `pve205`，CT ID **145**，主机名 `debian-12-stationLink` |
| 系统 | Debian 12 (bookworm)，Python 3.11.2 |
| 时区 | `Asia/Shanghai`（CST，已用 `timedatectl set-timezone Asia/Shanghai` 修正；**默认为 UTC，会让聊天/通话时间少 8 小时**） |
| 规格 | 2 vCPU / 2 GB 内存 / 8 GB 磁盘 |
| 网络 | 桥接 `vmbr0`，静态 `192.168.1.145/24`，**网关 `192.168.1.254`** |
| 代码目录 | `/opt/station-link` |
| 虚拟环境 | `/opt/station-link/venv` |
| 数据库 | `/opt/station-link/data/station-link.db`（聊天/通话记录，随目录备份） |
| 服务 | `station-link.service`（systemd，已 enable，崩溃自动重启） |
| 日志 | `/var/log/station-link.log` |
| 访问地址 | `http://192.168.1.145:8010/`（App 用） / `https://192.168.1.145:8443/`（网页语音用） |
| HTTPS | nginx 1.22 反向代理，TLS 终止在 8443，转发到 `127.0.0.1:8010` |
| 证书 | `/etc/ssl/station-link/server.crt` + `server.key`（自签，SAN: IP 192.168.1.145，有效期至 2029-02-19） |
| SSH | root 免密（维护机公钥已加入 `/root/.ssh/authorized_keys`） |

> **网关是 254 不是 1**：这个网段的出口是 H3C 设备 `192.168.1.254`，`192.168.1.1` 在该网段不存在（ARP 无应答，表现为 `Destination Host Unreachable`）。重建容器时务必填 254。

**常用命令**（在容器内或 `pct exec 145 -- ...`）：

```bash
systemctl status station-link
systemctl restart station-link
tail -f /var/log/station-link.log
ss -lntp | grep 8010
```

### 7.2 更新代码

本机没装 rsync，用 tar 管道上传（在 Mac 上执行）：

```bash
tar czf - -C /Users/msq/Projects/station-link \
    --exclude venv --exclude client --exclude __pycache__ --exclude '*.apk' --exclude '.git' . \
  | ssh root@192.168.1.145 'tar xzf - -C /opt/station-link && systemctl restart station-link'
```

只改了 `static/` 前端时同样适用，restart 后浏览器刷新即可（App 需重新打包）。

只更新孪生页面时可只传单文件，无需重启（`/twin` 是 `FileResponse`，每次请求读磁盘）：

```bash
scp static/twin.html root@192.168.1.145:/opt/station-link/static/twin.html
```

孪生文件备份：`/opt/station-link/static/twin.html.bak-20261120`；整站升级前备份：`/opt/station-link/backup-20261120/`。

### 7.3 容器内环境说明

- **apt 源已换成阿里云**：`/etc/apt/sources.list`，原文件备份为 `/etc/apt/sources.list.bak`。Debian 官方源在此网络下下载极慢（装 `python3-venv` 单次耗时数分钟以上）。
- **pip 用阿里云 PyPI** 安装（命令里带 `-i https://mirrors.aliyun.com/pypi/simple/`），未写入全局配置，重装依赖时记得加。
- 已装系统包：`python3-venv`、`python3-pip`、`curl`。
- 依赖版本：fastapi 0.162.5 / uvicorn 0.54.0 / httpx 0.28.1。

### 7.4 部署自检清单

```bash
# 容器内
curl -s http://127.0.0.1:8010/api/stations
# 外部（与服务器路由可达的机器）
curl -sI http://192.168.1.145:8010/ | head -1
curl -sI http://192.168.1.145:8010/twin | head -1
curl -sI http://192.168.1.145:8010/static/vendor/three.module.js | head -1
curl -s -D- -o /dev/null -H 'Origin: http://localhost' http://192.168.1.145:8010/api/stations | grep -i access-control
```

### 7.5 HTTPS 入口（网页端语音必需）

浏览器规定：非 HTTPS 页面不允许调用麦克风（`getUserMedia`），因此网页版语音必须走 HTTPS。**App 不受此限制**（WebView 源是 `http://localhost`，属于安全上下文）。

做法：不动 Python 服务，用 nginx 在 **8443** 做 TLS 终止，反向代理到同一个 `127.0.0.1:8010`，所以 HTTP 与 HTTPS 共用同一个进程和同一份聊天状态。

```
浏览器/App ──https:8443──> nginx ──http:8010──> uvicorn(单实例)
           └─http:8010──────────────────────────> uvicorn(同一实例)
```

配置文件 `/etc/nginx/conf.d/station-link.conf`，要点：`proxy_http_version 1.1` + `Upgrade`/`Connection` 头（WebSocket 必需）、`proxy_read_timeout 3600s`。

**为什么不直接把 8010 改成 HTTPS**：App 的 WebView 不信任自签证书，改后 App 会直接连不上（除非每台设备都装 CA）。所以保留 8010 HTTP 给 App，新增 8443 HTTPS 给网页。

**访问方式**：

- 网页：`https://192.168.1.145:8443/`，首次会报「证书不受信任」→ 高级 → 继续前往（仅警告一次）
- App：仍填 `192.168.1.145:8010`，无需改动

**证书信任（可选，消除警告）**：

- 证书文件已复制到项目根目录 `station-link.crt`
- Android：设置 → 安全 → 加密与凭据 → 安装证书 → CA 证书 → 选择该文件
- iOS：把 `.crt` 发到设备 → 安装描述文件 → 设置 → 通用 → 关于本机 → 证书信任设置 → 启用完全信任
- macOS：钥匙串访问导入后设为「始终信任」

**续期 / 重签**（825 天，2029-02 到期）：

```bash
cd /etc/ssl/station-link
openssl req -x509 -newkey rsa:2048 -sha256 -days 825 -nodes \
  -keyout server.key -out server.crt \
  -subj "/C=CN/ST=Zhejiang/O=StationLink/CN=192.168.1.145" \
  -addext "subjectAltName=IP:192.168.1.145,IP:127.0.0.1,DNS:localhost" \
  -addext "extendedKeyUsage=serverAuth"
chmod 600 server.key && systemctl reload nginx
```

### 7.6 容器 DNS 注意事项

这个网络**阻断 UDP/53**，只放行 TCP/53。容器默认的 `nameserver 223.5.5.5` 会让 `apt`/`pip` 报 `Temporary failure resolving`。修复：

```bash
printf "options use-vc\nnameserver 223.5.5.5\n" > /etc/resolv.conf
```

`options use-vc` 强制 DNS 走 TCP。**重建容器或重启后 PVE 会重写 `/etc/resolv.conf`，需要重新执行一次**。

### 7.7 部署时踩过的坑

| 现象 | 原因 | 处理 |
|---|---|---|
| 容器 ping 不通、SSH 连不上 | 网关填了 `192.168.1.1`，该地址不存在 | 改为 `192.168.1.254`；用 `ip neigh` 扫同网段找路由器 MAC 可定位 |
| 容器能通同网段、不能出外网 | 同上，无默认路由 | 同上 |
| `apt-get install` 卡住数分钟 | Debian 官方源慢 | 换阿里云镜像 |
| `python3 -m venv` 报 ensurepip 缺失 | 未装 `python3.11-venv` | `apt install python3-venv` |
| `apt`/`pip` 报 `Temporary failure resolving` | 网内屏蔽 UDP/53 | `/etc/resolv.conf` 加 `options use-vc` |
| 网页版点「发起通话」无反应 | HTTP 非安全上下文，浏览器禁用麦克风 | 改用 `https://192.168.1.145:8443/` 或 App |
| PVE 页面右上角显示 Start | 容器处于停止状态 | 点启动或 `pct start 145` |

其他注意事项：

- 防火墙需放行 TCP 8010（HTTP/App）和 8443（HTTPS/网页），容器级 `Firewall` 与节点级 `pve205` 两层都看
- 上游 `192.168.1.105` / `192.168.1.135` 必须可达（已实测容器可直连 105，时延 <1ms；135:8002 端口亦连通）
- 聊天与通话记录已落 SQLite（`/opt/station-link/data/`），`systemctl restart` 不再清空；备份方式见 4.5

---

## 8. 已知限制与技术债（接手后建议优先处理）

| # | 问题 | 影响 | 建议 |
|---|---|---|---|
| 1 | ~~聊天记录只存内存~~ **已修复**：聊天记录与通话记录均落 SQLite（见 4.5），重启不丢 | — | 需要长期留存可加定时清理/归档 |
| 2 | ~~每个台站只保留一个 WebSocket~~ **已修复**：`clients` 改为 `station -> [ws]` 列表，同台站多端同时在线都能收发；只有最后一个连接断开才广播「离线」 | — | — |
| 3 | 消息正文用 `innerHTML` 渲染，未转义 | 存在 XSS 风险（内网可控） | 统一走已加的 `esc()` |
| 4 | 语音只用了 Google 公网 STUN | 纯内网（无外网）时可能握手失败 | 换成内网 STUN/TURN，或同网段直接用 host 候选 |
| 5 | 实时对讲为多人全互联，无 TURN 中继 | 跨 NAT/跨网段时可能连不上 | 需要时部署内网 STUN/TURN |
| 6 | `/ws/chat` 不校验 `station` 合法性 | 可自定义任意台站名接入 | 加入 `STATIONS` 校验 |
| 7 | CORS 全开 `*` | 任意网页可调用接口 | 收敛来源 |
| 8 | ~~手机端（≤720px）隐藏了侧栏底部区域~~ **已修复**：改为图标按钮（⚙ 设置 / 👤 管理 / 🔔 提醒 / 🚪 退出） | — | — |
| 9 | 鉴权只覆盖管理接口：聊天/语音 WebSocket 仍允许匿名接入 | 内网任何人仍可直接选台站进入聊天与通话 | 强制登录需给 WS 加 token 校验 + 前端拦截 |
| 10 | debug 包未签名发布 | 不能上架，仅内测 | 正式发布需配置签名 |
| 11 | 3D 孪生只做了宁波中波台 | 其他台站显示「场景建设中」占位 | 按台站补布局与设备数据 |
| 12 | 3D 看板已接入环境/配电/UPS/空调/电池/告警/发射机真实数据（功率、反射、驻波比、电压、电流）；天馈专项指标仍无上游数据 | 天馈相关显示 `--` | 接 105 或其它上游真实字段 |
| 13 | 告警→机柜定位依赖文本含频率 | 大部分告警只能进事件流，无法精确点亮机柜 | 补「设备/来源 → 频率」映射表 |
| 14 | 3D 场景约 600+ draw call，未做低配模式 | 老旧平板可能掉帧、发热 | 降像素比、指示灯合批、标签降频、后台暂停 |
| 15 | 145 删除告警只删本地库 + 黑名单 | 105 的 `alerts.csv`/105 页面仍有该条 | 需要在 105 侧删除时，另接其密码 + CSV 行号 |
| 16 | 145 与 105 都能改推送/日报/屏蔽配置 | 两边同时改时以最后一次保存为准 | 145 保存前已做冲突检查；后续收敛入口 |
| 17 | HTTP `8010` 不是安全上下文 | 浏览器禁用麦克风，只影响录音对话 | 用 `https://145:8443` 或 App |
| 18 | 小智后台播报可能被浏览器自动播放策略拦截 | 首次可能无声 | 点一下页面/小智面板解锁；App 一般不受限 |
| 19 | 同一浏览器多标签页共用 `xiaozhi_device_id` | 多个小智终端连接可能互抢 | 小智浮窗保持单标签使用，或后续加每标签随机 ID |
| 20 | 小智浮窗「×」会卸载 iframe | 关闭后不再接收/播报；最小化不受影响 | 需要后台播报时用「–」最小化 |

---

## 9. 常见问题排查

| 现象 | 排查顺序 |
|---|---|
| App 登录页「测试」失败 | 1. `curl http://<IP>:8010/api/stations` 是否通 2. 手机与服务器是否同网段 3. 服务器防火墙 4. 地址是否漏写端口 |
| `192.168.1.145` 整台机器 ping 不通、SSH 也连不上 | 1. `pct status 145` 容器是否 running 2. 容器内 `ip route` 默认网关是否 `192.168.1.254` 3. 容器级/节点级防火墙 |
| 网页能打开、App 打不开 | 后端是否已重启（旧进程没有 CORS 头），检查 `access-control-allow-origin` |
| 聊天连上但收不到消息 | 浏览器控制台看 WebSocket 是否 101；确认选的是同一个台站名（多端同台站已支持） |
| 语音点了没声音 | 是否授权麦克风；纯内网环境受 STUN 影响（限制 #4）；查看 `chrome://webrtc-internals` 或 Android 日志 |
| 数据看板全是「不可达」 | 上游 `192.168.1.105` 各端口是否通；`config.py` 地址是否与现场一致 |
| 播报提示失败 | 上游 `192.168.1.135:8002` 是否可达；`station` 必须与 `STATIONS` 完全一致 |
| 改了前端但 App 没变化 | 忘记执行 `npx cap sync android` 再打包 |
| 登录提示「用户名或密码错误」 | 确认账号存在（`/api/users`）、密码 ≥6 位；忘记密码按 4.6 的重置脚本处理 |
| 管理页 401 / 登录后刷新又要求登录 | token 只存内存且 12 小时过期，服务重启后需重新登录 |
| 看不到「管理」按钮 | 当前账号角色不含 `admin`；窄屏时是侧栏底部的 👤 图标 |
| 管理员看不到台站回复 | 确认台站端在「管理员」会话里发；消息推送按台站名匹配（区分「管理员」与「管理员登录」等字样） |

---

## 10. 交接清单

- [x] 后端可启动、接口与 WebSocket 自测通过
- [x] 网页端功能可用，平板双栏与手机布局已验证
- [x] 服务器地址可配置（改造点：`index.html` 中 `NATIVE` 判断 + `api()` / `wsUrl()`）
- [x] CORS 已启用并在运行进程上验证
- [x] Android debug APK 已构建，包名/权限/资源已校验
- [x] 本机 JDK、Android SDK 路径已固化到 `local.properties`
- [x] 已部署到 PVE 容器 `192.168.1.145`：systemd 自启、日志落盘，首页/接口/CORS/上游代理/WebSocket 均实测通过
- [x] HTTPS 入口已加（nginx 8443 自签证书），HTTPS/WSS 实测通过，网页版可申请麦克风
- [x] 聊天私聊回显 bug 已修复（此前发送者看不到自己发的私聊）
- [x] 消息提醒已加：未读红点/数字角标、提示音、桌面通知、标题闪烁、私聊震动，窄屏与宽屏均已实测
- [x] 同一台站支持多端同时在线（pad + 网页登录同台站，双方都能看到自己发的消息）
- [x] 聊天记录、通话记录已持久化到 SQLite（重启不丢，提供 `/api/history`、`/api/calls` 查询）
- [x] 账号与角色：内置 管理员/值班员 角色与 `admin` 账号，管理员可在「管理」面板增删用户并修改密码（角色仅内置，不支持新建）；管理员可与任意台站聊天、通话
- [ ] Android 真机安装与麦克风授权未验证（现场平板是鸿蒙 6.1，装不了 APK，见 6.5）
- [ ] iOS 工程已生成（`client/ios`，SPM），本机无 Xcode 未编译、未签名（见 2.4）
- [ ] HarmonyOS 工程已生成（`client/harmony`，ArkTS + ArkWeb），本机无 DevEco Studio 未编译（见 2.5）
- [ ] 正式签名包未产出
- [ ] 本机（Mac）上的开发实例仍在运行，与 145 是两套独立服务，需要时手动停

**接手后建议第一步**：现场平板是鸿蒙 6.1（装不了 APK），先用浏览器打开 `https://192.168.1.145:8443/` 跑通 选台站 → 广播消息 → 麦克风授权 → 1 对 1 语音；再用 `admin` 登录验证管理面板。若换 Android 设备，则装 `station-link-debug.apk` 并把地址填成 `192.168.1.145:8010`。

---

## 11. 更新记录

### 2026-11-27

**本轮 3D 看板视觉迭代（已完成并部署 145，`static/twin.html` = `b934eade…`；静态文件，刷新看板即生效，无需重启服务、无需重打 APK）**

- 定位视角：点设备或「定位到设备」自动飞到柜体正面（左列正面朝右、右列朝左），配电柜/电池拉近到柜前避免被机柜遮挡
- 退出定位：近景下点击场景空白处即取消选中并飞回全景，右侧详情恢复提示；「视角复位」同样退出定位
- 状态灯：机柜 / 低压配电柜 / 电池组统一加亮，`toneMapped=false` 保色；青=正常呼吸、黄=预警缓闪、红=告警急闪、灰=待机低亮，灯组后加随状态变色的柔光片
- 标签精简：常态只保留 8 个频率组小标签，悬停或定位时只显示该设备的完整标签（含状态/功率）
- 验证方式：本地 8010 + headless Chrome（CDP）逐项截图/DOM 校验，覆盖 540/612 主机、配电柜、电池组的正常/预警/告警/待机四态
- 详细说明与参数见下方各条

- 3D 看板标签精简：常态只显示 8 个频率组的小标签（仅频率数字、字号 10px，圆点显示组内最严重状态），配电柜/电池组标签默认隐藏；鼠标悬停或「定位到设备」时只显示该设备的完整标签（频率+主/备+状态/功率），移开鼠标或点空白复位后恢复精简，不再堆满功率数字
- 3D 看板状态灯加亮：机柜 LED 尺寸放大到 0.066×0.03，材质 `toneMapped=false` 保持青（正常）/黄（预警）/红（告警）/灰（待机）本色不被 ACES 洗白；灯组后方新增随状态变色的柔光片；四态区分：正常青灯呼吸（0.95~1.7）、预警黄灯缓闪（0.95~1.4）、告警红灯急闪（0.9~1.6）、待机低亮灰（0.25）；顶部状态条同步保持本色（亮度过高会把红灯冲成粉白，故异常灯强度封顶 1.6）
  - 低压配电柜同步：15 个开关灯与底部状态条同样 `toneMapped=false`、共用同一套呼吸/缓闪/急闪节奏，开关组后也加了随状态变色的柔光片（实测配电柜预警时整柜呈琥珀黄，红/青同机柜）
  - 电池组同步：12 个电池单体 + 顶部状态条同样 `toneMapped=false`、同一套节奏并加柔光片；单体面积大，异常亮度单独乘 0.7，避免红灯泛粉
  - 告警灯统一改用更纯的红 `#ff2038`（`applyStatus` 中 `ledHex`，覆盖 LED / 状态条 / 柔光片），大面积灯板在 1.1~1.6 亮度下仍读作红色
- 3D 看板支持**点击空白处退出定位**：设备近景状态下点击场景空白区域，自动取消选中、隐藏高亮并飞回全景视角（右侧详情显示「点击左侧列表或场景中的设备」提示）；「视角复位」按钮同样会退出定位状态
- 3D 看板「定位到设备」改为**正面视角**：点击设备或「定位到设备」后镜头移到柜体正面方向（左列机柜/配电柜/电池移到 +X 侧、正面朝右；右列移到 -X 侧、正面朝左），不再从背面/侧面看；配电柜与电池距离拉近到 2.6，避免被左列机柜遮挡。已本地截图验证 540 主机、612 主机、低压配电柜 01、电池组四类，已覆盖 145 的 `static/twin.html`（静态文件，无需重启，刷新看板即生效）
- 3D 看板右列 612 / 1323 / 1251 / 801 四组主机/备机位置对调（仅互换柜位，状态与数据仍按主机/备机角色匹配）
- 3D 看板左右侧栏支持收起/展开：`运行总览`、`设备详情` 右上角新增 `−` 按钮，收起后左上/右上显示「＋ 运行总览」「设备详情 ＋」，状态记在 `localStorage` 的 `twin_left_collapsed` / `twin_right_collapsed`
- 3D 看板机柜布局调整：左列发射机柜转向右、右列转向左，正面面向中间通道；**低压配电柜也转向右**（z 位置调整为 2.35 / 0.65 避免重叠）；**电池组也转向右**（z 调整为 -1.8，避开配电柜）；每组主机/备机沿通道**并排**（不再前后排列）；不同频率组之间加大间隔（机房深度 9.6→11.0，组间距约 0.64）
- 新增「仪表巡检」模块：侧栏入口 `#p-inspect` 外嵌 `http://192.168.11.69:5000/`（智能仪表识别监控系统），顶部显示运行状态/时段/当前相机/待巡检队列，支持刷新与新窗口打开；首次点击才加载 iframe
  - 该系统的 `/api/status`、`/api/pending_queue` 带 `Access-Control-Allow-Origin: *`，页面直接跨域读取；未新增 145 后端接口
  - **HTTPS 限制**：`https://192.168.1.145:8443/` 无法内嵌 HTTP 页面，会显示提示和「新窗口打开」按钮；请用 `http://192.168.1.145:8010/` 或 App
- 3D 看板新增「待机」状态：发射机功率为 0 的主机/备机标为待机，统一显示灰色（LED 低亮、无脉冲光环、标签与详情显示「待机」）；当前宁波 9 台待机（8 台备机 + 1521 主机）
- 「环境与电池」页新增发射机区：按当前台站显示发射功率、反射功率、驻波比、电压、电流、主/备与采集时间；无环境数据的台站（如 712）也会显示发射机数据；实测宁波 20 台、712台 19 台、宁海台 4 台（0 在线）
- 接入发射机实时数据：145 新增只读接口 `GET /api/transmitter?station=`，查询 `Fszx_HZG` 的 `发射机表` / `频率表` / `发射机最新指标`，返回功率、反射功率、驻波比（由前向/反射反算）、电压、电流；3D 看板机柜详情新增这些指标，标签显示 kW，并按反射比/驻波比着色；145 已安装 `pymysql`
  - 实测：宁波中波台 20 台（含主/备），540 主机 10.18kW、反射 7W、驻波比 1.05；1521 主机无输出标为预警；712台 19 台、宁海台 4 台（无日志）、象山台 4 台
- 3D 看板移除精密空调 ×2、温湿度传感器、天馈系统的 3D 模型（现为 19 个模型：16 机柜 + 电池组 + 2 配电柜）；右侧环境传感器、空调数据卡片保留
- 电池区按台站归属：只有宁波中波台账号或管理员能看到电池（宁波中波台 + 茅洋山两组，同一电池组）；712/宁海/象山账号整块隐藏，管理员切到其他台站显示「暂无电池数据」
- 配电 / UPS 只展示电力数据：环境页与 3D 看板的 UPS 卡片改为相电压/相电流/负载，不再显示电池容量、电池电压、电池电流
- 小智浮窗：标题栏支持拖拽移动，位置记忆并在窗口缩放时自动限制在视口内；侧栏「小智」按钮移除，入口改为总览快捷卡片、右下角浮标和登录后自动打开
- 新增管理员测试告警接口 `POST /api/alerts/test`：写入 145 本地 `alerts` 表并通过聊天 WS 广播（触发弹窗/告警中心），**不推 119、不写 105、不触发 AI 与小智**；已向宁波中波台推 1 条测试告警（id 811569）
- 新告警弹窗：页面右上角弹出告警卡片（台站/类型/描述/时间），最多同时 4 条，12 秒自动关闭、悬停暂停；可点 × 关闭或「查看告警中心」跳转；受侧栏「提醒：开/关」总开关控制
- 环境监控与电池管理合并为「环境与电池」单页：
  - 侧栏只保留一个「环境与电池」入口（`#p-data`），原电池管理面板删除；页面内自上而下：KPI → 传感器 → **发射机** → 配电/UPS → 空调 → 快捷脚本 → 小智播报 → 电池管理
  - 顶部新增台站切换（宁波中波台/712台/宁海台/象山台），选择记忆在 `localStorage["sl_mon_station"]`
  - 环境接口全部支持 `?station=`：`/api/env/devices`、`/api/env/power`、`/api/env/ac`、`/api/realtime`；`/api/battery?station=` 同步预留
  - 未接入的台站（当前 712/宁海/象山）显示「暂未接入环境采集设备」，并提示已预留下述接口；电池区仅宁波中波台账号（和管理员）可见，其他台站账号整块隐藏
  - 新增台站接入方式：9090 的 devices/power/ac 数据带 `station` 字段后，本页选该台站即可自动显示；电池 5000 同理，无需改前端
  - 实测：宁波中波台 8 传感器 / 3 配电 / 6 空调 / 4 电池；712、宁海、象山接口返回空、页面显示待接入
  - 已部署 145（`app.py` + `static/index.html`，已重启 station-link 服务）；App 需重新打包
- 数字孪生改为「3D 看板」：
  - 页面标题、导航、快捷入口、iframe 标题统一改名，副标题 `3D DASHBOARD`
  - 右侧改为可滚动「全量数据区」：设备详情 + 8 路环境传感器 + 配电柜/UPS + 6 台空调 + 4 组电池 + 事件/告警
  - 真实数据接入（15 秒轮询）：`/api/env/devices`、`/api/env/power`、`/api/env/ac`、`/api/battery`、`/api/alerts/center`、`/api/stations`
  - 3D 状态由真实数据推导：机柜按「频率+主/备」匹配传感器，配电/空调/电池/天馈按告警关键词着色
  - 移除自动随机告警，仅保留「告警演练」手动演示（8–15 秒恢复真实状态）；无上游数据的指标显示 `--`，不再伪造
  - 本地浏览器实测：右上「实时数据 · HH:mm:ss」、KPI 温湿度、8 传感器(7 在线)/3 配电/6 空调/4 电池/17 条事件均正常
  - 已覆盖 145 的 `static/twin.html` 与 `static/index.html`（静态文件，无需重启）；**App 需重新 `npx cap sync android` 打包才生效**
- 实时对讲麦克风降噪优化：
  - `getUserMedia` 显式约束：`echoCancellation`/`noiseSuppression`/`autoGainControl`（ideal）、单声道、48kHz、低延迟，并带 Chromium 的 `goog*` 开关
  - 本地 Web Audio 降噪链：高通 **60Hz**（原 80Hz，避免人声发闷）+ 噪声门 + 轻压缩（阈值 -30dB、比率 2.5）
  - 噪声门参数：开门 -46dB、关门 -56dB（滞回）、保持 260ms、关门衰减 0.08（约 -22dB）、检测周期 40ms、开门时间常数 8ms、关门 120ms；判定逻辑抽成纯函数 `gateStep()` 并做了单测
  - 首次点击/按键解锁 AudioContext，保证被叫自动接通也能出声；音频上下文不可用时回退原始流
  - Opus SDP 调参：`stereo=0`、`maxaveragebitrate=32000`、`useinbandfec=1`，弱网更清楚
  - 静音/挂断同时停止处理链（含噪声门定时器）与原始麦克风轨
- 线上：`index.html 2b75a94d…`、`xiaozhi.html 8071d3d9…`、`voice-recorder-processor.js 3e15949b…`、`voice-player-processor.js 94572b78…`、`app.py e3c7ff08…`
- APK：`d280a700d83cc325be5957c46f22d65d`（5,391,850 字节），旧包备份 `station-link.apk.bak-20261127-diag`
- 真机对讲降噪效果尚未验证（需 145 管理员/台站账号实机开麦）
- 平板小智录音"断断续续"排查与修复：
  - 定位到采集 worklet 的低通只有约 3kHz（固定系数 0.35 的一阶滤波），平板远场麦下辅音被削，ASR 听起来断续；改为按实际采样率计算的二阶 RBJ 低通（7kHz，Q 0.707）
  - 页面逐帧自动增益会在 1x~4x 之间跳变，造成音量忽大忽小；改为跨帧平滑 AGC（起 0.25 / 落 0.06，上限 3.5x，峰值低于 0.01 不放大）
  - 录音期间申请 Screen Wake Lock（平板自动锁屏会挂起音频渲染），页面重新可见时自动重申请
  - 看门狗在页面隐藏时不再重建录音链，避免切后台/锁屏后反复重启
  - 新增每 5 秒 `[REC-DIAG]` 日志（帧率/ctxRate/峰值/AGC/WS 缓冲），便于现场定位
  - worklet 加载加 `?v=20261127` 绕过旧缓存
  - 真机实测：worklet 在 Chromium 48000Hz 下稳定 40 帧/2.4s（16.7 帧/秒），1kHz RMS 0.707，无 NaN；页面无 JS 报错
- 平板仍反馈断续后第二轮加固：
  - 播放 worklet 加 **150ms 预缓冲**（`voice-player-processor.js`），网络/服务端出帧抖动时不再每掉一帧就静音；同时统计 `queueMs` 与 `underruns`
  - 服务端 `/ws/xiaozhi` 按 **Opus TOC 真实帧长**解码（兼容 20/40/60ms），不再固定 2880；解码失败会记录，不再静默丢弃
  - 服务端 `?diag=1` 每 10 秒输出上行帧数/最大间隔/>300ms 次数/下行帧数/解码错误，连接关闭时打一行汇总
  - 页面诊断浮层：`/xiaozhi?diag=1` 或**连点标题「智」徽标 5 次**，显示录音 fps、ctxRate、peak、agc、mic 状态、WS 缓冲、播放 queue/underrun/recv
  - 平板 A/B 开关：`?ns=0` 关闭浏览器降噪、`?agc=0` 关闭自动增益，用于判断是否音频处理导致断续
  - 播放 worklet 加载加 `?v=20261127p` 绕过旧缓存
- 平板侧仍需复测：升级 APK 后连续说 30 秒不触屏；若仍断续，打开诊断浮层截图/抄数值（重点 fps≈16.7、ctx=48000、peak>0、underrun 不持续增长），同时看 145 日志 `[xiaozhi-diag]` 的 maxGap/gaps
- 105 电池接口 502 排查（重启后仍复发，已获用户同意打补丁根治，见下方「根治」）：
  - 现象：145 `/api/battery` 5 秒超时返回 502；105 自己的电池页也打不开；不走库的 `/api/battery/installation_date` 仍 200
  - 根因：`battery-web.service`（Flask threaded）用**单个全局 pymysql 连接**跨线程共享，11-26 起持续出现 `Packet sequence number wrong`、`Lost connection to MySQL`、`Protocol error, expecting EOF`；连接损坏后无 read/write timeout，查询永久阻塞且持有 `_db_lock`，线程从 262 涨到 272，5000 端口堆积 CLOSE-WAIT
  - 数据库 124:3309 本身正常（连接 0.02s、SELECT 1 立即返回、无慢查询）
  - 处理：`systemctl restart battery-web`，恢复后线程数 1、`/api/status` 19ms、145 代理 60ms 返回 200
  - **根治（已执行，改的是 105 `battery-web` 代码，已备份）**：
    - `db_manager.py`：`pymysql.connect()` 增加 `connect_timeout=5 / read_timeout=20 / write_timeout=20`，坏连接最多阻塞 20 秒，不再永久挂起
    - `app.py`：`_db_lock` 改为 `threading.RLock()`，新增 `@app.before_request` / `@app.teardown_request`，每个请求进入时加锁、结束时释放（`/static/*` 不加锁），保证同一时刻只有一个线程使用共享连接，消除 `Packet sequence number wrong` / `Protocol error`
    - 备份：`app.py.bak-20261127-battfix`、`db_manager.py.bak-20261127-battfix`（同目录）
    - 回滚：`cd /usr/local/PythonProject/batterycheck/Battery_Web_Display && cp app.py.bak-20261127-battfix app.py && cp db_manager.py.bak-20261127-battfix db_manager.py && systemctl restart battery-web`
    - 验证：重启后线程数 1；60 并发混合请求全部 200（最慢 99ms）；连续 60 秒每 3 秒 8 并发轮询 0 失败；日志无 error；145 `/api/battery` 63ms 返回 200（中波台 2 + 北仑 2，共 4 组）
  - 仍需注意：若上游 MySQL 124:3309 真的不可用，页面会在 20 秒内报错并自动重连，不会再整站卡死；但根治不覆盖数据库自身故障

### 2026-11-26

- 环境监控新增空调快捷脚本 UI：4 个脚本下拉执行
- 电池管理新增：别名修改、安装/更换日期修改、台站 IP 修改（均管理员）
- 新增 145 写接口：`POST /api/battery/installation`、`/api/battery/{id}/update`、`/api/battery/beilun/{id}/update`、`GET/POST /api/battery/station-ip`
- 匿名写保护已验证：上述 POST 均返回 401
- 小智改为右下角浮窗（105 同款）：默认 320×420、自动打开、可缩放、可最小化、关闭卸载；侧栏「小智」直接唤起
- 小智页面重做 UI：绿色/浅色改为 145 深色控制台主题，并做精致化（品牌条徽标、胶囊状态/按钮、卡片渐变与微光、统一 12~16px 圆角、深色原生控件）
- 小智按钮与布局重排：说话按钮与「连续对话」并排、停顿/录音回放两格等宽、音频设置改三行对齐；宽屏 ≥980px 为左对话 + 右 336px 语音面板双栏；嵌入浮窗单独精简
- 小智页面深色主题先行上线（`03e7eeda…`），精致化为 `ed147ffc…`，按钮布局重排后为 `c02cb120…`
- 数字孪生新增两台低压配电柜（pdu1/pdu2），接入 9090 稳压柜 1/2 的实时电压电流
- 新增 iOS 工程 `client/ios`（Capacitor 7.6.10 + SPM）：bundle id `com.stationlink.app`、显示名「台站互联」、麦克风/本地网络权限、ATS 放行 HTTP、浅色状态栏、AVAudioSession 外放、静态资源已同步；本机无 Xcode 暂未编译
- 新增 HarmonyOS 工程 `client/harmony`（Stage 模型 ArkTS + ArkWeb）：bundleName `com.stationlink.app`、麦克风/联网权限、`network_config.json` 放行明文 HTTP、自动播报、深色状态栏、加载/重试页；本机无 DevEco Studio 暂未编译
- 线上：`app.py e4a98c4f…`、`index.html 934466ab…`、`xiaozhi.html c02cb120…`、`twin.html b934eade…`
- APK：`b94c3f54bfd9c140291f1a18680cbdd5`（5,366,434 字节），旧包备份 `station-link.apk.bak-20261126-xzbtn`

### 2026-11-25

- 145 改为深色专业控制台：总览、分组侧栏、顶栏状态
- 实时对讲：多人全互联，呼叫自动接通；本地 WAV 提示音播完再接通，不再经过小智
- 小智接入：侧栏面板、WS 代理、旧 WebView PCM 转码、登录后后台常驻播报、台站过滤
- 告警原生模块：共享确认、删除黑名单、检测开关、日期筛选
- 环境监控：8 传感器、配电/UPS、空调、历史双曲线
- 电池管理：汇总、阈值修改/恢复默认
- 配置中心：推送 / 日报 / 频率屏蔽；工具门户
- 写入均要求管理员；145 保存前检查 105 配置是否已变化
- 过渡期约定见第 0 节：105 保持正常可用
- 线上：`app.py 8e3c2717…`、`index.html b9d219de…`、`xiaozhi.html 80f5cce5…`
- APK：`18a5a652dadc7b4762fd70b9960dd301`（5,311,815 字节）

### 2026-11-20

- 新增「数字孪生」：Three.js 双列 16 机柜场景，当前只开放宁波中波台
- 主应用「数字孪生」改为内嵌 iframe 面板，支持台站同步、WS 新告警推送、点击告警定位机柜
- 其他台站在孪生面板显示「3D 场景建设中」占位，不加载 iframe
- 修复内嵌模式误隐藏底部「视角复位 / 自动旋转 / 告警演练 / 全屏」按钮
- 重新构建并发布 APK：`http://192.168.1.145/dl/station-link.apk`（4.2MB，含孪生入口）

### 2026-11-19

- 补充告警中心与 AI 处置建议说明：`alerts` 表、`/api/alerts/center`、`/api/alerts/suggest`、`alert_watcher()` 轮询链路、138 `pi-chat` 调用与实测延迟（功能于 11-17 上线，本次仅补文档）

### 2026-11-17

- 新增聊天记录查询（管理员）：侧栏「聊天记录」面板，支持关键词、台站/广播、起止日期，接口 `/api/history/search`
- 修复已读功能导致聊天窗口卡屏：前端本地立即记账、服务端只对新增已读回推一次，避免两端反复触发重绘
- 新增消息已读：私聊显示「已读/未读」，广播显示「已读 N/M」；新增 `message_reads` 表，已读状态持久化
- 修复台站看不到与「管理员」的历史消息：WS 连接时历史只推 广播 + 台站，管理员不在 `STATIONS` 中被漏掉；同时房间历史改为只取双方私聊，避免串看其他台站
- 服务器时区由 UTC 改为 `Asia/Shanghai`（此前聊天/通话时间少 8 小时）；改前写入的历史记录仍为 UTC 时间
- 聊天气泡：短消息气泡会被「昵称 · 时间」行撑宽，看起来末尾多出空格；改为气泡按内容收缩（网页端与嵌入式组件同步修复）
- 语音播报区分人工/故障：人工播报转发时自动加「人工播报：」前缀；新增 `tts_log` 表与 `/api/tts/log`，数据面板显示最近人工播报记录
- 私聊消息发送方看不到自己的消息：`relay()` 增加发送方回显，广播去重
- 消息提醒：未读红点/数字角标（按台站）、屏幕正中闪烁气泡（点击跳未读会话）、提示音、桌面通知、标题闪烁、私聊震动
- 来电铃声（被叫）+ 回铃音（主叫），接听/拒接/挂断即停
- 同台站多端同时在线：`ChatManager.clients` 改为 `station -> [ws]`，仅最后一个连接断开才广播离线
- 聊天记录、通话记录持久化到 SQLite（`messages` / `calls`），新增 `/api/history`、`/api/calls`
- 新增 HTTPS 入口：nginx 8443 + 自签证书，网页版因此可以申请麦克风；8010 仍走 HTTP 给 App
- 新增账号与角色：`roles` / `users` 表、`/api/login` 等接口，内置 `admin/admin123` 与「管理员/值班员」角色；管理面板支持增删用户、修改密码（角色仅内置，不支持新建）；管理员身份可直接联系各台站
- 窄屏（≤720px）侧栏底部入口改为图标按钮，管理入口不再被隐藏
- 首页加 `Cache-Control: no-cache`；登录页小屏可滚动，修复「进入系统」被裁切
- APK 重新打包并发布：`http://192.168.1.145/dl/station-link.apk`（含本次「移除添加角色」与「人工播报前缀 / 播报记录」改动）

### 2026-11-13

- 修复登录页 `<h1>` 未闭合导致的布局崩溃
- 平板/手机响应式适配，≥900px 聊天双栏布局
- 服务器地址可配置（登录页填写，不写死 IP）
- 部署到 PVE 容器 `192.168.1.145`（systemd 托管、日志落盘、网关修正为 192.168.1.254）
- Capacitor Android 工程与 debug APK 产出

---

## 12. 明天继续（2026-11-26）

优先级从高到低：

1. **实机验证写入**：用 145 管理员账号分别试一次告警检测开关、删除告警、空调开关/温度/风档、电池阈值；确认页面提示与状态刷新正常。
2. ~~空调快捷脚本 UI~~（2026-11-26 已完成）
3. ~~电池别名、安装日期、台站 IP~~（2026-11-26 已完成）
4. **旧告警清理**：105 `/api/cleanup/old_alerts`，需要 105 管理员密码；按“只在 145 入口操作”的约定接。
5. **105 侧删除告警**：如需真正删 105 CSV，需要 105 管理员密码和 CSV 行号，单独设计。
6. **过渡期收敛**：145 验收完成后，再确定是否把 105 配置入口停用。
7. 观察小智后台播报：多标签页、自动播放拦截、长时间后台后的连接恢复。
8. 文档继续同步：本文件与 `更新文档-2026-11-17.md` 第 10 节。
