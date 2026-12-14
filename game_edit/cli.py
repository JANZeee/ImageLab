import argparse
import base64
import json
import os
import sys
from functools import partial
from pathlib import Path

from .demo import DEMO_INTENT, demo_edit, demo_review, demo_source
from .gemini import GeminiError, edit_image
from .images import publish_png, read_source
from .model_policy import checked_model, gemini_key, image_model, vision_model
from .review import review_edit
from .workflow import EditTools, RunError, run_edit


def parser_for_cli() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="game-edit",
        description="RAZERImageLab 游戏截图编辑、标注与评测工具。",
        epilog='用法示例：game-edit edit scene.png --intent "给角色添加血条" --output result.png',
    )
    commands = parser.add_subparsers(dest="command", required=True)
    edit = commands.add_parser("edit", help="使用 Gemini 编辑游戏截图并审查结果")
    edit.add_argument("image", type=Path, help="原始截图（PNG、JPEG 或 WebP）")
    edit.add_argument("--intent", required=True, help="想修改的对象与效果")
    edit.add_argument("--output", type=Path, help="另外导出 PNG 到指定的新文件")
    edit.add_argument("--provider", choices=["gemini"], default="gemini",
                      help="图像编辑服务（默认 gemini）")
    edit.add_argument("--model", help="指定 Gemini 图像编辑模型")
    edit.add_argument("--review", action="store_true", help="使用 Gemini 审查原图与结果图（默认启用）")
    edit.add_argument("--compare-two", action="store_true", help="并行尝试两种策略，最多两次付费绘图和两次审查")
    edit.add_argument("--review-model", help="指定 Gemini 成图审查模型")
    demo = commands.add_parser("demo", help="离线运行固定场景的血条编辑与像素审查")
    intent = commands.add_parser("intent", help="用中文修改现有案例的血量或能量并逐像素验证")
    source = intent.add_mutually_exclusive_group(required=True)
    source.add_argument("case_id", nargs="?", help="源成图的案例 ID")
    source.add_argument("--image", type=Path, help="直接识别单张 PNG、JPEG 或 WebP 中支持的纯色条")
    intent.add_argument("--intent", required=True, help="例如：把选中角色的血量改为65%%")
    intent.add_argument("--target", help="条本身或所属角色的对象 ID")
    intent.add_argument("--rules", action="store_true", help="使用离线固定规则解析指令（默认使用 Gemini 规划）")
    verify = commands.add_parser("verify-intent", help="从已保存的 PNG 重新核验意图编辑与标注")
    verify.add_argument("case_id")
    lab = commands.add_parser("lab", help="启动本地实验工作台")
    lab.add_argument("--port", type=int, default=8765, help="本机 HTTP 端口")
    bench = commands.add_parser("benchmark", help="对已固定的前后图运行定位基准")
    from .grounding import STRATEGIES
    bench.add_argument("--strategy", choices=[*STRATEGIES, "external"], default="components")
    bench.add_argument("--predictions-file", type=Path, help="external 策略使用的逐图预测 JSON")
    bench.add_argument("--params", type=Path, help="覆盖定位策略参数的 JSON 文件")
    bench.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    replay = commands.add_parser("review", help="对已有运行重新审查，不再绘图")
    replay.add_argument("run", type=Path, help="含 run.json 的目录")
    replay.add_argument("--mode", choices=["auto", "pixels", "gemini"], default="auto")
    study = commands.add_parser("study", help="开发集选参，冻结配置后在测试集回放一次")
    challenge = commands.add_parser("challenge", help="在独立图像对上比较两种冻结定位器")
    challenge.add_argument("--comparison", choices=["v1-v2", "v2-v3"], default="v1-v2")
    challenge.add_argument("--split", choices=["dev", "test", "all"], default="test")
    study.add_argument("--grid", type=Path, help="待比较的策略和参数 JSON 数组")
    for command in (bench, lab, study, challenge, intent, verify):
        command.add_argument("--dataset", type=Path, help="包含 pairs.json 的数据目录")
    for command in (bench, study, intent, verify):
        command.add_argument("--pack", default="base", help="选择独立数据包，例如 stunt-rally")
    challenge.add_argument("--pack", default="stunt-rally", help="数据包 ID，默认 stunt-rally")
    for command in (edit, demo, lab, bench, study, challenge, intent, verify):
        command.add_argument("--runs-dir", type=Path, default=Path("runs"), help="运行记录根目录")
    return parser


def check_export_path(path: Path, source: Path) -> None:
    if path.suffix.lower() != ".png":
        raise ValueError("输出文件请使用 .png 扩展名。")
    if path.resolve() == source.resolve() or path.exists():
        raise ValueError(f"请指定新的输出文件，现有文件位于 {path}")
    path.parent.mkdir(parents=True, exist_ok=True)


