"""Deterministic prompt assembly. Runs only when preparing a shot."""
from __future__ import annotations
import os,json,re,sys
from pathlib import Path
from urllib.parse import urlparse
from viral_video.core import physics_config
from viral_video.creation.assets import (_build_asset_index,_build_cast_voice_index as _build_audio_index,
    _is_remote_media_ref,_load_json,_build_animatic_index)
from viral_video.domain import physics


def _physics_guardrails(ep_dir: Path, shot_id: str) -> str:
    path = ep_dir / "physics_plan.json"
    if path.is_file():
        plan = json.loads(path.read_text(encoding="utf-8"))
    else:
        # Standalone prompt previews before production compile.
        rules, _ = physics_config.load(ep_dir.parent, physics.merge_rules)
        plan = physics.build_plan(_load_json(ep_dir / "storyboard.json") or {"shots": []}, rules)
    return plan["shots"][shot_id]["guardrails"]


def _storyboard_reference_for_shot(ep,shot_id):
    return _build_animatic_index(ep).get(shot_id)

def _storyboard_shot(ep_dir: Path, shot_id: str) -> dict:
    sb_path = ep_dir / "storyboard.json"
    if not sb_path.exists():
        return {}
    try:
        sb = json.loads(sb_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    for shot in sb.get("shots", []) or []:
        if isinstance(shot, dict) and shot.get("id") == shot_id:
            return shot
    return {}


def _read_lore_style(ep_dir: Path) -> dict[str, str]:
    def parse(lore: Path) -> dict[str, str]:
        if not lore.exists():
            return {}
        text = lore.read_text(encoding="utf-8")
        if not text.startswith("---"):
            return {}
        out: dict[str, str] = {}
        for line in text.splitlines()[1:]:
            if line.strip() == "---":
                break
            if ":" not in line or line.startswith((" ", "\t")):
                continue
            key, raw = line.split(":", 1)
            key = key.strip()
            if key not in {"visual_style", "camera_language", "mood_anchor"}:
                continue
            val = raw.strip().strip("'\"")
            if val:
                out[key] = val
        return out

    out = parse(ep_dir.parent / "lore.md")
    out.update(parse(ep_dir / "lore.md"))
    return out


def _format_mmss(seconds: int) -> str:
    m, s = divmod(max(0, int(seconds)), 60)
    return f"{m:02d}:{s:02d}"


def _structured_video_prompt(
    *,
    ep_dir: Path,
    shot_id: str,
    prompt: str,
    duration: int,
    media: list[str | Path],
    first_frame: str | Path | None,
    voice: str | Path | None,
    characters: list[str],
    reference_image_map: str | None = None,
    reference_video_map: str | None = None,
    reference_audio_map: str | None = None,
    sync_audio: str | Path | None = None,
) -> str:
    if prompt.lstrip().lower().startswith("style -"):
        return _insert_reference_maps(
            prompt,
            reference_image_map=reference_image_map,
            reference_video_map=reference_video_map,
            reference_audio_map=reference_audio_map,
        )

    style = _read_lore_style(ep_dir)
    style_line = (
        os.environ.get("VIRAL_PROMPT_STYLE")
        or style.get("mood_anchor")
        or style.get("visual_style")
        or "Cinematic live-action short film, consistent visual style across every clip."
    )
    camera = style.get("camera_language")
    if camera and camera not in style_line:
        style_line = f"{style_line}; {camera}"

    shot = _storyboard_shot(ep_dir, shot_id)
    char_names = characters or [
        c for c in shot.get("characters", []) if isinstance(c, str)
    ]
    char_line = ", ".join(char_names) if char_names else "none"
    if first_frame:
        first_frame_note = "Use the provided first-frame input as the literal continuity bridge."
    elif media:
        first_frame_note = (
            "DO NOT use uploaded reference images as the literal first frame; "
            "treat them as approved storyboard/composition references when "
            "provided, plus identity, location, and prop references."
        )
    else:
        first_frame_note = "No uploaded reference image."

    if sync_audio:
        audio_line = (
            "AUDIO-DRIVEN SYNC. Synchronize lip-sync, vocal onset/offset, singing or speaking syllable cadence, "
            "breaths, and instrument/body rhythm strictly to the provided synchronized driving audio track. "
            "Open the performer's mouth ONLY when vocals occur in the driving audio; keep mouths closed during "
            "instrumental-only or silent intervals."
        )
    else:
        audio_line = (
            "NO MUSIC. Sound effects, ambient audio, breath sounds, and spoken lines are welcome when specified."
        )
        if voice or reference_audio_map:
            audio_line += (
                " Match each provided reference voice to its corresponding "
                "speaking character."
            )

    phys_line = _physics_guardrails(ep_dir, shot_id) if shot else ""

    sections = [
        f"Style - {style_line}",
        f"First frame note - {first_frame_note}",
    ]
    if reference_image_map:
        sections.append(reference_image_map)
    if reference_video_map:
        sections.append(reference_video_map)
    if reference_audio_map:
        sections.append(reference_audio_map)
    sections.extend([
        f"Characters - {char_line}; describe by natural appearance only, no @tags or social handles.",
        "Age and height - keep ages and relative heights explicit and consistent when the shot includes people.",
        "Voices - yes when dialog, narration, breath, or vocal reactions are specified; keep voice continuity.",
        *([f"Physical reality - {phys_line}"] if phys_line else []),
        f"Panel timing - [0:00-{_format_mmss(duration)}]",
        f"Audio - {audio_line}",
        "",
        "Shot content -",
        prompt.rstrip(),
    ])
    return "\n".join(sections).rstrip()


_REMOTE_MEDIA_PREFIXES = ("http://", "https://", "asset://", "data:")
_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".avi", ".mkv"}

