> Опция журнала `scripts/production.py` (см. `production-ledger.md`). Источник: Codex-пакет от 13.10.2026, текст ниже — оригинал без правок. Применимо, когда инструмент сессии вернул картинку (файл или байты), но не вернул task/request ID провайдера; в Claude Code это чаще всего MCP-инструмент картинок со статусом «включено в подписку».

# Native image delivery without provider identity

This opt-in exception records an actually returned native image when the tool exposes output bytes/path but no provider task/request ID. It is not a generated remote ID, provider signature, billing authorization, or image-quality approval.

Eligible receipt: `status=succeeded`, job `stage=image`, `route.mode=native_tool`, observed capability `billing.kind=included`, zero incremental estimate, and charge `status=included, amount=0` with the existing matching unit/evidence. All ordinary capability, budget, route, request, output and terminal-state gates remain active. Paid native tools, APIs, Unlimited UI, video/voice and failed/cancelled receipts do not use this exception.

Omit both provider identity fields and `remote_identity_unknown`. Add exactly the explicit marker and manifest reference:

```json
{
  "remote_identity_unavailable": true,
  "native_tool_evidence": {
    "path": "evidence/native-image-delivery.json",
    "sha256": "SHA256_OF_ACTUAL_MANIFEST_BYTES"
  }
}
```

The manifest below binds the actual local response observation, exact request and delivered output files. Copy values from the original request plan and terminal receipt, not from a newly reconstructed request. All artifact paths resolve from the production document directory, including paths inside this manifest.

```json
{
  "schema_version": 1,
  "kind": "native-tool-image-evidence",
  "project_id": "EXACT_PROJECT_ID",
  "job_id": "EXACT_JOB_ID",
  "attempt": 1,
  "request_sha256": "EXACT_REQUEST_SHA256",
  "idempotency_key": "EXACT_REQUEST_IDEMPOTENCY_KEY",
  "route": {
    "capability_id": "EXACT_CAPABILITY_ID",
    "provider": "EXACT_OBSERVED_PROVIDER",
    "model": "EXACT_OBSERVED_MODEL_OR_TRUTHFUL_TOOL_DEFAULT",
    "mode": "native_tool",
    "tool": "EXACT_OBSERVED_TOOL"
  },
  "remote_identity_unavailable": true,
  "response_artifact": {
    "path": "evidence/native-response.redacted.json",
    "sha256": "SHA256_OF_ACTUAL_REDACTED_RESPONSE_OBSERVATION"
  },
  "outputs": [
    {
      "path": "assets/actual-image.png",
      "sha256": "SHA256_OF_ACTUAL_IMAGE_BYTES",
      "mime": "image/png"
    }
  ]
}
```

`outputs` must exactly equal the receipt's entire output list, including metadata. Verify MIME separately; the core validates file hashes, not decoded image content. A byte-identical copy is acceptable as the delivered artifact; keep the source path in the real response observation. Do not rename a JPEG to PNG.

Save the actual tool response/export or an explicitly labelled collector observation as `response_artifact`. If `image_url` contains image data or a sensitive URL, omit that value and record the redaction; retain the actual non-secret `output_hint` and which fields were returned. Never store credentials, browser tokens, or invented provider IDs. Hashing a collector observation proves its local integrity and binding, not independent provider authenticity.

The manifest is hash-verified using the same bytes that are parsed; malformed JSON and duplicate keys fail closed. The response artifact and every output must exist with matching hashes. Historical native receipts are rechecked on draft validation. Preserve all evidence files for later resume.

An image hash, response hash or native evidence cannot be attributed to another job/attempt; output-hash overlap is blocked even if the later receipt supplies a remote ID. Reuse an existing image as a reference, not as another generated delivery. An unknown submission without ID can reconcile through this exception; an already known provider ID cannot be erased.

The terminal receipt remains immutable and gets `quality_status=unreviewed_output_not_release`. Normal image inspection, passport approval and final AV gates remain separate. No provider is invoked by recording the receipt.
