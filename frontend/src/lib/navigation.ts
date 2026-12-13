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
    summary: "Choose spoken and interface language for text fallback and later Phase 3 speech.",
  },
  {
    path: "/workspace",
    label: "Voice workspace",
    group: "Intake & facts",
    phaseStatus: "Phase 2 text & questions",
    summary: "Minimum Question Engine clarification intake with Phase 3 speech gated off.",
  },
  {
    path: "/facts",
    label: "Business facts",
    group: "Intake & facts",
    phaseStatus: "Phase 2 live",
    summary: "Versioned business facts, confirmation, correction history, and conflict tracking.",
  },
  {
    path: "/pathway",
    label: "Regulatory pathway",
    group: "Pathway & evidence",
    phaseStatus: "Phase 2 live",
    summary: "Deterministic rules, dual-axis requirement ledger, and EvidenceGraph citations.",
  },
  {
    path: "/checklist",
    label: "Document checklist",
    group: "Pathway & evidence",
    phaseStatus: "Phase 2 live",
    summary: "Personalized document list generated from applicable deterministic rules.",
  },
  {
    path: "/documents",
    label: "Document intake",
    group: "Pathway & evidence",
    phaseStatus: "Phase 2 metadata intake",
    summary: "Register synthetic evidence records; binary upload & OCR activates in Phase 4.",
  },
  {
    path: "/delta",
    label: "Pathway comparison",
    group: "Pathway & evidence",
    phaseStatus: "Phase 2 live",
    summary: "Before-and-after requirement differences and invalidated drafts after fact changes.",
  },
  {
    path: "/readiness",
    label: "Readiness report",
    group: "Outputs & escalation",
    phaseStatus: "Phase 2 structured pack",
    summary: "Structured readiness decision pack and watermarked non-official output.",
  },
  {
    path: "/escalation",
    label: "Mock escalation",
    group: "Outputs & escalation",
    phaseStatus: "Phase 2 triggers",
    summary: "AuthorityBridge escalation packets for ambiguous or conflicting cases.",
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
    phaseStatus: "Phase 2 synthetic manifest",
    summary: "Synthetic vs. confirmed official regulatory source governance and ruleset metadata.",
  },
  {
    path: "/evaluation",
    label: "Evaluation dashboard",
    group: "Operations & audit",
    phaseStatus: "Phase 7 target",
    summary: "Observed benchmark accuracy, latency, token usage, and failure logs.",
  },
];
