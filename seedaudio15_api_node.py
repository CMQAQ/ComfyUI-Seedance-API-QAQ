"""Volcengine Ark Seed Audio 1.5 synchronous generation node."""

import base64
import io
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import folder_paths
import requests
from PIL import Image

from .seedance_api_node import (
    IO,
    Seedance2APINode,
    _check_interrupt,
    _resolve_api_connection,
    _video_input_to_bytes,
    _waveform_to_wav_bytes,
)

MODEL_ID = "doubao-seed-audio-1-5-261128"
MODES = ["text_to_audio", "reference_to_audio", "separate_audio", "dubbing_video"]
RATES = [44100, 8000, 16000, 24000, 32000, 48000]
FORMATS = {"wav": "wav", "mp3": "mp3", "ogg_opus": "ogg"}
LANGUAGES = "zh en ja ko de fr pt-BR th id vi ms fil it ru nl pl tr sv es-ES es-MX ar pt-PT fi da no cs hu el ro hi".split()
AUDIO_PORTS = tuple(f"audio_ref_{i}" for i in range(1, 7))


def _url(value, schemes, label):
    parsed = urlsplit(value)
    if parsed.scheme not in schemes or not parsed.netloc or parsed.username is not None or any(c.isspace() for c in value):
        raise ValueError(f"{label} 地址无效：请使用 {' / '.join(schemes)} 地址。")
    return value


def _media(kind, role, url):
    return {"type": kind, "role": role, kind: {"url": url}}


def _data_uri(mime, data):
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _local_audio(audio, separating):
    waveform, rate = audio["waveform"], audio["sample_rate"]
    if waveform.ndim != 3 or waveform.shape[0] != 1 or waveform.shape[1] < 1 or rate <= 0:
        raise ValueError("每个 AUDIO 输入必须是单段有效音频 [1, channels, samples]。")
    max_seconds, limit = (360, 90_000_000) if separating else (30, 15_000_000)
    if not 2 * rate <= waveform.shape[-1] <= max_seconds * rate:
        raise ValueError(f"该模式下本地音频时长必须为 2–{max_seconds} 秒。")
    if 44 + 2 * waveform.numel() > limit:
        raise ValueError(f"本地音频编码后超过 {limit // 1_000_000} MB，请改用公网 URL。")
    return _data_uri("audio/wav", _waveform_to_wav_bytes(waveform, rate))


def _local_image(image):
    if image.ndim != 4 or image.shape[0] != 1 or image.shape[-1] not in (1, 3, 4):
        raise ValueError("参考图必须是单张 ComfyUI IMAGE，不能传入批次。")
    _, h, w, _ = image.shape
    if not (300 <= w <= 6000 and 300 <= h <= 6000 and 0.4 <= w / h <= 2.5):
        raise ValueError("参考图宽、高各须为 300–6000 px，宽高比为 0.4–2.5。")
    pixels = (image[0].detach().cpu().float().clamp(0, 1) * 255).byte().numpy()
    picture = Image.fromarray(pixels.squeeze(-1) if pixels.shape[-1] == 1 else pixels)
    buf = io.BytesIO()
    picture.convert("RGB").save(buf, format="JPEG", quality=92)
    if buf.tell() > 10_000_000:
        raise ValueError("参考图编码后超过 10 MB，请改用公网 URL。")
    return _data_uri("image/jpeg", buf.getvalue())


def _glossaries(text):
    entries = []
    for line in text.splitlines():
        if not line.strip():
            continue
        source, sep, target = (part.strip() for part in line.partition("="))
        for word in (source, target) if sep else (source,):
            if not word or len(word) > 50 or len(word.split()) > 5:
                raise ValueError("术语需填写为‘原词=译词’或单独一行热词，每个词最多 50 字符、5 个单词。")
        entries.append({"source": source, **({"target": target} if sep else {})})
    if len(entries) > 20:
        raise ValueError("最多支持 20 条术语或热词。")
    return entries


