"""The extractor is local and key-free; the app must work with an empty .env."""
import importlib.metadata

from services.extractors.base import ExtractionError, ExtractionResult, Extractor, PreparedDoc  # noqa: F401
from services.local_parser import PARSER_VERSION


def local_engine_id(cfg) -> str:
    try:
        ocr_v = "rapidocr-" + importlib.metadata.version("rapidocr-onnxruntime")
    except importlib.metadata.PackageNotFoundError:
        ocr_v = "rapidocr-unavailable"
    return (f"local-rules-v{PARSER_VERSION}+{ocr_v}+s{cfg.OCR_MAX_SIDE_LEN}"
            f"-t{cfg.OCR_CONF_THRESHOLD}-p{cfg.OCR_MAX_PAGES}")


def get_extractor(cfg) -> Extractor:
    from services.extractors.local_extractor import LocalExtractor

    return LocalExtractor(cfg, local_engine_id(cfg))
