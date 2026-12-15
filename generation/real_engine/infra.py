"""Throwaway infrastructure for the real-engine test: Postgres 19 (the floor is 18), an S3 emulator and a Tender stub.

Isolated per run: each container is started here with a random host port and removed afterwards, so
no shared or developer server is ever touched. ``docker`` is the only requirement (no extra library).
Postgres 18 or later is needed for ``uuidv7()``; the fixture runs 19, as the API service does. floci is the
S3-compatible emulator the engine's own dev stack uses; Valkey is the pack cache the engine's container wires; Qdrant (cluster mode, which the engine's
custom-sharded reader needs) holds the vectors; the Gateway is a stub on its HTTP interface.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

LABEL = "llm-retrieval-generation-workers-real-engine-test"


def docker(*args: str) -> str:
    return subprocess.run(  # noqa: S603 - fixed docker CLI, test-only
        ["docker", *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    ).stdout.strip()


@contextmanager
def container(
    image: str, port: int, *env: str, command: tuple[str, ...] = ()
) -> Iterator[tuple[str, int]]:
    """Run ``image`` detached on a random localhost port; yield ``(host, mapped_port)``."""
    args = ["run", "-d", "--rm", "--label", LABEL, "-p", f"127.0.0.1::{port}"]
    for item in env:
        args += ["-e", item]
    cid = docker(*args, image, *command)
    try:
        mapped = docker("port", cid, f"{port}/tcp").splitlines()[0].rsplit(":", 1)[1]
        yield "127.0.0.1", int(mapped)
    finally:
        subprocess.run(["docker", "rm", "-f", cid], capture_output=True, check=False)  # noqa: S603, S607


async def wait_for(check: Any, what: str, seconds: float = 60) -> None:
    """Retry an async ``check`` until it stops raising."""
    deadline = time.monotonic() + seconds
    last: Exception | None = None
    while time.monotonic() < deadline:
        try:
            await check()
            return
        except Exception as exc:  # noqa: BLE001 - any failure means "not ready yet"
            last = exc
            await asyncio.sleep(0.5)
    raise TimeoutError(f"{what} not ready after {seconds}s: {last!r}")


class TenderStub:
    """A Tender pack endpoint (``GET /internal/packs/resolve``) serving one pack document.

    The engine's pack source is Tender over HTTP, so this is the one stand-in in the pack path: the
    resolver, the cache and the codec that read it are the engine's own.
    """

    def __init__(self, pack: dict[str, Any]) -> None:
        self.body = json.dumps(pack).encode()
        self.status = 200
        self.requests: list[str] = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                owner.requests.append(self.path)
                self.send_response(owner.status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(owner.body)))
                self.end_headers()
                self.wfile.write(owner.body)

            def log_message(self, *args: Any) -> None:
                return None

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def serve(self, pack: dict[str, Any]) -> None:
        """Change the pack the stub serves (the engine's cache is keyed by tenant: use a new one)."""
        self.body = json.dumps(pack).encode()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def close(self) -> None:
        self._server.shutdown()


class IamStub:
    """IAM's membership read (I-8): ``GET /api/v1/internal/users/<id>/memberships``.

    The engine's identity re-read is the one IAM call on the path these tests reach. A principal with
    no entry is a ``404``: no active membership in the tenant, which scope resolution finds empty.
    """

    def __init__(self) -> None:
        self.members: dict[str, dict[str, Any]] = {}
        self.requests: list[str] = []
        self.hold: threading.Event | None = None
        """When set, a request waits for it: a test changes the database between the call and the answer."""
        self.fail_with: int | None = None
        """When set, every request answers this status with no body (an IAM outage, a refusal)."""
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                owner.requests.append(self.path)
                if owner.hold is not None:
                    owner.hold.wait(60)
                if owner.fail_with is not None:
                    self.send_response(owner.fail_with)
                    self.send_header("content-length", "0")
                    self.end_headers()
                    return
                user = self.path.split("/users/", 1)[-1].split("/", 1)[0]
                body = owner.members.get(user)
                # IAM's 404 for a non-member is a problem document with errorCode MEMBER_NOT_FOUND; the
                # engine (1.8.0) reads any other 404 as a wrong URL and an outage, not as "not a member"
                problem = {
                    "errorCode": "MEMBER_NOT_FOUND",
                    "detail": "no active membership in this tenant",
                }
                payload = json.dumps(body or problem).encode()
                self.send_response(200 if body else 404)
                self.send_header(
                    "content-type", "application/json" if body else "application/problem+json"
                )
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args: Any) -> None:
                return None

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def close(self) -> None:
        self._server.shutdown()


