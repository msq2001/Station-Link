# -*- coding: utf-8 -*-
"""台站互联服务配置"""
import os
from pathlib import Path


def _load_env():
    """读取项目根目录 .env（简单 KEY=VALUE，无第三方依赖；已存在的环境变量优先）"""
    env_file = Path(__file__).with_name(".env")
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("\"").strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_env()

# 台站列表（与文档中小智播报 Station 取值精确一致）
STATIONS = ["宁波中波台", "712台", "宁海台", "象山台"]

# 本服务监听端口
PORT = 8010

# 现有服务上游地址（来自接口文档，接入时按实际 IP 修改）
UPSTREAM = {
    "realtime": "http://192.168.1.105:9090/api/v1/realtime",
    # 机房环境监控服务（9090）
    "sensor": "http://192.168.1.105:9090",
    "alerts": "http://192.168.1.105:5001/api/latest_alerts",
    "alert_base": "http://192.168.1.105:5001",
    "portal_base": "http://192.168.1.105:9000",
    "battery": "http://192.168.1.105:5000/api/status",
    "battery_base": "http://192.168.1.105:5000",
    "tools": "http://192.168.1.105:9000/api/tools",
    "tts": "http://192.168.1.135:8002/xiaozhi/alarm/",
    # 仪表巡检（智能仪表识别监控系统，数据源）
    "inspect": "http://192.168.11.69:5000",
    # 上级平台告警推送（自签名证书，推送时 verify=False）
    "alarm_push": "https://192.168.1.119:7443/ServerCommand/Alarmnotification",
    # AI 告警建议（OpenAI 兼容接口，模型 pi-chat，支持推理与图片，输入 140k / 输出 16k）
    "ai_suggest": "http://192.168.1.138:8798/v1/chat/completions",
    # 小智语音服务（WebSocket 虚拟终端，由 145 后端代理）
    "xiaozhi_ws": "ws://192.168.1.135:8000/xiaozhi/v1/",
    # 小智设备台站归属（空白数组=接收所有台站）
    "xiaozhi_station": "http://192.168.1.135:8002/xiaozhi/device_station/",
}

# AI 模型名（/v1/models 中列出的 id）
AI_MODEL = "pi-chat"

# 发射机实时数据（Fszx_HZG 只读视图，和电池库同一个 MySQL 实例）
TRANSMITTER_DB = {
    "host": os.getenv("HZG_DB_HOST", "192.168.1.124"),
    "port": int(os.getenv("HZG_DB_PORT", "3309")),
    "user": os.getenv("HZG_DB_USER", "fszx01"),
    "password": os.getenv("HZG_DB_PASSWORD", ""),
    "database": os.getenv("HZG_DB_NAME", "Fszx_HZG"),
    "charset": "utf8mb4",
}
