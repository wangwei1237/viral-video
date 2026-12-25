"""Resolve storyboard media for both estimates and execution."""
from __future__ import annotations
import json, os, re, sys
from pathlib import Path
_REMOTE_MEDIA_PREFIXES = ("http://", "https://", "asset://", "data:")


def _is_remote_media_ref(value: str) -> bool:
    return value.startswith(_REMOTE_MEDIA_PREFIXES)




def _load_json(p: Path):
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def _build_animatic_index(ep_dir: Path) -> dict[str, str]:
    """Map shot id -> approved per-shot storyboard reference image."""
    manifest = _load_json(ep_dir / "storyboard-panels" / "panels.json") or {}
    idx: dict[str, str] = {}
    for item in manifest.get("panels", []) or []:
        shots = item.get("shots") or []
        if len(shots) != 1:
            continue
        shot_id = shots[0]
        if not isinstance(shot_id, str) or not shot_id:
            continue
        for image in item.get("images", []) or []:
            ref = str(image)
            if _is_remote_media_ref(ref):
                idx[shot_id] = ref
                break
            path = Path(ref)
            if path.exists():
                idx[shot_id] = str(path)
                break
    return idx


def _with_storyboard_reference_note(prompt: str,
                                    has_animatic_reference: bool) -> str:
    """Tell the video model how to use the per-shot storyboard image."""
    if not has_animatic_reference:
        return prompt
    marker = "Storyboard reference -"
    if marker in prompt:
        return prompt
    note = (
        "Storyboard reference - The first reference image is the approved "
        "static storyboard reference for this clip. Follow its composition, "
        "camera angle, character placement, framing, lighting, key action, "
        "and mood. Use it as a storyboard/composition reference only; do not "
        "treat it as a literal first frame. Do not copy labels, borders, "
        "captions, or UI from the reference image."
    )
    return f"{note}\n\n{prompt.rstrip()}".rstrip()


def _resolve_media(shot, scenes_by_id: dict, cast_index: dict,
                   set_index: dict, prop_index: dict,
                   animatic_index: dict[str, str] | None = None) -> list[str]:
    """Build --media: storyboard reference image -> cast -> set -> props.

    Keep this order stable: prompts.py turns the actual media
    order into Image 1 / Image 2 / ... reference-map text in the final
    provider prompt.
    """
    media = []
    animatic_ref = (animatic_index or {}).get(shot.id)
    has_animatic_ref = False
    if animatic_ref and (_is_remote_media_ref(animatic_ref)
                         or Path(animatic_ref).exists()):
        media.append(animatic_ref)
        has_animatic_ref = True

    if shot.kind == "t2v" and not has_animatic_ref:
        return []

    for char in shot.characters:
        path = cast_index.get(char)
        if path and (_is_remote_media_ref(path) or Path(path).exists()):
            media.append(path)

    effective_set_id = shot.set_id
    if effective_set_id is None:
        scene = scenes_by_id.get(shot.scene)
        if scene:
            effective_set_id = scene.get("set_id")
    if effective_set_id and effective_set_id in set_index:
        path = set_index[effective_set_id]
        if path and (_is_remote_media_ref(path) or Path(path).exists()):
            media.append(path)

    for prop_name in (shot.props or []):
        path = prop_index.get(prop_name)
        if path and (_is_remote_media_ref(path) or Path(path).exists()):
            media.append(path)

    return media


_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}


def _scan_first_image(folder: Path) -> str | None:
    """Return the first image file in a folder, or None."""
    if not folder.is_dir():
        return None
    for name in ("cast.png", "portrait.png", "set.png", "prop.png"):
        preferred = folder / name
        if preferred.is_file():
            return str(preferred)
    for f in sorted(folder.iterdir()):
        if f.is_file() and f.suffix.lower() in _IMAGE_EXTS:
            return str(f)
    return None