def _edit_tools(args: argparse.Namespace) -> EditTools:
    api_key = gemini_key()
    if not api_key:
        raise ValueError("请配置 GEMINI_API_KEY，或在 Windows 运行 python -m game_edit.gemini_credential。")
    model = checked_model(args.model) if args.model is not None else image_model("edit")
    reviewer = checked_model(args.review_model) if args.review_model is not None else vision_model("review")
    return EditTools(model, partial(edit_image, api_key=api_key, model=model),
                     reviewer, partial(review_edit, api_key=api_key, model=reviewer))


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Preserve the original one-image CLI entry point.
    legacy = bool(argv and not argv[0].startswith("-") and argv[0] not in {"demo", "edit", "lab", "benchmark", "review", "study", "challenge", "intent", "verify-intent"})
    args = parser_for_cli().parse_args(["edit", *argv] if legacy else argv)
    target = None
    try:
        if args.command in {"lab", "benchmark", "study", "challenge", "intent", "verify-intent"}:
            from .catalog import Catalog, default_dataset
            from .lab import benchmark, serve
            catalog = Catalog(args.dataset or default_dataset(), args.runs_dir)
            if args.command != "lab":
                catalog = catalog.select_pack(args.pack)
            if args.command == "lab":
                serve(args.port, catalog)
            elif args.command == "intent":
                from .catalog import MAX_UPLOAD
                from .gemini_plan import infer_bar_plan
                from .intent import edit_intent
                request = {"case_id": args.case_id, "instruction": args.intent, "target_id": args.target}
                if args.image:
                    if args.image.stat().st_size > MAX_UPLOAD:
                        raise ValueError("每张图片最多 8 MiB。")
                    raw, mime = read_source(args.image)
                    request.update(frame="upload", source_image=f"data:{mime};base64," + base64.b64encode(raw).decode("ascii"))
                case = edit_intent(catalog, request, planner=None if args.rules else infer_bar_plan)
                folder = catalog.imports / case["id"]
                print(f"编辑案例：{case['id']}\n最终图像：{folder / 'after.png'}\n标注与验证：{folder / 'case.json'}")
            elif args.command == "verify-intent":
                from .intent import verify_case
                print(json.dumps(verify_case(catalog, args.case_id), ensure_ascii=False, indent=2))
            elif args.command == "challenge":
                from .challenge import run_challenge
                path, comparison = run_challenge(catalog, args.split, args.comparison)
                print(f"冻结对照：{path}")
                for method, scores in comparison["summary"].items():
                    print(f"{method}: TP={scores['tp']} FP={scores['fp']} FN={scores['fn']} F1={scores['f1']}")
            elif args.command == "study":
                from .study import run_study
                grid = json.loads(args.grid.read_text(encoding="utf-8")) if args.grid else None
                result = run_study(catalog, grid)
                print(f"实验方案与结果：{catalog.runs / 'studies' / result['id'] / 'study.json'}")
            else:
                params = json.loads(args.params.read_text(encoding="utf-8")) if args.params else None
                result = benchmark(catalog, args.strategy, args.split, params_override=params,
                                   predictions_file=args.predictions_file)
                print(f"实验已保存：{catalog.runs / 'experiments' / (result['id'] + '.json')}")
                print(f"评测案例：{result['aggregate']['case_count']}，有定位参考：{result['aggregate']['scored_cases']}")
            return 0
        if args.command == "review":
            from .replay import review_saved
            report, status = review_saved(args.run, args.mode)
            print(f"重审报告：{report}\n审查结论：{status}")
            return 0 if status == "pass" else 3
        if args.command == "demo":
            source, mime, intent = demo_source(), "image/png", DEMO_INTENT
            tools = EditTools(
                "local-hud", demo_edit, "local-pixel-check",
                lambda before, _mime, after, text: demo_review(before, after, text),
            )
        else:
            source, mime = read_source(args.image)
            intent = args.intent
            if not intent.strip():
                raise ValueError("请输入编辑意图。")
            target = args.output
            if legacy and target is None:
                target = args.image.with_name(f"{args.image.stem}.edited.png")
            if target:
                check_export_path(target, args.image)
            tools = _edit_tools(args)

        draw = run_edit
        if getattr(args,"compare_two",False):
            from .parallel_edits import compare
            draw = compare
        run_dir, status = draw(source, mime, intent, tools=tools, runs_dir=args.runs_dir)
        print(f"运行目录：{run_dir}\n编辑图像：{run_dir / 'edited.png'}\n审查状态：{status}")
        if status not in {"pass", "not_requested"}:
            return 3
        if target:
            publish_png((run_dir / "edited.png").read_bytes(), target)
            print(f"已导出：{target}")
    except (GeminiError, RunError, OSError, ValueError, KeyError) as exc:
        print(f"编辑失败：{exc}", file=sys.stderr)
        return 1
    return 0


def entrypoint() -> int:
    # Windows pipes can default to a code page that cannot represent Chinese.
    if os.name == "nt":
        for stream in (sys.stdout, sys.stderr):
            if not stream.isatty():
                stream.reconfigure(encoding="utf-8")
    return main()
