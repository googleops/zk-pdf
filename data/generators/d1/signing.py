"""Test PKI and PAdES signing/validation with pyHanko."""

from __future__ import annotations

import asyncio
import datetime
import hashlib
from dataclasses import dataclass
from pathlib import Path

import asn1crypto.x509
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding
from cryptography.x509.oid import NameOID
from pyhanko.sign.fields import SigFieldSpec, SigSeedSubFilter
from pyhanko.sign.signers import SimpleSigner
from pyhanko.sign.signers.pdf_cms import PdfCMSSignedAttributes
from pyhanko.sign.signers.pdf_signer import PdfSignatureMetadata, PdfSigner
from pyhanko.sign.validation import validate_pdf_signature
from pyhanko.pdf_utils import generic
from pyhanko.pdf_utils.generic import pdf_name
from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
from pyhanko.pdf_utils.reader import PdfFileReader
from pyhanko_certvalidator import ValidationContext
from pyhanko_certvalidator.policy_decl import AcceptAllAlgorithms

KEY_SIZES = (2048, 3072, 4096)
NOT_BEFORE = datetime.datetime(2025, 1, 1, tzinfo=datetime.timezone.utc)
NOT_AFTER = datetime.datetime(2040, 1, 1, tzinfo=datetime.timezone.utc)
ORG = "D1 Research"
ROOT_CN = "D1 Test Root CA"

# PAdES has no signed signing-time attribute, so the only wall-clock field in a
# generated file is the signature dictionary's /M.  Deriving it from the config
# seed makes the whole PDF byte-reproducible without touching the signature's
# cryptographic content.  2025-01-02 + [0, 350d) stays inside the test PKI's
# validity window and is independent of the current date.
SIGNING_TIME_EPOCH = datetime.datetime(2025, 1, 2, tzinfo=datetime.timezone.utc)
SIGNING_TIME_SPAN_SECONDS = 350 * 24 * 3600


def deterministic_signing_time(seed: int) -> datetime.datetime:
    """Fixed, seed-derived signing timestamp used by every generator path."""
    return SIGNING_TIME_EPOCH + datetime.timedelta(
        seconds=seed % SIGNING_TIME_SPAN_SECONDS
    )


@dataclass(frozen=True)
class Issuer:
    key_size: int
    key_path: Path
    cert_path: Path

    @property
    def label(self) -> str:
        return f"rsa{self.key_size}"


def _name(cn: str) -> x509.Name:
    return x509.Name(
        [x509.NameAttribute(NameOID.COMMON_NAME, cn), x509.NameAttribute(NameOID.ORGANIZATION_NAME, ORG)]
    )


def _key_usage(ca: bool, path_length: int | None = None) -> x509.BasicConstraints:
    return x509.BasicConstraints(ca=ca, path_length=path_length)


