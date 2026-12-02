"""
Seedance 2.5 API ComfyUI 节点（独立于 Seedance 2.0）
- 支持 5 种任务模式：Text（文生）/ Frames（首尾帧）/ Reference（全模态参考）/ Edit（视频编辑）/ Extend（视频延长）
- 配合 web/seedance25_slots.js 动态渐进扩展输入端口：最多 30 张参考图 / 10 段参考视频 / 10 段参考音频
- 与 Seedance 2.0 / Seedream 共用同一份 proxy_config.json，按 Key 前缀自动分流（sk-ark-... 走团队网关，原生 Key 直连火山）
- 内置提交前本地参数与素材规格校验（尺寸/时长/模式约束），避免无效请求扣费
"""

import base64
import io
import json
import os
import time
from fractions import Fraction
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

import comfy.utils
import cv2
import folder_paths
import numpy as np
import requests
import torch
from PIL import Image

try:
    from comfy.model_management import throw_exception_if_processing_interrupted as check_interrupt
except ImportError:
    def check_interrupt():
        return None

try:
    from comfy.comfy_types import IO
except ImportError:
    class IO:
        VIDEO = "VIDEO"
        AUDIO = "AUDIO"

from .seedance_api_node import (
    Seedance2APINode,
    _audio_input_to_bytes,
    _resolve_api_connection,
    _video_input_to_bytes,
)

