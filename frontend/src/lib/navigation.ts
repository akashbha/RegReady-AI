export interface NavItem {
  path: string;
  label: string;
  group: "Intake & facts" | "Pathway & evidence" | "Outputs & escalation" | "Operations & audit";
  phaseStatus: string;
  summary: string;
}

export const NAV_ITEMS: NavItem[] = [
  {
    path: "/language",
    label: "Language selection",
    group: "Intake & facts",
    phaseStatus: "Phase 1 active",
    summary: "Choose spoken and interface language for voice and text fallback.",
  },
  {
    path: "/workspace",
    label: "Voice workspace",
    group: "Intake & facts",
    phaseStatus: "Phase 1 shell",
    summary: "Voice capture, transcript review, critical fact confirmation, and text fallback.",
  },
  {
    path: "/facts",
    label: "Business facts",
    group: "Intake & facts",
    phaseStatus: "Phase 2 target",
    summary: "Versioned business facts, verification state, and conflict log.",
  },
  {
    path: "/pathway",
    label: "Regulatory pathway",
    group: "Pathway & evidence",
    phaseStatus: "Phase 2 target",
    summary: "Deterministic applicability and fulfilment ledger with citations.",
  },
  {
    path: "/checklist",
    label: "Document checklist",
    group: "Pathway & evidence",
    phaseStatus: "Phase 5 target",
    summary: "Personalized document list generated from applicable rules.",
  },
  {
    path: "/documents",
    label: "Document intake",
    group: "Pathway & evidence",
    phaseStatus: "Phase 4 target",
    summary: "Private document upload with MIME, magic-byte, and size checks.",
  },
  {
    path: "/delta",
    label: "Pathway comparison",
    group: "Pathway & evidence",
    phaseStatus: "Phase 5 target",
    summary: "Requirement differences and invalidated drafts after a fact changes.",
  },
  {
    path: "/readiness",
    label: "Readiness report",
    group: "Outputs & escalation",
    phaseStatus: "Phase 5 target",
    summary: "Source-grounded summary and watermarked mock submission pack.",
  },
  {
    path: "/escalation",
    label: "Mock escalation",
    group: "Outputs & escalation",
    phaseStatus: "Phase 6 target",
    summary: "Structured AuthorityBridge handoff for unresolved or conflicting cases.",
  },
  {
    path: "/reviewer",
    label: "Reviewer workspace",
    group: "Operations & audit",
    phaseStatus: "Phase 6 target",
    summary: "Role-restricted queue for human review and resolution.",
  },
  {
    path: "/sources",
    label: "Source administration",
    group: "Operations & audit",
    phaseStatus: "Phase 1 manifest",
    summary: "Synthetic vs. confirmed official regulatory source governance.",
  },
  {
    path: "/evaluation",
    label: "Evaluation dashboard",
    group: "Operations & audit",
    phaseStatus: "Phase 7 target",
    summary: "Observed benchmark accuracy, latency, token usage, and failure logs.",
  },
];
