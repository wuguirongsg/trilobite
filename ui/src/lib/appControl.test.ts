import { describe, expect, it } from "vitest";
import {
  isTerminalReceipt,
  parseAppAction,
  parseAppActionReceipt,
  parseAppStateSnapshot,
} from "./appControl";

const action = {
  schemaVersion: 1,
  id: "11111111-1111-1111-1111-111111111111",
  actionType: "settings.open_tab",
  args: { tab: "tools" },
  origin: "user_delegated",
  reason: "user asked to open tool settings",
  idempotencyKey: "idem-1",
  visibility: "foreground",
  createdAt: "2026-09-07T06:00:00.000Z",
  expiresAt: "2026-09-07T06:02:00.000Z",
};

describe("app control contract", () => {
  it("rejects a forged riskLevel on the request", () => {
    expect(() => parseAppAction({ ...action, riskLevel: "L0" })).toThrow(
      /unknown field|riskLevel/i,
    );
  });

  it("rejects unknown action fields", () => {
    expect(() => parseAppAction({ ...action, hostToken: "inkhost-1" })).toThrow(
      /unknown field/i,
    );
  });

  it("treats accepted as queued rather than completed", () => {
    const receipt = parseAppActionReceipt({
      actionId: action.id,
      status: "accepted",
      code: "ok",
      summary: "queued",
      auditEventId: "22222222-2222-2222-2222-222222222222",
    });
    expect(isTerminalReceipt(receipt)).toBe(false);
  });

  it("rejects snapshot fields that would leak secrets or absolute paths", () => {
    expect(() =>
      parseAppStateSnapshot({
        schemaVersion: 1,
        capturedAt: "2026-09-07T06:00:00.000Z",
        activeProject: { id: "p1", title: "Trilobite" },
        runtime: { hostOnline: true, sidecarOnline: true },
        ui: {
          bridgeConnected: false,
          view: null,
          currentFile: null,
          pendingUnsavedDecision: null,
          settingsTab: null,
        },
        supportedActions: ["navigation.open_view"],
        apiKey: "sk-secret",
        notesDir: "/Users/secret/vault",
      }),
    ).toThrow(/unknown field/i);
  });
});