def build_payload(mode, prompt, output_format, sample_rate, watermark=False, custom_model_id="",
                  audio_urls="", image_url="", video_url="", ref_image=None, source_audio=None,
                  speech_rate=0, loudness_rate=0, pitch_rate=0, return_video=True, subtitles="none",
                  target_language="en", subtitle_url="", glossary="", dialogue_enhancement="off", **audio_ports):
    if mode not in MODES or output_format not in FORMATS or sample_rate not in RATES:
        raise ValueError("任务模式、音频格式或采样率无效。")
    if output_format == "ogg_opus" and sample_rate != 48000:
        raise ValueError("ogg_opus 仅支持 48000 Hz，请调整 sample_rate。")
    prompt, image_url, video_url, subtitle_url = (s.strip() for s in (prompt, image_url, video_url, subtitle_url))
    urls = [line.strip() for line in audio_urls.splitlines() if line.strip()]
    refs = [audio_ports[p] for p in AUDIO_PORTS if audio_ports.get(p) is not None]
    has_image = bool(image_url) or ref_image is not None
    separating = mode == "separate_audio"
    dubbing = mode == "dubbing_video"
    content, include = [], []
    audio_config = {"sample_rate": sample_rate}
    payload = {"model": custom_model_id.strip() or MODEL_ID, "content": content,
               "output_format": output_format, "audio_config": audio_config, "watermark": watermark}

    if not dubbing:
        if not 1 <= len(prompt) <= 10000:
            raise ValueError("请填写 1–10000 字符的提示词。")
        content.append({"type": "text", "text": prompt})
    elif prompt:
        raise ValueError("视频翻配不接收提示词，请清空 prompt。")

    if mode == "text_to_audio" and (urls or refs or has_image or video_url or source_audio is not None):
        raise ValueError("文生音频只接收提示词；使用参考素材时请切换到 reference_to_audio。")
    if mode == "reference_to_audio":
        if source_audio is not None:
            raise ValueError("source_audio 仅用于分轨；参考音频请接 audio_ref_1–6。")
        if not (urls or refs or has_image or video_url):
            raise ValueError("参考生成至少需要一个参考素材。")
        if len(urls) + len(refs) > 6:
            raise ValueError("参考音频和音色 ID 合计最多 6 个。")
        if has_image and (urls or refs or video_url or (image_url and ref_image is not None)):
            raise ValueError("参考图片限 1 张，并且不能与音频或视频混用。")
        if has_image:
            url = _url(image_url, ("https", "http"), "参考图") if image_url else _local_image(ref_image)
            content.append(_media("image_url", "reference_image", url))
    if separating:
        if has_image or video_url or refs or len(urls) + int(source_audio is not None) != 1:
            raise ValueError("分轨必须且只能传一段待分轨音频：连接 source_audio 或填一行 audio_urls。")
        refs = [source_audio] if source_audio is not None else []
    if dubbing and (not video_url or has_image or urls or refs or source_audio is not None):
        raise ValueError("视频翻配只接收一段源视频，请填写 video_url 并清除其他素材。")

    if video_url:
        _url(video_url, ("https", "http", "tos"), "视频")
        content.append(_media("video_url", "dubbing_video" if dubbing else "reference_video", video_url))
        if return_video:
            include.append("video_url")
    role = "separate_audio" if separating else "reference_audio"
    for audio in refs:
        content.append(_media("audio_url", role, _local_audio(audio, separating)))
    for url in urls:
        schemes = ("https", "http") if separating else ("https", "http", "speaker", "file")
        content.append(_media("audio_url", role, _url(url, schemes, "音频 / 音色")))

    if separating or dubbing:
        if speech_rate or loudness_rate or pitch_rate:
            raise ValueError("分轨和视频翻配不支持语速、音量、音调调整，请将三项归零。")
    else:
        if not (-50 <= speech_rate <= 100 and -50 <= loudness_rate <= 100 and -12 <= pitch_rate <= 12):
            raise ValueError("语速与音量须在 -50–100，音调须在 -12–12。")
        if speech_rate and "video_url" in include:
            raise ValueError("输出成品视频时请将语速设为 0，以免音画不同步。")
        audio_config.update(loudness_rate=loudness_rate, pitch_rate=pitch_rate)
        if "video_url" not in include:
            audio_config["speech_rate"] = speech_rate

    if dubbing:
        if target_language not in LANGUAGES or dialogue_enhancement not in ("off", "low", "medium", "high"):
            raise ValueError("请选择受支持的翻配语言和人声增强档位。")
        config = {"target_language": target_language, "dialogue_enhancement": dialogue_enhancement}
        glossary_entries = _glossaries(glossary)
        if subtitle_url and glossary_entries:
            raise ValueError("外部字幕与术语表不能同时使用。")
        if subtitle_url:
            config["custom_subtitle"] = {"format": "srt", "url": _url(subtitle_url, ("https", "http", "tos"), "字幕")}
        elif glossary_entries:
            config["glossaries"] = glossary_entries
        payload["dubbing_config"] = config
    elif subtitle_url or glossary.strip():
        raise ValueError("外部字幕和术语表仅用于视频翻配。")
    if subtitles not in ("none", "srt", "jsonl", "both"):
        raise ValueError("字幕选项无效。")
    if not (separating or subtitle_url) and subtitles != "none":
        for fmt in ("srt", "jsonl") if subtitles == "both" else (subtitles,):
            include.append(f"subtitles.{fmt}")
            if dubbing:
                include.append(f"subtitles_source.{fmt}")
    if include:
        payload["include"] = include
    return payload


