"""
Seedance 2.0 API ComfyUI 节点
- 通过代理服务器上传视频/音频（无硬编码凭证）
- 原生 IO.VIDEO / IO.AUDIO 输入
- 支持进度条、模型下拉、Asset 预上传复用
"""

import torch
import requests
import json
import time
import base64
import io
import os
import wave
import tempfile
import cv2
import numpy as np
from PIL import Image
from io import BytesIO
from fractions import Fraction
import folder_paths
import comfy.utils

try:
    from comfy.comfy_types import IO
except ImportError:
    class IO:
        VIDEO = "VIDEO"
        AUDIO = "AUDIO"

# ============ 代理配置 ============

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
PROXY_CONFIG_PATH = os.path.join(PLUGIN_DIR, "proxy_config.json")


def _load_proxy_config():
    """加载代理服务器配置，未找到时返回 None。"""
    if not os.path.isfile(PROXY_CONFIG_PATH):
        return None
    try:
        with open(PROXY_CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"[Seedance] 读取代理配置失败: {e}")
        return None


# ============ 工具函数 ============

def _waveform_to_wav_bytes(waveform, sample_rate):
    """将 ComfyUI AUDIO waveform tensor 编码为 PCM WAV bytes。"""
    wf = waveform.detach().cpu().float()
    if wf.dim() == 3:
        wf = wf.squeeze(0)
    if wf.dim() == 1:
        wf = wf.unsqueeze(0)
    if wf.dim() != 2:
        raise ValueError(f"Expected waveform [C, T], got shape {tuple(wf.shape)}")
    channels, _ = wf.shape
    wf = wf.clamp(-1.0, 1.0)
    pcm = (wf.numpy() * 32767.0).astype(np.int16)
    if channels == 1:
        interleaved = pcm[0]
    else:
        interleaved = np.transpose(pcm, (1, 0)).reshape(-1)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(int(channels))
        wav.setsampwidth(2)
        wav.setframerate(int(sample_rate))
        wav.writeframes(interleaved.tobytes())
    return buf.getvalue()


def _video_input_to_bytes(video_input):
    """将 IO.VIDEO 输入转为 (file_bytes, filename)，失败返回 (None, None)。"""
    if video_input is None:
        return None, None

    # VideoFromFile 等对象：通过 get_stream_source() 获取路径或 BytesIO
    get_stream = getattr(video_input, "get_stream_source", None)
    if callable(get_stream):
        try:
            source = get_stream()
            if isinstance(source, str):
                source = source.strip()
                if source and os.path.isfile(source):
                    with open(source, "rb") as f:
                        return f.read(), os.path.basename(source)
            if isinstance(source, BytesIO):
                source.seek(0)
                data = source.read()
                if data:
                    return data, f"video_{int(time.time())}.mp4"
            if hasattr(source, "read"):
                if hasattr(source, "seek"):
                    source.seek(0)
                data = source.read()
                if data:
                    return data, f"video_{int(time.time())}.mp4"
        except Exception as e:
            print(f"[Seedance] get_stream_source() 失败: {e}")

    # 字符串路径
    if isinstance(video_input, str) and os.path.isfile(video_input):
        with open(video_input, "rb") as f:
            return f.read(), os.path.basename(video_input)

    print(f"[Seedance] 无法从 {type(video_input).__name__} 提取视频字节")
    return None, None


def _audio_input_to_bytes(audio_input):
    """将 IO.AUDIO 输入转为 WAV bytes，失败返回 None。"""
    if audio_input is None:
        return None

    # 标准 Comfy AUDIO dict: {waveform, sample_rate}
    if isinstance(audio_input, dict) and audio_input.get("waveform") is not None:
        waveform = audio_input["waveform"]
        if torch.is_tensor(waveform):
            sample_rate = int(audio_input.get("sample_rate", 44100))
            return _waveform_to_wav_bytes(waveform, sample_rate)

    # 字符串路径
    if isinstance(audio_input, str) and os.path.isfile(audio_input):
        with open(audio_input, "rb") as f:
            return f.read()

    print(f"[Seedance] 无法从 {type(audio_input).__name__} 提取音频字节")
    return None


# ============ 主节点 ============

