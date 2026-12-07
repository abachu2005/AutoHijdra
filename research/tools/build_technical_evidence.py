"""Pixel-free, positive-allowlist release evidence and source archives.

Historical inputs are never modified or relabelled as reruns. Their original
bytes stay in the canonical repository/cache; only redacted derivatives enter
the public bundle. A manifest hashes members, not itself or a guessed commit.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
from pathlib import Path, PurePosixPath
import re
import stat
import tempfile
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit
import zipfile

RELEASE = "v0.2.1"
#: Release in which the public Rio demo configuration was pinned. The file
#: is part of the frozen v0.1.1 record and is not rewritten for later
#: releases, so its own label is checked against this constant.
RIO_DEMO_CONFIGURATION_RELEASE = "v0.1.1"
ROOT = Path(__file__).resolve().parents[2]
PUBLIC_HOSTS = frozenset({"doi.org", "zenodo.org", "github.com", "raw.githubusercontent.com"})
# Hosts that published documentation and configuration may link to. A link to
# a host that is not listed here is replaced on publication, so a new public
# reference must be added to this list; research/tests/test_technical_evidence.py
# fails when a published file links to a host that is neither listed here nor
# recognised as private, which keeps a link from being dropped unnoticed.
PUBLIC_DOCUMENT_HOSTS = PUBLIC_HOSTS | frozenset({
    # Literature and identifiers
    "arxiv.org", "journals.lww.com", "pmc.ncbi.nlm.nih.gov", "pubmed.ncbi.nlm.nih.gov",
    "www.ncbi.nlm.nih.gov", "www.frontiersin.org", "www.ahajournals.org", "link.springer.com",
    "www.thelancet.com", "www.nature.com", "www.sciencedirect.com", "physionet.org",
    # Datasets, models and their terms
    "huggingface.co", "instance.grand-challenge.org", "www.qure.ai", "headctstudy.qure.ai",
    "www.kaggle.com", "creativecommons.org",
    # Software, licences and community documents
    "www.apache.org", "www.gnu.org", "fsf.org", "www.fsf.org", "opensource.org", "spdx.org", "semver.org",
    "keepachangelog.com", "citation-file-format.github.io", "www.contributor-covenant.org",
    "docs.github.com", "abachu2005.github.io", "www.python.org", "docs.python.org", "pypi.org", "packaging.python.org",
    "docs.astral.sh", "numpy.org", "scipy.org", "simpleitk.org", "nipy.org",
    "pydicom.github.io", "docs.pydantic.dev", "typer.tiangolo.com", "pygments.org",
    "pyinstaller.org", "pytorch.org", "download.pytorch.org", "www.pyqtgraph.org",
    "doc.qt.io", "download.qt.io", "www.qt.io", "code.qt.io",
    "openssl-library.org", "jrsoftware.org", "appimage.org",
    "nifti.nimh.nih.gov", "www.dicomstandard.org", "dicom.nema.org", "www.slicer.org",
    "www.itksnap.org",
})
# Never public, whatever else is true of the link: cloud object stores (the
# first label is an account or bucket name), secret stores, private zones.
PRIVATE_HOST_SUFFIXES = (
    ".core.windows.net", ".vault.azure.net", ".azurewebsites.net", ".azurecr.io",
    ".azure-api.net", ".amazonaws.com", ".cloudflarestorage.com", ".digitaloceanspaces.com",
    ".sharepoint.com", ".local", ".internal", ".lan", ".corp", ".intranet", ".localdomain",
)
PRIVATE_HOSTS = frozenset({"localhost", "storage.googleapis.com", "storage.cloud.google.com"})
# The Internet Archive is cited for licence pages whose original host is gone.
# A snapshot link carries the original address in its path, so it is public
# only when that address would itself be publishable.
ARCHIVE_HOST = "web.archive.org"
_ARCHIVE_SNAPSHOT = re.compile(r"/web/\d{4,14}(?:[a-z]{2}_)?/(https?://.+)", re.I)
# Query parameters that carry a credential: Azure SAS (sig, se, sp, sv, sr, st,
# skoid, ...), AWS/GCS presigned URLs, OAuth and API tokens.
CREDENTIAL_PARAMETER = re.compile(
    r"(?i)^(sig|se|sp|sv|sr|st|spr|sip|ss|srt|skoid|sktid|skt|ske|sks|skv|"
    r"x-(amz|goog)-.*|awsaccesskeyid|expires|signature|googleaccessid|"
    r".*(token|secret|password|passwd|credential|signature|api[_-]?key|auth).*|key|code|sas)$"
)
_URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s<>`\"']+")
_LOCAL_PATH = re.compile(
    r"(?<![A-Za-z0-9_.~/\\-])(?:"
    r"[A-Za-z]:[\\/]"                      # Windows drive path
    r"|\\\\[A-Za-z0-9._$-]+\\"            # UNC share
    r"|/(?:Users|home|mnt|private|tmp|var|opt|root|Volumes|scratch)/"
    r")[^\s`\"<>|*]*"
)
_BARE_PRIVATE_HOST = re.compile(
    r"(?i)(?<![A-Za-z0-9.-])(?:[A-Za-z0-9-]+\.)+(?:core\.windows\.net|vault\.azure\.net|"
    r"azurewebsites\.net|azurecr\.io|amazonaws\.com|cloudflarestorage\.com|"
    r"digitaloceanspaces\.com|sharepoint\.com)(?::\d+)?(?:/[^\s`\"<>)]*)?"
)
_PRIVATE_IPV4 = re.compile(
    r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|169\.254|127\.\d{1,3})"
    r"\.\d{1,3}\.\d{1,3}(?![\d.]*\d)(?::\d+)?"
)
_CONNECTION_STRING = re.compile(
    r"(?i)\b(?:AccountName|AccountKey|SharedAccessSignature|SharedAccessKey|"
    r"DefaultEndpointsProtocol|EndpointSuffix)=[^;\s`\"']+;?"
)
FORBIDDEN_COMPONENTS = frozenset({
    "epilepsy_prognosis", "scims_data", "loyola", ".git", ".env",
    "__pycache__", "node_modules",
})
SENSITIVE_KEY = re.compile(
    r"(patient|mrn|accession|birth|reader_id|source_path|dicom_path|"
    r"image_path|mask_path|endpoint|azure_blob|credential|secret|token|password|"
    r"command|traceback|failure_detail|hostname|username|api_key|authorization|cookie)", re.I
)
SAFE_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:+ -]{0,180}$")
HISTORICAL_FILES = (
    "research/aans/evidence/swin-replication-v1/summary.json",
    "research/aans/evidence/swin-replication-v1/artifact_audit.json",
    "research/aans/evidence/swin-replication-v1/records.json",
    "research/aans/evidence/swin-replication-v1/run_spec.json",
    "research/aans/evidence/decoder-record.json",
    "research/aans/evidence/decoder-selection-decision.json",
    ".research-cache/estimated-hijdra-20261005/summary.json",
    ".research-cache/estimated-hijdra-20261005/source_inventory.json",
    ".research-cache/estimated-hijdra-20261005/records.json",
    ".research-cache/swin-scoring-20261005/records.json",
    ".research-cache/swin-scoring-20261005/summary.json",
    ".research-cache/swin-scoring-20261005/score_summary.json",
    ".research-cache/swin-scoring-20261005/run_spec.json",
    "research/reproducibility/paused_ct_only_failure.json",
    "research/reproducibility/rio_integrity_audit.json",
) + tuple(f".research-cache/estimated-hijdra-20261005/sah_rhuh_{index:03d}.json"
          for index in range(1, 101))
SOURCE_EXACT = (
    ".gitattributes", ".gitignore",
    "LICENSE", "NOTICE", "THIRD_PARTY_NOTICES.md", "README.md", "pyproject.toml", "uv.lock",
    "CITATION.cff", "CHANGELOG.md", "CONTRIBUTING.md", "CODE_OF_CONDUCT.md", "SECURITY.md",
    ".github/PULL_REQUEST_TEMPLATE.md",
    "docs/TECHNICAL_REPRODUCIBILITY.md", "docs/THIRD_PARTY_ASSETS.md",
    "research/__init__.py", "research/tools/__init__.py",
    "research/tools/build_technical_evidence.py",
    "research/tools/technical_demo.py",
    "research/tests/test_technical_evidence.py",
    "research/tools/run_public_ct_evaluation.py",
    "research/tools/public_dataset_ingest.py",
    "research/tools/stage_public_archives.py",
    "research/tools/benchmark_contracts.py",
    "research/reproducibility/v2/public_ct_v2_records.zip",
)
#: The published ignore file is written by the builder, not copied: a
#: maintainer's own file may name private directories. It keeps build
#: products, caches and medical images out of a public checkout's commits.
PUBLIC_GITIGNORE = b"""\
__pycache__/
*.py[cod]
*.egg-info/
.pytest_cache/
.mypy_cache/
.venv/
dist/
build/
.research-cache/
.DS_Store
.env
# Medical images and model weights are never committed.
*.nii
*.nii.gz
*.dcm
*.pth
*.pt
*.ckpt
"""
#: Zip files of case records of public dataset scans. Each is published byte
#: for byte after every member has been parsed and checked for machine-specific
#: text; nothing else may be inside.
PUBLIC_RECORD_ARCHIVES = frozenset({
    "research/reproducibility/v2/public_ct_v2_records.zip",
})
SOURCE_TREES = (
    ("src/autohijdra", ".py"), ("src/autohijdra/resources", ".json"),
    ("tests", ".py"), ("research/tools", ".py"), ("research/tests", ".py"),
    ("packaging", ".py"), ("packaging", ".spec"), ("packaging", ".iss"),
    ("packaging", ".json"), ("packaging", ".sh"), ("packaging", ".md"),
    ("packaging/download", ".html"),
    ("packaging/licenses", ".txt"), ("packaging/licenses", ".rst"),
    ("packaging/licenses", ".md"), ("src/autohijdra/resources", ".md"),
    (".github/workflows", ".yml"), (".github/workflows", ".yaml"),
    (".github/ISSUE_TEMPLATE", ".yml"), (".github/ISSUE_TEMPLATE", ".md"),
    ("docs", ".md"), ("resources", ".json"),
    ("research/examples", ".json"), ("research/examples", ".md"),
    ("research/reproducibility", ".json"), ("research/golden", ".json"),
    ("research/schema", ".json"), ("research/protocols", ".md"),
    ("research/protocols/public_ct_v2", ".json"),
)
#: Files published byte for byte. They hold identifiers of public dataset
#: cases and written reasons, which the general JSON redaction would remove;
#: each is refused if it contains machine-specific text.
VERBATIM_PUBLIC_JSON_PREFIXES = (
    "research/protocols/public_ct_v2/", "research/reproducibility/v2/",
    "research/reproducibility/closure-v021/",
)
# These tests need private manuscript builders or prebuilt spreadsheet binaries.
# Runtime and research-tool tests remain runnable without publishing those inputs.
SOURCE_EXCLUDED = frozenset({
    "research/tests/test_author_review_evidence.py",
    "research/tests/test_swin_abstract.py",
    "research/tests/test_research_package.py",
    "research/tests/test_rio_freeze_audit.py",  # requires private historical cache
    # Uploads to a private storage location named in its source; kept unchanged
    # locally because a historical record pins its hash.
    "research/tools/run_swin_replication.py",
    "research/protocols/aans_internal_evaluation.md",
})
REQUIRED_SOURCE_MEMBERS = frozenset({
    "LICENSE", "README.md", "pyproject.toml",
    "research/__init__.py", "research/tools/__init__.py",
    "research/tools/build_technical_evidence.py", "research/tools/technical_demo.py",
    "research/tools/rebuild_public_evidence.py",
    "research/tests/test_public_evidence_rebuild.py",
    "research/tools/verify_assisted_workflow.py",
    "research/tools/run_public_ct_evaluation.py", "research/tools/public_dataset_ingest.py",
    "research/tests/test_technical_evidence.py",
    "tests/test_domain.py", "src/autohijdra/domain.py",
    "packaging/autohijdra.spec", "packaging/verify_build.py",
    "packaging/check_golden_verification.py", ".github/workflows/test.yml",
    "packaging/licenses/Python-3.11.15-ACKNOWLEDGEMENTS.rst",
    "packaging/licenses/SOURCES.md",
    "docs/TECHNICAL_REPRODUCIBILITY.md", "resources/datasets.json",
    "research/reproducibility/rio_demo.json",
    "research/golden/assisted_verification.json", "research/golden/source_manifest.json",
    "research/protocols/public_ct_technical_evaluation.md",
})
EVIDENCE_DOCUMENT_TREES = (
    ("research/protocols", ".md"), ("research/golden", ".json"),
    ("research/protocols/public_ct_v2", ".json"), ("research/reproducibility/v2", ".json"),
)


#: Optional local list of names (one per line, "#" for comments) that must not
#: be published: storage accounts, internal hosts and the like. The list lives
#: outside the publication allowlist, so a checkout of the public repository
#: has none and checks nothing.
PRIVATE_IDENTIFIER_FILE = "infra/private-identifiers.txt"
PRIVATE_IDENTIFIER_MARK = "[private-identifier]"


def private_identifiers(root: Path) -> tuple[str, ...]:
    path = root / PRIVATE_IDENTIFIER_FILE
    if not path.is_file():
        return ()
    names = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    names = [name for name in names if name and not name.startswith("#")]
    if any(len(name) < 6 for name in names):
        raise ValueError("private identifiers shorter than six characters match too much")
    return tuple(names)


def _without_private_identifiers(data: bytes, identifiers: Sequence[str]) -> bytes:
    """Replace listed names in prose; used for Markdown only."""
    if not identifiers:
        return data
    text = data.decode("utf-8")
    for name in identifiers:
        text = re.sub(re.escape(name), PRIVATE_IDENTIFIER_MARK, text, flags=re.I)
    return text.encode()


def refuse_private_identifiers(members: Mapping[str, bytes], identifiers: Sequence[str]) -> None:
    """Fail before an archive is written if any member carries a listed name."""
    needles = [name.lower().encode() for name in identifiers]
    if not needles:
        return

    def carries(data: bytes) -> bool:
        lowered = data.lower()
        return any(needle in lowered for needle in needles)

    for name, data in members.items():
        found = carries(data)
        if not found and name.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as nested:
                found = any(carries(nested.read(info)) for info in nested.infolist())
        if found:
            raise ValueError(
                f"{name} contains a name listed in {PRIVATE_IDENTIFIER_FILE}; "
                "remove it from the file or exclude the file from publication")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_relative_name(name: str) -> str:
    """Reject ambiguity, traversal, absolute/Windows paths, and excluded trees."""
    if not isinstance(name, str) or not name or "\\" in name or ":" in name:
        raise ValueError("unsafe relative member name")
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("unsafe relative member name")
    if any(part.endswith((" ", ".")) or re.fullmatch(
            r"(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part) for part in parts):
        raise ValueError("ambiguous portable member name")
    if any(part.casefold() in FORBIDDEN_COMPONENTS for part in parts):
        raise ValueError("excluded member name")
    if PurePosixPath(name).is_absolute() or any(ord(c) < 32 for c in name):
        raise ValueError("unsafe relative member name")
    return name


def checked_file(root: Path, name: str) -> Path:
    name = safe_relative_name(name)
    root = root.resolve()
    path = root / name
    current = root
    for part in PurePosixPath(name).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("symlink inputs are not permitted")
    if not path.is_file() or not path.resolve().is_relative_to(root):
        raise ValueError(f"missing regular input: {name}")
    return path


def redact_public(value: Any) -> Any:
    """Keep structured measurements; drop identifier/path keys and free text.

    No substring replacement is used: arbitrary path-bearing strings, internal
    URLs, and prose are removed wholesale. Canonical hashes link the derivative
    back to original data, which is retained outside the public archive.
    """
    if isinstance(value, dict):
        return {
            key: redact_public(item)
            for key, item in value.items()
            if isinstance(key, str) and SAFE_TOKEN.fullmatch(key)
            and not SENSITIVE_KEY.search(key)
            and key.casefold() not in {"image", "reference", "path", "platform", "python", "error", "case_id"}
        }
    if isinstance(value, list):
        return [redact_public(item) for item in value]
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        if value == "synthetic_not_a_patient":
            return value
        parsed = urlsplit(value)
        if parsed.scheme == "https" and parsed.hostname in PUBLIC_HOSTS:
            if not parsed.username and not parsed.password and not parsed.query and not parsed.fragment:
                return value
        if SAFE_TOKEN.fullmatch(value) and not SENSITIVE_KEY.search(value):
            return value
    return "[redacted]"


def json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def public_source_manifest(value: Any, root: Path) -> dict[str, str]:
    """Preserve digest maps with portable, allowlisted repository names.

    General redaction intentionally drops path keys. Source manifests instead
    normalize absolute checkout prefixes, retaining every eligible file digest.
    Patient/image paths cannot become source members through this conversion.
    """
    if not isinstance(value, dict):
        raise ValueError("source manifest must be a filename-to-SHA256 object")
    result: dict[str, str] = {}
    for original, digest in value.items():
        if not isinstance(original, str) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("source manifest entries require names and SHA256 digests")
        name = original.replace("\\", "/")
        if name.startswith("/") or re.match(r"^[A-Za-z]:/", name):
            candidates = []
            for anchor in ("src/", "tests/", "research/", "packaging/", ".github/", "docs/", "resources/"):
                if "/" + anchor in name:
                    candidates.append(anchor + name.rsplit("/" + anchor, 1)[1])
            absolute_root = root.resolve().as_posix() + "/"
            if name.startswith(absolute_root):
                candidates.insert(0, name[len(absolute_root):])
            basename = name.rsplit("/", 1)[-1]
            if basename in SOURCE_EXACT:
                candidates.append(basename)
            name = next((candidate for candidate in candidates if source_name_allowed(candidate)), "")
        if not name:
            continue
        try:
            allowed = source_name_allowed(name)
        except ValueError:
            allowed = False
        if not allowed:
            continue
        if name in result and result[name] != digest:
            raise ValueError("source manifest relative-name collision")
        result[name] = digest
    if value and not result:
        raise ValueError("source manifest has no eligible relative source hashes")
    return dict(sorted(result.items()))


def host_is_private(host: str | None) -> bool:
    """True for hosts that must never be published: object stores, private zones, addresses."""
    host = (host or "").lower().rstrip(".")
    return (not host or "." not in host or host in PRIVATE_HOSTS
            or host.endswith(PRIVATE_HOST_SUFFIXES)
            or re.fullmatch(r"[0-9.]+", host) is not None or ":" in host)


def url_is_public(value: str) -> bool:
    """A link that may be published unchanged.

    It must be https, name a host on ``PUBLIC_DOCUMENT_HOSTS``, carry no user
    name, password or explicit port, and no query parameter that looks like a
    credential (a SAS or presigned-URL signature, a token, a long opaque
    value). An ordinary query such as ``?download=1`` and a fragment are fine.
    """
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or parsed.username or parsed.password or port not in (None, 443):
        return False
    if host == ARCHIVE_HOST:
        snapshot = _ARCHIVE_SNAPSHOT.fullmatch(parsed.path)
        if snapshot is None or parsed.query:
            return False
        original = snapshot.group(1)
        # Archived pages are often plain http; the snapshot itself is served over https.
        return url_is_public("https://" + original.split("://", 1)[1])
    if host_is_private(host) or host not in PUBLIC_DOCUMENT_HOSTS:
        return False
    for item in filter(None, re.split(r"[&;]", parsed.query)):
        key, _, parameter = item.partition("=")
        if CREDENTIAL_PARAMETER.fullmatch(key) or len(parameter) > 40 or "%2F" in parameter.upper():
            return False
    return True


def document_urls(text: str) -> list[str]:
    """Every ``scheme://`` link in prose, without trailing sentence punctuation."""
    return [_trim_url(match.group(0)) for match in _URL.finditer(text)]


