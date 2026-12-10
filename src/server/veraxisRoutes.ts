import type { Express, Request, Response } from "express";

type VeraxisBridge = (payload: Record<string, unknown>) => Promise<any>;

async function forwardVeraxisAction(
  res: Response,
  bridge: VeraxisBridge,
  capability: string,
  params: Record<string, unknown> | undefined,
): Promise<void> {
  const result = await bridge({
    action: "veraxis_action",
    capability,
    params: params || {},
  });
  if (result) {
    if (result.status === "error") {
      res.status(400).json(result);
      return;
    }
    res.json(result);
    return;
  }
  res.status(503).json({
    status: "unavailable",
    message: "Veraxis coding_agent bridge did not respond.",
  });
}

/** Register Veraxis (/api/coding-agent/*) endpoints on the Express gateway. */
export function registerVeraxisRoutes(app: Express, bridge: VeraxisBridge): void {
  app.get("/api/coding-agent/status", async (_req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.dashboard", {});
  });

  app.get("/api/coding-agent/dashboard", async (_req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.dashboard", {});
  });

  app.get("/api/coding-agent/tasks", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.task.list", {
      limit: Number(req.query.limit || 25),
      state: req.query.state ? String(req.query.state) : undefined,
    });
  });

  app.get("/api/coding-agent/tasks/:task_id", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.task.status", {
      task_id: req.params.task_id,
    });
  });

  app.get("/api/coding-agent/axioms", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.learn", {
      query: String(req.query.query || ""),
      limit: Number(req.query.limit || 12),
    });
  });

  app.post("/api/coding-agent/understand", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.understand", req.body || {});
  });

  app.post("/api/coding-agent/architect", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.architect", req.body || {});
  });

  app.post("/api/coding-agent/plan", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.plan", req.body || {});
  });

  app.post("/api/coding-agent/patch", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.patch", req.body || {});
  });

  app.post("/api/coding-agent/pipeline", async (req: Request, res: Response) => {
    const body = req.body || {};
    const objective = String(body.objective || body.title || "Execute verified code patch");
    const targetFile = body.target_file ? String(body.target_file) : undefined;
    const candidateFiles =
      body.candidate_files ||
      (targetFile && body.candidate_source ? { [targetFile]: String(body.candidate_source) } : undefined);
    await forwardVeraxisAction(res, bridge, "coding_agent.patch", {
      ...body,
      objective,
      candidate_files: candidateFiles,
    });
  });

  app.post("/api/coding-agent/synthesize", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.synthesize", req.body || {});
  });

  app.get("/api/coding-agent/file", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.file.read", {
      file_path: String(req.query.path || req.query.file_path || "Veraxis/core/contracts.py"),
    });
  });

  app.post("/api/coding-agent/file", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.file.read", req.body || {});
  });

  app.post("/api/coding-agent/compare", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.task.compare", req.body || {});
  });

  app.post("/api/coding-agent/debug", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.debug", req.body || {});
  });

  app.post("/api/coding-agent/test", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.test", req.body || {});
  });

  app.post("/api/coding-agent/learn", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.learn", req.body || {});
  });

  app.post("/api/coding-agent/tasks/:task_id/release-decision", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.task.release_decision", {
      ...(req.body || {}),
      task_id: req.params.task_id,
    });
  });

  app.post("/api/coding-agent/evaluation/benchmark", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.evaluation.benchmark", req.body || {});
  });

  app.get("/api/coding-agent/academy", async (_req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.academy.snapshot", {});
  });

  app.post("/api/coding-agent/academy/study-book", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.academy.study_book", req.body || {});
  });

  app.post("/api/coding-agent/academy/practice-drill", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.academy.practice_drill", req.body || {});
  });

  app.post("/api/coding-agent/academy/auto-cycle", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.academy.auto_cycle", req.body || {});
  });

  app.post("/api/coding-agent/chat", async (req: Request, res: Response) => {
    await forwardVeraxisAction(res, bridge, "coding_agent.chat", req.body || {});
  });
}
