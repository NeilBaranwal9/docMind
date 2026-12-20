from google.protobuf.internal import containers as _containers
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from collections.abc import Iterable as _Iterable, Mapping as _Mapping
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class QueryRequest(_message.Message):
    __slots__ = ("request_id", "tenant_id", "user_role", "query", "as_of_date", "top_k", "ablation_mode", "query_embedding", "retrieval_only")
    REQUEST_ID_FIELD_NUMBER: _ClassVar[int]
    TENANT_ID_FIELD_NUMBER: _ClassVar[int]
    USER_ROLE_FIELD_NUMBER: _ClassVar[int]
    QUERY_FIELD_NUMBER: _ClassVar[int]
    AS_OF_DATE_FIELD_NUMBER: _ClassVar[int]
    TOP_K_FIELD_NUMBER: _ClassVar[int]
    ABLATION_MODE_FIELD_NUMBER: _ClassVar[int]
    QUERY_EMBEDDING_FIELD_NUMBER: _ClassVar[int]
    RETRIEVAL_ONLY_FIELD_NUMBER: _ClassVar[int]
    request_id: str
    tenant_id: str
    user_role: str
    query: str
    as_of_date: str
    top_k: int
    ablation_mode: str
    query_embedding: _containers.RepeatedScalarFieldContainer[float]
    retrieval_only: bool
    def __init__(self, request_id: _Optional[str] = ..., tenant_id: _Optional[str] = ..., user_role: _Optional[str] = ..., query: _Optional[str] = ..., as_of_date: _Optional[str] = ..., top_k: _Optional[int] = ..., ablation_mode: _Optional[str] = ..., query_embedding: _Optional[_Iterable[float]] = ..., retrieval_only: bool = ...) -> None: ...

class QueryEvent(_message.Message):
    __slots__ = ("stage", "token", "metadata")
    STAGE_FIELD_NUMBER: _ClassVar[int]
    TOKEN_FIELD_NUMBER: _ClassVar[int]
    METADATA_FIELD_NUMBER: _ClassVar[int]
    stage: StageUpdate
    token: TokenChunk
    metadata: MetadataPayload
    def __init__(self, stage: _Optional[_Union[StageUpdate, _Mapping]] = ..., token: _Optional[_Union[TokenChunk, _Mapping]] = ..., metadata: _Optional[_Union[MetadataPayload, _Mapping]] = ...) -> None: ...

class StageUpdate(_message.Message):
    __slots__ = ("stage", "detail", "elapsed_ms")
    STAGE_FIELD_NUMBER: _ClassVar[int]
    DETAIL_FIELD_NUMBER: _ClassVar[int]
    ELAPSED_MS_FIELD_NUMBER: _ClassVar[int]
    stage: str
    detail: str
    elapsed_ms: float
    def __init__(self, stage: _Optional[str] = ..., detail: _Optional[str] = ..., elapsed_ms: _Optional[float] = ...) -> None: ...

class TokenChunk(_message.Message):
    __slots__ = ("delta",)
    DELTA_FIELD_NUMBER: _ClassVar[int]
    delta: str
    def __init__(self, delta: _Optional[str] = ...) -> None: ...

class Citation(_message.Message):
    __slots__ = ("index", "chunk_id", "document_id", "doc_code", "title", "version", "page_number", "section_header", "excerpt", "bbox_json", "effective_from", "effective_to", "access_roles", "content_type")
    INDEX_FIELD_NUMBER: _ClassVar[int]
    CHUNK_ID_FIELD_NUMBER: _ClassVar[int]
    DOCUMENT_ID_FIELD_NUMBER: _ClassVar[int]
    DOC_CODE_FIELD_NUMBER: _ClassVar[int]
    TITLE_FIELD_NUMBER: _ClassVar[int]
    VERSION_FIELD_NUMBER: _ClassVar[int]
    PAGE_NUMBER_FIELD_NUMBER: _ClassVar[int]
    SECTION_HEADER_FIELD_NUMBER: _ClassVar[int]
    EXCERPT_FIELD_NUMBER: _ClassVar[int]
    BBOX_JSON_FIELD_NUMBER: _ClassVar[int]
    EFFECTIVE_FROM_FIELD_NUMBER: _ClassVar[int]
    EFFECTIVE_TO_FIELD_NUMBER: _ClassVar[int]
    ACCESS_ROLES_FIELD_NUMBER: _ClassVar[int]
    CONTENT_TYPE_FIELD_NUMBER: _ClassVar[int]
    index: int
    chunk_id: str
    document_id: str
    doc_code: str
    title: str
    version: str
    page_number: int
    section_header: str
    excerpt: str
    bbox_json: str
    effective_from: str
    effective_to: str
    access_roles: _containers.RepeatedScalarFieldContainer[str]
    content_type: str
    def __init__(self, index: _Optional[int] = ..., chunk_id: _Optional[str] = ..., document_id: _Optional[str] = ..., doc_code: _Optional[str] = ..., title: _Optional[str] = ..., version: _Optional[str] = ..., page_number: _Optional[int] = ..., section_header: _Optional[str] = ..., excerpt: _Optional[str] = ..., bbox_json: _Optional[str] = ..., effective_from: _Optional[str] = ..., effective_to: _Optional[str] = ..., access_roles: _Optional[_Iterable[str]] = ..., content_type: _Optional[str] = ...) -> None: ...

