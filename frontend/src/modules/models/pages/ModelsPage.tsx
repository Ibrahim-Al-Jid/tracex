import { PageHeader } from "../../../shared/ui/data-display/page-header";
import { ModelsSection } from "./ModelsSection";

export function ModelsPage() {
  return (
    <section aria-labelledby="models-page-h">
      <PageHeader title="Models" titleId="models-page-h" meta="Manage connections and choose the model offered for new reviews." />
      <div className="mt-5"><ModelsSection /></div>
    </section>
  );
}
