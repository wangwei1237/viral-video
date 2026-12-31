"""Pure world-model physical invariant engine, schema validator, and multi-signal shot profiler.

Tier 4 pure domain leaf:
- Zero filesystem, subprocess, or network imports (`pathlib`, `subprocess`, `urllib` forbidden).
- Zero file I/O calls (`open`, `read_text`, `write_text`, etc. forbidden).
- Parameterized by declarative rule dictionaries loaded from `config/physics_rules.json` (+ user/project overlays).
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any, Mapping, Sequence

DEFAULT_FAMILY_ORDER: tuple[str, ...] = (
    "frame_transform",
    "affordance_mechanics",
    "gravity_support_fluid",
    "rigid_kinematics",
    "optics_field",
    "state_conservation",
)

STRUCTURAL_TRIGGERS = frozenset(
    {
        "actor_with_prop",
        "multi_reference_collision",
        "chain_continuity",
        "shared_prop_across_shots",
        "multi_actor_interaction",
    }
)
AUTHORING_REQUIREMENTS = frozenset({"orientation_spec", "contact_spec", "state_spec"})
VETO_AXES = frozenset({"physics", "proportion", "logic"})
VIEWPOINT_TRANSFORMS = frozenset({"canonical", "reorient_to_actor", "occlude_functional_face"})

# Universal 2D-prior -> 3D-scene coordinate transformation & ergonomics principles
UNIVERSAL_PROP_PRIOR_RULE = (
    "Treat this reference image strictly as a canonical appearance/material prior, NEVER as a 2D screen-space "
    "sticker angle. Transform the object in 3D to match the shot's camera and actor geometry: orient active "
    "functional surfaces toward the user/effector, expose the non-functional back shell when viewed from behind, "
    "and conserve single-instance object permanence and rigid geometry."
)

UNIVERSAL_SET_PRIOR_RULE = (
    "Preserve architectural space and lighting mood, but if this location reference contains pre-baked objects "
    "or instruments whose 2D angle or presence conflicts with actor ergonomics or object state in this shot "
    "(e.g., an asymmetric object facing the wrong way or already picked up by an actor), obey 3D physical reality "
    "and the shot action rather than duplicating or inverting the pre-baked object."
)

# Built-in fallback baseline used when callers invoke pure helpers without loading JSON from disk.
BUILTIN_BASELINE_RULES: dict[str, Any] = {
    "version": 1,
    "updated_on": "2026-12-31",
    "families": {
        "frame_transform": {
            "title": "三维空间坐标变换与参考先验解耦",
            "law": "二维参考图仅定义固有外观，置入镜头须按机位与人物站位做三维旋转投影。",
            "structural_triggers": ["multi_reference_collision"],
            "semantic_cues": [
                r"合成器|电子琴|键盘|钢琴|手风琴|\b(?:keyboard|synthesizer|synth|piano)\b",
                r"笔记本电脑|笔记本|显示器|电脑屏幕|平板|手机屏幕|\b(?:laptop|monitor|screen|tablet|smartphone)\b",
                r"书本|书籍|奏折|奏疏|卷轴|菜单|报纸|\b(?:book|scroll|notebook|newspaper|menu)\b",
                r"单反相机|照相机|摄像机|望远镜|\b(?:camera|camcorder|binoculars)\b",
                r"方向盘|车把|弓箭|盾牌|\b(?:steering\s+wheel|handlebar|bow|shield)\b",
            ],
            "authoring_requires": ["orientation_spec"],
            "prompt_guardrail": (
                "Transform asymmetric objects into the shot's 3D actor-and-camera coordinate frame: orient active "
                "functional faces toward the actor and expose the non-functional back shell toward the camera when "
                "the actor stands behind the object."
            ),
            "animatic_check": "高清核对非对称物体三维朝向（操作面朝使用者、背侧站位面向观众侧仅见背壳，空镜未渗入反向物体）",
            "video_check": ">=3 FPS 高清核对运动与运镜中物体三维朝向稳定不翻转",
            "veto_axis": "physics",
            "veto_max_score": 5,
            "failure_archetypes": [],
        },
        "affordance_mechanics": {
            "title": "功能可供性与执行器接触力学",
            "law": "人体执行器或工具末端必须零间隙、零穿模地作用在物体的有效功能操作面上。",
            "structural_triggers": ["actor_with_prop"],
            "semantic_cues": [
                r"弹奏|按琴|扫弦|拨弦|敲鼓|砸镲|拉琴|吹奏|\b(?:playing|strumming|drumming|pressing\s+keys)\b",
                r"切菜|挥刀|劈砍|书写|握笔|打字|点击|抓握|推开|\b(?:cutting|slicing|writing|typing|gripping|pushing)\b",
                r"电吉他|吉他|贝斯|小提琴|架子鼓|鼓槌|话筒|麦克风|毛笔|刀|剑|\b(?:guitar|violin|drumsticks?|microphone|knife|sword|brush)\b",
            ],
            "authoring_requires": ["contact_spec"],
            "prompt_guardrail": (
                "Couple hands, fingers, or tool tips directly onto the active functional surface with firm contact, "
                "zero air-gap, and zero interpenetration; never act on back panels, decorative knobs, or empty air."
            ),
            "animatic_check": "1:1 原生分辨率核查手指/手掌/工具末端准确接触功能操作面（无按背板旋钮、无悬空穿模）",
            "video_check": ">=3 FPS 或五相时间条带核查发力接触点不滑移、不敲空气、不穿模",
            "veto_axis": "physics",
            "veto_max_score": 5,
            "failure_archetypes": [],
        },
        "gravity_support_fluid": {
            "title": "重力场、支撑反力与流体动力学",
            "law": "受重力实体须通过支撑面传递载荷；自由液体仅从敞开出口向下流动；衣发烟雾服从重力与惯性。",
            "structural_triggers": [],
            "semantic_cues": [
                r"倒茶|倒水|倒酒|倾倒|饮酒|喝水|茶壶|酒杯|水杯|雨滴|泼水|\b(?:pouring|drinking|teapot|cup|liquid|water|rain|spilling)\b",
                r"坐下|坐在|台阶|上楼|下楼|行走|奔跑|跳跃|搬起|跪下|作揖|\b(?:sitting|stairs|walking|running|jumping|lifting|kneeling)\b",
            ],
            "authoring_requires": [],
            "prompt_guardrail": "Enforce realistic gravity, firm ground/seat load-bearing without sliding or floating, and downward fluid flow only from open orifices.",
            "animatic_check": "核查落脚点/坐姿支撑面贴合无悬空，流体倾角与液面符合重力",
            "video_check": "连续播放核查脚步无滑步、重物有负重感、流体无反重力穿壁流动",
            "veto_axis": "physics",
            "veto_max_score": 5,
            "failure_archetypes": [],
        },
        "rigid_kinematics": {
            "title": "刚体几何守恒与解剖运动学极限",
            "law": "刚性器物在运动中保持长度与直线度恒定；人体骨骼关节转角与手指计数全程守恒。",
            "structural_triggers": ["actor_with_prop"],
            "semantic_cues": [
                r"高速|速弹|狂砸|挥舞|旋转|甩头|转身|高举|\b(?:rapid|fast|swinging|spinning|turning|raising)\b",
            ],
            "authoring_requires": [],
            "prompt_guardrail": "Maintain rigid-body straightness/length without rubbery bending and keep five-digit hand anatomy and human joint limits intact.",
            "animatic_check": "高清核查琴颈、鼓槌、刀剑等刚体无弯折畸变，手部指节与关节角度符合解剖学",
            "video_check": "五相时间条带核查高速动作下刚体无橡胶弯曲变长、无多指多手闪现或回弹抖动",
            "veto_axis": "proportion",
            "veto_max_score": 5,
            "failure_archetypes": [],
        },
        "optics_field": {
            "title": "光学几何与环境矢量场一致性",
            "law": "同一空间内的光源阴影、镜面反射以及风烟雨雪矢量场在所有主体间保持单一物理方向。",
            "structural_triggers": [],
            "semantic_cues": [
                r"镜子|铜镜|水面|倒影|反光|玻璃反射|阴影|烟雾|狂风|雨夜|\b(?:mirror|reflection|shadow|smoke|wind|storm)\b",
            ],
            "authoring_requires": [],
            "prompt_guardrail": "Keep shadow directions opposite key lights, mirror reflections geometrically consistent with pose, and wind/smoke/rain vectors coherent.",
            "animatic_check": "核查主光方向与阴影一致、镜面/水面反射朝向符合光学反射定律",
            "video_check": "连续播放核查风烟雨矢量方向统一无打架、反射动作同步无延迟异动",
            "veto_axis": "physics",
            "veto_max_score": 5,
            "failure_archetypes": [],
        },
        "state_conservation": {
            "title": "物质守恒、对象永存与因果时序",
            "law": "唯一实体不凭空分身或消失，不可逆状态跨帧跨镜守恒，受迫反应绝不早于施力接触。",
            "structural_triggers": ["chain_continuity", "shared_prop_across_shots", "multi_actor_interaction"],
            "semantic_cues": [
                r"推开|撞击|接过|递给|拔出|插回|拿起|放下|打碎|点燃|\b(?:shoving|impact|handing|grabbing|placing|breaking|lighting)\b",
            ],
            "authoring_requires": [],
            "prompt_guardrail": "Conserve single-instance object permanence (picked-up items vacate their stand/holder without duplication), persist state changes, and trigger reactions strictly after contact.",
            "animatic_check": "核查唯一性器物未分身出现两份，多角色施力与受迫位置满足因果接触",
            "video_check": "五相时间条带核查器物不凭空消失瞬移、受迫反应严格滞后于施力接触帧",
            "veto_axis": "logic",
            "veto_max_score": 5,
            "failure_archetypes": [],
        },
    },
}

_ORIENTATION_CUE_RE = re.compile(
    r"(?:"
    r"朝向|面向|朝内|朝外|背板|背面|背壳|正前方|内侧|外侧|反向|绝不反向|紧贴(?:其)?身前|"
    r"琴键(?:朝|对|向)|屏幕(?:朝|对|向)|书页(?:朝|对|向)|镜头(?:朝|对|向)|"
    r"按压(?:在)?黑白|按在(?:白色|黑色|黑白|琴键|指板|琴弦)|"
    r"\bfacing\b|\btoward(?:s)?\s+(?:the\s+)?(?:player|performer|actor|user|reader|driver|camera|audience)\b|"
    r"\bback\s+(?:panel|shell|lid|cover)\b|\bkeys?\s+facing\b|\bscreen\s+facing\b|\bfingers?\s+on\s+(?:the\s+)?keys?\b"
    r")",
    re.IGNORECASE,
)

_HAND_CONTACT_CUE_RE = re.compile(
    r"(?:"
    r"十指|手指|指尖|双手|左手|右手|手掌|脚踏|嘴唇|按压|按在|按弦|拨弦|扫弦|敲击|重劈|狂敲|狂砸|握持|紧握|托举|翻页|打字|推开|切音|"
    r"\bfingers?\b|\bhands?\b|\bpressing\b|\bstrumming\b|\bfretting\b|\bhitting\b|\btyping\b|\bholding\b|\bgripping\b|\bshoving\b"
    r")",
    re.IGNORECASE,
)


def validate_rules_registry(data: Any) -> dict[str, Any]:
    """Pure structural validator enforcing `config/physics_schema.json` invariants without 3rd-party jsonschema."""
    if not isinstance(data, Mapping):
        raise ValueError("physics_rules must be a JSON object")
    if data.get("version") != 1:
        raise ValueError(f"Unsupported physics_rules version: {data.get('version')!r}")
    updated = str(data.get("updated_on") or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", updated):
        raise ValueError(f"Invalid physics_rules updated_on date: {updated!r}")
    families = data.get("families")
    if not isinstance(families, Mapping) or not families:
        raise ValueError("physics_rules.families must be a non-empty object")
    allowed_top = {"version", "updated_on", "families"}
    extra_top = set(data.keys()) - allowed_top
    if extra_top:
        raise ValueError(f"Unexpected top-level keys in physics_rules: {sorted(extra_top)}")

    req_fam_keys = {
        "title",
        "law",
        "structural_triggers",
        "semantic_cues",
        "authoring_requires",
        "prompt_guardrail",
        "animatic_check",
        "video_check",
        "veto_axis",
        "veto_max_score",
        "failure_archetypes",
    }
    for fid, fam in families.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]*", str(fid)):
            raise ValueError(f"Invalid physics family id: {fid!r}")
        if not isinstance(fam, Mapping):
            raise ValueError(f"physics family {fid!r} must be an object")
        missing = req_fam_keys - set(fam.keys())
        extra = set(fam.keys()) - req_fam_keys - {"video_min_fps"}
        fps = fam.get("video_min_fps", 3)
        if type(fps) is not int or not 3 <= fps <= 30:
            raise ValueError(f"{fid}: video_min_fps must be an integer in 3..30")
        if missing or extra:
            raise ValueError(f"physics family {fid!r} key mismatch (missing={sorted(missing)}, extra={sorted(extra)})")
        for sk in ("title", "law", "prompt_guardrail", "animatic_check", "video_check"):
            if not isinstance(fam[sk], str) or len(fam[sk].strip()) < 2:
                raise ValueError(f"physics family {fid!r}.{sk} must be a non-empty string")
        if not isinstance(fam["structural_triggers"], list) or any(t not in STRUCTURAL_TRIGGERS for t in fam["structural_triggers"]):
            raise ValueError(f"physics family {fid!r} has invalid structural_triggers")
        if not isinstance(fam["semantic_cues"], list) or any(not isinstance(p, str) or not p.strip() for p in fam["semantic_cues"]):
            raise ValueError(f"physics family {fid!r} has invalid semantic_cues")
        for pat in fam["semantic_cues"]:
            re.compile(pat, re.IGNORECASE)
        if not isinstance(fam["authoring_requires"], list) or any(r not in AUTHORING_REQUIREMENTS for r in fam["authoring_requires"]):
            raise ValueError(f"physics family {fid!r} has invalid authoring_requires")
        if fam["veto_axis"] not in VETO_AXES:
            raise ValueError(f"physics family {fid!r} has invalid veto_axis {fam['veto_axis']!r}")
        vmax = fam["veto_max_score"]
        if isinstance(vmax, bool) or not isinstance(vmax, int) or not (0 <= vmax <= 5):
            raise ValueError(f"physics family {fid!r} veto_max_score must be int in 0..5")
        if not isinstance(fam["failure_archetypes"], list):
            raise ValueError(f"physics family {fid!r}.failure_archetypes must be a list")
        seen_cases: set[str] = set()
        for case in fam["failure_archetypes"]:
            if not isinstance(case, Mapping) or set(case.keys()) != {"id", "symptom", "root_cause", "prevention"}:
                raise ValueError(f"Invalid failure_archetype entry in {fid!r}")
            cid = str(case["id"])
            if not re.fullmatch(r"[a-z0-9_]+", cid) or cid in seen_cases:
                raise ValueError(f"Invalid or duplicate failure_archetype id {cid!r} in {fid!r}")
            seen_cases.add(cid)
            for ck in ("symptom", "root_cause", "prevention"):
                if not isinstance(case[ck], str) or len(case[ck].strip()) < 6:
                    raise ValueError(f"failure_archetype {cid!r}.{ck} must be >= 6 chars")
    return copy.deepcopy(dict(data))


def merge_rules(base_rules: Mapping[str, Any] | None, *overlays: Mapping[str, Any] | None) -> dict[str, Any]:
    """Merge builtin rules with optional user/project rule overlays (extensible cues & failure archetypes)."""
    merged = validate_rules_registry(base_rules or BUILTIN_BASELINE_RULES)
    for ov in overlays:
        if not ov:
            continue
        if not isinstance(ov, Mapping):
            raise ValueError("physics_rules overlay must be an object")
        if ov.get("version", 1) != 1 or set(ov) - {"version", "families", "updated_on"}:
            raise ValueError("Invalid physics overlay version or keys")
        if ov.get("updated_on"):
            merged["updated_on"] = str(ov["updated_on"])
        ov_fams = ov.get("families", {})
        if not isinstance(ov_fams, Mapping):
            raise ValueError("physics_rules overlay families must be an object")
        for fid, patch in ov_fams.items():
            if not isinstance(patch, Mapping):
                raise ValueError(f"Overlay family {fid!r} must be an object")
            if fid not in merged["families"]:
                merged["families"][fid] = copy.deepcopy(dict(patch))
                continue
            target = merged["families"][fid]
            if set(patch) - set(target) - {"video_min_fps"}:
                raise ValueError(f"Unknown overlay fields for family {fid}")
            for key in ("structural_triggers", "semantic_cues", "authoring_requires", "failure_archetypes"):
                if key in patch and not isinstance(patch[key], list):
                    raise ValueError(f"{fid}.{key} must be a list")
            for scalar in ("title", "law", "prompt_guardrail", "animatic_check", "video_check", "veto_axis", "veto_max_score", "video_min_fps"):
                if scalar in patch:
                    target[scalar] = patch[scalar]
            for list_key in ("structural_triggers", "semantic_cues", "authoring_requires"):
                if list_key in patch and isinstance(patch[list_key], list):
                    for item in patch[list_key]:
                        if item not in target[list_key]:
                            target[list_key].append(item)
            if "failure_archetypes" in patch and isinstance(patch["failure_archetypes"], list):
                by_id = {c["id"]: i for i, c in enumerate(target["failure_archetypes"])}
                for case in patch["failure_archetypes"]:
                    if not isinstance(case, Mapping) or not isinstance(case.get("id"), str):
                        raise ValueError(f"Invalid failure archetype for {fid}")
                    if case["id"] in by_id:
                        target["failure_archetypes"][by_id[case["id"]]] = dict(case)
                    else:
                        by_id[case["id"]] = len(target["failure_archetypes"])
                        target["failure_archetypes"].append(dict(case))
    return validate_rules_registry(merged)


def build_case_overlay(
    existing_overlay: Mapping[str, Any] | None,
    *,
    family: str,
    case_id: str,
    symptom: str,
    root_cause: str,
    prevention: str,
    updated_on: str,
    trigger: str | None = None,
    known_families: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Pure builder appending or updating a learned post-mortem failure archetype in an overlay dict."""
    fams_ref = (known_families or BUILTIN_BASELINE_RULES["families"])
    if family not in fams_ref:
        raise ValueError(f"Unknown physical invariant family {family!r}; expected one of {sorted(fams_ref)}")
    if not re.fullmatch(r"[a-z0-9_]+", case_id):
        raise ValueError(f"Invalid case_id {case_id!r} (use lowercase snake_case)")
    for label, val in (("symptom", symptom), ("root_cause", root_cause), ("prevention", prevention)):
        if not isinstance(val, str) or len(val.strip()) < 6:
            raise ValueError(f"{label} must be at least 6 characters")
    if trigger:
        re.compile(trigger, re.IGNORECASE)

    overlay: dict[str, Any] = copy.deepcopy(dict(existing_overlay)) if existing_overlay else {"version": 1, "updated_on": updated_on, "families": {}}
    overlay["version"] = 1
    overlay["updated_on"] = updated_on
    fams = overlay.setdefault("families", {})
    fam_entry = fams.setdefault(family, {})
    if trigger:
        cues = fam_entry.setdefault("semantic_cues", [])
        if trigger not in cues:
            cues.append(trigger)
    cases = fam_entry.setdefault("failure_archetypes", [])
    new_case = {
        "id": case_id,
        "symptom": symptom.strip(),
        "root_cause": root_cause.strip(),
        "prevention": prevention.strip(),
    }
    replaced = False
    for idx, c in enumerate(cases):
        if isinstance(c, Mapping) and c.get("id") == case_id:
            cases[idx] = new_case
            replaced = True
            break
    if not replaced:
        cases.append(new_case)
    # Verify merged validity against baseline
    merge_rules({"version": 1, "updated_on": updated_on, "families": copy.deepcopy(dict(fams_ref))}, overlay)
    return overlay