class Seedance2APINode:
    MODEL_CHOICES = [
        "doubao-seedance-2-0-260128",
        "doubao-seedance-2-0-fast-260128",
    ]

    def __init__(self):
        self.output_dir = folder_paths.get_output_directory()

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "api_key": ("STRING", {"default": "", "tooltip": "火山引擎 API Key"}),
                "model_id": (cls.MODEL_CHOICES, {"default": cls.MODEL_CHOICES[0]}),
                "prompt": ("STRING", {"multiline": True, "default": "", "tooltip": "视频描述提示词"}),
                "resolution": (["480p", "720p"], {"default": "720p"}),
                "ratio": (["adaptive", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9"], {"default": "adaptive"}),
                "duration": ("INT", {"default": -1, "min": -1, "max": 15, "step": 1,
                                     "tooltip": "-1 为智能自动，或填入 4~15 的整数秒"}),
                "seed": ("INT", {"default": -1, "min": -1, "max": 0xFFFFFFFF}),
                "generate_audio": ("BOOLEAN", {"default": False,
                                               "tooltip": "是否生成有声视频"}),
                "watermark": ("BOOLEAN", {"default": False}),
                "return_last_frame": ("BOOLEAN", {"default": False,
                                                   "tooltip": "返回视频尾帧图片，可用于视频接力续写"}),
                "enable_web_search": ("BOOLEAN", {"default": False,
                                                   "tooltip": "开启联网搜索，提升时效性"}),
            },
            "optional": {
                # 图片输入
                "first_frame": ("IMAGE",),
                "last_frame": ("IMAGE",),
                "ref_image_1": ("IMAGE",),
                "ref_image_2": ("IMAGE",),
                "ref_image_3": ("IMAGE",),
                "ref_image_4": ("IMAGE",),
                "ref_image_5": ("IMAGE",),
                "ref_image_6": ("IMAGE",),
                "ref_image_7": ("IMAGE",),
                "ref_image_8": ("IMAGE",),
                "ref_image_9": ("IMAGE",),

                # 视频输入（原生 IO.VIDEO）
                "ref_video_1": (IO.VIDEO, {"tooltip": "参考视频1"}),
                "ref_video_2": (IO.VIDEO, {"tooltip": "参考视频2"}),
                "ref_video_3": (IO.VIDEO, {"tooltip": "参考视频3"}),

                # 音频输入（原生 IO.AUDIO）
                "ref_audio_1": (IO.AUDIO, {"tooltip": "参考音频1"}),
                "ref_audio_2": (IO.AUDIO, {"tooltip": "参考音频2"}),
                "ref_audio_3": (IO.AUDIO, {"tooltip": "参考音频3"}),

                # 其他
                "safety_identifier": ("STRING", {"default": "",
                                                  "tooltip": "终端用户唯一标识符，用于安全审计"}),
                "execution_expires_after": ("INT", {"default": 172800, "min": 3600, "max": 259200, "step": 3600,
                                                     "tooltip": "任务超时时间（秒），默认48小时"}),
            }
        }

    RETURN_TYPES = ("IMAGE", "IMAGE", "STRING", IO.VIDEO, IO.AUDIO)
    RETURN_NAMES = ("video_frames", "last_frame_image", "video_path", "video", "audio")
    FUNCTION = "generate_video"
    CATEGORY = "Volcengine/Seedance"

    # ==================== 工具方法 ====================

    @staticmethod
    def _tensor_to_base64(image_tensor):
        """IMAGE tensor → data:image/png;base64,..."""
        i = 255.0 * image_tensor[0].cpu().numpy()
        img = Image.fromarray(np.clip(i, 0, 255).astype(np.uint8))
        buffered = io.BytesIO()
        img.save(buffered, format="PNG")
        b64 = base64.b64encode(buffered.getvalue()).decode("utf-8")
        return f"data:image/png;base64,{b64}"

    @staticmethod
    def _upload_via_proxy(file_bytes, filename, content_type="application/octet-stream"):
        """通过代理服务器上传文件到 TOS，返回公网 URL。"""
        config = _load_proxy_config()
        if not config:
            raise Exception(
                "未找到代理配置文件 proxy_config.json。\n"
                f"请在 {PLUGIN_DIR} 下创建 proxy_config.json，参考 proxy_config.example.json。"
            )

        proxy_url = config.get("proxy_url", "").rstrip("/")
        proxy_token = config.get("proxy_token", "")

        if not proxy_url:
            raise Exception("proxy_config.json 中缺少 proxy_url")

        files = {"file": (filename, file_bytes, content_type)}
        headers = {}
        if proxy_token:
            headers["X-Proxy-Token"] = proxy_token

        resp = requests.post(
            f"{proxy_url}/upload",
            files=files,
            headers=headers,
            timeout=300,
        )

        if resp.status_code != 200:
            raise Exception(f"代理上传失败 ({resp.status_code}): {resp.text}")

        result = resp.json()
        url = result.get("url")
        if not url:
            raise Exception(f"代理上传返回异常: {result}")

        return url

    def _check_and_resize_video(self, file_path):
        """检查视频是否符合 Seedance 要求，不符合则自动缩放/截断。返回待上传的文件路径。"""
        MAX_PIXELS = 927408  # Seedance 参考视频像素上限
        cap = cv2.VideoCapture(file_path)
        if not cap.isOpened():
            return file_path

        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        cap.release()

        pixels = width * height
        duration_sec = frame_count / fps if fps > 0 else 0
        print(f"[视频检查] {width}x{height} ({pixels}像素, {duration_sec:.1f}秒, {fps:.0f}fps)")

        needs_resize = pixels > MAX_PIXELS
        needs_trim = duration_sec > 15.0

        if not needs_resize and not needs_trim:
            return file_path

        if needs_resize:
            scale = (MAX_PIXELS / pixels) ** 0.5
            new_w = int(width * scale) & ~1  # 确保偶数
            new_h = int(height * scale) & ~1
            print(f"[视频处理] 缩放: {width}x{height} → {new_w}x{new_h}")
        else:
            new_w, new_h = width, height

        if needs_trim:
            max_frames = int(15.0 * fps)
            print(f"[视频处理] 截断: {duration_sec:.1f}秒 → 15秒")
        else:
            max_frames = frame_count

        tmp_dir = os.path.join(self.output_dir, "_seedance_tmp")
        os.makedirs(tmp_dir, exist_ok=True)
        tmp_path = os.path.join(tmp_dir, f"resized_{int(time.time())}.mp4")

        cap = cv2.VideoCapture(file_path)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(tmp_path, fourcc, fps, (new_w, new_h))

        for i in range(max_frames):
            ret, frame = cap.read()
            if not ret:
                break
            if needs_resize:
                frame = cv2.resize(frame, (new_w, new_h))
            writer.write(frame)

        writer.release()
        cap.release()
        print(f"[视频处理] 完成: {new_w}x{new_h}, 保存到: {tmp_path}")
        return tmp_path

    @staticmethod
    def _load_video_as_tensor(video_path):
        cap = cv2.VideoCapture(video_path)
        frames = []
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            frames.append(frame)
        cap.release()
        if not frames:
            raise Exception("无法解析下载的视频文件")
        frames_np = np.array(frames).astype(np.float32) / 255.0
        return torch.from_numpy(frames_np)

    @staticmethod
    def _extract_audio(video_path):
        """从视频文件中提取音频，返回 ComfyUI AUDIO 格式。"""
        try:
            import av
            container = av.open(video_path)
            audio_streams = [s for s in container.streams if s.type == "audio"]
            if not audio_streams:
                container.close()
                print("[Seedance] 视频无音频轨道")
                return None

            stream = audio_streams[0]
            sample_rate = stream.sample_rate or 44100
            audio_frames = []
            for frame in container.decode(audio=0):
                pcm = frame.to_ndarray()
                audio_frames.append(pcm)
            container.close()

            if not audio_frames:
                print("[Seedance] 音频提取为空")
                return None

            audio_data = np.concatenate(audio_frames, axis=-1)
            if audio_data.dtype != np.float32:
                audio_data = audio_data.astype(np.float32) / 32768.0
            waveform = torch.from_numpy(audio_data)
            print(f"[Seedance] 音频已提取: {waveform.shape[-1]/sample_rate:.1f}s, {sample_rate}Hz")
            return {"waveform": waveform.unsqueeze(0), "sample_rate": sample_rate}
        except Exception as e:
            print(f"[Seedance] 音频提取失败: {e}")
            return None

    @staticmethod
    def _extract_video_url(data):
        """递归查找返回体中的视频 URL。"""
        if isinstance(data, dict):
            if "video_url" in data:
                vu = data["video_url"]
                if isinstance(vu, dict) and "url" in vu:
                    return vu["url"]
                elif isinstance(vu, str):
                    return vu
            for v in data.values():
                res = Seedance2APINode._extract_video_url(v)
                if res:
                    return res
        elif isinstance(data, list):
            for item in data:
                res = Seedance2APINode._extract_video_url(item)
                if res:
                    return res
        return None

    @staticmethod
    def _extract_last_frame_url(data):
        """递归查找返回体中的尾帧图片 URL。"""
        if isinstance(data, dict):
            if "last_frame_image" in data:
                lf = data["last_frame_image"]
                if isinstance(lf, dict) and "url" in lf:
                    return lf["url"]
                elif isinstance(lf, str):
                    return lf
            if data.get("type") == "image_url" and data.get("role") == "last_frame":
                iu = data.get("image_url", {})
                if isinstance(iu, dict) and "url" in iu:
                    return iu["url"]
            for v in data.values():
                res = Seedance2APINode._extract_last_frame_url(v)
                if res:
                    return res
        elif isinstance(data, list):
            for item in data:
                res = Seedance2APINode._extract_last_frame_url(item)
                if res:
                    return res
        return None

    @staticmethod
    def _url_to_tensor(image_url):
        resp = requests.get(image_url, timeout=60)
        img = Image.open(io.BytesIO(resp.content)).convert("RGB")
        img_np = np.array(img).astype(np.float32) / 255.0
        return torch.from_numpy(img_np).unsqueeze(0)

    # ==================== 主函数 ====================

    def generate_video(self, api_key, model_id, prompt, resolution, ratio,
                       duration, seed, generate_audio, watermark,
                       return_last_frame, enable_web_search,
                       first_frame=None, last_frame=None,
                       ref_image_1=None, ref_image_2=None, ref_image_3=None,
                       ref_image_4=None, ref_image_5=None, ref_image_6=None,
                       ref_image_7=None, ref_image_8=None, ref_image_9=None,
                       ref_video_1=None, ref_video_2=None, ref_video_3=None,
                       ref_audio_1=None, ref_audio_2=None, ref_audio_3=None,
                       safety_identifier="", execution_expires_after=172800):

        if not api_key or not api_key.strip():
            raise Exception("请输入 API Key")

        pbar = comfy.utils.ProgressBar(100)
        pbar.update_absolute(2)

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        # ========== 构建 content 数组 ==========
        content = []

        # 文本
        if prompt.strip():
            content.append({"type": "text", "text": prompt})

        # 首帧图
        if first_frame is not None:
            content.append({
                "type": "image_url",
                "image_url": {"url": self._tensor_to_base64(first_frame)},
                "role": "first_frame",
            })
            print("[输入] 首帧图 ✓")

        # 尾帧图
        if last_frame is not None:
            content.append({
                "type": "image_url",
                "image_url": {"url": self._tensor_to_base64(last_frame)},
                "role": "last_frame",
            })
            print("[输入] 尾帧图 ✓")

        # 参考图（1~9）
        ref_images = [ref_image_1, ref_image_2, ref_image_3,
                      ref_image_4, ref_image_5, ref_image_6,
                      ref_image_7, ref_image_8, ref_image_9]
        ref_count = 0
        for img in ref_images:
            if img is not None:
                content.append({
                    "type": "image_url",
                    "image_url": {"url": self._tensor_to_base64(img)},
                    "role": "reference_image",
                })
                ref_count += 1
        if ref_count > 0:
            print(f"[输入] 参考图 x{ref_count} ✓")

        pbar.update_absolute(10)

        # 参考视频（IO.VIDEO）→ 提取字节 → 通过代理上传 → URL
        ref_videos = [ref_video_1, ref_video_2, ref_video_3]
        vid_count = 0
        for vid in ref_videos:
            file_bytes, filename = _video_input_to_bytes(vid)
            if file_bytes:
                # 保存到临时文件，做预处理（缩放/截断）
                tmp_dir = os.path.join(self.output_dir, "_seedance_tmp")
                os.makedirs(tmp_dir, exist_ok=True)
                tmp_path = os.path.join(tmp_dir, f"ref_video_{int(time.time())}_{vid_count}.mp4")
                with open(tmp_path, "wb") as f:
                    f.write(file_bytes)
                processed_path = self._check_and_resize_video(tmp_path)
                with open(processed_path, "rb") as f:
                    upload_bytes = f.read()

                url = self._upload_via_proxy(upload_bytes, filename, "video/mp4")
                content.append({
                    "type": "video_url",
                    "video_url": {"url": url},
                    "role": "reference_video",
                })
                vid_count += 1
        if vid_count > 0:
            print(f"[输入] 参考视频 x{vid_count} ✓")

        pbar.update_absolute(25)

        # 参考音频（IO.AUDIO）→ 编码为 WAV → 通过代理上传 → URL
        ref_audios = [ref_audio_1, ref_audio_2, ref_audio_3]
        aud_count = 0
        for aud in ref_audios:
            wav_bytes = _audio_input_to_bytes(aud)
            if wav_bytes:
                url = self._upload_via_proxy(wav_bytes, f"ref_audio_{aud_count}.wav", "audio/wav")
                content.append({
                    "type": "audio_url",
                    "audio_url": {"url": url},
                    "role": "reference_audio",
                })
                aud_count += 1
        if aud_count > 0:
            print(f"[输入] 参考音频 x{aud_count} ✓")

        pbar.update_absolute(30)

        # ========== 构建请求体 ==========
        payload = {
            "model": model_id,
            "content": content,
            "resolution": resolution,
            "ratio": ratio,
            "duration": duration,
            "generate_audio": generate_audio,
            "watermark": watermark,
            "return_last_frame": return_last_frame,
            "execution_expires_after": execution_expires_after,
        }

        if seed != -1:
            payload["seed"] = seed

        if enable_web_search:
            payload["tools"] = [{"type": "web_search"}]

        if safety_identifier and safety_identifier.strip():
            payload["safety_identifier"] = safety_identifier.strip()

        # ========== 提交任务 ==========
        create_url = "https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks"
        log_payload = {k: v for k, v in payload.items() if k != "content"}
        log_payload["content_items"] = len(content)
        print(f"提交 Seedance 任务: {json.dumps(log_payload)}")

        pbar.update_absolute(35)

        resp = requests.post(create_url, headers=headers, json=payload, timeout=60)
        if resp.status_code != 200:
            raise Exception(f"任务提交失败: {resp.text}")

        task_data = resp.json()
        task_id = task_data.get("id")
        if not task_id:
            raise Exception(f"未获取到 Task ID: {task_data}")

        print(f"任务提交成功，Task ID: {task_id}，开始轮询...")
        pbar.update_absolute(40)

        # ========== 轮询任务状态 ==========
        query_url = f"https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks/{task_id}"
        video_url = None
        last_frame_url = None

        max_retries = 5
        retry_count = 0
        poll_interval = 10
        max_wait_time = 600
        start_time = time.time()

        while True:
            elapsed = time.time() - start_time
            if elapsed > max_wait_time:
                raise Exception(
                    f"视频生成超时 ({elapsed:.0f}s)。Task ID: {task_id}，任务可能仍在运行，稍后可查询。"
                )

            time.sleep(poll_interval)

            try:
                q_resp = requests.get(query_url, headers=headers, timeout=30)
                retry_count = 0
            except requests.exceptions.RequestException as e:
                retry_count += 1
                if retry_count >= max_retries:
                    print(f"\n{'=' * 60}")
                    print(f"[重要] 网络超时，但任务仍在 Seedance 服务端运行！")
                    print(f"[重要] Task ID: {task_id}")
                    print(f"[重要] 查询URL: {query_url}")
                    print(f"{'=' * 60}")
                    raise Exception(
                        f"查询任务状态连续{max_retries}次网络异常。"
                        f"Task ID: {task_id}，网络恢复后可查询。错误: {e}"
                    )
                print(f"[警告] 查询网络异常 ({retry_count}/{max_retries}): {e}")
                continue

            if q_resp.status_code != 200:
                print(f"查询异常: {q_resp.text}")
                continue

            q_data = q_resp.json()
            status = q_data.get("status", "")
            print(f"任务状态: {status} ({elapsed:.0f}s)")

            # 进度估算：40~90 区间映射等待时间
            progress = min(90, 40 + int((elapsed / max_wait_time) * 50))
            pbar.update_absolute(progress)

            if status == "succeeded":
                video_url = self._extract_video_url(q_data)
                if not video_url:
                    raise Exception(
                        f"任务成功但未找到视频URL。返回体: {json.dumps(q_data, ensure_ascii=False)}"
                    )

                if return_last_frame:
                    last_frame_url = self._extract_last_frame_url(q_data)
                    if last_frame_url:
                        print("[输出] 已获取尾帧图片URL")
                    else:
                        print("[输出] 未找到尾帧图片URL")

                break

            elif status in ["failed", "expired", "cancelled"]:
                raise Exception(f"视频生成失败，状态: {status}, 详情: {q_data.get('error')}")

        # ========== 下载视频 ==========
        print(f"下载视频中...")
        pbar.update_absolute(92)
        video_resp = requests.get(video_url, timeout=120)
        filename = f"seedance_{int(time.time())}.mp4"
        filepath = os.path.join(self.output_dir, filename)
        with open(filepath, "wb") as f:
            f.write(video_resp.content)
        print(f"视频已保存: {filepath}")

        pbar.update_absolute(95)
        video_tensor = self._load_video_as_tensor(filepath)

        # ========== 提取音频 ==========
        audio_output = self._extract_audio(filepath)

        # ========== 处理尾帧输出 ==========
        last_frame_tensor = None
        if last_frame_url:
            try:
                last_frame_tensor = self._url_to_tensor(last_frame_url)
                print("[输出] 尾帧图片（API）已解码")
            except Exception as e:
                print(f"[警告] 尾帧图片下载失败: {e}")

        # 兜底：从下载的视频帧中直接取最后一帧
        if last_frame_tensor is None and video_tensor is not None and video_tensor.shape[0] > 0:
            last_frame_tensor = video_tensor[-1:].clone()
            print("[输出] 尾帧图片（从视频帧提取）")

        # ========== 构造 VIDEO 输出 ==========
        video_output = None
        try:
            from comfy_api.latest import VideoFromFile
            video_output = VideoFromFile(filepath)
        except Exception:
            try:
                from comfy_api.latest import InputImpl, Types
                video_output = InputImpl.VideoFromComponents(
                    Types.VideoComponents(
                        images=video_tensor,
                        audio=audio_output,
                        frame_rate=Fraction(30),
                    )
                )
            except Exception as e:
                print(f"[警告] VIDEO 输出构造失败: {e}")

        pbar.update_absolute(100)
        return (video_tensor, last_frame_tensor, filepath, video_output, audio_output)


