"""Adapter -> Provider -> Model contracts with zero network calls and zero third-party pip dependencies."""
import io
import json
import os
import subprocess as sp
import sys
import tempfile
import urllib.error
from pathlib import Path
from unittest.mock import patch

V = Path(os.getenv("TEST_VIRAL_DIR", Path(__file__).resolve().parents[1] / "plugins/viral-video/skills/viral-video"))
sys.path.insert(0, str(V))

from viral_video import adapters
from viral_video.adapters import review
from viral_video.adapters.models.catalog import BUILTIN_MODELS
from viral_video.adapters.providers import bailian, http, minimax, openai as openai_prov, volc_ark

with tempfile.TemporaryDirectory() as d, patch("urllib.request.urlopen", side_effect=AssertionError("network disabled")):
    root = Path(d)
    for module, prefix, run in (
        (bailian, "bl", bailian._run_bl),
        (minimax, "mmx", minimax._run_mmx),
        (volc_ark, "arkcli", volc_ark._run_arkcli),
    ):
        for operation, expected in (("submit", 1), ("poll", 3), ("download", 3)):
            with patch.object(module, f"find_{prefix}_binary", return_value="/mock/cli"), patch.object(
                module, "_is_transient", return_value=True
            ), patch.object(module.telemetry, "log_model_call"), patch("time.sleep"), patch(
                "subprocess.run", return_value=sp.CompletedProcess([], 1, "", "timeout")
            ) as invoke:
                try:
                    run(["video", "generate", "--prompt", "task", "download"], stage="video", kind=f"{prefix}_video_{operation}")
                except RuntimeError:
                    assert invoke.call_count == expected, (prefix, operation, invoke.call_count)
                else:
                    raise AssertionError("Expected transport failure")

    # HTTP idempotent download/poll retry contracts
    class _FakeResp:
        def __init__(self, status: int, body: bytes):
            self.status = status
            self._buf = io.BytesIO(body)
        def read(self, n: int = -1) -> bytes:
            return self._buf.read(n)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    dl_out = root / "dl.mp4"
    dl_calls = {"n": 0}
    def _flaky_dl(*a, **kw):
        dl_calls["n"] += 1
        if dl_calls["n"] < 3:
            raise urllib.error.URLError("transient reset")
        return _FakeResp(200, b"video-bytes")
    with patch("urllib.request.urlopen", side_effect=_flaky_dl), patch("time.sleep"):
        http.download_file("https://example.invalid/v.mp4", dl_out)
    assert dl_calls["n"] == 3 and dl_out.read_bytes() == b"video-bytes"
    assert not list(root.glob("*.downloading"))

    poll_calls = {"n": 0}
    def _flaky_poll(*a, **kw):
        poll_calls["n"] += 1
        if poll_calls["n"] < 2:
            raise urllib.error.HTTPError("https://example.invalid", 503, "unavailable", {}, io.BytesIO(b"busy"))
        return _FakeResp(200, b'{"ok":true}')
    with patch("urllib.request.urlopen", side_effect=_flaky_poll), patch("time.sleep"):
        st_code, payload = http.request_json("GET", "https://example.invalid/poll", max_attempts=3)
    assert st_code == 200 and payload == {"ok": True} and poll_calls["n"] == 2

    # External review preparation guards & model freezing
    cfg_iso = {"VIRAL_CONFIG_DIR": str(root / "cfg")}
    for bad_env, key in ((cfg_iso, "agent"), ({**cfg_iso, "VIRAL_REVIEW_MODEL": ""}, "omni")):
        with patch.dict(os.environ, bad_env, clear=False):
            try:
                adapters.prepare_review(key)
            except ValueError:
                pass
            else:
                raise AssertionError(f"Expected prepare_review({key!r}) to fail")
    with patch.dict(
        os.environ,
        {**cfg_iso, "VIRAL_REVIEW_MODEL": "omni", "VIRAL_REVIEW_OMNI_MODEL": "qwen3.5-omni-flash"},
        clear=False,
    ):
        rev_meta = adapters.prepare_review("omni")
        assert rev_meta["review_model_id"] == "qwen3.5-omni-flash" and rev_meta["review_adapter_revision"]

    clip = root / "fixture.mp4"
    clip.touch()
    for fault in (RuntimeError("invalid model"), sp.TimeoutExpired("review", 1)):
        with patch.object(review, "get_provider") as provider, patch.object(
            review, "_omni_model_override", return_value="chosen"
        ), patch.object(review, "review_enabled", return_value=True):
            invoke = provider.return_value.invoke_service
            invoke.side_effect = fault
            result = review.score_clip(
                BUILTIN_MODELS["omni"], ep_dir=root, shot_id="S01-001", version=1,
                video_path=clip, characters=[], prompt="fixture", duration=3,
            )
            assert result["verdict"] == "ERROR"
            invoke.assert_called_once()
            assert invoke.call_args.args[2]["model"] == "chosen"
    log_dir = root / "logs"
    os.environ.update(
        VIRAL_EP=str(root / "episode-001"),
        VIRAL_PROVIDERS_FILE=str(root / "config"),
        VIRAL_LOG_DIR=str(log_dir),
        VIRAL_PROJECT="test",
        VIRAL_EPISODE="001",
    )
    inp = root / "shot.png"
    inp.write_bytes(b"fixture")
    out = root / "out.mp4"
    params = dict(
        kind="r2v",
        prompt="fixture",
        media=[inp],
        voice=None,
        duration=4,
        out_path=out,
        extra=dict(resolution="720P", ratio="9:16"),
    )

    def fake_download(url, path, **kwargs):
        Path(path).write_bytes(b"fixture")

    # 1. BailianProvider (dashscope_http transport -> wan27)
    wan_prov = bailian.BailianProvider()
    wan_prof = BUILTIN_MODELS["wan27"]
    with (
        patch.object(bailian, "_upload_oss", return_value="https://oss.invalid/ref.png"),
        patch.object(
            http,
            "request_json",
            side_effect=[
                (200, {"output": {"task_id": "wan-task-1"}}),
                (200, {"output": {"task_status": "SUCCEEDED", "video_url": "https://oss.invalid/out.mp4"}}),
            ],
        ) as req_mock,
        patch.object(http, "download_file", side_effect=fake_download),
        patch.dict(os.environ, {"DASHSCOPE_API_KEY": "secret-test-key"}),
    ):
        res_wan = wan_prov.render_video(wan_prof, **params)
        assert res_wan["task_id"] == "wan-task-1" and out.exists()
        sent_body = req_mock.call_args_list[0].kwargs["body"]
        assert sent_body["parameters"]["duration"] == 4 and sent_body["parameters"]["ratio"] == "9:16"
        out.unlink()

    # 2. VolcArkProvider (ark_http transport -> seedance2)
    ark_prov = volc_ark.VolcArkProvider()
    ark_prof = BUILTIN_MODELS["seedance2"]
    with (
        patch.object(
            http,
            "request_json",
            side_effect=[
                (200, {"id": "ark-task-1"}),
                (200, {"status": "succeeded", "content": {"video_url": "https://ark.invalid/out.mp4"}}),
            ],
        ) as ark_req,
        patch.object(http, "download_file", side_effect=fake_download),
        patch.dict(os.environ, {"ARK_API_KEY": "secret-ark-key"}),
    ):
        res_ark = ark_prov.render_video(ark_prof, **params)
        assert res_ark["task_id"] == "ark-task-1" and out.exists()
        ark_body = ark_req.call_args_list[0].kwargs["body"]
        assert ark_body["duration"] == 4 and ark_body["ratio"] == "9:16"
        out.unlink()

    # 2b. VolcArkProvider (ark_cli transport -> arkcli_video, arkcli_image, arkcli_speech, arkcli_chat)
    def mock_arkcli_subproc(cmd, **kwargs):
        env_passed = kwargs.get("env") or {}
        assert env_passed.get("ARKCLI_NO_UPDATE_NOTIFIER") == "1"
        assert env_passed.get("ARKCLI_CALLER_TYPE") == "ai_agent"
        if "+gen" in cmd and "video" in cmd:
            assert "--save-to=" in cmd and "--no-open" in cmd
            assert any(str(a).startswith("reference_image:@") for a in cmd)
            return sp.CompletedProcess(cmd, 0, json.dumps({"task_id": "arkcli-vid-1", "status": "queued"}), "")
        if "gen" in cmd and "get" in cmd:
            return sp.CompletedProcess(
                cmd,
                0,
                json.dumps({"id": "arkcli-vid-1", "status": {"phase": "succeeded"}, "output_url": "https://ark.invalid/cli.mp4"}),
                "",
            )
        if "+gen" in cmd and "image" in cmd:
            assert "--size" in cmd and cmd[cmd.index("--size") + 1] == "1440x2560"
            assert "--watermark=false" in cmd
            save_dir = Path(cmd[cmd.index("--save-to") + 1])
            gen_img = save_dir / "ark-gen.png"
            gen_img.write_bytes(b"png-bytes")
            return sp.CompletedProcess(cmd, 0, json.dumps({"status": "succeeded", "local_path": str(gen_img)}), "")
        if "+gen" in cmd and "audio" in cmd:
            assert "--speech-rate=20" in cmd
            save_dir = Path(cmd[cmd.index("--save-to") + 1])
            gen_mp3 = save_dir / "voice-1.mp3"
            gen_mp3.write_bytes(b"mp3-bytes")
            return sp.CompletedProcess(cmd, 0, json.dumps({"local_path": str(gen_mp3)}), "")
        if "+chat" in cmd:
            return sp.CompletedProcess(cmd, 0, json.dumps({"content": "arkcli chat answer"}), "")
        raise AssertionError(f"Unexpected arkcli call: {cmd}")

    ark_img_dir = root / "ark_imgs"
    ark_img_dir.mkdir()
    ark_mp3 = root / "ark_voice.mp3"
    with (
        patch.object(volc_ark, "find_arkcli_binary", return_value="/usr/local/bin/arkcli"),
        patch.object(volc_ark.subprocess, "run", side_effect=mock_arkcli_subproc),
        patch.object(http, "download_file", side_effect=fake_download),
    ):
        res_ark_cli = ark_prov.render_video(
            BUILTIN_MODELS["arkcli_video"],
            **dict(params, extra=dict(resolution="720P", ratio="9:16", api_key="secret-arkcli-flag-key")),
        )
        assert res_ark_cli["task_id"] == "arkcli-vid-1" and out.exists()
        out.unlink()

        ark_prov.invoke_service(
            BUILTIN_MODELS["arkcli_image"],
            "image",
            {"directory": str(ark_img_dir), "name": "panel01", "prompt": "city", "size": "9:16"},
        )
        assert (ark_img_dir / "panel01.png").is_file()

        ark_prov.invoke_service(
            BUILTIN_MODELS["arkcli_speech"],
            "speech",
            {"text": "你好", "voice": "zh_female_vv_uranus_bigtts", "rate": 1.2, "output": str(ark_mp3)},
        )
        assert ark_mp3.is_file()

        chat_res = ark_prov.invoke_service(BUILTIN_MODELS["arkcli_chat"], "text", {"prompt": "check continuity"})
        assert chat_res["text"] == "arkcli chat answer"

    # 3. BailianProvider (bl_cli transport -> happywan, wan30, image edit with --watermark false, asr)
    def mock_bl_subproc(cmd, **kwargs):
        if "download" in cmd:
            fake_download("mock", Path(cmd[cmd.index("--out") + 1]))
        if "ref" in cmd:
            assert "--async" in cmd and "--image" in cmd and "9:16" in cmd
        if "image" in cmd and "edit" in cmd:
            assert "--watermark" in cmd and cmd[cmd.index("--watermark") + 1] == "false"
            assert "--image" in cmd and cmd[cmd.index("--model") + 1] == "qwen-image-3.5"
            out_d = Path(cmd[cmd.index("--out-dir") + 1])
            pref = cmd[cmd.index("--out-prefix") + 1]
            (out_d / f"{pref}.png").write_bytes(b"bl-edit-png")
            return sp.CompletedProcess(cmd, 0, "ok", "")
        if "speech" in cmd and "synthesize" in cmd:
            assert cmd[cmd.index("--model") + 1] == "qwen-audio-4-tts"
            assert cmd[cmd.index("--voice") + 1] == "longanlingxin_v4"
            assert "--instruction" in cmd and cmd[cmd.index("--instruction") + 1] == "温和自然"
            out_wav = Path(cmd[cmd.index("--out") + 1])
            out_wav.write_bytes(b"RIFF-audio4")
            return sp.CompletedProcess(cmd, 0, json.dumps({"saved": str(out_wav)}), "")
        if "speech" in cmd and "recognize" in cmd:
            assert cmd[cmd.index("--model") + 1] == "qwen-audio-3.1-asr-flash"
            return sp.CompletedProcess(cmd, 0, json.dumps({"text": "百炼转写文本"}), "")
        if "model" in cmd and "list" in cmd:
            return sp.CompletedProcess(
                cmd,
                0,
                json.dumps({"items": [{"model": "happywan", "name": "HappyWan", "capabilities": ["VG"]}]}),
                "",
            )
        return sp.CompletedProcess(cmd, 0, json.dumps({"task_id": "bl-task-1", "status": "SUCCEEDED"}), "")

    bl_img_dir = root / "bl_imgs"
    bl_img_dir.mkdir()
    with (
        patch.object(bailian, "find_bl_binary", return_value="/usr/bin/bl"),
        patch.object(bailian.base, "has_cli_binary", return_value=True),
        patch.object(bailian.subprocess, "run", side_effect=mock_bl_subproc) as bl_calls,
    ):
        res_bl = wan_prov.render_video(BUILTIN_MODELS["happywan"], **params)
        assert bl_calls.call_count == 3 and res_bl["task_id"] == "bl-task-1" and out.exists()
        out.unlink()

        wan_prov.invoke_service(
            BUILTIN_MODELS["bailian_image"],
            "edit",
            {"directory": str(bl_img_dir), "name": "bledit", "prompt": "clean bg", "images": [str(inp)]},
        )
        assert (bl_img_dir / "bledit.png").is_file()

        bl_tts_wav = root / "bl_tts4.mp3"
        wan_prov.invoke_service(
            BUILTIN_MODELS["bailian_tts"],
            "speech",
            {
                "text": "你好，欢迎体验新一代语音合成",
                "voice": adapters.narration_defaults("bailian_tts")["voice"],
                "instruction": "温和自然",
                "output": str(bl_tts_wav),
            },
        )
        assert bl_tts_wav.is_file()

        asr_res = wan_prov.invoke_service(BUILTIN_MODELS["bailian_asr"], "asr", {"input": str(inp)})
        assert asr_res["text"] == "百炼转写文本"

        live_bl = adapters.discover_models(provider="bailian", modality="video", live=True, limit=2)
        assert live_bl["live_cli_catalog"]["bailian"]["modalities"]["video"][0]["model"] == "happywan"

    # 3b. MinimaxProvider (mmx_cli transport -> MiniMax-H3 V2, Hailuo V1, image/edit, speech, asr, text, search)
    mmx_prov = minimax.MinimaxProvider()

    def mock_mmx_subproc(cmd, **kwargs):
        assert "--output" in cmd and "--non-interactive" in cmd
        if "video" in cmd and "generate" in cmd:
            model = cmd[cmd.index("--model") + 1]
            assert "--async" in cmd
            if model == "MiniMax-H3":
                assert "--resolution" in cmd and cmd[cmd.index("--resolution") + 1] == "768P"
                assert "--reference-image" in cmd
                return sp.CompletedProcess(cmd, 0, json.dumps({"taskId": "mmx-h3-1"}), "")
            assert "--resolution" not in cmd and "--image" in cmd
            return sp.CompletedProcess(cmd, 0, json.dumps({"taskId": "mmx-v1-1"}), "")
        if "video" in cmd and "task" in cmd and "get" in cmd:
            tid = cmd[cmd.index("--task-id") + 1]
            if tid == "mmx-h3-1":
                assert "--model" in cmd and cmd[cmd.index("--model") + 1] == "MiniMax-H3"
                return sp.CompletedProcess(
                    cmd,
                    0,
                    json.dumps({"task_id": tid, "status": "succeeded", "url": "https://mmx.invalid/h3.mp4"}),
                    "",
                )
            return sp.CompletedProcess(cmd, 0, json.dumps({"task_id": tid, "status": "Success", "file_id": "file-99"}), "")
        if "video" in cmd and "download" in cmd:
            out_target = Path(cmd[cmd.index("--out") + 1])
            out_target.write_bytes(b"v1-mp4")
            return sp.CompletedProcess(cmd, 0, "", "")
        if "image" in cmd and "generate" in cmd:
            assert "--aspect-ratio" in cmd and cmd[cmd.index("--aspect-ratio") + 1] == "9:16"
            out_d = Path(cmd[cmd.index("--out-dir") + 1])
            pref = cmd[cmd.index("--out-prefix") + 1]
            (out_d / f"{pref}-1.jpg").write_bytes(b"jpg-bytes")
            return sp.CompletedProcess(cmd, 0, json.dumps({"saved": [str(out_d / f"{pref}-1.jpg")]}), "")
        if "speech" in cmd and "synthesize" in cmd:
            out_a = Path(cmd[cmd.index("--out") + 1])
            out_a.write_bytes(b"wav-bytes")
            return sp.CompletedProcess(cmd, 0, json.dumps({"saved": str(out_a)}), "")
        if "speech" in cmd and "transcribe" in cmd:
            return sp.CompletedProcess(cmd, 0, json.dumps({"text": "transcribed line"}), "")
        if "text" in cmd and "chat" in cmd:
            return sp.CompletedProcess(cmd, 0, json.dumps({"content": "mmx chat reply"}), "")
        if "search" in cmd and "query" in cmd:
            return sp.CompletedProcess(cmd, 0, json.dumps({"results": [{"title": "MiniMax"}]}), "")
        raise AssertionError(f"Unexpected mmx call: {cmd}")

    mmx_img_dir = root / "mmx_imgs"
    mmx_img_dir.mkdir()
    mmx_wav = root / "mmx_voice.wav"
    with (
        patch.object(minimax, "find_mmx_binary", return_value="/usr/local/bin/mmx"),
        patch.object(minimax.subprocess, "run", side_effect=mock_mmx_subproc),
        patch.object(http, "download_file", side_effect=fake_download),
    ):
        res_h3 = mmx_prov.render_video(
            BUILTIN_MODELS["mmx_video"],
            **dict(params, extra=dict(resolution="720P", ratio="9:16", api_key="secret-mmx-flag-key")),
        )
        assert res_h3["task_id"] == "mmx-h3-1" and out.exists()
        out.unlink()

        res_hailuo = mmx_prov.render_video(
            BUILTIN_MODELS["mmx_hailuo"],
            kind="i2v",
            prompt="walk forward",
            media=[inp],
            voice=None,
            duration=5,
            out_path=out,
            extra={},
        )
        assert res_hailuo["task_id"] == "mmx-v1-1" and out.exists()

        mmx_prov.invoke_service(
            BUILTIN_MODELS["mmx_image"],
            "edit",
            {"directory": str(mmx_img_dir), "name": "edit01", "prompt": "sunset", "size": "9:16", "images": [str(inp)]},
        )
        assert (mmx_img_dir / "edit01-1.jpg").is_file()

        mmx_prov.invoke_service(
            BUILTIN_MODELS["mmx_speech"],
            "speech",
            {"text": "Hello", "voice": "default", "rate": 1.1, "output": str(mmx_wav)},
        )
        assert mmx_wav.is_file()

        assert mmx_prov.invoke_service(BUILTIN_MODELS["mmx_asr"], "asr", {"input": str(mmx_wav)})["text"] == "transcribed line"
        assert mmx_prov.invoke_service(BUILTIN_MODELS["mmx_text"], "text", {"prompt": "hi"})["text"] == "mmx chat reply"
        assert mmx_prov.invoke_service(BUILTIN_MODELS["mmx_search"], "search", {"query": "minimax"})["results"][0]["title"] == "MiniMax"

    # 4. OpenAIProvider (openai_cli transport -> image ratio normalization, responses creative/script text & live discovery)
    img_dir = root / "imgs"
    img_dir.mkdir()
    with (
        patch.object(openai_prov, "find_openai_binary", return_value="/usr/bin/openai"),
        patch.object(openai_prov.base, "has_cli_binary", return_value=True),
        patch.object(openai_prov.subprocess, "run", return_value=sp.CompletedProcess(["openai"], 0, "ok", "")) as oai_run,
    ):
        openai_prov.OpenAIProvider().invoke_service(
            BUILTIN_MODELS["openai"],
            "image",
            {"directory": str(img_dir), "name": "S01-001", "prompt": "neon city", "size": "9:16"},
        )
        called_cmd = oai_run.call_args.args[0]
        assert "--size" in called_cmd and called_cmd[called_cmd.index("--size") + 1] == "1024x1536"

    def mock_openai_text(cmd, **kwargs):
        if "responses" in cmd and "create" in cmd:
            assert "--store=false" in cmd and "--format" in cmd and "json" in cmd
            model_used = cmd[cmd.index("--model") + 1]
            return sp.CompletedProcess(
                cmd,
                0,
                json.dumps(
                    {
                        "id": "resp_test_1",
                        "model": model_used,
                        "output_text": f"plot from {model_used}",
                        "usage": {
                            "input_tokens": 1200,
                            "input_tokens_details": {"cached_tokens": 200},
                            "output_tokens": 350,
                            "output_tokens_details": {"reasoning_tokens": 50},
                            "total_tokens": 1550,
                        },
                    }
                ),
                "",
            )
        if "models" in cmd and "list" in cmd:
            return sp.CompletedProcess(
                cmd,
                0,
                json.dumps(
                    [
                        {"id": "gpt-live-1.2", "created": 1797375733, "shutdown_date": None},
                        {"id": "gpt-6.3-astra", "created": 1796595975, "shutdown_date": None},
                        {"id": "gpt-6.3-astra-healthcare", "created": 1796440342, "shutdown_date": None},
                        {"id": "gpt-6.2-sol", "created": 1793642820, "shutdown_date": None},
                        {"id": "gpt-image-2.6-sunburst", "created": 1793222670, "shutdown_date": None},
                        {"id": "gpt-4o", "created": 1715367049, "shutdown_date": "2027-01-14"},
                    ]
                ),
                "",
            )
        raise AssertionError(f"Unexpected openai call: {cmd}")

    with (
        patch.object(openai_prov, "find_openai_binary", return_value="/usr/bin/openai"),
        patch.object(openai_prov.base, "has_cli_binary", return_value=True),
        patch.object(openai_prov.subprocess, "run", side_effect=mock_openai_text),
    ):
        oai_txt = openai_prov.OpenAIProvider().invoke_service(
            BUILTIN_MODELS["openai_text"],
            "script",
            {"prompt": "写三幕反转短剧", "system": "你是顶级编剧", "max_tokens": 2048},
        )
        assert oai_txt["text"] == "plot from gpt-6.3-astra"
        assert oai_txt["model"] == "gpt-6.3-astra"
        assert oai_txt["usage"]["input_tokens"] == 1200 and oai_txt["usage"]["output_tokens"] == 350
        assert oai_txt["usage"]["reasoning_tokens"] == 50

        # Plain-text fallback compatibility
        assert openai_prov._parse_responses_output("plain reply\n") == ("plain reply", None, None)

        oai_sol = adapters.execute_service(
            "creative",
            {"prompt": "三套选题方案", "output": str(root / "creative_draft.md")},
            name="openai:gpt-6.2-sol",
        )
        assert oai_sol["text"] == "plot from gpt-6.2-sol"
        assert oai_sol["provider"] == "openai" and oai_sol["model"] == "gpt-6.2-sol"
        assert (root / "creative_draft.md").read_text(encoding="utf-8") == "plot from gpt-6.2-sol"

        live_oai = adapters.discover_models(provider="openai", modality="script", live=True, limit=2)
        assert [m["model"] for m in live_oai["live_cli_catalog"]["openai"]["modalities"]["text"]] == [
            "gpt-6.3-astra",
            "gpt-6.2-sol",
        ]

    # 5. Unified secret-redacted model_calls.jsonl telemetry across ALL providers & transports
    log_file = log_dir / "model_calls.jsonl"
    assert log_file.is_file()
    raw_log = log_file.read_text(encoding="utf-8")
    logged = [json.loads(line) for line in raw_log.splitlines() if line.strip()]
    transports_seen = {(r["provider"], r["transport"]) for r in logged}
    assert ("bailian", "dashscope_http") in transports_seen
    assert ("bailian", "bl_cli") in transports_seen
    assert ("volc_ark", "ark_http") in transports_seen
    assert ("volc_ark", "ark_cli") in transports_seen
    assert ("minimax", "mmx_cli") in transports_seen
    assert ("openai", "openai_cli") in transports_seen
    # An unspecified CLI model must not be reported as the first catalog candidate.
    oai_img_rows = [r for r in logged if r["provider"] == "openai" and r["kind"] == "openai_image_generate"]
    assert oai_img_rows and oai_img_rows[0]["model"] == "cli-default"
    assert oai_img_rows[0]["usage"]["images"] == 1 and oai_img_rows[0]["usage"]["size"] == "1024x1536"
    oai_txt_rows = [r for r in logged if r["provider"] == "openai" and r["kind"] == "openai_responses_create"]
    assert oai_txt_rows and oai_txt_rows[0]["usage"]["total_tokens"] == 1550
    cost_summary = adapters.summarize_costs(logged)
    assert cost_summary["totals"]["priced_calls"] >= 3
    assert cost_summary["totals"]["cny"] > 0 and cost_summary["totals"]["usd"] > 0
    assert cost_summary["by_model"]["openai:cli-default"]["images"] == 1
    assert cost_summary["by_model"]["openai:gpt-6.3-astra"]["input_tokens"] == 1200
    for secret in ("secret-test-key", "secret-ark-key", "secret-arkcli-flag-key", "secret-mmx-flag-key"):
        assert secret not in raw_log, f"Secret leaked in telemetry: {secret}"

    # 6. Qualified provider:model syntax, aliases, and capability rejection across all 4 vendors
    assert adapters.resolve("video", "bailian:wan27", check=False) == "wan27"
    assert adapters.resolve("video", "bailian/happywan", check=False) == "happywan"
    assert adapters.resolve("video", "volc_ark:seedance2", check=False) == "seedance2"
    assert adapters.resolve("video", "ark:seedance", check=False) == "seedance2"
    assert adapters.resolve("video", "arkcli:video", check=False) == "arkcli_video"
    assert adapters.resolve("video", "volc_ark:arkcli", check=False) == "arkcli_video"
    assert adapters.resolve("video", "arkcli", check=False) == "arkcli_video"
    assert adapters.resolve("image", "arkcli:image", check=False) == "arkcli_image"
    assert adapters.resolve("edit", "arkcli:edit", check=False) == "arkcli_image"
    assert adapters.resolve("speech", "arkcli:speech", check=False) == "arkcli_speech"
    assert adapters.resolve("review", "arkcli:review", check=False) == "arkcli_review"
    assert adapters.resolve("text", "arkcli:chat", check=False) == "arkcli_chat"
    # Creative / script / storyboard default to host agent, while honoring explicit vendor & concrete model selectors
    for stg in ("creative", "script", "storyboard", "text"):
        assert adapters.resolve(stg, check=False) == "agent", stg
    assert adapters.resolve_with_model("creative", "openai:text", check=False) == ("openai_text", None)
    assert adapters.resolve_with_model("script", "openai", check=False) == ("openai_text", None)
    assert adapters.resolve_with_model("script", "gpt-6.3-astra", check=False) == ("openai_text", "gpt-6.3-astra")
    assert adapters.resolve_with_model("script", "gpt-6.2-sol", check=False) == ("openai_text", "gpt-6.2-sol")
    assert adapters.resolve_with_model("script", "openai:gpt-6.4-preview", check=False) == ("openai_text", "gpt-6.4-preview")
    assert adapters.resolve_with_model("creative", "bailian:qwen3.8-max", check=False) == ("qwen", "qwen3.8-max")
    assert adapters.resolve_with_model("script", "doubao-seed-2-1-pro-260915", check=False) == ("arkcli_chat", "doubao-seed-2-1-pro-260915")
    assert adapters.resolve_with_model("storyboard", "MiniMax-M3.1-Flash", check=False) == ("mmx_text", "MiniMax-M3.1-Flash")
    creative_disc = adapters.discover_models(modality="script", live=False)["configured"]
    assert set(creative_disc.keys()) >= {"openai", "bailian", "volc_ark", "minimax"}

    assert adapters.resolve("video", "mmx:h3", check=False) == "mmx_video"
    assert adapters.resolve("video", "minimax:video", check=False) == "mmx_video"
    assert adapters.resolve("video", "mmx", check=False) == "mmx_video"
    assert adapters.resolve("video", "mmx:hailuo", check=False) == "mmx_hailuo"
    assert adapters.resolve("image", "mmx:image", check=False) == "mmx_image"
    assert adapters.resolve("edit", "minimax:edit", check=False) == "mmx_image"
    assert adapters.resolve("speech", "mmx:speech", check=False) == "mmx_speech"
    assert adapters.resolve("asr", "mmx:asr", check=False) == "mmx_asr"
    assert adapters.resolve("text", "mmx:text", check=False) == "mmx_text"
    assert adapters.resolve("search", "mmx:search", check=False) == "mmx_search"

    assert adapters.resolve("speech", check=False) == "bailian_tts"
    assert adapters.resolve("speech", "bailian:cosyvoice", check=False) == "cosyvoice"
    assert adapters.resolve("speech", "bailian:tts", check=False) == "bailian_tts"
    assert adapters.resolve_with_model("speech", "bailian:qwen-audio-4-tts", check=False) == ("bailian_tts", "qwen-audio-4-tts")
    assert adapters.resolve_with_model("speech", "cosyvoice-v3.5-plus", check=False) == ("cosyvoice", "cosyvoice-v3.5-plus")
    assert adapters.resolve("speech", "bailian:qwen_tts", check=False) == "qwen_tts"
    assert adapters.resolve("asr", "bailian:asr", check=False) == "bailian_asr"
    assert adapters.resolve("image", "bailian:image", check=False) == "bailian_image"
    assert adapters.resolve("edit", "bailian:edit", check=False) == "bailian_image"
    assert adapters.resolve_with_model("image", "bailian:qwen-image-3.5", check=False) == ("bailian_image", "qwen-image-3.5")
    assert adapters.narration_defaults("bailian_tts")["voice"] == "longanlingxin_v4"
    with patch.dict(os.environ, {"VIRAL_NARRATOR_TTS_MODEL": "qwen-audio-3.1-tts-flash"}):
        assert adapters.narration_defaults("bailian_tts")["voice"] == "longanlingxin_v3.1"
    assert adapters.resolve("video", "bailian:wan30", check=False) == "wan30"
    assert adapters.resolve("video", "bailian:happywan_prime", check=False) == "happywan_prime"
    assert adapters.resolve("video", "happywan-prime", check=False) == "happywan_prime"
    assert adapters.resolve("video", "arkcli:video_fast", check=False) == "arkcli_video_fast"
    assert adapters.resolve("video", "seedance2.6", check=False) == "arkcli_video"
    assert adapters.resolve("video", "seedance26", check=False) == "arkcli_video"
    assert adapters.resolve("video", "seedance2.6-flash", check=False) == "arkcli_video_fast"
    assert adapters.resolve("video", "seedance2.5", check=False) == "seedance25"
    assert adapters.resolve("video", "seedance25", check=False) == "seedance25"
    assert adapters.resolve("video", "arkcli:seedance2.5", check=False) == "seedance25"
    assert adapters.resolve("video", "seedance2.5-flash", check=False) == "seedance25_fast"

    # Seedance 2.6 / 2.5 & Wan 3.0 / HappyWan Prime 30s/4K/tier boundary verification
    assert (
        adapters.resolve(
            "video",
            "seedance2.6",
            duration=25,
            resolution="4K",
            ratio="adaptive",
            features=["draft", "audio_only_ref", "last_frame", "video_edit", "video_extend", "remote"],
            check=False,
        )
        == "arkcli_video"
    )
    assert (
        adapters.resolve(
            "video",
            "seedance2.5",
            duration=28,
            resolution="4K",
            features=["draft", "return_last_frame"],
            check=False,
        )
        == "seedance25"
    )
    assert adapters.resolve("video", "seedance2.6-flash", duration=20, resolution="1080P", check=False) == "arkcli_video_fast"
    assert adapters.resolve("video", "seedance2.5-flash", duration=20, resolution="720P", check=False) == "seedance25_fast"
    assert adapters.resolve("video", "happywan-prime", duration=40, resolution="4K", check=False) == "happywan_prime"
    assert (
        adapters.resolve("video", "bailian:wan30", duration=25, features=["negative_prompt", "first_frame", "remote"], check=False)
        == "wan30"
    )

    for bad_case in [
        dict(requested="seedance2.6", duration=3),
        dict(requested="seedance2.6-flash", resolution="4K"),
        dict(requested="seedance2.5-flash", resolution="1080P"),
        dict(requested="happywan", resolution="4K"),
    ]:
        try:
            adapters.resolve("video", bad_case["requested"], check=False, **{k: v for k, v in bad_case.items() if k != "requested"})
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected capability rejection for {bad_case}")

    # Seedance 2.5/2.6 I2V adaptive ratio & draft 480p normalization
    assert (
        volc_ark._resolve_seedance_ratio(
            model="doubao-seedance-2-6-261215",
            kind="i2v",
            media=[inp],
            voice=None,
            extra={},
            raw_ratio="9:16",
        )
        == "adaptive"
    )
    assert (
        volc_ark._resolve_seedance_ratio(
            model="doubao-seedance-2-5-260628",
            kind="r2v",
            media=[inp],
            voice=None,
            extra={"omni_reference_task_type": "edit"},
            raw_ratio="16:9",
        )
        == "adaptive"
    )

    cat = adapters.catalog()
    assert cat["wan27"]["provider"] == "bailian" and cat["wan27"]["transport"] == "dashscope_http"
    assert cat["happywan"]["provider"] == "bailian" and cat["happywan"]["transport"] == "bl_cli"
    assert cat["happywan_prime"]["resolutions"] == ["480P", "720P", "1080P", "4K"]
    assert cat["wan30"]["provider"] == "bailian" and cat["wan30"]["seconds"] == [2, 30]
    assert cat["seedance2"]["provider"] == "volc_ark" and cat["seedance2"]["seconds"] == [4, 30]
    assert cat["arkcli_video"]["provider"] == "volc_ark" and cat["arkcli_video"]["resolutions"] == ["480P", "720P", "1080P", "4K"]
    assert cat["arkcli_video_fast"]["resolutions"] == ["480P", "720P", "1080P"]
    assert cat["seedance25"]["default_model"] == "doubao-seedance-2-5-260628" and cat["seedance25"]["seconds"] == [4, 30]
    assert cat["seedance25_fast"]["resolutions"] == ["480P", "720P"]
    assert cat["mmx_video"]["provider"] == "minimax" and cat["mmx_video"]["default_model"] == "MiniMax-H3"

    # Verify top-2 model version candidates across all multi-version profiles
    for prof_key, row in cat.items():
        if prof_key in ("mmx_search",):
            continue
        cands = row.get("candidates") or []
        if prof_key == "mmx_asr":
            assert cands == ["asr-1.0"], (prof_key, cands)
        else:
            assert len(cands) == 2, f"Expected 2 latest model candidates on {prof_key}, got {cands}"

    static_disc = adapters.discover_models(provider="arkcli", modality="video", live=False)
    ark_profs = {row["profile"] for row in static_disc["configured"]["volc_ark"]}
    assert {"arkcli_video", "arkcli_video_fast", "seedance2"} <= ark_profs
    assert "live_cli_catalog" not in static_disc

    for name, required in [
        ("wan27", "video_ref"),
        ("seedance2", "local_video"),
        ("happywan", "negative_prompt"),
        ("mmx_hailuo", "audio_ref"),
    ]:
        try:
            adapters.resolve("video", name, features=[required], check=False)
        except ValueError:
            pass
        else:
            raise AssertionError(name)

    # 7. Six-axis review modality adapter delegated cleanly through BOTH BailianProvider (omni) and VolcArkProvider (arkcli_review)
    assert review._RUBRIC.is_file()
    (root / "storyboard.json").write_text(
        json.dumps(
            {
                "shots": [
                    {
                        "id": "S01-001",
                        "narrative_purpose": "Hold on desk to reveal hesitation before answering",
                        "shot_group_role": "反应",
                    }
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    for prof_key, mod, finder, wrap in [
        ("omni", bailian, "find_bl_binary", lambda payload: payload),
        ("arkcli_review", volc_ark, "find_arkcli_binary", lambda payload: json.dumps({"content": payload})),
    ]:
        prof = BUILTIN_MODELS[prof_key]
        for floor, expected in [(5, "REJECT"), (8, "ACCEPT")]:
            axes = {k: 9 for k in review.AXES}
            axes["logic"] = floor
            response = wrap(json.dumps(dict(breakdown=axes, critique="test")))
            with (
                patch.object(mod, finder, return_value="/usr/bin/mock"),
                patch.object(mod.subprocess, "run", return_value=sp.CompletedProcess(["cli"], 0, response, "")) as sub_run,
            ):
                result = review.score_clip(
                    prof,
                    ep_dir=root,
                    shot_id="S01-001",
                    version=1,
                    video_path=out,
                    characters=[],
                    prompt="test",
                    duration=4,
                )
                assert result["verdict"] == expected, (prof_key, result)
                joined_cmd = " ".join(map(str, sub_run.call_args.args[0]))
                assert "Hold on desk to reveal hesitation before answering" in joined_cmd and "反应" in joined_cmd, joined_cmd

    print("PASS Adapter -> Provider -> Model 3-tier contracts (Bailian, VolcArk HTTP/arkcli, MiniMax mmx, OpenAI), telemetry, aliases, and 6-axis review")
