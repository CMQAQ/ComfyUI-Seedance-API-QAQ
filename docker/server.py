"""
TOS 上传代理服务
部署在群晖 NAS Docker 中，持有 TOS 凭证，为内网 ComfyUI 节点提供文件上传代理。

启动方式:
  python server.py
  或通过 Docker 启动（见 Dockerfile）
"""

import json
import os
import time
import traceback
from functools import wraps

from flask import Flask, request, jsonify
import tos

# ============ 读取配置 ============
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

if not os.path.isfile(CONFIG_PATH):
    print(f"[错误] 配置文件不存在: {CONFIG_PATH}")
    print("请复制 config.example.json 为 config.json 并填入真实配置")
    exit(1)

with open(CONFIG_PATH, "r", encoding="utf-8") as f:
    config = json.load(f)

TOS_ENDPOINT = config.get("tos_endpoint", "tos-cn-beijing.volces.com")
TOS_BUCKET = config.get("tos_bucket", "seedance-temp")
TOS_AK = config.get("tos_ak", "")
TOS_SK = config.get("tos_sk", "")
PROXY_TOKEN = config.get("proxy_token", "")
PORT = config.get("port", 9527)
MAX_FILE_SIZE_MB = config.get("max_file_size_mb", 200)

if not TOS_AK or not TOS_SK:
    print("[错误] config.json 中缺少 tos_ak 或 tos_sk")
    exit(1)

if not PROXY_TOKEN:
    print("[警告] proxy_token 为空，代理服务无鉴权保护！")

# ============ Flask 应用 ============
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_SIZE_MB * 1024 * 1024


def require_token(f):
    """Token 鉴权装饰器"""
    @wraps(f)
    def decorated(*args, **kwargs):
        if not PROXY_TOKEN:
            return f(*args, **kwargs)
        token = request.headers.get("X-Proxy-Token", "")
        if token != PROXY_TOKEN:
            return jsonify({"error": "鉴权失败，token 无效"}), 403
        return f(*args, **kwargs)
    return decorated


def get_tos_client():
    region = TOS_ENDPOINT.replace("tos-", "").split(".")[0]
    return tos.TosClientV2(ak=TOS_AK, sk=TOS_SK, endpoint=TOS_ENDPOINT, region=region)


@app.route("/upload", methods=["POST"])
@require_token
def upload():
    """接收文件并上传到 TOS，返回公网 URL"""
    if "file" not in request.files:
        return jsonify({"error": "请求中缺少 file 字段"}), 400

    file = request.files["file"]
    if not file.filename:
        return jsonify({"error": "文件名为空"}), 400

    # 生成唯一对象键
    ext = os.path.splitext(file.filename)[1].lower()
    object_key = f"seedance/{int(time.time())}_{file.filename}"

    # 读取文件内容到内存
    file_data = file.read()
    file_size = len(file_data)
    print(f"[上传] {file.filename} ({file_size / 1024 / 1024:.1f}MB) -> {object_key}")

    try:
        client = get_tos_client()
        client.put_object(
            bucket=TOS_BUCKET,
            key=object_key,
            content=file_data
        )

        public_url = f"https://{TOS_BUCKET}.{TOS_ENDPOINT}/{object_key}"
        print(f"[上传] 成功: {public_url}")
        return jsonify({"url": public_url, "object_key": object_key})

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"TOS 上传失败: {str(e)}"}), 500


@app.route("/health", methods=["GET"])
def health():
    """健康检查端点"""
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    print(f"[启动] TOS 上传代理服务")
    print(f"[启动] 端口: {PORT}")
    print(f"[启动] TOS: {TOS_ENDPOINT}/{TOS_BUCKET}")
    print(f"[启动] 鉴权: {'已启用' if PROXY_TOKEN else '未启用（不安全）'}")
    print(f"[启动] 文件大小限制: {MAX_FILE_SIZE_MB}MB")
    app.run(host="0.0.0.0", port=PORT)