def validate_shot_spec(spec: Any, sid: str, *, known_families: Mapping[str, Any] | None = None, defer_membership: bool = False) -> dict[str, Any]:
    """Validate optional `Shot.physics` contract on storyboard shots (parallel to `sync.validate_spec`)."""
    if spec is None:
        return {}
    if not isinstance(spec, Mapping):
        raise ValueError(f"{sid}: physics must be an object")
    if not spec:
        return {}
    allowed_keys = {"invariants", "strict", "viewpoint_transform", "interactions", "conservation"}
    extra = set(spec.keys()) - allowed_keys
    if extra:
        raise ValueError(f"{sid}: unsupported physics keys {sorted(extra)}")
    fams = set((known_families or BUILTIN_BASELINE_RULES["families"]).keys())
    if "invariants" in spec:
        inv = spec["invariants"]
        if not isinstance(inv, list) or any(not isinstance(x, str) or not x or (not defer_membership and x not in fams) for x in inv):
            raise ValueError(f"{sid}: physics.invariants must be a list of known families {sorted(fams)}")
    if "strict" in spec and not isinstance(spec["strict"], bool):
        raise ValueError(f"{sid}: physics.strict must be boolean")
    if "viewpoint_transform" in spec and (not isinstance(spec["viewpoint_transform"], str) or spec["viewpoint_transform"] not in VIEWPOINT_TRANSFORMS):
        raise ValueError(f"{sid}: physics.viewpoint_transform must be one of {sorted(VIEWPOINT_TRANSFORMS)}")
    if "interactions" in spec:
        inter = spec["interactions"]
        if not isinstance(inter, list):
            raise ValueError(f"{sid}: physics.interactions must be a list")
        req_ik = {"actor", "effector", "object", "active_surface"}
        opt_ik = {"forbidden_surface"}
        for item in inter:
            if not isinstance(item, Mapping) or not req_ik.issubset(item.keys()) or (set(item.keys()) - req_ik - opt_ik):
                raise ValueError(f"{sid}: physics.interactions item requires {sorted(req_ik)} (optional: forbidden_surface)")
            for k, v in item.items():
                if not isinstance(v, str) or not v.strip():
                    raise ValueError(f"{sid}: physics.interactions.{k} must be a non-empty string")
    if "conservation" in spec:
        cons = spec["conservation"]
        if not isinstance(cons, list) or any(not isinstance(x, str) or not x.strip() for x in cons):
            raise ValueError(f"{sid}: physics.conservation must be a list of non-empty strings")
    return copy.deepcopy(dict(spec))


