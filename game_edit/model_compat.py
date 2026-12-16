"""Local weight adapters. Registration probes use only CPU and synthetic pixels."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path


ADAPTERS = {
    "people": "yolox-coco-640",
    "ocr": "ppocr-db-ctc",
    "depth": "depth-anything-v2",
    "segmentation": "maskformer-coco",
}
_PROFILES = ContextVar("local_model_profiles", default=None)


@contextmanager
def pinned(profiles=None):
    """Keep one model per requested role for the lifetime of an analysis job."""
    if profiles is None:
        profiles = _PROFILES.get()
    token = _PROFILES.set({} if profiles is None else profiles)
    try:
        yield
    finally:
        _PROFILES.reset(token)


def selected(role):
    from . import model_manager
    profiles = _PROFILES.get()
    if profiles is None:
        return model_manager.active(role)
    if role not in profiles:
        profiles[role] = model_manager.active(role)
    return profiles[role]


def _load(path):
    import onnxruntime as ort

    # A profile must be self-contained. Loading bytes also prevents silently
    # depending on an adjacent external tensor file that wasn't registered.
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.log_severity_level = 3
    return ort.InferenceSession(path.read_bytes(), sess_options=opts, providers=["CPUExecutionProvider"])


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _probe(model, shape, *, pixels=None, outputs=None, mask=False, dynamic=()):
    import numpy as np

    inputs = {i.name: i for i in model.get_inputs()}
    if pixels is None:
        _require(len(inputs) == 1, "模型应只有一个图像输入。")
        pixels = next(iter(inputs))
    _require(pixels in inputs and set(inputs) <= ({pixels, "pixel_mask"} if mask else {pixels}),
             "模型输入名称不匹配。")
    data = inputs[pixels]
    _require(data.type == "tensor(float)" and len(data.shape) == 4 and
             all(not isinstance(d, int) or (i not in dynamic and d == shape[i])
                 for i, d in enumerate(data.shape)), "需要兼容的 float32 NCHW 图像输入和动态尺寸。")
    feeds = {pixels: np.linspace(-1, 1, np.prod(shape), dtype=np.float32).reshape(shape)}
    if "pixel_mask" in inputs and pixels != "pixel_mask":
        feeds["pixel_mask"] = np.ones((1, *shape[-2:]), dtype=np.int64)
    values = model.run(outputs, feeds)
    _require(values and all(v.dtype == np.float32 and v.size and np.isfinite(v).all() for v in values),
             "模型输出应为有限的非空 float32 数组。")
    return values


def _probabilities(values):
    _require(values.min() >= -1e-6 and values.max() <= 1.000001, "模型须直接输出概率。")


def _ocr(root):
    import numpy as np
    from .model_packages import OCR_FILES

    det, rec, dictionary = (root / name for name in OCR_FILES)
    symbols = dictionary.read_text(encoding="utf-8-sig").splitlines()
    _require(symbols and all(symbols), "OCR 字典需要每行一个非空符号。")
    heat = _probe(_load(det), (1, 3, 96, 160), dynamic=(2, 3))[0]
    _require(heat.ndim == 4 and heat.shape[:2] == (1, 1), "PP-OCR 检测器须输出单通道热力图。")
    _probabilities(heat)
    reader = _load(rec)
    batch = 1 if reader.get_inputs()[0].shape[0] == 1 else 2
    logits = _probe(reader, (batch, 3, 48, 160), dynamic=(3,) if batch == 1 else (0, 3))[0]
    # The decoder adds a blank at index 0 and space at the end.
    _require(logits.ndim == 3 and logits.shape[0] == batch and
             reader.get_outputs()[0].shape[-1] == logits.shape[-1] == len(symbols) + 2,
             "OCR 字典和识别模型不匹配。")
    _probabilities(logits)
    _require(np.allclose(logits.sum(axis=-1), 1, atol=.002), "CTC 输出需为归一化概率。")


def validate(role, path: Path) -> None:
    """Check the adapter's I/O contract, not the accuracy or provenance of the weights."""
    if role not in ADAPTERS:
        raise ValueError("未知的本地模型类型。")
    try:
        import numpy as np

        if role == "ocr":
            _ocr(path)
        elif role == "people":
            boxes = _probe(_load(path), (1, 3, 640, 640))[0]
            _require(boxes.shape == (1, 8400, 85) and np.abs(boxes[..., :4]).max() < 64,
                     "需要 YOLOX COCO 的未解码输出 [1, 8400, 85]。")
            _probabilities(boxes[..., 4:])
        elif role == "depth":
            values, = _probe(_load(path), (1, 3, 112, 168), pixels="pixel_values",
                             outputs=["predicted_depth"], dynamic=(2, 3))
            _require(values.shape == (1, 112, 168) and np.ptp(values) > 0, "深度图尺寸或远近变化无效。")
        else:
            classes, masks = _probe(_load(path), (1, 3, 128, 192), pixels="pixel_values",
                                    outputs=["class_queries_logits", "masks_queries_logits"],
                                    mask=True, dynamic=(2, 3))
            _require(classes.ndim == 3 and classes.shape[0] == 1 and classes.shape[2] == 134
                     and masks.ndim == 4 and masks.shape[:2] == classes.shape[:2],
                     "需要 MaskFormer COCO 133 类和空类，类别与掩膜查询数量须一致。")
    except ValueError:
        raise
    except Exception as exc:
        # ORT native errors can include the entire filepath or arbitrary graph text.
        raise ValueError(f"{ADAPTERS[role]} CPU 推理检查失败，请检查模型文件和运行环境。") from exc
