"""Adapter -> Provider -> Model contracts with zero network calls and zero third-party pip dependencies."""
import json
import os
import subprocess as sp
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

V = Path(os.getenv("TEST_VIRAL_DIR", Path(__file__).resolve().parents[1] / "plugins/viral-video/skills/viral-video"))
sys.path.insert(0, str(V))

from viral_video import adapters
from viral_video.adapters import review
from viral_video.adapters.models.catalog import BUILTIN_MODELS
from viral_video.adapters.providers import bailian, http, openai as openai_prov, volc_ark

with tempfile.TemporaryDirectory() as d, patch("urllib.request.urlopen", side_effect=AssertionError("network disabled")):
    root = Path(d)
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

    # 3. BailianProvider (bl_cli transport -> happywan)
    def mock_bl_subproc(cmd, **kwargs):
        if "download" in cmd:
            fake_download("mock", Path(cmd[cmd.index("--out") + 1]))
        if "ref" in cmd:
            assert "--async" in cmd and "--image" in cmd and "9:16" in cmd
        return sp.CompletedProcess(cmd, 0, json.dumps({"task_id": "bl-task-1", "status": "SUCCEEDED"}), "")

    with (
        patch.object(bailian, "find_bl_binary", return_value="/usr/bin/bl"),
        patch.object(bailian.subprocess, "run", side_effect=mock_bl_subproc) as bl_calls,
    ):
        res_bl = wan_prov.render_video(BUILTIN_MODELS["happywan"], **params)
        assert bl_calls.call_count == 3 and res_bl["task_id"] == "bl-task-1" and out.exists()

    # 4. OpenAIProvider (openai_cli transport -> ratio normalization & telemetry)
    img_dir = root / "imgs"
    img_dir.mkdir()
    with patch.object(
        openai_prov.subprocess,
        "run",
        return_value=sp.CompletedProcess(["openai"], 0, "ok", ""),
    ) as oai_run:
        openai_prov.OpenAIProvider().invoke_service(
            BUILTIN_MODELS["openai"],
            "image",
            {"directory": str(img_dir), "name": "S01-001", "prompt": "neon city", "size": "9:16"},
        )
        called_cmd = oai_run.call_args.args[0]
        assert "--size" in called_cmd and called_cmd[called_cmd.index("--size") + 1] == "1024x1536"

    # 5. Unified secret-redacted model_calls.jsonl telemetry across ALL providers & transports
    log_file = log_dir / "model_calls.jsonl"
    assert log_file.is_file()
    logged = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    transports_seen = {(r["provider"], r["transport"]) for r in logged}
    assert ("bailian", "dashscope_http") in transports_seen
    assert ("bailian", "bl_cli") in transports_seen
    assert ("volc_ark", "ark_http") in transports_seen
    assert ("openai", "openai_cli") in transports_seen
    assert "secret-test-key" not in log_file.read_text(encoding="utf-8")
    assert "secret-ark-key" not in log_file.read_text(encoding="utf-8")

    # 6. Qualified provider:model syntax, aliases, and capability rejection
    assert adapters.resolve("video", "bailian:wan27", check=False) == "wan27"
    assert adapters.resolve("video", "bailian/happywan", check=False) == "happywan"
    assert adapters.resolve("video", "volc_ark:seedance2", check=False) == "seedance2"
    assert adapters.resolve("video", "ark:seedance", check=False) == "seedance2"
    assert adapters.resolve("speech", "bailian:cosyvoice", check=False) == "cosyvoice"
    assert adapters.resolve("speech", "bailian:qwen_tts", check=False) == "qwen_tts"
    assert adapters.resolve("image", "bailian:image", check=False) == "bailian_image"

    cat = adapters.catalog()
    assert cat["wan27"]["provider"] == "bailian" and cat["wan27"]["transport"] == "dashscope_http"
    assert cat["happywan"]["provider"] == "bailian" and cat["happywan"]["transport"] == "bl_cli"
    assert cat["seedance2"]["provider"] == "volc_ark" and cat["seedance2"]["transport"] == "ark_http"

    for name, required in [("wan27", "video_ref"), ("seedance2", "local_video"), ("happywan", "negative_prompt")]:
        try:
            adapters.resolve("video", name, features=[required], check=False)
        except ValueError:
            pass
        else:
            raise AssertionError(name)

    # 7. Six-axis review modality adapter delegated cleanly through BailianProvider
    assert review._RUBRIC.is_file()
    omni_prof = BUILTIN_MODELS["omni"]
    for floor, expected in [(5, "REJECT"), (8, "ACCEPT")]:
        axes = {k: 9 for k in review.AXES}
        axes["logic"] = floor
        response = json.dumps(dict(breakdown=axes, critique="test"))
        with (
            patch.object(bailian, "find_bl_binary", return_value="/usr/bin/bl"),
            patch.object(bailian.subprocess, "run", return_value=sp.CompletedProcess(["bl"], 0, response, "")),
        ):
            result = review.score_clip(
                omni_prof,
                ep_dir=root,
                shot_id="S01-001",
                version=1,
                video_path=out,
                characters=[],
                prompt="test",
                duration=4,
            )
            assert result["verdict"] == expected, result

    print("PASS Adapter -> Provider -> Model 3-tier contracts, unified telemetry, qualified identifiers, and 6-axis review")