class XRayCandidate(_message.Message):
    __slots__ = ("chunk_id", "document_id", "doc_code", "version", "section_header", "page_number", "bbox_json", "bm25_rank", "vector_rank", "vector_sim", "bm25_score", "rrf_score", "rerank_score", "status")
    CHUNK_ID_FIELD_NUMBER: _ClassVar[int]
    DOCUMENT_ID_FIELD_NUMBER: _ClassVar[int]
    DOC_CODE_FIELD_NUMBER: _ClassVar[int]
    VERSION_FIELD_NUMBER: _ClassVar[int]
    SECTION_HEADER_FIELD_NUMBER: _ClassVar[int]
    PAGE_NUMBER_FIELD_NUMBER: _ClassVar[int]
    BBOX_JSON_FIELD_NUMBER: _ClassVar[int]
    BM25_RANK_FIELD_NUMBER: _ClassVar[int]
    VECTOR_RANK_FIELD_NUMBER: _ClassVar[int]
    VECTOR_SIM_FIELD_NUMBER: _ClassVar[int]
    BM25_SCORE_FIELD_NUMBER: _ClassVar[int]
    RRF_SCORE_FIELD_NUMBER: _ClassVar[int]
    RERANK_SCORE_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    chunk_id: str
    document_id: str
    doc_code: str
    version: str
    section_header: str
    page_number: int
    bbox_json: str
    bm25_rank: int
    vector_rank: int
    vector_sim: float
    bm25_score: float
    rrf_score: float
    rerank_score: float
    status: str
    def __init__(self, chunk_id: _Optional[str] = ..., document_id: _Optional[str] = ..., doc_code: _Optional[str] = ..., version: _Optional[str] = ..., section_header: _Optional[str] = ..., page_number: _Optional[int] = ..., bbox_json: _Optional[str] = ..., bm25_rank: _Optional[int] = ..., vector_rank: _Optional[int] = ..., vector_sim: _Optional[float] = ..., bm25_score: _Optional[float] = ..., rrf_score: _Optional[float] = ..., rerank_score: _Optional[float] = ..., status: _Optional[str] = ...) -> None: ...

class SupersessionAlert(_message.Message):
    __slots__ = ("detected", "old_doc_id", "old_doc_code", "old_version", "old_effective_range", "old_excerpt", "new_doc_id", "new_doc_code", "new_version", "new_effective_range", "new_excerpt", "diff_lines")
    DETECTED_FIELD_NUMBER: _ClassVar[int]
    OLD_DOC_ID_FIELD_NUMBER: _ClassVar[int]
    OLD_DOC_CODE_FIELD_NUMBER: _ClassVar[int]
    OLD_VERSION_FIELD_NUMBER: _ClassVar[int]
    OLD_EFFECTIVE_RANGE_FIELD_NUMBER: _ClassVar[int]
    OLD_EXCERPT_FIELD_NUMBER: _ClassVar[int]
    NEW_DOC_ID_FIELD_NUMBER: _ClassVar[int]
    NEW_DOC_CODE_FIELD_NUMBER: _ClassVar[int]
    NEW_VERSION_FIELD_NUMBER: _ClassVar[int]
    NEW_EFFECTIVE_RANGE_FIELD_NUMBER: _ClassVar[int]
    NEW_EXCERPT_FIELD_NUMBER: _ClassVar[int]
    DIFF_LINES_FIELD_NUMBER: _ClassVar[int]
    detected: bool
    old_doc_id: str
    old_doc_code: str
    old_version: str
    old_effective_range: str
    old_excerpt: str
    new_doc_id: str
    new_doc_code: str
    new_version: str
    new_effective_range: str
    new_excerpt: str
    diff_lines: _containers.RepeatedScalarFieldContainer[str]
    def __init__(self, detected: bool = ..., old_doc_id: _Optional[str] = ..., old_doc_code: _Optional[str] = ..., old_version: _Optional[str] = ..., old_effective_range: _Optional[str] = ..., old_excerpt: _Optional[str] = ..., new_doc_id: _Optional[str] = ..., new_doc_code: _Optional[str] = ..., new_version: _Optional[str] = ..., new_effective_range: _Optional[str] = ..., new_excerpt: _Optional[str] = ..., diff_lines: _Optional[_Iterable[str]] = ...) -> None: ...