REFERENCE_IMAGE_MAP_HEADER = "Reference image map:"
REFERENCE_IMAGE_MAP_RULE = (
    "The image numbers must exactly match the actual uploaded reference "
    "image order. Use each image only for its assigned role. Unless an image "
    "is explicitly labeled as a first-frame input, do not treat any reference "
    "image as the video's first frame. Never blindly copy a prop or location "
    "reference image's catalog camera angle when it would invert a directional "
    "prop (such as keyboard keys, screens, or open books) relative to the performer."
)
REFERENCE_AUDIO_MAP_HEADER = "Reference audio map:"
REFERENCE_AUDIO_MAP_RULE = (
    "Use reference audio only for character voice timbre and speaking style. "
    "Do not treat any reference audio as background music, soundtrack, or a "
    "line that must be repeated verbatim."
)
REFERENCE_SYNC_AUDIO_MAP_RULE = (
    "The audio numbers match the uploaded reference audio order. For any audio "
    "labeled as a synchronized driving audio track, follow its timing, vocals, "
    "lip-sync syllable cadence, silent pauses, and musical beat verbatim; keep "
    "performers' mouths closed whenever no vocals are present in that track."
)


def _normalise_media_ref(value: str) -> str | Path:
    if _is_remote_media_ref(value):
        return value
    return Path(value).expanduser().resolve()


def _ref_key(value: str | Path) -> str:
    if isinstance(value, Path):
        try:
            return str(value.expanduser().resolve())
        except OSError:
            return str(value)
    if _is_remote_media_ref(value):
        return value
    try:
        return str(Path(value).expanduser().resolve())
    except OSError:
        return value


def _looks_like_video_ref(value: str | Path) -> bool:
    if isinstance(value, str) and value.startswith("data:video/"):
        return True
    return _ref_suffix(value) in _VIDEO_EXTS


def _looks_like_image_ref(value: str | Path) -> bool:
    if isinstance(value, str) and value.startswith("data:image/"):
        return True
    suffix = _ref_suffix(value)
    if suffix in _AUDIO_EXTS or suffix in _VIDEO_EXTS:
        return False
    return suffix in _IMAGE_EXTS or _is_remote_media_ref(str(value))


