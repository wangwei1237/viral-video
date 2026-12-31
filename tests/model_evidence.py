"""No generation or credentials required. Exercise every profile, schema validation, candidate fallback, and fail-closed boundaries."""
import json
import os
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

V = Path(__file__).resolve().parents[1] / "plugins/viral-video/skills/viral-video"
sys.path.insert(0, str(V))
from viral_video import adapters
from viral_video.adapters.models import evidence
from viral_video.adapters.models.catalog import BUILTIN_MODELS
from viral_video.adapters.providers import bailian, minimax

reject = TestCase().assertRaises
schema = json.loads((V / "config/models/capability_schema.json").read_text(encoding="utf-8"))

with patch.dict(os.environ, {"VIRAL_PROVIDERS_JSON": "{}"}, clear=True), patch("subprocess.run", side_effect=AssertionError("external")):
    adapters.router.evidence_registry.cache_clear()
    data = adapters.evidence_registry()
    assert set(data["profiles"]) == set(BUILTIN_MODELS)

    # Active JSON Schema & parity enforcement on evidence registry
    reject(ValueError, evidence.validate_registry, dict(data, extra_unexpected=True), schema=schema)
    reject(ValueError, evidence.validate_registry, dict(data, checked_on="not-a-date"), schema=schema)
    trimmed_profiles = {k: v for k, v in data["profiles"].items() if k != "happywan"}
    reject(ValueError, evidence.validate_registry, dict(data, profiles=trimmed_profiles), schema=schema)

    for key, prof in BUILTIN_MODELS.items():
        item = adapters.describe_models([key])[0]
        assert item["profile"] == key and item["transport"] == prof.transport, key
        assert item["sources"] and item["evidence_scope"] != "unknown", key
        assert all(item["candidate_sources"].values()), key
        assert item["limits"] == prof.limits.to_dict(), key
        assert not item["benchmark"]
        assert set(item["tasks"].values()) <= {"supported", "unsupported", "conditional", "unknown"}

    def resolve(name, **kwargs):
        kw = {"kind": "r2v", "check": False, **kwargs}
        return adapters.resolve_with_model("video", name, **kw)

    assert resolve("MiniMax-H3") == ("mmx_video", "MiniMax-H3")
    assert resolve("doubao-seedance-2-5-260628")[0] == "seedance25"
    assert resolve("wan2.7-r2v") == ("wan27", "wan2.7-r2v")
    reject(ValueError, resolve, "wan2.7-i2v-2026-04-25")
    reject(ValueError, resolve, "mmx_video", counts=dict(images=1, audios=4))
    reject(ValueError, resolve, "mmx_video", counts=dict(images=0, audios=1))
    reject(ValueError, resolve, "mmx_video", features=["last_frame"], counts=dict(images=2))
    reject(ValueError, resolve, "happywan", counts=dict(images=1, audios=2))
    reject(ValueError, resolve, "wan30", counts=dict(images=2, audio_seconds=16))
    reject(ValueError, resolve, "arkcli_video_fast", counts=dict(images=11))
    reject(ValueError, resolve, "happywan", features=["lip_sync"])
    assert resolve("arkcli_video", counts=dict(images=11))[0] == "arkcli_video"
    assert adapters.describe_models(["openai"])[0]["evidence_scope"] == "cli_default"

    # Registered candidates[1] allow smooth transport fallback without falsely inheriting primary quality judgments
    with patch.dict(os.environ, {"VIRAL_BL_WAN_MODEL": "wan3.0-video-prime"}):
        cand_desc = adapters.describe_models(["wan30"])[0]
        assert cand_desc["evidence_scope"] == "candidate_docs" and cand_desc["model_id"] == "wan3.0-video-prime"
        assert cand_desc["sources"] == [data["references"]["wan3.0-video-prime"]]
        assert resolve("wan30", features=["audio_ref"], counts=dict(images=2, audios=1))[0] == "wan30"
        reject(ValueError, resolve, "wan30", features=["lip_sync"])

    with patch.dict(os.environ, {"VIRAL_BL_MODEL": "happywan-prime"}):
        hp_desc = adapters.describe_models(["happywan"])[0]
        assert hp_desc["evidence_scope"] == "candidate_docs"
        # Candidate does NOT inherit primary happywan's conditional tasks
        assert hp_desc["tasks"]["lip_sync"] == "unknown"
        assert resolve("happywan", features=["audio_ref"], counts=dict(images=1, audios=1))[0] == "happywan"

    # Cross-tier candidates on the same transport enforce their native narrower physical limits/resolutions/kinds
    with patch.dict(os.environ, {"VIRAL_ARKCLI_VIDEO_FAST_MODEL": "doubao-seedance-2-5-flash-261115"}):
        assert resolve("arkcli_video_fast", resolution="720P", features=["audio_ref"], counts=dict(images=1, audios=1))[0] == "arkcli_video_fast"
        reject(ValueError, resolve, "arkcli_video_fast", resolution="1080P")

    with patch.dict(os.environ, {"VIRAL_MMX_VIDEO_MODEL": "MiniMax-Hailuo-2.3"}):
        reject(ValueError, resolve, "mmx_video", kind="r2v")
        reject(ValueError, resolve, "mmx_video", kind="i2v", duration=10)
        assert resolve("mmx_video", kind="i2v", duration=5, resolution="720P")[0] == "mmx_video"

    # Unregistered arbitrary model overrides remain fail-closed
    with patch.dict(os.environ, {"VIRAL_BL_MODEL": "unknown-version"}):
        assert adapters.describe_models(["happywan"])[0]["evidence_scope"] == "unknown"
        reject(ValueError, resolve, "happywan", features=["audio_ref"])

    # Providers consume single-source ModelProfile.limits directly
    for ext, n in (("jpg", 10), ("mp4", 4), ("wav", 4)):
        media = ["base.png"] + [str(i) + "." + ext for i in range(n)]
        with reject(ValueError):
            minimax.MinimaxProvider().render_video(
                BUILTIN_MODELS["mmx_video"],
                kind="r2v",
                prompt="fixture",
                media=media,
                voice=None,
                duration=4,
                out_path=Path("unused"),
                extra={},
            )
    with reject(ValueError):
        minimax.MinimaxProvider().invoke_service(
            BUILTIN_MODELS["mmx_image"],
            "edit",
            dict(prompt="edit", directory=".", name="x", images=[f"{i}.png" for i in range(17)]),
        )
    with reject(ValueError):
        bailian.BailianProvider().invoke_service(
            BUILTIN_MODELS["bailian_image"],
            "edit",
            dict(prompt="edit", directory=".", name="x", images=[f"{i}.png" for i in range(11)]),
        )
    with reject(ValueError):
        bailian.BailianProvider().render_video(
            BUILTIN_MODELS["wan30"],
            kind="r2v",
            prompt="fixture",
            media=[f"{i}.png" for i in range(11)],
            voice=None,
            duration=4,
            out_path=Path("unused"),
            extra={},
        )
    print("PASS offline capability checks, schema validation, single-source limits, and candidate fallbacks", len(data["profiles"]), len(data["references"]))