def _trim_url(value: str) -> str:
    while value:
        last = value[-1]
        if last in ".,;:!?*_|\\" or (last in ")]}" and value.count(last) > value.count(
                {")": "(", "]": "[", "}": "{"}[last])):
            value = value[:-1]
        else:
            break
    return value


def _redact_local(text: str) -> str:
    """Local paths, object-store hosts, private addresses and connection strings."""
    home = str(Path.home())
    if len(home) > 1:
        text = text.replace(home, "[local-path]")
    text = _CONNECTION_STRING.sub("[endpoint-redacted]", text)
    # Sentence punctuation after a path belongs to the prose, not to the path.
    text = _LOCAL_PATH.sub(
        lambda match: "[local-path]" + match.group(0)[len(match.group(0).rstrip(".,;:)]")):],
        text)
    text = _BARE_PRIVATE_HOST.sub("[endpoint-redacted]", text)
    return _PRIVATE_IPV4.sub("[endpoint-redacted]", text)


def redact_document_text(text: str) -> str:
    """Publishable prose: public links survive; private details do not.

    Links are classified one by one (see ``url_is_public``); anything else with
    a scheme (http, s3, az, abfss, ssh, file, ...) or an unlisted or private
    host becomes ``[endpoint-redacted]``. Outside links, absolute local paths
    (Windows drive and UNC paths, POSIX home, mount and temporary directories,
    this machine's home directory) become ``[local-path]``; bare object-store
    host names, private-range addresses and storage connection strings become
    ``[endpoint-redacted]``. Relative repository paths, ``~/`` examples, DOIs,
    dates and version numbers are left alone.
    """
    pieces: list[str] = []
    position = 0
    for match in _URL.finditer(text):
        url = _trim_url(match.group(0))
        pieces.append(_redact_local(text[position:match.start()]))
        pieces.append(url if url_is_public(url) else "[endpoint-redacted]")
        position = match.start() + len(url)
    pieces.append(_redact_local(text[position:]))
    return "".join(pieces)