# ============ Asset 预上传节点 ============

class SeedanceAssetUpload:
    """预上传图片/视频/音频到代理服务器，返回可复用的 URL。
    用于同一资源在多次生成中复用，避免重复上传。"""

    def __init__(self):
        self._cache = {}  # 简单内存缓存：hash → url

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {},
            "optional": {
                "image": ("IMAGE", {"tooltip": "上传图片，输出 URL"}),
                "video": (IO.VIDEO, {"tooltip": "上传视频，输出 URL"}),
                "audio": (IO.AUDIO, {"tooltip": "上传音频，输出 URL"}),
                "url": ("STRING", {"default": "", "tooltip": "已有的公网 URL，直接透传"}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("url", "status")
    FUNCTION = "upload_asset"
    CATEGORY = "Volcengine/Seedance"

    def upload_asset(self, image=None, video=None, audio=None, url=""):
        # 如果已提供 URL，直接透传
        if url and url.strip():
            return (url.strip(), "passed_through")

        # 优先级：image > video > audio
        if image is not None:
            b64 = Seedance2APINode._tensor_to_base64(image)
            # 图片以 base64 内联，不需要上传
            # 但如果要获取 URL 用于复用，需要上传
            img_bytes = base64.b64decode(b64.split(",", 1)[1])
            cache_key = hash(img_bytes)
            if cache_key in self._cache:
                return (self._cache[cache_key], "cached")
            result_url = Seedance2APINode._upload_via_proxy(img_bytes, "image.png", "image/png")
            self._cache[cache_key] = result_url
            return (result_url, "uploaded")

        if video is not None:
            file_bytes, filename = _video_input_to_bytes(video)
            if file_bytes:
                cache_key = hash(file_bytes)
                if cache_key in self._cache:
                    return (self._cache[cache_key], "cached")
                result_url = Seedance2APINode._upload_via_proxy(file_bytes, filename or "video.mp4", "video/mp4")
                self._cache[cache_key] = result_url
                return (result_url, "uploaded")
            raise Exception("无法从视频输入提取字节")

        if audio is not None:
            wav_bytes = _audio_input_to_bytes(audio)
            if wav_bytes:
                cache_key = hash(wav_bytes)
                if cache_key in self._cache:
                    return (self._cache[cache_key], "cached")
                result_url = Seedance2APINode._upload_via_proxy(wav_bytes, "audio.wav", "audio/wav")
                self._cache[cache_key] = result_url
                return (result_url, "uploaded")
            raise Exception("无法从音频输入提取字节")

        raise Exception("请连接 image、video、audio 或填入 url")