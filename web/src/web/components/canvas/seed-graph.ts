import type { WorkflowGraph } from "./types";

export const AGENCY_FOLLOWUP_GRAPH: WorkflowGraph = {
  nodes: [
    { id: "trigger-1", type: "trigger", position: { x: 400, y: 0 }, config: { event: "lead_submitted" } },
    { id: "dnc-check", type: "dncCheck", position: { x: 400, y: 100 }, config: {}, locked: true },
    {
      id: "calling-window-check",
      type: "callingWindowCheck",
      position: { x: 400, y: 200 },
      config: {},
      locked: true,
    },
    {
      id: "call-1",
      type: "call",
      position: { x: 400, y: 310 },
      config: { persona: "agency-lead-qualifier" },
    },
    {
      id: "split-1",
      type: "conditionalSplit",
      position: { x: 400, y: 430 },
      config: { outcomes: ["interested", "callback-requested", "no-answer", "not-interested"] },
    },
    { id: "wait-1", type: "wait", position: { x: 640, y: 540 }, config: { delayMinutes: 120 } },
    {
      id: "call-2",
      type: "call",
      position: { x: 640, y: 650 },
      config: { persona: "agency-appointment-setter" },
    },
    { id: "dnc-declined", type: "addToDnc", position: { x: 160, y: 540 }, config: { reason: "caller declined" } },
  ],
  edges: [
    { id: "e-trigger-dnc", source: "trigger-1", target: "dnc-check" },
    { id: "e-dnc-window", source: "dnc-check", target: "calling-window-check" },
    { id: "e-window-call1", source: "calling-window-check", target: "call-1" },
    { id: "e-call1-split1", source: "call-1", target: "split-1" },
    { id: "e-split1-noanswer", source: "split-1", target: "wait-1", branch: "no-answer" },
    { id: "e-split1-notinterested", source: "split-1", target: "dnc-declined", branch: "not-interested" },
    { id: "e-wait1-call2", source: "wait-1", target: "call-2" },
  ],
};
