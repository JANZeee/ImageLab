"""Explicit two-draw CLI experiment. The normal workbench never calls this module."""
import json
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import replace
from uuid import uuid4

from . import harness_policy
from .workflow import RunError, run_edit, write_json


def compare(source, mime, intent, *, tools, runs_dir):
    if not harness_policy.enabled() or not tools.review:
        raise ValueError("双候选模式需要启用增强流程和独立审查。")
    root = runs_dir / ("comparison-" + uuid4().hex)
    root.mkdir(parents=True)
    # Only the drawing prompt varies. Both reviews see exactly the original user request.
    extra = ("\nApply the requested changes together as the smallest set of local edits. "
             "Check ownership of every number. Preserve unrelated HUD, camera, lighting and object identities.")
    guided = replace(tools, edit=lambda b,m,t: tools.edit(b,m,t+extra))
    write_json(root/"plan.json", {"draw_budget":2,"intent":intent,"strategy_suffix":extra})

    def attempt(name, branch):
        try:
            path, status = run_edit(source, mime, intent, tools=branch, runs_dir=root, run_id=name)
        except RunError as exc:
            return {"name":name, "status":"error", "stage":exc.stage}
        receipt = json.loads((path/"review.json").read_bytes())
        atom = receipt.get("atomic_review",{})
        checks = list(atom.get("checks",{}).values())
        passed = sum(x.get("status")=="pass" for x in checks)
        complete = (checks and passed==len(checks) and not atom["plan"]["truncated"]
                    and len(checks)==len(atom["plan"]["items"]))
        pixels = receipt["pixel_checks"]
        safe = pixels["same_dimensions"] and not pixels["pixels_identical"] and (
            pixels.get("edit_guard",{}).get("status")!="rolled_back")
        return {"name":name, "status":status,"checks_passed":passed,
                "safe":safe, "eligible":bool(status=="pass" and complete and safe)}

    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = [pool.submit(copy_context().run, attempt, name, branch)
                 for name,branch in [("original",tools),("localized",guided)]]
        attempts = [f.result() for f in calls]
    # Prefer the original strategy on a tie. Neither failed candidate replaces the input.
    chosen = next((x["name"] for x in attempts if x.get("eligible")),None)
    write_json(root/"comparison.json",{"attempts":attempts,"selected":chosen,"fallback":"input" if not chosen else None})
    if not chosen:
        raise ValueError(f"两项均未通过逐项验收，保留原图。审查记录保存在 {root}")
    return root/chosen,"pass"
