"""
Seedream 5.0 / 4.x API ComfyUI 节点
- 与 Seedance 2.0 / 2.5 共用同一份 proxy_config.json，按 Key 前缀自动分流（sk-ark-... 走团队网关，原生 Key 直连火山）
- 支持按「画面比例 + 原生分辨率档位（按像素面积自动 8 像素对齐）」或自定义尺寸生图
- 支持 0–10 张参考图（兼容 IMAGE 批次，配合 web/seedream55_dimensions.js 动态渐进扩展端口）
- 支持组图（sequential_image_generation）、本地缓存控制（request_nonce）与安全错误脱敏
"""

import base64
import io
import json
import os
import re
import time
from math import gcd, isqrt

import comfy.utils
import folder_paths
import numpy as np
import requests
import torch
from PIL import Image, ImageOps

from .seedance_api_node import _resolve_api_connection

ASPECT_RATIOS = [
    "auto",
    "1:1",
    "3:2",
    "2:3",
    "4:3",
    "3:4",
    "5:4",
    "4:5",
    "16:9",
    "9:16",
    "2:1",
    "1:2",
    "21:9",
    "9:21",
    "custom",
]
RESOLUTIONS = ["2K", "3K", "4K", "1K"]
REFERENCE_PORTS = tuple(f"ref_image_{i}" for i in range(1, 11))


def _safe_error_text(text, api_key=""):
    msg = str(text)
    if api_key:
        msg = msg.replace(api_key, "[REDACTED]")
    msg = re.sub(r"data:image/[^;\s]+;base64,[A-Za-z0-9+/=]+", "[IMAGE DATA]", msg)
    return msg[:1500]


def encode_reference_batches(batches, max_count=10):
    """将多个 ComfyUI IMAGE 批次编码为 PNG/JPEG Base64 Data URI 列表，按实际张数校验上限。"""
    encoded = []
    for batch in batches:
        if batch is None:
            continue
        if batch.ndim != 4 or batch.shape[-1] not in (1, 3, 4):
            raise ValueError("参考图必须是标准 ComfyUI IMAGE 张量 [B, H, W, C]。")
        for tensor in batch:
            arr = (tensor.detach().cpu().clamp(0, 1).numpy() * 255.0).round().astype(np.uint8)
            if arr.shape[-1] == 1:
                arr = arr[:, :, 0]
            img = Image.fromarray(arr)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            data = buf.getvalue()
            if len(data) <= 2_500_000:
                encoded.append("data:image/png;base64," + base64.b64encode(data).decode("ascii"))
            else:
                jbuf = io.BytesIO()
                img.convert("RGB").save(jbuf, format="JPEG", quality=92, optimize=True)
                encoded.append("data:image/jpeg;base64," + base64.b64encode(jbuf.getvalue()).decode("ascii"))
    if len(encoded) > max_count:
        raise ValueError(f"参考图共 {len(encoded)} 张，最多支持 {max_count} 张（图像批次按实际张数计入）。")
    return encoded