def _storyboard_scene_set_id(ep_dir: Path, scene_id: str | None) -> str | None:
    if not scene_id:
        return None
    sb = _load_json(ep_dir / "storyboard.json") or {}
    for scene in sb.get("scenes", []) or []:
        if isinstance(scene, dict) and scene.get("id") == scene_id:
            set_id = scene.get("set_id")
            return set_id if isinstance(set_id, str) else None
    return None


def _reference_labels_for_shot(ep_dir: Path, shot_id: str) -> dict[str, str]:
    shot = _storyboard_shot(ep_dir, shot_id)
    labels: dict[str, str] = {}

    storyboard_ref = _storyboard_reference_for_shot(ep_dir, shot_id)
    if storyboard_ref:
        labels[_ref_key(_normalise_media_ref(storyboard_ref))] = (
            "Approved static storyboard reference for this clip. Use it only "
            "for composition, camera angle, character placement, framing, "
            "lighting, key action, and mood. Do not treat it as the first frame."
        )

    cast_index = _build_asset_index(
        ep_dir, json_name="cast.json", plural_key="characters", folder_name="cast"
    )
    for name in shot.get("characters", []) or []:
        if not isinstance(name, str):
            continue
        image = cast_index.get(name)
        if image:
            labels[_ref_key(image)] = (
                f"Character reference for {name}. Preserve the face shape, "
                "hairstyle, costume, body type, apparent age, and identity "
                "continuity from this image, while adapting the rendering to "
                "the shot's declared visual style. Do not copy photorealistic "
                "skin texture or live-action camera realism from the reference."
            )

    set_index = _build_asset_index(
        ep_dir, json_name="movie_set.json", plural_key="sets", folder_name="movie-set"
    )
    set_id = shot.get("set_id") or _storyboard_scene_set_id(ep_dir, shot.get("scene"))
    if isinstance(set_id, str):
        image = set_index.get(set_id)
        if image:
            set_note = ""
            set_md = Path(image).parent / "set.md"
            if set_md.is_file():
                try:
                    set_note = physics.format_set_physics_note(
                        physics.parse_asset_physics_frontmatter(set_md.read_text(encoding="utf-8"))
                    )
                except OSError:
                    set_note = ""
            set_suffix = f" {set_note}" if set_note else ""
            labels[_ref_key(image)] = (
                f"Location reference for {set_id}. Preserve the architecture, "
                "spatial layout, period details, lighting mood, and main "
                "environmental elements while adapting the rendering to the "
                "shot's declared visual style. Do not override the storyboard "
                f"action or character placement.{set_suffix} {physics.UNIVERSAL_SET_PRIOR_RULE}"
            )

    prop_index = _build_asset_index(
        ep_dir, json_name="props.json", plural_key="props", folder_name="props"
    )
    for name in shot.get("props", []) or []:
        if not isinstance(name, str):
            continue
        image = prop_index.get(name)
        if image:
            extra_orient = ""
            prop_md = Path(image).parent / "prop.md"
            if prop_md.is_file():
                try:
                    extra_orient = physics.format_prop_orientation_note(
                        physics.parse_asset_physics_frontmatter(prop_md.read_text(encoding="utf-8"))
                    )
                except OSError:
                    extra_orient = ""
            orient_suffix = f" {extra_orient}" if extra_orient else ""
            labels[_ref_key(image)] = (
                f"Prop reference for {name}. Preserve the shape, material, "
                "color, texture, and scale from this image while adapting the "
                "rendering to the shot's declared visual style. Do not let the "
                f"prop reference override the storyboard action.{orient_suffix} "
                f"{physics.UNIVERSAL_PROP_PRIOR_RULE}"
            )

    return labels