def _resolve_connection(api_key=""):
    """优先使用节点 api_key 与 proxy_config.json（避免环境变量 ARK_API_KEY 绕过团队网关审计），均未配置时再回退 ARK_API_KEY。"""
    base, key = _resolve_api_connection(api_key)
    if not key:
        env_key = os.environ.get("ARK_API_KEY", "").strip()
        if env_key:
            base, key = _resolve_api_connection(env_key)
    return base, key


def _extract_error_message(result):
    """兼容火山官方 {"error": {...}} 与团队网关 FastAPI {"detail": {"error": {...}}} 错误结构。"""
    err = result.get("error")
    if not err and "detail" in result:
        detail = result.get("detail")
        if isinstance(detail, dict):
            err = detail.get("error") or detail
        else:
            err = detail
    if isinstance(err, dict):
        code = str(err.get("code") or "").strip()
        msg = str(err.get("message") or err.get("detail") or "").strip()
        if code or msg:
            return f"{code} {msg}".strip()
        return json.dumps(err, ensure_ascii=False)
    return str(err or "").strip()


def _upload_local_video(ref_video, effective_key):
    """通过团队网关 /upload 将本地 IO.VIDEO 上传为公网 URL（复用当前节点 Key，免接 SeedanceAssetUpload）。"""
    file_bytes, filename = _video_input_to_bytes(ref_video)
    if not file_bytes:
        raise ValueError("无法从 ref_video 提取本地视频数据，请改用 video_url。")
    if len(file_bytes) > 200_000_000:
        raise ValueError("本地视频超过 200 MB，请压缩后重试或改用已授权的 tos:// 地址。")
    fname = filename or "video.mp4"
    ctype = "video/quicktime" if fname.lower().endswith(".mov") else "video/mp4"
    return Seedance2APINode._upload_via_proxy(file_bytes, fname, ctype, auth_token=effective_key)


def _request(payload, api_key, timeout):
    base, key = _resolve_connection(api_key)
    if not key:
        raise RuntimeError("请配置方舟 API Key（节点 api_key、proxy_config.json 或 ARK_API_KEY）。")
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(body) > 128_000_000:
        raise ValueError("请求体超过 128 MB，请改用公网素材地址。")
    _check_interrupt()
    try:
        response = requests.post(f"{base}/api/v3/contents/generations", data=body,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                                 timeout=(15, timeout), allow_redirects=False)
    except requests.RequestException as exc:
        raise RuntimeError("Seed Audio 请求连接失败或超时。未自动重试，请先在方舟核对请求和用量。") from exc
    try:
        result = response.json()
    except ValueError:
        raise RuntimeError(f"Seed Audio 返回了非 JSON 响应（HTTP {response.status_code}）；请检查网关是否支持音频接口。") from None
    if not isinstance(result, dict):
        raise RuntimeError("Seed Audio 返回了非预期的 JSON 结构。")
    if not 200 <= response.status_code < 300 or result.get("error"):
        message = _extract_error_message(result)
        message = re.sub(r"data:(?:audio|image)/[^;\s]+;base64,[A-Za-z0-9+/=]+", "[媒体数据]", message.replace(key, "[REDACTED]"))
        raise RuntimeError(f"Seed Audio API HTTP {response.status_code}：{message[:800]}")
    return result


