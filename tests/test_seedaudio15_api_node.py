"""Offline tests: run from the ComfyUI root with python -m unittest discover -s custom_nodes/ComfyUI-Seedance-API-QAQ/tests."""

import importlib
import io
import json
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

import torch

plugin = importlib.import_module("custom_nodes.ComfyUI-Seedance-API-QAQ")
api = importlib.import_module(f"{plugin.__name__}.seedaudio15_api_node")


def make_payload(mode="text_to_audio", prompt='她说：“你好。”', **kwargs):
    return api.build_payload(mode, prompt, kwargs.pop("output_format", "wav"),
                             kwargs.pop("sample_rate", 44100), **kwargs)


class SeedAudioTests(unittest.TestCase):
    def test_registration_and_schema(self):
        self.assertEqual(set(plugin.NODE_CLASS_MAPPINGS), set(plugin.NODE_DISPLAY_NAME_MAPPINGS))
        self.assertEqual(set(plugin.NODE_CLASS_MAPPINGS), {
            "SeedAudio15APINode", "Seedance2APINode", "Seedance25APINode", "SeedanceAssetUpload",
            "SeedreamAPINode", "Seedream55APINode",
        })
        self.assertEqual(plugin.NODE_CLASS_MAPPINGS["SeedAudio15APINode"].INPUT_TYPES()["required"]["mode"][0], api.MODES)

    def test_reference_order_and_image(self):
        audio = {"waveform": torch.zeros(1, 1, 16000), "sample_rate": 8000}
        payload = make_payload("reference_to_audio", audio_ref_3=audio,
                               audio_urls="speaker://voice\nfile://file-v-test", video_url="tos://bucket/video.mov")
        self.assertEqual([item.get("role") for item in payload["content"]],
                         [None, "reference_video", "reference_audio", "reference_audio", "reference_audio"])
        self.assertTrue(payload["content"][2]["audio_url"]["url"].startswith("data:audio/wav;base64,"))
        self.assertNotIn("speech_rate", payload["audio_config"])
        image = make_payload("reference_to_audio", ref_image=torch.zeros(1, 300, 300, 3))
        self.assertTrue(image["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    def test_separation_and_dubbing(self):
        separate = make_payload("separate_audio", audio_urls="https://example.org/file.wav", subtitles="both")
        self.assertEqual(separate["content"][1]["role"], "separate_audio")
        self.assertNotIn("include", separate)
        self.assertEqual(separate["audio_config"], {"sample_rate": 44100})
        options = {"video_url": "https://example.org/video.mp4", "target_language": "fr", "subtitles": "both"}
        dub = make_payload("dubbing_video", "", glossary="品牌名=Ark\n人名", **options)
        self.assertEqual(dub["content"][0]["role"], "dubbing_video")
        self.assertEqual(set(dub["include"]), {"video_url", "subtitles.srt", "subtitles.jsonl", "subtitles_source.srt", "subtitles_source.jsonl"})
        self.assertEqual(dub["dubbing_config"]["glossaries"], [{"source": "品牌名", "target": "Ark"}, {"source": "人名"}])
        custom = make_payload("dubbing_video", "", subtitle_url="tos://bucket/target.srt", **options)
        self.assertEqual(custom["include"], ["video_url"])
        self.assertEqual(custom["dubbing_config"]["custom_subtitle"]["format"], "srt")

    def test_invalid_requests(self):
        cases = [
            {"prompt": ""}, {"prompt": "字" * 10001}, {"output_format": "ogg_opus"},
            {"mode": "reference_to_audio"},
            {"mode": "reference_to_audio", "audio_urls": "https://example.org/a.wav\n" * 7},
            {"mode": "reference_to_audio", "image_url": "https://example.org/a.jpg", "video_url": "https://example.org/a.mp4"},
            {"mode": "reference_to_audio", "video_url": "C:/a.mp4"},
            {"mode": "reference_to_audio", "audio_ref_1": {"waveform": torch.zeros(1, 1, 7999), "sample_rate": 8000}},
            {"mode": "separate_audio", "audio_urls": "speaker://voice"},
            {"mode": "separate_audio", "audio_urls": "https://example.org/a.wav", "speech_rate": 1},
            {"mode": "dubbing_video", "prompt": "", "video_url": "https://example.org/a.mp4", "subtitle_url": "tos://bucket/s.srt", "glossary": "x=y"},
        ]
        for case in cases:
            with self.subTest(case=list(case)), self.assertRaises(ValueError):
                make_payload(**case)

    def test_mock_round_trip(self):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wav:
            wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\x00\x00" * 800)
        mock = MagicMock(status_code=200)
        mock.json.return_value = {"id": "cg-example", "content": {
            "audios": [{"url": "https://example.org/a.wav", "type": "speaker"},
                       {"url": "https://example.org/b.wav", "type": "composite"}],
            "subtitles": [{"url": "https://example.org/a.srt", "format": "srt"}],
            "subtitles_source": [{"url": "https://example.org/source.srt", "format": "srt"}],
            "video_url": "https://example.org/a.mov?signature=test",
        }}
        def download(url, **kwargs):
            result = MagicMock()
            response = result.__enter__.return_value
            if url.endswith(".srt"):
                line = "你好。" if url.endswith("source.srt") else "<i>Hello.</i>\r\nCan you hear me?"
                data = f"1\r\n00:00:00,000 --> 00:00:01,000\r\n{line}\r\n\r\n".encode("utf-8-sig")
            else:
                data = buf.getvalue() if url.endswith(".wav") else b"fixture"
            response.iter_content.return_value = [data]
            return result

        with tempfile.TemporaryDirectory() as tmp, patch.object(api.folder_paths, "get_output_directory", return_value=tmp), \
                patch.object(api, "_resolve_api_connection", return_value=("https://example.org", "mock-key")), \
                patch.object(api.requests, "post", return_value=mock) as post, patch.object(api.requests, "get", side_effect=download) as get:
            audio, tracks, video, video_url, out, response, dialogue, source_dialogue = api.SeedAudio15APINode().generate(
                "mock-key", "dubbing_video", "", "wav", 8000, False, 0,
                video_url="https://example.org/input.mov", subtitles="srt")
            self.assertEqual(post.call_args.args[0], "https://example.org/api/v3/contents/generations")
            self.assertEqual(json.loads(post.call_args.kwargs["data"])["include"], ["video_url", "subtitles.srt", "subtitles_source.srt"])
            self.assertFalse(post.call_args.kwargs["allow_redirects"])
            self.assertTrue(all("headers" not in call.kwargs for call in get.call_args_list))
            self.assertEqual(audio["waveform"].shape, (1, 1, 800))
            self.assertEqual(len(tracks), 2)
            self.assertEqual(Path(video.get_stream_source()).name, "video.mov")
            self.assertIn("signature=", video_url)
            self.assertEqual(json.loads(response)["id"], "cg-example")
            self.assertEqual((dialogue, source_dialogue), ("Hello.\nCan you hear me?", "你好。"))
            self.assertEqual((Path(out) / "dialogue.txt").read_text(encoding="utf-8"), dialogue + "\n")
            self.assertEqual((Path(out) / "dialogue_source.txt").read_text(encoding="utf-8"), source_dialogue + "\n")
            self.assertEqual({p.name for p in Path(out).iterdir()}, {
                "audio_01_speaker.wav", "audio_02_composite.wav", "video.mov", "subtitles.srt",
                "subtitles_source.srt", "dialogue.txt", "dialogue_source.txt",
            })
            no_subtitles = {"content": {"audios": [{"url": "https://example.org/a.wav"}]}}
            missing = api._save_result(no_subtitles, "wav")
            self.assertEqual(missing[-2:], ("", ""))
            self.assertFalse((Path(missing[4]) / "dialogue.txt").exists())

    def test_http_error_redaction(self):
        mock = MagicMock(status_code=401)
        mock.json.return_value = {"error": {"code": "Unauthorized", "message": "secret data:audio/wav;base64,AAAA"}}
        with patch.dict(os.environ, {"ARK_API_KEY": "secret"}), \
                patch.object(api, "_resolve_api_connection", return_value=("https://example.org", "secret")), \
                patch.object(api.requests, "post", return_value=mock):
            with self.assertRaisesRegex(RuntimeError, r"401.*\[REDACTED\].*\[媒体数据\]"):
                api._request(make_payload(), "", 1200)

    def test_gateway_detail_error_parsing(self):
        mock = MagicMock(status_code=429)
        mock.json.return_value = {
            "detail": {"error": {"code": "ACCESS_OR_BUDGET_DENIED", "message": "成员 [张三] 已达本日预算上限"}}
        }
        with patch.object(api, "_resolve_api_connection", return_value=("http://172.24.21.238:9528", "sk-ark-demo")), \
                patch.object(api.requests, "post", return_value=mock):
            with self.assertRaisesRegex(RuntimeError, r"429.*ACCESS_OR_BUDGET_DENIED.*本日预算上限"):
                api._request(make_payload(), "sk-ark-demo", 1200)

    def test_proxy_config_precedes_env_ark_key(self):
        def fake_resolve(node_key=""):
            if node_key:
                return ("https://ark.cn-beijing.volces.com", node_key)
            return ("http://172.24.21.238:9528", "sk-ark-team-key")

        with patch.dict(os.environ, {"ARK_API_KEY": "ark-personal-env-key"}), \
                patch.object(api, "_resolve_api_connection", side_effect=fake_resolve):
            base, key = api._resolve_connection("")
            self.assertEqual((base, key), ("http://172.24.21.238:9528", "sk-ark-team-key"))

    def test_ref_video_auto_upload_and_asset_upload_api_key(self):
        seedance_mod = importlib.import_module(f"{plugin.__name__}.seedance_api_node")
        # 1. SeedAudio15APINode ref_video auto-uploads using node's resolved api_key
        with patch.object(api, "_resolve_api_connection", return_value=("http://172.24.21.238:9528", "sk-ark-member")), \
                patch.object(api, "_upload_local_video", return_value="https://tos.example.org/demo.mp4") as upload_fn, \
                patch.object(api, "_request", return_value={"id": "cg-1"}) as req_fn, \
                patch.object(api, "_save_result", return_value=("a", [], None, "", "", "{}", "", "")):
            api.SeedAudio15APINode().generate(
                "sk-ark-member", "dubbing_video", "", "wav", 44100, False, 0,
                ref_video=object(),
            )
            upload_fn.assert_called_once()
            self.assertEqual(upload_fn.call_args.args[1], "sk-ark-member")
            sent_payload = req_fn.call_args.args[0]
            self.assertEqual(sent_payload["content"][0]["video_url"]["url"], "https://tos.example.org/demo.mp4")

        # 2. SeedanceAssetUpload works with ZERO proxy_config.json using built-in default gateway + node api_key
        fake_resp = MagicMock(status_code=200)
        fake_resp.json.return_value = {"url": "https://tos.example.org/uploaded.mp4"}
        with patch.object(seedance_mod, "_load_proxy_config", return_value=None), \
                patch.object(seedance_mod, "_video_input_to_bytes", return_value=(b"mp4bytes", "clip.mp4")), \
                patch.object(seedance_mod.requests, "post", return_value=fake_resp) as post_fn:
            self.assertEqual(
                seedance_mod._resolve_api_connection("sk-ark-member"),
                (seedance_mod.DEFAULT_GATEWAY_URL, "sk-ark-member"),
            )
            self.assertEqual(
                seedance_mod._resolve_api_connection("ark-native-key"),
                (seedance_mod.DEFAULT_ARK_BASE_URL, "ark-native-key"),
            )
            out_url, status = seedance_mod.SeedanceAssetUpload().upload_asset(
                video=object(), api_key="sk-ark-member"
            )
            self.assertEqual((out_url, status), ("https://tos.example.org/uploaded.mp4", "uploaded"))
            self.assertEqual(post_fn.call_args.args[0], f"{seedance_mod.DEFAULT_GATEWAY_URL}/upload")
            self.assertEqual(post_fn.call_args.kwargs["headers"]["Authorization"], "Bearer sk-ark-member")
            self.assertEqual(post_fn.call_args.kwargs["headers"]["X-Proxy-Token"], "sk-ark-member")


if __name__ == "__main__":
    unittest.main()
