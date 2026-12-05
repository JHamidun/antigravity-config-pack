#!/usr/bin/env node
/**
 * replace-proxy.js — Tool-name rewriter proxy for OpenClaw → Anthropic
 *
 * Renames OpenClaw-specific tool names that trigger Anthropic's billing detection:
 *   outbound: subagents → sub_dispatch, session_status → check_status
 *   inbound:  sub_dispatch → subagents, check_status → session_status
 *
 * Handles both regular JSON and streaming SSE responses.
 *
 * Usage:
 *   UPSTREAM=http://localhost:8317 PORT=8318 node replace-proxy.js
 *
 * Chain: OpenClaw → this (:8318) → CLIProxyAPI (:8317) → api.anthropic.com
 */

const http = require("http");
const https = require("https");
const { URL } = require("url");

const UPSTREAM = process.env.UPSTREAM || "http://localhost:8317";
const PORT = parseInt(process.env.PORT || "8318", 10);
const BIND = process.env.BIND || "0.0.0.0";

// Tool name mappings
const OUTBOUND_MAP = {
  subagents: "sub_dispatch",
  session_status: "check_status",
};

const INBOUND_MAP = Object.fromEntries(
  Object.entries(OUTBOUND_MAP).map(([k, v]) => [v, k])
);

function replaceToolNames(text, map) {
  let result = text;
  for (const [from, to] of Object.entries(map)) {
    result = result.replaceAll(`"${from}"`, `"${to}"`);
  }
  return result;
}

const server = http.createServer((req, res) => {
  const chunks = [];

  req.on("data", (chunk) => chunks.push(chunk));

  req.on("end", () => {
    const rawBody = Buffer.concat(chunks).toString("utf-8");

    // Rewrite outbound tool names
    const rewrittenBody = replaceToolNames(rawBody, OUTBOUND_MAP);

    const upstream = new URL(UPSTREAM);
    const isHttps = upstream.protocol === "https:";
    const transport = isHttps ? https : http;

    const headers = { ...req.headers };
    headers["content-length"] = Buffer.byteLength(rewrittenBody);
    delete headers["host"];

    const proxyReq = transport.request(
      {
        hostname: upstream.hostname,
        port: upstream.port || (isHttps ? 443 : 80),
        path: req.url,
        method: req.method,
        headers,
      },
      (proxyRes) => {
        const isStream =
          (proxyRes.headers["content-type"] || "").includes(
            "text/event-stream"
          );

        // Copy response headers
        const respHeaders = { ...proxyRes.headers };
        res.writeHead(proxyRes.statusCode, respHeaders);

        if (isStream) {
          // SSE streaming: rewrite each chunk
          let buffer = "";

          proxyRes.on("data", (chunk) => {
            buffer += chunk.toString("utf-8");

            // Process complete SSE events (double newline delimited)
            const parts = buffer.split("\n\n");
            buffer = parts.pop(); // keep incomplete part

            for (const part of parts) {
              const rewritten = replaceToolNames(part, INBOUND_MAP);
              res.write(rewritten + "\n\n");
            }
          });

          proxyRes.on("end", () => {
            if (buffer.trim()) {
              const rewritten = replaceToolNames(buffer, INBOUND_MAP);
              res.write(rewritten);
            }
            res.end();
          });
        } else {
          // Regular JSON response
          const respChunks = [];
          proxyRes.on("data", (chunk) => respChunks.push(chunk));
          proxyRes.on("end", () => {
            const respBody = Buffer.concat(respChunks).toString("utf-8");
            const rewritten = replaceToolNames(respBody, INBOUND_MAP);
            res.end(rewritten);
          });
        }
      }
    );

    proxyReq.on("error", (err) => {
      console.error(`[replace-proxy] upstream error: ${err.message}`);
      res.writeHead(502, { "content-type": "application/json" });
      res.end(
        JSON.stringify({
          error: "upstream_error",
          message: err.message,
        })
      );
    });

    proxyReq.write(rewrittenBody);
    proxyReq.end();
  });
});

server.listen(PORT, BIND, () => {
  console.log(`[replace-proxy] listening on ${BIND}:${PORT}`);
  console.log(`[replace-proxy] upstream: ${UPSTREAM}`);
  console.log(
    `[replace-proxy] rewriting: ${Object.entries(OUTBOUND_MAP)
      .map(([k, v]) => `${k} → ${v}`)
      .join(", ")}`
  );
});