QDRANT_IMAGE = "qdrant/qdrant:v1.14.1"
QDRANT_COMMAND = ("./entrypoint.sh", "--uri", "http://127.0.0.1:6335")
"""Cluster mode with one node: the reader always sends a shard key, which a single node refuses."""
QDRANT_ENV = "QDRANT__CLUSTER__ENABLED=true"

EMBEDDING = (
    [1.0] + [0.0] * 767
)  # 768 numbers: the dimension of the catalogue profile en-nomic-embed-text@1 (engine 1.8.0 checks it)
"""Every text embeds to this vector, so every seeded point is a dense hit for every query."""


class GatewayStub:
    """The Model Gateway's HTTP interface, as the engine's ``HttpModelGateway`` calls it.

    Embeddings (a constant vector), Cohere-style rerank (scores EVERY passage, as the engine requires),
    tokenize, and chat completions. A chat answer depends on the task class sent as ``model``: a valid
    query-refiner object for ``refine-query``, schema-valid JSON for ``extract`` (``extract_reply``).
    """

    def __init__(self) -> None:
        self.seen: list[tuple[str, str]] = []
        """``(path, model)`` of every call, in order."""
        self.extract_reply: dict[str, Any] = {"fields": {}}
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["content-length"])) or b"{}")
                owner.seen.append((self.path, str(body.get("model", ""))))
                self._send(owner._answer(self.path, body))

            def _send(self, out: dict[str, Any]) -> None:
                payload = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args: Any) -> None:
                return None

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def _answer(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        if path == "/v1/embeddings":
            texts = body["input"]
            texts = [texts] if isinstance(texts, str) else texts
            return {"data": [{"index": i, "embedding": EMBEDDING} for i, _ in enumerate(texts)]}
        if path == "/cohere/v2/rerank":
            docs = body["documents"]
            return {
                "results": [
                    {"index": i, "relevance_score": 0.9 - 0.01 * i} for i, _ in enumerate(docs)
                ]
            }
        if path == "/tokenize":
            return {"count": len(str(body.get("prompt", "")).split())}
        if body.get("model") == "extract":
            reply: dict[str, Any] = self.extract_reply
        else:  # refine-query (and any other task): a valid refiner object
            reply = {
                "intent": "topic",
                "refined_query": "deliver the works",
                "exact_terms": [],
                "preferred_roles": [],
            }
        return {"model": "stub-1", "choices": [{"message": {"content": json.dumps(reply)}}]}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def close(self) -> None:
        self._server.shutdown()


def membership(status: str = "active", *, read_only: bool = False) -> dict[str, Any]:
    """IAM's I-8 body for a member of a tenant in ``status`` (the IAM note of 29 November 2026)."""
    return {
        "roles": ["member"],
        "status": "active",
        "subscription_status": status,
        "read_only": read_only,
        "plan": "pro",
        "feature_flags": [],
        "departments": [],
    }


def pack_document(capability: str) -> dict[str, Any]:
    """A minimal Domain Profile carrying the two assumed pack keys (``outline_skeletons``, ``fact_keys``)."""
    section = {
        "candidate_depth": 24,
        "rerank_in": 16,
        "rerank_out": 8,
        "sufficiency": {"min_top_score": 0.2, "min_chunks": 1, "chunk_score_floor": 0.1},
        "diversity_bound": 3,
    }
    return {
        "domain_profile": {
            "ref": "technical_proposal_profile",
            "version": "dp-1",
            "taxonomy_version": "tx-1",
            "default_profile": section,
            "outline_skeletons": {
                capability: [
                    {"ref": "1", "section_type": "executive_summary", "is_foundation": True},
                    {"ref": "2", "section_type": "methodology"},
                    {"ref": "3", "section_type": "pricing"},
                ]
            },
            "fact_keys": ["contract_value", "client_name"],
            "extraction_schemas": {
                "tender_summary": {
                    "version": "1",
                    "description": "Key terms of the tender",
                    "fields": [{"name": "contract_value", "type": "string"}],
                }
            },
        },
        "language_pack": {"language": "en", "version": "lp-1"},
    }


def migrations_dir(tag_dir: str) -> Path:
    return Path(tag_dir) / "migrations"
