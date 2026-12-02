"""
Seedream 5.5 API ComfyUI 节点（独立于 Seedream 5.0 / 4.x）
- 对齐火山方舟官方 Seedream 5.5（doubao-seedream-5-5-261028）及同事 Comfly Seedream 5.5 全部能力：
  * 原生 1K / 1.5K / 2K 像素预设表 + auto + custom 自定义宽高（配合 web/seedream55_dimensions.js 自动显隐宽高项）
  * 原生透明背景生成（background: auto / transparent / opaque），输出 RGB、RGBA（image_for_save）与 MASK 通道
  * 0–10 张参考图（动态渐进端口，批次合计最多 10 张）
  * 与 Seedance 2.0 / 2.5 共用同一份 proxy_config.json，按 Key 前缀自动分流（sk-ark-... 走团队网关，原生 Key 直连火山）
"""

import base64
import io
import json
import os
import time

import comfy.utils
import folder_paths
import numpy as np
import requests
import torch
from PIL import Image, ImageOps

from .seedance_api_node import _resolve_api_connection
from .seedream_api_node import _safe_error_text, encode_reference_batches

MODEL_CHOICES = [
    "doubao-seedream-5-5-261028",
]

REFERENCE_PORTS = tuple(f"ref_image_{i}" for i in range(1, 11))

# 官方 Seedream 5.5 像素预设表
RATIOS = ("1:1", "3:4", "4:3", "16:9", "9:16", "2:3", "3:2", "21:9")
PRESETS = {
    "1K": ("1024x1024", "880x1184", "1184x880", "1360x768", "768x1360", "832x1248", "1248x832", "1568x672"),
    "1.5K": ("1536x1536", "1328x1776", "1776x1328", "2048x1152", "1152x2048", "1248x1888", "1888x1248", "2352x1008"),
    "2K": ("2048x2048", "1776x2368", "2368x1776", "2736x1536", "1536x2736", "1680x2512", "2512x1680", "3136x1344"),
}
BACKGROUNDS = ["auto", "transparent", "opaque"]
OUTPUT_FORMATS = ["png", "jpeg"]
RESPONSE_FORMATS = ["url", "b64_json"]


def resolve_seedream55_size(resolution, aspect_ratio, width, height):
    """按官方 5.5 像素表或自定义范围解析输出尺寸。"""
    if resolution not in PRESETS:
        raise ValueError("Seedream 5.5 分辨率档位支持 1K、1.5K 或 2K。")
    if aspect_ratio == "auto":
        return resolution
    if aspect_ratio == "custom":
        if not (
            240 <= width <= 8594
            and 240 <= height <= 8594
            and 921_600 <= width * height <= 4_624_220
            and width <= 16 * height
            and height <= 16 * width
        ):
            raise ValueError("自定义宽高须各在 240–8594 px、总像素 921,600–4,624,220、宽高比 1:16–16:1。")
        return f"{width}x{height}"
    if aspect_ratio not in RATIOS:
        raise ValueError("请选择节点提供的画幅比例。")
    return PRESETS[resolution][RATIOS.index(aspect_ratio)]


def decode_rgba_image(content, background):
    """解码图片为 ComfyUI (rgb_image, image_for_save_rgba, mask, pil_image)。"""
    with Image.open(io.BytesIO(content)) as raw:
        img = ImageOps.exif_transpose(raw)
        has_alpha = "A" in img.getbands() or "transparency" in img.info
        if background == "transparent" and not has_alpha:
            raise ValueError("transparent 透明模式下返回的图片不包含 Alpha 通道。")
        converted = img.convert("RGBA" if has_alpha else "RGB")
        pixels = np.array(converted, dtype=np.float32) / 255.0

    exported = torch.from_numpy(pixels).unsqueeze(0)
    rgb = exported[..., :3].contiguous()
    mask = (1.0 - exported[..., 3]) if has_alpha else torch.zeros_like(rgb[..., 0])
    return rgb, exported, mask, converted


