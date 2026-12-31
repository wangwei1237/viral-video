"""Evidence-bound quality gates (pure Tier-2 quality engine; zero upward CLI or adapter imports)."""
from __future__ import annotations

from viral_video.domain import physics, sync as av

import hashlib
import json
import os
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from viral_video.core.context import ProductionContext
from viral_video.core.settings import SKILL_ROOT
from viral_video.domain.plan import plan_hash
from viral_video.domain.style import resolve
from viral_video.probing.media import probe_duration, probe_video
from viral_video.quality import approval
from viral_video.quality.asset_check import check_project
from viral_video.quality.verify import verify_delivery_mp4
from viral_video.storage import ledger, physics_store, sync_store
from viral_video.storage.registry import lock, project_inputs, read, sha, write

LIMIT = 2
SUBTITLE_STAGES = {"subtitle", "quality", "delivery"}
SHARED_EXTS = {".mp4", ".mov", ".mkv"}
SHARED_NAMES = {"creative_plan.json", "storyboard.json", "timeline.json", "resolved_style.json"}

ShotRowsProvider = Callable[[ProductionContext], list[dict[str, Any]]]
RouteResolver = Callable[[str], dict[str, Any]]
EXTERNAL_CREATIVE_STAGES = frozenset({"creative", "script", "storyboard"})


def _rejected_user_overrides() -> list[str]:
    raw = os.environ.get("VIRAL_REJECTED_OVERRIDES")
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return [str(x) for x in data] if isinstance(data, list) else []
    except ValueError:
        return []


def _has_matching_external_call(ep: Path, stage: str, route: dict[str, Any]) -> bool:
    """Verify `logs/model_calls.jsonl` contains a successful call matching `stage` and resolved external route."""
    log_file = ep / "logs/model_calls.jsonl"
    if not log_file.is_file():
        return False
    expected_providers = {x for x in (route.get("provider"), route.get("profile")) if x}
    expected_model = str(route.get("model") or "").strip()
    try:
        lines = log_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        if rec.get("stage") != stage:
            continue
        if rec.get("exit_code") != 0 or rec.get("error"):
            continue
        if expected_providers and rec.get("provider") not in expected_providers:
            continue
        rec_model = str(rec.get("model") or "").strip()
        if expected_model and rec_model and rec_model != "cli-default" and rec_model != expected_model:
            continue
        return True
    return False


def _rules() -> dict[str, Any]:
    return read(SKILL_ROOT / "config/quality.json")


def _mode_rule(mode_name: str) -> dict[str, Any]:
    pack = SKILL_ROOT / "modes" / mode_name / "quality.json"
    if pack.is_file():
        data = read(pack, {})
        if isinstance(data, dict) and data.get("default") and data.get("camera"):
            return data
    raise ValueError(f"Missing mode quality rule: modes/{mode_name}/quality.json")


def criteria(ctx: ProductionContext, stage: str) -> dict[str, str]:
    p = read(ctx.plan_path)
    style = resolve(p)
    rules_cfg = _rules()
    camera_cfg = rules_cfg.get("camera") or {}
    rules = {"stage": rules_cfg["stages"][stage]}
    sound = stage in ("voice", "sound", "storyboard", "compile", "review", "editing", "quality")
    if sound:
        rules["audio_sync"] = "按阶段说明正式声源、时间点、口型与节拍、角色音色口音及跨镜连续性，不适用项说明原因"
    selection = stage in ("storyboard", "compile", "render", "review", "quality")
    if selection:
        rules["model_choice"] = "说明镜号、硬约束与偏好、模型 ID 和通道、未验证项及实物证据。纯本地镜头说明素材与处理方式"
    for m in [p["primary"], *p["secondary"]]:
        mode_rule = _mode_rule(m)
        base_rule = str(mode_rule["default"]).rstrip("。")
        rules["mode." + m] = base_rule
        if selection:
            rules["mode." + m] += "。选模：" + mode_rule["model_choice"]
        if sound:
            scope = "主模式" if m == p["primary"] else "仅辅助段落"
            rules["mode." + m] += f"。{scope}声音：" + mode_rule["audio_sync"]
        if stage in camera_cfg:
            scope = "主模式" if m == p["primary"] else "仅辅助段落"
            rules["mode." + m] += f"。{scope}按当前阶段核对适用项：{str(mode_rule['camera']).rstrip('。')}"
    if stage in camera_cfg:
        rules["camera"] = camera_cfg[stage]
    pack = read(SKILL_ROOT / "styles" / style["id"] / "quality.json", {})
    rules["style." + style["id"]] = pack.get(
        stage, pack.get("default") or p.get("style_brief") or "按选题检查视听风格和主体一致性"
    )
    if stage in ("storyboard", "compile"):
        rules.update(
            continuity="完整阅读剧本和镜头原文，逐镜检查时空、因果、视线、180度轴线、动作和台词",
            timing="核对语速、镜头运动、动作时长与模型限制，说明每条预警的处理依据",
        )
    if stage in ("animatic", "review", "quality"):
        profiles = physics_store.current_plan(ctx.episode)["shots"]
        if any(p["active_invariants"] for p in profiles.values()):
            rules["world_physics"] = (
                "按激活的物理世界不变量逐镜取证（三维坐标旋转与参考视角解耦、执行器与有效功能面接触、重力支撑与流体动力学、"
                "刚体几何与解剖运动学、光源反射与风烟场一致性、唯一器物守恒与因果时序），高清/五相条带确认无 180° 反向、悬空穿模、弯曲变形或双实例克隆"
            )
    return rules