def ensure_pki(out_dir: Path, force: bool = False) -> tuple[Path, list[Issuer]]:
    """Create root + one issuer certificate per RSA key size if absent."""
    out_dir.mkdir(parents=True, exist_ok=True)
    root_key_path = out_dir / "root.key"
    root_cert_path = out_dir / "root.pem"
    issuers: list[Issuer] = []
    if force or not root_key_path.exists() or not root_cert_path.exists():
        root_key = rsa.generate_private_key(public_exponent=65537, key_size=4096)
        root_name = _name(ROOT_CN)
        root_cert = (
            x509.CertificateBuilder()
            .subject_name(root_name)
            .issuer_name(root_name)
            .public_key(root_key.public_key())
            .serial_number(1)
            .not_valid_before(NOT_BEFORE)
            .not_valid_after(NOT_AFTER)
            .add_extension(_key_usage(True, 1), critical=True)
            .add_extension(
                x509.KeyUsage(True, True, False, False, False, True, True, False, False),
                critical=True,
            )
            .sign(root_key, hashes.SHA256())
        )
        root_key_path.write_bytes(
            root_key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        root_cert_path.write_bytes(root_cert.public_bytes(Encoding.PEM))
        root_name_for_signing = root_name
        root_key_for_signing = root_key
    else:
        root_name_for_signing = x509.load_pem_x509_certificate(root_cert_path.read_bytes()).subject
        root_key_for_signing = serialization.load_pem_private_key(
            root_key_path.read_bytes(), password=None
        )

    for index, key_size in enumerate(KEY_SIZES, start=2):
        key_path = out_dir / f"issuer-rsa{key_size}.key"
        cert_path = out_dir / f"issuer-rsa{key_size}.pem"
        if force or not key_path.exists() or not cert_path.exists():
            issuer_key = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
            issuer_name = _name(f"D1 Issuer RSA-{key_size}")
            issuer_cert = (
                x509.CertificateBuilder()
                .subject_name(issuer_name)
                .issuer_name(root_name_for_signing)
                .public_key(issuer_key.public_key())
                .serial_number(index)
                .not_valid_before(NOT_BEFORE)
                .not_valid_after(NOT_AFTER)
                .add_extension(_key_usage(True, 0), critical=True)
                .add_extension(
                    x509.KeyUsage(True, True, False, False, False, True, True, False, False),
                    critical=True,
                )
                .sign(root_key_for_signing, hashes.SHA256())
            )
            key_path.write_bytes(
                issuer_key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
            )
            cert_path.write_bytes(issuer_cert.public_bytes(Encoding.PEM))
        issuers.append(Issuer(key_size, key_path, cert_path))
    return root_cert_path, issuers


def issuer_for(pki_dir: Path, key_size: int) -> tuple[Path, Issuer]:
    root_cert, issuers = ensure_pki(pki_dir)
    for issuer in issuers:
        if issuer.key_size == key_size:
            return root_cert, issuer
    raise ValueError(f"no issuer for RSA-{key_size}")


def _root_asn1(root_cert_path: Path) -> asn1crypto.x509.Certificate:
    cert = x509.load_pem_x509_certificate(root_cert_path.read_bytes())
    return asn1crypto.x509.Certificate.load(cert.public_bytes(Encoding.DER))


class DeterministicMetaWriter(IncrementalPdfFileWriter):
    """Incremental writer with a pinned /ModDate and trailer /ID.

    pyHanko normally stamps ``/ModDate`` with the wall clock and generates the
    second trailer ``/ID`` from ``os.urandom`` right before writing.  Both
    would defeat byte reproducibility even when the signature dictionary's
    ``/M`` is fixed.  The corrections happen before serialisation, so they are
    covered by the signature like any other document bytes.
    """

    fixed_mod_date: datetime.datetime | None = None

    def __init__(
        self, input_stream, *, deterministic_id2: bytes | None = None, **kwargs
    ):
        super().__init__(input_stream, **kwargs)
        if deterministic_id2 is not None:
            self._document_id = generic.ArrayObject(
                [
                    self._document_id[0],
                    generic.ByteStringObject(deterministic_id2),
                ]
            )

    def _update_meta(self) -> None:
        super()._update_meta()
        fixed = self.fixed_mod_date
        if fixed is None or self._info is None:
            return
        self._meta.last_modified = fixed
        info = self._info.get_object()
        info[pdf_name("/ModDate")] = generic.pdf_date(fixed)
        self.mark_update(self._info)


def deterministic_id2(*parts: object) -> bytes:
    """Deterministic 16-byte trailer ID for an incremental revision."""
    payload = ":".join(str(part) for part in parts).encode()
    return hashlib.sha256(b"d1-revision-id2:" + payload).digest()[:16]


def _signature_id2(src: Path, signing_time: datetime.datetime) -> bytes:
    """Deterministic trailer ID for the signed revision."""
    digest = hashlib.sha256(b"d1-pades-id2:" + signing_time.isoformat().encode())
    with open(src, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.digest()[:16]


def sign_pades(
    src: Path,
    dst: Path,
    pki_dir: Path,
    key_size: int,
    md_algorithm: str,
    signing_time: datetime.datetime | None = None,
) -> None:
    """Sign *src* as PAdES-B-B.

    ``signing_time`` pins the signature dictionary's ``/M`` entry.  When it is
    ``None`` pyHanko's wall-clock default is kept (generic/test use); the
    dataset pipelines always pass :func:`deterministic_signing_time`.
    """
    root_cert_path, issuer = issuer_for(pki_dir, key_size)
    signer = SimpleSigner.load(
        str(issuer.key_path),
        str(issuer.cert_path),
        ca_chain_files=[str(root_cert_path)],
    )
    meta = PdfSignatureMetadata(
        field_name="Signature1",
        md_algorithm=md_algorithm,
        subfilter=SigSeedSubFilter.PADES,
        reason="Official transcript",
        location="Northbridge University",
    )
    pdf_signer = PdfSigner(
        meta, signer, new_field_spec=SigFieldSpec("Signature1", on_page=0, box=None)
    )
    id2 = None if signing_time is None else _signature_id2(src, signing_time)
    # pyHanko hashes the output by reading it back, so it must be r/w/seekable.
    with open(src, "rb") as inf, open(dst, "w+b") as outf:
        writer = DeterministicMetaWriter(inf, deterministic_id2=id2)
        writer.fixed_mod_date = signing_time
        session = pdf_signer.init_signing_session(writer)
        if signing_time is not None:
            session.system_time = signing_time

        async def _sign() -> None:
            validation_info = await session.perform_presign_validation(writer)
            tbs = session.prepare_tbs_document(
                validation_info, bytes_reserved=8192
            )
            prepared, res_output = tbs.digest_tbs_document(output=outf)
            post = await tbs.perform_signature(
                prepared.document_digest,
                PdfCMSSignedAttributes(signing_time=session.system_time),
            )
            await post.post_signature_processing(res_output)

        asyncio.run(_sign())


def validate(path: Path, pki_dir: Path) -> dict:
    root_cert_path = pki_dir / "root.pem"
    root = _root_asn1(root_cert_path)
    context = ValidationContext(
        trust_roots=[root],
        algorithm_usage_policy=AcceptAllAlgorithms(),
        revocation_mode="soft-fail",
    )
    with open(path, "rb") as f:
        reader = PdfFileReader(f)
        signatures = reader.embedded_signatures
        if len(signatures) != 1:
            raise RuntimeError(f"expected 1 signature, found {len(signatures)}")
        status = validate_pdf_signature(signatures[0], signer_validation_context=context)
        return {
            "signature_valid": bool(status.intact and status.valid and status.trusted),
            "intact": bool(status.intact),
            "valid": bool(status.valid),
            "trusted": bool(status.trusted),
            "md_algorithm": str(status.md_algorithm),
            "summary": str(status.summary()),
        }