class Seedream55APINode:
    """火山引擎 Seedream 5.5 独立图像生成与编辑节点（支持透明背景 RGBA / MASK / 1.5K / 10 参考图）。"""

    CATEGORY = "Volcengine/Seedream"
    DESCRIPTION = (
        "火山引擎 Seedream 5.5（doubao-seedream-5-5-261028）：支持 0–10 张参考图、1K/1.5K/2K 官方像素预设与原生透明背景。"
        "保留透明通道请将 image_for_save 直接连接 Save Image。"
    )
    FUNCTION = "generate"
    RETURN_TYPES = ("IMAGE", "IMAGE", "MASK", "STRING", "STRING")
    RETURN_NAMES = ("image", "image_for_save", "mask", "image_path", "response_json")

    def __init__(self):
        self.output_dir = folder_paths.get_output_directory()

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "api_key": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "填 sk-ark-... 自动走团队网关；填火山原生 Key 自动直连火山；留空读 proxy_config.json",
                    },
                ),
                "model_id": (MODEL_CHOICES, {"default": MODEL_CHOICES[0]}),
                "prompt": ("STRING", {"multiline": True, "default": "", "tooltip": "图像描述或编辑指令提示词"}),
                "resolution": (list(PRESETS), {"default": "2K", "tooltip": "原生分辨率档位（1K / 1.5K / 2K）；custom 时以宽高为准"}),
                "aspect_ratio": (
                    ["auto", *RATIOS, "custom"],
                    {"default": "1:1", "tooltip": "auto 只传分辨率档位；预设按 5.5 官方像素表；custom 使用下方宽高"},
                ),
                "background": (
                    BACKGROUNDS,
                    {"default": "auto", "tooltip": "transparent 生成原生透明背景（需 output_format=png，保存请接 image_for_save）"},
                ),
                "output_format": (OUTPUT_FORMATS, {"default": "png", "tooltip": "服务端返回原图编码；透明模式必须选 png"}),
                "custom_width": ("INT", {"default": 2048, "min": 240, "max": 8594}),
                "custom_height": ("INT", {"default": 2048, "min": 240, "max": 8594}),
                "watermark": ("BOOLEAN", {"default": False}),
                "response_format": (RESPONSE_FORMATS, {"default": "url"}),
                "request_nonce": (
                    "INT",
                    {
                        "default": 0,
                        "min": 0,
                        "max": 2147483647,
                        "control_after_generate": True,
                        "tooltip": "本地缓存编号，不是模型种子。相同参数需要重新出图时递增；保持 fixed 避免误触发重复扣费",
                    },
                ),
            },
            "optional": {
                **{name: ("IMAGE", {"tooltip": "可选参考图（按端口顺序上传，批次合计最多 10 张）"}) for name in REFERENCE_PORTS},
                "custom_model_id": (
                    "STRING",
                    {"default": "", "tooltip": "可选：覆盖下拉模型 ID（如填写推理接入点 ep-... 或新版本）"},
                ),
                "timeout_seconds": ("INT", {"default": 600, "min": 30, "max": 1800}),
            },
        }

    def generate(
        self,
        api_key,
        model_id,
        prompt,
        resolution,
        aspect_ratio,
        background,
        output_format,
        custom_width,
        custom_height,
        watermark,
        response_format,
        request_nonce,
        custom_model_id="",
        timeout_seconds=600,
        **ref_slots,
    ):
        if not prompt or not prompt.strip():
            raise ValueError("请填写提示词（prompt）。")
        if background not in BACKGROUNDS or output_format not in OUTPUT_FORMATS or response_format not in RESPONSE_FORMATS:
            raise ValueError("请选择有效的背景、图像编码及响应格式。")
        if background == "transparent" and output_format != "png":
            raise ValueError("transparent 透明背景必须将 output_format 设置为 png。")

        size = resolve_seedream55_size(resolution, aspect_ratio, int(custom_width), int(custom_height))
        effective_model = custom_model_id.strip() if custom_model_id and custom_model_id.strip() else model_id

        api_base_url, effective_key = _resolve_api_connection(api_key)
        if not effective_key:
            raise RuntimeError("请输入 API Key（填 sk-ark-... 走团队网关，或填火山原生 Key 直连火山）。")

        pbar = comfy.utils.ProgressBar(100)
        pbar.update_absolute(10)

        ref_batches = [ref_slots.get(name) for name in REFERENCE_PORTS]
        encoded_refs = encode_reference_batches(ref_batches, max_count=10)

        payload = {
            "model": effective_model,
            "prompt": prompt.strip(),
            "size": size,
            "background": background,
            "output_format": output_format,
            "response_format": response_format,
            "watermark": bool(watermark),
        }
        if len(encoded_refs) == 1:
            payload["image"] = encoded_refs[0]
            print("[Seedream 5.5] 参考图 x1 ✓")
        elif len(encoded_refs) > 1:
            payload["image"] = encoded_refs
            print(f"[Seedream 5.5] 参考图 x{len(encoded_refs)} ✓")

        pbar.update_absolute(25)

        url = f"{api_base_url}/api/v3/images/generations"
        headers = {
            "Authorization": f"Bearer {effective_key}",
            "Content-Type": "application/json",
        }
        print(f"[Seedream 5.5] 提交请求 -> {url} (model={effective_model}, size={size}, bg={background})")

        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=int(timeout_seconds), allow_redirects=False)
        except requests.RequestException as exc:
            raise RuntimeError(
                "Seedream 5.5 请求失败或超时（可能已计费，请先查看后台记录再决定是否重跑）："
                + _safe_error_text(exc, effective_key)
            ) from None

        if resp.status_code != 200:
            raise RuntimeError(f"Seedream 5.5 生图失败 (HTTP {resp.status_code}): {_safe_error_text(resp.text, effective_key)}")

        try:
            result = resp.json()
        except ValueError:
            raise RuntimeError("Seedream 5.5 返回的不是有效 JSON。") from None

        if isinstance(result, dict) and result.get("error"):
            raise RuntimeError("Seedream 5.5 API 错误：" + _safe_error_text(result["error"], effective_key))

        items = result.get("data") if isinstance(result, dict) else None
        if not isinstance(items, list) or not items or not isinstance(items[0], dict):
            raise RuntimeError("Seedream 5.5 未按预期返回图片数据：" + _safe_error_text(result, effective_key))

        item = items[0]
        if item.get("error"):
            raise RuntimeError("Seedream 5.5 生成失败：" + _safe_error_text(item["error"], effective_key))

        pbar.update_absolute(70)

        if item.get("b64_json"):
            encoded = item["b64_json"]
            if encoded.startswith("data:"):
                encoded = encoded.partition(",")[2]
            content = base64.b64decode(encoded)
        elif item.get("url"):
            img_url = item["url"]
            if img_url.startswith("/"):
                img_url = f"{api_base_url}{img_url}"
            dl = requests.get(img_url, timeout=(15, int(timeout_seconds)))
            if dl.status_code != 200:
                raise RuntimeError(f"Seedream 5.5 下载图片失败 ({dl.status_code}): {img_url}")
            content = dl.content
        else:
            raise RuntimeError("Seedream 5.5 返回项中既无 b64_json 也无 url。")

        rgb, exported, mask, pil_img = decode_rgba_image(content, background)

        ext = "png" if (output_format == "png" or pil_img.mode == "RGBA") else "jpg"
        filepath = os.path.join(self.output_dir, f"seedream55_{int(time.time())}.{ext}")
        pil_img.save(filepath, format="PNG" if ext == "png" else "JPEG")
        print(f"[Seedream 5.5] 图片已保存: {filepath} (mode={pil_img.mode})")

        clean_resp = dict(result)
        clean_resp["data"] = [
            {k: ("[b64_json]" if k == "b64_json" else v) for k, v in it.items()}
            if isinstance(it, dict)
            else it
            for it in items
        ]

        pbar.update_absolute(100)
        return (rgb, exported, mask, filepath, json.dumps(clean_resp, ensure_ascii=False, indent=2))