def _scan_first_audio(folder: Path) -> str | None:
    """Return the preferred voice sample in a folder, or None."""
    if not folder.is_dir():
        return None
    for name in ("voice.mp3", "voice.wav", "voice.m4a"):
        preferred = folder / name
        if preferred.is_file():
            return str(preferred)
    for f in sorted(folder.iterdir()):
        if f.is_file() and f.suffix.lower() in _AUDIO_EXTS:
            return str(f)
    return None


def _asset_records(data, plural_key: str) -> list[dict]:
    if not isinstance(data, dict):
        return []
    value = data.get(plural_key)
    if isinstance(value, list):
        return [x for x in value if isinstance(x, dict)]
    if isinstance(value, dict):
        return [x for x in value.values() if isinstance(x, dict)]
    return [x for x in data.values() if isinstance(x, dict)]


def _first_record_image(record: dict) -> str | None:
    for key in ("image_local", "image", "path"):
        value = record.get(key)
        if isinstance(value, str) and value:
            return value
    for value in record.get("images", []) or []:
        if isinstance(value, str) and value:
            return value
    return None


def _record_audio_refs(record: dict) -> list[str]:
    refs: list[str] = []
    for key in ("audio_local", "audio_url", "audio", "voice", "voice_local"):
        value = record.get(key)
        if isinstance(value, str) and value:
            refs.append(value)
    for key in ("voices", "audios", "audios_local"):
        for value in record.get(key, []) or []:
            if isinstance(value, str) and value:
                refs.append(value)
    return refs


def _normalise_manifest_ref(ref: str) -> str | None:
    if _is_remote_media_ref(ref):
        return ref
    path = Path(ref).expanduser()
    try:
        return str(path.resolve()) if path.exists() else None
    except OSError:
        return None


def _normalise_manifest_image(image: str) -> str | None:
    return _normalise_manifest_ref(image)


def _build_asset_index(
    ep_dir: Path,
    *,
    json_name: str,
    plural_key: str,
    folder_name: str,
) -> dict[str, str]:
    """Map asset name to image path from manifest, with folder fallback."""
    proj_dir = ep_dir.parent
    idx: dict[str, str] = {}
    for data_path in [ep_dir / json_name, proj_dir / json_name]:
        data = _load_json(data_path)
        for record in _asset_records(data, plural_key):
            name = record.get("name")
            image = _first_record_image(record)
            ref = _normalise_manifest_image(image) if isinstance(image, str) else None
            if isinstance(name, str) and ref and name not in idx:
                idx[name] = ref
    for folder in [ep_dir / folder_name, proj_dir / folder_name]:
        if not folder.is_dir():
            continue
        for asset_dir in sorted(folder.iterdir()):
            if not asset_dir.is_dir() or asset_dir.name in idx:
                continue
            image = _scan_first_image(asset_dir)
            if image:
                idx[asset_dir.name] = str(Path(image).expanduser().resolve())
    return idx


def _build_cast_index(ep_dir: Path) -> dict[str, str]:
    """Map character name → cast reference image path from cast.json, with folder fallback."""
    return _build_asset_index(
        ep_dir, json_name="cast.json", plural_key="characters", folder_name="cast"
    )


def _build_cast_voice_index(ep_dir: Path) -> dict[str, list[str]]:
    """Map character name -> available voice reference paths."""
    proj_dir = ep_dir.parent
    idx: dict[str, list[str]] = {}
    for data_path in [ep_dir / "cast.json", proj_dir / "cast.json"]:
        data = _load_json(data_path)
        for record in _asset_records(data, "characters"):
            name = record.get("name")
            if not isinstance(name, str) or name in idx:
                continue
            refs = [
                ref for raw in _record_audio_refs(record)
                if (ref := _normalise_manifest_ref(raw))
            ]
            if refs:
                idx[name] = refs
    for folder in [ep_dir / "cast", proj_dir / "cast"]:
        if not folder.is_dir():
            continue
        for asset_dir in sorted(folder.iterdir()):
            if not asset_dir.is_dir() or asset_dir.name in idx:
                continue
            audio = _scan_first_audio(asset_dir)
            if audio:
                idx[asset_dir.name] = [str(Path(audio).expanduser().resolve())]
    return idx


