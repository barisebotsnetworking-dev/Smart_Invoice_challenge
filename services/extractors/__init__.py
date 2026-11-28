"""Engine selection. The default is the local, key-free engine; the app must work with an empty .env."""
import importlib.metadata
import logging

from services.extractors.base import ExtractionError, ExtractionResult, Extractor, PreparedDoc  # noqa: F401
from services.local_parser import PARSER_VERSION

log = logging.getLogger(__name__)


def local_engine_id(cfg) -> str:
    try:
        ocr_v = "rapidocr-" + importlib.metadata.version("rapidocr-onnxruntime")
    except importlib.metadata.PackageNotFoundError:
        ocr_v = "rapidocr-unavailable"
    return (f"local-rules-v{PARSER_VERSION}+{ocr_v}+s{cfg.OCR_MAX_SIDE_LEN}"
            f"-t{cfg.OCR_CONF_THRESHOLD}-p{cfg.OCR_MAX_PAGES}")


def get_extractor(cfg) -> Extractor:
    from services.extractors.local_extractor import LocalExtractor

    engine = (getattr(cfg, "EXTRACTION_ENGINE", "local") or "local").lower()
    if engine not in ("local", "gemini", "auto"):
        log.warning("Unknown EXTRACTION_ENGINE %r, using local", engine)
        engine = "local"
    wants_gemini = engine == "gemini" or (engine == "auto" and bool(cfg.GEMINI_API_KEY))
    if wants_gemini:
        if not cfg.GEMINI_API_KEY:
            log.warning("EXTRACTION_ENGINE=gemini but GEMINI_API_KEY is empty, using local")
        else:
            try:
                import google.genai  # noqa: F401
                from services.extractors.gemini_extractor import GeminiExtractor

                return GeminiExtractor(cfg)
            except ImportError:
                log.warning("google-genai is not installed, using local engine")
    return LocalExtractor(cfg, local_engine_id(cfg))