def _download(url, path):
    _url(url, ("https", "http"), "产物")
    partial = path.with_suffix(path.suffix + ".part")
    try:
        _check_interrupt()
        with requests.get(url, timeout=(15, 120), stream=True) as response:
            response.raise_for_status()
            with partial.open("wb") as out:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    _check_interrupt()
                    out.write(chunk)
        if not partial.stat().st_size:
            raise RuntimeError(f"Seed Audio 返回空文件：{path.name}")
        partial.replace(path)
    except requests.RequestException:
        raise RuntimeError(f"Seed Audio 产物下载失败：{path.name}。产物链接可能已失效。") from None
    finally:
        partial.unlink(missing_ok=True)


def _srt_dialogue(path):
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    cues = []
    for block in re.split(r"\n[ \t]*\n", text.strip()):
        lines = block.splitlines()
        for i, line in enumerate(lines[:2]):
            if re.match(r"^\s*\d+:\d{2}:\d{2}[,.]\d{3}\s+-->\s+\d+:\d{2}:\d{2}[,.]\d{3}", line):
                cue = re.sub(r"</?(?:b|i|u|s|font)(?:\s+[^>]*|)>", "", "\n".join(lines[i + 1:]), flags=re.IGNORECASE).strip()
                if cue:
                    cues.append(cue)
                break
    return "\n".join(cues)


def _save_result(result, output_format):
    from comfy_extras.nodes_audio import load
    from comfy_api.latest import InputImpl

    content = result.get("content") or {}
    audios = content.get("audios") or []
    if not 1 <= len(audios) <= 6 or any(not item.get("url") for item in audios):
        raise RuntimeError("Seed Audio 响应未包含有效的 content.audios 下载地址。")
    output_format = result.get("output_format") or output_format
    ext = FORMATS[output_format]
    out = Path(folder_paths.get_output_directory()) / "SeedAudio" / uuid4().hex
    out.mkdir(parents=True)
    tracks = []
    for i, track in enumerate(audios, 1):
        kind = track.get("type")
        suffix = f"_{kind}" if kind in ("speaker", "sfx", "bgm", "composite") else ""
        path = out / f"audio_{i:02d}{suffix}.{ext}"
        _download(track["url"], path)
        waveform, sample_rate = load(str(path))
        tracks.append({"waveform": waveform.unsqueeze(0), "sample_rate": sample_rate})
    video_url = content.get("video_url") or ""
    video = None
    if video_url:
        ext = ".mov" if urlsplit(video_url).path.lower().endswith(".mov") else ".mp4"
        path = out / f"video{ext}"
        _download(video_url, path)
        video = InputImpl.VideoFromFile(str(path))
    dialogue = {}
    for key, filename in (("subtitles", "dialogue.txt"), ("subtitles_source", "dialogue_source.txt")):
        for item in content.get(key) or []:
            fmt = item.get("format")
            if fmt in ("srt", "jsonl") and item.get("url"):
                path = out / f"{key}.{fmt}"
                _download(item["url"], path)
                if fmt == "srt":
                    dialogue[key] = _srt_dialogue(path)
                    if dialogue[key]:
                        (out / filename).write_text(dialogue[key] + "\n", encoding="utf-8")
    return (tracks[0], tracks, video, video_url, str(out), json.dumps(result, ensure_ascii=False, indent=2),
            dialogue.get("subtitles", ""), dialogue.get("subtitles_source", ""))