def _shot_speakers(shot) -> list[str]:
    """Infer speaking characters from prompt text.

    Voice references should guide generated dialogue, not silent background
    characters. If the shot has dialogue but we cannot infer speakers, fall
    back to all characters so older storyboards still get a voice cue.
    """
    prompt = getattr(shot, "prompt", "") or ""
    has_dialogue = any(mark in prompt for mark in ("：“", ":\"", "：\"", "“"))
    char_names = list(shot.characters)
    speakers: list[str] = []
    seen: set[str] = set()

    def add(name: str | None) -> None:
        if name and name in char_names and name not in seen:
            speakers.append(name)
            seen.add(name)

    def last_char(text: str) -> str | None:
        positions = [
            (text.rfind(name), name)
            for name in char_names
            if text.rfind(name) >= 0
        ]
        if not positions:
            return None
        return max(positions, key=lambda item: item[0])[1]

    # Explicit script hints like "only X speaks" are more reliable than
    # grammatical inference from long Chinese blocking sentences.
    for name in char_names:
        if re.search(rf"(?:只有|只由){re.escape(name)}(?:一个人)?(?:开口|说话)", prompt):
            add(name)

    for match in re.finditer(r"[：:]\s*[“\"]", prompt):
        prefix = prompt[:match.start()]
        boundary = max(
            prefix.rfind(mark)
            for mark in ("。", "；", ";", "！", "？", "”", "\"", "\n")
        )
        clause = prefix[boundary + 1:]

        # "A ... 向/看着 B ... 说" means A speaks to B; the nearest name
        # before the verb may be B, so handle these constructions first.
        for marker in ("向", "看着", "望着", "对着"):
            idx = clause.rfind(marker)
            if idx > 0:
                speaker = last_char(clause[:idx])
                if speaker:
                    add(speaker)
                    break
        else:
            add(last_char(clause))

    if speakers:
        return speakers
    return list(shot.characters) if has_dialogue else []


def _resolve_voice_media_entries(
    shot,
    cast_voice_index: dict[str, list[str]],
) -> list[tuple[str, str]]:
    """Return de-duplicated (character, voice-ref) pairs in speaking order."""
    entries: list[tuple[str, str]] = []
    seen: set[str] = set()
    for char in _shot_speakers(shot):
        for ref in cast_voice_index.get(char, []) or []:
            if ref in seen:
                continue
            if _is_remote_media_ref(ref) or Path(ref).exists():
                entries.append((char, ref))
                seen.add(ref)
    return entries


def _resolve_voice_media(shot, cast_voice_index: dict[str, list[str]]) -> list[str]:
    """Return de-duplicated voice refs in speaking-character order."""
    return [ref for _, ref in _resolve_voice_media_entries(shot, cast_voice_index)]


def _build_set_index(ep_dir: Path) -> dict[str, str]:
    """Map set name → set image path from movie_set.json, with folder fallback."""
    return _build_asset_index(
        ep_dir, json_name="movie_set.json", plural_key="sets", folder_name="movie-set"
    )


def _build_prop_index(ep_dir: Path) -> dict[str, str]:
    """Map prop name → prop image path from props.json, with folder fallback."""
    return _build_asset_index(
        ep_dir, json_name="props.json", plural_key="props", folder_name="props"
    )


def _resolve_shot_extra_ref(ep_dir: Path, raw: str) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    raw = raw.strip()
    if _is_remote_media_ref(raw):
        return raw
    p = Path(raw).expanduser()
    candidates = [p] if p.is_absolute() else [ep_dir / p, ep_dir.parent / p, p]
    for c in candidates:
        try:
            if c.exists():
                return str(c.resolve())
        except OSError:
            continue
    return None


