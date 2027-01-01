// A day beyond a permitted limit waits for the supervisor's explanation (owner, 2 Jan 2027;
// client feedback 22 Dec 2026). The server decides what is beyond a limit; these only read it.

export interface ExplanationReason {
  kind: string;
  minutes: number;
  limit: number;
  text: string;
}

interface WithExplanation {
  explanation_needed?: ExplanationReason[] | null;
  explanation_given?: boolean | null;
}

/** True while the day needs an explanation that nobody has written yet. */
export function explanationPending(record: WithExplanation | null | undefined): boolean {
  return !!record?.explanation_needed?.length && !record.explanation_given;
}

/** "started 25 min late; break 20 min longer than planned" (limit in brackets), or "". */
export function explanationSummary(record: WithExplanation | null | undefined): string {
  return (record?.explanation_needed ?? []).map((r) => `${r.text} (limit ${r.limit} min)`).join("; ");
}