def resolve_seedream5_size(model_id, resolution, aspect_ratio, custom_width=2048, custom_height=2048):
    """解析 Seedream 5.0 / 4.x 输出尺寸：支持预设比例面积计算、auto 档位与 custom 自定义像素宽高。"""
    lower_model = (model_id or "").lower()
    is_50_pro = "seedream-5-0" in lower_model and "pro" in lower_model
    is_50_lite = "seedream-5-0" in lower_model and "pro" not in lower_model

    if aspect_ratio == "custom":
        w, h = int(custom_width), int(custom_height)
        if not (240 <= w <= 8594 and 240 <= h <= 8594):
            raise ValueError("自定义宽高须各在 240–8594 像素之间。")
        if not (1 / 16 <= w / h <= 16):
            raise ValueError("自定义尺寸宽高比必须在 1:16 至 16:1 之间。")
        area = w * h
        if is_50_lite and not (3_686_400 <= area <= 16_777_216):
            raise ValueError(
                f"{model_id} 自定义总像素须在 3,686,400–16,777,216 之间（当前 {w}x{h} = {area:,} px，例如 2048x2048 / 2560x1440）。"
            )
        if is_50_pro and not (921_600 <= area <= 4_624_220):
            raise ValueError(
                f"{model_id} 自定义总像素须在 921,600–4,624,220 之间（当前 {w}x{h} = {area:,} px）。"
            )
        return f"{w}x{h}"

    if resolution not in RESOLUTIONS:
        raise ValueError("resolution 仅支持 1K、2K、3K 或 4K。")

    if is_50_lite and resolution == "1K":
        raise ValueError(f"{model_id} 不支持原生 1K，请选择 2K、3K 或 4K。")
    if is_50_pro and resolution in ("3K", "4K"):
        raise ValueError(f"{model_id} 仅支持原生 1K 或 2K，如需 3K/4K 请切换 doubao-seedream-5-0-260128。")

    if aspect_ratio == "auto":
        return resolution

    if aspect_ratio not in ASPECT_RATIOS:
        raise ValueError("请选择列表中的画面比例。")

    a, b = map(int, aspect_ratio.split(":"))
    d = gcd(a, b)
    a, b = a // d, b // d
    pixels = {"1K": 1024 ** 2, "2K": 2048 ** 2, "3K": 3072 ** 2, "4K": 4096 ** 2}[resolution]
    scale = (isqrt(pixels // (a * b)) // 8) * 8
    w, h = a * scale, b * scale
    return f"{w}x{h}"


class SeedreamAPINode:
    MODEL_CHOICES = [
        "doubao-seedream-5-0-260128",
        "doubao-seedream-5-0-lite-260128",
        "doubao-seedream-5-0-pro-260628",
        "doubao-seedream-4-5-251128",
        "doubao-seedream-4-0-250828",
        "doubao-seedream-3-0-t2i-250415",
    ]

    DESCRIPTION = (
        "火山引擎 Seedream 5.0 / 4.x 文生图与多图参考编辑（支持 0–10 张动态参考图端口、比例面积预设、选 custom 自动展开自定义宽高与组图）。"
        "Seedream 5.5（透明背景/RGBA/1.5K）请使用独立的 Seedream 5.5 节点。"
    )

    def __init__(self):
        self.output_dir = folder_paths.get_output_directory()

    @classmethod
    def INPUT_TYPES(cls):
        optional = {
            **{name: ("IMAGE", {"tooltip": "可选参考图（按端口顺序上传，批次合计最多 10 张）"}) for name in REFERENCE_PORTS},
            "custom_model_id": ("STRING", {"default": "", "tooltip": "可选：覆盖下拉模型 ID（如推理接入点 ep-... 或新版本）"}),
            "sequential_image_generation": (["disabled", "auto"], {"default": "disabled", "tooltip": "开启 auto 可一次生成多张组图"}),
            "max_images": ("INT", {"default": 1, "min": 1, "max": 15, "step": 1, "tooltip": "仅 sequential_image_generation=auto 时生效"}),
            "output_format": (["auto", "png", "jpeg"], {"default": "auto", "tooltip": "auto 不显式传参（兼容全部 4.x/5.0 接入点）；选 png/jpeg 时显式指定"}),
            "response_format": (["url", "b64_json"], {"default": "url"}),
            "timeout_seconds": ("INT", {"default": 300, "min": 30, "max": 1800}),
            "request_nonce": (
                "INT",
                {
                    "default": 0,
                    "min": 0,
                    "max": 2147483647,
                    "control_after_generate": True,
                    "tooltip": "本地缓存控制（不发给 API）。保持 fixed 可避免重复扣费；递增/随机触发重新出图",
                },
            ),
        }
        return {
            "required": {
                "api_key": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "填 sk-ark-... 自动走团队网关；填火山原生 Key 自动直连火山；留空读 proxy_config.json",
                    },
                ),
                "model_id": (cls.MODEL_CHOICES, {"default": cls.MODEL_CHOICES[0]}),
                "prompt": ("STRING", {"multiline": True, "default": "", "tooltip": "图像描述提示词"}),
                "resolution": (RESOLUTIONS, {"default": "2K", "tooltip": "原生分辨率档位（5.0 支持 2K/3K/4K；5.0 Pro 支持 1K/2K）；custom 时以宽高为准"}),
                "aspect_ratio": (ASPECT_RATIOS, {"default": "1:1", "tooltip": "auto 只传档位；预设按面积自动 8 对齐；custom 自动展开下方自定义宽高"}),
                "custom_width": ("INT", {"default": 2048, "min": 240, "max": 8594, "step": 1, "tooltip": "仅 aspect_ratio=custom 时显示并生效"}),
                "custom_height": ("INT", {"default": 2048, "min": 240, "max": 8594, "step": 1, "tooltip": "仅 aspect_ratio=custom 时显示并生效"}),
                "seed": ("INT", {"default": -1, "min": -1, "max": 2147483647, "control_after_generate": False}),
                "watermark": ("BOOLEAN", {"default": False}),
            },
            "optional": optional,
        }

    RETURN_TYPES = ("IMAGE", "STRING", "STRING")
    RETURN_NAMES = ("images", "image_paths", "response_json")
    FUNCTION = "generate_image"
    CATEGORY = "Volcengine/Seedream"

    @staticmethod
    def _pil_to_tensor(img):
        img = ImageOps.exif_transpose(img).convert("RGB")
        arr = np.array(img, dtype=np.float32) / 255.0
        return torch.from_numpy(arr)

    @staticmethod
    def _stack_pil_images(pil_images):
        if not pil_images:
            raise RuntimeError("API 返回中未包含任何有效图片。")
        target_size = pil_images[0].size
        tensors = []
        for img in pil_images:
            if img.size != target_size:
                img = img.resize(target_size, Image.Resampling.LANCZOS)
            tensors.append(SeedreamAPINode._pil_to_tensor(img))
        return torch.stack(tensors, dim=0)

    def generate_image(
        self,
        api_key,
        model_id,
        prompt,
        resolution="2K",
        aspect_ratio="1:1",
        custom_width=2048,
        custom_height=2048,
        seed=-1,
        watermark=False,
        custom_model_id="",
        sequential_image_generation="disabled",
        max_images=1,
        output_format="auto",
        response_format="url",
        timeout_seconds=300,
        request_nonce=0,
        **ref_slots,
    ):
        if not prompt or not prompt.strip():
            raise ValueError("请输入图像生成提示词 (prompt)。")

        effective_model = custom_model_id.strip() if custom_model_id and custom_model_id.strip() else model_id
        final_size = resolve_seedream5_size(effective_model, resolution, aspect_ratio, custom_width, custom_height)

        api_base_url, effective_key = _resolve_api_connection(api_key)
        if not effective_key:
            raise RuntimeError("请输入 API Key（填 sk-ark-... 走团队网关，或填火山原生 Key 直连火山）。")

        pbar = comfy.utils.ProgressBar(100)
        pbar.update_absolute(10)

        ref_batches = [ref_slots.get(name) for name in REFERENCE_PORTS]
        ref_b64_list = encode_reference_batches(ref_batches, max_count=10)

        payload = {
            "model": effective_model,
            "prompt": prompt.strip(),
            "size": final_size,
            "watermark": bool(watermark),
            "response_format": response_format,
            "sequential_image_generation": sequential_image_generation,
        }
        if output_format in ("png", "jpeg"):
            payload["output_format"] = output_format
        if int(seed) >= 0:
            payload["seed"] = int(seed)
        if sequential_image_generation == "auto":
            payload["sequential_image_generation_options"] = {"max_images": int(max_images)}
        if len(ref_b64_list) == 1:
            payload["image"] = ref_b64_list[0]
            print("[Seedream] 参考图 x1 ✓")
        elif len(ref_b64_list) > 1:
            payload["image"] = ref_b64_list
            print(f"[Seedream] 参考图 x{len(ref_b64_list)} ✓")

        pbar.update_absolute(25)

        url = f"{api_base_url}/api/v3/images/generations"
        headers = {
            "Authorization": f"Bearer {effective_key}",
            "Content-Type": "application/json",
        }
        print(f"[Seedream] 提交生图请求 -> {url} (model={effective_model}, size={final_size})")

        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=int(timeout_seconds), allow_redirects=False)
        except requests.RequestException as exc:
            raise RuntimeError(
                "Seedream 请求连接异常或超时（服务端可能已扣费，请先查后台记录再决定是否重跑）："
                + _safe_error_text(exc, effective_key)
            ) from None

        if resp.status_code != 200:
            raise RuntimeError(f"Seedream 生图失败 (HTTP {resp.status_code}): {_safe_error_text(resp.text, effective_key)}")

        try:
            data = resp.json()
        except ValueError:
            raise RuntimeError("Seedream 返回非 JSON 响应。") from None

        if isinstance(data, dict) and data.get("error"):
            raise RuntimeError("Seedream API 错误: " + _safe_error_text(data["error"], effective_key))

        pbar.update_absolute(70)

        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            raise RuntimeError("Seedream 返回中未找到图片数据: " + _safe_error_text(data, effective_key))

        pil_images = []
        saved_paths = []
        ts = int(time.time())

        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            img_bytes = None
            if item.get("b64_json"):
                raw_b64 = item["b64_json"]
                if raw_b64.startswith("data:"):
                    raw_b64 = raw_b64.split(",", 1)[1]
                img_bytes = base64.b64decode(raw_b64)
            elif item.get("url"):
                img_url = item["url"]
                if img_url.startswith("/"):
                    img_url = f"{api_base_url}{img_url}"
                dl = requests.get(img_url, timeout=(15, int(timeout_seconds)))
                if dl.status_code != 200:
                    raise RuntimeError(f"下载生成图片失败 ({dl.status_code}): {img_url}")
                img_bytes = dl.content

            if not img_bytes:
                continue

            img = ImageOps.exif_transpose(Image.open(io.BytesIO(img_bytes))).convert("RGB")
            pil_images.append(img)

            filename = f"seedream_{ts}_{idx + 1}.png"
            filepath = os.path.join(self.output_dir, filename)
            img.save(filepath, format="PNG")
            saved_paths.append(filepath)
            print(f"[Seedream] 图片已保存: {filepath}")

        batch_tensor = self._stack_pil_images(pil_images)
        pbar.update_absolute(100)

        clean_resp = dict(data)
        if isinstance(clean_resp.get("data"), list):
            clean_resp["data"] = [
                {k: ("[b64_json]" if k == "b64_json" else v) for k, v in it.items()}
                if isinstance(it, dict)
                else it
                for it in clean_resp["data"]
            ]

        return (
            batch_tensor,
            "\n".join(saved_paths),
            json.dumps(clean_resp, ensure_ascii=False, indent=2),
        )
