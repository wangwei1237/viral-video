"""Shot compilation, render state machine, candidate evaluation, recovery, and audio prep."""
from __future__ import annotations

from viral_video.storage import ledger, sync_store, physics_store

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable

from viral_video import adapters
from viral_video.application import compiler, executor
from viral_video.core import settings as runtime_settings
from viral_video.core.context import ProductionContext, sync_routing_env
from viral_video.core.version import COMPILER_VERSION, VERSION
from viral_video.creation import storyboard as sb_creation
from viral_video.domain.plan import mode, video_spec
from viral_video.domain.storyboard import Storyboard
from viral_video.domain.style import resolve
from viral_video.media.engine import load_audio_plan
from viral_video.media.ffmpeg_helpers import probe_duration
from viral_video.media.stitch import stitch_episode
from viral_video.quality import approval
from viral_video.quality.asset_check import check_project
from viral_video.storage.registry import lock, project_inputs, read, review, sha, valid, write

VALID_LOCAL_ROUTES = frozenset({"local", "real_video", "real_photo_motion", "user_clip", "motion_graphics", "composite"})


def capabilities() -> dict[str, Any]:
    return dict(root=str(runtime_settings.SKILL_ROOT), version=VERSION, providers=adapters.catalog())


def _digest(x: Any) -> str:
    return hashlib.sha256(json.dumps(x, sort_keys=True).encode("utf-8")).hexdigest()


def _asset_gate(ctx: ProductionContext, stage: str) -> None:
    errors, warnings, _ = check_project(ctx.project, episode=ctx.episode.name, stage=stage)
    for w in warnings:
        print(w, file=sys.stderr)
    if errors:
        raise ValueError("\n".join(errors))


def _run_continuity_service(ep_dir: Path, prompt: str, lint_warnings: list[str], *, delegated: bool) -> None:
    report: dict[str, Any] = dict(
        status="PENDING",
        storyboard=sha(ep_dir / "storyboard.json"),
        warnings=lint_warnings,
        issues=[],
    )
    if not delegated:
        write(ep_dir / "continuity.json", report)
        return
    if adapters.service("continuity") == "agent":
        raise ValueError("--with-continuity requires a configured external continuity service (current continuity route is 'agent')")
    try:
        response = adapters.execute_service("continuity", {"prompt": prompt})
        if not response.get("delegate"):
            text = response["text"].strip()
            if text.startswith("{"):
                text = json.loads(text)["choices"][0]["message"]["content"].strip()
            if text in ("OK", "无", "没有问题"):
                report["status"] = "PASS"
            elif text and all(re.search(r"S[0-9]+-[0-9]+", s) for s in text.splitlines() if s.strip()):
                report.update(status="REWORK", issues=text.splitlines())
            else:
                raise ValueError("Unrecognized continuity response")
    except Exception as exc:
        report.update(status="ERROR", error=type(exc).__name__)
    write(ep_dir / "continuity.json", report)


