import type { Express, Request, Response } from "express";
import type { AgentManifest } from "./constitution.ts";

type AgentRouteDependencies = {
  manifests: Record<string, AgentManifest>;
  runDashboardBridge: (payload: Record<string, unknown>) => Promise<any>;
};

/** Register the Node gateway's manifest-backed agent directory endpoints. */
export function registerAgentRoutes(
  app: Express,
  { manifests, runDashboardBridge }: AgentRouteDependencies,
): void {
  app.get("/agents", (_req: Request, res: Response) => {
    const agents = Object.values(manifests).map((manifest) => ({
      id: manifest.id,
      name: manifest.constitutional_name,
      role: manifest.domain,
      description: manifest.primary_mission,
      status: "registered",
      capabilities: manifest.capabilities,
      write_scopes: manifest.channels,
    }));
    res.json({ agents, count: agents.length });
  });

  app.get("/agents/:name/status", (req: Request, res: Response) => {
    const name = req.params.name.toLowerCase();
    const manifest = manifests[name];
    if (!manifest) return res.status(404).json({ error: `Unknown agent: ${name}` });
    res.json({
      agent: name,
      name: manifest.constitutional_name,
      role: manifest.domain,
      status: "not_probed",
      capabilities: manifest.capabilities,
      write_scopes: manifest.channels,
      timestamp: new Date().toISOString(),
    });
  });

  app.get("/agents/:name/data", async (req: Request, res: Response) => {
    const name = req.params.name.toLowerCase();
    if (!manifests[name]) return res.status(404).json({ error: `Unknown agent: ${name}` });
    const broker = String(req.query.broker || "all").toLowerCase();
    const result = await runDashboardBridge({ action: "dashboard_data", agent_id: name, broker });
    if (result && result.id) return res.json(result);
    return res.status(503).json({
      id: name,
      status: "unavailable",
      error: `${name} dashboard evidence service did not respond; cached sample metrics are suppressed.`,
    });
  });
}