def public_document(data: bytes) -> bytes:
    """Retain technical prose while stripping host paths/internal endpoints."""
    return redact_document_text(data.decode("utf-8")).encode()


def _public_json_member(root: Path, name: str) -> bytes:
    path = checked_file(root, name)
    payload = json.loads(path.read_text(encoding="utf-8"))
    if name.endswith("/source_manifest.json"):
        return json_bytes(public_source_manifest(payload, root))
    if name.startswith(VERBATIM_PUBLIC_JSON_PREFIXES):
        from research.tools.build_v2_evidence import require_public_text
        require_public_text(payload)
        if name.startswith("research/reproducibility/closure-v021/"):
            check_closure_member(name, path.read_bytes())
        return path.read_bytes()
    if name == "research/reproducibility/rio_demo.json":
        # Public upstream archive names are configuration, not local patient
        # paths. Exempt only this pinned record's two known members.
        expected_case = {
            "ct_member": "subarachnoid_hemorrhage_rhuh/sah_rhuh_001/sah_rhuh_001_ct.nii.gz",
            "reference_member": "subarachnoid_hemorrhage_rhuh/sah_rhuh_001/sah_rhuh_001_seg.nii.gz",
        }
        contract = {
            "schema_version": "1.0", "release": RIO_DEMO_CONFIGURATION_RELEASE,
            "record_id": "8228847",
            "record_url": "https://zenodo.org/records/8228847",
            "metadata_url": "https://zenodo.org/api/records/8228847",
            "archive_name": "subarachnoid_hemorrhage_rhuh.rar",
        }
        if not isinstance(payload, dict):
            raise ValueError("public RIO demo configuration must be an object")
        case = payload.get("case")
        if not isinstance(case, dict) or set(case) != set(expected_case):
            raise ValueError("public RIO demo requires exactly the CT/reference pair")
        for member in case.values():
            safe_relative_name(member)
        if case != expected_case or any(payload.get(key) != value for key, value in contract.items()):
            raise ValueError("public RIO demo upstream contract mismatch")
        public = redact_public(payload)
        public["case"] = expected_case
        return json_bytes(public)
    schema_keys = None
    if name == "research/schema/study_schema.json":
        # These are table-grain declarations, not records. Only this schema's
        # structural /keys map is exempt from identifier-key redaction.
        schema_keys = payload.get("keys") if isinstance(payload, dict) else None
        roles = {"patient", "scan", "run", "review", "reference"}
        identifiers = {"study_id", "scan_id", "run_id", "reader_id", "revision_id"}
        if (not isinstance(schema_keys, dict) or set(schema_keys) != roles
                or any(not isinstance(fields, list) or not fields
                       or any(not isinstance(field, str) or field not in identifiers
                              for field in fields)
                       or len(fields) != len(set(fields))
                       for fields in schema_keys.values())):
            raise ValueError("study schema keys must contain structural identifier declarations")
    if name.startswith(("resources/", "src/autohijdra/resources/", "packaging/", "research/schema/",
                        "research/examples/")):
        def configuration(value: Any) -> Any:
            # Configuration keeps its prose and its public links (a download
            # link may carry an ordinary query such as ?download=1); local
            # paths, private endpoints and credentials are replaced by value.
            if isinstance(value, dict):
                return {key: configuration(item) for key, item in value.items()
                        if not SENSITIVE_KEY.search(key)}
            if isinstance(value, list):
                return [configuration(item) for item in value]
            if isinstance(value, str):
                return redact_document_text(value)
            return value
        public = configuration(payload)
        if schema_keys is not None:
            public["keys"] = schema_keys
        return json_bytes(public)
    return json_bytes(redact_public(payload))