_MEDIA_SOURCES_RESEARCH_KEYS = ("topic", "verified_facts", "real_media_not_applicable_reason")


def _file_digest(ctx: ProductionContext, stage: str, path: Path | str) -> str:
    p = Path(path).resolve()
    if p == ctx.plan_path.resolve():
        return plan_hash(p, include_subtitles=stage in SUBTITLE_STAGES, stage=stage)
    if p == (ctx.project / "media_sources.json").resolve() and stage in ("research", "facts"):
        try:
            data = read(p, {})
        except Exception:
            return sha(p)
        if isinstance(data, dict):
            scoped = {k: data[k] for k in _MEDIA_SOURCES_RESEARCH_KEYS if k in data}
            return hashlib.sha256(json.dumps(scoped, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return sha(p)


def signature(
    ctx: ProductionContext,
    stage: str,
    parents: list[str],
    current: dict[str, dict[str, Any]],
    files: list[Path] | list[str],
) -> str:
    pf = plan_hash(ctx.plan_path, include_subtitles=stage in SUBTITLE_STAGES, stage=stage)
    ordered = sorted({str(Path(f).resolve()) for f in files})
    payload = [
        _rules()["revision"],
        stage,
        criteria(ctx, stage),
        pf,
        [(k, current[k]["signature"]) for k in parents],
        {f: _file_digest(ctx, stage, f) for f in ordered},
    ]
    if stage in ("compile", "animatic", "review", "quality"):
        profiles = physics_store.current_plan(ctx.episode)["shots"]
        field = {"compile": "generation_hash", "animatic": "animatic_hash"}.get(stage, "inspection_hash")
        payload.append({sid: p[field] for sid, p in profiles.items()})
    return hashlib.sha256(ledger.encode(ctx.episode, payload).encode("utf-8")).hexdigest()


def history(ctx: ProductionContext, stage: str | None = None) -> list[dict[str, Any]]:
    sql = "SELECT body FROM inspections WHERE episode=?"
    params: list[Any] = [ctx.episode.name]
    if stage:
        sql += " AND stage=?"
        params.append(stage)
    with ledger.connect(ctx.episode) as db:
        return [ledger.decode(ctx.episode, b) for (b,) in db.execute(sql + " ORDER BY seq", params)]


def record(
    ctx: ProductionContext,
    ticket: dict[str, Any],
    status: str,
    decision: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ep = ctx.episode
    stage = ticket["stage"]
    row = dict(ticket, status=status, decision=decision, at=time.time())
    with ledger.connect(ep) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO inspections(episode,stage,signature,status,body,created) VALUES(?,?,?,?,?,?)",
            (ep.name, stage, row["signature"], status, ledger.encode(ep, row), row["at"]),
        )
        db.execute("DELETE FROM receipts WHERE episode=? AND stage=?", (ep.name, stage))
        if status == "PASS":
            receipt = {k: row[k] for k in ("signature", "files", "id") if k in row}
            if "non_implicit" in row:
                receipt["non_implicit"] = row["non_implicit"]
            if "explicit" in row:
                receipt["explicit"] = row["explicit"]
            db.execute("INSERT INTO receipts VALUES(?,?,?)", (ep.name, stage, ledger.encode(ep, receipt)))
    write(ep / "quality" / (stage + ".json"), row)
    return row


def implicit(ctx: ProductionContext, stage: str) -> list[Path]:
    ep = ctx.episode
    proj = ctx.project
    plan = ctx.plan_path
    files: list[Path] = []
    if stage == "creative" and plan.is_file():
        files.append(plan.resolve())
    if stage == "storyboard":
        files.extend(sorted(f.resolve() for f in (ep / "scenes").glob("scene-*.json")))
    if stage == "compile":
        files.extend(
            p.resolve()
            for p in [
                ep / n
                for n in ("storyboard.json", "continuity.json", "continuity_prompt.txt", "cast.json", "movie_set.json", "props.json")
            ]
            if p.is_file()
        )
        files.extend(
            p.resolve()
            for p in (ep / "production_plan.json", proj / "lore.md", proj / "media_sources.json")
            if p.is_file()
        )
    if stage == "animatic" and (ep / "storyboard-panels/CONFIRMED").is_file():
        files.append((ep / "storyboard-panels/CONFIRMED").resolve())
        manifest = ep / "storyboard-panels/panels.json"
        if manifest.is_file():
            files.append(manifest.resolve())
            files.extend(
                Path(x).resolve() for panel in read(manifest)["panels"] for x in panel.get("images", []) if Path(x).is_file()
            )
    if stage == "assets":
        for name in ("cast.json", "movie_set.json", "props.json"):
            if (ep / name).is_file():
                files.append((ep / name).resolve())
        for folder in (proj, ep):
            for group in ("cast", "movie-set", "props"):
                if (folder / group).is_dir():
                    files.extend(sorted(x.resolve() for x in (folder / group).rglob("*") if x.is_file() and not x.name.startswith(".")))
    if stage in ("compile", "review", "editing"):
        for shot in read(ep / "storyboard.json", {}).get("shots", []):
            if not shot.get("audio_sync"):
                continue
            if stage == "compile":
                try:
                    path = sync_store.resolve_slice(ep, shot["audio_sync"])
                except ValueError:
                    continue
                files.extend(p for p in (path, path.parent / "sync_plan.json") if p.is_file())
                mix = {**read(ep / "audio_plan.json", {}), **read(ep / "mix_plan.json", {})}
                master = Path(mix.get("bgm") or "")
                if master.is_file():
                    files.append(master.resolve())
            if stage == "review":
                files.extend(p for ext in ("mp4", "json", "assessment.json")
                             if (p := ep / "sync_reports" / (shot["id"] + "." + ext)).is_file())
    if stage == "review":
        for name in ("shot_registry.json", "shots_state.json"):
            if (ep / name).is_file():
                files.append((ep / name).resolve())
        for shot in read(ep / "storyboard.json", {}).get("shots", []):
            sid = shot.get("id")
            if not sid:
                continue
            for suffix in (f"{sid}.json", f"{sid}_video_probe.png", f"{sid}_samples.mp4", f"{sid}.assessment.json"):
                cand = ep / "physics_reports" / suffix
                if cand.is_file():
                    files.append(cand.resolve())
    return list(dict.fromkeys(files))


def resolve_files(ctx: ProductionContext, stage: str, row: dict[str, Any]) -> list[Path]:
    base = row.get("non_implicit")
    if base is None:
        return list(dict.fromkeys([*map(Path, row["files"]), *implicit(ctx, stage)]))
    return list(dict.fromkeys([*map(Path, base), *implicit(ctx, stage)]))


def sources(ctx: ProductionContext, stage: str, args: tuple[str, ...]) -> tuple[list[Path], list[Path], list[Path]]:
    ep = ctx.episode
    plan = ctx.plan_path
    q_dir = ep / "quality"
    explicit = [Path(x).resolve(strict=True) for x in args]
    imp = implicit(ctx, stage)
    if stage == "storyboard" and not imp:
        raise ValueError("Missing scene scripts")
    if stage == "compile":
        for name in ("storyboard.json", "continuity.json", "continuity_prompt.txt"):
            if not (ep / name).is_file():
                raise ValueError("Invalid production artifact " + str(ep / name))
    if stage == "delivery":
        by_name = {f.name: f for f in explicit}
        deliv_dir = next((f.parent for f in explicit if f.name in ("final.mp4", "final_clean.mp4")), None)
        if deliv_dir is None:
            deliv_dir = explicit[0].parent if explicit else Path.cwd()
        for name in ("final.mp4", "final_clean.mp4"):
            target = by_name.get(name) or (deliv_dir / name).resolve()
            if not target.is_file():
                raise ValueError("Invalid production artifact " + str(target))
            if target not in explicit:
                explicit.append(target)
    files = list(dict.fromkeys([*explicit, *imp]))
    if not files or (stage != "creative" and files == [plan.resolve()]):
        raise ValueError("Supply stage-specific evidence")
    for file in files:
        if not file.is_file() or not file.stat().st_size or file.name == "production.db" or file.is_relative_to(q_dir):
            raise ValueError("Invalid production artifact " + str(file))
    return files, explicit, imp


def _prior_receipts(ctx: ProductionContext, exclude_stage: str) -> dict[str, Any]:
    with ledger.connect(ctx.episode) as db:
        rows = {
            k: ledger.decode(ctx.episode, v)
            for k, v in db.execute("SELECT stage,data FROM receipts WHERE episode=?", (ctx.episode.name,))
        }
    return {k: v for k, v in rows.items() if k != exclude_stage}


def photo_sequence_warnings(rows, registry):
    """Follow actual storyboard order, including mixed local/video sequences."""
    notes = []
    previous = None
    seconds = 0.
    start = None
    for row in rows:
        sid = row["id"]
        history = registry.get(sid, [])
        item = history[-1] if history and row["method"] != "video" else {}
        method = item.get("method", "")
        if not method.startswith("photo-") and row["method"] != "real_photo_motion":
            previous, seconds = None, 0.
            continue
        report = item.get("motion_info", {}).get("motion_quality")
        if not report:
            notes.append(f"{sid} 缺少照片运镜检测记录，需正常速度连播确认无抖动")
        else:
            notes.extend(f"{sid} {note}" for note in report["warnings"])
        if previous is None:
            start = sid
        if method and previous == method:
            notes.append(f"{sid} 与上一镜同为 {method}，检查能否换景别、改用实拍或缩短")
        duration = float(item.get("duration", row["duration"]))
        if duration > 4:
            notes.append(f"{sid} 单张照片持续 {duration:.2f}s，说明真实视频检索结果或保留依据")
        if seconds <= 6 < seconds + duration:
            notes.append(f"{start} 至 {sid} 照片连续超过 6s，复核节奏与素材多样性")
        seconds += duration
        previous = method
    return notes


def _sync_review_issues(ep: Path, shot: dict[str, Any], video: str | Path) -> list[str]:
    sid = str(shot["id"])
    folder = ep / "sync_reports"
    preview = folder / f"{sid}.mp4"
    report = folder / f"{sid}.json"
    assessment = folder / f"{sid}.assessment.json"
    if not report.is_file() or not preview.is_file():
        return [f"{sid}: run sync-preview {sid}"]
    report_data = read(report, {})
    assessment_data = read(assessment) if assessment.is_file() else None
    return av.validate_sync_assessment(
        sid,
        shot.get("sync"),
        report_data,
        assessment_data,
        video_sha256=sha(video),
        preview_sha256=sha(preview),
        slice_sha256=sha(sync_store.resolve_slice(ep, str(shot["audio_sync"]))),
    )


def checks(
    ctx: ProductionContext,
    stage: str,
    files: list[Path],
    *,
    explicit: list[Path] | None = None,
    shot_rows_fn: ShotRowsProvider | None = None,
    route_resolver_fn: RouteResolver | None = None,
) -> tuple[list[str], list[str]]:
    ep = ctx.episode
    proj = ctx.project
    plan = ctx.plan_path
    warnings: list[str] = []
    issues: list[str] = []

    for f in files:
        if f.suffix in (".md", ".txt", ".json", ".srt"):
            text = f.read_text(encoding="utf-8").strip()
            if not text:
                issues.append("Empty artifact " + f.name)
            elif f.suffix in (".md", ".txt") and len(text) < 5:
                issues.append("Placeholder text artifact " + f.name)
        if f.suffix == ".json":
            read(f)

    if explicit:
        reusable = lambda p: p.suffix.lower() in SHARED_EXTS or p.name in SHARED_NAMES or p.resolve() == plan.resolve()
        strict_explicit = [p.resolve() for p in explicit if not reusable(p)]
        if strict_explicit:
            for other_stage, rec in _prior_receipts(ctx, stage).items():
                other_exp = [Path(x).resolve() for x in rec.get("explicit", []) if not reusable(Path(x))]
                if other_exp and set(strict_explicit) == set(other_exp):
                    issues.append(f"Duplicate artifact reused from {other_stage}: {strict_explicit[0].name}")

    if stage in ("creative", "script", "storyboard", "compile"):
        issues.extend(_rejected_user_overrides())

    if stage in EXTERNAL_CREATIVE_STAGES and route_resolver_fn is not None:
        route = route_resolver_fn(stage)
        ignored = route.get("ignored_project_override")
        if ignored:
            warnings.append(
                f"Stage '{stage}': ignored project override '{ignored}' because global providers.json pins "
                f"'{route.get('provider')}:{route.get('model') or route.get('profile')}'"
            )
        if route.get("delegate") == "unresolved":
            issues.append(
                f"Stage '{stage}' has unresolved model route ({route.get('error') or route.get('profile')})"
            )
        elif route.get("delegate") == "external" and not _has_matching_external_call(ep, stage, route):
            target_label = f"{route.get('provider')}:{route.get('model') or route.get('profile')}"
            issues.append(
                f"Stage '{stage}' is routed to external model {target_label} (source={route.get('source')}), "
                f"but no matching successful call was recorded in logs/model_calls.jsonl. "
                f"Run `viral {ctx.project.name} run {stage} <request.json>` before finishing {stage}."
            )

    if stage == "assets":
        errors, notes, _ = check_project(proj, episode=ep.name, stage="compile")
        issues.extend(errors)
        warnings.extend(notes)

    if stage == "storyboard":
        seen: set[str] = set()
        for scene in sorted((ep / "scenes").glob("scene-*.json")):
            shots = read(scene).get("shots", [])
            if not shots:
                issues.append("No shots in " + scene.name)
            for shot in shots:
                sid = shot.get("id")
                if not sid or sid in seen or not str(shot.get("prompt", "")).strip() or float(shot.get("duration", 0)) <= 0:
                    issues.append(f"{sid} invalid shot in {scene.name}")
                if sid:
                    seen.add(sid)

    if stage == "compile":
        asset_errors, asset_notes, _ = check_project(proj, episode=ep.name, stage="compile")
        issues.extend(asset_errors)
        state = ledger.restore(ep / "production_state.json")
        if state.get("inputs") != project_inputs(proj, ep):
            issues.append("Source changed. Recompile")
        data = read(ep / "continuity.json")
        warnings = list(dict.fromkeys([*asset_notes, *data.get("warnings", [])]))
        if data.get("storyboard") != sha(ep / "storyboard.json"):
            issues.append("Stale continuity report, recompile")
        if data.get("status") == "PENDING":
            warnings.append("宿主须逐镜阅读 continuity_prompt.txt，把时空与行为的复核依据写入本条回复")
        if data["status"] == "ERROR":
            raise ValueError("Continuity service failed. Run compile for host review or retry compile --with-continuity")
        if data["status"] == "REWORK":
            issues.extend(data["issues"] or ["Continuity rejected"])
        if data["status"] not in ("PASS", "PENDING", "REWORK"):
            raise ValueError("Invalid continuity report")
        # Audio-sync & continuous-soundtrack consistency checks
        sb_data = read(ep / "storyboard.json", {})
        mix_data = {**read(ep / "audio_plan.json", {}), **read(ep / "mix_plan.json", {})}
        sync_store.verify_sync_plan(ep, sb_data["shots"], mix_data)
        physics_plan = physics_store.current_plan(ep, sb_data)
        if read(ep / "physics_plan.json") != physics_plan:
            issues.append("Stale or missing physics plan; compile first")
        profiles = physics_plan["shots"]
        for sh in sb_data["shots"]:
            sync_store.load_voice_profile(proj, sh)
            if sh.get("audio_sync"):
                path = sync_store.resolve_slice(ep, sh["audio_sync"])
                if abs(probe_duration(path) - float(sh["duration"])) > 1 / av.FPS:
                    issues.append(f"{sh['id']}: driving audio duration differs by over one frame")
                if not sh.get("sync") or sh["sync"].get("precision") == "reference":
                    warnings.append(f"{sh['id']}: reference only, verify actual synchronization manually")
            elif mix_data.get("replace_clip_audio") and not sh.get("sync"):
                warnings.append(f"{sh['id']}: specify sync type or explain why no driving slice is needed")
            for w in profiles[sh["id"]]["contract_warnings"]:
                if w not in warnings:
                    warnings.append(w)
        if route_resolver_fn is not None:
            for cap in ("video", "image", "edit", "speech", "continuity"):
                r_info = route_resolver_fn(cap)
                ignored = r_info.get("ignored_project_override")
                if ignored:
                    warnings.append(
                        f"Capability '{cap}': ignored project override '{ignored}' because global providers.json pins "
                        f"'{r_info.get('provider')}:{r_info.get('model') or r_info.get('profile')}'"
                    )

    if stage in ("animatic", "render", "review"):
        if shot_rows_fn is None:
            raise ValueError("Missing shot status provider for inspection")
        shot_rows = shot_rows_fn(ctx)
        sb_cur = read(ep / "storyboard.json", {})
        profiles = physics_store.current_plan(ep, sb_cur)["shots"]
        if stage == "review":
            winners = {r["id"]: r for r in shot_rows}
            for shot in sb_cur.get("shots", []):
                row = winners.get(shot["id"], {})
                if row.get("status") == "ACCEPT":
                    if shot.get("audio_sync"):
                        issues.extend(_sync_review_issues(ep, shot, row["path"]))
                    issues.extend(physics_store.strict_review_issues(ep, shot, row["path"], profiles[shot["id"]]))
                warnings.extend(physics.plan_warnings(profiles[shot["id"]], "review"))
            warnings.extend(photo_sequence_warnings(shot_rows, ledger.artifacts(ep / "shot_registry.json")))
        targets = [r["id"] for r in shot_rows if r["method"] == "video" and r["status"] != "ACCEPT"]
        if stage == "animatic":
            for shot in sb_cur.get("shots", []):
                warnings.extend(physics.plan_warnings(profiles[shot["id"]], "animatic"))
            if targets and not approval.ready(ep, targets):
                issues.append("Unapproved panels " + str(targets))
        if stage in ("render", "review"):
            for row in shot_rows:
                allowed = ("ACCEPT", "RETRY_REVIEW") if stage == "render" else ("ACCEPT",)
                if row["status"] not in allowed:
                    issues.append(row["id"] + " " + row["status"])
                if row["status"] == "ACCEPT":
                    files.append(Path(row["path"]).resolve())

    if stage == "timeline":
        tf = next((f for f in files if f.name == "timeline.json"), Path("timeline.json"))
        timeline = read(tf, {})
        shots = timeline.get("shots", [])
        if not shots:
            issues.append("Missing timeline shots")
        else:
            files.append(tf.resolve())
            expected = [s["id"] for s in read(ep / "storyboard.json")["shots"]]
            if [s["shot"] for s in shots] != expected:
                issues.append("Timeline does not match storyboard order")
            last = 0.0
            for item in shots:
                if not 0 <= item["start"] <= last + 0.05 or not item["start"] < item["end"] or item["end"] <= last:
                    issues.append("Invalid cut " + item["shot"])
                last = item["end"]
            if abs(last - timeline["duration"]) > 0.15:
                issues.append("Timeline duration drift")
            for seg in timeline.get("segments", []):
                if seg.get("shot") not in expected or not 0 <= seg["s"] < seg["e"] <= timeline["duration"] + 0.03:
                    issues.append("Check speech cue " + str(seg.get("id")))

    if stage in ("editing", "quality"):
        shots = read(ep / "storyboard.json", {}).get("shots", [])
        mix = {**read(ep / "audio_plan.json", {}), **read(ep / "mix_plan.json", {})}
        expected = sync_store.verify_sync_plan(ep, shots, mix)
        if expected and stage == "editing":
            for master in [x for x in files if x.suffix.lower() in SHARED_EXTS]:
                sidecar = master.with_suffix(".shots.json")
                av.check_clock(expected, read(sidecar))
                files.append(sidecar)
        if not any(f.suffix.lower() in SHARED_EXTS for f in files):
            issues.append("Supply the current video master")
        else:
            for f in files:
                if f.suffix.lower() in SHARED_EXTS:
                    meta = probe_video(f)
                    if expected and abs(meta["duration"] * av.FPS - max(x["end_frame"] for x in expected.values())) > 1.0001:
                        issues.append(f"Duration differs from sync clock: {f.name}")
                    if not meta["audio"]:
                        issues.append("Missing master audio stream")
                    elif meta["av_drift_s"] is None or meta["av_start_delta_s"] is None:
                        issues.append(f"UNKNOWN stream timing: {f.name}")
                    elif meta["av_start_delta_s"] > 1 / av.FPS:
                        issues.append(f"Start PTS mismatch: {f.name}")
                    elif meta["av_drift_s"] > 0.08:
                        issues.append(
                            f"Master A/V duration drift ({meta['av_drift_s']:.3f}s > 0.08s) in {f.name}; re-stitch with aligned A/V streams"
                        )

    if stage == "subtitle" and resolve(read(plan))["subtitle"]["renderer"] != "none":
        cues = next((f for f in files if f.name == "speech.srt"), Path("speech.srt")).resolve()
        if not cues.is_file() or not cues.read_text(encoding="utf-8").strip():
            issues.append("Missing captions")
        else:
            files.append(cues)

    if stage == "delivery":
        by_name = {f.name: f for f in files}
        for name in ("final.mp4", "final_clean.mp4"):
            target = by_name.get(name, Path(name))
            verify_delivery_mp4(target, plan)

    return warnings, issues


def _rework_state(previous: list[dict[str, Any]]) -> tuple[int, str | None]:
    tail: list[dict[str, Any]] = []
    for row in previous:
        if row.get("status") == "PASS":
            tail = []
        else:
            tail.append(row)
    reworks = sum(1 for row in tail if row.get("status") in ("REWORK", "ESCALATED"))
    rev_id = next((row.get("revision_id") for row in tail if row.get("revision_id")), None)
    return reworks, rev_id


def open_gate(
    ctx: ProductionContext,
    stage: str,
    args: tuple[str, ...],
    graph: dict[str, list[str]],
    progress_fn: Callable[[], dict[str, dict[str, Any]]],
    *,
    shot_rows_fn: ShotRowsProvider | None = None,
    route_resolver_fn: RouteResolver | None = None,
) -> dict[str, Any]:
    ep = ctx.episode
    if stage not in graph:
        raise ValueError("Unknown workflow stage")
    files, explicit, imp = sources(ctx, stage, args)
    current = progress_fn()
    if current[stage]["status"] == "BLOCKED":
        raise ValueError("Unfinished prerequisite")
    initial = signature(ctx, stage, graph[stage], current, files)
    initial_files = files.copy()
    try:
        warnings, issues = checks(
            ctx,
            stage,
            files,
            explicit=explicit,
            shot_rows_fn=shot_rows_fn,
            route_resolver_fn=route_resolver_fn,
        )
    except Exception as exc:
        warnings, issues = [], [str(exc)]
        state = "ERROR"
    else:
        state = "REWORK" if issues else "PENDING"

    files = list(dict.fromkeys(files))
    imp_set = set(imp)
    non_implicit = [str(f) for f in files if f not in imp_set]

    with lock(ep / "workflow"):
        current = progress_fn()
        if current[stage]["status"] == "BLOCKED" or initial != signature(ctx, stage, graph[stage], current, initial_files):
            raise ValueError("Prerequisite changed during inspection")
        sig = signature(ctx, stage, graph[stage], current, files)
        previous = history(ctx, stage)
        last = previous[-1] if previous else {}
        if last.get("signature") == sig and last["status"] == "PASS" and current[stage]["status"] != "DONE":
            last = {}
        if (
            last.get("signature") == sig
            and (
                (last["status"] == state and last.get("issues", []) == issues and last.get("warnings", []) == warnings)
                or (last["status"] == "PASS" and state == "PENDING")
                or (last["status"] == "ESCALATED" and state == "REWORK")
            )
        ):
            return last
        prior_reworks, rev_id = _rework_state(previous)
        attempt = prior_reworks + 1
        if state == "REWORK" and attempt > LIMIT:
            state = "ESCALATED"
        if state in ("REWORK", "ESCALATED") and not rev_id:
            rev_id = uuid.uuid4().hex
        ticket: dict[str, Any] = dict(
            id=uuid.uuid4().hex,
            stage=stage,
            signature=sig,
            files=list(map(str, files)),
            explicit=list(map(str, explicit)),
            non_implicit=non_implicit,
            criteria=criteria(ctx, stage),
            warnings=warnings,
            issues=issues,
            attempt=attempt,
        )
        if rev_id:
            ticket["revision_id"] = rev_id
        if state in ("REWORK", "ERROR", "ESCALATED"):
            ticket["next"] = {
                "stage": stage,
                "action": "repair and inspect again" if state == "REWORK" else "diagnose before proceeding",
                "targets": issues,
            }
        if stage == "compile":
            ticket["continuity"] = read(ep / "continuity.json").get("status")
        return record(ctx, ticket, state)


def _valid_evidence(text: Any) -> bool:
    if not isinstance(text, str):
        return False
    s = text.strip()
    if len(s) < 5:
        return False
    compact = "".join(s.split())
    if len(set(compact)) < 2:
        return False
    if compact.isascii() and len(set(compact.lower())) < 3:
        return False
    return True


def decide(
    ctx: ProductionContext,
    stage: str,
    result: dict[str, Any],
    graph: dict[str, list[str]],
    progress_fn: Callable[[], dict[str, dict[str, Any]]],
) -> dict[str, Any]:
    with lock(ctx.episode / "workflow"):
        rows = history(ctx, stage)
        if not rows or rows[-1]["status"] != "PENDING":
            raise ValueError("No pending inspection")
        ticket = rows[-1]
        current = progress_fn()
        if (
            result.get("id") != ticket["id"]
            or current[stage]["status"] == "BLOCKED"
            or signature(ctx, stage, graph[stage], current, list(map(Path, ticket["files"]))) != ticket["signature"]
        ):
            raise ValueError("Stale inspection. Inspect current artifacts again")
        evidence = result.get("evidence", {})
        if not isinstance(evidence, dict) or any(not _valid_evidence(evidence.get(k)) for k in ticket["criteria"]):
            raise ValueError("Provide concrete evidence for each criterion")
        if len(ticket["criteria"]) >= 2 and len({evidence[k].strip() for k in ticket["criteria"]}) == 1:
            raise ValueError("Provide distinct evidence for each criterion")
        verdict = result.get("verdict")
        if verdict not in ("PASS", "REWORK"):
            raise ValueError("Invalid verdict")
        if ticket["warnings"] and (
            not isinstance(result.get("responses"), list)
            or len(result["responses"]) != len(ticket["warnings"])
            or any(not _valid_evidence(s) for s in result["responses"])
        ):
            raise ValueError("Address each warning")
        if verdict == "REWORK":
            fixes = result.get("fixes")
            if (
                not isinstance(fixes, list)
                or not fixes
                or any(
                    not isinstance(x, dict)
                    or any(not isinstance(x.get(k), str) or not x[k].strip() for k in ("target", "problem", "change"))
                    for x in fixes
                )
            ):
                raise ValueError("Specify target, problem and change")
            if not ticket.get("revision_id"):
                ticket["revision_id"] = uuid.uuid4().hex
            if ticket["attempt"] > LIMIT:
                verdict = "ESCALATED"
            ticket["next"] = dict(
                stage=stage,
                targets=fixes,
                action="repair sources and inspect again" if verdict == "REWORK" else "stop automatic edits",
            )
        elif result.get("fixes"):
            raise ValueError("Cannot pass unresolved fixes")
        return record(ctx, ticket, verdict, result)


def cycle(
    ctx: ProductionContext,
    stage: str,
    args: tuple[str, ...],
    graph: dict[str, list[str]],
    progress_fn: Callable[[], dict[str, dict[str, Any]]],
    *,
    assessment: dict[str, Any] | None = None,
    shot_rows_fn: ShotRowsProvider | None = None,
    route_resolver_fn: RouteResolver | None = None,
) -> dict[str, Any]:
    """Open one ticket and only decide it with an explicit host assessment."""
    ticket = open_gate(
        ctx, stage, args, graph, progress_fn,
        shot_rows_fn=shot_rows_fn, route_resolver_fn=route_resolver_fn,
    )
    if ticket["status"] != "PENDING" or assessment is None:
        return ticket
    payload = dict(assessment)
    if not payload.get("id"):
        payload["id"] = ticket["id"]
    warns = ticket.get("warnings") or []
    resps = payload.get("responses")
    if warns and (not isinstance(resps, list) or len(resps) != len(warns) or any(not _valid_evidence(s) for s in resps)):
        return dict(ticket, hint="Unaddressed warnings surfaced during finish; review warnings and submit via assess")
    return decide(ctx, stage, payload, graph, progress_fn)