class Telemetry(_message.Message):
    __slots__ = ("embed_ms", "bm25_vector_ms", "rerank_ms", "llm_ttft_ms", "llm_total_ms", "rls_role_enforced", "rls_allowed_tags", "total_corpus_chunks", "visible_active_chunks", "superseded_candidates", "model_name")
    EMBED_MS_FIELD_NUMBER: _ClassVar[int]
    BM25_VECTOR_MS_FIELD_NUMBER: _ClassVar[int]
    RERANK_MS_FIELD_NUMBER: _ClassVar[int]
    LLM_TTFT_MS_FIELD_NUMBER: _ClassVar[int]
    LLM_TOTAL_MS_FIELD_NUMBER: _ClassVar[int]
    RLS_ROLE_ENFORCED_FIELD_NUMBER: _ClassVar[int]
    RLS_ALLOWED_TAGS_FIELD_NUMBER: _ClassVar[int]
    TOTAL_CORPUS_CHUNKS_FIELD_NUMBER: _ClassVar[int]
    VISIBLE_ACTIVE_CHUNKS_FIELD_NUMBER: _ClassVar[int]
    SUPERSEDED_CANDIDATES_FIELD_NUMBER: _ClassVar[int]
    MODEL_NAME_FIELD_NUMBER: _ClassVar[int]
    embed_ms: float
    bm25_vector_ms: float
    rerank_ms: float
    llm_ttft_ms: float
    llm_total_ms: float
    rls_role_enforced: str
    rls_allowed_tags: _containers.RepeatedScalarFieldContainer[str]
    total_corpus_chunks: int
    visible_active_chunks: int
    superseded_candidates: int
    model_name: str
    def __init__(self, embed_ms: _Optional[float] = ..., bm25_vector_ms: _Optional[float] = ..., rerank_ms: _Optional[float] = ..., llm_ttft_ms: _Optional[float] = ..., llm_total_ms: _Optional[float] = ..., rls_role_enforced: _Optional[str] = ..., rls_allowed_tags: _Optional[_Iterable[str]] = ..., total_corpus_chunks: _Optional[int] = ..., visible_active_chunks: _Optional[int] = ..., superseded_candidates: _Optional[int] = ..., model_name: _Optional[str] = ...) -> None: ...

class Verification(_message.Message):
    __slots__ = ("abstained", "abstention_reason", "faithfulness_score", "supported_claims", "total_claims", "top_rerank_score")
    ABSTAINED_FIELD_NUMBER: _ClassVar[int]
    ABSTENTION_REASON_FIELD_NUMBER: _ClassVar[int]
    FAITHFULNESS_SCORE_FIELD_NUMBER: _ClassVar[int]
    SUPPORTED_CLAIMS_FIELD_NUMBER: _ClassVar[int]
    TOTAL_CLAIMS_FIELD_NUMBER: _ClassVar[int]
    TOP_RERANK_SCORE_FIELD_NUMBER: _ClassVar[int]
    abstained: bool
    abstention_reason: str
    faithfulness_score: float
    supported_claims: int
    total_claims: int
    top_rerank_score: float
    def __init__(self, abstained: bool = ..., abstention_reason: _Optional[str] = ..., faithfulness_score: _Optional[float] = ..., supported_claims: _Optional[int] = ..., total_claims: _Optional[int] = ..., top_rerank_score: _Optional[float] = ...) -> None: ...