def check_record_archive(data: bytes) -> None:
    """Refuse a case-record zip unless every member is publishable JSON."""
    from research.tools.build_v2_evidence import require_public_text

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        infos = archive.infolist()
        if not infos or len({info.filename for info in infos}) != len(infos):
            raise ValueError("record archive is empty or has duplicate members")
        for info in infos:
            mode = info.external_attr >> 16
            if (info.is_dir() or info.flag_bits & 1 or stat.S_ISLNK(mode)
                    or "/" in info.filename or not info.filename.endswith("-records.json")):
                raise ValueError("record archive may hold only top-level record JSON files")
            safe_relative_name(info.filename)
            require_public_text(json.loads(archive.read(info)))


def public_record_archive(root: Path, name: str) -> bytes:
    """Bytes of an allowlisted case-record zip, after checking its members."""
    if name not in PUBLIC_RECORD_ARCHIVES:
        raise ValueError("record archive outside positive allowlist")
    data = checked_file(root, name).read_bytes()
    check_record_archive(data)
    return data


def _archive(destination: Path, members: Mapping[str, bytes], *, kind: str,
             metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Write a deterministic, exclusive archive; every member is inventoried."""
    if destination.exists():
        raise FileExistsError("refusing to replace archive")
    files = {}
    for name, data in sorted(members.items()):
        safe_relative_name(name)
        if name == "manifest.json":
            raise ValueError("manifest is reserved")
        files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    manifest = {
        "schema_version": "1.0", "release": RELEASE, "kind": kind,
        "pixel_free": True, "files": files, **metadata,
        "hash_contract": "Relative member hashes; manifest excluded from its own inventory. No commit inference.",
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(destination, "x", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted({**members, "manifest.json": json_bytes(manifest)}.items()):
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                archive.writestr(info, data)
        validate_archive(destination)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    return {"archive": destination.name, "sha256": sha256(destination), "manifest": manifest}


def validate_archive(path: Path, *, max_bytes: int = 128 * 1024 * 1024) -> dict[str, Any]:
    """Validate all names, inventory, type, size, hashes and completion gates."""
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        names = [safe_relative_name(info.filename) for info in infos]
        if len(names) != len({name.casefold() for name in names}) or "manifest.json" not in names:
            raise ValueError("duplicate members or missing manifest")
        if sum(info.file_size for info in infos) > max_bytes:
            raise ValueError("archive exceeds uncompressed size limit")
        for info in infos:
            mode = info.external_attr >> 16
            if info.is_dir() or stat.S_ISLNK(mode) or stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                raise ValueError("archive must contain regular files only")
            if info.flag_bits & 1:
                raise ValueError("encrypted members not permitted")
        manifest = json.loads(archive.read("manifest.json"))
        if not isinstance(manifest, dict) or manifest.get("schema_version") != "1.0":
            raise ValueError("missing or unsupported archive schema_version")
        archived_release = manifest.get("release")
        if archived_release not in {RELEASE, "v0.1.1", "v0.2.0"} or manifest.get("pixel_free") is not True:
            raise ValueError("wrong release or missing pixel-free contract")
        inventory = manifest.get("files", {})
        if set(inventory) != set(names) - {"manifest.json"}:
            raise ValueError("manifest inventory does not match archive")
        kind = manifest.get("kind")
        for name, entry in inventory.items():
            if kind == "technical_evidence" and not (
                name in {"current/verification.json", "current/public_evaluation.json",
                         "current/synthetic_demo.json", "current/source_manifest.json"}
                or (name.startswith("historical/") and name.endswith(".json"))
                or name in PUBLIC_RECORD_ARCHIVES
                or closure_name_allowed(name)
                or (name not in SOURCE_EXCLUDED and any(
                    name.startswith(prefix + "/") and name.endswith(suffix)
                    for prefix, suffix in EVIDENCE_DOCUMENT_TREES))
            ):
                raise ValueError("member outside evidence allowlist")
            if kind == "public_source" and not source_name_allowed(name):
                raise ValueError("member outside source allowlist")
            data = archive.read(name)
            if len(data) != entry["bytes"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
                raise ValueError("member checksum mismatch")
            if closure_name_allowed(name):
                check_closure_member(name, data)
            if name.endswith(".zip"):
                if name not in PUBLIC_RECORD_ARCHIVES:
                    raise ValueError("nested archive outside positive allowlist")
                check_record_archive(data)
        if kind == "technical_evidence":
            required = {"current/verification.json", "current/public_evaluation.json", "current/synthetic_demo.json"}
            if not required.issubset(inventory) or manifest.get("completion") not in ("complete", "partial"):
                raise ValueError("incomplete evidence bundle")
            _validate_current(json.loads(archive.read("current/verification.json")), "verification")
            evaluation = json.loads(archive.read("current/public_evaluation.json"))
            _validate_current(evaluation, "public_evaluation")
            if (manifest["completion"] == "partial") != (evaluation.get("status") == "partial"):
                raise ValueError("bundle completion label disagrees with evaluation")
            from research.tools.technical_demo import verify_synthetic_result
            verify_synthetic_result(json.loads(archive.read("current/synthetic_demo.json")))
        elif kind != "public_source":
            raise ValueError("unknown archive kind")
        elif not (
            (REQUIRED_SOURCE_MEMBERS if archived_release == RELEASE else
             REQUIRED_SOURCE_MEMBERS - {
                 "research/tools/rebuild_public_evidence.py",
                 "research/tests/test_public_evidence_rebuild.py",
                 "packaging/licenses/Python-3.11.15-ACKNOWLEDGEMENTS.rst",
                 "packaging/licenses/SOURCES.md",
             }) | {"source_inventory.json"}
        ).issubset(inventory):
            raise ValueError("incomplete public source archive")
        if kind == "public_source":
            recorded = json.loads(archive.read("source_inventory.json"))
            expected = {name: entry["sha256"] for name, entry in inventory.items()
                        if name != "source_inventory.json"}
            if recorded != expected:
                raise ValueError("source inventory does not match archive manifest")
        closure = {name for name in inventory if name.startswith(
            "research/reproducibility/closure-v021/")}
        if closure:
            from research.tools.rebuild_public_evidence import DIRECTORY, MEMBERS
            if not {f"{DIRECTORY}/{name}" for name in MEMBERS}.issubset(closure):
                raise ValueError("incomplete closure reproduction members")
    return manifest


def extract_archive(path: Path, destination: Path) -> dict[str, Any]:
    """Validate first, then extract without extractall or overwrite/symlinks."""
    manifest = validate_archive(path)
    if destination.exists():
        raise FileExistsError("extraction destination must be absent")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Isolated staging prevents an invalid member from leaving a partial tree.
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        staging = Path(temporary) / "bundle"
        staging.mkdir()
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                target = staging / safe_relative_name(name)
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(archive.read(name))
        staging.rename(destination)
    return manifest


def closure_name_allowed(name: str) -> bool:
    from research.tools.rebuild_public_evidence import DIRECTORY, MEMBERS
    allowed = MEMBERS | {"registration_timing_summary.json",
                         "public_evaluation_release_record.json"}
    return name.startswith(DIRECTORY + "/") and name[len(DIRECTORY) + 1:] in allowed


def check_closure_member(name: str, data: bytes) -> None:
    """Do not redact reproducible inputs; refuse sensitive text instead."""
    from research.tools.build_v2_evidence import require_public_text
    if not closure_name_allowed(name):
        raise ValueError("closure member outside positive allowlist")
    text = data.decode("utf-8")
    require_public_text(json.loads(text) if name.endswith(".json") else text)
    if (_BARE_PRIVATE_HOST.search(text) or _PRIVATE_IPV4.search(text)
            or _CONNECTION_STRING.search(text)
            or any(not url_is_public(url) for url in document_urls(text))):
        raise ValueError("sensitive closure reproduction text")


def source_name_allowed(name: str) -> bool:
    safe_relative_name(name)
    if name.startswith("research/reproducibility/closure-v021/"):
        return closure_name_allowed(name)
    if name in SOURCE_EXCLUDED:
        return False
    return name in SOURCE_EXACT or name == "source_inventory.json" or any(
        name.startswith(prefix + "/") and name.endswith(suffix)
        for prefix, suffix in SOURCE_TREES
    )


def build_public_source_archive(root: Path, destination: Path, *,
                                extra_source_files: Sequence[str] = ()) -> dict[str, Any]:
    """Package only code/config/docs on the positive source allowlist.

    Additional entrypoints must already be explicitly named in SOURCE_EXACT;
    callers cannot expand the allowlist with arbitrary paths.
    """
    if extra_source_files:
        # Require parent integration to extend SOURCE_EXACT explicitly: callers
        # cannot bypass the durable public allowlist with arbitrary paths.
        if any(not source_name_allowed(name) for name in extra_source_files):
            raise ValueError("additional source files must be in the positive allowlist")
    names = {name for name in SOURCE_EXACT if (root / name).is_file()}
    for prefix, suffix in SOURCE_TREES:
        names.update(path.relative_to(root).as_posix() for path in (root / prefix).rglob("*")
                     if path.is_file() and path.name.endswith(suffix))
    from research.tools.rebuild_public_evidence import DIRECTORY, MEMBERS
    names.update(f"{DIRECTORY}/{name}" for name in MEMBERS if (root / DIRECTORY / name).is_file())
    timing = f"{DIRECTORY}/registration_timing_summary.json"
    if (root / timing).is_file():
        names.add(timing)
    names = {name for name in names if source_name_allowed(name)}
    if not REQUIRED_SOURCE_MEMBERS.issubset(names):
        raise ValueError("required source files missing")
    members = {}
    identifiers = private_identifiers(root)
    for name in sorted(names):
        path = checked_file(root, name)
        if name.endswith(".json"):
            members[name] = _public_json_member(root, name)
        elif name.endswith(".md"):
            members[name] = _without_private_identifiers(
                public_document(path.read_bytes()), identifiers)
        elif name.endswith(".zip"):
            members[name] = public_record_archive(root, name)
        else:
            members[name] = path.read_bytes()
        if closure_name_allowed(name):
            check_closure_member(name, members[name])
    members[".gitignore"] = PUBLIC_GITIGNORE
    # Dataset metadata is derived, never copy internal storage endpoints.
    dataset = checked_file(root, "resources/datasets.json")
    members["research/reproducibility/datasets.public.json"] = json_bytes(
        redact_public(json.loads(dataset.read_text(encoding="utf-8"))))
    refuse_private_identifiers(members, identifiers)
    members["source_inventory.json"] = json_bytes({
        name: hashlib.sha256(data).hexdigest() for name, data in sorted(members.items())
    })
    return _archive(destination, members, kind="public_source", metadata={
        "license": "Apache-2.0; third-party dataset license checked separately",
        "dataset_metadata_origin": {"name": "resources/datasets.json", "sha256": sha256(dataset)},
        "published_test_selection": {
            "included": ["tests", "research/tests"],
            "excluded": sorted(name for name in SOURCE_EXCLUDED if name.endswith(".py")),
            "reason": "Manuscript generators, prebuilt spreadsheet binaries and private cached inputs are not published.",
        },
    })


def _validate_current(payload: Mapping[str, Any], role: str) -> None:
    if not isinstance(payload, Mapping):
        raise ValueError(f"{role} must be an object")
    if payload.get("release") != RELEASE:
        raise ValueError(f"{role} must explicitly attest release {RELEASE}")
    statuses = ("passed", "verified", "completed", "partial") if role == "public_evaluation" else ("passed", "verified", "completed")
    if payload.get("status") not in statuses:
        raise ValueError(f"{role} is not complete")
    if payload.get("historical") is not False:
        raise ValueError(f"{role} must explicitly be a current, nonhistorical run")
    if role == "public_evaluation":
        attempted, completed, failed = (payload.get(key) for key in ("attempted", "completed", "failed"))
        abstained = payload.get("abstained", 0)
        if any(type(n) is not int or n < 0 for n in (attempted, completed, failed, abstained)):
            raise ValueError("public evaluation requires terminal counts")
        if attempted <= 0 or completed + failed + abstained != attempted:
            raise ValueError("public evaluation terminal counts are inconsistent")
        denominator = payload.get("denominator", payload.get("planned_cases", attempted))
        if type(denominator) is not int or denominator < attempted:
            raise ValueError("public evaluation denominator is invalid")
        partial = payload.get("status") == "partial"
        if partial:
            if (payload.get("partial") is not True or payload.get("completion") != "partial"
                    or not isinstance(payload.get("partial_reason"), str)
                    or not payload["partial_reason"].strip() or denominator == attempted):
                raise ValueError("partial evaluation requires explicit label, reason and unfinished denominator")
            if payload.get("remaining_cases") != denominator - attempted:
                raise ValueError("partial evaluation remaining count mismatch")
        elif denominator != attempted or payload.get("partial") is True or payload.get("completion") == "partial":
            raise ValueError("unfinished public evaluation cannot be marked complete")
        if payload.get("independent_validation") is not False:
            raise ValueError("public technical evaluation must not claim independent validation")


def build_technical_evidence(root: Path, destination: Path, *, verification: Path,
                             public_evaluation: Path, synthetic_demo: Path,
                             historical_files: Sequence[str] = HISTORICAL_FILES,
                             source_manifest: Path | None = None) -> dict[str, Any]:
    """Build only after current verification, public evaluation and demo exist.

    API inputs are JSON records, not images or case folders. Historical records
    stay canonical where they are; their safe derivatives link back by relative
    name and exact original-byte SHA-256. No git command is run.
    """
    members: dict[str, bytes] = {}
    identifiers = private_identifiers(root)
    completion = "complete"
    for role, path in (("verification", verification), ("public_evaluation", public_evaluation),
                       ("synthetic_demo", synthetic_demo)):
        if path.is_symlink() or not path.is_file():
            raise ValueError("current evidence must be a regular JSON file")
        payload = json.loads(path.read_text(encoding="utf-8"))
        if role == "synthetic_demo":
            from research.tools.technical_demo import verify_synthetic_result
            verify_synthetic_result(payload)
        else:
            _validate_current(payload, role)
        if role == "public_evaluation" and payload.get("status") == "partial":
            completion = "partial"
        members[f"current/{role}.json"] = json_bytes({
            **redact_public(payload), "canonical_sha256": sha256(path),
        })
    if source_manifest is None:
        candidate = verification.parent / "source_manifest.json"
        source_manifest = candidate if candidate.is_file() else None
    if source_manifest is not None:
        if source_manifest.is_symlink() or not source_manifest.is_file():
            raise ValueError("source manifest must be a regular JSON file")
        members["current/source_manifest.json"] = json_bytes({
            "canonical_sha256": sha256(source_manifest),
            "files": public_source_manifest(json.loads(source_manifest.read_text(encoding="utf-8")), root),
        })
    for prefix, suffix in EVIDENCE_DOCUMENT_TREES:
        for path in sorted((root / prefix).rglob("*" + suffix)):
            name = path.relative_to(root).as_posix()
            if name in SOURCE_EXCLUDED:
                continue
            path = checked_file(root, name)
            members[name] = (_public_json_member(root, name) if suffix == ".json"
                             else _without_private_identifiers(
                                 public_document(path.read_bytes()), identifiers))
    for name in sorted(PUBLIC_RECORD_ARCHIVES):
        if (root / name).is_file():
            members[name] = public_record_archive(root, name)
    from research.tools.rebuild_public_evidence import DIRECTORY, MEMBERS
    for member in sorted(MEMBERS | {"registration_timing_summary.json",
                                  "public_evaluation_release_record.json"}):
        name = f"{DIRECTORY}/{member}"
        if (root / name).is_file():
            data = checked_file(root, name).read_bytes()
            check_closure_member(name, data)
            members[name] = data
    provenance = []
    for index, name in enumerate(historical_files):
        if name not in HISTORICAL_FILES:
            raise ValueError("historical input outside positive allowlist")
        if not (root / name).exists():
            provenance.append({"name": name, "availability": "absent", "historical": True})
            continue
        path = checked_file(root, name)
        derivative = f"historical/{index:02d}-{path.stem}.json"
        origin = {"name": name, "sha256": sha256(path), "availability": "present"}
        members[derivative] = json_bytes({
            "historical": True, "new_rerun": False,
            "origin": origin, "derivation": "public redaction; canonical original retained separately",
            "data": (public_source_manifest(json.loads(path.read_text(encoding="utf-8")), root)
                     if path.name == "source_inventory.json"
                     else redact_public(json.loads(path.read_text(encoding="utf-8")))),
        })
        provenance.append({**origin, "derived_member": derivative, "historical": True})
    refuse_private_identifiers(members, identifiers)
    return _archive(destination, members, kind="technical_evidence", metadata={
        "completion": completion, "historical_origins": provenance,
        "scope": "Technical reproducibility, not clinical or independent Hijdra validation",
    })


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    source = commands.add_parser("source")
    source.add_argument("--root", type=Path, default=ROOT)
    source.add_argument("--output", type=Path, required=True)
    evidence = commands.add_parser("evidence")
    evidence.add_argument("--root", type=Path, default=ROOT)
    evidence.add_argument("--output", type=Path, required=True)
    for name in ("verification", "public-evaluation", "synthetic-demo"):
        evidence.add_argument(f"--{name}", type=Path, required=True)
    evidence.add_argument("--source-manifest", type=Path)
    validate = commands.add_parser("validate")
    validate.add_argument("archive", type=Path)
    extract = commands.add_parser("extract")
    extract.add_argument("archive", type=Path)
    extract.add_argument("destination", type=Path)
    args = parser.parse_args()
    if args.command == "source":
        result = build_public_source_archive(args.root, args.output)
    elif args.command == "evidence":
        result = build_technical_evidence(args.root, args.output, verification=args.verification,
                                          public_evaluation=args.public_evaluation,
                                          synthetic_demo=args.synthetic_demo,
                                          source_manifest=args.source_manifest)
    elif args.command == "extract":
        result = extract_archive(args.archive, args.destination)
    else:
        result = validate_archive(args.archive)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