def has_orientation_spec(text: str) -> bool:
    return bool(_ORIENTATION_CUE_RE.search(text or ""))


def has_hand_contact_spec(text: str) -> bool:
    return bool(_HAND_CONTACT_CUE_RE.search(text or ""))


def parse_asset_physics_frontmatter(md_text: str) -> dict[str, str]:
    """Parse spatial/affordance priors from `prop.md` or `set.md` YAML frontmatter."""
    if not md_text or not md_text.startswith("---"):
        return {}
    out: dict[str, str] = {}
    allowed = {
        "interaction_surface",
        "back_surface",
        "orientation_rule",
        "facing",
        "grip",
        "reference_viewpoint",
        "rigid_parts",
        "embedded_objects",
    }
    for line in md_text.splitlines()[1:]:
        if line.strip() == "---":
            break
        if ":" not in line or line.startswith((" ", "\t")):
            continue
        key, raw = line.split(":", 1)
        k = key.strip()
        if k not in allowed:
            continue
        val = raw.strip().strip("'\"")
        if val:
            out[k] = val
    return out


# Backward-compatible alias
parse_prop_frontmatter = parse_asset_physics_frontmatter


def format_prop_orientation_note(meta: Mapping[str, str]) -> str:
    bits: list[str] = []
    if meta.get("reference_viewpoint"):
        bits.append(f"Reference photo canonical viewpoint: {meta['reference_viewpoint']} (reorient in 3D as needed).")
    if meta.get("interaction_surface"):
        bits.append(f"Functional interaction surface (must face user/effector): {meta['interaction_surface']}.")
    if meta.get("back_surface"):
        bits.append(f"Non-functional back surface (faces away/camera when actor stands behind): {meta['back_surface']}.")
    if meta.get("orientation_rule"):
        bits.append(f"Orientation rule: {meta['orientation_rule']}.")
    elif meta.get("facing"):
        bits.append(f"Facing rule: {meta['facing']}.")
    if meta.get("grip"):
        bits.append(f"Effector grip/contact: {meta['grip']}.")
    if meta.get("rigid_parts"):
        bits.append(f"Rigid parts (must never bend/morph): {meta['rigid_parts']}.")
    return " ".join(bits)


