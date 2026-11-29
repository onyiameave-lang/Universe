import type { Express, Request, Response } from "express";

type ForgeBridge = (payload: Record<string, unknown>) => Promise<any>;

async function forwardForgeAction(
  res: Response,
  bridge: ForgeBridge,
  action: string,
  params: Record<string, unknown> | undefined,
  unavailableMessage: string,
): Promise<void> {
  const result = await bridge({ action: "forge_action", forge_action: action, params: params || {} });
  if (result && result.status !== "unavailable") {
    res.json(result);
    return;
  }
  res.status(503).json({ status: "unavailable", message: unavailableMessage });
}

/** Register Forge's compatibility and current dashboard API endpoints. */
export function registerForgeRoutes(app: Express, bridge: ForgeBridge): void {
  app.get("/api/forge/pilot/status", async (req: Request, res: Response) => {
    const result = await bridge({ action: "forge_action", forge_action: "status", params: req.query || {} });
    if (result && result.status !== "unavailable") return res.json(result);
    return res.status(503).json({ status: "unavailable", candidates: [], message: "Forge V2 service did not respond; no sample candidates were substituted." });
  });

  app.post("/api/forge/v2/discover", async (req: Request, res: Response) => {
    await forwardForgeAction(res, bridge, "discover_v2", req.body || {}, "Forge V2 did not respond; training was not started.");
  });

  app.post("/api/forge/pilot/run", async (req: Request, res: Response) => {
    const code = String(req.body?.candidate_code || "ALL").toUpperCase();
    const styleMap: Record<string, string> = {
      V2_SCALPING: "SCALPING", SCALPING: "SCALPING", SCALP_PRECISION: "SCALP_PRECISION",
      V2_DAY_TRADING: "DAY_TRADING", DAY_TRADING: "DAY_TRADING", INTRADAY_CONTINUATION: "INTRADAY_CONTINUATION",
      V2_SWING_TRADING: "SWING_TRADING", SWING_TRADING: "SWING_TRADING", SWING_PULLBACK: "SWING_PULLBACK",
      V2_RANGE_SPECIALIST: "RANGE_SPECIALIST", RANGE_SPECIALIST: "RANGE_SPECIALIST", RANGE_MEAN_REVERSION: "RANGE_MEAN_REVERSION",
    };
    const params = { ...req.body, strategy_family: styleMap[code] || req.body?.strategy_family || "ALL" };
    await forwardForgeAction(res, bridge, "discover_v2", params, "Forge V2 did not respond; pilot evaluation was not started.");
  });

  app.post("/api/forge/candidates/:id/transition", async (req: Request, res: Response) => {
    await forwardForgeAction(res, bridge, "transition_candidate", { ...req.body, candidate_id: req.params.id }, "Governed Forge service did not respond; candidate state was not changed.");
  });

  app.post("/api/forge/candidate/transition", async (req: Request, res: Response) => {
    await forwardForgeAction(res, bridge, "transition_candidate", req.body || {}, "Forge transition service did not respond.");
  });

  app.post("/api/forge/oracle/rollback", async (req: Request, res: Response) => {
    await forwardForgeAction(res, bridge, "rollback_candidate", req.body || {}, "Governed Forge service did not respond; rollback was not performed.");
  });

  app.post("/api/forge/candidate/rollback", async (req: Request, res: Response) => {
    await forwardForgeAction(res, bridge, "rollback_candidate", req.body || {}, "Forge rollback service did not respond.");
  });

  app.post("/api/forge/oracle/outbox", async (req: Request, res: Response) => {
    await forwardForgeAction(res, bridge, "flush_outbox", req.body || {}, "Forge delivery acknowledgement is unavailable; no sync is reported.");
  });

  app.post("/api/forge/outbox/flush", async (_req: Request, res: Response) => {
    await forwardForgeAction(res, bridge, "flush_outbox", {}, "Forge outbox service did not respond.");
  });

  app.post("/api/forge/v2/retrain-from-feedback", async (req: Request, res: Response) => {
    await forwardForgeAction(res, bridge, "surgical_retrain", req.body || {}, "Forge V2 did not respond; retraining was not started.");
  });

  app.post("/api/forge/v2/retrain", async (req: Request, res: Response) => {
    await forwardForgeAction(res, bridge, "surgical_retrain", req.body || {}, "Forge retraining service did not respond.");
  });

  app.get("/api/forge/v2/shadow/status", async (req: Request, res: Response) => {
    const result = await bridge({ action: "forge_action", forge_action: "status", params: req.query || {} });
    if (result && result.status !== "unavailable") {
      return res.json({ ...result, shadow_runner_status: "Unavailable · no authoritative runner-status record is exposed" });
    }
    return res.status(503).json({ status: "unavailable", message: "Forge V2 status service did not respond." });
  });

  app.post("/api/forge/v2/shadow/run", async (req: Request, res: Response) => {
    await forwardForgeAction(res, bridge, "shadow_run", req.body || {}, "Forge V2 did not respond; shadow evaluation was not started.");
  });

  app.post("/api/forge/cost-profile", async (req: Request, res: Response) => {
    await forwardForgeAction(res, bridge, "register_cost_profile", req.body || {}, "Cost profile service did not respond; no assumptions were stored.");
  });

  for (const route of ["/api/forge/catalog/sync", "/api/forge/v1-catalog/sync"]) {
    app.post(route, async (_req: Request, res: Response) => {
      await forwardForgeAction(res, bridge, "sync_catalog", {}, "Forge catalog service did not respond.");
    });
  }

  app.get("/api/forge/candidate/:id", async (req: Request, res: Response) => {
    await forwardForgeAction(res, bridge, "get_candidate", { candidate_id: req.params.id }, "Forge candidate service did not respond.");
  });
}
