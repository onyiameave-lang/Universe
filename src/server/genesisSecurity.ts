import { timingSafeEqual } from "node:crypto";
import type { Request, Response } from "express";

/** Fail closed unless the caller presents the server-configured operator token. */
export function requireGenesisControlToken(req: Request, res: Response): boolean {
  const expected = (process.env.GENESIS_CONTROL_TOKEN || "").trim();
  if (expected.length < 32) {
    res.status(503).json({
      status: "unavailable",
      message: "Genesis controls are disabled until GENESIS_CONTROL_TOKEN is configured (32+ characters).",
    });
    return false;
  }

  const supplied = (req.get("X-Genesis-Control-Token") || "").trim();
  const expectedBytes = Buffer.from(expected, "utf8");
  const suppliedBytes = Buffer.from(supplied, "utf8");
  if (expectedBytes.length !== suppliedBytes.length || !timingSafeEqual(expectedBytes, suppliedBytes)) {
    res.status(401).json({ status: "unauthorized", message: "Invalid Genesis control credentials." });
    return false;
  }
  return true;
}