def format_set_physics_note(meta: Mapping[str, str]) -> str:
    if not meta.get("embedded_objects"):
        return ""
    return (
        f"Embedded objects in set anchor ({meta['embedded_objects']}): if an actor interacts with or moves "
        "these objects, reorient or vacate them according to 3D physical reality rather than duplicating the static set image."
    )


def format_shot_physics_contract(spec: Mapping[str, Any] | None) -> str:
    """Turn explicit `Shot.physics` declarations into deterministic generation constraints."""
    if not spec:
        return ""
    lines: list[str] = []
    vt = spec.get("viewpoint_transform")
    if vt == "reorient_to_actor":
        lines.append("3D transform: reorient asymmetric objects so active operating faces point toward the actor, not the reference camera.")
    elif vt == "occlude_functional_face":
        lines.append("3D transform: actor stands behind the object facing camera; expose only the non-functional back shell toward camera.")
    for item in spec.get("interactions") or []:
        forb = f" (NEVER touch {item['forbidden_surface']})" if item.get("forbidden_surface") else ""
        lines.append(
            f"Physical contact: {item['actor']} [{item['effector']}] -> {item['object']} [{item['active_surface']}]{forb}."
        )
    for c in spec.get("conservation") or []:
        lines.append(f"State conservation: {c}.")
    return " ".join(lines)