class MetadataPayload(_message.Message):
    __slots__ = ("citations", "xray_candidates", "supersession_alert", "telemetry", "verification")
    CITATIONS_FIELD_NUMBER: _ClassVar[int]
    XRAY_CANDIDATES_FIELD_NUMBER: _ClassVar[int]
    SUPERSESSION_ALERT_FIELD_NUMBER: _ClassVar[int]
    TELEMETRY_FIELD_NUMBER: _ClassVar[int]
    VERIFICATION_FIELD_NUMBER: _ClassVar[int]
    citations: _containers.RepeatedCompositeFieldContainer[Citation]
    xray_candidates: _containers.RepeatedCompositeFieldContainer[XRayCandidate]
    supersession_alert: SupersessionAlert
    telemetry: Telemetry
    verification: Verification
    def __init__(self, citations: _Optional[_Iterable[_Union[Citation, _Mapping]]] = ..., xray_candidates: _Optional[_Iterable[_Union[XRayCandidate, _Mapping]]] = ..., supersession_alert: _Optional[_Union[SupersessionAlert, _Mapping]] = ..., telemetry: _Optional[_Union[Telemetry, _Mapping]] = ..., verification: _Optional[_Union[Verification, _Mapping]] = ...) -> None: ...

class EmbedRequest(_message.Message):
    __slots__ = ("text",)
    TEXT_FIELD_NUMBER: _ClassVar[int]
    text: str
    def __init__(self, text: _Optional[str] = ...) -> None: ...

class EmbedResponse(_message.Message):
    __slots__ = ("embedding", "dimension", "embed_ms", "model")
    EMBEDDING_FIELD_NUMBER: _ClassVar[int]
    DIMENSION_FIELD_NUMBER: _ClassVar[int]
    EMBED_MS_FIELD_NUMBER: _ClassVar[int]
    MODEL_FIELD_NUMBER: _ClassVar[int]
    embedding: _containers.RepeatedScalarFieldContainer[float]
    dimension: int
    embed_ms: float
    model: str
    def __init__(self, embedding: _Optional[_Iterable[float]] = ..., dimension: _Optional[int] = ..., embed_ms: _Optional[float] = ..., model: _Optional[str] = ...) -> None: ...

class IngestRequest(_message.Message):
    __slots__ = ("tenant_id", "doc_code", "version", "title", "category", "access_roles", "effective_from", "effective_to", "supersedes_doc_id", "filename", "storage_path", "pdf_bytes")
    TENANT_ID_FIELD_NUMBER: _ClassVar[int]
    DOC_CODE_FIELD_NUMBER: _ClassVar[int]
    VERSION_FIELD_NUMBER: _ClassVar[int]
    TITLE_FIELD_NUMBER: _ClassVar[int]
    CATEGORY_FIELD_NUMBER: _ClassVar[int]
    ACCESS_ROLES_FIELD_NUMBER: _ClassVar[int]
    EFFECTIVE_FROM_FIELD_NUMBER: _ClassVar[int]
    EFFECTIVE_TO_FIELD_NUMBER: _ClassVar[int]
    SUPERSEDES_DOC_ID_FIELD_NUMBER: _ClassVar[int]
    FILENAME_FIELD_NUMBER: _ClassVar[int]
    STORAGE_PATH_FIELD_NUMBER: _ClassVar[int]
    PDF_BYTES_FIELD_NUMBER: _ClassVar[int]
    tenant_id: str
    doc_code: str
    version: str
    title: str
    category: str
    access_roles: _containers.RepeatedScalarFieldContainer[str]
    effective_from: str
    effective_to: str
    supersedes_doc_id: str
    filename: str
    storage_path: str
    pdf_bytes: bytes
    def __init__(self, tenant_id: _Optional[str] = ..., doc_code: _Optional[str] = ..., version: _Optional[str] = ..., title: _Optional[str] = ..., category: _Optional[str] = ..., access_roles: _Optional[_Iterable[str]] = ..., effective_from: _Optional[str] = ..., effective_to: _Optional[str] = ..., supersedes_doc_id: _Optional[str] = ..., filename: _Optional[str] = ..., storage_path: _Optional[str] = ..., pdf_bytes: _Optional[bytes] = ...) -> None: ...