def _reference_audio_labels_for_shot(ep_dir: Path, shot_id: str) -> dict[str, str]:
    shot = _storyboard_shot(ep_dir, shot_id)
    labels: dict[str, str] = {}
    audio_index = _build_audio_index(ep_dir)
    for name in shot.get("characters", []) or []:
        if not isinstance(name, str):
            continue
        for ref in audio_index.get(name, []) or []:
            labels[_ref_key(ref)] = (
                f"Reference voice for {name}. Use this audio only for that "
                "character's voice timbre, age, emotional color, and speaking "
                "rhythm. Do not copy its words unless the shot prompt says so."
            )
        voice_ref_dir = ep_dir / "voice-refs" / shot_id
        if voice_ref_dir.is_dir():
            for ref in voice_ref_dir.glob(f"{name}.*"):
                if ref.is_file() and ref.suffix.lower() in _AUDIO_EXTS:
                    labels[_ref_key(ref)] = (
                        f"Reference voice for {name}. Use this trimmed audio "
                        "only for that character's voice timbre, age, emotional "
                        "color, and speaking rhythm. Do not copy its words "
                        "unless the shot prompt says so."
                    )
    return labels


def _build_reference_image_map(
    *,
    ep_dir: Path,
    shot_id: str,
    media: list[str | Path],
) -> str | None:
    image_refs = [ref for ref in media if _looks_like_image_ref(ref)]
    if not image_refs:
        return None

    labels = _reference_labels_for_shot(ep_dir, shot_id)
    lines = [REFERENCE_IMAGE_MAP_HEADER]
    for idx, ref in enumerate(image_refs, 1):
        label = labels.get(_ref_key(ref))
        if not label:
            label = (
                "Additional reference image. Use it only for visual consistency "
                "relevant to this clip; do not override the storyboard action, "
                "character identity, location, or prop definitions."
            )
        lines.append(f"Image {idx}: {label}")
    lines.append(REFERENCE_IMAGE_MAP_RULE)
    return "\n".join(lines)


def _build_reference_audio_map(
    *,
    ep_dir: Path,
    shot_id: str,
    media: list[str | Path],
    voice: str | Path | None,
    sync_audio: str | Path | None = None,
) -> str | None:
    audio_refs: list[str | Path] = []
    seen_keys: set[str] = set()
    for candidate in ([voice] if voice else []) + [ref for ref in media if _looks_like_audio_ref(ref)]:
        k = _ref_key(candidate)
        if k not in seen_keys:
            seen_keys.add(k)
            audio_refs.append(candidate)
    if not audio_refs:
        return None

    sync_key = _ref_key(sync_audio) if sync_audio else None
    labels = _reference_audio_labels_for_shot(ep_dir, shot_id)
    lines = [REFERENCE_AUDIO_MAP_HEADER]
    has_sync = False
    for idx, ref in enumerate(audio_refs, 1):
        rkey = _ref_key(ref)
        if sync_key and rkey == sync_key:
            has_sync = True
            label = (
                f"Synchronized driving audio track for this shot ({Path(str(ref)).name}). "
                f"Follow Audio {idx} verbatim for lip-sync, vocal onset/offset, singing or speaking "
                "syllable rhythm, breaths, and musical/instrument beat; keep mouths closed during "
                "instrumental-only or silent moments."
            )
        else:
            label = labels.get(rkey)
            if not label:
                label = (
                    "Additional reference voice. Use it only for voice timbre "
                    "consistency relevant to this clip; do not add music."
                )
        lines.append(f"Audio {idx}: {label}")
    lines.append(REFERENCE_SYNC_AUDIO_MAP_RULE if has_sync else REFERENCE_AUDIO_MAP_RULE)
    return "\n".join(lines)


def _insert_reference_image_map(prompt: str,
                                reference_image_map: str | None) -> str:
    prompt = prompt.rstrip()
    if not reference_image_map or REFERENCE_IMAGE_MAP_HEADER in prompt:
        return prompt
    return f"{reference_image_map}\n\n{prompt}".rstrip()


