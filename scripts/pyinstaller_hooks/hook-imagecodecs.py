"""고정밀 TIFF(tifffile)에 필요한 imagecodecs 서브모듈만 수집하고 미사용 코덱을 제외합니다."""
from PyInstaller.utils.hooks import collect_all

# tifffile이 참조하는 TIFF 압축·예측 코덱만 화이트리스트로 유지합니다(_avif·_brunsli·_tiff 등 미사용 50+개 제외).
TIFF_IMAGECODECS_MODULES = frozenset({
    "imagecodecs",
    "imagecodecs.imagecodecs",
    "imagecodecs._shared",
    "imagecodecs._shared_cython",
    "imagecodecs._imcd",
    "imagecodecs._ccitt",
    "imagecodecs._deflate",
    "imagecodecs._zlib",
    "imagecodecs._zstd",
    "imagecodecs._lzma",
    "imagecodecs._jpeg8",
    "imagecodecs._jpeg2k",
    "imagecodecs._webp",
    "imagecodecs._lerc",
    "imagecodecs._png",
    "imagecodecs._jpegxr",
    "imagecodecs._jpegxl",
    "imagecodecs._jetraw",
    "imagecodecs._pixarlog",
})

datas, binaries, hiddenimports = collect_all(
    "imagecodecs",
    include_py_files=False,
    filter_submodules=lambda name: name in TIFF_IMAGECODECS_MODULES,
)