def _evaluate_shots(
    ctx: ProductionContext,
    p: dict[str, Any],
    spec: dict[str, Any],
    plan: dict[str, Any],
    st: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    ep = ctx.episode
    compiled = ep / "storyboard.json"
    _asset_gate(ctx, "render")
    if (
        st.get("inputs") != project_inputs(ctx.project, ep)
        or not compiled.is_file()
        or st.get("storyboard") != sha(compiled)
        or st.get("compiler") != COMPILER_VERSION
    ):
        raise ValueError("Stale or missing compile fingerprint; compile first")

    sb = read(compiled)
    physics_plan = physics_store.current_plan(ep, sb)
    if read(ep / "physics_plan.json") != physics_plan:
        raise ValueError("Stale or missing physics plan; compile first")
    local = ledger.artifacts(ep / "shot_registry.json")
    native = ledger.artifacts(ep / "shots_state.json")
    routing = dict(plan.get("routes", {}))
    choices = plan.get("models", {})
    jobs = st.setdefault("jobs", {})
    by_shot = {x["id"]: x for x in sb["shots"]}
    if set(choices) - set(by_shot):
        raise ValueError("Unknown model target")

    rows: list[dict[str, Any]] = []
    previous: dict[str, Any] | None = None
    for shot in sb["shots"]:
        sid = valid(shot["id"])
        if any(r["id"] == sid for r in rows):
            raise ValueError("Duplicate " + sid)
        method = routing.get(sid, "local" if sid in local else "video")
        row: dict[str, Any] = dict(id=sid, method=method, role=shot.get("role"), duration=shot["duration"])
        requirements = sorted(set(plan.get("requirements", {}).get(sid, [])))
        scene = next((x for x in sb["scenes"] if x["id"] == shot["scene"]), None)

        if method != "video":
            if method not in VALID_LOCAL_ROUTES:
                raise ValueError("Unknown route " + method)
            item = local.get(sid, [None])[-1]
            row["status"] = "MISSING"
            if item:
                if sha(item["path"]) != item["sha256"]:
                    raise ValueError("Modified clip " + sid)
                binding = _digest([shot, scene, method, requirements, item["sha256"], spec["ratio"], spec["resolution"]])
                verdict = item["review"]["verdict"]
                if verdict == "ACCEPT" and item["review"].get("binding") != binding:
                    verdict = "STALE"
                row.update(path=item["path"], status=verdict, version=item["version"], binding=binding)
            row["key"] = item["sha256"] if item else None
        else:
            entry = native.get(sid, {})
            version = entry.get("winner_version")
            path = ep / "clips" / (sid + ".mp4")
            attempt = next((a for a in entry.get("attempts", []) if a.get("version") == version), {})
            job = jobs.get(sid, {})
            chain = bool(previous and shot.get("use_prev_last_frame_as_first"))
            if chain and previous is not None:
                row["predecessor"] = previous["id"]
            refs: dict[str, str] = {}
            extra_audio_sync = [shot["audio_sync"]] if isinstance(shot.get("audio_sync"), str) and shot["audio_sync"].strip() else []
            for key, values in (("ref_videos", shot.get("ref_videos", [])), ("ref_audios", shot.get("ref_audios", [])), ("audio_sync", extra_audio_sync)):
                for name in values or []:
                    for base in (ep, ctx.project, Path.cwd()):
                        f = base / name
                        if f.is_file():
                            refs[name] = sha(f)
                            break
            assets = {
                k: v
                for k, v in st["inputs"].items()
                if k.split("/")[0] in ("cast", "movie-set", "props") or "/cast/" in k or "/props/" in k or "/movie-set/" in k
            }
            for key in ("cast.json", "movie_set.json", "props.json"):
                assets[key] = st["inputs"].get(ep.name + "/" + key)
            panel = ep / "storyboard-panels"
            if panel.is_dir():
                for f in panel.rglob("*"):
                    if f.is_file() and sid in f.name:
                        assets[str(f.relative_to(ep))] = sha(f)

            row["model"] = adapters.resolve_video_target(
                shot_choice=choices.get(sid),
                project_video=plan.get("video"),
            )
            row["kind"] = plan.get("kinds", {}).get(sid, "r2v")
            if row["kind"] not in ("t2v", "i2v", "r2v"):
                raise ValueError("Unsupported kind")
            if row["kind"] != "r2v" and (shot.get("ref_videos") or shot.get("ref_audios") or shot.get("audio_sync")):
                raise ValueError("Reference media requires r2v")
            if job.get("task"):
                _, phase, remote, _ = ledger.task(ep, job["task"])
                row.update(task=job["task"], phase=phase, remote_id=remote)
            row["rendered_by"] = job.get("model") or attempt.get("provider")
            profile = physics_plan["shots"][sid]
            fingerprint = _digest(
                [
                    requirements,
                    *([profile["generation_hash"]] if profile["guardrails"] else []),
                    row["model"],
                    row["kind"],
                    shot,
                    scene,
                    spec["ratio"],
                    spec["resolution"],
                    assets,
                    refs,
                    previous["key"] if (chain and previous is not None) else None,
                ]
            )
            row.update(key=fingerprint, path=str(path), version=version, attempts=len(entry.get("attempts", [])))
            known = job.get("key") == fingerprint
            if job.get("pending"):
                status = "UNRESOLVED"
            elif job.get("failed"):
                status = "FAILED"
            elif job.get("needs_review"):
                status = "RETRY_REVIEW"
            elif version and not known:
                status = "UNTRACKED" if not job else "STALE"
            elif version and path.is_file() and job.get("winner_hash") != sha(path):
                status = "STALE"
            elif version and path.is_file() and (attempt.get("review") or {}).get("verdict") == "ACCEPT":
                status = "ACCEPT"
            elif version:
                status = "CHECK_WINNER"
            elif entry.get("attempts"):
                status = "RETRY_REVIEW"
            else:
                status = "NEW"
            row["status"] = status
            row["input"] = fingerprint

        row["scene"] = shot["scene"]
        rows.append(row)
        previous = row

    by_id = {r["id"]: r for r in rows}
    if not rows or (set(routing) | set(plan.get("kinds", {})) | set(plan.get("requirements", {}))) - set(by_id):
        raise ValueError("Invalid routing IDs")
    return sb, native, rows, by_id


def _build_report(ep: Path, st: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    log = ep / "logs/model_calls.jsonl"
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    kinds: dict[str, int] = {}
    records: list[dict[str, Any]] = []
    for line in lines:
        try:
            rec = json.loads(line)
            if isinstance(rec, dict):
                records.append(rec)
                kind = rec.get("kind") or "unspecified"
            else:
                kind = "unspecified"
        except ValueError:
            kind = "unparsed"
        kinds[kind] = kinds.get(kind, 0) + 1
    cost_summary = adapters.summarize_costs(records)
    report = dict(
        shots=rows,
        events=ledger.events(ep),
        model_log_lines=len(lines),
        calls_by_kind=kinds,
        fees=cost_summary["totals"] if records else None,
        cost_summary=cost_summary,
        reserved_seconds=sum(x["seconds"] for x in st.get("submissions", [])),
        ai_seconds_due=sum(r["duration"] for r in rows if r["status"] == "NEW"),
    )
    write(ep / "production_report.json", report)
    return report


def compute_shot_rows(ctx: ProductionContext) -> list[dict[str, Any]]:
    """In-process shot status evaluator passed into quality inspection (replaces recursive CLI subprocess)."""
    state_file = ctx.episode / "production_state.json"
    with lock(state_file):
        p = read(ctx.plan_path)
        spec = video_spec(p)
        resolve(p)
        plan = read(ctx.episode / "production_plan.json", {})
        sync_routing_env(ctx)
        st = ledger.restore(state_file)
        _, _, rows, _ = _evaluate_shots(ctx, p, spec, plan, st)
        _build_report(ctx.episode, st, rows)
        return rows


def _ensure_narration_cache(ctx: ProductionContext, sb: Storyboard, existing_voices: dict[str, str], *, synthesize: bool) -> dict[str, Path]:
    ep = ctx.episode
    key = adapters.service("speech")
    base_opts = adapters.narration_defaults(key)
    style = read(ctx.plan_path).get("style_id", "custom")
    profiles = read(runtime_settings.preferences_file(), {})
    profile = profiles.get("voices", {}).get(style, {}).get(key, {})
    base_opts.update({k: profile[k] for k in ("voice", "rate", "model") if k in profile})
    if sb.narrator_voice:
        base_opts["voice"] = sb.narrator_voice

    cache_dir = ep / "speech-cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_map: dict[str, Path] = {}
    for shot in sb.shots:
        if shot.role != "narration" or shot.id in existing_voices:
            continue
        if not (shot.narration_text or "").strip():
            raise ValueError("Missing narration text")
        opts = dict(base_opts)
        if shot.narrator_voice:
            opts["voice"] = shot.narrator_voice
        token = hashlib.sha256(json.dumps([key, opts, shot.narration_text], sort_keys=True).encode("utf-8")).hexdigest()
        cached = cache_dir / f"{token}.wav"
        if not cached.exists():
            if not synthesize:
                raise ValueError(f"Missing narration for {shot.id}. Supply voice_plan.json or explicitly use stitch --synthesize-missing")
            with tempfile.NamedTemporaryFile(dir=cache_dir, suffix=".wav", delete=False) as tf:
                tmp_wav = Path(tf.name)
            tmp_wav.unlink(missing_ok=True)
            try:
                adapters.execute_service("speech", dict(text=shot.narration_text, output=str(tmp_wav), **opts))
                if not tmp_wav.is_file() or probe_duration(tmp_wav) <= 0:
                    raise ValueError("Empty narration")
                tmp_wav.replace(cached)
            finally:
                tmp_wav.unlink(missing_ok=True)
        out_map[shot.id] = cached
    return out_map


def execute_action(
    ctx: ProductionContext,
    action: str,
    argv: list[str],
    *,
    check_render_ready: Callable[[], None] | None = None,
    check_stitch_ready: Callable[[bool], None] | None = None,
) -> dict[str, Any]:
    if action == "capabilities":
        return capabilities()

    ep = ctx.episode
    state_file = ep / "production_state.json"
    compiled = ep / "storyboard.json"

    with lock(state_file):
        if action == "review":
            valid(argv[0])
        p = read(ctx.plan_path)
        spec = video_spec(p)
        resolve(p)
        plan = read(ep / "production_plan.json", {})
        sync_routing_env(ctx)
        st = ledger.restore(state_file)
        jobs = st.setdefault("jobs", {})

        if action == "select":
            sid, name = argv
            valid(sid)
            if name != "auto":
                adapters.resolve("video", name, check=False)
            if not compiled.exists() or sid not in {x["id"] for x in read(compiled)["shots"]}:
                raise ValueError("Compile and choose an existing shot")
            if jobs.get(sid, {}).get("pending"):
                raise ValueError("Reconcile unresolved job first")
            plan.setdefault("models", {})[sid] = name
            write(ep / "production_plan.json", plan)
            return dict(shot=sid, model=name, next="compile")

        if action == "compile":
            _asset_gate(ctx, "compile")
            opt = argparse.ArgumentParser(allow_abbrev=False)
            opt.add_argument("--narrator-voice")
            opt.add_argument("--with-continuity", action="store_true")
            c_args = opt.parse_args(argv)
            continuity_svc = adapters.service("continuity") if c_args.with_continuity else "agent"
            if c_args.with_continuity and continuity_svc == "agent":
                raise ValueError("--with-continuity requires a configured external continuity service (current continuity route is 'agent')")
            before = project_inputs(ctx.project, ep)
            if (
                compiled.is_file()
                and read(ep / "continuity.json", {}).get("status") in ("PASS", "PENDING")
                and read(ep / "continuity.json", {}).get("storyboard") == sha(compiled)
                and before == st.get("inputs")
                and st.get("compile_args") == argv
                and st.get("continuity_service", "agent") == continuity_svc
                and sha(compiled) == st.get("storyboard")
                and st.get("compiler") == COMPILER_VERSION
            ):
                _asset_gate(ctx, "render")
                physics_store.record_plan(ep, read(compiled))
                return dict(reused=str(compiled))

            _, prompt, lint_warnings = sb_creation.compile_scenes(
                ctx,
                mode_name=mode(p),
                ratio=spec["ratio"],
                resolution=spec["resolution"],
                narrator_voice=c_args.narrator_voice,
            )
            physics_store.record_plan(ep, read(compiled))
            _run_continuity_service(ep, prompt, lint_warnings, delegated=c_args.with_continuity)
            if before != project_inputs(ctx.project, ep):
                raise ValueError("Inputs changed during compile")
            _asset_gate(ctx, "render")
            st.update(
                inputs=before,
                storyboard=sha(compiled),
                compile_args=argv,
                continuity_service=continuity_svc,
                compiler=COMPILER_VERSION,
            )
            ledger.commit(state_file, st)
            return dict(compiled=str(compiled), sha256=st["storyboard"])

        if action == "resolve-task":
            sid, reason = argv
            job = jobs[valid(sid)]
            if not reason.strip() or not job.get("pending"):
                raise ValueError("Expected unresolved job and evidence")
            record = ledger.artifacts(ep / "shots_state.json").get(sid, {})
            item = ledger.attempt(ep, sid, job["task"]) or {}
            success = item.get("status") == "SUCCEEDED"
            ok = success and item.get("review", {}).get("verdict") == "ACCEPT"
            if success:
                src = Path(item["video_path"])
                if not item.get("sha256") or sha(src) != item["sha256"]:
                    raise ValueError("Unverified candidate")
                job["candidate"] = item["sha256"]
            if ok:
                if record.get("winner_version") != item["version"]:
                    raise ValueError("Winner mismatch")
                dst = ep / "clips" / (sid + ".mp4")
                tmp = dst.with_suffix(".recovering")
                shutil.copyfile(src, tmp)
                tmp.replace(dst)
                job["winner_hash"] = item["sha256"]
            job.update(failed=not success, pending=False, verification=reason, needs_review=success and not ok)
            ledger.commit(state_file, st)
            return job

        sb, native, rows, by_id = _evaluate_shots(ctx, p, spec, plan, st)
        if action == "model-audit":
            if set(argv) - set(by_id):
                raise ValueError("Unknown shot")
            output = {}
            for sid in argv or list(by_id):
                if by_id[sid]["method"] != "video":
                    output[sid] = dict(local=True)
                    continue
                try:
                    output.update(compiler.compile_batch(ep, sb, plan, by_id, [sid], spec, audit=True))
                except (ValueError, OSError) as error:
                    output[sid] = dict(input_error=str(error))
            try:
                sync_store.verify_sync_plan(ep, sb["shots"], load_audio_plan(ep))
                sync_error = None
            except (OSError, ValueError) as exc:
                sync_error = str(exc)
            return dict(shots=output, sync_error=sync_error, submitted=False, decision_required=True)

        if action == "recover":
            (sid,) = argv
            job = jobs[valid(sid)]
            if not job.get("pending") or job["key"] != by_id[sid].get("input"):
                raise ValueError("No matching unresolved submission")
            task = job["task"]
            frozen, phase, remote, details = ledger.task(ep, task)
            if frozen["input"] != job["key"] or frozen["id"] != sid:
                raise ValueError("Task mismatch")
            entry = native.setdefault(sid, dict(attempts=[]))
            attempts = entry["attempts"]
            last = attempts[-1] if attempts else {}
            if last.get("task") == task and last.get("status") == "SUCCEEDED":
                return execute_action(ctx, "resolve-task", [sid, "Recovered completed local worker"])
            if phase != "SUBMITTED" or not remote:
                raise ValueError("No remote ID. Verify before resolve-task")
            version = max([int(a.get("version") or 0) for a in attempts] + [0]) + 1
            clips = ep / "clips"
            clips.mkdir(exist_ok=True)
            src = clips / f"{sid}-ver{version}.mp4"
            if src.exists():
                raise ValueError("Inspect existing file before recovery")
            adapters.collect_remote(frozen["provider"], remote, src, details)
            attempts.append(
                dict(
                    version=version,
                    task=task,
                    task_id=remote,
                    status="SUCCEEDED",
                    provider=job["model"],
                    prompt=frozen["prompt"],
                    sha256=sha(src),
                    video_path=str(src),
                    review=dict(verdict="PENDING"),
                )
            )
            job.update(pending=False, failed=False, needs_review=True, candidate=sha(src))
            ledger.commit(state_file, st, candidates=native)
            return dict(shot=sid, version=version, review="PENDING", submitted=False)

        if action == "review":
            sid, v, score, note = argv
            if "binding" not in by_id[sid]:
                raise ValueError("No local candidate")
            return review(ep, sid, int(v), float(score), note, by_id[sid]["binding"])

        if action == "judge":
            sid, version, score, note = argv
            row = by_id[sid]
            entry = native[sid]
            job = jobs[sid]
            attempt = next(a for a in entry["attempts"] if a.get("task") == job["task"] and a.get("version") == int(version))
            if (
                row["status"] != "RETRY_REVIEW"
                or job.get("key") != row["input"]
                or attempt.get("status") != "SUCCEEDED"
                or attempt.get("version") != int(version)
            ):
                raise ValueError("Stale or invalid candidate")
            src = ep / "clips" / f"{sid}-ver{int(version)}.mp4"
            if job.get("candidate") != sha(src):
                raise ValueError("Changed candidate")
            if (attempt.get("review") or {}).get("verdict") == "REJECT":
                raise ValueError("Rejected attempt requires a rewrite")
            review_result = adapters.validate_review(dict(score=score, critique=note))
            attempt["review"] = review_result
            write(ep / "reviews" / f"{sid}-ver{int(version)}.json", review_result)
            if review_result["verdict"] == "ACCEPT":
                dst = ep / "clips" / f"{sid}.mp4"
                tmp = dst.with_suffix(".promoting")
                shutil.copyfile(src, tmp)
                tmp.replace(dst)
                entry.update(winner_version=int(version), winner_path=str(dst))
                job.update(winner_hash=sha(dst), needs_review=False)
            ledger.commit(state_file, st, candidates=native)
            return review_result

        if action == "adopt":
            sid, reason = argv
            row = by_id[sid]
            if row["status"] not in ("UNTRACKED", "STALE") or not reason.strip():
                raise ValueError("Review existing winner and supply evidence")
            entry = native[sid]
            winner = next((a for a in entry.get("attempts", []) if a.get("version") == row["version"]), {})
            if (winner.get("review") or {}).get("verdict") != "ACCEPT":
                raise ValueError("Winner lacks an accepted review")
            jobs[sid] = dict(key=row["input"], adopted=reason, count=row["attempts"], winner_hash=sha(row["path"]))
            ledger.commit(state_file, st)
            return jobs[sid]

        report = _build_report(ep, st, rows)
        if action == "status":
            return report

        if action == "sync-preview":
            from viral_video.media.engine import sync_preview
            sid, = argv
            row = by_id[valid(sid)]
            if row["status"] != "ACCEPT":
                raise ValueError("Select an accepted candidate before sync review")
            sync_store.verify_sync_plan(ep, sb["shots"], load_audio_plan(ep))
            shot = next(s for s in sb["shots"] if s["id"] == sid)
            if not shot.get("audio_sync"):
                raise ValueError("No driving slice")
            return sync_preview(ep, shot, Path(row["path"]))

        if action == "stitch":
            bad = [r["id"] for r in rows if r["status"] != "ACCEPT"]
            if bad:
                raise ValueError("Missing or unreviewed clips: " + str(bad))
            audio = load_audio_plan(ep)
            if not set(audio.get("voices", {})) <= set(by_id):
                raise ValueError("Unknown voice target")
            needs_auto_speech = not audio.get("replace_clip_audio") and any(r["role"] == "narration" and r["id"] not in audio.get("voices", {}) for r in rows)
            if check_stitch_ready is not None:
                check_stitch_ready(needs_auto_speech)
            s_opt = argparse.ArgumentParser(allow_abbrev=False)
            s_opt.add_argument("--crossfade", type=float, default=0.0)
            s_opt.add_argument("--out", type=Path, default=None)
            s_opt.add_argument("--synthesize-missing", action="store_true")
            s_args = s_opt.parse_args(argv)
            sync_store.verify_sync_plan(ep, sb["shots"], audio, s_args.crossfade)
            sb_obj = Storyboard.model_validate(sb)
            precomputed = {}
            if needs_auto_speech:
                precomputed = _ensure_narration_cache(
                    ctx, sb_obj, audio.get("voices", {}), synthesize=s_args.synthesize_missing,
                )
            stitch_episode(ctx, crossfade=s_args.crossfade, out_path=s_args.out, precomputed_voices=precomputed)
            return {"stitched": True}

        if action != "render":
            raise ValueError(f"Unknown production action: {action}")
        opt = argparse.ArgumentParser(allow_abbrev=False)
        opt.add_argument("--shot", action="append", default=[])
        opt.add_argument("--concurrency", type=int)
        selection = opt.add_mutually_exclusive_group()
        selection.add_argument("--failed-only", action="store_true")
        selection.add_argument("--rejected-only", action="store_true")
        opt.add_argument("--plan-id")
        opt.add_argument("--with-review", action="store_true")
        opt.add_argument("--dry-run", action="store_true")
        selection.add_argument("--retry", action="store_true")
        args = opt.parse_args(argv)
        if args.retry and not args.shot:
            raise ValueError("Retry requires explicit --shot")
        if set(args.shot) - set(by_id):
            raise ValueError("Unknown shot")

        selected: list[tuple[str, int]] = []
        for r in rows:
            sid = r["id"]
            if args.shot and sid not in args.shot:
                continue
            if r["method"] != "video":
                if sid in args.shot:
                    raise ValueError("Local shot " + sid)
                continue
            if args.failed_only and r["status"] != "FAILED":
                continue
            if args.rejected_only:
                attempts = native.get(sid, {}).get("attempts", [])
                if not attempts or (attempts[-1].get("review") or {}).get("verdict") != "REJECT":
                    continue
            if r["status"] == "UNRESOLVED":
                raise ValueError("Reconcile before retry: " + sid)
            if not (args.retry or args.rejected_only or args.failed_only) and r["status"] != "NEW":
                if sid in args.shot:
                    raise ValueError("Review first; use explicit --retry for " + sid)
                continue
            old = jobs.get(sid, {})
            history = st.setdefault("attempt_counts", {}).setdefault(sid, {})
            if old.get("key") and not old.get("budget_key"):
                history.setdefault(old["key"], old.get("count", 0))
            count = history.get(r["input"], r["attempts"] if not old else 0)
            selected.append((sid, count))

        targets = [sid for sid, _ in selected]
        for sid in targets:
            predecessor = by_id[sid].get("predecessor")
            if predecessor and predecessor not in targets:
                raise ValueError("Split chain before " + sid + " and attach reviewed predecessor frame; recompile")

        missing_panels = bool(targets and not approval.ready(ep, targets))
        if missing_panels and not args.dry_run:
            raise ValueError("Unconfirmed animatic; review storyboard-panels before reserving budget")

        if targets:
            sync_store.verify_sync_plan(ep, sb["shots"], load_audio_plan(ep))
        plans = compiler.compile_batch(ep, sb, plan, by_id, targets, spec, with_review=args.with_review)
        route = {sid: item["provider"] for sid, item in plans.items()}
        for i, (sid, _) in enumerate(selected):
            history = st["attempt_counts"][sid]
            key = by_id[sid]["input"]
            effective = _digest([key, route[sid]])
            old = jobs.get(sid, {})
            if key in history and not old.get("budget_key"):
                history.setdefault(_digest([key, old.get("model") or route[sid]]), history[key])
            count = history.get(effective, by_id[sid]["attempts"] if not old else 0)
            if count >= 2:
                raise ValueError("Attempt budget exhausted: " + sid)
            selected[i] = (sid, count)
            plans[sid]["budget_key"] = effective

        for sid, count in selected:
            plans[sid]["attempt_number"] = count + 1
            plans[sid]["with_review"] = args.with_review
        plan_id = _digest(plans)
        if selected and not args.dry_run and not args.plan_id:
            raise ValueError("Run estimate first and authorize this batch with render --plan-id")
        if args.plan_id and args.plan_id != plan_id:
            raise ValueError("Execution plan changed")
        if plans:
            write(ep / "execution_plan.json", dict(plan_id=plan_id, shots=compiler.summary(plans)))

        seconds = 0
        if selected:
            seconds = sum(by_id[sid]["duration"] for sid, _ in selected)
            if seconds > runtime_settings.long_confirm_s():
                raise ValueError("Batch over duration budget")
            spent = sum(x["seconds"] for x in st.get("submissions", []))
            if spent + seconds > p.get("max_ai_seconds", float("inf")):
                raise ValueError("AI duration budget exceeded")

        concurrency = runtime_settings.max_concurrency() if args.concurrency is None else args.concurrency
        if concurrency < 1:
            raise ValueError("Invalid concurrency")

        if args.dry_run or not selected:
            summary = adapters.routing_summary()
            out_dry: dict[str, Any] = {
                **compiler.estimate(plans, sb, concurrency),
                "plan_id": plan_id,
                "targets": targets,
                "seconds": seconds,
                "reserved_seconds": report["reserved_seconds"],
                "models": route,
                "decisions": {sid: item["decision"] for sid, item in plans.items()},
                "review": {sid: item["review"] for sid, item in plans.items()},
                "submitted": False,
                "needs_animatic": missing_panels,
            }
            if summary["routing_warnings"]:
                out_dry["routing_warnings"] = summary["routing_warnings"]
            return out_dry

        if check_render_ready is not None:
            check_render_ready()

        st.setdefault("submissions", []).append(dict(shots=[s for s, _ in selected], seconds=seconds))
        for sid, count in selected:
            st["attempt_counts"][sid][plans[sid]["budget_key"]] = count + 1
            jobs[sid] = dict(
                budget_key=plans[sid]["budget_key"],
                task=uuid.uuid4().hex,
                model=route[sid],
                key=by_id[sid]["input"],
                count=count + 1,
                pending=True,
                before=by_id[sid]["attempts"],
            )
        ledger.commit(state_file, st, plans)

        skipped = executor.execute(ep, {sid: jobs[sid]["task"] for sid in targets}, concurrency)
        for sid in skipped:
            job = jobs[sid]
            job.update(failed=True, pending=False, verification="Chain stopped before dispatch")
            st["attempt_counts"][sid][job["budget_key"]] -= 1
            job["count"] -= 1
            st["submissions"][-1]["seconds"] -= by_id[sid]["duration"]
            st["submissions"][-1]["shots"].remove(sid)

        result = ledger.artifacts(ep / "shots_state.json")
        for sid, _ in selected:
            item = ledger.attempt(ep, sid, jobs[sid]["task"])
            if item and item["status"] == "SUCCEEDED":
                file_hash = sha(item["video_path"])
                if file_hash != item["sha256"]:
                    raise ValueError("Changed candidate")
                accepted = item["review"]["verdict"] == "ACCEPT"
                if accepted:
                    if result[sid].get("winner_version") != item["version"] or sha(by_id[sid]["path"]) != file_hash:
                        raise ValueError("Winner mismatch. Use recover")
                    jobs[sid]["winner_hash"] = file_hash
                jobs[sid].update(candidate=file_hash, pending=False, needs_review=not accepted)

        ledger.commit(state_file, st)
        if any(jobs[sid]["pending"] for sid in targets):
            raise ValueError("Reconcile incomplete submission before retry")
        if (
            not skipped
            and all(not jobs[sid].get("failed") for sid in targets)
            and all(r["id"] in targets or r["status"] in ("ACCEPT", "RETRY_REVIEW") for r in rows)
        ):
            receipt = ep / "render-result.json"
            write(receipt, {r["id"]: jobs.get(r["id"], {}).get("task") or r["key"] for r in rows})
            return {"submitted": targets, "models": route, "receipt": str(receipt)}
        return {"submitted": targets, "models": route}