class SeedAudio15APINode:
    CATEGORY = "Volcengine/SeedAudio"
    DESCRIPTION = "豆包 Seed Audio 1.5：文生音频、多模态参考、音频分轨和视频翻配。生成模式须在提示词中写明具体台词。"
    FUNCTION = "generate"
    RETURN_TYPES = ("AUDIO", "AUDIO", "VIDEO", "STRING", "STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("audio", "audio_tracks", "video", "video_url", "output_dir", "response_json", "dialogue_text", "source_dialogue_text")
    OUTPUT_IS_LIST = (False, True, False, False, False, False, False, False)

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "api_key": ("STRING", {"default": "", "tooltip": "填 sk-ark-... 自动走团队网关；留空读 proxy_config.json（或 ARK_API_KEY）；不要将密钥写进分享的工作流。"}),
                "mode": (MODES,),
                "prompt": ("STRING", {"multiline": True, "default": "", "tooltip": "文生/参考：写完整台词。分轨：描述各轨内容。翻配：留空。"}),
                "output_format": (list(FORMATS),),
                "sample_rate": (RATES,),
                "watermark": ("BOOLEAN", {"default": False}),
                "request_nonce": ("INT", {"default": 0, "min": 0, "max": 2147483647, "control_after_generate": True,
                                          "tooltip": "仅用于 ComfyUI 缓存，不是模型种子；保持 fixed 避免意外重新扣费。"}),
            },
            "optional": {
                "video_url": ("STRING", {"default": "", "tooltip": "参考或翻配视频：公网 HTTP(S) 或已授权的 tos://；本地视频可直接接 ref_video。"}),
                "ref_video": (IO.VIDEO, {"tooltip": "本地参考或翻配视频（自动经团队网关上传换公网 URL，免接 SeedanceAssetUpload；与 video_url 二选一）。"}),
                "audio_urls": ("STRING", {"default": "", "multiline": True, "tooltip": "每行一个公网音频 URL；参考模式也支持 speaker://、file://，按本地端口之后的顺序编号。"}),
                "image_url": ("STRING", {"default": ""}),
                "ref_image": ("IMAGE",),
                "source_audio": ("AUDIO", {"tooltip": "仅用于分轨。"}),
                **{port: ("AUDIO",) for port in AUDIO_PORTS},
                "speech_rate": ("INT", {"default": 0, "min": -50, "max": 100}),
                "loudness_rate": ("INT", {"default": 0, "min": -50, "max": 100}),
                "pitch_rate": ("INT", {"default": 0, "min": -12, "max": 12}),
                "return_video": ("BOOLEAN", {"default": True, "tooltip": "只在有视频输入时生效。"}),
                "subtitles": (["srt", "none", "jsonl", "both"], {"default": "srt", "tooltip": "选择 srt 或 both 时，随产物导出纯台词 TXT。"}),
                "target_language": (LANGUAGES, {"default": "en"}),
                "subtitle_url": ("STRING", {"default": "", "tooltip": "翻配专用：目标语言 UTF-8 SRT 的公网 URL 或 tos://；与术语表互斥。"}),
                "glossary": ("STRING", {"default": "", "multiline": True, "tooltip": "翻配专用：每行写 原词=译词；单独一行原词则为热词。"}),
                "dialogue_enhancement": (["off", "low", "medium", "high"],),
                "custom_model_id": ("STRING", {"default": "", "tooltip": f"默认 {MODEL_ID}；可填写 ep-…"}),
                "timeout_seconds": ("INT", {"default": 1200, "min": 30, "max": 3600}),
            },
        }

    def generate(self, api_key, mode, prompt, output_format, sample_rate, watermark, request_nonce,
                 timeout_seconds=1200, ref_video=None, **kwargs):
        if ref_video is not None:
            if mode not in ("reference_to_audio", "dubbing_video"):
                raise ValueError("仅 reference_to_audio 和 dubbing_video 模式支持视频输入。")
            if (kwargs.get("video_url") or "").strip():
                raise ValueError("请仅提供 ref_video 或 video_url 其中之一，不要同时填写。")
            if mode == "reference_to_audio" and ((kwargs.get("image_url") or "").strip() or kwargs.get("ref_image") is not None):
                raise ValueError("参考图片限 1 张，并且不能与音频或视频混用。")
            _, effective_key = _resolve_connection(api_key)
            kwargs["video_url"] = _upload_local_video(ref_video, effective_key)
        payload = build_payload(mode, prompt, output_format, sample_rate, watermark, **kwargs)
        result = _request(payload, api_key, timeout_seconds)
        return _save_result(result, output_format)
