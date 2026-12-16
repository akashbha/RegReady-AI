import { useMemo, useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import type {
  EvidenceEdge,
  EvidenceGraphSnapshot,
  EvidenceNode,
  LedgerRequirementState,
  PathDeltaSummary,
} from "@/lib/api";

interface EvidenceGraphViewerProps {
  graph: EvidenceGraphSnapshot | null;
  ledgerItems?: LedgerRequirementState[];
  latestDelta?: PathDeltaSummary | null;
  loading?: boolean;
  error?: string | null;
}

const NODE_TYPE_ORDER: Array<{ key: string; label: string }> = [
  { key: "fact_version", label: "Confirmed Facts & Versions" },
  { key: "evidence", label: "Documents & Evidence" },
  { key: "source_clause", label: "Source Clauses" },
  { key: "rule_execution", label: "Deterministic Rules" },
  { key: "requirement", label: "Requirements" },
];

function nodeTypeColor(nodeType: string, isAffected: boolean, hasIssue: boolean): {
  fill: string;
  stroke: string;
  text: string;
} {
  if (hasIssue) {
    return { fill: "#FCEEEE", stroke: "#992626", text: "#7F1D1D" };
  }
  if (isAffected) {
    return { fill: "#FEF3C7", stroke: "#B45309", text: "#78350F" };
  }
  switch (nodeType) {
    case "fact_version":
      return { fill: "#F7F6F1", stroke: "#174134", text: "#17211D" };
    case "evidence":
      return { fill: "#EDF2EE", stroke: "#2D6A4F", text: "#17211D" };
    case "source_clause":
      return { fill: "#E6EFE9", stroke: "#174134", text: "#174134" };
    case "rule_execution":
      return { fill: "#F2F4F2", stroke: "#52615A", text: "#17211D" };
    default:
      return { fill: "#174134", stroke: "#0E2920", text: "#F7F6F1" };
  }
}

export function EvidenceGraphViewer({
  graph,
  ledgerItems = [],
  latestDelta = null,
  loading = false,
  error = null,
}: EvidenceGraphViewerProps) {
  const [viewMode, setViewMode] = useState<"graph" | "list">("graph");
  const [typeFilter, setTypeFilter] = useState<string>("all");
  const [requirementFilter, setRequirementFilter] = useState<string>("all");
  const [onlyDeltaAffected, setOnlyDeltaAffected] = useState<boolean>(false);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);

  const affectedReqCodes = useMemo(() => {
    const s = new Set<string>();
    if (latestDelta) {
      for (const ch of latestDelta.changes) {
        s.add(ch.requirement_code);
      }
    }
    return s;
  }, [latestDelta]);

  const affectedRuleIds = useMemo(() => {
    const s = new Set<string>();
    if (latestDelta) {
      for (const rid of latestDelta.affected_rule_ids) {
        s.add(rid);
      }
    }
    return s;
  }, [latestDelta]);

  const issueNodeIds = useMemo(() => {
    const issues = new Set<string>();
    if (!graph) return issues;
    const ledgerByCode = new Map(ledgerItems.map((it) => [it.requirement_code, it]));
    for (const exp of graph.explanations) {
      const led = ledgerByCode.get(exp.requirement_code);
      const isIssue =
        !exp.is_fully_supported ||
        exp.missing_inputs.length > 0 ||
        exp.missing_evidence_types.length > 0 ||
        exp.unresolved_issues.length > 0 ||
        (led &&
          ["missing", "unmet", "conflicting"].includes(led.fulfilment_status));
      if (isIssue) {
        for (const n of graph.nodes) {
          if (
            (n.node_type === "requirement" && n.label.includes(exp.requirement_code)) ||
            (n.node_type === "rule_execution" && n.label.includes(exp.rule_id))
          ) {
            issues.add(n.node_id);
          }
        }
      }
    }
    for (const n of graph.nodes) {
      if (
        n.metadata.status === "conflicting" ||
        n.metadata.verification_status === "conflicting"
      ) {
        issues.add(n.node_id);
      }
    }
    return issues;
  }, [graph, ledgerItems]);

  const { filteredNodes, filteredEdges } = useMemo(() => {
    if (!graph) return { filteredNodes: [] as EvidenceNode[], filteredEdges: [] as EvidenceEdge[] };

    let allowedIds = new Set<string>(graph.nodes.map((n) => n.node_id));

    if (requirementFilter !== "all") {
      const reqNodes = graph.nodes.filter(
        (n) =>
          n.node_type === "requirement" &&
          (n.node_id === requirementFilter || n.label.includes(requirementFilter)),
      );
      const keep = new Set<string>(reqNodes.map((n) => n.node_id));
      // Traverse upstream connected nodes up to 3 hops so provenance chain stays intact
      for (let hop = 0; hop < 3; hop += 1) {
        for (const e of graph.edges) {
          if (keep.has(e.to_id) || keep.has(e.from_id)) {
            keep.add(e.from_id);
            keep.add(e.to_id);
          }
        }
      }
      allowedIds = keep;
    }

    if (onlyDeltaAffected) {
      const deltaKeep = new Set<string>();
      for (const n of graph.nodes) {
        const isDeltaReq =
          n.node_type === "requirement" &&
          Array.from(affectedReqCodes).some((code) => n.label.includes(code));
        const isDeltaRule =
          n.node_type === "rule_execution" &&
          Array.from(affectedRuleIds).some((rid) => n.label.includes(rid));
        if (isDeltaReq || isDeltaRule) {
          deltaKeep.add(n.node_id);
        }
      }
      for (let hop = 0; hop < 2; hop += 1) {
        for (const e of graph.edges) {
          if (deltaKeep.has(e.to_id) || deltaKeep.has(e.from_id)) {
            deltaKeep.add(e.from_id);
            deltaKeep.add(e.to_id);
          }
        }
      }
      allowedIds = new Set(Array.from(allowedIds).filter((id) => deltaKeep.has(id)));
    }

    const visibleNodes = graph.nodes.filter(
      (n) => allowedIds.has(n.node_id) && (typeFilter === "all" || n.node_type === typeFilter),
    );
    const visibleIds = new Set(visibleNodes.map((n) => n.node_id));
    const visibleEdges = graph.edges.filter(
      (e) => visibleIds.has(e.from_id) && visibleIds.has(e.to_id),
    );
    return { filteredNodes: visibleNodes, filteredEdges: visibleEdges };
  }, [graph, requirementFilter, onlyDeltaAffected, typeFilter, affectedReqCodes, affectedRuleIds]);

  const layout = useMemo(() => {
    const colWidth = 220;
    const boxW = 188;
    const boxH = 56;
    const colGap = 36;
    const rowGap = 18;
    const grouped = NODE_TYPE_ORDER.map((col, colIdx) => {
      const items = filteredNodes.filter((n) => n.node_type === col.key);
      return { ...col, colIdx, items };
    }).filter((c) => c.items.length > 0);

    const positions = new Map<string, { x: number; y: number }>();
    let maxRows = 1;
    grouped.forEach((col, visualColIdx) => {
      maxRows = Math.max(maxRows, col.items.length);
      col.items.forEach((item, rowIdx) => {
        positions.set(item.node_id, {
          x: 20 + visualColIdx * (colWidth + colGap),
          y: 44 + rowIdx * (boxH + rowGap),
        });
      });
    });

    const width = Math.max(640, grouped.length * (colWidth + colGap) + 20);
    const height = Math.max(240, 64 + maxRows * (boxH + rowGap));
    return { grouped, positions, width, height, boxW, boxH };
  }, [filteredNodes]);

  const selectedNode = useMemo(
    () =>
      filteredNodes.find((n) => n.node_id === selectedNodeId) ||
      graph?.nodes.find((n) => n.node_id === selectedNodeId) ||
      null,
    [filteredNodes, graph, selectedNodeId],
  );

  const selectedRelatedEdges = useMemo(() => {
    if (!selectedNode || !graph) return [];
    return graph.edges.filter(
      (e) => e.from_id === selectedNode.node_id || e.to_id === selectedNode.node_id,
    );
  }, [selectedNode, graph]);

  if (loading) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Interactive EvidenceGraph</CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-ink-muted">
          Building provenance graph from confirmed facts, evidence, and rules...
        </CardContent>
      </Card>
    );
  }

  if (error) {
    return (
      <Alert variant="danger">
        Unable to load EvidenceGraph provenance: {error}
      </Alert>
    );
  }

  if (!graph || graph.nodes.length === 0) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>Interactive EvidenceGraph</CardTitle>
          <CardDescription>
            Machine-readable provenance between confirmed facts, documents, source clauses, rules,
            and requirements.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Alert variant="neutral">
            No EvidenceGraph nodes exist yet. Confirm business facts or instantiate a synthetic
            scenario to trace deterministic rule provenance.
          </Alert>
        </CardContent>
      </Card>
    );
  }

  const requirementOptions = Array.from(
    new Set(graph.explanations.map((e) => e.requirement_code)),
  );

  return (
    <Card data-testid="evidence-graph-card">
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <CardTitle>
              EvidenceGraph provenance snapshot (Case Revision v{graph.case_revision})
            </CardTitle>
            <CardDescription>
              {graph.nodes.length} verified nodes · {graph.edges.length} causal edges · Every
              requirement stays traceable to source clauses and verified evidence (no fabricated
              nodes).
            </CardDescription>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              size="sm"
              variant={viewMode === "graph" ? "default" : "outline"}
              onClick={() => setViewMode("graph")}
              data-testid="eg-mode-graph"
            >
              Graph view
            </Button>
            <Button
              type="button"
              size="sm"
              variant={viewMode === "list" ? "default" : "outline"}
              onClick={() => setViewMode("list")}
              data-testid="eg-mode-list"
            >
              Accessible list view
            </Button>
          </div>
        </div>

        {/* Filters & PathDelta highlight */}
        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
          <label htmlFor="eg-type-filter" className="font-medium text-ink-muted">
            Node type:
          </label>
          <select
            id="eg-type-filter"
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="min-h-[36px] rounded-md border border-hairline bg-ivory px-2.5 text-xs text-ink"
          >
            <option value="all">All node types ({graph.nodes.length})</option>
            {NODE_TYPE_ORDER.map((t) => (
              <option key={t.key} value={t.key}>
                {t.label}
              </option>
            ))}
          </select>

          <label htmlFor="eg-req-filter" className="font-medium text-ink-muted">
            Requirement trace:
          </label>
          <select
            id="eg-req-filter"
            value={requirementFilter}
            onChange={(e) => setRequirementFilter(e.target.value)}
            className="min-h-[36px] rounded-md border border-hairline bg-ivory px-2.5 text-xs text-ink"
          >
            <option value="all">All requirements</option>
            {requirementOptions.map((rc) => {
              const title = ledgerItems.find((l) => l.requirement_code === rc)?.title;
              return (
                <option key={rc} value={rc}>
                  {title || rc}
                </option>
              );
            })}
          </select>

          {latestDelta && (
            <Button
              type="button"
              size="sm"
              variant={onlyDeltaAffected ? "default" : "outline"}
              onClick={() => setOnlyDeltaAffected((p) => !p)}
              data-testid="eg-delta-filter"
            >
              {onlyDeltaAffected ? "Showing PathDelta affected" : "Highlight PathDelta changes"}
            </Button>
          )}
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        <div className="flex flex-wrap gap-2 text-[11px]">
          <Badge variant="forest">Solid green = Grounded node</Badge>
          <Badge variant="warning">Amber = Changed in latest PathDelta</Badge>
          <Badge variant="danger">Red = Missing or conflicting evidence</Badge>
        </div>

        {viewMode === "graph" ? (
          <div className="overflow-x-auto rounded-lg border border-hairline bg-ivory p-3">
            <svg
              role="img"
              aria-label="EvidenceGraph dependency visualization"
              width={layout.width}
              height={layout.height}
              className="block min-w-full"
            >
              <defs>
                <marker
                  id="eg-arrow"
                  markerWidth="8"
                  markerHeight="8"
                  refX="6"
                  refY="3"
                  orient="auto"
                >
                  <path d="M0,0 L0,6 L7,3 z" fill="#52615A" />
                </marker>
              </defs>

              {/* Column headers */}
              {layout.grouped.map((col, idx) => (
                <text
                  key={col.key}
                  x={20 + idx * (220 + 36)}
                  y={22}
                  fontSize="11"
                  fontWeight="700"
                  fill="#174134"
                >
                  {col.label}
                </text>
              ))}

              {/* Causal edges */}
              {filteredEdges.map((edge) => {
                const p1 = layout.positions.get(edge.from_id);
                const p2 = layout.positions.get(edge.to_id);
                if (!p1 || !p2) return null;
                const x1 = p1.x + layout.boxW;
                const y1 = p1.y + layout.boxH / 2;
                const x2 = p2.x;
                const y2 = p2.y + layout.boxH / 2;
                const isSelectedEdge =
                  selectedNode &&
                  (edge.from_id === selectedNode.node_id || edge.to_id === selectedNode.node_id);
                return (
                  <path
                    key={edge.edge_id}
                    d={`M ${x1} ${y1} C ${(x1 + x2) / 2} ${y1}, ${(x1 + x2) / 2} ${y2}, ${x2} ${y2}`}
                    fill="none"
                    stroke={isSelectedEdge ? "#174134" : "#B9C5BD"}
                    strokeWidth={isSelectedEdge ? 2.2 : 1.25}
                    markerEnd="url(#eg-arrow)"
                  />
                );
              })}

              {/* Graph nodes */}
              {filteredNodes.map((node) => {
                const pos = layout.positions.get(node.node_id);
                if (!pos) return null;
                const isAffected =
                  (node.node_type === "requirement" &&
                    Array.from(affectedReqCodes).some((c) => node.label.includes(c))) ||
                  (node.node_type === "rule_execution" &&
                    Array.from(affectedRuleIds).some((r) => node.label.includes(r)));
                const hasIssue = issueNodeIds.has(node.node_id);
                const colors = nodeTypeColor(node.node_type, isAffected, hasIssue);
                const isSelected = selectedNode?.node_id === node.node_id;
                const shortLabel =
                  node.label.length > 28 ? `${node.label.slice(0, 26)}…` : node.label;
                return (
                  <g
                    key={node.node_id}
                    transform={`translate(${pos.x}, ${pos.y})`}
                    role="button"
                    tabIndex={0}
                    aria-label={`Inspect ${node.node_type}: ${node.label}`}
                    data-testid={`eg-node-${node.node_id}`}
                    className="cursor-pointer focus:outline-none"
                    onClick={() => setSelectedNodeId(node.node_id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setSelectedNodeId(node.node_id);
                      }
                    }}
                  >
                    <rect
                      width={layout.boxW}
                      height={layout.boxH}
                      rx={8}
                      fill={colors.fill}
                      stroke={isSelected ? "#0F5132" : colors.stroke}
                      strokeWidth={isSelected ? 3 : 1.4}
                    />
                    <text
                      x={10}
                      y={20}
                      fontSize="10"
                      fontWeight="700"
                      fill={colors.text}
                      opacity={0.75}
                    >
                      {node.node_type.toUpperCase()}
                    </text>
                    <text x={10} y={39} fontSize="11.5" fontWeight="600" fill={colors.text}>
                      {shortLabel}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
        ) : (
          <div className="space-y-2" data-testid="evidence-graph-list">
            {filteredNodes.map((node) => {
              const hasIssue = issueNodeIds.has(node.node_id);
              const isSelected = selectedNode?.node_id === node.node_id;
              return (
                <button
                  key={node.node_id}
                  type="button"
                  onClick={() => setSelectedNodeId(node.node_id)}
                  className={`flex w-full flex-wrap items-center justify-between gap-2 rounded-md border px-3 py-2 text-left text-xs transition ${
                    isSelected
                      ? "border-forest bg-sage-soft"
                      : "border-hairline bg-ivory hover:border-forest/50"
                  }`}
                >
                  <div>
                    <span className="font-mono text-[11px] text-ink-muted">{node.node_type}</span>
                    <p className="font-semibold text-ink">{node.label}</p>
                  </div>
                  <div className="flex gap-1.5">
                    {hasIssue && <Badge variant="danger">Missing / Conflict</Badge>}
                    <Badge variant="neutral">Inspect provenance</Badge>
                  </div>
                </button>
              );
            })}
          </div>
        )}

        {/* Provenance Inspector Panel */}
        <div
          className="rounded-lg border border-hairline bg-surface p-4"
          data-testid="eg-provenance-panel"
        >
          {selectedNode ? (
            <div className="space-y-2 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="font-semibold text-ink">{selectedNode.label}</p>
                <div className="flex gap-1.5">
                  <Badge variant="neutral">{selectedNode.node_type}</Badge>
                  {issueNodeIds.has(selectedNode.node_id) && (
                    <Badge variant="danger">Missing or conflicting evidence</Badge>
                  )}
                </div>
              </div>
              <p className="font-mono text-[11px] text-ink-muted">ID: {selectedNode.node_id}</p>
              {Object.keys(selectedNode.metadata).length > 0 && (
                <div className="grid gap-1.5 sm:grid-cols-2">
                  {Object.entries(selectedNode.metadata).map(([k, v]) => (
                    <div
                      key={k}
                      className="rounded border border-hairline bg-ivory px-2.5 py-1.5 font-mono text-[11px]"
                    >
                      <span className="text-ink-muted">{k}:</span>{" "}
                      <span className="font-semibold text-ink">{v}</span>
                    </div>
                  ))}
                </div>
              )}
              {selectedRelatedEdges.length > 0 && (
                <div className="pt-1">
                  <p className="font-semibold text-ink">Connected edges ({selectedRelatedEdges.length})</p>
                  <ul className="mt-1 space-y-1 font-mono text-[11px] text-ink-muted">
                    {selectedRelatedEdges.map((edge) => (
                      <li key={edge.edge_id}>
                        {edge.from_id} —[{edge.relationship}]→ {edge.to_id}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          ) : (
            <p className="text-xs text-ink-muted">
              Select any EvidenceGraph node above to inspect its source version, clause/page
              metadata, verification state, and upstream/downstream links.
            </p>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
