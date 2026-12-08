import type { TrialRow } from "./api";
import { ruleOf } from "./format";

export interface CaseResult {
  caseId: string;
  trials: TrialRow[];
  reward: number | null;
  passed: number;
  missed: string[];
  falsePositives: string[];
  errors: number;
  cost: number | null;
}

/** A job's trials grouped by case, with the mean reward and every missed or extra rule id. */
export function byCase(trials: TrialRow[]): CaseResult[] {
  const groups = new Map<string, TrialRow[]>();
  for (const trial of trials) groups.set(trial.case_id, [...(groups.get(trial.case_id) ?? []), trial]);
  return [...groups.entries()].map(([caseId, rows]) => {
    const rewards = rows.map((r) => r.reward).filter((r): r is number => r !== null);
    const costs = rows.map((r) => r.cost_usd).filter((c): c is number => c !== null);
    return {
      caseId,
      trials: rows,
      reward: rewards.length ? rewards.reduce((a, b) => a + b, 0) / rewards.length : null,
      passed: rows.filter((r) => r.passed).length,
      missed: rows.flatMap((r) => r.missed.map(ruleOf)),
      falsePositives: rows.flatMap((r) => r.false_positives.map(ruleOf)),
      errors: rows.filter((r) => r.error).length,
      cost: costs.length ? costs.reduce((a, b) => a + b, 0) : null,
    };
  });
}
