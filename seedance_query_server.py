"""
Seedance 任务查询工具 - 本地 Web 服务
启动: python seedance_query_server.py
访问: http://localhost:8765
"""

import json
import os
import sys
import webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import requests

PORT = 8765
API_BASE = "https://ark.cn-beijing.volces.com/api/v3"

HTML_PAGE = r"""
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Seedance 任务查询</title>
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body { font-family: -apple-system, "Microsoft YaHei", sans-serif; background: #0f0f13; color: #e0e0e0; min-height: 100vh; }
  .container { max-width: 900px; margin: 0 auto; padding: 40px 20px; }
  h1 { text-align: center; font-size: 28px; margin-bottom: 8px; color: #fff; }
  .subtitle { text-align: center; color: #888; margin-bottom: 36px; font-size: 14px; }

  .card { background: #1a1a24; border: 1px solid #2a2a3a; border-radius: 12px; padding: 28px; margin-bottom: 24px; }
  .form-row { display: flex; gap: 12px; margin-bottom: 16px; flex-wrap: wrap; }
  .form-group { flex: 1; min-width: 200px; }
  .form-group label { display: block; font-size: 13px; color: #aaa; margin-bottom: 6px; }
  .form-group input {
    width: 100%; padding: 10px 14px; border-radius: 8px; border: 1px solid #333;
    background: #12121a; color: #e0e0e0; font-size: 14px; outline: none;
    transition: border-color 0.2s;
  }
  .form-group input:focus { border-color: #6c5ce7; }

  .btn {
    padding: 10px 28px; border: none; border-radius: 8px; font-size: 15px;
    cursor: pointer; transition: all 0.2s; font-weight: 500;
  }
  .btn-primary { background: #6c5ce7; color: #fff; }
  .btn-primary:hover { background: #5a4bd6; }
  .btn-primary:disabled { opacity: 0.5; cursor: not-allowed; }
  .btn-secondary { background: #2a2a3a; color: #ccc; margin-left: 8px; }
  .btn-secondary:hover { background: #3a3a4a; }

  .status-bar {
    display: flex; align-items: center; gap: 10px; padding: 14px 18px;
    border-radius: 8px; margin-top: 16px; font-size: 14px;
  }
  .status-running { background: #1a2a1a; border: 1px solid #2a4a2a; color: #7bed9f; }
  .status-succeeded { background: #1a2a1a; border: 1px solid #2a5a2a; color: #2ed573; }
  .status-failed { background: #2a1a1a; border: 1px solid #4a2a2a; color: #ff6b6b; }
  .status-polling { background: #1a1a2a; border: 1px solid #2a2a4a; color: #70a1ff; }

  .spinner { display: inline-block; width: 16px; height: 16px; border: 2px solid #555;
    border-top-color: #6c5ce7; border-radius: 50%; animation: spin 0.8s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }

  .result-section { margin-top: 20px; }
  .result-section h3 { font-size: 15px; color: #aaa; margin-bottom: 10px; }
  .video-container { position: relative; border-radius: 8px; overflow: hidden; background: #000; }
  .video-container video { width: 100%; display: block; max-height: 500px; }
  .download-row { display: flex; gap: 10px; margin-top: 12px; flex-wrap: wrap; }

  .json-viewer {
    background: #12121a; border: 1px solid #2a2a3a; border-radius: 8px;
    padding: 16px; font-family: "Cascadia Code", "Fira Code", monospace;
    font-size: 12px; white-space: pre-wrap; word-break: break-all;
    max-height: 400px; overflow-y: auto; color: #b0b0b0; margin-top: 12px;
  }

  .history-list { margin-top: 12px; }
  .history-item {
    display: flex; justify-content: space-between; align-items: center;
    padding: 10px 14px; border-radius: 6px; cursor: pointer;
    transition: background 0.2s; margin-bottom: 4px;
  }
  .history-item:hover { background: #2a2a3a; }
  .history-item .task-id { font-family: monospace; font-size: 13px; color: #ccc; }
  .history-item .task-status { font-size: 12px; padding: 3px 10px; border-radius: 10px; }
  .history-item .task-time { font-size: 12px; color: #666; }
  .badge-running { background: #1a2a1a; color: #7bed9f; }
  .badge-succeeded { background: #1a3a1a; color: #2ed573; }
  .badge-failed { background: #2a1a1a; color: #ff6b6b; }
  .badge-other { background: #1a1a2a; color: #70a1ff; }

  .tip { color: #666; font-size: 12px; margin-top: 12px; }
  .hidden { display: none; }
</style>
</head>
<body>
<div class="container">
  <h1>Seedance 任务查询</h1>
  <p class="subtitle">输入 API Key 和 Task ID，查询视频生成结果</p>

  <div class="card">
    <div class="form-row">
      <div class="form-group">
        <label>API Key</label>
        <input type="password" id="apiKey" placeholder="输入你的火山引擎 API Key">
      </div>
    </div>
    <div class="form-row">
      <div class="form-group" style="flex: 3;">
        <label>Task ID</label>
        <input type="text" id="taskId" placeholder="例如 cgt-20260409154719-q9f7p">
      </div>
      <div style="display: flex; align-items: flex-end; gap: 8px;">
        <button class="btn btn-primary" id="queryBtn" onclick="queryTask(false)">查询一次</button>
        <button class="btn btn-primary" id="pollBtn" onclick="queryTask(true)">持续轮询</button>
        <button class="btn btn-secondary" id="stopBtn" onclick="stopPolling()" disabled>停止</button>
      </div>
    </div>

    <div id="statusBar" class="hidden"></div>

    <!-- 结果区域 -->
    <div id="resultSection" class="result-section hidden">
      <h3>生成结果</h3>
      <div id="videoBox" class="video-container hidden">
        <video id="videoPlayer" controls></video>
      </div>
      <div id="imageBox" class="hidden" style="margin-top:10px;">
        <img id="imagePreview" style="max-width:100%; border-radius:8px;">
      </div>
      <div class="download-row" id="downloadRow"></div>
    </div>

    <div id="jsonSection" class="hidden">
      <h3 style="font-size:15px; color:#aaa; margin-top:16px; cursor:pointer;" onclick="toggleJson()">
        API 返回原始数据 ▸
      </h3>
      <div id="jsonViewer" class="json-viewer hidden"></div>
    </div>
  </div>

  <!-- 历史记录 -->
  <div class="card">
    <h3 style="font-size:15px; color:#aaa; margin-bottom:4px;">查询历史</h3>
    <div id="historyList" class="history-list">
      <p class="tip">暂无记录</p>
    </div>
  </div>

  <p class="tip">提示: API Key 保存在浏览器本地，不会上传到任何服务器。代理请求通过本机 Python 服务转发。</p>
</div>

<script>
const API_PROXY = "/api/query";
let pollTimer = null;
let history = JSON.parse(localStorage.getItem("seedance_history") || "[]");

// 从 localStorage 恢复 API Key
document.getElementById("apiKey").value = localStorage.getItem("seedance_apikey") || "";
document.getElementById("apiKey").addEventListener("input", function() {
  localStorage.setItem("seedance_apikey", this.value);
});

renderHistory();

function queryTask(keepPolling) {
  const apiKey = document.getElementById("apiKey").value.trim();
  const taskId = document.getElementById("taskId").value.trim();
  if (!apiKey || !taskId) { alert("请填写 API Key 和 Task ID"); return; }

  document.getElementById("queryBtn").disabled = true;
  document.getElementById("pollBtn").disabled = true;
  showStatus("polling", '<span class="spinner"></span> 查询中...');

  fetch(API_PROXY, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ api_key: apiKey, task_id: taskId })
  })
  .then(r => r.json())
  .then(data => {
    document.getElementById("queryBtn").disabled = false;
    document.getElementById("pollBtn").disabled = false;
    handleResult(data, taskId);
    if (keepPolling) startPolling(apiKey, taskId);
  })
  .catch(err => {
    document.getElementById("queryBtn").disabled = false;
    document.getElementById("pollBtn").disabled = false;
    showStatus("failed", "请求失败: " + err.message);
    if (keepPolling) startPolling(apiKey, taskId);
  });
}

function handleResult(data, taskId) {
  const status = data.status || "unknown";
  addHistory(taskId, status);

  // 显示 JSON
  document.getElementById("jsonSection").classList.remove("hidden");
  document.getElementById("jsonViewer").textContent = JSON.stringify(data, null, 2);

  if (status === "succeeded") {
    showStatus("succeeded", "任务完成!");
    stopPolling();
    showResult(data);
  } else if (status === "running" || status === "queued" || status === "pending") {
    showStatus("running", '<span class="spinner"></span> 任务运行中 (' + status + ')，等待中...');
    hideResult();
  } else if (status === "failed" || status === "expired" || status === "cancelled") {
    showStatus("failed", "任务失败: " + status + " — " + (data.error?.message || JSON.stringify(data.error)));
    stopPolling();
    hideResult();
  } else {
    showStatus("other", "状态: " + status);
  }
}

function showResult(data) {
  const section = document.getElementById("resultSection");
  section.classList.remove("hidden");

  // 提取视频 URL
  const videoUrl = extractVideoUrl(data);
  if (videoUrl) {
    const videoBox = document.getElementById("videoBox");
    const player = document.getElementById("videoPlayer");
    // 通过代理下载避免跨域
    player.src = "/api/proxy?url=" + encodeURIComponent(videoUrl);
    videoBox.classList.remove("hidden");
    addDownload("下载视频", videoUrl);
  }

  // 提取尾帧图片
  const lastFrameUrl = extractLastFrameUrl(data);
  if (lastFrameUrl) {
    const imgBox = document.getElementById("imageBox");
    document.getElementById("imagePreview").src = "/api/proxy?url=" + encodeURIComponent(lastFrameUrl);
    imgBox.classList.remove("hidden");
    addDownload("下载尾帧", lastFrameUrl);
  }
}

function hideResult() {
  document.getElementById("resultSection").classList.add("hidden");
  document.getElementById("videoBox").classList.add("hidden");
  document.getElementById("imageBox").classList.add("hidden");
  document.getElementById("downloadRow").innerHTML = "";
}

function addDownload(label, url) {
  const row = document.getElementById("downloadRow");
  const a = document.createElement("a");
  a.className = "btn btn-secondary";
  a.textContent = label;
  a.href = "/api/proxy?url=" + encodeURIComponent(url) + "&download=1";
  a.target = "_blank";
  row.appendChild(a);
}

function extractVideoUrl(data) {
  if (!data) return null;
  if (typeof data === "object") {
    if (data.video_url) {
      return typeof data.video_url === "string" ? data.video_url : data.video_url.url;
    }
    for (const v of Object.values(data)) {
      const r = extractVideoUrl(v);
      if (r) return r;
    }
  }
  return null;
}

function extractLastFrameUrl(data) {
  if (!data) return null;
  if (typeof data === "object" && !Array.isArray(data)) {
    if (data.last_frame_image) {
      return typeof data.last_frame_image === "string" ? data.last_frame_image : data.last_frame_image.url;
    }
    if (data.type === "image_url" && data.role === "last_frame" && data.image_url) {
      return data.image_url.url;
    }
    for (const v of Object.values(data)) {
      const r = extractLastFrameUrl(v);
      if (r) return r;
    }
  }
  return null;
}

function startPolling(apiKey, taskId) {
  stopPolling();
  document.getElementById("stopBtn").disabled = false;
  pollTimer = setInterval(() => {
    fetch(API_PROXY, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key: apiKey, task_id: taskId })
    })
    .then(r => r.json())
    .then(data => handleResult(data, taskId))
    .catch(err => console.error("轮询出错:", err));
  }, 8000);
}

function stopPolling() {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  document.getElementById("stopBtn").disabled = true;
}

function showStatus(type, html) {
  const bar = document.getElementById("statusBar");
  bar.className = "status-bar status-" + type;
  bar.innerHTML = html;
  bar.classList.remove("hidden");
}

function toggleJson() {
  document.getElementById("jsonViewer").classList.toggle("hidden");
}

// ===== 历史记录 =====
function addHistory(taskId, status) {
  history = history.filter(h => h.id !== taskId);
  history.unshift({ id: taskId, status: status, time: new Date().toLocaleString() });
  if (history.length > 20) history = history.slice(0, 20);
  localStorage.setItem("seedance_history", JSON.stringify(history));
  renderHistory();
}

function renderHistory() {
  const list = document.getElementById("historyList");
  if (!history.length) { list.innerHTML = '<p class="tip">暂无记录</p>'; return; }
  list.innerHTML = history.map(h => {
    const badgeCls = h.status === "succeeded" ? "badge-succeeded" :
                     h.status === "failed" ? "badge-failed" :
                     h.status === "running" ? "badge-running" : "badge-other";
    return '<div class="history-item" onclick="document.getElementById(\'taskId\').value=\'' + h.id + '\'">' +
      '<span class="task-id">' + h.id + '</span>' +
      '<span class="task-status ' + badgeCls + '">' + h.status + '</span>' +
      '<span class="task-time">' + h.time + '</span>' +
    '</div>';
  }).join("");
}
</script>
</body>
</html>
"""


