"""Pure storyboard domain schema and continuity linting (zero third-party dependencies)."""
from __future__ import annotations

from viral_video.domain import physics as phys, sync as av

from dataclasses import dataclass, field
from typing import Any, Literal

from viral_video.core.settings import narrator_speech_rate

ShotKind = Literal["t2v", "i2v", "r2v"]
EpisodeMode = Literal["drama", "narration"]
ShotRole = Literal["drama", "narration"]
BGMMode = Literal["off", "global", "scene"]

VALID_SHOT_KINDS = frozenset({"t2v", "i2v", "r2v"})
VALID_EPISODE_MODES = frozenset({"drama", "narration"})
VALID_SHOT_ROLES = frozenset({"drama", "narration"})
VALID_BGM_MODES = frozenset({"off", "global", "scene"})
VALID_SHOT_GROUP_ROLES = frozenset({"建立", "递进", "反应", "对比", "收尾"})

PROVIDER_ALIASES = {
    "happyhorse": "bl",
    "wan": "wan27",
    "dashscope_wan27": "wan27",
    "seedance": "seedance2",
}

KIND_MAX_DURATION: dict[str, int] = {"t2v": 15, "i2v": 15, "r2v": 15}
DEFAULT_DURATION = 15
DURATION_FLOOR = 2


def _is_cjk_char(ch: str) -> bool:
    o = ord(ch)
    return (
        0x4E00 <= o <= 0x9FFF
        or 0x3400 <= o <= 0x4DBF
        or 0x20000 <= o <= 0x2A6DF
        or 0x3000 <= o <= 0x303F
    )


def estimate_narration_audio_seconds(text: str, *, speech_rate: float | None = None) -> float:
    """Heuristic wall-clock seconds for narration audio after speech_rate."""
    rate = speech_rate if speech_rate is not None else narrator_speech_rate()
    rate = max(0.05, float(rate))
    s = (text or "").strip()
    if not s:
        return 0.0
    cjk = sum(1 for ch in s if _is_cjk_char(ch))
    non_cjk = max(0, len(s) - cjk)
    natural_sec = max(0.35, cjk / 3.0 + non_cjk / 12.0)
    return natural_sec / rate


def _req_str(raw: Any, field_name: str, *, non_empty: bool = False) -> str:
    if not isinstance(raw, str):
        raise ValueError(f"{field_name} must be a string")
    if non_empty and not raw.strip():
        raise ValueError(f"{field_name} is empty")
    return raw


def _opt_str(raw: Any, field_name: str) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError(f"{field_name} must be a string or null")
    return raw


