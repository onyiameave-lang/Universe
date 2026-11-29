import type { Express, Request, Response } from "express";

type NexusBridge = (payload: Record<string, unknown>) => Promise<any>;

/** Register Nexus coordination and specialist data endpoints. */
export function registerNexusRoutes(
  app: Express,
  bridge: NexusBridge,
  recordChat: (query: string, reply: string, trace: unknown) => void,
): void {
  app.get("/api/nexus/status", async (_req: Request, res: Response) => {
    const status = await bridge({ action: "status" });
    if (status) return res.json(status);
    return res.status(503).json({ status: "unavailable", message: "Nexus runtime health could not be queried." });
  });

  app.get("/api/nexus/traces", async (req: Request, res: Response) => {
    const limit = Math.min(50, Math.max(1, Number(req.query.limit || 12)));
    const data = await bridge({ action: "traces", limit });
    if (!data) return res.status(503).json({ status: "unavailable", traces: [], message: "Nexus trace service did not respond." });
    res.json(data);
  });

  app.get("/api/nexus/memory-matrix", async (req: Request, res: Response) => {
    const limit = Math.min(50, Math.max(1, Number(req.query.limit || 12)));
    const data = await bridge({ action: "memory_matrix", limit });
    if (!data) return res.status(503).json({ status: "unavailable", message: "Chronicle collective-memory service did not respond." });
    res.json(data);
  });

  app.post("/api/nexus/coordinate", async (req: Request, res: Response) => {
    const query = req.body?.query || req.body?.message || "Coordinate ecosystem status across all specialist desks";
    const trace = await bridge({
      action: "coordinate",
      query,
      user_id: String(req.body?.user_id || "operator"),
      target_agent: String(req.body?.target_agent || "nexus"),
    });
    if (trace && trace.human_synthesis) {
      recordChat(query, trace.human_synthesis, trace);
      return res.json({
        status: "complete", agent: "nexus", reply: trace.human_synthesis,
        response: trace.human_synthesis, trace, referrals: trace.referrals || [],
        timestamp: new Date().toISOString(),
      });
    }
    return res.status(503).json({ status: "unavailable", agent: "nexus", message: "Nexus could not coordinate because its evidence service did not respond; no canned synthesis was substituted." });
  });

  app.post("/api/specialist/action", async (req: Request, res: Response) => {
    const data = await bridge({ action: "specialist_action", params: req.body || {} });
    if (!data || data.status === "unavailable") return res.status(503).json(data || { status: "unavailable", message: "Specialist action service did not respond." });
    res.json(data);
  });
}