def _insert_reference_audio_map(prompt: str,
                                reference_audio_map: str | None) -> str:
    prompt = prompt.rstrip()
    if not reference_audio_map or REFERENCE_AUDIO_MAP_HEADER in prompt:
        return prompt
    return f"{reference_audio_map}\n\n{prompt}".rstrip()


REFERENCE_VIDEO_MAP_HEADER = "Reference video map:"
REFERENCE_VIDEO_MAP_RULE = (
    "The video numbers match the uploaded reference video order. Use each "
    "reference video for motion, camera rhythm, subject dynamics, or real-scene "
    "continuity as described in the shot prompt."
)


def _build_reference_video_map(
    *,
    media: list[str | Path],
) -> str | None:
    video_refs = [ref for ref in media if _looks_like_video_ref(ref)]
    if not video_refs:
        return None
    lines = [REFERENCE_VIDEO_MAP_HEADER]
    for idx, ref in enumerate(video_refs, 1):
        name = Path(str(ref)).name
        lines.append(
            f"Video {idx}: Trimmed reference video ({name}). Follow its motion, "
            "camera movement, or real-world visual dynamics where relevant."
        )
    lines.append(REFERENCE_VIDEO_MAP_RULE)
    return "\n".join(lines)


def _insert_reference_video_map(prompt: str,
                                reference_video_map: str | None) -> str:
    prompt = prompt.rstrip()
    if not reference_video_map or REFERENCE_VIDEO_MAP_HEADER in prompt:
        return prompt
    return f"{reference_video_map}\n\n{prompt}".rstrip()


def _insert_reference_maps(prompt: str,
                           *,
                           reference_image_map: str | None,
                           reference_video_map: str | None = None,
                           reference_audio_map: str | None) -> str:
    prompt = _insert_reference_image_map(prompt, reference_image_map)
    prompt = _insert_reference_video_map(prompt, reference_video_map)
    return _insert_reference_audio_map(prompt, reference_audio_map)

def _ref_suffix(value: str | Path) -> str:
    if isinstance(value, Path):
        return value.suffix.lower()
    if value.startswith(("http://", "https://")):
        return Path(urlparse(value).path).suffix.lower()
    if value.startswith("data:audio/"):
        return ".mp3"
    return Path(value).suffix.lower()


def _looks_like_audio_ref(value: str | Path) -> bool:
    return _ref_suffix(value) in _AUDIO_EXTS



def prepare(ep_dir,p,voice_mode):
    from types import SimpleNamespace
    args=SimpleNamespace(**p)
    args.shot=p['id']
    media=[_normalise_media_ref(m) for m in p['media']]
    sync_raw=p.get('sync_audio')
    sync_audio=_normalise_media_ref(sync_raw) if sync_raw else None
    ordered_refs=([sync_raw] if sync_raw else [])+[r for _,r in p['entries']]+list(p.get('audios') or [])
    refs=list(dict.fromkeys(ordered_refs))
    voice=None
    if voice_mode=='media': media.extend(map(_normalise_media_ref,refs))
    elif refs:
        voice=_normalise_media_ref(refs[0])
        media.extend(map(_normalise_media_ref,refs[1:]))
    prompt=_structured_video_prompt(ep_dir=ep_dir,shot_id=args.shot,prompt=args.prompt,
        duration=args.duration,media=media,first_frame=args.predecessor,voice=voice,characters=args.characters,
        reference_image_map=_build_reference_image_map(ep_dir=ep_dir,shot_id=args.shot,media=media),
        reference_video_map=_build_reference_video_map(media=media),
        reference_audio_map=_build_reference_audio_map(ep_dir=ep_dir,shot_id=args.shot,media=media,voice=voice,sync_audio=sync_audio),
        sync_audio=sync_audio)
    if not sync_audio and 'no background music' not in prompt.lower() and not (voice_mode=='media' and refs):
        prompt+=' No background music.'
    return prompt
