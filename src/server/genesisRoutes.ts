import express, { type Request, type Response } from "express";
import { requireGenesisControlToken } from "./genesisSecurity.ts";

const router = express.Router();

async function proxyGenesis(req: Request, res: Response, route: string): Promise<void> {
  try {
    const pythonApiOrigin = (process.env.UNIVERSE_PYTHON_API_ORIGIN || "http://127.0.0.1:8000").replace(/\/+$/, "");
    const headers: Record<string, string> = { Accept: "application/json" };
    if (req.method !== "GET") headers["Content-Type"] = "application/json";
    const controlToken = req.get("X-Genesis-Control-Token");
    if (controlToken) headers["X-Genesis-Control-Token"] = controlToken;
    const response = await fetch(`${pythonApiOrigin}/api/genesis${route}`, {
      method: req.method,
      headers,
      ...(req.method === "GET" ? {} : { body: JSON.stringify(req.body || {}) }),
      signal: AbortSignal.timeout(30_000),
    });
    const contentType = response.headers.get("content-type") || "application/json";
    res.status(response.status).type(contentType).send(await response.text());
  } catch (error) {
    const message = error instanceof Error ? error.name : "RequestError";
    res.status(503).json({
      status: "unavailable",
      message: `Genesis API is unavailable (${message}); no separate local control plane was started.`,
    });
  }
}

router.get("/cases", (req, res) => { void proxyGenesis(req, res, "/cases"); });

router.post("/cases/open", (req, res) => {
  if (!requireGenesisControlToken(req, res)) return;
  void proxyGenesis(req, res, "/cases/open");
});

router.post("/cases/:case_id/advance", (req, res) => {
  if (!requireGenesisControlToken(req, res)) return;
  void proxyGenesis(req, res, `/cases/${encodeURIComponent(req.params.case_id)}/advance`);
});

router.post("/cases/:case_id/approve", (req, res) => {
  if (!requireGenesisControlToken(req, res)) return;
  void proxyGenesis(req, res, `/cases/${encodeURIComponent(req.params.case_id)}/approve`);
});

router.post("/cases/:case_id/rollback", (req, res) => {
  if (!requireGenesisControlToken(req, res)) return;
  void proxyGenesis(req, res, `/cases/${encodeURIComponent(req.params.case_id)}/rollback`);
});

export function createGenesisRouter() {
  return router;
}
