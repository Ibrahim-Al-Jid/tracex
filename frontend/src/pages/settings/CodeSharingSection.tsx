// Owner 2, B7: whether source may reach a model is an account setting, and it has its own address so a link can point
// at it without dragging the rest of settings along. The panel below carries its own heading and its on/off badge.
import { CodeSharingToggle } from "../../features/account/CodeSharingToggle";

export function CodeSharingSection() {
  return <CodeSharingToggle />;
}