def _shared_props_set(shots: Sequence[Mapping[str, Any]]) -> set[str]:
    counts: dict[str, int] = {}
    for sh in shots:
        for p in {str(x).strip() for x in (sh.get("props") or []) if isinstance(x, str) and x.strip()}:
            counts[p] = counts.get(p, 0) + 1
    return {p for p, c in counts.items() if c >= 2}


def profile_shot(
    shot: Mapping[str, Any],
    *,
    rules: Mapping[str, Any] | None = None,
    has_scene_set: bool = False,
    shared_props: set[str] | frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Infer all active orthogonal physical invariant families for a single shot via structural + semantic + explicit signals."""
    reg = (rules or BUILTIN_BASELINE_RULES)["families"]
    sid = str(shot.get("id") or "?")
    chars = [str(c).strip() for c in (shot.get("characters") or []) if isinstance(c, str) and c.strip()]
    props = [str(p).strip() for p in (shot.get("props") or []) if isinstance(p, str) and p.strip()]
    spec = shot.get("physics") if isinstance(shot.get("physics"), Mapping) else {}
    validate_shot_spec(shot.get("physics"), sid, known_families=reg)
    explicit_invs = set(spec.get("invariants") or [])
    if spec.get("interactions"):
        explicit_invs.add("affordance_mechanics")
    if spec.get("viewpoint_transform") in ("reorient_to_actor", "occlude_functional_face"):
        explicit_invs.add("frame_transform")
    if spec.get("conservation"):
        explicit_invs.add("state_conservation")

    structural_present: set[str] = set()
    if chars and props:
        structural_present.add("actor_with_prop")
        if has_scene_set:
            structural_present.add("multi_reference_collision")
    if bool(shot.get("use_prev_last_frame_as_first")):
        structural_present.add("chain_continuity")
    if any(p in shared_props for p in props):
        structural_present.add("shared_prop_across_shots")
    if len(chars) >= 2:
        structural_present.add("multi_actor_interaction")

    haystack = " ".join(
        [
            *props,
            str(shot.get("prompt") or ""),
            str(shot.get("animatic_prompt") or ""),
            str(shot.get("narrative_purpose") or ""),
        ]
    )

    active: list[str] = []
    triggers_by_family: dict[str, list[str]] = {}
    ordered_fams = [f for f in DEFAULT_FAMILY_ORDER if f in reg] + [f for f in reg if f not in DEFAULT_FAMILY_ORDER]

    for fid in ordered_fams:
        fam = reg[fid]
        reasons: list[str] = []
        if fid in explicit_invs:
            reasons.append("explicit:shot.physics")
        for st in fam.get("structural_triggers") or []:
            if st in structural_present:
                reasons.append(f"structural:{st}")
        # Custom families may cover scenery without named entities.
        allow_semantic = bool(chars or props or fid not in DEFAULT_FAMILY_ORDER or fid in ("gravity_support_fluid", "optics_field"))
        if allow_semantic:
            for pat in fam.get("semantic_cues") or []:
                m = re.search(pat, haystack, re.IGNORECASE)
                if m:
                    reasons.append(f"semantic:{m.group(0)}")
                    break
        if reasons:
            active.append(fid)
            triggers_by_family[fid] = reasons

    # Authoring gap lints
    prompt_text = str(shot.get("prompt") or "")
    animatic_text = str(shot.get("animatic_prompt") or "")
    combined = f"{prompt_text}\n{animatic_text}"
    has_explicit_interactions = bool(spec.get("interactions"))
    has_explicit_transform = bool(spec.get("viewpoint_transform"))
    warnings: list[str] = []

    if spec.get("strict") and not active:
        raise ValueError(f"{sid}: strict physics requires at least one active invariant; specify physics.invariants")

    for fid in active:
        requires = reg[fid]["authoring_requires"]
        reasons = triggers_by_family[fid]
        if chars and "orientation_spec" in requires:
            if not has_explicit_transform and (
                not has_orientation_spec(prompt_text) or (animatic_text.strip() and not has_orientation_spec(animatic_text))
            ):
                warnings.append(f"{sid} [{fid}]: declare actor vs camera orientation to prevent 180-degree 2D reference inversion")
            if "structural:multi_reference_collision" in reasons and any(r.startswith("semantic:") for r in reasons):
                warnings.append(f"{sid} [{fid}]: combines location set reference with asymmetric object; check conflicting angles")
        if chars and "contact_spec" in requires and not has_explicit_interactions and not has_hand_contact_spec(combined):
            warnings.append(f"{sid} [{fid}]: specify effector->functional-surface contact in prompt or physics.interactions")
        if "state_spec" in requires and not spec.get("conservation"):
            warnings.append(f"{sid} [{fid}]: specify physics.conservation")

    high_detail = any(f in active for f in ("frame_transform", "affordance_mechanics", "rigid_kinematics", "state_conservation"))
    return {
        "shot": sid,
        "strict": bool(spec.get("strict", False)),
        "active_invariants": active,
        "triggers": triggers_by_family,
        "contract_warnings": warnings,
        "observation_plan": {
            "animatic_resolution": "high_1to1_crop" if high_detail else "standard",
            "video_min_fps": max((reg[f].get("video_min_fps", 3) for f in active), default=3),
            "temporal_strip_phases": [0.0, 0.25, 0.5, 0.75, 0.95] if active else [],
            "veto_axes": sorted({reg[f]["veto_axis"] for f in active}),
        },
    }


def profile_storyboard(
    shots: Sequence[Mapping[str, Any]],
    *,
    scenes: Sequence[Mapping[str, Any]] = (),
    rules: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Profile a complete storyboard using a validated, merged registry."""
    eff_rules = rules or BUILTIN_BASELINE_RULES
    scene_sets = {str(sc.get("id")): sc.get("set_id") for sc in scenes if isinstance(sc, Mapping)}
    shared = _shared_props_set(shots)
    per_shot: list[dict[str, Any]] = []
    family_load: dict[str, list[str]] = {}
    for sh in shots:
        has_set = bool(sh.get("set_id") or scene_sets.get(str(sh.get("scene") or "")))
        prof = profile_shot(sh, rules=eff_rules, has_scene_set=has_set, shared_props=shared)
        active = prof["active_invariants"]
        families = eff_rules["families"]
        spec = sh.get("physics") or {}
        prof["guardrails"] = _guardrails(spec, active, families)
        prof["checks"] = {
            fid: {k: families[fid][k] for k in ("animatic_check", "video_check", "veto_axis", "veto_max_score")}
            for fid in active
        }
        prof["rules_sha256"] = digest({
            fid: {k: v for k, v in families[fid].items() if k != "failure_archetypes"} for fid in active
        })
        prof["contract_sha256"] = digest(spec)
        prof["generation_hash"] = digest(prof["guardrails"])
        prof["animatic_hash"] = digest([prof["generation_hash"], {f: families[f]["animatic_check"] for f in active}])
        prof["inspection_hash"] = digest(prof)
        per_shot.append(prof)
        for fid in prof["active_invariants"]:
            family_load.setdefault(fid, []).append(prof["shot"])
    return {
        "rules_version": eff_rules["version"],
        "updated_on": eff_rules["updated_on"],
        "active_families": family_load,
        "needs_world_physics_gate": any(bool(p["active_invariants"]) for p in per_shot),
        "strict_shots": [p["shot"] for p in per_shot if p["strict"] and p["active_invariants"]],
        "shots": per_shot,
    }


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def build_plan(sb: Mapping[str, Any], rules: Mapping[str, Any]) -> dict[str, Any]:
    profile = profile_storyboard(sb["shots"], scenes=sb.get("scenes", []), rules=rules)
    shots = {p["shot"]: p for p in profile["shots"]}
    if len(shots) != len(profile["shots"]):
        raise ValueError("Duplicate physics shot id")
    return {"version": 1, "shots": shots}


def _guardrails(spec, active, reg):
    bits = [format_shot_physics_contract(spec)]
    bits.extend(f"[{fid}] {reg[fid]['prompt_guardrail']}" for fid in active)
    return " ".join(filter(None, bits))


def compose_shot_guardrails(
    shot: Mapping[str, Any],
    *,
    rules: Mapping[str, Any] | None = None,
    has_scene_set: bool = False,
) -> str:
    """Compose concise, active-invariant-only physical guardrails for animatic & video prompt assembly."""
    eff_rules = rules or BUILTIN_BASELINE_RULES
    prof = profile_shot(shot, rules=eff_rules, has_scene_set=has_scene_set)
    return _guardrails(shot.get("physics"), prof["active_invariants"], eff_rules["families"])


def gate_warnings_for_shot(
    shot: Mapping[str, Any],
    *,
    stage: str,
    rules: Mapping[str, Any] | None = None,
    has_scene_set: bool = False,
    shared_props: set[str] | frozenset[str] = frozenset(),
) -> list[str]:
    """Produce stage-specific compile/animatic/review warnings driven by active invariant families."""
    eff_rules = rules or BUILTIN_BASELINE_RULES
    prof = profile_shot(shot, rules=eff_rules, has_scene_set=has_scene_set, shared_props=shared_props)
    return plan_warnings({**prof, "checks": eff_rules["families"]}, stage)


def plan_warnings(prof: Mapping[str, Any], stage: str) -> list[str]:
    notable = prof["active_invariants"]
    if not notable:
        return []
    if stage == "compile":
        return prof["contract_warnings"]
    reg = prof["checks"]
    sid = prof["shot"]
    tag = ",".join(notable)
    if stage == "animatic":
        checks = "；".join(f"{f}: {reg[f]['animatic_check']}" for f in notable)
        return [f"{sid} [world_physics:{tag}]: HIGH-res animatic verification required — {checks}"]
    if stage == "review":
        checks = "；".join(f"{f}: {reg[f]['video_check']}" for f in notable)
        return [f"{sid} [world_physics:{tag}]: >={prof['observation_plan']['video_min_fps']} FPS / 5-phase probe verification required — {checks}"]
    return []


def evidence_digest(profile, video_sha256, probe_sha256, samples):
    return digest([profile["shot"], profile["inspection_hash"], video_sha256, probe_sha256, samples])


def validate_physics_assessment(
    sid: str,
    report_data: Mapping[str, Any],
    assessment_data: Mapping[str, Any] | None,
    *,
    profile: Mapping[str, Any],
    video_sha256: str | None,
    probe_sha256: str,
) -> list[str]:
    """Only the live plan determines coverage. Bind the verdict to source, plan and both visual probes."""
    req_fields = profile["active_invariants"]
    stale = [f"{sid}: stale physics evidence, re-run physics probe --shot {sid} and reassess"]
    if not req_fields or not video_sha256 or not isinstance(report_data, Mapping):
        return stale
    samples = report_data.get("samples")
    if (not isinstance(samples, dict) or samples.get("fps") != profile["observation_plan"]["video_min_fps"]
            or type(samples.get("frames")) is not int or samples["frames"] < 1 or not samples.get("sha256")):
        return stale
    expected = evidence_digest(profile, video_sha256, probe_sha256, samples)
    fields = dict(shot=sid, video_sha256=video_sha256, video_probe_sha256=probe_sha256,
                  inspection_hash=profile["inspection_hash"], invariants=req_fields, required_fields=req_fields,
                  evidence_sha256=expected)
    if any(report_data.get(k) != v for k, v in fields.items()):
        return stale
    if not isinstance(assessment_data, Mapping):
        return [f"{sid}: missing strict physics assessment (physics_reports/{sid}.assessment.json)"]
    if (assessment_data.get("probe_sha256") != probe_sha256 or assessment_data.get("verdict") != "PASS"
            or assessment_data.get("evidence_sha256") != expected):
        return [f"{sid}: outdated or unresolved strict physics assessment; require PASS and current probe_sha256/evidence_sha256"]
    obs = assessment_data.get("observations")
    if not isinstance(obs, Mapping) or set(obs) != set(req_fields):
        return [f"{sid}: physics assessment requires `observations` object covering {req_fields}"]
    vals = [obs.get(k) for k in req_fields]
    if any(not isinstance(v, str) or len(v.strip()) < 6 for v in vals):
        return [f"{sid}: provide concrete observation (>=6 chars) for each active physical invariant: {req_fields}"]
    if len(req_fields) >= 2 and len({str(v).strip() for v in vals}) != len(req_fields):
        return [f"{sid}: provide distinct observations for each active physical invariant: {req_fields}"]
    return []


# Backward-compatible helpers retained for callers & unit tests
def detect_directional_props(shot: Mapping[str, Any], *, rules: Mapping[str, Any] | None = None) -> list[dict[str, str]]:
    """Detect asymmetric / functional-affordance triggers on a shot using the declarative registry."""
    eff_rules = rules or BUILTIN_BASELINE_RULES
    prof = profile_shot(shot, rules=eff_rules, has_scene_set=True)
    out: list[dict[str, str]] = []
    for fid in ("frame_transform", "affordance_mechanics"):
        if fid in prof["active_invariants"]:
            fam = eff_rules["families"][fid]
            out.append(
                {
                    "category": fid,
                    "label": fam["title"],
                    "functional_surface": fam["animatic_check"],
                    "back_surface": fam["law"],
                }
            )
    return out


def shot_needs_prop_physics_audit(shot: Mapping[str, Any], *, rules: Mapping[str, Any] | None = None) -> bool:
    return bool(profile_shot(shot, rules=rules or BUILTIN_BASELINE_RULES)["active_invariants"])


def storyboard_needs_prop_physics_audit(
    shots: Sequence[Mapping[str, Any]],
    *,
    scenes: Sequence[Mapping[str, Any]] = (),
    rules: Mapping[str, Any] | None = None,
) -> bool:
    return bool(profile_storyboard(shots, scenes=scenes, rules=rules)["needs_world_physics_gate"])


def lint_shot_prop_physics(
    shot: Mapping[str, Any],
    *,
    has_scene_set: bool = False,
    rules: Mapping[str, Any] | None = None,
) -> list[str]:
    return gate_warnings_for_shot(shot, stage="compile", rules=rules, has_scene_set=has_scene_set)


def prop_review_warnings(
    shot: Mapping[str, Any],
    *,
    stage: str,
    rules: Mapping[str, Any] | None = None,
) -> list[str]:
    return gate_warnings_for_shot(shot, stage=stage, rules=rules)
