"""의미 검색 추론 런타임만 수집하고 예제 모델·변환/양자화 도구를 제외합니다."""
from PyInstaller.utils.hooks import collect_all

EXCLUDED_PREFIXES = (
    "onnxruntime.datasets",
    "onnxruntime.transformers",
    "onnxruntime.quantization",
    "onnxruntime.tools",
)

datas, binaries, hiddenimports = collect_all(
    "onnxruntime",
    exclude_datas=[
        "**/*.onnx",
        "datasets/**",
        "transformers/**",
        "quantization/**",
        "tools/**",
    ],
    filter_submodules=lambda name: not name.startswith(EXCLUDED_PREFIXES),
)