class ProxyHandler(BaseHTTPRequestHandler):
    """处理 Web 请求 + API 代理"""

    def do_GET(self):
        parsed = urlparse(self.path)

        # 首页
        if parsed.path == "/" or parsed.path == "/index.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(HTML_PAGE.encode("utf-8"))

        # 代理下载（视频/图片）
        elif parsed.path == "/api/proxy":
            params = parse_qs(parsed.query)
            url = params.get("url", [None])[0]
            if not url:
                self.send_error(400, "Missing url parameter")
                return
            try:
                resp = requests.get(url, stream=True, timeout=120)
                self.send_response(resp.status_code)
                for key in ["Content-Type", "Content-Length"]:
                    if key in resp.headers:
                        self.send_header(key, resp.headers[key])
                if params.get("download"):
                    self.send_header("Content-Disposition", "attachment; filename=seedance_output")
                self.end_headers()
                for chunk in resp.iter_content(chunk_size=65536):
                    self.wfile.write(chunk)
            except Exception as e:
                self.send_error(502, f"Proxy error: {e}")

        else:
            self.send_error(404)

    def do_POST(self):
        parsed = urlparse(self.path)

        # 查询任务
        if parsed.path == "/api/query":
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length))
            api_key = body.get("api_key", "")
            task_id = body.get("task_id", "")

            if not api_key or not task_id:
                self.send_json(400, {"error": "Missing api_key or task_id"})
                return

            try:
                url = f"{API_BASE}/contents/generations/tasks/{task_id}"
                headers = {"Authorization": f"Bearer {api_key}"}
                resp = requests.get(url, headers=headers, timeout=30)
                self.send_json(resp.status_code, resp.json())
            except Exception as e:
                self.send_json(502, {"error": str(e)})
        else:
            self.send_error(404)

    def send_json(self, code, data):
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def log_message(self, format, *args):
        # 简化日志
        print(f"[{self.address_string()}] {format % args}")


def main():
    server = HTTPServer(("127.0.0.1", PORT), ProxyHandler)
    url = f"http://localhost:{PORT}"
    print(f"Seedance 任务查询工具已启动: {url}")
    print(f"按 Ctrl+C 停止")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
        server.server_close()


if __name__ == "__main__":
    main()