MODES = ("Text", "Frames", "Reference", "Edit", "Extend")
RATIOS = ("adaptive", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9")
RESOLUTIONS = ("720p", "480p", "1080p", "4k")
MEDIA_GROUPS = (
    ("image", "ref_image_", "IMAGE", 30),
    ("video", "ref_video_", IO.VIDEO, 10),
    ("audio", "ref_audio_", IO.AUDIO, 10),
)
MB = 1_000_000


def _plan_inputs(prompt, mode, duration, ratio, resolution, seed, model_id, first_frame, last_frame, slots):
    """提交前本地校验 Seedance 2.5 模式、参数和素材数量限制。"""
    if mode not in MODES or ratio not in RATIOS or resolution not in RESOLUTIONS:
        raise ValueError("任务模式、画幅或分辨率不在允许列表中。")
    if "flash" in model_id.lower() and resolution not in ("480p", "720p"):
        raise ValueError("Seedance 2.5 Flash 仅支持 480p / 720p，如需 1080p / 4k 请切换至旗舰版 doubao-seedance-2-5-260628。")
    if not isinstance(duration, int) or (duration != -1 and not 4 <= duration <= 30):
        raise ValueError("duration 仅支持 -1（自动）或 4–30 的整数秒。")
    if not isinstance(seed, int) or not -1 <= seed <= 2147483647:
        raise ValueError("seed 必须在 -1 至 2147483647 之间。")
    if mode in ("Frames", "Edit", "Extend") and ratio != "adaptive":
        raise ValueError(f"{mode} 模式的 ratio 必须选 adaptive。")
    if mode == "Edit" and duration != -1:
        raise ValueError("Edit 模式的 duration 必须为 -1（跟随被编辑视频时长）。")
    if mode == "Extend" and duration == -1:
        raise ValueError("Extend 模式的 duration 必须填 4–30（最终成片总长），不能填 -1。")
    if mode in ("Text", "Edit", "Extend") and not (prompt or "").strip():
        raise ValueError(f"{mode} 模式必须填写提示词（prompt）。")

    references = []
    video_count = 0
    for kind, prefix, _, limit in MEDIA_GROUPS:
        local = []
        for i in range(1, limit + 1):
            name = f"{prefix}{i}"
            value = slots.get(name)
            if value is None:
                continue
            if kind == "image":
                if value.ndim != 4 or len(value) == 0:
                    raise ValueError(f"{name} 需要非空 IMAGE 批次。")
                for j in range(len(value)):
                    local.append((kind, "reference_image", name if len(value) == 1 else f"{name}[{j}]", value[j:j + 1]))
            else:
                local.append((kind, f"reference_{kind}", name, value))
        if len(local) > limit:
            raise ValueError(f"{kind} 参考素材共 {len(local)} 项，最多支持 {limit} 项（图像批次按实际张数计数）。")
        references.extend(local)
        if kind == "video":
            video_count = len(local)

    frames = [
        ("image", name, name, val)
        for name, val in (("first_frame", first_frame), ("last_frame", last_frame))
        if val is not None
    ]
    if mode == "Frames":
        if first_frame is None or references:
            raise ValueError("Frames 模式需要接入 first_frame（可选 last_frame），且不能混用参考素材。")
        if any(val.ndim != 4 or len(val) != 1 for _, _, _, val in frames):
            raise ValueError("first_frame 和 last_frame 各只能是单张图，不能接图像批次。")
        return frames

    if frames:
        raise ValueError("first_frame / last_frame 只能在 Frames 模式使用。")
    if mode == "Text" and references:
        raise ValueError("Text 模式不接受参考素材；请切换到 Reference / Edit / Extend 模式。")
    if mode == "Reference" and not references:
        raise ValueError("Reference 模式至少需要接入 1 项参考素材（图片、视频或音频）。")
    if mode in ("Edit", "Extend") and video_count == 0:
        raise ValueError(f"{mode} 模式至少需要接入 1 段参考视频（ref_video_1），并在提示词中指明操作。")
    return references


def _check_media_duration(kind, label, seconds, totals):
    if not 2.0 <= seconds <= 30.0:
        raise ValueError(f"{label} 时长 {seconds:.2f}s，单段须为 2–30s。")
    totals[kind] += seconds
    if totals[kind] > 30.001:
        raise ValueError(f"{kind} 参考素材总时长超过 30s（当前累计 {totals[kind]:.1f}s）。")


def _encode_image_data_uri(image_tensor, label, prefer_jpeg=False):
    """校验单张 IMAGE tensor 规格并编码为 Base64 Data URI。"""
    _, h, w, _ = image_tensor.shape
    if not (300 <= w <= 6000 and 300 <= h <= 6000 and 0.4 <= (w / h) <= 2.5):
        raise ValueError(f"{label} 图像尺寸 {w}×{h} 不合规：宽高各须为 300–6000，宽高比须在 0.4–2.5。")

    arr = np.clip(255.0 * image_tensor[0].detach().cpu().numpy(), 0, 255).astype(np.uint8)
    img = Image.fromarray(arr).convert("RGB")

    # 多图模式或单张 PNG 偏大时自动改用高质量 JPEG（92），防止 30 张参考图撑爆 JSON 请求体
    if not prefer_jpeg:
        buf = BytesIO()
        img.save(buf, format="PNG")
        data = buf.getvalue()
        if len(data) <= 1_500_000:
            return f"data:image/png;base64,{base64.b64encode(data).decode('utf-8')}"

    buf = BytesIO()
    img.save(buf, format="JPEG", quality=92, optimize=True)
    data = buf.getvalue()
    if len(data) >= 30 * MB:
        raise ValueError(f"{label} 压缩后仍超过 30MB，请缩小图片分辨率。")
    return f"data:image/jpeg;base64,{base64.b64encode(data).decode('utf-8')}"


def _inspect_and_extract_video(video_input, label, totals, video_durations):
    """校验参考视频规格（格式/体积/编码/FPS/分辨率/时长）并返回 (bytes, filename)。"""
    file_bytes, filename = _video_input_to_bytes(video_input)
    if not file_bytes:
        raise ValueError(f"无法从 {label} 提取有效视频数据。")

    ext = os.path.splitext(filename or "video.mp4")[1].lower() or ".mp4"
    if ext not in (".mp4", ".mov"):
        raise ValueError(f"{label} 仅支持 MP4 / MOV 格式（当前为 {ext}）。")
    if not 0 < len(file_bytes) <= 200 * MB:
        raise ValueError(f"{label} 文件为空或超过 200MB。")

    seconds = None
    try:
        import av

        with av.open(BytesIO(file_bytes)) as container:
            if not container.streams.video:
                raise ValueError(f"{label} 不包含有效视频流。")
            stream = container.streams.video[0]
            w, h = stream.width, stream.height
            fps = float(stream.average_rate or 0)
            codec = stream.codec_context.name
            if codec not in ("h264", "hevc"):
                raise ValueError(f"{label} 编码为 {codec}，Seedance 2.5 要求 H.264 / H.265。")
            if fps > 0 and not (24 <= fps <= 60):
                raise ValueError(f"{label} 帧率为 {fps:.1f} FPS，要求 24–60 FPS。")
            if not (300 <= w <= 6000 and 300 <= h <= 6000 and 0.4 <= (w / h) <= 2.5 and 407696 <= w * h <= 8847360):
                raise ValueError(f"{label} 视频尺寸 {w}×{h} 不在支持范围（480p–4K，宽高比 0.4–2.5）。")
            if container.duration is not None:
                seconds = float(container.duration) / 1_000_000.0
            elif stream.duration is not None and stream.time_base is not None:
                seconds = float(stream.duration * stream.time_base)
    except ImportError:
        pass

    if seconds is None:
        get_dur = getattr(video_input, "get_duration", None)
        if callable(get_dur):
            try:
                seconds = float(get_dur())
            except Exception:
                seconds = None

    if seconds is not None and seconds > 0:
        _check_media_duration("video", label, seconds, totals)
        video_durations.append(seconds)

    return file_bytes, (filename or f"{label}.mp4")


def _inspect_and_extract_audio(audio_input, label, totals):
    """校验参考音频时长（2–30s，总计<=30s）与体积（<=15MB）并转为 WAV bytes。"""
    if isinstance(audio_input, dict) and audio_input.get("waveform") is not None:
        waveform = audio_input["waveform"]
        rate = int(audio_input.get("sample_rate", 44100))
        if rate <= 0 or waveform.ndim not in (1, 2, 3) or (waveform.ndim == 3 and len(waveform) != 1):
            raise ValueError(f"{label} 需要单段有效的 ComfyUI AUDIO。")
        _check_media_duration("audio", label, waveform.shape[-1] / rate, totals)

    wav_bytes = _audio_input_to_bytes(audio_input)
    if not wav_bytes:
        raise ValueError(f"无法从 {label} 提取有效音频数据。")
    if len(wav_bytes) > 15 * MB:
        raise ValueError(f"{label} 转为 WAV 后超过 15MB 限制。")
    return wav_bytes


class Seedance25APINode:
    """Seedance 2.5 独立视频生成节点（支持 5 模式与动态扩展参考素材端口）。"""

    MODEL_CHOICES = [
        "doubao-seedance-2-5-260628",
        "doubao-seedance-2-5-flash-261115",
    ]

    DESCRIPTION = (
        "火山引擎 Seedance 2.5（支持 Text/Frames/Reference/Edit/Extend 五种模式，"
        "动态端口最多支持 30 张参考图 / 10 段视频 / 10 段音频，480p–4k、4–30秒）。"
    )

    def __init__(self):
        self.output_dir = folder_paths.get_output_directory()

    @classmethod
    def INPUT_TYPES(cls):
        required = {
            "api_key": (
                "STRING",
                {
                    "default": "",
                    "tooltip": "填 sk-ark-... 自动走团队网关；填火山原生 Key 自动直连火山；留空读 proxy_config.json",
                },
            ),
            "model_id": (cls.MODEL_CHOICES, {"default": cls.MODEL_CHOICES[0]}),
            "prompt": ("STRING", {"multiline": True, "default": "", "tooltip": "视频描述或编辑/延长指令提示词"}),
            "mode": (
                list(MODES),
                {
                    "default": "Text",
                    "tooltip": "Text 文生；Frames 首/首尾帧；Reference 全模态参考；Edit 视频编辑；Extend 视频延长",
                },
            ),
            "duration": (
                "INT",
                {
                    "default": 5,
                    "min": -1,
                    "max": 30,
                    "step": 1,
                    "tooltip": "-1 为智能自动；否则 4–30 秒。Edit 固定 -1；Extend 必须填 4–30（最终总长）",
                },
            ),
            "ratio": (
                list(RATIOS),
                {"default": "adaptive", "tooltip": "Frames、Edit、Extend 模式必须选 adaptive"},
            ),
            "resolution": (
                list(RESOLUTIONS),
                {"default": "720p", "tooltip": "2.5 旗舰支持 480p/720p/1080p/4k；2.5 Flash 支持 480p/720p"},
            ),
            "generate_audio": ("BOOLEAN", {"default": True, "tooltip": "是否生成原生同步音轨"}),
            "watermark": ("BOOLEAN", {"default": False}),
            "seed": ("INT", {"default": -1, "min": -1, "max": 2147483647, "tooltip": "-1 随机"}),
        }
        optional = {
            "return_last_frame": ("BOOLEAN", {"default": False, "tooltip": "返回尾帧图片，用于视频接力续写"}),
            "enable_web_search": ("BOOLEAN", {"default": False, "tooltip": "开启联网搜索"}),
            "safety_identifier": ("STRING", {"default": "", "tooltip": "终端用户唯一标识符，用于安全审计"}),
            "execution_expires_after": (
                "INT",
                {"default": 172800, "min": 3600, "max": 259200, "step": 3600, "tooltip": "任务超时时间（秒），默认48小时"},
            ),
            "custom_model_id": (
                "STRING",
                {"default": "", "tooltip": "可选：覆盖下拉模型 ID（如填写推理接入点 ep-... 或新版本模型）"},
            ),
            "first_frame": ("IMAGE", {"tooltip": "Frames 模式首帧图"}),
            "last_frame": ("IMAGE", {"tooltip": "Frames 模式尾帧图（可选）"}),
        }
        # 声明最多 30 图 / 10 视频 / 10 音频，前端 web/seedance25_slots.js 会自动折叠为每组 2 个并在连接时渐进增加
        for _, prefix, type_name, count in MEDIA_GROUPS:
            for i in range(1, count + 1):
                optional[f"{prefix}{i}"] = (type_name,)
        return {"required": required, "optional": optional}

    RETURN_TYPES = ("IMAGE", "IMAGE", "STRING", IO.VIDEO, IO.AUDIO, "STRING")
    RETURN_NAMES = ("video_frames", "last_frame_image", "video_path", "video", "audio", "task_id")
    FUNCTION = "generate_video"
    CATEGORY = "Volcengine/Seedance"

    def generate_video(
        self,
        api_key,
        model_id,
        prompt,
        mode,
        duration,
        ratio,
        resolution,
        generate_audio=True,
        watermark=False,
        seed=-1,
        return_last_frame=False,
        enable_web_search=False,
        safety_identifier="",
        execution_expires_after=172800,
        custom_model_id="",
        first_frame=None,
        last_frame=None,
        **slots,
    ):
        effective_model = custom_model_id.strip() if custom_model_id and custom_model_id.strip() else model_id

        # 1. 本地预校验（不消耗额度）
        refs = _plan_inputs(
            prompt=prompt,
            mode=mode,
            duration=duration,
            ratio=ratio,
            resolution=resolution,
            seed=seed,
            model_id=effective_model,
            first_frame=first_frame,
            last_frame=last_frame,
            slots=slots,
        )

        api_base_url, effective_key = _resolve_api_connection(api_key)
        if not effective_key:
            raise Exception("请输入 API Key（填 sk-ark-... 走团队网关，或填火山原生 Key 直连火山）")

        # 2. 校验并准备参考素材
        pbar = comfy.utils.ProgressBar(100)
        pbar.update_absolute(5)

        totals = {"video": 0.0, "audio": 0.0}
        video_durations = []
        image_count = sum(1 for k, _, _, _ in refs if k == "image")
        prefer_jpeg = image_count > 6

        prepared_items = []
        for kind, role, label, val in refs:
            check_interrupt()
            if kind == "image":
                data_uri = _encode_image_data_uri(val, label, prefer_jpeg=prefer_jpeg)
                prepared_items.append((kind, role, label, data_uri))
            elif kind == "video":
                v_bytes, v_name = _inspect_and_extract_video(val, label, totals, video_durations)
                prepared_items.append((kind, role, label, (v_bytes, v_name)))
            elif kind == "audio":
                a_bytes = _inspect_and_extract_audio(val, label, totals)
                prepared_items.append((kind, role, label, a_bytes))

        if mode == "Edit" and len(video_durations) == 1 and video_durations[0] < 4.0:
            raise ValueError(f"Edit 模式下待编辑视频时长为 {video_durations[0]:.2f}s，必须在 4–30 秒之间。")

        # 3. 组装 content（视频/音频通过代理上传至 TOS，图片使用优化后的 Base64 Data URI）
        content = []
        if (prompt or "").strip():
            content.append({"type": "text", "text": prompt.strip()})

        total_prep = max(1, len(prepared_items))
        for idx, (kind, role, label, item) in enumerate(prepared_items, 1):
            check_interrupt()
            if kind == "image":
                content.append({
                    "type": "image_url",
                    "image_url": {"url": item},
                    "role": role,
                })
            elif kind == "video":
                v_bytes, v_name = item
                url = Seedance2APINode._upload_via_proxy(v_bytes, v_name, "video/mp4", auth_token=effective_key)
                content.append({
                    "type": "video_url",
                    "video_url": {"url": url},
                    "role": role,
                })
            elif kind == "audio":
                url = Seedance2APINode._upload_via_proxy(item, f"{label}.wav", "audio/wav", auth_token=effective_key)
                content.append({
                    "type": "audio_url",
                    "audio_url": {"url": url},
                    "role": role,
                })
            pbar.update_absolute(5 + int(25 * idx / total_prep))

        # 4. 构建火山方舟原生 Seedance 2.5 请求体
        payload = {
            "model": effective_model,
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
        if mode in ("Reference", "Edit", "Extend"):
            payload["omni_reference_task_type"] = mode.lower()
        if enable_web_search:
            payload["tools"] = [{"type": "web_search"}]
        if safety_identifier and safety_identifier.strip():
            payload["safety_identifier"] = safety_identifier.strip()

        headers = {
            "Authorization": f"Bearer {effective_key}",
            "Content-Type": "application/json",
        }
        create_url = f"{api_base_url}/api/v3/contents/generations/tasks"
        log_payload = {k: v for k, v in payload.items() if k != "content"}
        log_payload["mode"] = mode
        log_payload["content_items"] = len(content)
        print(f"[Seedance 2.5] 提交任务 ({create_url}): {json.dumps(log_payload, ensure_ascii=False)}")

        check_interrupt()
        pbar.update_absolute(35)

        with requests.Session() as session:
            resp = session.post(create_url, headers=headers, json=payload, timeout=(15, 120))
            if resp.status_code != 200:
                raise Exception(f"Seedance 2.5 任务提交失败 ({resp.status_code}): {resp.text}")

            task_data = resp.json()
            task_id = task_data.get("id")
            if not task_id:
                raise Exception(f"未获取到 Task ID: {task_data}")

            print(f"[Seedance 2.5] 任务提交成功，Task ID: {task_id}，开始轮询...")
            pbar.update_absolute(40)

            # 5. 可中断轮询（最长 30 分钟，适配 4K / 30s 生成）
            query_url = f"{api_base_url}/api/v3/contents/generations/tasks/{quote(task_id, safe='')}"
            video_url = None
            last_frame_url = None
            max_wait_time = 1800
            start_time = time.monotonic()

            while True:
                elapsed = time.monotonic() - start_time
                if elapsed > max_wait_time:
                    raise Exception(
                        f"等待 Seedance 2.5 任务超时（>30 分钟）。Task ID: {task_id}，远端可能仍在运行，请先查后台勿直接重提。"
                    )

                for _ in range(5):
                    check_interrupt()
                    time.sleep(1)

                try:
                    q_resp = session.get(query_url, headers=headers, timeout=(10, 30))
                except requests.exceptions.RequestException as e:
                    print(f"[Seedance 2.5] 查询网络波动，继续重试: {e}")
                    continue

                if q_resp.status_code in (429, 500, 502, 503, 504):
                    print(f"[Seedance 2.5] 上游暂忙 ({q_resp.status_code})，继续轮询...")
                    continue
                if q_resp.status_code != 200:
                    raise Exception(f"查询任务状态失败 ({q_resp.status_code}): {q_resp.text}")

                q_data = q_resp.json()
                status = str(q_data.get("status", "")).lower()
                print(f"[Seedance 2.5] 任务 {task_id} 状态: {status} ({elapsed:.0f}s)")
                pbar.update_absolute(min(90, 40 + int((elapsed / 300.0) * 50)))

                if status in ("succeeded", "success", "completed"):
                    video_url = Seedance2APINode._extract_video_url(q_data)
                    if not video_url:
                        raise Exception(f"任务成功但未找到视频 URL: {json.dumps(q_data, ensure_ascii=False)}")
                    if return_last_frame:
                        last_frame_url = Seedance2APINode._extract_last_frame_url(q_data)
                    break
                if status in ("failed", "failure", "expired", "cancelled", "canceled"):
                    raise Exception(f"Seedance 2.5 生成失败 ({status}): {q_data.get('error') or q_data}")

        # 6. 流式下载视频并转为 ComfyUI 输出
        if video_url.startswith("/"):
            video_url = f"{api_base_url}{video_url}"
        if last_frame_url and last_frame_url.startswith("/"):
            last_frame_url = f"{api_base_url}{last_frame_url}"

        pbar.update_absolute(92)
        filename = f"seedance25_{int(time.time())}.mp4"
        filepath = os.path.join(self.output_dir, filename)
        part_path = filepath + ".part"
        try:
            with requests.get(video_url, stream=True, timeout=(15, 180)) as dl:
                dl.raise_for_status()
                with open(part_path, "wb") as f:
                    for chunk in dl.iter_content(1024 * 1024):
                        check_interrupt()
                        if chunk:
                            f.write(chunk)
            os.replace(part_path, filepath)
        finally:
            if os.path.exists(part_path):
                try:
                    os.remove(part_path)
                except OSError:
                    pass
        print(f"[Seedance 2.5] 视频已保存: {filepath}")

        pbar.update_absolute(95)
        video_tensor = Seedance2APINode._load_video_as_tensor(filepath)
        audio_output = Seedance2APINode._extract_audio(filepath)

        last_frame_tensor = None
        if last_frame_url:
            try:
                last_frame_tensor = Seedance2APINode._url_to_tensor(last_frame_url)
            except Exception as e:
                print(f"[Seedance 2.5] 尾帧图片下载失败: {e}")
        if last_frame_tensor is None and video_tensor is not None and video_tensor.shape[0] > 0:
            last_frame_tensor = video_tensor[-1:].clone()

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
                        frame_rate=Fraction(24),
                    )
                )
            except Exception as e:
                print(f"[Seedance 2.5] VIDEO 输出构造失败: {e}")

        pbar.update_absolute(100)
        return (video_tensor, last_frame_tensor, filepath, video_output, audio_output, task_id)