class IngestResponse(_message.Message):
    __slots__ = ("document_id", "doc_code", "version", "page_count", "chunk_count", "status", "error_message")
    DOCUMENT_ID_FIELD_NUMBER: _ClassVar[int]
    DOC_CODE_FIELD_NUMBER: _ClassVar[int]
    VERSION_FIELD_NUMBER: _ClassVar[int]
    PAGE_COUNT_FIELD_NUMBER: _ClassVar[int]
    CHUNK_COUNT_FIELD_NUMBER: _ClassVar[int]
    STATUS_FIELD_NUMBER: _ClassVar[int]
    ERROR_MESSAGE_FIELD_NUMBER: _ClassVar[int]
    document_id: str
    doc_code: str
    version: str
    page_count: int
    chunk_count: int
    status: str
    error_message: str
    def __init__(self, document_id: _Optional[str] = ..., doc_code: _Optional[str] = ..., version: _Optional[str] = ..., page_count: _Optional[int] = ..., chunk_count: _Optional[int] = ..., status: _Optional[str] = ..., error_message: _Optional[str] = ...) -> None: ...

class DiffRequest(_message.Message):
    __slots__ = ("tenant_id", "user_role", "old_doc_id", "new_doc_id")
    TENANT_ID_FIELD_NUMBER: _ClassVar[int]
    USER_ROLE_FIELD_NUMBER: _ClassVar[int]
    OLD_DOC_ID_FIELD_NUMBER: _ClassVar[int]
    NEW_DOC_ID_FIELD_NUMBER: _ClassVar[int]
    tenant_id: str
    user_role: str
    old_doc_id: str
    new_doc_id: str
    def __init__(self, tenant_id: _Optional[str] = ..., user_role: _Optional[str] = ..., old_doc_id: _Optional[str] = ..., new_doc_id: _Optional[str] = ...) -> None: ...

class DiffLine(_message.Message):
    __slots__ = ("kind", "text", "old_line", "new_line")
    KIND_FIELD_NUMBER: _ClassVar[int]
    TEXT_FIELD_NUMBER: _ClassVar[int]
    OLD_LINE_FIELD_NUMBER: _ClassVar[int]
    NEW_LINE_FIELD_NUMBER: _ClassVar[int]
    kind: str
    text: str
    old_line: int
    new_line: int
    def __init__(self, kind: _Optional[str] = ..., text: _Optional[str] = ..., old_line: _Optional[int] = ..., new_line: _Optional[int] = ...) -> None: ...

class DiffResponse(_message.Message):
    __slots__ = ("old_doc_id", "old_doc_code", "old_version", "old_title", "old_effective_range", "new_doc_id", "new_doc_code", "new_version", "new_title", "new_effective_range", "diff_lines", "unified_diff")
    OLD_DOC_ID_FIELD_NUMBER: _ClassVar[int]
    OLD_DOC_CODE_FIELD_NUMBER: _ClassVar[int]
    OLD_VERSION_FIELD_NUMBER: _ClassVar[int]
    OLD_TITLE_FIELD_NUMBER: _ClassVar[int]
    OLD_EFFECTIVE_RANGE_FIELD_NUMBER: _ClassVar[int]
    NEW_DOC_ID_FIELD_NUMBER: _ClassVar[int]
    NEW_DOC_CODE_FIELD_NUMBER: _ClassVar[int]
    NEW_VERSION_FIELD_NUMBER: _ClassVar[int]
    NEW_TITLE_FIELD_NUMBER: _ClassVar[int]
    NEW_EFFECTIVE_RANGE_FIELD_NUMBER: _ClassVar[int]
    DIFF_LINES_FIELD_NUMBER: _ClassVar[int]
    UNIFIED_DIFF_FIELD_NUMBER: _ClassVar[int]
    old_doc_id: str
    old_doc_code: str
    old_version: str
    old_title: str
    old_effective_range: str
    new_doc_id: str
    new_doc_code: str
    new_version: str
    new_title: str
    new_effective_range: str
    diff_lines: _containers.RepeatedCompositeFieldContainer[DiffLine]
    unified_diff: str
    def __init__(self, old_doc_id: _Optional[str] = ..., old_doc_code: _Optional[str] = ..., old_version: _Optional[str] = ..., old_title: _Optional[str] = ..., old_effective_range: _Optional[str] = ..., new_doc_id: _Optional[str] = ..., new_doc_code: _Optional[str] = ..., new_version: _Optional[str] = ..., new_title: _Optional[str] = ..., new_effective_range: _Optional[str] = ..., diff_lines: _Optional[_Iterable[_Union[DiffLine, _Mapping]]] = ..., unified_diff: _Optional[str] = ...) -> None: ...
