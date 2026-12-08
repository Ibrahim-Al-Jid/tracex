// The title of a finding: the rule's own name when this build knows it, and the code itself, labeled, when it does not.
import { codeAsLabel, ruleTitle } from "./rule-names";

export function FindingTitle({ weaknessId }: { weaknessId: string }) {
  const title = ruleTitle(weaknessId);
  if (title !== null) return <>{title}</>;
  return (
    <>
      <span className="font-mono">{codeAsLabel(weaknessId)}</span>{" "}
      <span className="text-xs font-normal text-fg-subtle">(no name recorded in this build)</span>
    </>
  );
}