def _str_list(raw: Any, field_name: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise ValueError(f"{field_name} must be a list of strings")
    return list(raw)


def _as_int(raw: Any, field_name: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(f"{field_name} must be an integer")
    val = int(raw)
    if val != raw:
        raise ValueError(f"{field_name} must be an integer")
    return val


def _as_float(raw: Any, field_name: str) -> float:
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(f"{field_name} must be a number")
    return float(raw)


def _as_bool(raw: Any, field_name: str) -> bool:
    if not isinstance(raw, bool):
        raise ValueError(f"{field_name} must be a boolean")
    return raw


@dataclass
class Shot:
    id: str
    scene: str
    prompt: str
    duration: int = DEFAULT_DURATION
    animatic_prompt: str | None = None
    negative_prompt: str | None = None
    narrative_purpose: str | None = None
    shot_group_id: str | None = None
    shot_group_role: str | None = None
    characters: list[str] = field(default_factory=list)
    props: list[str] = field(default_factory=list)
    use_prev_last_frame_as_first: bool = True
    kind: str = "r2v"
    seed: int | None = None
    candidates: int = 1
    ref_videos: list[str] = field(default_factory=list)
    ref_audios: list[str] = field(default_factory=list)
    sync: dict = field(default_factory=dict)
    physics: dict = field(default_factory=dict)
    audio_sync: str | None = None
    set_id: str | None = None
    role: str = "drama"
    narration_text: str | None = None
    narrator_voice: str | None = None

    @classmethod
    def model_validate(cls, data: Any) -> "Shot":
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            raise ValueError("Shot must be an object")
        sid = _req_str(data.get("id"), "shot.id", non_empty=True)
        scene = _req_str(data.get("scene"), "shot.scene", non_empty=True)
        prompt = _req_str(data.get("prompt"), "prompt", non_empty=True)
        kind = _req_str(data.get("kind", "r2v"), "shot.kind")
        if kind not in VALID_SHOT_KINDS:
            raise ValueError(f"shot {sid}: unsupported kind {kind!r}; expected one of {sorted(VALID_SHOT_KINDS)}")
        dur = _as_int(data.get("duration", DEFAULT_DURATION), "shot.duration")
        if dur < DURATION_FLOOR:
            raise ValueError(f"shot {sid}: duration must be >= {DURATION_FLOOR}")
        ceiling = KIND_MAX_DURATION.get(kind, 15)
        if dur > ceiling:
            dur = ceiling
        group_role = _opt_str(data.get("shot_group_role"), "shot.shot_group_role")
        if group_role is not None and group_role not in VALID_SHOT_GROUP_ROLES:
            raise ValueError(f"shot {sid}: invalid shot_group_role {group_role!r}")
        candidates = _as_int(data.get("candidates", 1), "shot.candidates")
        if not (1 <= candidates <= 4):
            raise ValueError(f"shot {sid}: candidates must be in [1, 4]")
        seed_raw = data.get("seed")
        seed = _as_int(seed_raw, "shot.seed") if seed_raw is not None else None
        role = _req_str(data.get("role", "drama"), "shot.role")
        if role not in VALID_SHOT_ROLES:
            raise ValueError(f"shot {sid}: invalid role {role!r}")
        narration_text = _opt_str(data.get("narration_text"), "shot.narration_text")
        if role == "narration":
            if not narration_text or not narration_text.strip():
                raise ValueError(f"shot {sid}: role='narration' requires non-empty narration_text")
        elif narration_text:
            raise ValueError(f"shot {sid}: role='drama' must not set narration_text")
        audio_sync = _opt_str(data.get("audio_sync"), "shot.audio_sync")
        if audio_sync is not None:
            audio_sync = audio_sync.strip() or None
        sync = data.get("sync", {})
        av.validate_spec(sync, sid, audio_sync)
        physics_spec = phys.validate_shot_spec(data.get("physics", {}), sid, defer_membership=True)
        if audio_sync and kind != "r2v":
            raise ValueError(f"shot {sid}: audio_sync requires kind='r2v'")

        return cls(
            id=sid,
            scene=scene,
            prompt=prompt,
            duration=dur,
            animatic_prompt=_opt_str(data.get("animatic_prompt"), "shot.animatic_prompt"),
            negative_prompt=_opt_str(data.get("negative_prompt"), "shot.negative_prompt"),
            narrative_purpose=_opt_str(data.get("narrative_purpose"), "shot.narrative_purpose"),
            shot_group_id=_opt_str(data.get("shot_group_id"), "shot.shot_group_id"),
            shot_group_role=group_role,
            characters=_str_list(data.get("characters"), "shot.characters"),
            props=_str_list(data.get("props"), "shot.props"),
            use_prev_last_frame_as_first=_as_bool(
                data.get("use_prev_last_frame_as_first", True),
                "shot.use_prev_last_frame_as_first",
            ),
            kind=kind,
            seed=seed,
            candidates=candidates,
            ref_videos=_str_list(data.get("ref_videos"), "shot.ref_videos"),
            ref_audios=_str_list(data.get("ref_audios"), "shot.ref_audios"),
            sync=sync, physics=physics_spec, audio_sync=audio_sync,
            set_id=_opt_str(data.get("set_id"), "shot.set_id"),
            role=role,
            narration_text=narration_text,
            narrator_voice=_opt_str(data.get("narrator_voice"), "shot.narrator_voice"),
        )

    def model_dump(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "scene": self.scene,
            "duration": self.duration,
            "prompt": self.prompt,
            "animatic_prompt": self.animatic_prompt,
            "negative_prompt": self.negative_prompt,
            "narrative_purpose": self.narrative_purpose,
            "shot_group_id": self.shot_group_id,
            "shot_group_role": self.shot_group_role,
            "characters": list(self.characters),
            "props": list(self.props),
            "use_prev_last_frame_as_first": self.use_prev_last_frame_as_first,
            "kind": self.kind,
            "seed": self.seed,
            "candidates": self.candidates,
            "ref_videos": list(self.ref_videos),
            "ref_audios": list(self.ref_audios),
            "sync": self.sync,
            "physics": self.physics,
            "audio_sync": self.audio_sync,
            "set_id": self.set_id,
            "role": self.role,
            "narration_text": self.narration_text,
            "narrator_voice": self.narrator_voice,
        }


@dataclass
class Scene:
    id: str
    name: str
    description: str
    characters_present: list[str] = field(default_factory=list)
    props_present: list[str] = field(default_factory=list)
    bgm_track: str | None = None
    set_id: str | None = None
    seed: int | None = None

    @classmethod
    def model_validate(cls, data: Any) -> "Scene":
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            raise ValueError("Scene must be an object")
        seed_raw = data.get("seed")
        return cls(
            id=_req_str(data.get("id"), "scene.id", non_empty=True),
            name=_req_str(data.get("name"), "scene.name", non_empty=True),
            description=_req_str(data.get("description"), "scene description", non_empty=True),
            characters_present=_str_list(data.get("characters_present"), "scene.characters_present"),
            props_present=_str_list(data.get("props_present"), "scene.props_present"),
            bgm_track=_opt_str(data.get("bgm_track"), "scene.bgm_track"),
            set_id=_opt_str(data.get("set_id"), "scene.set_id"),
            seed=_as_int(seed_raw, "scene.seed") if seed_raw is not None else None,
        )

    def model_dump(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "characters_present": list(self.characters_present),
            "props_present": list(self.props_present),
            "bgm_track": self.bgm_track,
            "set_id": self.set_id,
            "seed": self.seed,
        }


@dataclass
class BGMConfig:
    enabled: bool = False
    mode: str = "off"
    forbid_model_bgm: bool = False
    track: str | None = None
    volume: float = 0.25
    fade_in_s: float = 0.5
    fade_out_s: float = 1.0

    @classmethod
    def model_validate(cls, data: Any) -> "BGMConfig":
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            raise ValueError("BGMConfig must be an object")
        bgm_mode = _req_str(data.get("mode", "off"), "bgm.mode")
        if bgm_mode not in VALID_BGM_MODES:
            raise ValueError(f"Invalid bgm.mode {bgm_mode!r}")
        vol = _as_float(data.get("volume", 0.25), "bgm.volume")
        fade_in = _as_float(data.get("fade_in_s", 0.5), "bgm.fade_in_s")
        fade_out = _as_float(data.get("fade_out_s", 1.0), "bgm.fade_out_s")
        if not (0.0 <= vol <= 1.0):
            raise ValueError("bgm.volume must be in [0.0, 1.0]")
        if not (0.0 <= fade_in <= 10.0 and 0.0 <= fade_out <= 10.0):
            raise ValueError("bgm fade durations must be in [0.0, 10.0]")
        return cls(
            enabled=_as_bool(data.get("enabled", False), "bgm.enabled"),
            mode=bgm_mode,
            forbid_model_bgm=_as_bool(data.get("forbid_model_bgm", False), "bgm.forbid_model_bgm"),
            track=_opt_str(data.get("track"), "bgm.track"),
            volume=vol,
            fade_in_s=fade_in,
            fade_out_s=fade_out,
        )

    def model_dump(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "mode": self.mode,
            "forbid_model_bgm": self.forbid_model_bgm,
            "track": self.track,
            "volume": self.volume,
            "fade_in_s": self.fade_in_s,
            "fade_out_s": self.fade_out_s,
        }


def _effective_set(shot: Shot, scene: Scene | None) -> str | None:
    if shot.set_id is not None:
        return shot.set_id or None
    if scene is None:
        return None
    return scene.set_id or None


@dataclass
class Storyboard:
    title: str
    shots: list[Shot]
    project_id: str | None = None
    synopsis: str | None = None
    target_duration_s: int = 180
    resolution: str = "720P"
    ratio: str = "16:9"
    provider: str | None = None
    mode: str = "drama"
    narrator_voice: str | None = None
    scenes: list[Scene] = field(default_factory=list)
    bgm: BGMConfig | None = None

    @classmethod
    def model_validate(cls, data: Any) -> "Storyboard":
        if isinstance(data, cls):
            return data
        if not isinstance(data, dict):
            raise ValueError("Storyboard must be an object")
        title = _req_str(data.get("title"), "storyboard.title", non_empty=True)
        target_dur = _as_int(data.get("target_duration_s", 180), "storyboard.target_duration_s")
        if target_dur < 2:
            raise ValueError("storyboard.target_duration_s must be >= 2")
        ep_mode = _req_str(data.get("mode", "drama"), "storyboard.mode")
        if ep_mode not in VALID_EPISODE_MODES:
            raise ValueError(f"Invalid storyboard.mode {ep_mode!r}")
        provider_raw = _opt_str(data.get("provider"), "storyboard.provider")
        provider = PROVIDER_ALIASES.get(provider_raw.strip().lower(), provider_raw.strip().lower()) if provider_raw else None
        raw_scenes = data.get("scenes") or []
        if not isinstance(raw_scenes, list):
            raise ValueError("storyboard.scenes must be a list")
        scenes = [Scene.model_validate(s) for s in raw_scenes]
        raw_shots = data.get("shots")
        if not isinstance(raw_shots, list):
            raise ValueError("storyboard.shots must be a list")
        shots = [Shot.model_validate(s) for s in raw_shots]
        bgm_raw = data.get("bgm")
        bgm = BGMConfig.model_validate(bgm_raw) if bgm_raw is not None else None

        sb = cls(
            project_id=_opt_str(data.get("project_id"), "storyboard.project_id"),
            title=title,
            synopsis=_opt_str(data.get("synopsis"), "storyboard.synopsis"),
            target_duration_s=target_dur,
            resolution=_req_str(data.get("resolution", "720P"), "storyboard.resolution"),
            ratio=_req_str(data.get("ratio", "16:9"), "storyboard.ratio"),
            provider=provider,
            mode=ep_mode,
            narrator_voice=_opt_str(data.get("narrator_voice"), "storyboard.narrator_voice"),
            scenes=scenes,
            bgm=bgm,
            shots=shots,
        )
        sb._validate_consistency()
        return sb

    def _validate_consistency(self) -> None:
        if self.bgm is not None:
            if self.bgm.mode == "global" and self.bgm.enabled and not self.bgm.track:
                raise ValueError("storyboard.bgm.mode='global' requires non-empty bgm.track")
            if self.bgm.mode == "scene" and self.bgm.enabled and not any(s.bgm_track for s in self.scenes):
                raise ValueError("storyboard.bgm.mode='scene' requires at least one scene with bgm_track")
        if self.mode == "drama":
            bad = [s.id for s in self.shots if s.role == "narration"]
            if bad:
                raise ValueError(
                    f"storyboard.mode='drama' conflicts with narration shot(s): {', '.join(bad[:5])}"
                )

    def model_dump(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "title": self.title,
            "synopsis": self.synopsis,
            "target_duration_s": self.target_duration_s,
            "resolution": self.resolution,
            "ratio": self.ratio,
            "provider": self.provider,
            "mode": self.mode,
            "narrator_voice": self.narrator_voice,
            "scenes": [s.model_dump() for s in self.scenes],
            "bgm": self.bgm.model_dump() if self.bgm is not None else None,
            "shots": [s.model_dump() for s in self.shots],
        }

    def total_duration(self) -> int:
        return sum(s.duration for s in self.shots)

    def estimated_wall_clock_min(self, *, avg_per_shot_s: int = 180) -> float:
        return (len(self.shots) * avg_per_shot_s) / 60.0

    def scene_map(self) -> dict[str, Scene]:
        return {s.id: s for s in self.scenes}

    def lint(self) -> list[str]:
        """Soft continuity and pacing lint rules."""
        warnings: list[str] = []
        vague = {"", "展现冲突", "推进剧情", "推进故事", "建立场景", "渲染气氛", "表现情绪", "tbd", "TBD", "todo", "TODO"}
        missing_purpose = [s.id for s in self.shots if not s.narrative_purpose or not s.narrative_purpose.strip()]
        vague_purpose = [
            s.id
            for s in self.shots
            if s.narrative_purpose and (s.narrative_purpose.strip() in vague or len(s.narrative_purpose.strip()) < 8)
        ]
        if missing_purpose:
            warnings.append(
                f"narrative_purpose missing on {len(missing_purpose)} shot(s): {', '.join(missing_purpose[:5])}"
            )
        if vague_purpose:
            warnings.append(
                f"narrative_purpose too vague on {len(vague_purpose)} shot(s): {', '.join(vague_purpose[:5])}"
            )

        if self.mode == "narration":
            for s in self.shots:
                if s.role != "narration":
                    continue
                if s.use_prev_last_frame_as_first:
                    warnings.append(
                        f"{s.id}: narration shot has use_prev_last_frame_as_first=true; set false for parallel rendering."
                    )
                if not (3 <= s.duration <= 6):
                    warnings.append(
                        f"{s.id}: narration shot duration {s.duration}s outside recommended 3-6s."
                    )
                if s.narration_text:
                    est = estimate_narration_audio_seconds(s.narration_text)
                    if est > float(s.duration) + 0.55:
                        warnings.append(
                            f"{s.id}: narration_text (~{est:.1f}s) exceeds shot duration {s.duration}s."
                        )
        elif self.narrator_voice:
            warnings.append("narrator_voice set while mode='drama' — value will be ignored.")

        if self.shots and self.shots[0].use_prev_last_frame_as_first:
            warnings.append(f"first shot {self.shots[0].id}: use_prev_last_frame_as_first=true has no predecessor.")
        for s in self.shots:
            if s.kind == "i2v" and not s.use_prev_last_frame_as_first:
                warnings.append(f"{s.id}: i2v with use_prev_last_frame_as_first=false lacks a bridged first frame.")

        counts: dict[str, int] = {}
        for s in self.shots:
            counts[s.id] = counts.get(s.id, 0) + 1
        for sid, n in counts.items():
            if n > 1:
                warnings.append(f"duplicate shot id {sid!r} appears {n} times")

        run_start = -1
        for i, s in enumerate(self.shots):
            if not s.characters and s.kind != "t2v":
                if run_start < 0:
                    run_start = i
            else:
                if run_start >= 0 and (i - run_start) >= 3:
                    ids_str = ", ".join(self.shots[j].id for j in range(run_start, i))
                    warnings.append(f"subject dropout: {i - run_start} consecutive non-t2v shots ({ids_str}) bind no characters.")
                run_start = -1
        if run_start >= 0 and (len(self.shots) - run_start) >= 3:
            ids_str = ", ".join(self.shots[j].id for j in range(run_start, len(self.shots)))
            warnings.append(f"subject dropout: {len(self.shots) - run_start} consecutive shots ({ids_str}) at tail bind no characters.")

        scene_lookup = self.scene_map()
        for sc in self.scenes:
            if sc.set_id and not any(
                s.scene == sc.id and s.kind == "r2v" and _effective_set(s, sc) == sc.set_id for s in self.shots
            ):
                warnings.append(f"scene {sc.id} declares set_id={sc.set_id!r} but no r2v shot inherits it.")

        cur_chain_set: tuple[str, str | None] | None = None
        for s in self.shots:
            sc = scene_lookup.get(s.scene)
            eff = _effective_set(s, sc)
            if cur_chain_set is None or not s.use_prev_last_frame_as_first:
                cur_chain_set = (s.id, eff if s.kind == "r2v" else None)
            elif s.kind == "r2v":
                anchor_shot, anchor_set = cur_chain_set
                if anchor_set is None:
                    cur_chain_set = (anchor_shot, eff)
                elif eff != anchor_set:
                    warnings.append(
                        f"{s.id}: chain rooted at {anchor_shot} mixes set_id={anchor_set!r} and {eff!r}; split chain or align set_id."
                    )

        if self.scenes:
            shot_scene_ids = {s.scene for s in self.shots}
            defined_ids = {s.id for s in self.scenes}
            undefined = shot_scene_ids - defined_ids
            if undefined:
                warnings.append(f"shots reference undefined scenes: {', '.join(sorted(undefined))}.")
            unused = defined_ids - shot_scene_ids
            if unused:
                warnings.append(f"scenes defined without shots: {', '.join(sorted(unused))}")
            for s in self.shots:
                sc = scene_lookup.get(s.scene)
                if sc and s.characters:
                    missing = set(s.characters) - set(sc.characters_present)
                    if missing:
                        warnings.append(f"{s.id}: characters {missing} missing from scene {sc.id}.characters_present.")
                if sc and s.props:
                    missing_props = set(s.props) - set(sc.props_present)
                    if missing_props:
                        warnings.append(f"{s.id}: props {missing_props} missing from scene {sc.id}.props_present.")

        for s in self.shots:
            if s.props and s.kind != "r2v":
                warnings.append(f"{s.id}: kind={s.kind} ignores prop reference images (requires r2v).")

        return warnings
